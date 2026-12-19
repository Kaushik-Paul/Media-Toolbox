"""Visual identity and persistent light/dark preference."""
from __future__ import annotations

import gradio as gr

THEME = gr.themes.Soft(
    primary_hue="indigo",
    secondary_hue="slate",
    neutral_hue="slate",
    font=[gr.themes.GoogleFont("Inter"), "system-ui", "sans-serif"],
    radius_size=gr.themes.sizes.radius_md,
).set(
    body_background_fill="*neutral_50",
    body_background_fill_dark="*neutral_950",
    block_radius="14px",
    block_border_width="1px",
    block_border_color="*neutral_200",
    block_border_color_dark="*neutral_800",
    block_background_fill_dark="*neutral_900",
    # Plain field titles read calmer than the Soft theme's tinted chips.
    block_title_background_fill="transparent",
    block_title_background_fill_dark="transparent",
    block_title_text_color="*neutral_700",
    block_title_text_color_dark="*neutral_200",
    block_title_padding="0",
    block_label_background_fill="transparent",
    block_label_background_fill_dark="transparent",
    block_label_text_color="*neutral_600",
    block_label_text_color_dark="*neutral_300",
    button_large_radius="10px",
    button_primary_background_fill="*primary_600",
    button_primary_background_fill_hover="*primary_500",
    button_primary_background_fill_dark="*primary_600",
    button_primary_background_fill_hover_dark="*primary_500",
)

