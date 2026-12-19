"""Shared UI building blocks: upload info card, progress, result card, wiring."""
from __future__ import annotations

import html
import itertools
import time
from pathlib import Path
from typing import NamedTuple

import gradio as gr

from backend.batch import BatchItem
from backend.job_manager import JobStatus
from backend.services import get_services
from core.activity import ProgressEta
from core.models import MediaInfo
from core.remote_download import RemoteDownloadError, download_remote_media
from core.storage.retention import seconds_until
from core.time_utils import format_countdown, format_hms, format_size
from operations.base import OperationError
from ui import tool_runs

# ---------------------------------------------------------------------------
# Upload + probe
# ---------------------------------------------------------------------------


class UploadContext(NamedTuple):
    """A reusable upload component and its shared probe outputs."""

    file: gr.File
    info: gr.HTML
    info_state: gr.State


def file_paths(file_value) -> list[Path]:
    """Normalize a gr.File value (str | list | None) into Paths."""
    if not file_value:
        return []
    values = file_value if isinstance(file_value, list) else [file_value]
    return [Path(v) for v in values if v]


def media_info_card(info: MediaInfo) -> str:
    e = html.escape
    parts = [
        f"<div class='media-info-card'>",
        f"<b>{e(info.filename)}</b> <span class='dim'>{format_size(info.size)}"
        f" &middot; {format_hms(info.duration_seconds)} &middot; {e(info.format_name)}</span>",
    ]
    for s in info.streams_of("video"):
        fps = f" @ {s.fps:g} fps" if s.fps else ""
        pix = f" ({e(s.pix_fmt)})" if s.pix_fmt else ""
        parts.append(
            f"<br>Video: {e(s.codec_name)} {s.width or '?'}&times;{s.height or '?'}{fps}{pix}"
        )
    for s in info.streams_of("audio"):
        ch = {1: "mono", 2: "stereo"}.get(s.channels or 0, f"{s.channels}ch" if s.channels else "")
        rate = f"{s.sample_rate} Hz" if s.sample_rate else ""
        lang = f" [{e(s.language)}]" if s.language else ""
        parts.append(f"<br>Audio: {e(s.codec_name)} {rate} {ch}{lang}")
    subs = info.subtitle_streams
    if subs:
        labels = ", ".join(f"{s.language or 'und'} ({s.codec_name})" for s in subs)
        parts.append(f"<br>Subtitles: {e(labels)}")
    parts.append("</div>")
    return "".join(parts)


# Probing is fast, but cards for dozens of files would bury the tools below.
MAX_PROBED_CARDS = 10


def _probe_error_card(name: str, exc: Exception) -> str:
    return (
        f"<div class='error-card'><b>Could not analyze {html.escape(name)}.</b><br>"
        f"<span class='dim'>{html.escape(str(exc))[:300]}</span></div>"
    )


def probe_upload(file_value):
    """gr.File change handler -> (info card HTML, state dict).

    With several files, every file gets a card (up to ``MAX_PROBED_CARDS``)
    and the state describes the first file, which tools such as Crop and the
    subtitle stream picker use as their reference.
    """
    paths = file_paths(file_value)
    if not paths:
        return "", {}
    services = get_services()
    cards: list[str] = []
    state: dict = {}
    for index, path in enumerate(paths[:MAX_PROBED_CARDS]):
        try:
            info = services.probe.probe(path)
        except Exception as exc:
            cards.append(_probe_error_card(path.name, exc))
            continue
        cards.append(media_info_card(info))
        if index == 0:
            state = {
                "filename": info.filename,
                "duration": info.duration_seconds,
                "has_video": info.has_video,
                "has_audio": info.has_audio,
                "width": (info.primary_video.width if info.primary_video else None),
                "height": (info.primary_video.height if info.primary_video else None),
                "subtitles": [
                    {"index": i, "codec": s.codec_name, "language": s.language or "und"}
                    for i, s in enumerate(info.subtitle_streams)
                ],
            }
    if len(paths) == 1:
        return cards[0], state
    total = sum(p.stat().st_size for p in paths if p.exists())
    more = len(paths) - MAX_PROBED_CARDS
    hidden = f" ({more} more not shown)" if more > 0 else ""
    head = (
        f"<div class='media-info-card batch-head-card'><b>{len(paths)} files</b> "
        f"<span class='dim'>{format_size(total)} total{hidden}. Each tool runs "
        "every file as its own job, one after another.</span></div>"
    )
    state["file_count"] = len(paths)
    return "<div class='batch-cards'>" + head + "".join(cards) + "</div>", state


