"""Run a job's steps in order, recording each attempt in `job_runs`.

Rules (HANDOFF.md section 6):
- A step is not run again when its latest attempt for this job and day succeeded
  (or was skipped) after the upstream result in use, so re-running the job
  resumes at the step that failed.
- `rerun_from` runs that step and every later one again; so does any step that
  had to run, for the steps after it.
- The first failure stops the job; its error is stored on the attempt.
- A step's data and its "succeeded" mark are committed in one transaction.
- One PostgreSQL advisory lock per job and day: a second copy exits at once, and
  a `running` row found after taking the lock was left by a process that died.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from sqlalchemy import Engine, func, select, text, update
from sqlalchemy.orm import Session

from nitobei.models import JobRun

DONE = ("succeeded", "skipped")
MAX_ERROR_LENGTH = 2000


@dataclass(frozen=True)
class StepResult:
    detail: dict[str, Any] = field(default_factory=dict)
    skipped: bool = False

    @property
    def status(self) -> str:
        return "skipped" if self.skipped else "succeeded"


@dataclass
class StepContext:
    job: str
    run_date: date
    # Detail of each finished step so far, by step name.
    outputs: dict[str, dict[str, Any]] = field(default_factory=dict)


StepFunction = Callable[[StepContext, Session], StepResult]


@dataclass(frozen=True)
class Step:
    name: str
    run: StepFunction


class AlreadyRunning(Exception):
    """Another process holds the lock for this job and day."""


@dataclass(frozen=True)
class StepReport:
    step: str
    status: str  # succeeded / skipped / failed / reused
    attempt: int | None
    detail: dict[str, Any]
    error: str | None = None
    run_id: int | None = None  # the job_runs row this result comes from


@dataclass
class JobReport:
    steps: list[StepReport] = field(default_factory=list)
    recovered: int = 0  # abandoned `running` rows marked failed

    @property
    def ok(self) -> bool:
        return all(report.status != "failed" for report in self.steps)


def _lock_key(job: str, run_date: date) -> str:
    return f"nitobei:{job}:{run_date.isoformat()}"


def _latest_attempt(session: Session, job: str, run_date: date, step: str) -> JobRun | None:
    return session.scalar(
        select(JobRun)
        .where(JobRun.job == job, JobRun.run_date == run_date, JobRun.step == step)
        .order_by(JobRun.id.desc())
        .limit(1)
    )


def _reusable(latest: JobRun | None, upstream_id: int) -> bool:
    """A finished result is reused only if it is the step's latest attempt and was
    produced after the upstream result now in use (ids only grow).

    Otherwise, e.g. `--rerun plan` succeeded and the following collect failed or
    never started, an older collect built on the previous plan would be reused.
    """
    return latest is not None and latest.status in DONE and latest.id > upstream_id


def _error_text(error: BaseException) -> str:
    message = f"{type(error).__name__}: {error}"
    return message[:MAX_ERROR_LENGTH]


def run_job(
    engine: Engine,
    job: str,
    run_date: date,
    steps: Sequence[Step],
    *,
    rerun_from: str | None = None,
    on_step: Callable[[StepReport], None] = lambda _: None,
) -> JobReport:
    names = [step.name for step in steps]
    if rerun_from is not None and rerun_from not in names:
        raise ValueError(f"Unknown step {rerun_from!r}; steps are {', '.join(names)}")

    report = JobReport()
    context = StepContext(job=job, run_date=run_date)
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as lock:
        key = _lock_key(job, run_date)
        if not lock.scalar(text("SELECT pg_try_advisory_lock(hashtextextended(:k, 0))"), {"k": key}):
            raise AlreadyRunning(f"{job} for {run_date} is already running")
        try:
            with Session(engine) as session, session.begin():
                report.recovered = session.execute(
                    update(JobRun)
                    .where(JobRun.job == job, JobRun.run_date == run_date, JobRun.status == "running")
                    .values(
                        status="failed", finished_at=func.now(),
                        error="Abandoned: the process stopped before this step finished",
                    )
                ).rowcount

            forcing = False
            upstream_id = 0
            for step in steps:
                forcing = forcing or step.name == rerun_from
                step_report = _run_step(
                    engine, context, step, reuse=not forcing, upstream_id=upstream_id
                )
                report.steps.append(step_report)
                on_step(step_report)
                if step_report.status == "failed":
                    break
                # A step that ran now makes every later result stale.
                forcing = forcing or step_report.status != "reused"
                upstream_id = step_report.run_id or upstream_id
        finally:
            lock.execute(text("SELECT pg_advisory_unlock(hashtextextended(:k, 0))"), {"k": key})
    return report


def _run_step(
    engine: Engine, context: StepContext, step: Step, *, reuse: bool, upstream_id: int
) -> StepReport:
    job, run_date = context.job, context.run_date
    with Session(engine) as session, session.begin():
        latest = _latest_attempt(session, job, run_date, step.name) if reuse else None
        if _reusable(latest, upstream_id):
            context.outputs[step.name] = latest.detail
            return StepReport(step.name, "reused", latest.attempt, latest.detail, run_id=latest.id)
        attempt = (session.scalar(
            select(func.max(JobRun.attempt)).where(
                JobRun.job == job, JobRun.run_date == run_date, JobRun.step == step.name
            )
        ) or 0) + 1
        run = JobRun(job=job, run_date=run_date, step=step.name, status="running", attempt=attempt)
        session.add(run)
        session.flush()
        run_id = run.id

    try:
        with Session(engine) as session, session.begin():
            result = step.run(context, session)
            session.execute(
                update(JobRun).where(JobRun.id == run_id).values(
                    status=result.status, finished_at=func.now(), detail=result.detail,
                )
            )
    except Exception as error:  # noqa: BLE001 - every failure is recorded, then reported
        message = _error_text(error)
        with Session(engine) as session, session.begin():
            session.execute(
                update(JobRun).where(JobRun.id == run_id).values(
                    status="failed", finished_at=func.now(), error=message,
                )
            )
        return StepReport(step.name, "failed", attempt, {}, message, run_id=run_id)

    context.outputs[step.name] = result.detail
    return StepReport(step.name, result.status, attempt, result.detail, run_id=run_id)
