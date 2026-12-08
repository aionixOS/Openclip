"""
commentary.py — put a spoken take on a finished clip, so the upload carries something of the channel's own.

YouTube's Shorts feed gives little reach to channels that re-upload clips with only template edits (TeamYouTube,
"Prioritizing original content on Shorts", 1 Oct 2026); what counts is "original commentary, unique edits, or
storytelling". The WORDS of a take are the owner's. This module only voices them (a synthetic voice, tts_say.py)
and mixes them in: it never writes a take, because a generated one is the template edit the policy names.

  .venv/bin/python commentary.py <clip_id> "<what you think about this moment>" [--at 0] [--voice builtin]
  .venv/bin/python commentary.py <clip_id> --audio take.wav [--at 0]      # your own recording instead

The clip's own audio ducks under the voice; the picture is copied untouched (no re-encode), so the burned-in "#Ad"
and captions stay exactly where they were. The previous file is kept in <library>/.originals/.
"""
import argparse
import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from typing import Optional

import ffbin  # type: ignore

HERE = os.path.dirname(os.path.abspath(__file__))
# A Python that has chatterbox-tts (OpenClip's own venv doesn't): this machine's is the video-motion project's.
TTS_PYTHON = os.getenv("TTS_PYTHON") or os.path.expanduser("~/personal/video-motion/.venv/bin/python")
_REFS = os.path.join(HERE, "..", "assets", "voices", "okapi")
# Okapi Gamer's voices. Every ref is synthetic: Chatterbox's built-in voice, pitch-shifted (asetrate) so it is not the
# stock voice either. Never point a ref at a person's recording. The numbers are tuned by ear: re-audition after a change.
# Measured median pitch on one audition line: builtin 162 Hz, mid 131 Hz, deep 108 Hz.
# How the refs were made (2026-12-04): the built-in voice said a 6.6s line (seed 3, exaggeration 0.5, cfg_weight 0.5,
# temperature 0.8), then ffmpeg -af "asetrate=24000*1.122,aresample=24000,atempo=0.891" (mid, +2 semitones) or
# "asetrate=24000*0.891,aresample=24000,atempo=1.122" (deep, -2 semitones).
VOICES = {
    "builtin": {"ref": None, "seed": 11, "exaggeration": 0.7, "cfg_weight": 0.4, "temperature": 0.8},
    "mid": {"ref": os.path.join(_REFS, "mid.wav"), "seed": 11, "exaggeration": 0.7, "cfg_weight": 0.4, "temperature": 0.8},
    "deep": {"ref": os.path.join(_REFS, "deep.wav"), "seed": 11, "exaggeration": 0.7, "cfg_weight": 0.4, "temperature": 0.8},
}
VOICE = "builtin"  # the owner's pick by ear, 2026-12-04
MIN_WORDS = 8     # under this a take is a label ("bro what"), not commentary
MAX_SHARE = 0.5   # the most of a clip a take may talk over