# ---------------------------------------------------------------------------
# Progress + result rendering
# ---------------------------------------------------------------------------


def eta_html(percent: float | None, eta_seconds: float | None) -> str:
    """Remaining-time label shared by tool progress bars and the activity panel."""
    if eta_seconds is not None:
        return f"<span>~{format_hms(eta_seconds)} remaining</span>"
    if percent is None:
        return ""
    # Jobs hold at 99% while the output is verified and persisted.
    if percent >= 99.0:
        return "<span>Finishing up</span>"
    return "<span>Estimating time remaining…</span>"


def progress_html(
    percent: float,
    status_text: str,
    elapsed: float | None = None,
    eta_seconds: float | None = None,
    done: bool = False,
) -> str:
    percent = max(0.0, min(100.0, percent))
    elapsed_txt = format_hms(elapsed) if elapsed else "-"
    eta = "" if done else eta_html(percent, eta_seconds)
    # data-* attributes let the page script mirror progress in the tab title.
    state = "done" if done else "running"
    return f"""
<div class='progress-wrap' data-percent='{percent:.0f}' data-state='{state}'>
  <div style='display:flex;justify-content:space-between;margin-bottom:0.4rem'>
    <b>{html.escape(status_text)}</b><span>{percent:.0f}%</span>
  </div>
  <div class='progress-bar-outer'><div class='progress-bar-inner' style='width:{percent:.1f}%'></div></div>
  <div class='progress-stats'><span>Elapsed: {elapsed_txt}</span>{eta}</div>
</div>"""


def download_item_html(url: str, filename: str, size: int) -> str:
    """One download row: download button, size, and a copy-link button."""
    return (
        f"<li><a href='{html.escape(url)}' download>{html.escape(filename)}</a>"
        f"<span class='dim'>{format_size(size)}</span>"
        f"<button type='button' class='copy-link' data-href='{html.escape(url)}'>"
        "Copy link</button></li>"
    )


def error_html(message: str, details: str = "") -> str:
    detail_html = ""
    if details:
        detail_html = (
            f"<details style='margin-top:0.4rem'><summary>Technical details</summary>"
            f"<pre style='white-space:pre-wrap;font-size:0.78rem'>{html.escape(details[:3000])}</pre></details>"
        )
    return f"<div class='error-card'><b>{html.escape(message)}</b>{detail_html}</div>"


