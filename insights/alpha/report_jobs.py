"""One bounded worker per local app for replaying immutable research snapshots."""
from collections import deque
from dataclasses import dataclass, field
from threading import Event, Lock, Thread
from uuid import uuid4

from insights.alpha.readiness import timestamp
from insights.alpha.workbench import PreparationInputError


class ReportQueueFull(Exception):
    pass


@dataclass
class ReportJob:
    dataset_id: str
    holdout_start: str
    job_id: str = field(default_factory=lambda: uuid4().hex)
    status: str = 'QUEUED'
    stage: str = 'Waiting for the research worker'
    completed_bars: int = 0
    total_bars: int = 0
    report_id: str | None = None
    error: str | None = None
    error_code: int = 0
    done: Event = field(default_factory=Event)


class ReportJobs:
    # One active report, at most two more waiting, and small status records only.
    capacity = 3
    history_limit = 32

    def __init__(self, prepare):
        self._prepare = prepare
        self._lock = Lock()
        self._jobs = {}
        self._waiting = deque()
        self._worker = None

    def submit(self, dataset_id, holdout_start):
        if (not isinstance(dataset_id, str) or len(dataset_id) != 64
                or any(c not in '0123456789abcdef' for c in dataset_id)):
            raise PreparationInputError('Select a saved snapshot.')
        try:
            cutoff = timestamp(holdout_start)
        except (ValueError, TypeError, OverflowError):
            raise PreparationInputError('Choose a valid holdout date in IST.') from None
        if any((cutoff.hour, cutoff.minute, cutoff.second, cutoff.microsecond)):
            raise PreparationInputError('Choose a holdout date starting at midnight IST.')
        cutoff = cutoff.isoformat()
        with self._lock:
            for job in self._jobs.values():
                if (job.dataset_id == dataset_id and job.holdout_start == cutoff
                        and job.status != 'FAILED'):
                    return job
            if sum(not job.done.is_set() for job in self._jobs.values()) >= self.capacity:
                raise ReportQueueFull
            if len(self._jobs) >= self.history_limit:
                oldest = next(key for key, item in self._jobs.items() if item.done.is_set())
                del self._jobs[oldest]
            job = ReportJob(dataset_id, cutoff)
            self._jobs[job.job_id] = job
            self._waiting.append(job)
            if self._worker is None:
                self._worker = Thread(target=self._drain, name='ResearchReport', daemon=True)
                try:
                    self._worker.start()
                except RuntimeError:
                    self._worker = None
                    self._waiting.pop()
                    del self._jobs[job.job_id]
                    raise
            return job

    def status(self, job_id):
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return None
            return {name: getattr(job, name) for name in (
                'job_id', 'dataset_id', 'holdout_start', 'status', 'stage',
                'completed_bars', 'total_bars', 'report_id', 'error')}

    def _drain(self):
        while True:
            with self._lock:
                if not self._waiting:
                    self._worker = None
                    return
                job = self._waiting.popleft()
                job.status = 'RUNNING'
                job.stage = 'Reading snapshot'
            self._run(job)

    def _run(self, job):
        def progress(stage, completed, total):
            with self._lock:
                job.stage = stage
                job.completed_bars = completed
                job.total_bars = total

        error = None
        error_code = 0
        report_id = None
        try:
            # Keep the report itself in SQLite, outside the job history.
            report_id = self._prepare(job.dataset_id, job.holdout_start, progress)['report_id']
        except PreparationInputError as exc:
            error, error_code = str(exc), 400
        except ValueError:
            error, error_code = 'The saved snapshot could not be validated. Check its readiness in Model Health.', 400
        except Exception:
            error, error_code = 'Report preparation failed. Check local storage and try again.', 503
        with self._lock:
            job.report_id = report_id
            job.error = error
            job.error_code = error_code
            job.status = 'FAILED' if error else 'READY'
            job.stage = 'Preparation failed' if error else 'Report saved'
            job.done.set()