def _dur(path: str) -> float:
    return float(subprocess.run([ffbin.ffprobe(), "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                                capture_output=True, text=True, check=True).stdout.strip())


def speak(text: str, out: str, voice: str = VOICE) -> None:
    """Say text in one of VOICES, to a wav."""
    v = VOICES[voice]
    job = [{**v, "ref": v["ref"] and os.path.abspath(v["ref"]), "text": text, "out": out}]
    r = subprocess.run([TTS_PYTHON, os.path.join(HERE, "tts_say.py"), json.dumps(job)], capture_output=True, text=True)
    if r.returncode != 0 or not os.path.exists(out):
        raise RuntimeError(f"the voice failed ({TTS_PYTHON}): {r.stderr.strip()[-300:]}")


def take_problems(text: str, take_s: float, clip_s: float, at: float) -> list[str]:
    """Why this take can't go on the clip (empty = it can). text is what the take says; take_s and clip_s are lengths
    in seconds; at is where the take starts in the clip."""
    # ponytail: length checks only. Code can't tell an opinion from narrating the screen (which YouTube says doesn't
    # count), so that stays the owner's judgement; add a model check if weak takes start getting through.
    problems = []
    words = len(re.findall(r"[A-Za-z0-9']+", text))
    if words < MIN_WORDS:
        problems.append(f"only {words} words: a take needs at least {MIN_WORDS} to say something of your own, not just label the clip")
    if take_s > MAX_SHARE * clip_s:
        problems.append(f"the take covers {take_s / clip_s:.0%} of the clip: keep it under {MAX_SHARE:.0%} so the moment itself is heard")
    return problems  # `at` is not limited: a take may open the clip, where a feed viewer decides to stay (add_take checks it fits)


def add_take(clip: str, take: str, out: str, at: float = 0.0) -> dict:
    """Mix take (any audio file) into clip from `at` seconds. The clip's audio ducks under the voice; the video
    stream is copied, so the picture and the length don't change. The take must fit inside the clip."""
    clip_s, take_s = _dur(clip), _dur(take)
    if at < 0 or at + take_s > clip_s:
        raise ValueError(f"a {take_s:.1f}s take starting at {at:.1f}s doesn't fit in a {clip_s:.1f}s clip")
    fmt = "aformat=sample_rates=48000:channel_layouts=stereo"
    graph = (f"[1:a]{fmt},loudnorm=I=-14:TP=-1.5:LRA=7,aresample=48000,adelay={int(at * 1000)}:all=1,apad=whole_dur={clip_s:.3f},asplit[key][voice];"
             f"[0:a]{fmt}[bed];[bed][key]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=400[ducked];"
             f"[ducked][voice]amix=inputs=2:normalize=0:duration=first,loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000[a]")
    subprocess.run([ffbin.ffmpeg(), "-v", "error", "-y", "-i", clip, "-i", take, "-filter_complex", graph, "-map", "0:v", "-map", "[a]",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out], check=True)
    return {"at": round(at, 2), "seconds": round(take_s, 2)}


async def attach(clip_id: str, text: Optional[str] = None, audio: Optional[str] = None, at: float = 0.0, voice: str = VOICE) -> dict:
    """Voice (or take the recording of) a take, check it, mix it into the library clip, and record it in edit_notes."""
    import library  # type: ignore
    clip = await library.get_library_clip(clip_id)
    if (clip.get("edit_notes") or {}).get("take"):
        raise ValueError("this clip already has a take: restore the file from .originals first")
    work = tempfile.mkdtemp(prefix="openclip-take-")
    spoken_by = None if audio else voice  # a recording has no synthetic voice
    try:
        if audio:
            import transcriber  # type: ignore
            text = " ".join(s["text"].strip() for s in await transcriber._get_whisper_transcript(audio))
        else:
            audio = os.path.join(work, "take.wav")
            await asyncio.to_thread(speak, text, audio, voice)
        problems = take_problems(text or "", _dur(audio), _dur(clip["abs_path"]), at)
        if problems:
            raise ValueError("; ".join(problems))
        out = os.path.join(work, "clip.mp4")
        take = {**await asyncio.to_thread(add_take, clip["abs_path"], audio, out, at), "text": text, "voice": spoken_by, "added": library.now()}
        originals = os.path.join(library.DEFAULT_LIBRARY_DIR, ".originals")
        os.makedirs(originals, exist_ok=True)
        keep = os.path.join(originals, os.path.basename(clip["abs_path"]))
        if not os.path.exists(keep):
            shutil.copy2(clip["abs_path"], keep)
        shutil.move(out, clip["abs_path"])
        await library.mark_uploads_stale(clip_id)
        await library._exec("UPDATE clips SET edit_notes = ?, updated_at = ? WHERE id = ?",
                            (json.dumps({**(clip.get("edit_notes") or {}), "take": take}), library.now(), clip_id))
        return take
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Put a spoken take on a library clip.")
    ap.add_argument("clip_id")
    ap.add_argument("text", nargs="?", help="your take, in your words (spoken by the synthetic voice)")
    ap.add_argument("--audio", help="a recording of your take, instead of text")
    ap.add_argument("--at", type=float, default=0.0, help="seconds into the clip where the take starts")
    ap.add_argument("--voice", default=VOICE, choices=sorted(VOICES))
    a = ap.parse_args()
    if bool(a.text) == bool(a.audio):
        ap.error("give the take as text or as --audio, not both")
    try:
        print(asyncio.run(attach(a.clip_id, a.text, a.audio, a.at, a.voice)))
    except ValueError as e:
        sys.exit(f"not added: {e}")