def result_card_html(state) -> str:
    res = state.result
    reduction = ""
    if res.input_size:
        saved = (1 - res.output_size / res.input_size) * 100
        reduction = f"<div class='stat'><b>{saved:.1f}%</b><span>Reduction</span></div>"
    extra = "".join(
        f"<div class='stat'><b>{html.escape(str(v))}</b><span>{html.escape(str(k))}</span></div>"
        for k, v in (res.summary or {}).items()
    )
    remaining = format_countdown(seconds_until(res.expires_unix))
    downloads = "".join(
        download_item_html(f"/api/jobs/{res.prefix}/download/{o.id}", o.filename, o.size)
        for o in res.outputs
    )
    previews = []
    for output in res.outputs:
        url = f"/api/jobs/{res.prefix}/download/{output.id}"
        name = html.escape(output.filename)
        if output.mime_type.startswith("video/"):
            previews.append(
                f"<video controls preload='metadata' class='result-preview' src='{url}'></video>"
            )
        elif output.mime_type.startswith("audio/"):
            previews.append(
                f"<div><span class='dim'>{name}</span><audio controls preload='metadata' "
                f"class='result-audio' src='{url}'></audio></div>"
            )
        elif output.mime_type.startswith("image/"):
            previews.append(f"<img class='result-preview' src='{url}' alt='{name}'>")
    return f"""
<div class='result-card'>
  <div class='result-title'>&#10003; Complete</div>
  <div class='result-stats'>
    <div class='stat'><b>{format_size(res.input_size)}</b><span>Input</span></div>
    <div class='stat'><b>{format_size(res.output_size)}</b><span>Output</span></div>
    {reduction}
    <div class='stat'><b>{format_hms(res.processing_seconds)}</b><span>Processing time</span></div>
    {extra}
    <div class='stat'><b>{remaining}</b><span>Expires in</span></div>
  </div>
  {''.join(previews)}
  <ul class='download-list'>{downloads}</ul>
  <div class='expiry-note'>Downloads use byte-range streaming and expire with this job.</div>
</div>"""


# ---------------------------------------------------------------------------
# Batch rendering (shared with the GPU Space's AI tools)
# ---------------------------------------------------------------------------

_TERMINAL = ("completed", "failed", "cancelled")
_STATUS_LABELS = {
    "queued": "Queued",
    "running": "Running",
    "finalizing": "Saving",
    "completed": "Done",
    "failed": "Failed",
    "cancelled": "Cancelled",
}


def batch_items(paths: list[Path]) -> list[BatchItem]:
    """One job per uploaded file, named after the user's file."""
    return [BatchItem([path], path.name) for path in paths]


def is_terminal(state) -> bool:
    return state is None or state.status.value in _TERMINAL


def poll_jobs(jobs, job_ids: list[str], interval: float = 0.5):
    """Yield the jobs' current states until every one has finished."""
    while True:
        states = [jobs.get(job_id) for job_id in job_ids]
        done = all(is_terminal(state) for state in states)
        yield states, done
        if done:
            return
        time.sleep(interval)


def batch_percent(states) -> float:
    """Overall batch progress: finished files count as 100%."""
    if not states:
        return 0.0
    total = 0.0
    for state in states:
        total += 100.0 if is_terminal(state) else state.percent
    return total / len(states)


def _batch_row_html(state) -> str:
    if state is None:
        return ("<li class='batch-row' data-status='failed'><div class='batch-head'>"
                "<b>Unknown file</b><span class='batch-badge'>Failed</span></div>"
                "<span class='dim'>Job state lost (server restarted?).</span></li>")
    status = state.status.value
    name = html.escape(state.original_filename or state.job_id[:8])
    body = ""
    if status == "completed" and state.result:
        res = state.result
        downloads = "".join(
            download_item_html(f"/api/jobs/{res.prefix}/download/{o.id}", o.filename, o.size)
            for o in res.outputs
        )
        body = (f"<span class='dim'>{format_size(res.input_size)} &rarr; "
                f"{format_size(res.output_size)} in {format_hms(res.processing_seconds)}</span>"
                f"<ul class='download-list'>{downloads}</ul>")
    elif status == "failed":
        details = ""
        if state.error_details:
            details = (f"<details><summary>Technical details</summary><pre>"
                       f"{html.escape(state.error_details[:2000])}</pre></details>")
        body = f"<span class='dim'>{html.escape(state.error or 'Job failed.')}</span>{details}"
    elif status in ("running", "finalizing"):
        pct = max(0.0, min(100.0, state.percent))
        body = (f"<span class='dim'>{pct:.0f}% &middot; {html.escape(state.status_text)}</span>"
                "<div class='progress-bar-outer'>"
                f"<div class='progress-bar-inner' style='width:{pct:.1f}%'></div></div>")
    return (f"<li class='batch-row' data-status='{status}'><div class='batch-head'>"
            f"<b>{name}</b><span class='batch-badge'>{_STATUS_LABELS.get(status, status)}</span>"
            f"</div>{body}</li>")


