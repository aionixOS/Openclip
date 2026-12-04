"""Transcript extraction pipeline.

Priority order:
1) User-uploaded/manual YouTube captions
2) Auto-generated YouTube captions
3) yt-dlp subtitle extraction fallback
4) Gemini Transcribe Live (cloud speech-to-text, needs a Gemini key)
5) Local Whisper fallback
"""

import ffbin  # type: ignore
import shutil
import asyncio
import glob
import json
import logging
import os
import subprocess
from typing import Callable, Optional
from urllib.parse import parse_qs, urlparse

import ffbin  # type: ignore
import gemini_transcriber  # type: ignore

logger = logging.getLogger(__name__)


def _resolve_ytdlp_exe() -> str:
    """Resolve yt-dlp from the running virtualenv first, then PATH."""
    return ffbin.ytdlp()


def _notify(
    progress_callback: Optional[Callable[[float, str], None]],
    percent: float,
    message: str,
) -> None:
    if progress_callback is not None:
        progress_callback(percent, message)


def _extract_video_id(youtube_url: str) -> str:
    """Extract canonical YouTube video id from common URL formats."""
    parsed = urlparse(youtube_url)
    host = parsed.netloc.lower()

    if "youtu.be" in host:
        return parsed.path.strip("/")

    if "youtube.com" in host or "m.youtube.com" in host:
        if parsed.path == "/watch":
            return parse_qs(parsed.query).get("v", [""])[0]
        if parsed.path.startswith("/shorts/"):
            return parsed.path.split("/shorts/")[-1].split("/")[0]
        if parsed.path.startswith("/embed/"):
            return parsed.path.split("/embed/")[-1].split("/")[0]

    return ""


def _normalize_transcript_items(items: list[object]) -> list[dict]:
    segments: list[dict] = []
    for item in items:
        if isinstance(item, dict):
            text = str(item.get("text", "")).strip()
            start = float(item.get("start", 0.0))
            duration = float(item.get("duration", 0.0))
        else:
            text = str(getattr(item, "text", "")).strip()
            start = float(getattr(item, "start", 0.0))
            duration = float(getattr(item, "duration", 0.0))

        if not text:
            continue

        end = max(start + duration, start + 0.2)
        segments.append({"start": start, "end": end, "text": text})

    return segments


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

