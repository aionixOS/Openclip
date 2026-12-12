"""
api.py — FastAPI application for OpenClip.

😂 Seriously, are you going to read this full !

This is the main entry-point for the backend.  It wires together the
database, downloader, clipper, transcriber, LLM, and settings modules
behind a REST + WebSocket API that the Next.js frontend consumes.

Pipeline stages (v2.0 — AI-powered):
    1. **Download**     — yt-dlp fetches the YouTube video.
    2. **Transcribe**   — YouTube captions or local Whisper.
    3. **Analyze**      — LLM suggests 5-8 best clip timestamps.
    4. **Cut clips**    — FFmpeg stream-copy at LLM timestamps.
    5. **Save**         — clip records persisted to SQLite.

Architecture notes:
    • ``_ws_connections`` is a dict mapping ``project_id`` to a *set* of
      connected ``WebSocket`` objects.  The background task iterates
      over this set to broadcast progress.
    • All DB calls are ``await``-ed because ``database.py`` uses
      ``aiosqlite``.
    • The download, FFmpeg, and Whisper work is CPU/IO-bound, so it is
      run inside ``asyncio.to_thread`` to avoid blocking the event loop.
"""

import os
import re
import json
import asyncio
import shutil
import logging
from typing import Optional

from fastapi import (  # type: ignore
    Depends,
    FastAPI,
    WebSocket,
    WebSocketDisconnect,
    HTTPException,
    Request,
    BackgroundTasks,
)
from fastapi import Request  # type: ignore
from fastapi.responses import JSONResponse, RedirectResponse  # type: ignore
from fastapi.staticfiles import StaticFiles  # type: ignore
from fastapi.middleware.cors import CORSMiddleware  # type: ignore
from pydantic import BaseModel  # type: ignore
from dotenv import load_dotenv  # type: ignore

load_dotenv()

import ffbin  # type: ignore

# Make sure ffmpeg is on PATH for libraries that call it by name (e.g. Whisper):
# the in-app installer's folder first, plus wherever ffbin found ffmpeg.
_ffmpeg_dirs = [ffbin.LOCAL_FFMPEG_DIR]
if ffbin.find_ffmpeg():
    _ffmpeg_dirs.append(ffbin.ffmpeg_dir())
os.environ["PATH"] = os.pathsep.join(_ffmpeg_dirs + [os.environ.get("PATH", "")])

# Internal modules
import database  # type: ignore
import downloader  # type: ignore
import clipper  # type: ignore
import transcriber  # type: ignore
import llm  # type: ignore
import reframer # type: ignore
import captioner # type: ignore
import settings as settings_mod  # type: ignore
import library  # type: ignore
import engagement  # type: ignore
import production  # type: ignore
import copywriter  # type: ignore
import shorts  # type: ignore
import strategies  # type: ignore
import publisher  # type: ignore
import security  # type: ignore
import render  # type: ignore
import effects  # type: ignore
import learning  # type: ignore
import qa  # type: ignore
import frames_review  # type: ignore
import originals  # type: ignore
import instagram  # type: ignore
import trends  # type: ignore
import research  # type: ignore
import style_library  # type: ignore
import ingest  # type: ignore
import json
import numpy as np
import uuid
import subprocess
import system_setup  # type: ignore

import logging

security.setup_logging()  # INFO, secrets redacted from every message and from uvicorn's access/error logs
logger = logging.getLogger(__name__)
# these libraries are chatty even at INFO; google*/oauthlib are also dropped below WARNING by security.RedactTokens
for _noisy in ("aiosqlite", "httpcore", "httpx", "httpx2", "multipart", "requests_oauthlib", "oauthlib", "google_auth_oauthlib",
               "googleapiclient", "google.auth", "urllib3"):
    logging.getLogger(_noisy).setLevel(logging.WARNING)

# ---------------------------------------------------------------------------
# App setup
# ---------------------------------------------------------------------------

_docs = os.getenv("OPENCLIP_DOCS") == "1"
app = FastAPI(
    title="OpenClip API",
    description="Local-first video clipping engine by AIONIX",
    version="0.1.0",
    docs_url="/docs" if _docs else None,
    redoc_url="/redoc" if _docs else None,
    openapi_url="/openapi.json" if _docs else None,
    dependencies=[Depends(security.require_guard)],
)

# Added first = innermost: CORS stays outside the guard so refusals still carry CORS headers and preflights never reach it
app.add_middleware(security.GuardMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=security.ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Content-Type", "X-OpenClip-CSRF", "X-OpenClip-Install", "Authorization"],
)