def batch_list_html(states) -> str:
    return "<ul class='batch-list'>" + "".join(_batch_row_html(s) for s in states) + "</ul>"


def batch_progress_html(states, elapsed: float, eta_seconds: float | None) -> str:
    """Overall progress bar plus one live row per file."""
    finished = sum(1 for s in states if is_terminal(s))
    running = [i for i, s in enumerate(states)
               if not is_terminal(s) and s.status.value != "queued"]
    if running:
        # The running row below names the file; long names would crowd the bar.
        label = f"File {running[0] + 1} of {len(states)}"
    else:
        label = f"{finished} of {len(states)} files finished"
    return (progress_html(batch_percent(states), label, elapsed, eta_seconds)
            + batch_list_html(states))


def batch_done_progress_html(states, elapsed: float) -> str:
    ok = sum(1 for s in states if s is not None and s.status.value == "completed")
    return progress_html(100, f"Batch finished: {ok} of {len(states)} files done",
                         elapsed, done=True)


def batch_result_html(states) -> str:
    """Summary card for a finished batch, with every file's downloads."""
    done = [s for s in states if s is not None and s.status.value == "completed" and s.result]
    if not done:
        return ("<div class='error-card'><b>No file in this batch finished.</b>"
                + batch_list_html(states) + "</div>")
    input_size = sum(s.result.input_size for s in done)
    output_size = sum(s.result.output_size for s in done)
    reduction = ""
    if input_size:
        saved = (1 - output_size / input_size) * 100
        reduction = f"<div class='stat'><b>{saved:.1f}%</b><span>Reduction</span></div>"
    seconds = sum(s.result.processing_seconds for s in done)
    remaining = format_countdown(seconds_until(min(s.result.expires_unix for s in done)))
    title = (f"&#10003; Batch complete: all {len(states)} files" if len(done) == len(states)
             else f"&#9888; Batch finished: {len(done)} of {len(states)} files done")
    return f"""
<div class='result-card'>
  <div class='result-title'>{title}</div>
  <div class='result-stats'>
    <div class='stat'><b>{format_size(input_size)}</b><span>Input total</span></div>
    <div class='stat'><b>{format_size(output_size)}</b><span>Output total</span></div>
    {reduction}
    <div class='stat'><b>{format_hms(seconds)}</b><span>Processing time</span></div>
    <div class='stat'><b>{remaining}</b><span>First expiry in</span></div>
  </div>
  {batch_list_html(states)}
  <div class='expiry-note'>Every file is its own job in History and expires 24 hours after it finished.</div>
</div>"""


# ---------------------------------------------------------------------------
# Operation scaffolding
# ---------------------------------------------------------------------------


QUEUE_MORE_LABEL = "Add new files to queue"
AUTO_START_LABEL = "Start automatically when an upload finishes (applies these settings to every file)"

# Multi-input tools whose first slot legitimately takes several files.
JOIN_ALL_FILES = frozenset({"concatenate"})


def button_states(running: bool, run_label: str | None = None) -> tuple:
    """(run button, cancel button) updates while a job runs.

    With ``run_label`` (single-input tools) the run button stays visible as
    "Add new files to queue"; otherwise Cancel replaces it.
    """
    cancel = gr.update(visible=running)
    if run_label is None:
        return gr.update(visible=not running), cancel
    if running:
        return gr.update(value=QUEUE_MORE_LABEL, variant="secondary", visible=True), cancel
    return gr.update(value=run_label, variant="primary", visible=True), cancel


def with_button_state(frames, n_outputs: int, run_label: str | None = None):
    """Wrap a job-polling generator so the run/cancel buttons track its duration."""
    skip = [gr.skip()] * n_outputs
    yield (*skip, *button_states(True, run_label))
    for frame in frames:
        yield (*frame, gr.skip(), gr.skip())
    yield (*skip, *button_states(False, run_label))


