"""Sequential batch submission shared by the CPU and GPU job managers.

A batch is one operation with one parameter set applied to several uploaded
files. Every file becomes its own job (own manifest, own bucket prefix, own
History row), but the whole batch holds a single activity lease and runs on a
single worker thread, one file after another. A single submit is simply a
batch of one.

Host classes provide:

- ``operation_error``: the exception class their UI catches,
- ``_new_state(operation, input_paths, original_filename) -> JobState``
  (validates the input and raises ``operation_error``),
- ``_execute(state, input_paths, params, activity_token)`` (runs one job to a
  terminal status and never releases the activity lease),
- ``activity``, ``_jobs``, and ``_lock``.
"""
from __future__ import annotations

import contextvars
import threading
from dataclasses import dataclass, field
from pathlib import Path

from core.activity import ActivityBusyError


@dataclass(frozen=True)
class BatchItem:
    """One file (plus any companion inputs) for one job in a batch."""

    input_paths: list[Path] = field(default_factory=list)
    original_filename: str = ""


class BatchJobsMixin:
    operation_error: type[Exception] = Exception

    def submit(
        self,
        operation: str,
        input_paths: list[Path],
        original_filename: str,
        params: dict,
    ) -> str:
        item = BatchItem([Path(p) for p in input_paths], original_filename)
        return self.submit_batch(operation, [item], params)[0]

    def submit_batch(self, operation: str, items: list[BatchItem], params: dict) -> list[str]:
        """Queue one job per item; they run sequentially in submission order."""
        if not items:
            raise self.operation_error("No input file provided.")
        # Validate every file before starting anything so a batch never stops
        # halfway because of an input that could have been rejected up front.
        states = [
            self._new_state(operation, item.input_paths, item.original_filename)
            for item in items
        ]
        total = len(states)
        if total > 1:
            for index, state in enumerate(states, start=1):
                state.batch_position = (index, total)
        verb = operation.replace("_", " ")
        label = f"{verb} job" if total == 1 else f"{verb} batch ({total} files)"
        try:
            lease = self.activity.begin("job", label)
        except ActivityBusyError as exc:
            raise self.operation_error(str(exc)) from exc

        def cancel_all() -> None:
            for state in states:
                state.cancel_event.set()

        self.activity.set_cancel_callback(lease.token, cancel_all)
        with self._lock:
            for state in states:
                self._jobs[state.job_id] = state
        try:
            # @spaces.GPU reads the visitor's X-IP-Token from Gradio's request
            # contextvar. Plain threads do not inherit contextvars, so preserve
            # the submitting event's context to keep ZeroGPU quota and queue
            # priority attributed to the signed-in Hugging Face visitor.
            request_context = contextvars.copy_context()
            thread = threading.Thread(
                target=request_context.run,
                args=(
                    self._run_batch,
                    states,
                    [[Path(p) for p in item.input_paths] for item in items],
                    params,
                    lease.token,
                ),
                daemon=True,
            )
            thread.start()
        except Exception:
            self.activity.finish(lease.token)
            raise
        return [state.job_id for state in states]

    def _run_batch(self, states, inputs: list[list[Path]], params: dict, token: str) -> None:
        try:
            for state, input_paths in zip(states, inputs):
                # A cancelled job ends immediately as CANCELLED inside _execute.
                self._execute(state, input_paths, params, token)
        finally:
            self.activity.finish(token)

    def _report_activity(self, state, activity_token: str) -> None:
        """Mirror job progress into the shared "Toolbox activity" panel.

        Batches report overall progress so the panel's ETA covers every file,
        not just the one currently running.
        """
        position = getattr(state, "batch_position", None)
        if not position:
            self.activity.update(activity_token, state.percent, state.status_text)
            return
        index, total = position
        overall = ((index - 1) * 100.0 + state.percent) / total
        self.activity.update(
            activity_token, overall, f"File {index} of {total} · {state.status_text}"
        )
