"""Persistent background jobs stored in the `workflow_jobs` table.

The worker polls for queued jobs, claims one atomically (SKIP LOCKED on PostgreSQL), runs
its handler and records progress/result/error. Failed jobs are retried with backoff up to
`max_attempts`, and can be retried manually afterwards. Jobs left `running` by a crashed
worker are re-queued on start-up.
"""

from __future__ import annotations

import logging
import threading
import time
import traceback
from collections.abc import Callable
from datetime import timedelta
from typing import Any

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db import SessionLocal, utcnow
from app.models import JobStatus, JobType, WorkflowJob

log = logging.getLogger(__name__)

Handler = Callable[[Session, WorkflowJob, Callable[[int, str], None]], dict | None]
HANDLERS: dict[str, Handler] = {}
DEFAULT_MAX_ATTEMPTS = {
    JobType.analyze_style.value: 1,     # Claude calls retry internally; do not double-bill
    JobType.generate_posts.value: 1,
    JobType.render_video.value: 2,
    JobType.publish_video.value: 1,     # never re-upload automatically (could double-post)
    JobType.collect_analytics.value: 2,
}


class PermanentJobError(RuntimeError):
    """Raise from a handler to fail immediately without automatic retry."""


def handler(job_type: JobType):
    def deco(fn: Handler) -> Handler:
        HANDLERS[job_type.value] = fn
        return fn
    return deco


def enqueue(db: Session, job_type: JobType, payload: dict[str, Any] | None = None, *,
            post_id: int | None = None, video_id: int | None = None,
            run_after=None, max_attempts: int | None = None) -> WorkflowJob:
    job = WorkflowJob(
        type=job_type.value, payload=payload or {}, post_id=post_id, video_id=video_id,
        status=JobStatus.queued.value, run_after=run_after or utcnow(),
        max_attempts=max_attempts or DEFAULT_MAX_ATTEMPTS.get(job_type.value, 1),
        progress_message="Queued",
    )
    db.add(job)
    db.flush()
    return job


def retry(db: Session, job: WorkflowJob) -> WorkflowJob:
    if job.status not in (JobStatus.failed.value, JobStatus.cancelled.value):
        raise ValueError("Only failed or cancelled jobs can be retried")
    job.status, job.error, job.progress = JobStatus.queued.value, None, 0
    job.max_attempts = job.attempts + 1
    job.run_after, job.finished_at, job.progress_message = utcnow(), None, "Queued for retry"
    return job


def cancel(job: WorkflowJob) -> None:
    if job.status != JobStatus.queued.value:
        raise ValueError("Only queued jobs can be cancelled")
    job.status, job.finished_at = JobStatus.cancelled.value, utcnow()


def recover_stale(db: Session) -> int:
    res = db.execute(
        update(WorkflowJob).where(WorkflowJob.status == JobStatus.running.value)
        .values(status=JobStatus.queued.value, progress_message="Re-queued after worker restart")
    )
    db.commit()
    return res.rowcount or 0


def claim_next(db: Session) -> WorkflowJob | None:
    q = (select(WorkflowJob)
         .where(WorkflowJob.status == JobStatus.queued.value, WorkflowJob.run_after <= utcnow())
         .order_by(WorkflowJob.run_after, WorkflowJob.id).limit(1))
    if not get_settings().is_sqlite:
        q = q.with_for_update(skip_locked=True)
    job = db.scalar(q)
    if job is None:
        db.rollback()
        return None
    job.status, job.started_at = JobStatus.running.value, utcnow()
    job.attempts += 1
    job.progress_message = "Running"
    db.commit()
    return job


