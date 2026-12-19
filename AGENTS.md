# AGENTS.md — Media Toolbox

Guidance for AI agents working in this repository.

## What this is

A personal media-processing system hosted on Hugging Face Spaces.
Hosted at **https://www.mediatoolbox.pp.ua/**.

- **CPU Space** (`media-toolbox-cpu`, Docker SDK): general FFmpeg operations.
  Lives in `main/`. **This is built and working.**
- **GPU Space** (`media-toolbox-gpu`, Gradio SDK + ZeroGPU): Whisper, Demucs,
  Real-ESRGAN. Lives in `main/gpu/`. **This is built and working.** It reuses the
  same manifest schema, bucket layout, and job-prefix convention.
- Shared private HF Storage Bucket (`media-toolbox`) mounted at
  `/data/media-bucket` exposes outputs for 24 hours. An hourly authenticated
  Cloud Run function physically removes folders after their encoded expiry.

## Repository layout

```text
AGENTS.md            # agent guidance — the single maintained source
CLAUDE.md            # only imports AGENTS.md (@AGENTS.md); don't add content
README.md            # single README (no Space frontmatter committed)
gradio_sdk.txt       # stash of both ready-to-paste frontmatter blocks (CPU/GPU)
Dockerfile.cpu       # CPU Docker source; deployed as root Dockerfile
requirements.cpu.txt # CPU Python dependencies
requirements.gpu.txt # GPU deps; deployed as root requirements.txt
packages.gpu.txt     # GPU apt deps; deployed as root packages.txt
.dockerignore
main/                # all CPU, GPU, and shared application logic
  app.py             # entrypoint: FastAPI + Gradio mounted at "/"
  scripts/deploy_space.py  # stages and deploys the selected CPU/GPU Space
  scripts/deploy_cleanup_function.py # deploys hourly GCP bucket cleanup
  cloud_cleanup/      # Cloud Run function source (HF server-side deletion)
  core/              # config, models, filenames, time_utils, media_types,
                     # manifests, storage/ (bucket + retention)
  backend/           # probe, capabilities, command_builder, ffmpeg_runner,
                     # security, job_manager, services (singletons), download (API)
  operations/        # one module per operation; registry in __init__.py
  ui/                # Gradio Blocks: app, theme, components, tools, history
  cleanup/cleanup.py # optional mounted-bucket cleanup utility
  gpu/               # the GPU Space application code (ZeroGPU)
    app.py            # entrypoint: FastAPI + Gradio; adds main/ to sys.path
    backend/          # config, job manager, pre/postprocessing, services
    models/           # whisper.py, demucs.py, realesrgan.py
    ui/               # common, transcription, stems, upscale, history, app
```

No tests directory — the user asked to keep the repo without tests. Verify
changes by running the app and driving operations manually instead.

## Run locally

```bash
python3 -m venv .venv && source .venv/bin/activate   # venv at REPO ROOT, never in main/
pip install -r requirements.cpu.txt
cd main && python app.py                             # http://127.0.0.1:7860
```

Without a mounted bucket, a dev bucket is created at `$WORK_DIR/bucket`.
Useful overrides: `WORK_DIR=/tmp/mt BUCKET_MOUNT=/tmp/mt-bucket`.

## Hard rules (non-negotiable)

1. Never `shell=True`, never `os.system`. FFmpeg commands are argument arrays
   built with `backend/command_builder.FFmpegCommandBuilder`.
2. FFprobe validates input after upload and output before persistence.
3. Outputs are written locally under `$WORK_DIR/<job_id>/`, verified, then moved
   into the bucket. Partial/cancelled outputs are never persisted.
4. Expiry is enforced at download time (`410 Gone`), not only by cleanup.
5. Bucket layout: `jobs/<expires_unix>_<job_id>/manifest.json + outputs`.
   Manifest schema: `core/models.py::JobManifest` (schema_version 1).
6. CPU concurrency defaults to 1 (`MAX_CONCURRENT_CPU_JOBS`); jobs queue.
7. Remote inputs must go through `core/remote_download.py`: HTTP(S) only,
   public IPs and ports 80/443 only, every redirect revalidated, streamed size
   cap, cancellation, and FFprobe validation. Never hand a URL to FFmpeg.
8. Advanced mode = validated FFmpeg *arguments* only (`backend/security.py`);
   the app always controls input/output filenames.
9. No SQL database, no Redis/Celery, no user accounts. The bucket is the
   persistence layer.
