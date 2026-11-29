"""Flask API.

POST /api/jobs            upload a video file  -> {"job_id": ...}
GET  /api/jobs/<job_id>   job status + progress
GET  /api/jobs/<job_id>/result   the summary (when done)
GET  /healthz             health check
GET  /                    tiny upload page
"""

import os
import sys
import threading
from functools import partial

# make `python src/app.py` work from anywhere: project root on the path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import time

from flask import Flask, g, jsonify, request
from werkzeug.utils import secure_filename

from config import settings as default_settings
from src import __version__
from src.jobs import JobStore
from src.pipeline import run_job
from src.prod_config import prod_settings
from src.store import (
    AlreadyDecidedError,
    NotFoundError,
    decide_review,
    list_jobs,
    list_review,
)
from src.telemetry import configure_logging, log

HOME_PAGE = """<!doctype html><html><head><meta charset="utf-8">
<title>Video Summarizer</title>
<style>body{font-family:system-ui;max-width:640px;margin:40px auto;padding:0 16px}
input,select,button{font-size:16px;margin:6px 0}button{padding:8px 18px}</style>
</head><body>
<h2>Video Summarizer</h2>
<p>Upload a video. You get back a written summary and key points.</p>
<form action="/api/jobs" method="post" enctype="multipart/form-data">
<input type="file" name="file" accept="video/*,audio/*" required><br>
<label>Plan:
<select name="strategy">
<option value="map_reduce">Map-reduce (best for long videos)</option>
<option value="stuff">Stuff (fast, short videos)</option>
<option value="refine">Refine (one flowing story)</option>
</select></label><br>
<button type="submit">Summarize</button>
</form>
<p>Tip: check <code>/api/jobs/&lt;job_id&gt;</code> for progress,
<code>/api/jobs/&lt;job_id&gt;/result</code> for the summary.</p>
</body></html>"""


