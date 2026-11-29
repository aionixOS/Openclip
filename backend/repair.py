"""
repair.py — fix a clip that fails approval because it predates the current pipeline (no hook, old crop).

  1. Source: the job's local file if it still exists, otherwise just this clip's section of the
     YouTube video (plus a few seconds of padding), downloaded with yt-dlp.
  2. Transcript of the section (whisper.cpp, falling back to openai-whisper).
  3. Fresh copy with a hook, in the clip strategy's voice.
  4. One-pass re-render with the strategy's layout, captions, hook, dead-air trim and SFX.
  5. The previous file goes to <library>/.originals/; the clip keeps its id, path and publications.

Raises RepairError with a readable reason (e.g. no facecam in this footage) instead of half-fixing.
"""
import asyncio
import json
import logging
import os
import shutil
import subprocess
import tempfile
from typing import Optional

import copywriter  # type: ignore
import ffbin  # type: ignore
import library  # type: ignore
import render  # type: ignore
import shorts  # type: ignore
import strategies  # type: ignore
import transcriber  # type: ignore

logger = logging.getLogger(__name__)
PAD = 6.0
YTDLP = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".venv", "bin", "yt-dlp")


class RepairError(RuntimeError):
    pass


def fetch_section(url: str, start: float, end: float, out: str) -> float:
    """Download [start-PAD, end+PAD] of a YouTube video. Returns where the clip starts inside the file."""
    a = max(0.0, start - PAD)
    r = subprocess.run([YTDLP, "-q", "--no-warnings", "--js-runtimes", "node", "--ffmpeg-location", os.path.dirname(ffbin.ffmpeg()), "-f", "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/b[height<=1080]",
                        "--download-sections", f"*{a:.2f}-{end + PAD:.2f}", "--force-keyframes-at-cuts",
                        "--merge-output-format", "mp4", "-o", out, url], capture_output=True, text=True, timeout=900)
    if r.returncode != 0 or not os.path.exists(out):
        raise RepairError(f"couldn't download the source section: {(r.stderr or r.stdout).strip()[-300:]}")
    return start - a


async def repair_clip(clip_id: str, source: Optional[str] = None, source_offset: float = 0.0) -> dict:
    """
    source/source_offset: a local file holding the clip's footage and where clip time 0 of the
    original job sits in it (for hand-made clips whose job has no source_path).
    """
    clip = await library.get_library_clip(clip_id)
    proj = (await library._rows("SELECT * FROM projects WHERE id = ?", (clip["project_id"],)))[0]
    channel = await library.get_channel(clip["channel_id"]) if clip.get("channel_id") else None
    strat = strategies.get(clip["strategy"])
    dur = clip["end_time"] - clip["start_time"]
    work = tempfile.mkdtemp(prefix="openclip-repair-")
    try:
        # 1. source
        if source:
            src, s0 = source, clip["start_time"] - source_offset
        elif proj.get("source_path") and os.path.exists(proj["source_path"]):
            src, s0 = proj["source_path"], clip["start_time"]
        elif proj.get("kind") == "live":
            raise RepairError("the live capture this clip came from is gone; pass its file explicitly")
        else:
            src = os.path.join(work, "section.mp4")
            s0 = await asyncio.to_thread(fetch_section, proj["youtube_url"], clip["start_time"], clip["end_time"], src)
        # 2. transcript of just this stretch, clip-relative
        cut = os.path.join(work, "words.mp4")
        subprocess.run([ffbin.ffmpeg(), "-v", "error", "-y", "-ss", f"{s0:.3f}", "-t", f"{dur:.3f}", "-i", src, "-vn", "-c:a", "aac", cut], check=True)
        words = await transcriber._get_whisper_transcript(cut)
        tx = [{**w, "start": w["start"] + s0, "end": w["end"] + s0} for w in words]  # source-relative, as render expects
        # 3. copy with a hook
        used = [r["title"] for r in await library._rows("SELECT title FROM clips WHERE project_id = ? AND id != ?", (clip["project_id"], clip_id))]
        copy = await copywriter.write_copy(
            copy_style="" if strat.copy_voice else (channel or {}).get("copy_style", ""),
            streamer=(channel or {}).get("name", "") if strat.name_streamer else "", voice=strat.copy_voice,
            source_title=proj.get("title") or "", excerpt=" ".join(w["text"] for w in words)[:1800],
            reason=clip.get("reason") or "", used_titles=used, used_angles=[], fallback_title=clip["title"])
        if not copy:
            raise RepairError("the copywriter returned nothing usable")
        tag_name = (channel or {}).get("name", "") if strat.name_streamer else ""
        meta = {**library.complete_metadata(copy, tag_name), "hook": copy["hook"]}
        # 4. one-pass render
        out = os.path.join(work, "clip.mp4")
        talky = not strat.captions_need_talk or shorts.audio_note(tx, s0, s0 + dur) is None
        style = strat.caption_style or (channel or {}).get("caption_style") or "viral_word"
        r = await asyncio.to_thread(render.render_clip, src, s0, s0 + dur, out, layout=strat.layout, transcript=tx,
                                    caption_style=style if talky else None, hook=copy["hook"] if strat.burn_hook else None,
                                    sfx=strat.sfx, min_silence=strat.min_silence, banner=strat.banner, face_open=strat.face_open)
        if r is None:
            raise RepairError("no facecam found in this footage, so it can't get the facecam layout")
        # 5. swap the file in, keep the old one
        originals = os.path.join(library.DEFAULT_LIBRARY_DIR, ".originals")
        os.makedirs(originals, exist_ok=True)
        keep = os.path.join(originals, os.path.basename(clip["abs_path"]))
        if os.path.exists(clip["abs_path"]) and not os.path.exists(keep):
            shutil.copy2(clip["abs_path"], keep)
        shutil.move(out, clip["abs_path"])
        thumb = clip["abs_path"][:-4] + ".jpg"
        subprocess.run([ffbin.ffmpeg(), "-v", "error", "-y", "-ss", "3", "-i", clip["abs_path"], "-frames:v", "1", "-vf", "scale=360:-1", thumb],
                       capture_output=True)
        notes = {**(clip.get("edit_notes") or {}), "layout": r["layout_mode"], "captions": style, "hook_burned": strat.burn_hook,
                 "sfx": r["sfx"], "dead_air_removed_s": r["removed_s"], "encoder": r["encoder"], "repaired": library.now()}
        await library._exec(
            """UPDATE clips SET title=?, hook=?, description=?, hashtags=?, tags=?, layout_mode=?, face_count=?, thumbnail_path=?,
               edit_notes=?, updated_at=? WHERE id=?""",
            (meta["title"], meta["hook"], meta["description"], json.dumps(meta["hashtags"]), json.dumps(meta["keywords"]),
             r["layout_mode"], r["face_count"], thumb, json.dumps(notes), library.now(), clip_id))
        return await library.get_library_clip(clip_id)
    finally:
        shutil.rmtree(work, ignore_errors=True)