CSS = """
/* Gradio SDK Spaces inject Hugging Face's floating repository badge into the
   application document. Keep custom-domain pages focused on the toolbox. */
#huggingface-space-header { display: none !important; }

/* Declared on the container (not :root) so the var() references resolve
   against Gradio's dark-mode values, which are set below :root. */
.gradio-container {
    --mt-accent: #6366f1;
    --mt-accent-2: #8b5cf6;
    --mt-success: #10b981;
    --mt-danger: #ef4444;
    --mt-card-radius: 14px;
    --mt-surface: var(--block-background-fill);
    --mt-subtle: var(--background-fill-secondary);
    --mt-border: var(--block-border-color, var(--border-color-primary));
    --mt-muted: var(--body-text-color-subdued);
}

.gradio-container { max-width: 1180px !important; margin: 0 auto !important; }
/* Flex items default to min-width:auto, so a wide table (History) would
   stretch the whole page on phones. Let it scroll inside its own box. */
.gradio-container { min-width: 0 !important; width: 100%; }
.gradio-container .main, .gradio-container .wrap, .gradio-container .contain, .gradio-container .tabs,
.gradio-container .tabitem, .gradio-container .table-wrap { min-width: 0 !important; max-width: 100%; }

/* ---------- Header ---------------------------------------------------- */
.app-header {
    display: flex; align-items: center; justify-content: space-between;
    gap: 1rem; padding: 0.35rem 0 0.15rem;
}
.app-brand { display: flex; align-items: center; gap: 0.8rem; min-width: 0; }
.app-logo {
    flex: 0 0 auto; width: 44px; height: 44px; border-radius: 12px;
    display: grid; place-items: center; color: #fff; font-size: 1.35rem;
    background: linear-gradient(135deg, var(--mt-accent), var(--mt-accent-2));
    box-shadow: 0 6px 18px -6px rgba(99, 102, 241, 0.65);
}
.app-header h1 {
    font-size: 1.55rem; font-weight: 800; letter-spacing: -0.02em;
    margin: 0; line-height: 1.15;
}
.app-header p { color: var(--mt-muted); margin: 0.1rem 0 0; font-size: 0.92rem; }
.app-header p a { color: var(--color-accent); }
.app-header-actions { flex: 0 0 auto; display: flex; gap: 0.5rem; }
#theme-toggle {
    border: 1px solid var(--mt-border); border-radius: 999px;
    padding: 0.45rem 0.85rem; background: var(--mt-surface);
    color: var(--body-text-color); cursor: pointer; font: inherit; font-size: 0.9rem;
    display: inline-flex; align-items: center; gap: 0.45rem;
    transition: border-color 0.15s ease, transform 0.15s ease;
}
#theme-toggle:hover { border-color: var(--color-accent); transform: translateY(-1px); }
.theme-toggle-icon { font-size: 1.1rem; line-height: 1; }

/* Hint text under section tabs ("Upload once, then ..."). */
.hint, .hint p { color: var(--mt-muted) !important; font-size: 0.92rem; margin: 0 !important; }

/* ---------- Tabs ------------------------------------------------------ */
/* Gradio collapses tabs that do not fit into a "..." menu, which hides most
   tools on phones. Its fit check measures the hidden copy of the labels, so
   zero-width copies make every tab render; the bar then wraps instead. */
.tab-container.visually-hidden button { font-size: 0 !important; padding: 0 !important; }
.tabs .overflow-menu { display: none !important; }
.tabs > .tab-wrapper { height: auto; padding-bottom: 0; }
.tabs > .tab-wrapper > .tab-container[role="tablist"] {
    height: auto; flex-wrap: wrap; gap: 0.35rem; overflow: visible;
}
.tabs > .tab-wrapper > .tab-container[role="tablist"]::after { display: none; }
.tabs > .tab-wrapper > .tab-container[role="tablist"] > button {
    height: auto; border-radius: 999px; padding: 0.45rem 0.95rem;
    font-size: 0.92rem; line-height: 1.2;
}
.tabs > .tab-wrapper > .tab-container[role="tablist"] > button.selected::after { display: none; }

/* Top-level sections: a segmented control. */
.main-tabs > .tab-wrapper > .tab-container[role="tablist"] {
    background: var(--mt-surface); border: 1px solid var(--mt-border);
    border-radius: 14px; padding: 0.3rem;
}
.main-tabs > .tab-wrapper > .tab-container[role="tablist"] > button {
    border-radius: 10px; font-weight: 600; padding: 0.55rem 1.1rem;
}
.main-tabs > .tab-wrapper > .tab-container[role="tablist"] > button.selected {
    color: #fff; background: linear-gradient(135deg, var(--mt-accent), var(--mt-accent-2));
    box-shadow: 0 4px 14px -6px rgba(99, 102, 241, 0.8);
}

/* Tools inside a section: pill chips. */
.tool-tabs > .tab-wrapper > .tab-container[role="tablist"] > button {
    border: 1px solid var(--mt-border); background: var(--mt-surface);
}
.tool-tabs > .tab-wrapper > .tab-container[role="tablist"] > button.selected {
    border-color: var(--color-accent); color: var(--color-accent);
    background: color-mix(in srgb, var(--mt-accent) 10%, transparent);
}

/* ---------- Upload + forms --------------------------------------------- */
/* Empty status slots (media info, job progress) should not leave a gap. */
.collapse-empty:has(.prose:empty) { display: none !important; }

.activity-actions, .url-fetch-actions { align-items: center; gap: 0.75rem; }
.activity-actions > *, .url-fetch-actions > * { margin: 0 !important; }
.activity-actions button, .url-fetch-actions input, .url-fetch-actions button { min-height: 42px; }

/* Gradio's full progress animation is positioned over every event output by
   default. URL fetches target only this reserved slot, keeping the file input,
   URL controls, and tool tabs stable while the remote file downloads. */
.url-fetch-progress { position: relative; isolation: isolate; min-height: 4.5rem; overflow: hidden; }

.run-row button.primary { min-height: 48px; font-size: 1.02rem; font-weight: 700; }

/* ---------- Cards ------------------------------------------------------ */
.media-info-card, .progress-wrap, .result-card, .error-card {
    border: 1px solid var(--mt-border);
    border-radius: var(--mt-card-radius);
    padding: 0.95rem 1.15rem;
    background: var(--mt-surface);
    font-size: 0.95rem;
    line-height: 1.55;
}
.media-info-card .dim, .result-card .dim, .error-card .dim { color: var(--mt-muted); }
.dim { color: var(--mt-muted); }

.progress-bar-outer {
    height: 12px; border-radius: 999px; overflow: hidden;
    background: color-mix(in srgb, var(--mt-accent) 14%, var(--mt-subtle));
}
.progress-bar-inner {
    height: 100%; border-radius: 999px;
    background: linear-gradient(90deg, var(--mt-accent), var(--mt-accent-2));
    transition: width 0.4s ease;
}
.progress-stats {
    display: flex; gap: 0.4rem 1.4rem; flex-wrap: wrap; margin-top: 0.55rem;
    font-size: 0.88rem; color: var(--mt-muted); font-variant-numeric: tabular-nums;
}
.activity-lanes { display: flex; flex-direction: column; gap: 0.5rem; }
.activity-status .activity-head { margin-bottom: 0.2rem; }
.activity-status .dim { font-size: 0.9rem; margin-bottom: 0.55rem; }
.activity-status .activity-bar { margin-top: 0.35rem; }

.result-card { border-left: 4px solid var(--mt-success); }
.result-title { font-size: 1.05rem; font-weight: 700; color: var(--mt-success); }
.result-stats {
    display: grid; grid-template-columns: repeat(auto-fill, minmax(120px, 1fr));
    gap: 0.6rem; margin: 0.7rem 0 0.3rem;
}
.result-stats .stat {
    display: flex; flex-direction: column; padding: 0.55rem 0.7rem;
    border-radius: 10px; background: color-mix(in srgb, var(--mt-accent) 7%, var(--mt-subtle));
}
.result-stats .stat b { font-size: 1.02rem; font-variant-numeric: tabular-nums; }
.result-stats .stat span { font-size: 0.78rem; color: var(--mt-muted); }

.expiry-note { font-size: 0.85rem; color: var(--mt-muted); }
.result-preview { display: block; max-width: 100%; max-height: 26rem; border-radius: 10px; margin-top: 0.8rem; }
.result-audio { display: block; width: 100%; margin-top: 0.35rem; }

.download-list { list-style: none; padding: 0 !important; margin: 0.8rem 0 0.35rem !important;
    display: flex; flex-direction: column; gap: 0.45rem; }
.download-list li { margin: 0 !important; display: flex; flex-wrap: wrap; align-items: center; gap: 0.5rem; }
.download-list a {
    display: inline-flex; align-items: center; gap: 0.4rem; max-width: 100%;
    padding: 0.5rem 0.9rem; border-radius: 10px; font-weight: 600; text-decoration: none !important;
    color: #fff !important; background: linear-gradient(135deg, var(--mt-accent), var(--mt-accent-2));
    overflow-wrap: anywhere;
}
.download-list a::before { content: "\\2193"; }
.download-list a:hover { filter: brightness(1.08); }
.copy-link {
    border: 1px solid var(--mt-border); border-radius: 8px; background: var(--mt-surface);
    color: var(--body-text-color); font: inherit; font-size: 0.82rem; cursor: pointer;
    padding: 0.3rem 0.65rem;
}
.copy-link:hover { border-color: var(--color-accent); color: var(--color-accent); }
.copy-link.copied { border-color: var(--mt-success); color: var(--mt-success); }

.delete-job { align-self: flex-end; width: auto !important; max-width: max-content;
    margin: 0.2rem 0.6rem 0.6rem auto !important;
    color: var(--mt-danger) !important; border: 1px solid color-mix(in srgb, var(--mt-danger) 45%, transparent) !important;
    background: var(--mt-surface) !important; }
.delete-job:hover { background: color-mix(in srgb, var(--mt-danger) 10%, var(--mt-surface)) !important; }

.error-card {
    border-color: color-mix(in srgb, var(--mt-danger) 55%, transparent);
    border-left: 4px solid var(--mt-danger);
    background: color-mix(in srgb, var(--mt-danger) 7%, var(--mt-surface));
}

/* ---------- Batches (several files, one job each) ---------------------- */
.batch-cards { display: flex; flex-direction: column; gap: 0.5rem; }
.batch-list { list-style: none; padding: 0 !important; margin: 0.8rem 0 0.35rem !important;
    display: flex; flex-direction: column; gap: 0.5rem; min-width: 0; }
.batch-row { margin: 0 !important; padding: 0.6rem 0.8rem; min-width: 0;
    border: 1px solid var(--mt-border); border-radius: 10px; background: var(--mt-subtle); }
.batch-row[data-status="running"], .batch-row[data-status="finalizing"] {
    border-color: color-mix(in srgb, var(--mt-accent) 55%, transparent); }
.batch-head { display: flex; justify-content: space-between; align-items: baseline; gap: 0.6rem; }
.batch-head b { min-width: 0; overflow-wrap: anywhere; }
.batch-badge { flex: none; font-size: 0.78rem; font-weight: 600; padding: 0.1rem 0.6rem;
    border-radius: 999px; color: var(--mt-muted);
    background: color-mix(in srgb, var(--mt-accent) 12%, transparent); }
.batch-row[data-status="running"] .batch-badge, .batch-row[data-status="finalizing"] .batch-badge {
    color: var(--mt-accent); }
.batch-row[data-status="completed"] .batch-badge { color: var(--mt-success);
    background: color-mix(in srgb, var(--mt-success) 14%, transparent); }
.batch-row[data-status="failed"] .batch-badge { color: var(--mt-danger);
    background: color-mix(in srgb, var(--mt-danger) 12%, transparent); }
.batch-row .dim { display: block; font-size: 0.86rem; }
.batch-row .progress-bar-outer { height: 6px; margin-top: 0.35rem; }
.batch-row .download-list { margin: 0.45rem 0 0 !important; }
.batch-row pre { white-space: pre-wrap; font-size: 0.78rem; }
.progress-wrap + .batch-list { margin-top: 0.6rem !important; }

/* ---------- Responsive ------------------------------------------------- */
@media (max-width: 900px) {
    .main-tabs > .tab-wrapper > .tab-container[role="tablist"] > button { padding: 0.5rem 0.85rem; }
}
@media (max-width: 640px) {
    .gradio-container { padding-left: 10px !important; padding-right: 10px !important; }
    .app-header { align-items: flex-start; }
    .app-logo { width: 38px; height: 38px; font-size: 1.15rem; border-radius: 10px; }
    .app-header h1 { font-size: 1.25rem; }
    .app-header p { font-size: 0.84rem; }
    .theme-toggle-label { display: none; }
    #theme-toggle { padding: 0.5rem 0.6rem; }
    .main-tabs > .tab-wrapper > .tab-container[role="tablist"] { display: grid;
        grid-template-columns: repeat(3, minmax(0, 1fr)); }
    .main-tabs > .tab-wrapper > .tab-container[role="tablist"] > button {
        justify-content: center; padding: 0.55rem 0.4rem; font-size: 0.88rem; }
    .tool-tabs > .tab-wrapper > .tab-container[role="tablist"] > button {
        padding: 0.4rem 0.75rem; font-size: 0.85rem; }
    .media-info-card, .progress-wrap, .result-card, .error-card { padding: 0.8rem 0.9rem; }
    .activity-actions, .url-fetch-actions { align-items: stretch; }
    .activity-actions > *, .url-fetch-actions > * { min-width: 100% !important; }
    .download-list a { flex: 1 1 100%; justify-content: center; }
}
"""