10. No secrets in source. Config via env vars — see `core/config.py::Settings`.
11. Shared-bucket privacy: the public CPU Space builds `BucketStorage` with
    `visible_sources={settings.source}`, so GPU-Space jobs act as missing (404)
    there. Never bypass storage to read the bucket directly. Every GPU FastAPI
    route that touches jobs needs `Depends(require_login)` (`main/gpu/app.py`),
    because Gradio's `auth_dependency` only guards Gradio's own routes.

## Conventions

- Business logic lives in `operations/`, never inside Gradio callbacks.
  Flow: UI → JobManager → operation module → command builder → FFmpegRunner.
- New operations: add `operations/foo.py` with
  `run(ctx: JobContext, inputs: list[Path], params: dict) -> OperationResult`,
  register it in `operations/__init__.py::OPERATIONS`, add a tab builder in
  `ui/tools.py` using `ui/components.py::OpUI` + `upload_row`, and wire it in
  `ui/app.py`.
- Batches: a shared upload with several files makes a single-input tool call
  `jobs.submit_batch()` (`backend/batch.py::BatchJobsMixin`, used by both job
  managers). One job per file, run sequentially under ONE job-lane lease;
  `submit()` is a batch of one. Job managers implement `_new_state()` and
  `_execute()` (which must never release the lease).
- Activity lanes (`core/activity.py`): the job lane runs one job/batch and
  queues the rest FIFO (`wait_begin`, never "busy"); the transfer lane allows
  one upload or URL download at a time alongside it (`begin` raises busy).
- Tool UIs subclass `ui/components.py::OpUIBase` (CPU `OpUI`, GPU
  `gpu/ui/common.py::OpUI`). Single-input tools follow a per-session run in
  `ui/tool_runs.py`; later uploads / "Add new files to queue" join it. Pass
  `OpUI(..., auto_start=False)` for multi-input tools (Merge, Subtitle
  Add/Burn, Concatenate); code reading a shared file value must accept a
  list (use `file_paths()`).
- Operations write to `ctx.out_dir` via `part_path_for()` +
  `finalize_output()` (probes then renames from `.part`).
- Use helpers in `operations/base.py` (scale/atempo/crop filters, codec maps,
  `require_encoder`) instead of re-deriving them.
- Check `ctx.capabilities` before using optional encoders/filters; hide
  unavailable choices in the UI (see `_codec_choices()` in `ui/tools.py`).
- Logging: structured, includes `job_id`/`operation`/`stage`; never log media
  contents or tokens.

## GPU Space conventions (main/gpu/)

- Reuses `main/core/*`, `main/backend/probe.py`, `main/backend/ffmpeg_runner.py`,
  and `main/ui/theme.py` via sys.path insertion in `main/gpu/app.py` — never
  copy them into `main/gpu/`.
- GPU work happens only inside `@gpu(duration=...)` functions
  (`main/gpu/backend/config.py` wraps `spaces.GPU`, no-op off ZeroGPU). Dynamic
  duration callables must take the same arguments as the decorated function.
- ZeroGPU runs each GPU function in a throwaway fork: load models in the MAIN
  process (`_get_pipeline()` / `_get_model()` called from `run()` before the
  GPU call) so forks inherit them. A model loaded inside the GPU function is
  reloaded on every call.
- torch/transformers/demucs imports stay lazy (inside functions) so the app
  boots with models disabled or deps missing.
- Downloads/previews go through the FastAPI expiry-checked routes, never
  `allowed_paths` on the bucket.
- No `main/gpu/README.md`, no GPU Dockerfile: the root README frontmatter is
  switched to the Gradio block for GPU deploys. The deploy helper maps root
  `requirements.gpu.txt` / `packages.gpu.txt` to the builder filenames.

## Git / PR workflow

- Split every problem statement into **multiple small, focused PRs**, never
  one big PR. One PR per logical step (e.g. code change, docs/README, agent
  guidance, deploy-script change), each independently reviewable and leaving
  `master` working.
- Per PR: branch off the latest `master` (never commit to `master` directly),
  make the change, run the relevant verification checklist steps below,
  commit, push, `gh pr create --base master`, then merge it yourself with
  `gh pr merge --merge --delete-branch`. Pull `master` before starting the
  next PR so stacked work builds on what was merged.
- Merging into `master` is pre-authorized for this repo — don't stop to ask
  before merging each PR. Only stop if verification fails or the merge
  conflicts.
