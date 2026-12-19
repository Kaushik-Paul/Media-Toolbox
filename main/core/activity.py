"""Process-wide activity coordination.

Work runs in two independent lanes so a Space never does two heavy things of
the same kind at once, yet can receive files while it converts:

- the *job* lane runs one conversion/inference job (or batch) at a time;
  further jobs wait in FIFO order (``wait_begin``) instead of failing;
- the *transfer* lane accepts one browser upload or remote URL download at a
  time and refuses others (``begin`` raises ``ActivityBusyError``).

The lease token prevents an old request from releasing a newer activity
accidentally. Whoever holds a lease reports progress with ``update()``;
snapshots derive a best-effort ETA from the observed progress rate so the
shared "Toolbox activity" panel can show how far along each lane is.
"""
from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Callable


JOB_LANE = "job"
TRANSFER_LANE = "transfer"


def lane_for(kind: str) -> str:
    """Jobs share the job lane; uploads and URL downloads share the transfer lane."""
    return JOB_LANE if kind == "job" else TRANSFER_LANE


# An ETA needs a little history before the observed rate means anything.
_ETA_MIN_OBSERVED_SECONDS = 3.0
_ETA_MIN_OBSERVED_PERCENT = 0.5


class ProgressEta:
    """Best-effort linear ETA from an observed 0-100 progress rate.

    Shared by the toolbox activity panel and each tool's own progress bar so
    both show the same estimate. Not thread-safe; callers own the locking.
    """

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.percent: float | None = None
        # (time, percent) when progress first moved, and when it last changed.
        self._anchor: tuple[float, float] | None = None
        self._last_change: tuple[float, float] | None = None

    def observe(self, percent: float, now: float | None = None) -> None:
        now = time.time() if now is None else now
        percent = min(100.0, max(0.0, float(percent)))
        previous = self.percent
        self.percent = percent
        if percent > 0 and self._anchor is None:
            self._anchor = (now, percent)
            self._last_change = (now, percent)
        elif previous is None or percent != previous:
            self._last_change = (now, percent)

    def eta_seconds(self, now: float | None = None) -> float | None:
        """Seconds remaining, extrapolated from the rate since progress moved.

        Returns None while there is too little history, or once the estimate
        has run out without progress moving (e.g. a long opaque GPU stage):
        an honest "estimating" beats a stale countdown stuck at zero.
        """
        if self._anchor is None or self._last_change is None or self.percent is None:
            return None
        now = time.time() if now is None else now
        t0, p0 = self._anchor
        t1, p1 = self._last_change
        if p1 >= 100.0:
            return None
        observed = t1 - t0
        gained = p1 - p0
        if observed < _ETA_MIN_OBSERVED_SECONDS or gained < _ETA_MIN_OBSERVED_PERCENT:
            return None
        remaining = (100.0 - p1) * observed / gained - (now - t1)
        return remaining if remaining > 0 else None


@dataclass(frozen=True)
class ActivitySnapshot:
    busy: bool
    kind: str = ""
    label: str = ""
    started_at: float = 0.0
    percent: float | None = None
    detail: str = ""
    eta_seconds: float | None = None
    # Jobs (batches) waiting for the job lane, across the whole Space.
    queued: int = 0


@dataclass(frozen=True)
class ActivityLease:
    token: str
    cancel_event: threading.Event


class ActivityBusyError(RuntimeError):
    pass


@dataclass
class _Lane:
    token: str = ""
    kind: str = ""
    label: str = ""
    started_at: float = 0.0
    cancel_event: threading.Event | None = None
    cancel_callback: Callable[[], None] | None = None
    progress: ProgressEta = field(default_factory=ProgressEta)
    detail: str = ""

    def claim(self, kind: str, label: str,
              cancel_callback: Callable[[], None] | None) -> ActivityLease:
        token = uuid.uuid4().hex
        cancel_event = threading.Event()
        self.token = token
        self.kind = kind
        self.label = label
        self.started_at = time.time()
        self.cancel_event = cancel_event
        self.cancel_callback = cancel_callback
        self.progress.reset()
        self.detail = ""
        return ActivityLease(token=token, cancel_event=cancel_event)

    def clear(self) -> None:
        self.token = ""
        self.kind = ""
        self.label = ""
        self.started_at = 0.0
        self.cancel_event = None
        self.cancel_callback = None
        self.progress.reset()
        self.detail = ""


@dataclass(eq=False)
class _Waiter:
    label: str
    cancel_callback: Callable[[], None] | None


