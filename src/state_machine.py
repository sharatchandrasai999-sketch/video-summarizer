"""The job lifecycle as a real state machine (Phase 1).

v0.1.0 stores the status as a plain string and any code can set any
value. The machine lists the legal transitions; anything else raises
InvalidTransitionError. The audit trail is a list of strings on the
job record: the first entry is uppercase ("job-xxx: QUEUED"), later
entries are lowercase transitions ("queued -> extracting").
"""

from __future__ import annotations

from .schemas import JobStatus

_TRANSITIONS: dict[JobStatus, set[JobStatus]] = {
    "queued": {"extracting", "failed"},
    "extracting": {"transcribing", "failed"},
    "transcribing": {"summarizing", "failed"},
    # Phase 3: a finished job that fails a gate goes to review, not
    # failed. Phase 5: a human decision moves it out of review —
    # approve ships it, reject fails it.
    "summarizing": {"done", "failed", "review"},
    "done": set(),
    "failed": set(),
    "review": {"done", "failed"},
}


class InvalidTransitionError(ValueError):
    """The job was asked for a status change the lifecycle forbids."""


def is_legal(current: JobStatus, nxt: JobStatus) -> bool:
    return nxt in _TRANSITIONS[current]


def transition(current: JobStatus, nxt: JobStatus) -> JobStatus:
    if current == nxt:
        return current
    if not is_legal(current, nxt):
        raise InvalidTransitionError(f"illegal job transition: {current} -> {nxt}")
    return nxt


def initial_audit_entry(job_id: str) -> str:
    return f"{job_id}: QUEUED"


def audit_entry(from_status: JobStatus, to_status: JobStatus) -> str:
    return f"{from_status} -> {to_status}"


def check_audit_path(audit: list[str]) -> tuple[bool, str]:
    """Replay an audit trail through the machine. Returns (ok, detail)."""
    if not audit:
        return False, "audit trail is empty"
    if not audit[0].endswith(": QUEUED"):
        return False, f"audit must start with a QUEUED entry, got {audit[0]!r}"
    current: JobStatus = "queued"
    for entry in audit[1:]:
        parts = entry.split(" -> ")
        if len(parts) != 2:
            return False, f"malformed audit entry: {entry!r}"
        src, dst = parts
        if src != current:
            return False, (f"audit jumps from {current} but entry starts at {src}")
        try:
            current = transition(current, dst)  # type: ignore[arg-type]
        except InvalidTransitionError as exc:
            return False, str(exc)
    return True, f"audit path ok, ends at {current}"