async def extract_captions(
    youtube_url: str,
    video_path: str,
    progress_callback: Optional[Callable[[float, str], None]] = None,
    gemini_api_key: str = "",
    whisper_model: str = "base",
) -> list[dict]:
    """
    Extract a transcript for the given video.

    Strategy: try YouTube manual captions first, then auto captions,
    fall back to local Whisper transcription if captions are unavailable.

    Args:
        youtube_url:       Original YouTube URL (used to fetch captions).
        video_path:        Absolute path to the downloaded video file (used for Whisper fallback).

    Returns:
        A list of segment dicts::

            [{"start": 0.0, "end": 5.2, "text": "Hey welcome back..."}, ...]
    """
    _notify(progress_callback, 5, "Checking user-provided captions...")
    logger.info("Trying transcript API manual captions...")
    result = await _get_transcript_api_captions(youtube_url, generated=False)
    if result:
        logger.info("Found transcript API manual captions (%d segments)", len(result))
        _notify(progress_callback, 25, "Using user-provided captions")
        return result
    logger.info("No transcript API manual captions found")

    _notify(progress_callback, 30, "Checking auto-generated captions...")
    logger.info("Trying transcript API auto captions...")
    result = await _get_transcript_api_captions(youtube_url, generated=True)
    if result:
        logger.info("Found transcript API auto captions (%d segments)", len(result))
        _notify(progress_callback, 55, "Using auto-generated captions")
        return result
    logger.info("No transcript API auto captions found")

    _notify(progress_callback, 60, "Fallback: yt-dlp manual captions...")
    result = await _get_manual_captions(youtube_url)
    if result:
        _notify(progress_callback, 75, "Using yt-dlp manual captions")
        return result

    _notify(progress_callback, 80, "Fallback: yt-dlp auto captions...")
    result = await _get_auto_captions(youtube_url)
    if result:
        _notify(progress_callback, 90, "Using yt-dlp auto captions")
        return result

    # No captions on YouTube: transcribe the audio ourselves. Gemini
    # Transcribe Live runs in the cloud (fast, nothing heavy to install);
    # local Whisper is the fallback when there's no Gemini key or it fails.
    gemini_api_key = gemini_api_key or os.environ.get("GEMINI_API_KEY", "")
    if gemini_api_key:
        _notify(progress_callback, 91, "No YouTube captions found. Transcribing with Gemini Live...")
        try:
            def live_progress(pct: float, msg: str) -> None:
                _notify(progress_callback, 91 + pct * 0.09, msg)

            segments = await gemini_transcriber.transcribe(video_path, gemini_api_key, live_progress)
            if segments:
                _notify(progress_callback, 100, "Gemini Live transcription complete")
                return segments
            logger.warning("Gemini Live returned no speech")
        except Exception as exc:
            logger.warning("Gemini Live transcription failed: %s", exc)
            _notify(progress_callback, 92, f"Warning: Gemini Live failed ({exc}). Trying Whisper...")

    _notify(progress_callback, 92, "Running Whisper speech-to-text...")
    logger.info("Falling back to Whisper transcription...")
    segments = await _get_whisper_transcript(video_path, whisper_model)
    if segments:
        _notify(progress_callback, 100, "Whisper transcription complete")
    return segments


async def _get_transcript_api_captions(youtube_url: str, generated: bool) -> list[dict]:
    """Fetch captions via YouTube Transcript API (fast path)."""

    def _fetch() -> list[dict]:
        try:
            from youtube_transcript_api import YouTubeTranscriptApi  # type: ignore
        except Exception:
            logger.info("youtube-transcript-api not installed")
            return []

        video_id = _extract_video_id(youtube_url)
        if not video_id:
            logger.warning("Could not parse YouTube video id from URL: %s", youtube_url)
            return []

        try:
            if hasattr(YouTubeTranscriptApi, "list_transcripts"):
                # youtube-transcript-api < 1.0 (class method)
                transcript_list = YouTubeTranscriptApi.list_transcripts(video_id)
            else:
                # 1.x removed list_transcripts(); calling it raised and was
                # swallowed, so this fast path silently never worked.
                transcript_list = YouTubeTranscriptApi().list(video_id)
        except Exception as exc:
            logger.info("Transcript API list failed: %s", exc)
            return []

        language_candidates = ["en", "en-US", "en-GB"]

        try:
            if generated:
                transcript = transcript_list.find_generated_transcript(language_candidates)
            else:
                transcript = transcript_list.find_manually_created_transcript(language_candidates)
            return _normalize_transcript_items(list(transcript.fetch()))
        except Exception:
            pass

        # Fallback: use any transcript matching generated/manual mode.
        try:
            for transcript in transcript_list:
                is_generated = bool(getattr(transcript, "is_generated", False))
                if is_generated == generated:
                    return _normalize_transcript_items(list(transcript.fetch()))
        except Exception:
            return []

        return []

    return await asyncio.to_thread(_fetch)


# ---------------------------------------------------------------------------
# Strategy 1: YouTube captions via yt-dlp
# ---------------------------------------------------------------------------