class ActivityCoordinator:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._changed = threading.Condition(self._lock)
        self._lanes = {JOB_LANE: _Lane(), TRANSFER_LANE: _Lane()}
        # FIFO of jobs waiting for the job lane.
        self._waiters: list[_Waiter] = []

    def _lane_of_token(self, token: str) -> _Lane | None:
        if not token:
            return None
        for lane in self._lanes.values():
            if lane.token == token:
                return lane
        return None

    def begin(
        self,
        kind: str,
        label: str,
        cancel_callback: Callable[[], None] | None = None,
    ) -> ActivityLease:
        """Claim the kind's lane now, or raise ``ActivityBusyError``."""
        name = lane_for(kind)
        with self._lock:
            lane = self._lanes[name]
            if lane.token or (name == JOB_LANE and self._waiters):
                busy = lane.label or lane.kind or "queued jobs"
                raise ActivityBusyError(
                    f"Toolbox is busy: {busy}. "
                    "Wait for it to finish or use Force cancel in Toolbox activity."
                )
            return lane.claim(kind, label, cancel_callback)

    def wait_begin(
        self,
        kind: str,
        label: str,
        should_abort: Callable[[], bool],
        cancel_callback: Callable[[], None] | None = None,
        on_wait: Callable[[], None] | None = None,
    ) -> ActivityLease | None:
        """Block until the lane is free and every earlier waiter has started.

        Returns None if ``should_abort()`` turns true first. ``on_wait`` runs
        once (outside the lock) if the caller has to queue at all, and
        ``cancel_callback`` lets Force cancel reach queued work too.
        """
        name = lane_for(kind)
        waiter = _Waiter(label, cancel_callback)
        notified_wait = False
        with self._lock:
            self._waiters.append(waiter)
            try:
                while True:
                    if should_abort():
                        return None
                    lane = self._lanes[name]
                    if not lane.token and self._waiters[0] is waiter:
                        return lane.claim(kind, label, cancel_callback)
                    if not notified_wait and on_wait is not None:
                        notified_wait = True
                        self._lock.release()
                        try:
                            on_wait()
                        finally:
                            self._lock.acquire()
                        continue
                    # Re-check periodically: per-job cancellation does not notify.
                    self._changed.wait(0.5)
            finally:
                self._waiters.remove(waiter)
                self._changed.notify_all()

    def set_cancel_callback(self, token: str, callback: Callable[[], None]) -> bool:
        with self._lock:
            lane = self._lane_of_token(token)
            if lane is None:
                return False
            lane.cancel_callback = callback
            return True

    def update(
        self,
        token: str,
        percent: float | None = None,
        detail: str | None = None,
    ) -> bool:
        """Report progress (0-100) and/or a short status line for the lease."""
        now = time.time()
        with self._lock:
            lane = self._lane_of_token(token)
            if lane is None:
                return False
            if detail is not None:
                lane.detail = detail
            if percent is not None:
                lane.progress.observe(percent, now)
            return True

    def finish(self, token: str) -> bool:
        with self._lock:
            lane = self._lane_of_token(token)
            if lane is None:
                return False
            lane.clear()
            self._changed.notify_all()
            return True

    def cancel_current(self) -> ActivitySnapshot:
        """Force cancel everything: running work in both lanes and queued jobs."""
        with self._lock:
            snapshot = self._snapshot_unlocked()
            events = [lane.cancel_event for lane in self._lanes.values() if lane.cancel_event]
            callbacks = [lane.cancel_callback for lane in self._lanes.values()
                         if lane.token and lane.cancel_callback]
            callbacks += [w.cancel_callback for w in self._waiters if w.cancel_callback]
        for event in events:
            event.set()
        for callback in callbacks:
            callback()
        return snapshot

    def snapshot(self) -> ActivitySnapshot:
        """The job lane if busy, else the transfer lane (plus the queue size)."""
        with self._lock:
            return self._snapshot_unlocked()

    def snapshots(self) -> list[ActivitySnapshot]:
        """Every busy lane (job first). Empty when the toolbox is idle."""
        with self._lock:
            queued = len(self._waiters)
            return [self._lane_snapshot(lane, queued)
                    for lane in (self._lanes[JOB_LANE], self._lanes[TRANSFER_LANE])
                    if lane.token]

    @property
    def queued(self) -> int:
        with self._lock:
            return len(self._waiters)

    def _snapshot_unlocked(self) -> ActivitySnapshot:
        queued = len(self._waiters)
        for name in (JOB_LANE, TRANSFER_LANE):
            lane = self._lanes[name]
            if lane.token:
                return self._lane_snapshot(lane, queued)
        return ActivitySnapshot(busy=bool(queued), queued=queued)

    @staticmethod
    def _lane_snapshot(lane: _Lane, queued: int) -> ActivitySnapshot:
        return ActivitySnapshot(
            busy=True,
            kind=lane.kind,
            label=lane.label,
            started_at=lane.started_at,
            percent=lane.progress.percent,
            detail=lane.detail,
            eta_seconds=lane.progress.eta_seconds(),
            queued=queued,
        )


_activity = ActivityCoordinator()


def get_activity() -> ActivityCoordinator:
    return _activity