def single_file_message(count: int) -> str:
    return (f"This tool works on one video at a time, but {count} files are uploaded. "
            "Remove the extra files first.")


def cancel_tracked_jobs(jobs, state) -> None:
    """Cancel the job (or every job of the batch) a tool's state tracks."""
    if not state:
        return
    for job_id in state.get("job_ids") or ([state["job_id"]] if state.get("job_id") else []):
        jobs.cancel(job_id)


def delete_tracked_jobs(storage, state) -> None:
    """Delete the stored result(s) a tool's state tracks."""
    if not state:
        return
    for prefix in state.get("prefixes") or ([state["prefix"]] if state.get("prefix") else []):
        storage.delete_job(prefix)


class OpUIBase:
    """Run / cancel / auto-start wiring shared by the CPU and GPU tool UIs.

    Single-input tools follow a per-session *run* (``ui/tool_runs.py``): new
    uploads (auto-start) or "Add new files to queue" join the running list.
    Subclasses build their output components and implement ``services``,
    ``frame``, ``hidden_result``, and ``single_result``.
    """

    error_types: tuple[type[Exception], ...] = (OperationError,)
    _counter = itertools.count()

    def _build_controls(self, run_label: str, auto_start: bool) -> None:
        self.run_label = run_label
        self.tool_key = f"tool-{next(OpUIBase._counter)}"
        self.auto_start = (
            gr.Checkbox(False, label=AUTO_START_LABEL, elem_classes=["auto-start"])
            if auto_start else None
        )
        with gr.Row(elem_classes=["run-row"]):
            self.run_btn = gr.Button(run_label, variant="primary", scale=3)
            self.cancel_btn = gr.Button("Cancel", variant="stop", scale=1, visible=False)

    # -- subclass hooks --------------------------------------------------------

    def services(self):
        return get_services()

    def outputs(self) -> list:
        raise NotImplementedError

    def frame(self, progress: str, result_visible: bool = False, result_html: str = "",
              state_box: dict | None = None, cmds: str = "") -> tuple:
        raise NotImplementedError

    def progress_frame(self, progress: str, state_box: dict) -> tuple:
        """Update only the progress and state; leave the result area untouched.

        Re-sending "hide result" every poll raced the final "show result"
        update on heavy pages, so polls after the first frame use this.
        """
        raise NotImplementedError

    def hidden_result(self) -> tuple:
        """Outputs of the Delete handler: hide and clear the result area."""
        raise NotImplementedError

    def result_outputs(self) -> list:
        raise NotImplementedError

    def single_result(self, state) -> tuple[str, str]:
        """(result card HTML, command preview markdown) for one finished job."""
        raise NotImplementedError

    # -- wiring ----------------------------------------------------------------

    def wire(self, operation, file_components: list, param_components: dict[str, gr.Component]):
        """operation: fixed name, or callable(params) -> name for mode-dispatched tools."""
        services = self.services()
        param_keys = list(param_components.keys())
        inputs = list(file_components) + [param_components[k] for k in param_keys]
        outputs = self.outputs()
        all_outputs = outputs + [self.run_btn, self.cancel_btn]
        skip_all = tuple(gr.skip() for _ in all_outputs)
        single_input = len(file_components) == 1
        label = self.run_label if single_input else None

        def _split(values):
            params = dict(zip(param_keys, values[len(file_components):]))
            op_name = operation(params) if callable(operation) else operation
            return values[: len(file_components)], params, op_name

        def _run(request: gr.Request, *values):
            file_values, params, op_name = _split(values)
            if not single_input:
                yield from with_button_state(
                    self._dispatch_multi(op_name, file_values, params), len(outputs))
                return
            key = tool_runs.run_key(request, self.tool_key)
            yield from self._submit_and_follow(
                key, op_name, file_paths(file_values[0]), params, skip_all)

        # The same listener must be able to fire again while its first event
        # still follows the run: the browser defaults to trigger_mode="once"
        # (drops re-triggers) and the queue to one event per listener. A second
        # trigger joins the active run and returns immediately.
        events = [self.run_btn.click(fn=_run, inputs=inputs, outputs=all_outputs,
                                     concurrency_limit=None, trigger_mode="multiple")]

        if self.auto_start is not None and single_input:
            def _auto(request: gr.Request, enabled, *values):
                file_values, params, op_name = _split(values)
                key = tool_runs.run_key(request, self.tool_key)
                # Always record the upload so only files added later count as new.
                fresh = tool_runs.new_uploads(key, file_paths(file_values[0]))
                if not enabled or not fresh:
                    yield skip_all
                    return
                yield from self._submit_and_follow(key, op_name, fresh, params, skip_all)

            events.append(file_components[0].upload(
                fn=_auto, inputs=[self.auto_start, *inputs], outputs=all_outputs,
                show_progress="hidden", concurrency_limit=None, trigger_mode="multiple",
            ))

        def _cancel(request: gr.Request, state):
            for job_id in tool_runs.release(tool_runs.run_key(request, self.tool_key)):
                services.jobs.cancel(job_id)
            cancel_tracked_jobs(services.jobs, state)
            # The cancelled generator never yields its final frame, so restore here.
            return (*button_states(False, label), error_html("Job cancelled."))

        self.cancel_btn.click(fn=_cancel, inputs=[self.job_state],
                              outputs=[self.run_btn, self.cancel_btn, self.progress],
                              cancels=events, queue=False)

        def _delete(state):
            delete_tracked_jobs(services.storage, state)
            return self.hidden_result()

        self.delete_btn.click(fn=_delete, inputs=[self.job_state],
                              outputs=self.result_outputs())
        return events[0]

    # -- execution -------------------------------------------------------------

    def _error_frames(self, message: str, details: str = ""):
        yield self.frame(error_html(message, details), state_box={})

    def _submit_and_follow(self, key, operation: str, paths: list[Path], params: dict, skip_all):
        """Start a run for ``paths``, or add them to the tool's active run."""
        n_outputs = len(skip_all) - 2
        services = self.services()
        active = tool_runs.is_active(key)
        if not paths:
            if active:
                gr.Info("No new files to add. Upload more files first.")
                yield skip_all
            else:
                yield from with_button_state(
                    self._error_frames("Upload a file first."), n_outputs, self.run_label)
            return

        def _submit(batch_paths: list[Path]) -> list[str]:
            return services.jobs.submit_batch(operation, batch_items(batch_paths), params)

        try:
            run, owner, added = tool_runs.start_or_join(key, paths, _submit)
        except self.error_types as exc:
            if active:
                gr.Warning(str(exc))
                yield skip_all
            else:
                yield from with_button_state(
                    self._error_frames(str(exc), getattr(exc, "details", "")),
                    n_outputs, self.run_label)
            return
        if not owner:
            if added:
                gr.Info(f"Added {len(added)} file{'s' if len(added) != 1 else ''} to the queue.")
            else:
                gr.Info("Those files are already in the queue.")
            yield skip_all
            return
        yield from with_button_state(self._follow(key, run), n_outputs, self.run_label)

    def _follow(self, key, run):
        services = self.services()
        started = time.monotonic()
        eta = ProgressEta()
        count = 0
        first = True
        job_ids: list[str] = []
        states: list = []
        for job_ids, states, done in tool_runs.follow(key, run, services.jobs):
            if done:
                break
            if len(states) != count:
                # Files joined: the overall percent jumps, so restart the estimate.
                count = len(states)
                eta.reset()
            box = {"job_ids": job_ids}
            elapsed = time.monotonic() - started
            if len(states) == 1:
                state = states[0]
                eta.observe(state.percent)
                progress = progress_html(state.percent, state.status_text, elapsed,
                                         eta.eta_seconds())
            else:
                eta.observe(batch_percent(states))
                progress = batch_progress_html(states, elapsed, eta.eta_seconds())
            yield self.frame(progress, state_box=box) if first else self.progress_frame(progress, box)
            first = False
        elapsed = time.monotonic() - started
        box = {"job_ids": job_ids,
               "prefixes": [s.result.prefix for s in states if s is not None and s.result]}
        if len(states) == 1:
            yield self._single_final(states[0], elapsed, box)
            return
        completed = [s for s in states if s is not None and s.result]
        cmds = ""
        if completed and getattr(completed[0].result, "command_previews", None):
            cmds = "\n\n".join(f"```bash\n{c}\n```" for c in completed[0].result.command_previews)
        yield self.frame(batch_done_progress_html(states, elapsed), True,
                         batch_result_html(states), box, cmds)

    def _single_final(self, state, elapsed: float, box: dict) -> tuple:
        if state is None:
            return self.frame(error_html("Job state lost (server restarted?)."), state_box=box)
        if state.status.value == "completed" and state.result:
            box["prefix"] = state.result.prefix
            card, cmds = self.single_result(state)
            return self.frame(progress_html(100, "Complete", elapsed, done=True),
                              True, card, box, cmds)
        if state.status.value == "cancelled":
            return self.frame(error_html("Job cancelled."), state_box=box)
        return self.frame(error_html(state.error or "Job failed.", state.error_details),
                          state_box=box)

    def _dispatch_multi(self, operation: str, file_values, params: dict):
        """Multi-input tools (Merge, Concatenate, Subtitle Add/Burn): one job."""
        groups = [file_paths(value) for value in file_values]
        primary = groups[0] if groups else []
        if len(primary) > 1 and operation not in JOIN_ALL_FILES:
            yield from self._error_frames(single_file_message(len(primary)))
            return
        paths = [p for group in groups for p in group]
        if not paths:
            yield from self._error_frames("Upload a file first.")
            return
        services = self.services()
        try:
            job_id = services.jobs.submit(operation, paths, paths[0].name, params)
        except self.error_types as exc:
            yield from self._error_frames(str(exc), getattr(exc, "details", ""))
            return
        started = time.monotonic()
        box = {"job_ids": [job_id]}
        eta = ProgressEta()
        states: list = []
        first = True
        for _, states, done in poll_jobs_with_ids(services.jobs, [job_id]):
            if done:
                break
            eta.observe(states[0].percent)
            progress = progress_html(states[0].percent, states[0].status_text,
                                     time.monotonic() - started, eta.eta_seconds())
            yield self.frame(progress, state_box=box) if first else self.progress_frame(progress, box)
            first = False
        yield self._single_final(states[0], time.monotonic() - started, box)


