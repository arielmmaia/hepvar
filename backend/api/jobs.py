"""Analyses held in memory. They are lost when the server restarts.

`job.events` is the only record of progress: each browser reads it with its own cursor, so
a late or reconnecting browser sees every event exactly once.
"""
from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass, field

from fastapi import HTTPException


MAX_JOBS = 100  # the oldest finished ones are dropped first


@dataclass
class Job:
    id: str
    events: list[dict] = field(default_factory=list)
    changed: asyncio.Event = field(default_factory=asyncio.Event)
    finished: bool = False
    report: dict | None = None
    # Rewrites already paid for: (mode, card or None for the whole report) -> text
    rewrites: dict[tuple[str, str | None], str] = field(default_factory=dict)

    def _wake(self) -> None:
        # Readers wait on the event they saw before they looked, so none is missed.
        previous, self.changed = self.changed, asyncio.Event()
        previous.set()

    async def emit(self, event: dict) -> None:
        self.events.append(event)
        self._wake()

    def finish(self) -> None:
        self.finished = True
        self._wake()


_jobs: dict[str, Job] = {}


def create_job() -> Job:
    for old in [j.id for j in _jobs.values() if j.finished][: max(0, len(_jobs) - MAX_JOBS + 1)]:
        del _jobs[old]
    job = Job(id=uuid.uuid4().hex)
    _jobs[job.id] = job
    return job


def require_job(job_id: str) -> Job:
    job = _jobs.get(job_id)
    if job is None:
        raise HTTPException(404, "This analysis is no longer available. HepVar keeps analyses only while it is running.")
    return job


def require_report(job_id: str) -> tuple[Job, dict]:
    job = require_job(job_id)
    if job.report is None:
        raise HTTPException(425, "The report is not ready yet.")
    return job, job.report