async def _get_manual_captions(youtube_url: str) -> list[dict]:
    """
    Use yt-dlp to download manual creator captions as a ``.vtt`` file.
    """
    import tempfile
    work_dir = tempfile.mkdtemp(prefix="openclip_subs_")
    output_template = os.path.join(work_dir, "%(id)s")

    cmd = [
        _resolve_ytdlp_exe(),
        "--no-playlist",
        "--ignore-config",
        "--no-warnings",
        "--write-sub",
        "--skip-download",
        "--js-runtimes", "node",
        "--extractor-args", "youtube:player_client=web,default",
        "--sub-format", "json3",
        "--sub-langs", "en.*,en",
        "--socket-timeout", "30",
        "-o", output_template,
        youtube_url,
    ]

    env = os.environ.copy()
    # Add local bin directory to PATH for bundled ffmpeg
    backend_dir = os.path.dirname(os.path.abspath(__file__))
    bin_dir = os.path.join(backend_dir, "bin")
    env["PATH"] = env.get("PATH", "") + os.pathsep + bin_dir

    try:
        logger.info("Running yt-dlp for manual captions...")
        result = await asyncio.to_thread(
            subprocess.run, cmd, capture_output=True, text=True, timeout=60,  # type: ignore
            encoding="utf-8", errors="replace", env=env
        )
        logger.info("yt-dlp manual captions exited with code %d", result.returncode)
        if result.returncode != 0:
            return []
        json_files = glob.glob(os.path.join(work_dir, "*.json3"))
        if not json_files:
            logger.info("No manual caption files found")
            return []
        return _parse_json3(json_files[0])
    except subprocess.TimeoutExpired:
        logger.warning("YouTube manual caption extraction timed out")
        return []
    except Exception as exc:
        logger.warning("YouTube manual caption extraction failed: %s", exc)
        return []

async def _get_auto_captions(youtube_url: str) -> list[dict]:
    """
    Use yt-dlp to download auto-generated captions as a ``.vtt`` file.
    """
    import tempfile
    work_dir = tempfile.mkdtemp(prefix="openclip_subs_")
    output_template = os.path.join(work_dir, "%(id)s")

    cmd = [
        _resolve_ytdlp_exe(),
        "--no-playlist",
        "--ignore-config",
        "--no-warnings",
        "--write-auto-sub",
        "--skip-download",
        "--js-runtimes", "node",
        "--extractor-args", "youtube:player_client=web,default",
        "--sub-format", "json3",
        "--sub-langs", "en.*,en",
        "--socket-timeout", "30",
        "-o", output_template,
        youtube_url,
    ]

    env = os.environ.copy()
    # Add local bin directory to PATH for bundled ffmpeg
    backend_dir = os.path.dirname(os.path.abspath(__file__))
    bin_dir = os.path.join(backend_dir, "bin")
    env["PATH"] = env.get("PATH", "") + os.pathsep + bin_dir

    try:
        logger.info("Running yt-dlp for auto-captions: %s", " ".join(cmd))
        result = await asyncio.to_thread(
            subprocess.run, cmd, capture_output=True, text=True, timeout=90,  # type: ignore
            encoding="utf-8", errors="replace", env=env,
        )
        logger.info("yt-dlp auto-captions exited with code %d", result.returncode)
        if result.returncode != 0:
            logger.warning("yt-dlp stderr: %s", result.stderr[:500] if result.stderr else "none")
            return []
        json_files = glob.glob(os.path.join(work_dir, "*.json3"))
        if not json_files:
            logger.warning("No JSON3 subtitle files found in %s", work_dir)
            return []
        return _parse_json3(json_files[0])
    except subprocess.TimeoutExpired:
        logger.warning("YouTube auto caption extraction timed out after 90s")
        return []
    except Exception as exc:
        logger.warning("YouTube auto caption extraction failed: %s", exc)
        return []


# ---------------------------------------------------------------------------
# JSON3 parser
# ---------------------------------------------------------------------------