# Base directory for all temporary video / clip files
TMP_DIR = os.getenv("TMP_DIR", os.path.join(os.path.dirname(__file__), "..", "tmp"))
os.makedirs(TMP_DIR, exist_ok=True)

app.mount("/files", StaticFiles(directory=TMP_DIR), name="files")
app.include_router(library.router)
app.include_router(production.router)
app.include_router(publisher.router)
app.include_router(instagram.router)
app.include_router(trends.router)
app.include_router(research.router)
app.include_router(style_library.router)
app.include_router(originals.router)
app.include_router(ingest.router)


# ---------------------------------------------------------------------------
# WebSocket connection registry
# ---------------------------------------------------------------------------

_ws_connections: dict[str, set[WebSocket]] = {}

# Latest progress per project, sent to a socket as soon as it connects so a
# page that opens (or reconnects) mid-run doesn't sit on "Connecting...".
_last_progress: dict[str, dict] = {}

# Projects whose pipeline is running in this process (guards double starts).
_active_pipelines: set[str] = set()


async def qa_recent(strategy: str, n: int = 20) -> set:
    """Assets (and stickers, as "emoji:<e>") used in this strategy's last n clips: not picked again, flagged if repeated."""
    used = set()
    for r in await library._rows("SELECT edit_notes FROM clips WHERE strategy = ? AND edit_notes IS NOT NULL ORDER BY created_at DESC LIMIT ?", (strategy, n)):
        for e in json.loads(r["edit_notes"] or "{}").get("effects") or []:
            if e.get("asset"):
                used.add(e["asset"])
            elif e.get("type") == "emoji":
                used |= {f"emoji:{e['name']}", "emoji-" + "-".join(f"{ord(c):x}" for c in e["name"] if ord(c) != 0xFE0F)}
    return used


async def _broadcast(project_id: str, stage: str, percent: float, message: str) -> None:
    """
    Send a progress update to every WebSocket client listening for
    the given project.

    Args:
        project_id: UUID of the project.
        stage:      Pipeline stage name (download / clipping / done / error).
        percent:    Progress 0–100.
        message:    Human-readable status text.
    """
    payload = {"stage": stage, "percent": percent, "message": message}
    _last_progress[project_id] = payload
    dead: list[WebSocket] = []
    for ws in _ws_connections.get(project_id, set()):
        try:
            await ws.send_json(payload)
        except Exception:
            dead.append(ws)
    # Clean up dead connections
    for ws in dead:
        _ws_connections.get(project_id, set()).discard(ws)


# ---------------------------------------------------------------------------
# Startup event — initialise the database
# ---------------------------------------------------------------------------

@app.on_event("startup")
async def on_startup() -> None:
    """Ensure the SQLite tables exist when the server starts."""
    security.ensure_tokens()
    await database.init_db()
    await library.init_schema()
    await originals.init_schema()
    await instagram.init_schema()
    os.makedirs(TMP_DIR, exist_ok=True)
    logger.info("Database initialised, tmp dir ready at %s", TMP_DIR)
    await production.start(_run_pipeline)  # re-queues jobs a restart cut off; they resume from their cached steps
    publisher.start()
    originals.start()


# ---------------------------------------------------------------------------
# Request / Response models
# ---------------------------------------------------------------------------

class CreateProjectRequest(BaseModel):
    """Payload for creating a new project."""
    youtube_url: str


class CreateProjectResponse(BaseModel):
    """Returned immediately after project creation."""
    project_id: str
    status: str


class ProjectListItem(BaseModel):
    """One item in the projects list."""
    id: str
    title: Optional[str] = None
    youtube_url: str
    status: str
    created_at: str
    error_message: Optional[str] = None
    clip_count: int


class ClipResponse(BaseModel):
    """Serialised clip record."""
    id: str
    project_id: str
    file_path: str
    start_time: float
    end_time: float
    duration: float
    reframed: bool
    captioned: bool
    title: Optional[str] = None
    reason: Optional[str] = None
    layout_mode: Optional[str] = None
    needs_user_confirm: bool = False
    hashtags: list[str] = []
    tags: list[str] = []
    created_at: str


class ProjectDetailResponse(BaseModel):
    """Full project detail including nested clips."""
    id: str
    title: Optional[str] = None
    youtube_url: str
    status: str
    created_at: str
    error_message: Optional[str] = None
    clips: list[ClipResponse] = []