def poll_jobs_with_ids(jobs, job_ids: list[str], interval: float = 0.5):
    for states, done in poll_jobs(jobs, job_ids, interval):
        yield job_ids, states, done


class OpUI(OpUIBase):
    """Standard per-operation components for the shared FFmpeg tools."""

    def __init__(self, run_label: str = "Convert", auto_start: bool = True):
        """``auto_start`` offers "run when an upload finishes" (single-input tools)."""
        self._build_controls(run_label, auto_start)
        self.progress = gr.HTML(value="", elem_classes=["collapse-empty"])
        with gr.Group(visible=False) as self.result_group:
            self.result_html = gr.HTML()
            self.preview_video = gr.Video(visible=False, label="Preview")
            self.preview_audio = gr.Audio(visible=False, label="Preview")
            self.preview_image = gr.Image(visible=False, label="Preview")
            self.result_files = gr.HTML()
            with gr.Accordion("Advanced details", open=False):
                self.cmd_md = gr.Markdown()
            self.delete_btn = gr.Button("Delete files now", variant="stop", size="sm",
                                        elem_classes=["delete-job"])
        self.job_state = gr.State({})

    def outputs(self) -> list:
        return [self.progress, self.result_group, self.result_html, self.result_files,
                self.preview_video, self.preview_audio, self.preview_image,
                self.cmd_md, self.job_state]

    def frame(self, progress, result_visible=False, result_html="", state_box=None, cmds=""):
        return (progress, gr.update(visible=result_visible), result_html, "",
                *self._hidden_previews(), cmds, state_box if state_box is not None else {})

    def progress_frame(self, progress, state_box):
        skip = gr.skip()
        return (progress, skip, skip, skip, skip, skip, skip, skip, state_box)

    def result_outputs(self) -> list:
        return [self.result_group, self.result_files, self.preview_video,
                self.preview_audio, self.preview_image, self.result_html, self.job_state]

    def hidden_result(self) -> tuple:
        return (gr.update(visible=False), gr.update(value=None),
                gr.update(visible=False, value=None), gr.update(visible=False, value=None),
                gr.update(visible=False, value=None), "", {})

    def single_result(self, state) -> tuple[str, str]:
        cmds = "\n\n".join(f"```bash\n{c}\n```" for c in state.result.command_previews)
        return result_card_html(state), cmds

    @staticmethod
    def _hidden_previews():
        return (
            gr.update(visible=False, value=None),
            gr.update(visible=False, value=None),
            gr.update(visible=False, value=None),
        )