def _parse_json3(json_path: str) -> list[dict]:
    """
    Parse a YouTube JSON3 subtitle file into transcript segments with word timings.
    """
    segments: list[dict] = []

    with open(json_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    events = data.get("events", [])
    
    for event in events:
        if "segs" not in event:
            continue
            
        t_start_ms = event.get("tStartMs", 0)
        d_duration_ms = event.get("dDurationMs", 0)
        
        # Build segment text and word array
        seg_text = ""
        words = []
        
        segs = event["segs"]
        for i, s in enumerate(segs):
            raw_word = str(s.get("utf8", ""))
            if not raw_word.strip() or raw_word == "\n":
                continue
                
            offset_ms = float(s.get("tOffsetMs", 0))
            word_start = (t_start_ms + offset_ms) / 1000.0
            
            # Estimate word end: If next word exists, use its start. Else, use event end.
            if i + 1 < len(segs) and "tOffsetMs" in segs[i+1]:
                word_end = (float(t_start_ms) + float(segs[i+1]["tOffsetMs"])) / 1000.0
            else:
                # Provide a minimum padding if duration is missing
                fallback_dur = max(float(d_duration_ms), offset_ms + 300.0)
                word_end = (float(t_start_ms) + fallback_dur) / 1000.0
                
            words.append({
                "word": str(raw_word).strip(),
                "start": word_start,
                "end": word_end
            })
            seg_text += raw_word
            
        seg_text = str(seg_text).strip()
        if not seg_text or not words:
            continue
            
        start_sec = words[0]["start"]
        end_sec = words[-1]["end"]
        
        # Merge if very close to previous segment
        if segments and start_sec - segments[-1]["end"] < 0.5:
            last_seg = segments[-1]
            last_seg["end"] = max(last_seg["end"], end_sec)
            last_seg["text"] += " " + seg_text
            last_seg["words"].extend(words) # type: ignore
        else:
            segments.append({
                "start": start_sec,
                "end": end_sec,
                "text": seg_text,
                "words": words
            })

    logger.info("Parsed %d segments from JSON3 file", len(segments))
    return segments


# ---------------------------------------------------------------------------
# Strategy 2: Local Whisper transcription
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# whisper.cpp (Metal) — large-v3-turbo, shared with Creative Studio's model folder
# ---------------------------------------------------------------------------

WHISPER_CLI = os.getenv("WHISPER_CLI") or shutil.which("whisper-cli") or "/opt/homebrew/bin/whisper-cli"
WHISPER_CPP_MODEL = os.path.expanduser(os.getenv("WHISPER_CPP_MODEL", "~/CreativeStudio/engine/.whisper/ggml-large-v3-turbo.bin"))
WHISPER_CPP_MODEL_BYTES = {"ggml-large-v3-turbo.bin": 1624555275}  # a partial download is refused, not used
TRANSCRIBER = os.getenv("TRANSCRIBER", "cpp")
CPP_TIMEOUT_MIN, CPP_TIMEOUT_PER_AUDIO_S = 600.0, 1.0  # ponytail: 1x realtime ceiling; turbo runs ~8x  # "cpp" = whisper.cpp first, openai-whisper as fallback


class CppUnavailable(RuntimeError):
    pass


def cpp_segments(doc: dict) -> list[dict]:
    """
    whisper.cpp -oj JSON -> our segments [{start, end, text}] in seconds.
    Offsets are integer milliseconds. Keeps time monotonic and drops empty lines and the
    back-to-back repeats whisper produces when it loops on music or silence.
    """
    out: list[dict] = []
    for seg in doc.get("transcription") or []:
        text = (seg.get("text") or "").strip()
        off = seg.get("offsets") or {}
        if not text or "from" not in off or "to" not in off:
            continue
        start = max(off["from"] / 1000.0, out[-1]["start"] if out else 0.0)
        end = max(off["to"] / 1000.0, start)
        if out and text == out[-1]["text"]:
            out[-1]["end"] = end  # a repeat loop: extend instead of duplicating
            continue
        out.append({"start": round(start, 3), "end": round(end, 3), "text": text})
    return out


def _cpp_transcribe(video_path: str) -> list[dict]:
    """Run whisper-cli on a 16 kHz mono WAV of the video. Raises CppUnavailable/RuntimeError so the caller can fall back."""
    import json as _json
    import tempfile
    if not os.path.isfile(WHISPER_CLI) or not os.access(WHISPER_CLI, os.X_OK):
        raise CppUnavailable(f"whisper-cli not found at {WHISPER_CLI}")
    want = WHISPER_CPP_MODEL_BYTES.get(os.path.basename(WHISPER_CPP_MODEL))
    if not os.path.isfile(WHISPER_CPP_MODEL) or (want and os.path.getsize(WHISPER_CPP_MODEL) != want):
        raise CppUnavailable(f"whisper.cpp model missing or incomplete: {WHISPER_CPP_MODEL}")
    with tempfile.TemporaryDirectory(prefix="openclip-wcpp-") as tmp:
        wav = os.path.join(tmp, "audio.wav")
        r = subprocess.run([ffbin.ffmpeg(), "-v", "error", "-y", "-i", video_path, "-map", "0:a:0", "-vn", "-ac", "1", "-ar", "16000",
                            "-c:a", "pcm_s16le", wav], capture_output=True, text=True)
        if r.returncode != 0 or not os.path.exists(wav):
            raise RuntimeError(f"ffmpeg could not extract audio: {r.stderr[-300:]}")
        seconds = (os.path.getsize(wav) - 44) / 32000
        base = os.path.join(tmp, "out")
        # -mc 0: no carried-over text context, the standard guard against repetition loops on long streams
        cmd = [WHISPER_CLI, "-m", WHISPER_CPP_MODEL, "-f", wav, "-l", os.getenv("WHISPER_LANG", "auto"), "-oj", "-of", base,
               "-np", "-mc", "0", "-t", str(min(8, os.cpu_count() or 4))]
        limit = max(CPP_TIMEOUT_MIN, seconds * CPP_TIMEOUT_PER_AUDIO_S)
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=limit)
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"whisper.cpp timed out after {limit:.0f}s")
        if r.returncode != 0:
            raise RuntimeError(f"whisper.cpp exited {r.returncode}: {r.stderr[-300:]}")
        try:
            doc = _json.load(open(base + ".json", encoding="utf-8", errors="replace"))
        except (OSError, ValueError) as e:
            raise RuntimeError(f"whisper.cpp output unreadable: {e}")
    segments = cpp_segments(doc)
    if not segments and seconds > 30:
        raise RuntimeError("whisper.cpp returned no speech")
    return segments


