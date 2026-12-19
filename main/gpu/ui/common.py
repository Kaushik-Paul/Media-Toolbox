"""Shared UI building blocks for the GPU Space.

Downloads and previews always go through the expiry-checked API routes
(``/api/jobs/{prefix}/download/{file_id}``); physical bucket paths are never
exposed to Gradio components (PLAN.md rule 29).
"""
from __future__ import annotations

import html
from pathlib import Path
from typing import NamedTuple

import gradio as gr

from core.models import MediaInfo
from core.remote_download import RemoteDownloadError, download_remote_media
from core.storage.retention import seconds_until
from core.time_utils import format_countdown, format_hms, format_size

from gpu.backend.job_manager import OperationError
from gpu.backend.services import get_services
from ui.components import OpUIBase, download_item_html


def download_url(prefix: str, file_id: str) -> str:
    return f"/api/jobs/{prefix}/download/{file_id}"


# ---------------------------------------------------------------------------
# Upload + probe
# ---------------------------------------------------------------------------


class UploadContext(NamedTuple):
    file: gr.File
    info: gr.HTML
    info_state: gr.State


def file_paths(file_value) -> list[Path]:
    if not file_value:
        return []
    values = file_value if isinstance(file_value, list) else [file_value]
    return [Path(v) for v in values if v]


def media_info_card(info: MediaInfo) -> str:
    e = html.escape
    parts = [
        "<div class='media-info-card'>",
        f"<b>{e(info.filename)}</b> <span class='dim'>{format_size(info.size)}"
        f" &middot; {format_hms(info.duration_seconds)} &middot; {e(info.format_name)}</span>",
    ]
    for s in info.streams_of("video"):
        fps = f" @ {s.fps:g} fps" if s.fps else ""
        parts.append(f"<br>Video: {e(s.codec_name)} {s.width or '?'}&times;{s.height or '?'}{fps}")
    for s in info.streams_of("audio"):
        ch = {1: "mono", 2: "stereo"}.get(s.channels or 0, f"{s.channels}ch" if s.channels else "")
        rate = f"{s.sample_rate} Hz" if s.sample_rate else ""
        parts.append(f"<br>Audio: {e(s.codec_name)} {rate} {ch}")
    parts.append("</div>")
    return "".join(parts)


def probe_upload(file_value):
    """gr.File change handler -> (info card HTML, state dict)."""
    paths = file_paths(file_value)
    if not paths:
        return "", {}
    services = get_services()
    try:
        info = services.probe.probe(paths[0])
    except Exception as exc:
        return (
            f"<div class='error-card'><b>Could not analyze this file.</b><br>"
            f"<span class='dim'>{html.escape(str(exc))[:300]}</span></div>",
            {},
        )
    state = {
        "filename": info.filename,
        "duration": info.duration_seconds,
        "has_video": info.has_video,
        "has_audio": info.has_audio,
    }
    return media_info_card(info), state


def upload_row(label: str = "Drop media here", file_types: list[str] | None = None) -> UploadContext:
    file_input = gr.File(label=label, file_count="single", file_types=file_types,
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
            return str(result.path), info, state, status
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


# ---------------------------------------------------------------------------
# Progress / error / result rendering
# ---------------------------------------------------------------------------


def error_html(message: str, details: str = "") -> str:
    detail_html = ""
    if details:
        detail_html = (
            f"<details style='margin-top:0.4rem'><summary>Technical details</summary>"
            f"<pre style='white-space:pre-wrap;font-size:0.78rem'>{html.escape(details[:3000])}</pre></details>"
        )
    return f"<div class='error-card'><b>{html.escape(message)}</b>{detail_html}</div>"


def _preview_html(prefix: str, output) -> str:
    url = download_url(prefix, output.id)
    name = html.escape(output.filename)
    if output.mime_type.startswith("video/"):
        return (f"<video controls preload='metadata' style='max-width:100%;border-radius:8px' "
                f"src='{url}'></video>")
    if output.mime_type.startswith("audio/"):
        return f"<div style='margin:0.3rem 0'><span class='dim'>{name}</span><br><audio controls src='{url}' style='width:100%'></audio></div>"
    if output.mime_type.startswith("image/"):
        return f"<img src='{url}' alt='{name}' style='max-width:100%;border-radius:8px'>"
    return ""


def result_card_html(state) -> str:
    res = state.result
    extra = "".join(
        f"<div class='stat'><b>{html.escape(str(v))}</b><span>{html.escape(str(k))}</span></div>"
        for k, v in (res.summary or {}).items()
    )
    remaining = format_countdown(seconds_until(res.expires_unix))
    downloads = "".join(
        download_item_html(download_url(res.prefix, o.id), o.filename, o.size)
        for o in res.outputs
    )
    previews = "".join(
        _preview_html(res.prefix, o)
        for o in res.outputs
        if o.mime_type.split("/")[0] in ("video", "image")
    )
    audio_previews = "".join(
        _preview_html(res.prefix, o) for o in res.outputs if o.mime_type.startswith("audio/")
    )
    return f"""
<div class='result-card'>
  <div class='result-title'>&#10003; Complete</div>
  <div class='result-stats'>
    <div class='stat'><b>{format_size(res.input_size)}</b><span>Input</span></div>
    <div class='stat'><b>{format_size(res.output_size)}</b><span>Output</span></div>
    <div class='stat'><b>{format_hms(res.processing_seconds)}</b><span>Processing time</span></div>
    {extra}
    <div class='stat'><b>{remaining}</b><span>Expires in</span></div>
  </div>
  {previews}
  {audio_previews}
  <ul class='download-list'>{downloads}</ul>
  <div class='expiry-note'>Links expire 24 hours after completion.</div>
</div>"""


# ---------------------------------------------------------------------------
# Operation scaffolding
# ---------------------------------------------------------------------------


class OpUI(OpUIBase):
    """Run/cancel/delete buttons plus polling wiring for one GPU operation."""

    error_types = (OperationError,)

    def __init__(self, run_label: str = "Run", auto_start: bool = True):
        self._build_controls(run_label, auto_start)
        self.progress = gr.HTML(value="", elem_classes=["collapse-empty"])
        with gr.Group(visible=False) as self.result_group:
            self.result_html = gr.HTML()
            self.delete_btn = gr.Button("Delete files now", variant="stop", size="sm",
                                        elem_classes=["delete-job"])
        self.job_state = gr.State({})

    def services(self):
        return get_services()

    def outputs(self) -> list:
        return [self.progress, self.result_group, self.result_html, self.job_state]

    def frame(self, progress, result_visible=False, result_html="", state_box=None, cmds=""):
        return (progress, gr.update(visible=result_visible), result_html,
                state_box if state_box is not None else {})

    def progress_frame(self, progress, state_box):
        return progress, gr.skip(), gr.skip(), state_box

    def result_outputs(self) -> list:
        return [self.result_group, self.result_html, self.job_state]

    def hidden_result(self) -> tuple:
        return gr.update(visible=False), "", {}

    def single_result(self, state) -> tuple[str, str]:
        return result_card_html(state), ""