def create_app(settings=None, sync_jobs=False, db_path=None):
    settings = settings or default_settings
    configure_logging(prod_settings.log_level)
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = settings.max_upload_mb * 1024 * 1024
    app.config["DB_PATH"] = db_path or prod_settings.database_path
    os.makedirs(settings.upload_dir, exist_ok=True)
    store = JobStore(settings.job_dir)
    app.store = store
    app.settings = settings

    @app.before_request
    def _start_timer():
        g.t0 = time.monotonic()

    @app.after_request
    def _log_request(response):
        log.info(
            "http.request",
            method=request.method,
            path=request.path,
            status=response.status_code,
            latency_ms=round((time.monotonic() - g.t0) * 1000, 2),
        )
        return response

    def start_job(job_id, video_path):
        if sync_jobs:
            run_job(job_id, video_path, store, settings)
        else:
            thread = threading.Thread(
                target=run_job, args=(job_id, video_path, store, settings), daemon=True
            )
            thread.start()

    # allow tests to inject fakes without touching the real pipeline
    app.start_job = start_job

    @app.get("/")
    def home():
        return HOME_PAGE

    @app.get("/healthz")
    def healthz():
        return jsonify({"ok": True})

    @app.get("/health")
    def health():
        # /healthz stays exactly {"ok": True} (the legacy test asserts
        # it); the richer payload lives here.
        return jsonify(
            {
                "ok": True,
                "service": "video-summarizer",
                "version": __version__,
                "llm_backend": settings.llm_backend,
                "llm_model": settings.llm_model,
            }
        )

    @app.post("/api/jobs")
    def create_job():
        if "file" not in request.files:
            return jsonify({"error": "send the video as form field 'file'"}), 400
        f = request.files["file"]
        if not f.filename:
            return jsonify({"error": "empty filename"}), 400
        ext = f.filename.rsplit(".", 1)[-1].lower()
        if ext not in settings.allowed_exts:
            return jsonify({"error": f".{ext} not allowed"}), 400
        strategy = request.form.get("strategy", settings.strategy)
        # absolute import: `python src/app.py` runs this file as
        # __main__, where a relative import ("from . import prompts")
        # raises ImportError and every upload 500s. Found live 2026-11-29.
        from src import prompts

        if strategy not in prompts.STRATEGIES:
            return jsonify({"error": f"strategy must be one of {prompts.STRATEGIES}"}), 400

        job_id = store.create(secure_filename(f.filename), strategy)
        video_path = os.path.join(settings.upload_dir, job_id + "." + ext)
        f.save(video_path)
        # per-job strategy override
        job_settings = _with_strategy(settings, strategy)
        runner = partial(run_job, job_id, video_path, store, job_settings)
        if sync_jobs:
            runner()
        else:
            threading.Thread(target=runner, daemon=True).start()
        return jsonify({"job_id": job_id, "status": "queued"}), 202

    @app.get("/api/jobs/<job_id>")
    def job_status(job_id):
        job = store.get(job_id)
        if job is None:
            return jsonify({"error": "job not found"}), 404
        job = dict(job)
        result = job.pop("result", None)  # status endpoint stays small
        if job["status"] == "review" and result:
            job["review_reasons"] = result.get("gate_reasons", [])
        return jsonify(job)

    @app.get("/api/jobs/<job_id>/result")
    def job_result(job_id):
        job = store.get(job_id)
        if job is None:
            return jsonify({"error": "job not found"}), 404
        if job["status"] != "done":
            body = {"error": f"job is {job['status']}", "status": job["status"]}
            if job["status"] == "review" and job.get("result"):
                body["review_reasons"] = job["result"].get("gate_reasons", [])
            return jsonify(body), 409
        return jsonify(job["result"])

    @app.get("/api/jobs")
    def jobs_list():
        status = request.args.get("status")
        return jsonify({"jobs": list_jobs(app.config["DB_PATH"], status=status)})

    @app.get("/api/review")
    def review_list():
        status = request.args.get("status")
        return jsonify({"items": list_review(app.config["DB_PATH"], status=status)})

    @app.post("/api/review/<int:item_id>/decide")
    def review_decide(item_id):
        payload = request.get_json(silent=True) or {}
        decision = payload.get("decision") or request.form.get("decision")
        if decision not in ("approve", "reject"):
            return jsonify({"error": "decision must be approve or reject"}), 400
        try:
            item = decide_review(app.config["DB_PATH"], item_id, decision)
        except NotFoundError:
            return jsonify({"error": "review item not found"}), 404
        except AlreadyDecidedError:
            return jsonify({"error": "review item already decided"}), 409
        # The JSON job file is the source of truth for the job's
        # status; the store already updated its own copy.
        try:
            job = store.get(item["job_id"])
            if job is not None:
                store.update(
                    item["job_id"],
                    status="done" if decision == "approve" else "failed",
                )
        except Exception as exc:  # noqa: BLE001 - the decision stands
            log.warning(
                "review.job_file_update_failed",
                job_id=item["job_id"],
                error=str(exc),
            )
        return jsonify(item)

    @app.get("/dashboard")
    def dashboard():
        pending = list_review(app.config["DB_PATH"], status="pending")
        jobs = list_jobs(app.config["DB_PATH"], limit=20)
        rows = "".join(
            "<tr><td>{}</td><td>{}</td><td>{}</td>"
            "<td><form method='post' action='/api/review/{}/decide'>"
            "<input type='hidden' name='decision' value='approve'>"
            "<button>Approve</button></form> "
            "<form method='post' action='/api/review/{}/decide'>"
            "<input type='hidden' name='decision' value='reject'>"
            "<button>Reject</button></form></td></tr>".format(
                item["id"],
                item["job_id"],
                "; ".join(item["reasons"]),
                item["id"],
                item["id"],
            )
            for item in pending
        )
        job_rows = "".join(
            "<tr><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>".format(
                job["job_id"],
                job["status"],
                (job["result"] or {}).get("total_cost_usd"),
                job["created_at"][:19],
            )
            for job in jobs
        )
        # No .format() here: the CSS braces would be read as fields.
        return (
            "<!doctype html><html><head><meta charset='utf-8'>"
            "<title>Video Summarizer dashboard</title>"
            "<style>body{font-family:system-ui;max-width:900px;margin:40px "
            "auto;padding:0 16px}table{border-collapse:collapse;width:100%}"
            "td,th{border:1px solid #ccc;padding:6px 8px;text-align:left}"
            "form{display:inline}</style></head><body>"
            "<h2>Review queue</h2>"
            "<table><tr><th>#</th><th>Job</th><th>Why it needs review</th>"
            "<th>Decide</th></tr>" + rows + "</table>"
            "<h2>Recent jobs</h2>"
            "<table><tr><th>Job</th><th>Status</th><th>Cost</th>"
            "<th>Created</th></tr>" + job_rows + "</table></body></html>"
        )

    return app


def _with_strategy(settings, strategy):
    import copy

    s = copy.copy(settings)
    s.strategy = strategy
    return s


if __name__ == "__main__":
    create_app().run(host="0.0.0.0", port=int(os.environ.get("PORT", "5000")))