def upload_row(label: str = "Drop media here", file_types: list[str] | None = None,
               file_count: str = "single") -> UploadContext:
    """Local upload or secure URL fetch plus automatic FFprobe validation."""
    file_input = gr.File(label=label, file_count=file_count, file_types=file_types,
                         type="filepath", height=170, elem_classes=["upload-zone"])
    with gr.Accordion("Or fetch from a public URL", open=False):
        gr.Markdown(
            "Supports direct media URLs and public Google Drive, OneDrive, or "
            "SharePoint file links. Private/local network addresses are blocked."
        )
        with gr.Row(equal_height=True, elem_classes=["url-fetch-actions"]):
            source_url = gr.Textbox(
                label="Media URL",
                placeholder="Paste media URL",
                show_label=False,
                max_lines=1,
                scale=4,
                min_width=300,
            )
            fetch_button = gr.Button(
                "Fetch URL", variant="secondary", scale=1, min_width=160
            )
        fetch_status = gr.HTML(elem_classes=["url-fetch-progress"])
    info_html = gr.HTML(elem_classes=["collapse-empty"])
    info_state = gr.State({})
    file_input.upload(
        fn=probe_upload,
        inputs=[file_input],
        outputs=[info_html, info_state],
        show_progress="minimal",
        # Uploads can now arrive while a tool's run is in progress; the default
        # trigger_mode="once" silently dropped the probe for those.
        trigger_mode="multiple",
    )
    file_input.clear(
        fn=lambda: ("", {}),
        inputs=[],
        outputs=[info_html, info_state],
        queue=False,
        show_progress="hidden",
    )

    def _fetch(url: str, progress=gr.Progress()):
        services = get_services()

        def _progress(downloaded: int, expected: int | None) -> None:
            if expected:
                progress(min(1.0, downloaded / expected), desc="Downloading from URL")
            else:
                progress(0, desc=f"Downloaded {format_size(downloaded)}")

        try:
            result = download_remote_media(
                url,
                services.settings.work_dir,
                int(services.settings.max_input_size_gb * (1024 ** 3)),
                services.activity,
                _progress,
            )
            info, state = probe_upload(str(result.path))
            status = (
                "<div class='media-info-card'><b>URL download complete.</b> "
                f"<span class='dim'>{format_size(result.size)}</span></div>"
            )
            value = [str(result.path)] if file_count == "multiple" else str(result.path)
            return value, info, state, status
        except RemoteDownloadError as exc:
            return None, "", {}, error_html(str(exc))
        except Exception as exc:  # noqa: BLE001 - concise user-facing boundary
            return None, "", {}, error_html("Could not download this URL.", str(exc))

    fetch_button.click(
        fn=_fetch,
        inputs=[source_url],
        outputs=[file_input, info_html, info_state, fetch_status],
        show_progress_on=[fetch_status],
    )
    return UploadContext(file_input, info_html, info_state)