# ---------------------------------------------------------------------------
# Background processing pipeline
# ---------------------------------------------------------------------------

async def _run_pipeline(project_id: str, youtube_url: str) -> None:
    """
    Execute the full AI-powered pipeline for one queued job (called by production's worker).

    Steps:
        1. Source: the live capture already recorded, else download with yt-dlp.
        2. Transcript (YouTube captions → Gemini Live → Whisper), cached in the job folder.
        3. LLM clip picks, cached in the job folder; top N per the channel's setting.
        4. Per pick: reframe, caption, thumbnail, file into the channel's library folder,
           register with complete metadata. Picks already saved are skipped (resume).
        5. Delete the downloaded source once every clip exists (transcript/picks stay cached).
    """
    if project_id in _active_pipelines:
        return
    _active_pipelines.add(project_id)

    project_dir = os.path.join(TMP_DIR, project_id)
    clips_dir = os.path.join(project_dir, "clips")
    os.makedirs(clips_dir, exist_ok=True)
    tx_cache = os.path.join(project_dir, "transcript.json")
    picks_cache = os.path.join(project_dir, "suggestions.json")

    async def fail(msg: str) -> None:
        await library._exec("UPDATE projects SET status = 'error', error = ?, error_message = ?, finished_at = ? WHERE id = ?",
                            (msg, msg, library.now(), project_id))  # error_message is what the project page shows
        await _broadcast(project_id, "error", 0, msg)

    try:
        rows = await library._rows("SELECT * FROM projects WHERE id = ?", (project_id,))
        if not rows:
            return
        job = rows[0]
        channel = await library.get_channel(job["channel_id"]) if job.get("channel_id") else None
        strat = strategies.get(job.get("strategy"))
        loop = asyncio.get_running_loop()

        # ---- STEP 1: Source ----
        file_path = job.get("source_path")
        if file_path and os.path.exists(file_path):
            video_duration = downloader._get_duration(file_path)
            title = job.get("title") or os.path.basename(file_path)
        else:
            await database.update_project_status(project_id, "downloading")
            await _broadcast(project_id, "downloading", 5, "Starting download…")

            def download_progress(percent: float, msg: str):
                asyncio.run_coroutine_threadsafe(
                    _broadcast(project_id, "downloading", min(percent * 0.2 + 5, 25), msg), loop)

            result = await asyncio.to_thread(downloader.download_video, youtube_url, project_dir, download_progress)
            file_path, title, video_duration = result["file_path"], result["title"], result["duration_seconds"]
            await library._exec("UPDATE projects SET source_path = ? WHERE id = ?", (file_path, project_id))
        await database.update_project_title(project_id, title)
        await _broadcast(project_id, "downloading", 25, "Source ready")

        provider = await settings_mod.get_setting("llm_provider") or "openai"
        api_key = await settings_mod.get_setting("llm_api_key") or ""
        model = await settings_mod.get_setting("llm_model") or ""

        # ---- STEP 2: Transcript ----
        await database.update_project_status(project_id, "transcribing")
        if not os.path.exists(tx_cache) and job.get("video_id") and job.get("kind") != "live":
            # another strategy's job on the same video already transcribed it
            for r in await library._rows("SELECT id FROM projects WHERE video_id = ? AND id != ?", (job["video_id"], project_id)):
                other = os.path.join(TMP_DIR, r["id"], "transcript.json")
                if os.path.exists(other):
                    shutil.copy2(other, tx_cache)
                    break
        if os.path.exists(tx_cache):
            transcript_segments = json.load(open(tx_cache))
        else:
            def transcript_progress(percent: float, msg: str):
                asyncio.run_coroutine_threadsafe(
                    _broadcast(project_id, "transcribing", 30 + (percent / 100) * 20, msg), loop)

            if job.get("kind") == "live":  # captions of a live stream don't match a captured window
                transcript_segments = await transcriber._get_whisper_transcript(file_path)
            else:
                transcript_segments = await transcriber.extract_captions(
                    youtube_url, file_path, progress_callback=transcript_progress,
                    gemini_api_key=api_key if provider == "gemini" else os.environ.get("GEMINI_API_KEY", ""),
                    whisper_model=await settings_mod.get_setting("whisper_model") or "base")
            if transcript_segments:
                json.dump(transcript_segments, open(tx_cache, "w"))
        if not transcript_segments:
            return await fail("Could not extract a transcript from this video.")
        await _broadcast(project_id, "transcribing", 50, "Transcript ready")

        # ---- STEP 3: LLM clip picks ----
        await database.update_project_status(project_id, "analyzing")
        if os.path.exists(picks_cache):
            suggestions = json.load(open(picks_cache))
        else:
            def analyze_progress(stage: str, percent: float, msg: str):
                asyncio.run_coroutine_threadsafe(_broadcast(project_id, stage, percent, msg), loop)

            try:
                signals = await asyncio.to_thread(shorts.moment_signals, file_path) if strat.use_signals else None
                # a finished stream's "Most replayed" heatmap: look only where viewers did (live captures get chat instead)
                heat = await asyncio.to_thread(engagement.fetch_heatmap, job["video_id"]) if job.get("kind") != "live" and job.get("video_id") else []
                suggestions = await llm.get_clip_suggestions(
                    engagement.focus(transcript_segments, heat) if heat else transcript_segments, provider, api_key, model, video_duration, progress_callback=analyze_progress,
                    strategy=strat if strat.pick_brief else None, signals=signals,
                    learned=await learning.learnings(strat.key) if strat.pick_brief else "")
                if strat.pick_brief:  # the whole scored pool is the experiment record; only the selected ones get made
                    await learning.record_candidates(project_id, strat.key, suggestions)
                    suggestions = [s for s in suggestions if s.get("selected")]
            except Exception as e:
                logger.exception("LLM step failed for %s", project_id)
                return await fail(f"AI step failed: {llm.friendly_error(e)}")
            limit = (strat.max_clips or (channel["clips_per_video"] if channel else len(suggestions)))
            suggestions = sorted(sorted(suggestions, key=lambda s: -s.get("viral_score", 0))[:limit], key=lambda s: s["start"])
            json.dump(suggestions, open(picks_cache, "w"))
        if not suggestions and strat.min_score:  # a quality threshold may rightly find nothing worth clipping
            await library._exec("UPDATE projects SET status = 'done', error = ?, finished_at = ? WHERE id = ?",
                                (f"No moment reached {strat.label}'s threshold ({strat.min_score})", library.now(), project_id))
            await _broadcast(project_id, "done", 100, "No moment met the quality bar")
            return
        if not suggestions:
            return await fail("AI could not find clip moments in this video.")
        await _broadcast(project_id, "analyzing", 75, f"Found {len(suggestions)} clip suggestions")

        # ---- STEP 4: Render, file and register each clip ----
        await database.update_project_status(project_id, "processing")
        caption_style = channel["caption_style"] if channel else await settings_mod.get_setting("caption_style")
        done_rows = await library._rows("SELECT start_time, title FROM clips WHERE project_id = ?", (project_id,))
        existing = {round(r["start_time"], 1) for r in done_rows}
        used_titles, used_angles = [r["title"] for r in done_rows if r["title"]], []  # copy must not repeat openers within a video
        out_root = channel["output_dir"] if channel else os.path.join(library.DEFAULT_LIBRARY_DIR, "manual")
        run_rows = await library._rows("SELECT run_date FROM runs WHERE id = ?", (job.get("run_id"),)) if job.get("run_id") else []
        day_dir = os.path.join(out_root, run_rows[0]["run_date"] if run_rows else library.now()[:10])
        os.makedirs(day_dir, exist_ok=True)
        profile = json.loads(await settings_mod.get_setting("reference_profile") or "{}")
        length = shorts.target_length(profile)

        recent_fx = None
        unbacked = []  # picks the audience data didn't back: said on the project, not just in the log
        for i, suggestion in enumerate(suggestions):
            # Cut to the niche's Short length around the reaction peak, edges on speech boundaries.
            # Deterministic, so a resumed job lands on the same start and skips clips already made.
            if strat.use_reference_length:
                suggestion = await asyncio.to_thread(shorts.fit_window, file_path, suggestion, transcript_segments, video_duration, length)
            else:  # the moment decides its own length; only clean up the edges
                a, b = shorts.snap_edges(suggestion["start"], suggestion["end"], transcript_segments, video_duration)
                suggestion = {**suggestion, "start": round(a, 2), "end": round(b, 2)}
            if round(suggestion["start"], 1) in existing:
                continue  # resume: already rendered and registered
            eng = engagement.measure(job, suggestion["start"], suggestion["end"])
            if eng and not eng["ok"]:  # the audience didn't react here: data beats the picker's guess
                logger.info("Skipping a clip of %s at %.0fs: %s", project_id, suggestion["start"], eng["note"])
                unbacked.append(f"{suggestion['start']:.0f}s ({eng['note']})")
                continue
            await _broadcast(project_id, "processing", 75 + (i / len(suggestions) * 20), f"Processing clip {i+1} of {len(suggestions)}...")
            talky = shorts.audio_note(transcript_segments, suggestion["start"], suggestion["end"]) is None
            if strat.name_streamer and len(copywriter.clip_excerpt(transcript_segments, suggestion["start"], suggestion["end"]).split()) < 12:
                logger.info("Skipping a clip of %s at %.0fs: under 12 spoken words, nothing to title it from", project_id, suggestion["start"])
                continue
            style = strat.caption_style or caption_style
            captions_on = bool(style and style != "none" and (talky or not strat.captions_need_talk))

            # Copy first: it needs only the transcript, and the hook must be known before the render.
            tag_name = (channel["name"] if channel else "") if strat.name_streamer else ""
            meta = {**library.complete_metadata(suggestion, tag_name), "hook": suggestion.get("hook")}
            copy = None
            if channel and (strat.copy_voice or channel.get("copy_style", "").strip()):
                await _broadcast(project_id, "processing", 75 + (i / len(suggestions) * 20), f"Writing copy for clip {i+1}...")
                try:
                    copy = await copywriter.write_copy(
                        copy_style="" if strat.copy_voice else channel["copy_style"],
                        streamer=channel["name"] if strat.name_streamer else "", voice=strat.copy_voice, source_title=title,
                        excerpt=copywriter.clip_excerpt(transcript_segments, suggestion["start"], suggestion["end"]),
                        reason=suggestion.get("reason", ""), used_titles=used_titles, used_angles=used_angles,
                        fallback_title=suggestion.get("title", ""))
                    if copy:
                        # complete_metadata adds what the copywriter leaves out: the streamer's own tag (if the strategy names them) and #Shorts
                        meta = {**library.complete_metadata(copy, tag_name), "hook": copy["hook"]}
                        used_angles.append(copy.get("angle", ""))
                except Exception:
                    # A copy failure must not lose the clip: keep the default metadata, no hook.
                    logger.exception("Copywriter failed for a clip of %s; using default metadata", project_id)
            burn = copy["hook"] if (copy and strat.burn_hook) else None

            await _broadcast(project_id, "processing", 75 + (i / len(suggestions) * 20), f"Rendering clip {i+1}...")
            clip = pol = None
            hook_burned = False
            fx_plan: list = []
            s0, s1 = suggestion["start"], suggestion["end"]
            lines = [{"start": g["start"] - s0, "end": g.get("end", g["start"]) - s0, "text": g["text"]} for g in transcript_segments if s0 <= g["start"] < s1]
            if strat.effects and render.RENDERER == "single":
                try:
                    env = await asyncio.to_thread(shorts.rms_envelope, file_path, s0, s1 - s0)
                    peaks = sorted(i * 0.1 for i in env.argsort()[::-1][:20] if env[i] > float(np.median(env)) + 10)[:4]
                except Exception:
                    peaks = []
                if recent_fx is None:  # assets this channel used lately: the selector skips them, QA flags repeats
                    recent_fx = await qa_recent(strat.key)
                fx_plan = await effects.plan(suggestion.get("moment_type"), suggestion.get("reason", ""), lines, peaks, s1 - s0,
                                             strategy=strat.key, recent=recent_fx, seed=f"{project_id}:{s0}")
            if render.RENDERER == "single":  # one encode; None/raise -> the legacy multi-pass path below
                out = os.path.join(clips_dir, f"clip_{project_id}_{suggestion['start']}.mp4")
                try:
                    r = await asyncio.to_thread(render.render_clip, file_path, suggestion["start"], suggestion["end"], out,
                                                layout=strat.layout, transcript=transcript_segments,
                                                caption_style=style if captions_on else None, hook=burn, sfx=strat.sfx,
                                                min_silence=strat.min_silence, effects=fx_plan if strat.effects else None,
                                                banner=strat.banner, face_open=strat.face_open)
                except Exception:
                    logger.exception("Single-pass render failed for clip %d; using the legacy path", i + 1)
                    r = None
                if r:
                    clip = {"file_path": out, "duration": suggestion["end"] - suggestion["start"],
                            "face_count": r["face_count"], "layout_mode": r["layout_mode"]}
                    pol, hook_burned = {"sfx": r["sfx"], "removed_s": r["removed_s"], "encoder": r["encoder"], "effects": r["effects"]}, bool(burn)
                    try:
                        pol["qa"] = await asyncio.to_thread(qa.check, out, r, r.get("ass_text", ""), lines, recent_fx)
                        pol["qa"]["findings"] += await asyncio.to_thread(frames_review.qa_findings, out, r.get("ass_text", ""), burn)
                        pol["qa"]["ok"] = not any(f["level"] == "fail" for f in pol["qa"]["findings"])
                        recent_fx = (recent_fx or set()) | {e["asset"] for e in r["effects"] if e.get("asset")} \
                            | {f"emoji:{e['name']}" for e in r["effects"] if e["type"] == "emoji"}
                    except Exception:
                        logger.exception("Quality check failed for clip %d; the clip is kept without it", i + 1)
            if clip is None:
                clip = await reframer.process_clip(file_path, suggestion, clips_dir, project_id, layout=strat.layout)
                if captions_on:
                    captioned = await captioner.burn_captions(
                        clip["file_path"], transcript_segments, suggestion["start"], suggestion["end"], style)
                    os.replace(captioned, clip["file_path"])
                if burn:
                    try:
                        copywriter.burn_hook(clip["file_path"], burn)
                        hook_burned = True
                    except Exception:
                        logger.exception("Hook overlay failed for clip %d; keeping it without the hook", i + 1)
                pol = {**await asyncio.to_thread(shorts.polish, clip["file_path"], hook_burned, strat.sfx, strat.min_silence), "encoder": "legacy"}
            logger.info("Render for clip %d: %s", i + 1, pol)
            used_titles.append(meta["title"])
            clip_id = str(uuid.uuid4())
            final = library.unique_path(day_dir, meta["title"], clip_id)
            shutil.move(clip["file_path"], final)
            thumb = final[:-4] + ".jpg"
            subprocess.run([ffbin.ffmpeg(), "-v", "error", "-y", "-ss", str(min(3.0, clip["duration"] / 2)), "-i", final,
                            "-frames:v", "1", "-vf", "scale=360:-1", thumb], capture_output=True)
            await library.register_clip(
                clip_id=clip_id, project_id=project_id, channel_id=job.get("channel_id"), abs_path=final,
                thumbnail_path=thumb if os.path.exists(thumb) else None, start=suggestion["start"], end=suggestion["end"],
                meta=meta, reason=suggestion.get("reason", ""), viral_score=suggestion.get("viral_score"),
                face_count=clip.get("face_count"), layout_mode=clip.get("layout_mode"), caption_style=style if captions_on else "none",
                strategy=strat.key)
            notes = {"layout": clip.get("layout_mode"), "captions": style if captions_on else "off (little speech)" if style and style != "none" else "off",
                     "hook_burned": hook_burned, "sfx": pol["sfx"], "dead_air_removed_s": pol["removed_s"], "encoder": pol["encoder"],
                     "effects": pol.get("effects", []), "qa": pol.get("qa"),
                     "boundaries": [suggestion["start"], suggestion["end"]],
                     "length_rule": f"reference {length:.0f}s" if strat.use_reference_length else f"moment-led {strat.length[0]}-{strat.length[1]}s"}
            await library._exec(
                "UPDATE clips SET audio_note = ?, sfx = ?, moment_score = ?, moment_type = ?, scores = ?, warnings = ?, edit_notes = ? WHERE id = ?",
                (shorts.audio_note(transcript_segments, suggestion["start"], suggestion["end"]), ",".join(pol["sfx"]),
                 suggestion.get("moment_score"), suggestion.get("moment_type"), json.dumps(suggestion.get("scores") or {}),
                 json.dumps(strategies.source_warnings(title, shorts.audio_note(transcript_segments, suggestion["start"], suggestion["end"]))), json.dumps(notes), clip_id))

        # ---- STEP 5: Clean up the (large) source; keep transcript + picks for re-runs ----
        if file_path and os.path.exists(file_path) and os.path.commonpath([os.path.abspath(file_path), os.path.abspath(project_dir)]) == os.path.abspath(project_dir):
            os.remove(file_path)
        note = f"{len(unbacked)} of {len(suggestions)} picks dropped, audience data didn't back them: " + "; ".join(unbacked) if unbacked else None
        await library._exec("UPDATE projects SET status = 'done', error = ?, finished_at = ? WHERE id = ?", (note, library.now(), project_id))
        await _broadcast(project_id, "done", 100, "Complete")

    except Exception as exc:
        import traceback
        with open(os.path.join(project_dir, "error_trace.txt"), "w") as f:
            f.write(traceback.format_exc())
        logger.exception("Pipeline failed for project %s", project_id)
        await fail(f"Pipeline error: {exc}")
    finally:
        _active_pipelines.discard(project_id)