- After the PRs for a task are merged, redeploy whichever Spaces the change
  affects (see Deployment). Shared code under `main/core`, `main/backend`, or
  `main/ui` affects **both** Spaces.

## Gradio 6 gotchas (this repo uses gradio>=6)

- `theme`/`css` are **not** `gr.Blocks()` constructor args anymore — they are
  passed to `gr.mount_gradio_app(...)` in `main/app.py`.
- `gr.Video`/`gr.Image` have no `show_download_button` parameter.
- `gr.File(type="filepath")` yields str path (single) or list[str] (multiple);
  the uploaded temp file keeps the original basename.
- Result files are served from the bucket mount via
  `mount_gradio_app(..., allowed_paths=[...])`.
- Gradio hides tabs that don't fit behind a "⋯" menu (most tools vanished on
  phones). `ui/theme.py` defeats this by zero-sizing the hidden measuring copy
  of the labels and wrapping the tab bar; keep `elem_classes` `main-tabs`
  (sections) / `tool-tabs` (tools) on new `gr.Tabs`.
- Custom CSS variables that reference Gradio's (`var(--block-...)`) must be
  declared on `.gradio-container`, not `:root`, or dark mode resolves the
  light values.
- Gradio patches `gr.HTML` output in place: a `MutationObserver` watching only
  `childList` misses progress updates — also observe the attributes you read.
- Listeners default to `trigger_mode="once"`: the browser silently drops a
  re-trigger while that listener's event is still running. Anything that must
  fire during a tool's run (run button, auto-start, upload probe) uses
  `trigger_mode="multiple"` (and `concurrency_limit=None` where a second event
  must run alongside the first).
- Polling generators should not re-send unchanged outputs: re-hiding the
  result group every poll raced the final "show result" update on the heavy
  GPU page. Use `OpUIBase.progress_frame()` (progress + state only).
- Flex items default to `min-width:auto`; wide content (History table) widened
  the whole page on phones until the container chain got `min-width:0`.
  Check `document.documentElement.scrollWidth` at 390px after layout changes.

## Verification checklist after changes

1. `python -m compileall app.py core backend operations ui cleanup` (from
   `main/`); for GPU changes, `python -m compileall main/gpu` from the repo root.
2. Boot: `cd main && ../.venv/bin/python app.py`, check startup diagnostics log
   (encoders detected, bucket connected). For the GPU Space:
   `.venv/bin/python main/gpu/app.py` from the repo root.
3. Generate synthetic media with FFmpeg lavfi (`testsrc2`, `sine`) and run the
   affected operation through `backend.services.init_services().jobs.submit(...)`.
4. Exercise the API: `/_health`, `/api/jobs`, download, delete.
   For UI changes, screenshot with headless Chrome at 1366/820/390px
   (`google-chrome --headless=new --screenshot=... --window-size=W,H URL`;
   add `--blink-settings=preferredColorScheme=0` for dark mode).
   The GPU app loads the repo `.env`; run it locally with
   `TOOLBOX_USERNAME= TOOLBOX_PASSWORD=` to skip the login page.
5. If storage/expiry changed: run `cleanup/cleanup.py --bucket <dir> --dry-run`
   then for real, twice (idempotency).

## Deployment

- The committed README carries no Space frontmatter: `deploy_space.py` reads
  `sdk:` from it and exits if missing. Before deploying, paste the matching
  block from `gradio_sdk.txt` at the top of README.md, deploy, then remove it.
- Use `main/scripts/deploy_space.py`: it stages the selected SDK package from
  git-visible files. CPU maps `Dockerfile.cpu` → root `Dockerfile`; GPU maps
  `requirements.gpu.txt` / `packages.gpu.txt` → root `requirements.txt` /
  `packages.txt` and excludes `main/gpu/` from CPU deploys. Each deploy makes
  the remote Space an exact mirror of the staged package and keeps the Space
  public.
  - `--dry-run` previews; `--create-bucket` provisions the shared private
    bucket and attaches it; `--attach-bucket` attaches an existing one.
  - Hardware defaults: `cpu-basic` (docker), `zero-a10g` (gradio).
  - Auth via `hf auth login` or `HF_TOKEN`.
- Attach private bucket at `/data/media-bucket` (read/write).
- Deploy the hourly expiry-based physical bucket cleanup with
  `python3 main/scripts/deploy_cleanup_function.py`. It targets `asia-south1`,
  invokes through an OIDC-authenticated Cloud Scheduler job, and deletes through
  the HF server-side bucket API without transferring media through Google.
