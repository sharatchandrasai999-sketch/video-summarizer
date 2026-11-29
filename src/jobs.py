"""Tiny job store: one JSON file per job, so jobs survive a restart.

Phase 1: every status change goes through the state machine, and the
job record carries an audit trail of those changes.
"""

import json
import os
import time
import uuid

from src.state_machine import audit_entry, initial_audit_entry, transition


class JobStore:
    def __init__(self, path: str):
        os.makedirs(path, exist_ok=True)
        self.path = path

    def _file(self, job_id: str) -> str:
        return os.path.join(self.path, job_id + ".json")

    def create(self, filename: str, strategy: str) -> str:
        job_id = uuid.uuid4().hex[:12]
        data = {
            "job_id": job_id,
            "filename": filename,
            "strategy": strategy,
            "status": "queued",  # queued -> extracting -> transcribing -> summarizing -> done | failed
            "progress": 0,
            "created_at": time.time(),
            "error": None,
            "result": None,
            "audit": [initial_audit_entry(job_id)],
        }
        self._write(job_id, data)
        return job_id

    def update(self, job_id: str, **fields):
        data = self.get(job_id)
        if "status" in fields:
            current = data["status"]
            nxt = fields["status"]
            transition(current, nxt)  # raises InvalidTransitionError
            if nxt != current:
                data.setdefault("audit", []).append(audit_entry(current, nxt))
        data.update(fields)
        self._write(job_id, data)

    def get(self, job_id: str):
        path = self._file(job_id)
        if not os.path.exists(path):
            return None
        with open(path) as f:
            return json.load(f)

    def _write(self, job_id: str, data: dict):
        tmp = self._file(job_id) + ".tmp"
        with open(tmp, "w") as f:
            json.dump(data, f, indent=2)
        os.replace(tmp, self._file(job_id))