# Gradio selects its palette from the __theme query parameter. Persist the
# visitor's explicit choice and reload only when the palette actually changes.
THEME_JS = """
(() => {
    const storageKey = "media-toolbox-theme";
    const readSaved = () => {
        try { return localStorage.getItem(storageKey); } catch (_) { return null; }
    };
    const writeSaved = (value) => {
        try { localStorage.setItem(storageKey, value); } catch (_) {}
    };
    const systemTheme = () => window.matchMedia("(prefers-color-scheme: dark)").matches
        ? "dark" : "light";
    const url = new URL(window.location.href);
    const saved = readSaved();
    const desired = saved === "dark" || saved === "light" ? saved : systemTheme();
    if (url.searchParams.get("__theme") !== desired) {
        url.searchParams.set("__theme", desired);
        window.location.replace(url.toString());
        return;
    }

    const refreshLabel = () => {
        const label = document.querySelector("#theme-toggle .theme-toggle-label");
        const nextLabel = desired === "dark" ? "Light mode" : "Dark mode";
        // Avoid retriggering our own subtree observer forever. Assigning
        // textContent emits a childList mutation even when the value is the
        // same, which can starve Gradio's hydration loop.
        if (label && label.textContent !== nextLabel) label.textContent = nextLabel;
    };
    document.addEventListener("click", (event) => {
        const button = event.target.closest && event.target.closest("#theme-toggle");
        if (!button) return;
        event.preventDefault();
        const next = desired === "dark" ? "light" : "dark";
        writeSaved(next);
        const nextUrl = new URL(window.location.href);
        nextUrl.searchParams.set("__theme", next);
        window.location.replace(nextUrl.toString());
    }, true);

    // Copy-link buttons in result cards and history (rendered by gr.HTML).
    document.addEventListener("click", async (event) => {
        const button = event.target.closest && event.target.closest(".copy-link");
        if (!button) return;
        event.preventDefault();
        const link = new URL(button.dataset.href, window.location.href);
        link.search = "";  // drop ?__theme so the link is clean to share
        try {
            await navigator.clipboard.writeText(link.toString());
            button.textContent = "Copied!";
        } catch (_) {
            window.prompt("Copy this download link:", link.toString());
        }
        button.classList.add("copied");
        setTimeout(() => { button.textContent = "Copy link"; button.classList.remove("copied"); }, 1500);
    });

    // Mirror the visible job's progress in the browser tab title so it can be
    // followed from another tab; flag completion until the tab is viewed.
    const titlePrefix = /^(\\d+% · |✓ Done · )/;
    let baseTitle = document.title.replace(titlePrefix, "");
    let wasRunning = false;
    let doneUnseen = false;
    const refreshTitle = () => {
        if (!titlePrefix.test(document.title)) baseTitle = document.title;
        const running = [...document.querySelectorAll(".progress-wrap[data-state='running']")]
            .find((el) => el.offsetParent !== null);
        if (running) {
            wasRunning = true;
        } else if (wasRunning) {
            wasRunning = false;
            if (document.hidden) doneUnseen = true;
        }
        const next = running ? `${running.dataset.percent}% · ${baseTitle}`
            : doneUnseen ? `✓ Done · ${baseTitle}` : baseTitle;
        if (document.title !== next) document.title = next;
    };
    document.addEventListener("visibilitychange", () => {
        if (!document.hidden && doneUnseen) { doneUnseen = false; refreshTitle(); }
    });

    // Gradio patches existing progress markup in place, so watch the data-*
    // attributes as well as added/removed nodes.
    new MutationObserver(() => { refreshLabel(); refreshTitle(); })
        .observe(document.documentElement, {
            childList: true, subtree: true,
            attributes: true, attributeFilter: ["data-percent", "data-state"],
        });
    refreshLabel();
})();
"""
