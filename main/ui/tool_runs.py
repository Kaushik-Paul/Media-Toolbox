"""Per-browser-session run tracking for tool tabs.

A tool tab follows one *run* per browser session: the jobs it submitted and
is still showing. Files added while that run is active (a new upload with
auto-start, or "Add new files to queue") join the same run, so one live list
grows instead of a second event fighting over the same outputs.

Gradio's multi-file ``gr.File`` appends new uploads to its value, so each
upload event also reports which files are new for that tool.

State is server-side, keyed by ``(session_hash, tool_key)``; it holds no media
and only job ids / temp-file paths.
"""
from __future__ import annotations

import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

# Bound the per-session "already seen" memory for long-lived Spaces.
MAX_TRACKED_KEYS = 1000

_lock = threading.Lock()
_runs: dict[tuple[str, str], "ToolRun"] = {}
_seen: OrderedDict[tuple[str, str], set[str]] = OrderedDict()

TERMINAL = ("completed", "failed", "cancelled")


@dataclass
class ToolRun:
    job_ids: list[str] = field(default_factory=list)
    paths: set[str] = field(default_factory=set)
    active: bool = True


def run_key(request, tool_key: str) -> tuple[str, str]:
    session = getattr(request, "session_hash", None) or ""
    return session, tool_key


def new_uploads(key: tuple[str, str], paths: list[Path]) -> list[Path]:
    """Files in ``paths`` this tool has not seen in an earlier upload event."""
    with _lock:
        seen = _seen.setdefault(key, set())
        _seen.move_to_end(key)
        while len(_seen) > MAX_TRACKED_KEYS:
            _seen.popitem(last=False)
        fresh = [p for p in paths if str(p) not in seen]
        seen.update(str(p) for p in paths)
        return fresh


def is_active(key: tuple[str, str]) -> bool:
    with _lock:
        run = _runs.get(key)
        return bool(run and run.active)


def start_or_join(
    key: tuple[str, str],
    paths: list[Path],
    submit: Callable[[list[Path]], list[str]],
) -> tuple[ToolRun | None, bool, list[Path]]:
    """Submit ``paths`` and attach them to the tool's run.

    Returns ``(run, owner, added)``. ``owner`` is True when this call started
    a new run and must follow it; False when it joined the active run (or
    every file was already queued, in which case ``added`` is empty).
    ``submit`` may raise; nothing is recorded then.
    """
    with _lock:
        run = _runs.get(key)
        joining = bool(run and run.active)
        if joining:
            paths = [p for p in paths if str(p) not in run.paths]
            if not paths:
                return run, False, []
        job_ids = submit(paths)
        if joining:
            run.job_ids.extend(job_ids)
            run.paths.update(str(p) for p in paths)
            return run, False, paths
        run = ToolRun(list(job_ids), {str(p) for p in paths})
        _runs[key] = run
        return run, True, paths


def follow(
    key: tuple[str, str], run: ToolRun, jobs, interval: float = 0.5
) -> Iterator[tuple[list[str], list, bool]]:
    """Yield ``(job_ids, states, done)`` until every job, including late joiners, ends."""
    while True:
        with _lock:
            job_ids = list(run.job_ids)
        states = [jobs.get(job_id) for job_id in job_ids]
        done = all(state is None or state.status.value in TERMINAL for state in states)
        if done:
            with _lock:
                # Only finish if nothing joined since the snapshot above.
                finished = len(run.job_ids) == len(job_ids)
                if finished:
                    run.active = False
                    if _runs.get(key) is run:
                        del _runs[key]
            if finished:
                yield job_ids, states, True
                return
            continue
        yield job_ids, states, False
        time.sleep(interval)


def release(key: tuple[str, str]) -> list[str]:
    """Stop tracking the tool's run (on Cancel) and return its job ids."""
    with _lock:
        run = _runs.pop(key, None)
        if run is None:
            return []
        run.active = False
        return list(run.job_ids)
