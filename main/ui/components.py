"""Shared UI building blocks: upload info card, progress, result card, wiring."""
from __future__ import annotations

import html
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
    current = next((s for s in states if not is_terminal(s) and s.status.value != "queued"), None)
    if current is not None and current.batch_position:
        index, total = current.batch_position
        # The running row below names the file; long names would crowd the bar.
        label = f"File {index} of {total}"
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


def button_states(running: bool) -> tuple:
    """(run button, cancel button) updates: Cancel replaces Run while a job runs."""
    return gr.update(visible=not running), gr.update(visible=running)


def with_button_state(frames, n_outputs: int):
    """Wrap a job-polling generator so Run/Cancel swap for its duration."""
    skip = [gr.skip()] * n_outputs
    yield (*skip, *button_states(True))
    for frame in frames:
        yield (*frame, gr.skip(), gr.skip())
    yield (*skip, *button_states(False))


AUTO_START_LABEL = "Start automatically when an upload finishes (applies these settings to every file)"

# Multi-input tools whose first slot legitimately takes several files.
JOIN_ALL_FILES = frozenset({"concatenate"})


def single_file_message(count: int) -> str:
    return (f"This tool works on one video at a time, but {count} files are uploaded. "
            "Remove the extra files first.")


def wire_auto_start(checkbox: gr.Checkbox, file: gr.File, run, inputs: list, outputs: list):
    """Run ``run`` (a Run-button generator) when ``file`` finishes uploading, if checked."""

    def _auto(enabled, *values):
        if not enabled:
            yield tuple(gr.skip() for _ in outputs)
            return
        yield from run(*values)

    return file.upload(fn=_auto, inputs=[checkbox, *inputs], outputs=outputs,
                       show_progress="hidden")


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


