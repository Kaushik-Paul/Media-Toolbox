"""Application-wide controls shared by the CPU and GPU Spaces."""
from __future__ import annotations

import html
import time

import gradio as gr

from backend.services import get_services
from core.activity import ActivitySnapshot
from core.time_utils import format_hms
from ui.components import eta_html

ACTIVITY_REFRESH_SECONDS = 2.0


THEME_TOGGLE = """
<button id="theme-toggle" type="button" aria-label="Toggle light and dark mode">
  <span class="theme-toggle-icon" aria-hidden="true">◐</span>
  <span class="theme-toggle-label">Theme</span>
</button>
"""


def header_html(title: str, subtitle_html: str, logo: str = "▶") -> str:
    """App header bar: brand on the left, theme toggle on the right.

    ``subtitle_html`` is trusted markup built by the app (it may hold a link).
    """
    return (
        "<header class='app-header'>"
        "<div class='app-brand'>"
        f"<div class='app-logo' aria-hidden='true'>{html.escape(logo)}</div>"
        f"<div><h1>{html.escape(title)}</h1><p>{subtitle_html}</p></div>"
        "</div>"
        f"<div class='app-header-actions'>{THEME_TOGGLE}</div>"
        "</header>"
    )


def global_controls() -> None:
    """Toolbox activity / force cancellation (the theme toggle is in the header)."""
    with gr.Accordion("Toolbox activity / force cancel", open=False) as panel:
        gr.Markdown(
            "Only one upload or conversion can run at a time. This panel shows "
            "live progress and an estimated time remaining. Force cancel stops "
            "whatever is currently running."
        )
        with gr.Row(equal_height=True, elem_classes=["activity-actions"]):
            status_btn = gr.Button("Check activity", scale=1, min_width=180)
            cancel_btn = gr.Button(
                "Force cancel current", variant="stop", scale=1, min_width=220
            )
        status = gr.HTML()
        # Live refresh while something is running; switches itself off once the
        # toolbox is available again so idle pages make no background requests.
        refresh = gr.Timer(ACTIVITY_REFRESH_SECONDS, active=False)

        def _refresh() -> tuple[str, gr.Timer]:
            current = get_services().activity.snapshot()
            return _status_html(current), gr.Timer(active=current.busy)

        status_btn.click(fn=_refresh, inputs=[], outputs=[status, refresh], queue=False)
        # Opening the panel shows the current status without an extra click.
        panel.expand(fn=_refresh, inputs=[], outputs=[status, refresh],
                     queue=False, show_progress="hidden")
        refresh.tick(
            fn=_refresh, inputs=[], outputs=[status, refresh],
            queue=False, show_progress="hidden",
        )

        def _cancel() -> str:
            current = get_services().activity.cancel_current()
            if not current.busy:
                return "<div class='media-info-card'><b>Nothing is running.</b></div>"
            return (
                "<div class='media-info-card'><b>Cancellation requested:</b> "
                f"{html.escape(current.label or current.kind)}. The workspace will "
                "become available as soon as the active worker exits.</div>"
            )

        cancel_btn.click(fn=_cancel, inputs=[], outputs=[status], queue=False)


def _status_html(current: ActivitySnapshot) -> str:
    """Busy/available card with a progress bar, elapsed time, and ETA."""
    if not current.busy:
        return "<div class='media-info-card'><b>Available</b></div>"
    elapsed = max(0.0, time.time() - current.started_at)
    label = html.escape((current.label or current.kind).capitalize())
    detail = (
        f"<div class='dim'>{html.escape(current.detail)}</div>" if current.detail else ""
    )
    if current.percent is None:
        bar = ""
        progress = "Progress unavailable"
    else:
        pct = min(100.0, max(0.0, current.percent))
        bar = (
            "<div class='progress-bar-outer activity-bar'>"
            f"<div class='progress-bar-inner' style='width:{pct:.1f}%'></div></div>"
        )
        progress = f"{pct:.1f}%"
    eta = eta_html(current.percent, current.eta_seconds)
    return (
        "<div class='progress-wrap activity-status'>"
        f"<div class='activity-head'><b>Busy:</b> {label}</div>"
        f"{detail}{bar}"
        "<div class='progress-stats'>"
        f"<span><b>{progress}</b></span>"
        f"<span>{format_hms(elapsed)} elapsed</span>"
        f"{eta}"
        "</div></div>"
    )