# ---------------------------------------------------------------------------
# Login: a one-time nonce becomes a server-side session behind an HttpOnly cookie (open.sh / oc_token.py show-login-url mint it)
# ---------------------------------------------------------------------------

@app.get("/auth/login")
async def auth_login(t: str = ""):
    sid = security.redeem_nonce(t) if t else None  # a one-time nonce from open.sh; the ui token itself is never accepted here
    if not sid:
        raise HTTPException(status_code=401, detail="Invalid or expired login link")
    resp = RedirectResponse(security.UI_URL, status_code=303)
    resp.set_cookie(security.COOKIE, sid, httponly=True, samesite="strict", path="/", max_age=security.SESSION_TTL)
    return resp


@app.post("/auth/logout")
async def auth_logout(request: Request):
    if sid := request.cookies.get(security.COOKIE):
        security.end_session(sid)
    resp = JSONResponse({"success": True})
    resp.delete_cookie(security.COOKIE, path="/")
    return resp


# ---------------------------------------------------------------------------
# REST routes — Projects
# ---------------------------------------------------------------------------

@app.post("/api/projects", response_model=CreateProjectResponse, status_code=201)
async def create_project(
    body: CreateProjectRequest,
    background_tasks: BackgroundTasks,
):
    """
    Create a new project from a YouTube URL.

    The project row is inserted immediately and the pipeline is kicked
    off in the background.  The response is returned without waiting
    for the download/clip work to finish.
    """
    if not re.match(r"^(https?\:\/\/)?(www\.youtube\.com|youtu\.be)\/.+$", body.youtube_url):
        raise HTTPException(status_code=400, detail="Invalid YouTube URL")

    # Every run goes through production's single queue, so manual jobs never run beside nightly ones.
    project_id = await production.queue_job(body.youtube_url, None, "manual", None)
    return {"project_id": project_id, "status": "pending"}