def run_job(db: Session, job: WorkflowJob) -> None:
    fn = HANDLERS.get(job.type)

    def progress(pct: int, msg: str) -> None:
        job.progress, job.progress_message = max(0, min(100, pct)), msg[:300]
        db.commit()

    try:
        if fn is None:
            raise PermanentJobError(f"No handler for job type {job.type}")
        result = fn(db, job, progress)
        job.status, job.result, job.progress = JobStatus.succeeded.value, result or {}, 100
        job.progress_message, job.error = "Done", None
    except Exception as exc:  # noqa: BLE001 - every failure is recorded on the job
        db.rollback()
        job = db.get(WorkflowJob, job.id)
        permanent = isinstance(exc, PermanentJobError)
        job.error = f"{type(exc).__name__}: {exc}"[:4000]
        log.warning("Job %s (%s) failed attempt %s: %s", job.id, job.type, job.attempts, exc)
        log.debug(traceback.format_exc())
        if not permanent and job.attempts < job.max_attempts:
            job.status = JobStatus.queued.value
            job.run_after = utcnow() + timedelta(seconds=10 * job.attempts)
            job.progress_message = f"Retrying (attempt {job.attempts + 1}/{job.max_attempts})"
        else:
            job.status, job.progress_message = JobStatus.failed.value, "Failed"
    job.finished_at = utcnow() if job.status in (JobStatus.succeeded.value, JobStatus.failed.value) else None
    db.commit()


def run_pending(limit: int = 100) -> int:
    """Run queued jobs synchronously until none are due. Used by tests and the CLI."""
    import app.services.handlers  # noqa: F401 - registers handlers

    done = 0
    while done < limit:
        with SessionLocal() as db:
            job = claim_next(db)
            if job is None:
                return done
            run_job(db, job)
        done += 1
    return done


class Worker:
    def __init__(self, poll_seconds: float | None = None):
        self.poll = poll_seconds or get_settings().worker_poll_seconds
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_periodic = 0.0

    def start(self) -> None:
        import app.services.handlers  # noqa: F401

        with SessionLocal() as db:
            n = recover_stale(db)
            if n:
                log.info("Re-queued %d stale jobs", n)
        self._thread = threading.Thread(target=self._loop, name="job-worker", daemon=True)
        self._thread.start()
        log.info("Job worker started (poll %.1fs)", self.poll)

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=10)

    def run_forever(self) -> None:
        import app.services.handlers  # noqa: F401

        with SessionLocal() as db:
            recover_stale(db)
        log.info("Job worker running (poll %.1fs)", self.poll)
        self._loop()

    def _loop(self) -> None:
        from app.services import renderer

        try:
            while not self._stop.is_set():
                self._periodic()
                try:
                    with SessionLocal() as db:
                        job = claim_next(db)
                        if job is not None:
                            log.info("Running job %s (%s)", job.id, job.type)
                            run_job(db, job)
                            continue
                except Exception:  # pragma: no cover - keep the worker alive
                    log.exception("Worker loop error")
                self._stop.wait(self.poll)
        finally:
            renderer.shutdown()

    def _periodic(self) -> None:
        """Schedule analytics refreshes for published posts."""
        hours = get_settings().analytics_refresh_hours
        if hours <= 0 or time.monotonic() - self._last_periodic < 300:
            return
        self._last_periodic = time.monotonic()
        try:
            from app.services.analytics import schedule_due_refreshes

            with SessionLocal() as db:
                schedule_due_refreshes(db, hours)
                db.commit()
        except Exception:  # pragma: no cover
            log.exception("Periodic analytics scheduling failed")


def active_job_for(db: Session, *, post_id: int | None = None, video_id: int | None = None,
                   job_type: JobType | None = None) -> WorkflowJob | None:
    q = select(WorkflowJob).where(or_(WorkflowJob.status == JobStatus.queued.value,
                                      WorkflowJob.status == JobStatus.running.value))
    if post_id is not None:
        q = q.where(WorkflowJob.post_id == post_id)
    if video_id is not None:
        q = q.where(WorkflowJob.video_id == video_id)
    if job_type is not None:
        q = q.where(WorkflowJob.type == job_type.value)
    return db.scalar(q.limit(1))