class OpUI:
    """Standard per-operation components and event wiring."""

    OUTPUTS_ORDER = (
        "progress", "result_group", "result_html", "result_files",
        "preview_video", "preview_audio", "preview_image", "cmd_md", "job_state",
    )

    def __init__(self, run_label: str = "Convert", auto_start: bool = True):
        """``auto_start`` offers "run when an upload finishes" (single-input tools)."""
        self.auto_start = (
            gr.Checkbox(False, label=AUTO_START_LABEL, elem_classes=["auto-start"])
            if auto_start else None
        )
        with gr.Row(elem_classes=["run-row"]):
            self.run_btn = gr.Button(run_label, variant="primary", scale=3)
            self.cancel_btn = gr.Button("Cancel", variant="stop", scale=1, visible=False)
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
        return [getattr(self, name) for name in self.OUTPUTS_ORDER]

    def wire(self, operation: str, file_components: list, param_components: dict[str, gr.Component]):
        services = get_services()
        param_keys = list(param_components.keys())
        inputs = list(file_components) + [param_components[k] for k in param_keys]

        outputs = self.outputs()
        all_outputs = outputs + [self.run_btn, self.cancel_btn]

        def _run(*values):
            file_values = values[: len(file_components)]
            params = dict(zip(param_keys, values[len(file_components):]))
            frames = self._dispatch(operation, file_values, params)
            yield from with_button_state(frames, len(outputs))

        event = self.run_btn.click(fn=_run, inputs=inputs, outputs=all_outputs)
        events = [event]
        if self.auto_start is not None:
            events.append(
                wire_auto_start(self.auto_start, file_components[0], _run, inputs, all_outputs)
            )

        def _cancel(state):
            cancel_tracked_jobs(services.jobs, state)
            # The cancelled generator never yields its final frame, so restore here.
            return (*button_states(False), error_html("Job cancelled."))

        self.cancel_btn.click(fn=_cancel, inputs=[self.job_state],
                              outputs=[self.run_btn, self.cancel_btn, self.progress],
                              cancels=events, queue=False)

        def _delete(state):
            delete_tracked_jobs(services.storage, state)
            return (
                gr.update(visible=False), gr.update(value=None),
                gr.update(visible=False, value=None), gr.update(visible=False, value=None),
                gr.update(visible=False, value=None), "", {},
            )

        self.delete_btn.click(
            fn=_delete,
            inputs=[self.job_state],
            outputs=[self.result_group, self.result_files, self.preview_video,
                     self.preview_audio, self.preview_image, self.result_html, self.job_state],
        )
        return event

    def _dispatch(self, operation: str, file_values, params: dict):
        """Route to a batch (several files, one input slot) or a single job."""
        groups = [file_paths(value) for value in file_values]
        primary = groups[0] if groups else []
        if len(groups) == 1 and len(primary) > 1:
            return self._execute_batch(operation, primary, params)
        if len(groups) > 1 and len(primary) > 1 and operation not in JOIN_ALL_FILES:
            return self._error_frames(single_file_message(len(primary)))
        return self._execute(operation, file_values, params)

    def _error_frames(self, message: str, details: str = ""):
        yield (error_html(message, details), gr.update(visible=False),
               "", None, *self._hidden_previews(), "", {})

    def _execute_batch(self, operation: str, paths: list[Path], params: dict):
        services = get_services()
        try:
            job_ids = services.jobs.submit_batch(operation, batch_items(paths), params)
        except OperationError as exc:
            yield from self._error_frames(str(exc), exc.details)
            return
        state_box = {"job_ids": job_ids}
        started = time.monotonic()
        eta = ProgressEta()
        states: list = []
        for states, done in poll_jobs(services.jobs, job_ids):
            if done:
                break
            percent = batch_percent(states)
            eta.observe(percent)
            yield (batch_progress_html(states, time.monotonic() - started, eta.eta_seconds()),
                   gr.update(visible=False), "", None, *self._hidden_previews(), "", state_box)
        completed = [s for s in states if s is not None and s.result]
        state_box["prefixes"] = [s.result.prefix for s in completed]
        cmds = ""
        if completed:
            cmds = "\n\n".join(f"```bash\n{c}\n```" for c in completed[0].result.command_previews)
        yield (batch_done_progress_html(states, time.monotonic() - started),
               gr.update(visible=True), batch_result_html(states), "",
               *self._hidden_previews(), cmds, state_box)

    def _execute(self, operation: str, file_values, params: dict):
        services = get_services()
        paths: list[Path] = []
        for value in file_values:
            paths.extend(file_paths(value))
        if not paths:
            yield (error_html("Upload a file first."), gr.update(visible=False),
                   "", None, *self._hidden_previews(), "", {})
            return
        original = paths[0].name
        try:
            job_id = services.jobs.submit(operation, paths, original, params)
        except OperationError as exc:
            yield (error_html(str(exc), exc.details), gr.update(visible=False),
                   "", None, *self._hidden_previews(), "", {})
            return

        started = time.monotonic()
        state_box = {"job_id": job_id}
        eta = ProgressEta()
        while True:
            state = services.jobs.get(job_id)
            if state is None:
                yield (error_html("Job state lost (server restarted?)."), gr.update(visible=False),
                       "", None, *self._hidden_previews(), "", state_box)
                return
            if state.status in (JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.CANCELLED):
                break
            eta.observe(state.percent)
            yield (
                progress_html(state.percent, state.status_text,
                              time.monotonic() - started, eta.eta_seconds()),
                gr.update(visible=False), "", None,
                *self._hidden_previews(), "", state_box,
            )
            time.sleep(0.5)

        if state.status == JobStatus.COMPLETED and state.result:
            state_box["prefix"] = state.result.prefix
            video, audio, image = self._hidden_previews()
            cmds = "\n\n".join(f"```bash\n{c}\n```" for c in state.result.command_previews)
            yield (
                progress_html(100, "Complete", time.monotonic() - started, done=True),
                gr.update(visible=True),
                result_card_html(state),
                "",
                video, audio, image,
                cmds,
                state_box,
            )
        elif state.status == JobStatus.CANCELLED:
            yield (error_html("Job cancelled."), gr.update(visible=False),
                   "", None, *self._hidden_previews(), "", state_box)
        else:
            yield (error_html(state.error or "Job failed.", state.error_details),
                   gr.update(visible=False), "", None, *self._hidden_previews(), "", state_box)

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