@app.get("/api/projects", response_model=list[ProjectListItem])
async def list_projects():
    """Return all projects, newest first, with clip counts."""
    return await database.get_all_projects()


@app.get("/api/projects/{project_id}", response_model=ProjectDetailResponse)
async def get_project(project_id: str):
    """Get a single project by ID, including its clips."""
    project = await database.get_project(project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    return project


@app.delete("/api/projects/{project_id}")
async def delete_project(project_id: str):
    """
    Delete a project and all of its clips (both DB rows and files).
    """
    project = await database.get_project(project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    if await library._rows(
        """SELECT 1 FROM clips c LEFT JOIN publications pb ON pb.clip_id = c.id
           WHERE c.project_id = ? AND (c.review_status = 'ready' OR pb.status IN ('uploaded','scheduled','published'))""",
        (project_id,)):
        raise HTTPException(status_code=409, detail="This project has clips marked ready or uploaded; it can't be deleted")

    await library._exec("DELETE FROM publications WHERE clip_id IN (SELECT id FROM clips WHERE project_id = ?)", (project_id,))
    await database.delete_project(project_id)
    _last_progress.pop(project_id, None)

    # Clean up files on disk
    project_dir = os.path.join(TMP_DIR, project_id)
    if os.path.isdir(project_dir):
        shutil.rmtree(project_dir, ignore_errors=True)

    return {"success": True}


@app.post("/api/projects/{project_id}/retry", status_code=202)
async def retry_project(project_id: str):
    """
    Re-queue a failed project on production's queue. Finished steps (source,
    transcript, clip picks, clips already made) are reused, so it picks up
    where it stopped.
    """
    await production.api_retry(project_id)
    _last_progress.pop(project_id, None)
    return {"project_id": project_id, "status": "queued"}


# ---------------------------------------------------------------------------
# REST routes — System requirements (FFmpeg, yt-dlp, Python packages)
# ---------------------------------------------------------------------------

_LOCAL_ORIGIN = re.compile(r"^https?://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$")


@app.get("/api/health")
async def health():
    """Which system requirements are installed, plus any running install job."""
    status = await asyncio.to_thread(system_setup.check_status)
    return {**status, "install": system_setup.get_job()}


@app.post("/api/system/install", status_code=202)
async def install_requirements(request: Request):
    """
    Install every missing requirement in the background. Poll
    ``GET /api/system/install`` for progress.

    Only the local OpenClip UI may call this: the request must come from a
    localhost origin and carry the ``X-OpenClip-Install`` header (a custom
    header forces a CORS preflight, so other websites can't trigger it).
    """
    origin = request.headers.get("origin", "")
    if not _LOCAL_ORIGIN.match(origin) or request.headers.get("x-openclip-install") != "1":
        raise HTTPException(status_code=403, detail="Installs can only be started from the local OpenClip app")
    started, job = system_setup.start_install()
    return {"started": started, "install": job}


@app.get("/api/system/install")
async def install_progress():
    """Progress of the current (or last) install job."""
    return system_setup.get_job()


@app.get("/api/caption-styles")
async def list_caption_styles():
    def ass_to_hex(ass_color):
        if not ass_color: return None
        if len(ass_color) >= 10:
            return f"#{ass_color[8:10]}{ass_color[6:8]}{ass_color[4:6]}"
        return None

    styles = []
    for key, style in captioner.CAPTION_STYLES.items():
        styles.append({
            "key": key,
            "name": style["name"],
            "animation": style["animation"],
            "preview_colors": {
                "text": ass_to_hex(style.get("primary_color")),
                "highlight": ass_to_hex(style.get("highlight_color")),
                "background": ass_to_hex(style.get("bg_color")) if style.get("background") else None
            }
        })
    return styles

# ---------------------------------------------------------------------------
# REST routes — Settings
# ---------------------------------------------------------------------------

class UpdateSettingsRequest(BaseModel):
    """Payload for updating settings."""
    llm_provider: Optional[str] = None
    llm_api_key: Optional[str] = None
    llm_model: Optional[str] = None
    whisper_model: Optional[str] = None
    caption_style: Optional[str] = None


@app.get("/api/settings")
async def get_settings():
    """
    Return all settings.  API keys are **never** returned — only a
    boolean ``has_api_key`` flag.
    """
    return await settings_mod.get_all_settings()


@app.post("/api/settings")
async def update_settings(body: UpdateSettingsRequest):
    """
    Create or update one or more settings.
    """
    pairs = {
        "llm_provider": body.llm_provider,
        "llm_api_key": body.llm_api_key,
        "llm_model": body.llm_model,
        "whisper_model": body.whisper_model,
        "caption_style": body.caption_style,
    }
    for key, value in pairs.items():
        if value is not None:
            await settings_mod.set_setting(key, value)
    return {"success": True}


# ---------------------------------------------------------------------------
# WebSocket — real-time progress
# ---------------------------------------------------------------------------

@app.websocket("/ws/progress/{project_id}")
async def websocket_progress(websocket: WebSocket, project_id: str):
    """
    WebSocket endpoint that streams processing-progress updates to
    the frontend for a given project.

    Message format (JSON sent from server):
        {
          "stage":   "download" | "clipping" | "done" | "error",
          "percent": 0.0 – 100.0,
          "message": "human-readable status"
        }

    The connection stays open until the client disconnects.
    """
    if not await database.get_project(project_id):
        await websocket.close(code=1008)
        return
    await websocket.accept()

    # Register this socket
    if project_id not in _ws_connections:
        _ws_connections[project_id] = set()
    _ws_connections[project_id].add(websocket)

    try:
        if project_id in _last_progress:
            await websocket.send_json(_last_progress[project_id])
        # Stay alive — wait for the client to close or send pings
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        _ws_connections.get(project_id, set()).discard(websocket)
        if project_id in _ws_connections and not _ws_connections[project_id]:
            _ws_connections.pop(project_id, None)


# ---------------------------------------------------------------------------
# Entrypoint (for development)
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import uvicorn  # type: ignore
    host = os.getenv("OPENCLIP_HOST", "127.0.0.1")
    if host not in ("127.0.0.1", "localhost", "::1"):
        if os.getenv("OPENCLIP_ALLOW_REMOTE") != "1":
            raise SystemExit(f"Refusing to bind {host}: set OPENCLIP_ALLOW_REMOTE=1 to expose OpenClip beyond this machine")
        print(f"WARNING: OpenClip is listening on {host}; anyone who can reach it and holds a token can use it")
    uvicorn.run("api:app", host=host, port=8000, reload=True)