async def _get_whisper_transcript(video_path: str, whisper_model: str = "base") -> list[dict]:
    """Local transcription: whisper.cpp large-v3-turbo on Metal when enabled, openai-whisper (whisper_model) otherwise or on any failure."""
    if TRANSCRIBER == "cpp":
        try:
            segs = await asyncio.to_thread(_cpp_transcribe, video_path)
            logger.info("whisper.cpp produced %d segments", len(segs))
            return segs
        except Exception as e:
            logger.warning("whisper.cpp failed (%s); falling back to openai-whisper", e)
    return await _get_openai_whisper_transcript(video_path, whisper_model)


async def _get_openai_whisper_transcript(
    video_path: str,
    whisper_model: str = "base",
) -> list[dict]:
    """
    Transcribe a video locally using OpenAI's open-source Whisper model.
    """
    def _do_transcribe() -> list[dict]:
        try:
            import whisper  # type: ignore[import-untyped]
        except ImportError:
            logger.error("openai-whisper is not installed — cannot transcribe")
            return []
            
        model = whisper.load_model(whisper_model or "base")
        result = model.transcribe(video_path)

        segments: list[dict] = []
        for seg in result.get("segments", []):
            segments.append({
                "start": float(seg["start"]),
                "end": float(seg["end"]),
                "text": seg["text"].strip(),
            })

        return segments

    segments: list[dict] = await asyncio.to_thread(_do_transcribe)  # type: ignore
    logger.info("Whisper produced %d segments", len(segments))
    return segments
