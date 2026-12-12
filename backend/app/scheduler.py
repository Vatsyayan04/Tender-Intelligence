"""Daily morning digest (default 08:00 IST) via APScheduler."""
from __future__ import annotations

import logging

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from .db import SessionLocal
from .models import Setting
from .timeutil import IST

log = logging.getLogger(__name__)
_sched: BackgroundScheduler | None = None
JOB_ID = "morning_digest"


def _schedule_cfg() -> dict:
    with SessionLocal() as db:
        s = db.get(Setting, "schedule")
        return (s.value if s else None) or {"digest_hour": 8, "digest_minute": 0, "auto_run_agent": False}


def morning_job() -> None:
    from .agent import orchestrator
    from .services.digest import build_digest
    cfg = _schedule_cfg()
    if cfg.get("auto_run_agent"):
        try:
            orchestrator.start_run("scheduled", {}, background=False)
        except RuntimeError as e:
            log.warning("Scheduled agent run skipped: %s", e)
    with SessionLocal() as db:
        build_digest(db, "scheduled")
    log.info("Morning digest generated")


def start_scheduler() -> None:
    global _sched
    if _sched:
        return
    _sched = BackgroundScheduler(timezone=IST)
    _sched.start()
    reschedule()


def reschedule() -> None:
    if not _sched:
        return
    cfg = _schedule_cfg()
    _sched.add_job(morning_job, CronTrigger(hour=cfg.get("digest_hour", 8), minute=cfg.get("digest_minute", 0), timezone=IST),
                   id=JOB_ID, replace_existing=True, misfire_grace_time=3600)


def stop_scheduler() -> None:
    global _sched
    if _sched:
        _sched.shutdown(wait=False)
        _sched = None


def scheduler_status() -> dict:
    job = _sched.get_job(JOB_ID) if _sched else None
    return {"running": bool(_sched), "next_run": job.next_run_time.isoformat() if job and job.next_run_time else None}
