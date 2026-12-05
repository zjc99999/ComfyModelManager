"""Job registry and progress-event bus for SSE.

Each job runs in a daemon thread. Progress events are appended to an in-memory
list and mirrored to the job log file. The UI polls /api/job/<id>/events.
"""
from __future__ import annotations

import threading
import time
from typing import Callable

from . import common

_jobs: dict[str, dict] = {}
_lock = threading.Lock()


def start(kind: str, fn: Callable[[str], None]) -> str:
    jid = common.new_job(kind)
    with _lock:
        _jobs[jid] = {"id": jid, "kind": kind, "events": [], "done": False, "started": time.time()}
    common.write_job_status(jid, "running", {"kind": kind})

    def runner():
        try:
            fn(jid)
        except Exception as e:
            common.log(f"job {jid} crashed: {e}", jid)
            event(jid, "error", {"message": str(e)})
            common.write_job_status(jid, "error", {"error": str(e)})
        finally:
            with _lock:
                _jobs[jid]["done"] = True

    t = threading.Thread(target=runner, daemon=True, name=f"job-{jid}")
    t.start()
    return jid


def event(jid: str, kind: str, data: dict | None = None) -> None:
    ev = {"t": time.time(), "kind": kind, "data": data or {}}
    with _lock:
        j = _jobs.get(jid)
        if j is not None:
            j["events"].append(ev)
    common.log(f"EVENT {kind} {data}", jid)


def finish(jid: str, result: dict | None = None) -> None:
    common.write_job_status(jid, "done", result or {})
    event(jid, "done", result or {})


def get(jid: str) -> dict | None:
    with _lock:
        j = _jobs.get(jid)
        if j is None:
            return None
        return {
            "id": j["id"], "kind": j["kind"], "done": j["done"],
            "events": list(j["events"]),
        }


def status(jid: str) -> dict | None:
    return common.read_job_status(jid)
