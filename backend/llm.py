"""
llm.py — Multi-provider LLM integration for clip suggestion (v4.0 Map-Reduce).
"""

import json
import re
import logging
import asyncio
import random
from typing import Optional, Callable

import httpx  # type: ignore
from tenacity import retry, stop_after_attempt, wait_random_exponential, retry_if_exception_type

logger = logging.getLogger(__name__)

_TIMEOUT = 120.0

# Rate limit tracking - stores the last retry-after value
_last_retry_after: float = 0.0

# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

async def get_clip_suggestions(
    transcript: list[dict],
    provider: str,
    api_key: str,
    model: str,
    video_duration: float,
    progress_callback: Optional[Callable[[str, float, str], None]] = None,
    strategy=None,
    signals: Optional[list[dict]] = None,
    learned: str = "",
) -> list[dict]:
    """
    Map-Reduce approach to stay under TPM limits.
    
    Phase 1 (Map): Split transcript into chunks,
                   find candidates in each chunk
    Phase 2 (Reduce): Rank all candidates,
                      return final top 5-10 clips
    """
    if not transcript:
        logger.warning("Empty transcript — skipping LLM call")
        return []

    def progress(stage: str, pct: float, msg: str):
        if progress_callback:
            progress_callback(stage, pct, msg)
        else:
            logger.info(f"Progress: [{stage}] {pct}% - {msg}")

    # Step 1 — Split into chunks of max 8 minutes each (larger chunks = fewer API calls)
    chunks = _chunk_transcript(transcript, chunk_minutes=8)
    if strategy is not None and strategy.pick_brief:
        return await _strategy_picks(chunks, video_duration, provider, api_key, model, strategy, signals or [], progress, learned)

    logger.info(f"Split transcript into {len(chunks)} chunks for processing")

    # Step 2 — Get candidates from each chunk (MAP)
    all_candidates = []
    for i, chunk in enumerate(chunks):
        progress(
            "analyzing",
            55 + (i / len(chunks) * 15),
            f"Analyzing part {i+1} of {len(chunks)}..."
        )
        candidates = await _analyze_chunk(chunk, i, len(chunks), provider, api_key, model)
        all_candidates.extend(candidates)

        # Add delay between chunks to avoid rate limits (skip delay on last chunk)
        # Use 4-6 second delay with jitter to stay well under 50 RPM limit
        if i < len(chunks) - 1:
            base_delay = 4.0
            jitter = random.uniform(0, 2.0)  # Add 0-2s random jitter
            delay_seconds = base_delay + jitter
            logger.info(f"Rate limit protection: waiting {delay_seconds:.1f}s before next chunk...")
            await asyncio.sleep(delay_seconds)

    # Step 3 — If only 1 chunk, candidates are already final
    if len(chunks) == 1:
        return _validate_suggestions(all_candidates, video_duration)

    # Step 4 — Rank all candidates (REDUCE)
    # Add delay before reduce step to avoid hitting rate limits
    await asyncio.sleep(random.uniform(3.0, 5.0))

    progress("analyzing", 72, "Ranking best moments...")
    final_clips = await _rank_candidates(all_candidates, video_duration, provider, api_key, model)
    progress("analyzing", 75, f"Found {len(final_clips)} clips")

    return _validate_suggestions(final_clips, video_duration)


async def _strategy_picks(chunks, video_duration, provider, api_key, model, strategy, signals, progress, learned: str = "") -> list[dict]:
    """
    Moment-first picking for a strategy with its own brief. The model scores each moment on the strategy's
    dimensions; the ranking and threshold happen in code (strategies.select), not in a second LLM pass.
    """
    import strategies  # local: llm stays importable without it
    found: list[dict] = []
    for i, chunk in enumerate(chunks):
        progress("analyzing", 55 + (i / len(chunks) * 18), f"Looking for moments in part {i+1} of {len(chunks)}...")
        lo, hi = chunk[0]["start"], chunk[-1]["end"]
        events = [e for e in signals if lo <= e["t"] <= hi]
        raw = await _call_provider_with_retry(provider, api_key, model, _build_moment_prompt(chunk, events, strategy, learned))
        found.extend(_parse_llm_json(raw))
    lo_len, hi_len = strategy.length
    fitted = _filter_suggestions(found, video_duration, min_dur=3, target_min=lo_len, target_max=hi_len)
    strategies.select(strategy, fitted)  # scores every pick and flags the ones to render ("selected")
    return sorted(fitted, key=lambda s: s["start"])  # the whole pool; the caller renders the selected ones


def _build_moment_prompt(chunk: list[dict], events: list[dict], strategy, learned: str = "") -> str:
    dims = ", ".join(f'"{k}"' for k in strategy.score_weights)
    ev = "\n".join(f"[{e['t']:.1f}s] {e['kind']}" for e in events) or "(none detected)"
    lo, hi = strategy.length
    lesson = f"\nWHAT HAS WORKED ON THIS CHANNEL (measured, use it as a tie-breaker, not a rule):\n{learned}\n" if learned else ""
    return f"""{strategy.pick_brief}
{lesson}
This section runs from {chunk[0]['start']:.0f}s to {chunk[-1]['end']:.0f}s. Timestamps are plain seconds.

AUDIO AND PICTURE EVENTS (detected automatically; non-verbal moments live here):
{ev}

TRANSCRIPT (may be sparse or missing for non-verbal moments):
{_format_transcript(chunk)}

Rules:
- 0 to 5 moments. Score honestly: every moment you list is ranked, and only the strongest get made.
- Each clip is {lo}-{hi} seconds: from just before the moment to just after its payoff.
- Score each moment 1-10 on {dims}. Be strict: 7+ means you would replay it.
- "context" = understandable with no explanation. "replay" = people would watch it twice or share it.
- "moment_type" is one of: aura, calm_before_chaos, cinematic, cold, unexpected, gaming, satisfying, atmospheric.
- "reason" says in one sentence WHY the moment is interesting (not what happens).
- "hook": 3-6 words that make someone stay, without spoiling the payoff or inventing context.
- Title: short, natural, curiosity-driven, at most one emoji, no fake context, no streamer name unless it matters.
- No profanity or slurs.

Return ONLY a JSON array:
[{{"start": <float>, "end": <float>, "moment_type": "<type>", "reason": "<why>", "hook": "<3-6 words>",
  "scores": {{{", ".join(f'"{k}": <1-10>' for k in strategy.score_weights)}}},
  "title": "<title>", "description": "<1-2 sentences about the moment>", "hashtags": ["#tag"], "tags": ["keyword"]}}]
If nothing is worth clipping return []"""


def _chunk_transcript(
    transcript: list[dict],
    chunk_minutes: int = 3
) -> list[list[dict]]:
    """
    Split transcript segments into chunks of N minutes.
    """
    chunk_seconds = chunk_minutes * 60
    overlap = 15  # seconds
    chunks = []
    start = 0.0
    
    while start < transcript[-1]["end"]:
        end = start + chunk_seconds + overlap
        chunk = [
            seg for seg in transcript
            if seg["start"] >= start and seg["start"] < end
        ]
        if chunk:
            chunks.append(chunk)
        start += chunk_seconds  # next chunk starts without overlap
        
    return chunks


async def _analyze_chunk(
    chunk: list[dict],
    chunk_index: int,
    total_chunks: int,
    provider: str,
    api_key: str,
    model: str
) -> list[dict]:
    """
    Send ONE chunk to LLM. Stay under 1500 tokens.
    """
    prompt = _build_chunk_prompt(chunk, chunk_index, total_chunks)
    raw = await _call_provider_with_retry(provider, api_key, model, prompt)
    logger.info(f"LLM raw response for chunk {chunk_index+1}: {raw[:500]}")
    parsed = _parse_llm_json(raw)
    logger.info(f"Parsed {len(parsed)} clips from chunk {chunk_index+1}")
    return parsed


async def _rank_candidates(
    candidates: list[dict],
    video_duration: float, # passed for consistency but might not be used here
    provider: str,
    api_key: str,
    model: str
) -> list[dict]:
    """
    Final reduce step. Send ALL candidates to LLM
    and ask it to pick the best 5-10.
    """
    prompt = _build_reduce_prompt(candidates)
    raw = await _call_provider_with_retry(provider, api_key, model, prompt)
    return _parse_llm_json(raw)


def _format_transcript(segments: list[dict]) -> str:
    """
    Format segments as readable timestamped text.
    """
    lines = []
    for seg in segments:
        text = seg['text'].strip()
        if not text:
            continue
        # Plain seconds, the unit the prompts ask for: shown mm:ss, local models
        # answer in mm.ss (3:29 -> 3.29), producing ~1s clips that validation drops.
        lines.append(f"[{seg['start']:.1f}s-{seg['end']:.1f}s] {text}")
    return "\n".join(lines)


def _format_candidates(candidates: list[dict]) -> str:
    """
    Format candidates list as compact text for reduce step.
    """
    lines = []
    for i, c in enumerate(candidates):
        start_m = int(c['start'] // 60)
        start_s = int(c['start'] % 60)
        end_m = int(c['end'] // 60)
        end_s = int(c['end'] % 60)
        # Seconds alongside mm:ss: the reduce prompt asks for float seconds, and with
        # only mm:ss shown local models echo minutes back (e.g. 12.3), zeroing durations.
        lines.append(f"{i+1}. [{start_m:02d}:{start_s:02d}-{end_m:02d}:{end_s:02d}] start={c['start']:.1f}s end={c['end']:.1f}s \"{c.get('title','')}\" score:{c.get('viral_score',0)} | {c.get('reason','')}")
    return "\n".join(lines)


def _validate_suggestions(
    suggestions: list[dict],
    video_duration: float
) -> list[dict]:
    """
    Final validation pass on all suggestions.
    Keeps picks of 5s+, padded/trimmed to 60-80s, without overlaps.
    """
    logger.info(f"RAW LLM SUGGESTIONS RECEIVED FOR VALIDATION ({len(suggestions)} clips): {suggestions}")

    if not suggestions:
        logger.warning("No suggestions received from LLM at all")
        return []

    # One pass: keep every pick of 5s+, pad short ones to 60s around the moment, trim past 80s.
    # (A strict-first pass used to return early whenever ANY pick was 45s+, discarding all the
    # shorter picks — which is most of them, since local models pick 10-25s moments.)
    kept = _filter_suggestions(suggestions, video_duration, min_dur=5, target_min=60, target_max=80)
    logger.info(f"Validation kept {len(kept)} of {len(suggestions)} clips")
    return kept


def _filter_suggestions(
    suggestions: list[dict],
    video_duration: float,
    min_dur: float,
    target_min: float,
    target_max: float,
) -> list[dict]:
    """
    Filter and adjust clip suggestions within duration bounds.
    Returns non-overlapping clips sorted by start time.
    """
    import copy
    valid = []
    for s in suggestions:
        s = copy.deepcopy(s)  # don't mutate originals (needed for fallback)

        # Swap if start > end
        if s["start"] > s["end"]:
            s["start"], s["end"] = s["end"], s["start"]

        # Clamp to valid bounds
        s["start"] = max(0, s["start"])
        s["end"] = min(s["end"], video_duration)

        if s["start"] >= s["end"]:
            continue

        dur = s["end"] - s["start"]

        if dur < min_dur:
            logger.warning(f"Dropping clip - too short ({dur:.1f}s < {min_dur}s): {s.get('title')}")
            continue
        if dur < target_min:
            # Models pick the moment, not the minute around it: pad ~40% before (build-up) and
            # ~60% after (reaction), shifting the window when it hits either end of the video.
            pad = target_min - dur
            start = s["start"] - pad * 0.4
            end = s["end"] + pad * 0.6
            if start < 0:
                end, start = end - start, 0.0
            if end > video_duration:
                start, end = max(0.0, start - (end - video_duration)), video_duration
            s["start"], s["end"] = start, end
            dur = s["end"] - s["start"]
            logger.info(f"Padded short clip to {dur:.1f}s around the moment: {s.get('title')}")
        if dur > target_max:
            s["end"] = s["start"] + target_max
            dur = target_max
            logger.info(f"Trimmed long clip to {target_max}s: {s.get('title')}")

        valid.append(s)

    # Remove overlaps, keeping the higher-scored clip of any overlapping pair
    kept: list[dict] = []
    for s in sorted(valid, key=lambda x: -x.get("viral_score", 0)):
        if all(s["end"] <= k["start"] or s["start"] >= k["end"] for k in kept):
            kept.append(s)
    return sorted(kept, key=lambda x: x["start"])


def _build_chunk_prompt(chunk: list[dict], chunk_index: int, total_chunks: int) -> str:
    # Get the time bounds of this chunk
    chunk_start = chunk[0]["start"] if chunk else 0
    chunk_end = chunk[-1]["end"] if chunk else 0

    return f"""You are a viral video editor.
This is part {chunk_index+1} of {total_chunks} of a YouTube video transcript.
This section covers timestamps from {chunk_start:.0f}s to {chunk_end:.0f}s.

Find the 3-5 BEST moments in this section suitable for viral short clips.

Rules:
- Each clip MUST be between 60 and 80 seconds long: end minus start is 60 to 80. This is STRICT.
  Example: a moment starting at 312.0 ends between 372.0 and 392.0. If the funny/key moment itself is
  short, widen the clip to include its build-up before and the reaction after until it reaches 60 seconds.
- Clips MUST stay within this section's bounds: {chunk_start:.0f}s to {chunk_end:.0f}s
- Must start and end at natural speech boundaries
- Only pick genuinely strong moments
- You MUST return at least 2-3 clips for this section so we have enough options
- Make sure "start" and "end" are float numbers of seconds
- Generate a catchy, clickbait-style title for each clip (max 8 words)
- Generate a natural 1-2 sentence description saying what happens in the clip, written for viewers
- No profanity, slurs or explicit words in the title or description, even if the transcript has them
- Generate 3-5 relevant hashtags for social media (e.g. #motivation #viral)
- Generate 3-5 SEO tags/keywords (single words or short phrases)

TRANSCRIPT SECTION:
{_format_transcript(chunk)}

Return ONLY JSON array:
[
  {{
    "start": <float seconds>,
    "end": <float seconds>,
    "title": "<catchy clickbait title, max 8 words>",
    "reason": "<one sentence>",
    "description": "<1-2 sentences for viewers>",
    "viral_score": <1-10>,
    "hashtags": ["#tag1", "#tag2", "#tag3"],
    "tags": ["keyword1", "keyword2", "keyword3"]
  }}
]
If no strong moments found return: []"""


def _build_reduce_prompt(candidates: list[dict]) -> str:
    return f"""You are a viral video editor.
Below are candidate clip moments found across a YouTube video.
Select the best clips for maximum viral potential.

CANDIDATES:
{_format_candidates(candidates)}

Rules:
- Return between 5 and 10 clips (each STRICTLY between 60 and 80 seconds long)
- You MUST return AT LEAST 5 clips. This is a strict requirement!
- No overlapping timestamps
- Sort by start time ascending
- "start" and "end" must be float numbers of seconds
- Adjust start/end timestamps if needed to ensure each clip is 60-80 seconds
- Keep the existing title, reason, description, viral_score, hashtags, and tags from candidates

Return ONLY the selected candidates as JSON array in the exact same format. Do not remove any fields.
[
  {{
    "start": <float seconds>,
    "end": <float seconds>,
    "title": "<catchy clickbait title, max 8 words>",
    "reason": "<one sentence>",
    "description": "<1-2 sentences for viewers>",
    "viral_score": <1-10>,
    "hashtags": ["#tag1", "#tag2", "#tag3"],
    "tags": ["keyword1", "keyword2", "keyword3"]
  }}
]"""

# ---------------------------------------------------------------------------
# Provider wrappers
# ---------------------------------------------------------------------------

class RateLimitError(Exception):
    """Custom exception for rate limit errors with retry-after support."""
    def __init__(self, message: str, retry_after: float = 0):
        super().__init__(message)
        self.retry_after = retry_after


def _get_retry_wait():
    """Custom wait strategy that respects retry-after header."""
    # Use random exponential backoff: min=5s, max=120s
    return wait_random_exponential(multiplier=2, min=5, max=120)


@retry(
    stop=stop_after_attempt(6),  # 6 attempts total
    wait=_get_retry_wait(),
    reraise=True
)
async def _call_provider_with_retry(provider: str, api_key: str, model: str, prompt: str) -> str:
    global _last_retry_after

    dispatch = {
        "openai": _call_openai,
        "anthropic": _call_anthropic,
        "gemini": _call_gemini,
        "ollama": _call_ollama,
    }
    handler = dispatch.get(provider)
    if handler is None:
        raise ValueError(f"Unknown LLM provider: {provider}")

    # If we recently hit a rate limit, wait the specified time before trying
    if _last_retry_after > 0:
        wait_time = _last_retry_after
        _last_retry_after = 0  # Reset after using
        logger.info(f"Respecting previous retry-after: waiting {wait_time}s...")
        await asyncio.sleep(wait_time)

    try:
        return await handler(prompt, api_key, model)
    except httpx.HTTPStatusError as e:
        if e.response.status_code == 429:
            # Parse retry-after header if present
            retry_after_str = e.response.headers.get("retry-after", "")
            try:
                retry_after = float(retry_after_str) if retry_after_str else 30.0
            except ValueError:
                retry_after = 30.0  # Default 30s if header is malformed

            # Add jitter to prevent thundering herd
            retry_after += random.uniform(1, 5)
            _last_retry_after = retry_after

            logger.warning(f"Rate limit hit (429). retry-after header: {retry_after_str}. Waiting {retry_after:.1f}s...")
            await asyncio.sleep(retry_after)
        raise
    except RuntimeError as e:
        # Handle Gemini rate limit and timeout errors (raised as RuntimeError)
        error_str = str(e).lower()
        if "rate limit" in error_str or "quota" in error_str:
            retry_after = 30.0 + random.uniform(5, 15)  # 35-45 seconds
            _last_retry_after = retry_after
            logger.warning(f"Gemini rate limit detected. Waiting {retry_after:.1f}s...")
            await asyncio.sleep(retry_after)
        elif "timeout" in error_str:
            # For timeouts, wait a bit less but still retry
            retry_after = 10.0 + random.uniform(2, 5)
            logger.warning(f"Gemini timeout. Waiting {retry_after:.1f}s before retry...")
            await asyncio.sleep(retry_after)
        raise


async def _call_openai(prompt: str, api_key: str, model: str) -> str:
    model = model or "gpt-4o"
    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        resp = await client.post(
            "https://api.openai.com/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": model,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0.3,
            },
        )
        resp.raise_for_status()
        data = resp.json()
        return data["choices"][0]["message"]["content"]


async def _call_anthropic(prompt: str, api_key: str, model: str) -> str:
    model = model or "claude-sonnet-5-5"
    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        resp = await client.post(
            "https://api.anthropic.com/v1/messages",
            headers={
                "x-api-key": api_key,
                "anthropic-version": "2023-06-01",
                "Content-Type": "application/json",
            },
            json={
                "model": model,
                "max_tokens": 4096,
                "messages": [{"role": "user", "content": prompt}],
            },
        )
        resp.raise_for_status()
        data = resp.json()
        return data["content"][0]["text"]


async def _call_gemini(prompt: str, api_key: str, model: str) -> str:
    # Use the user's specified model, or fall back to gemini-3.5-flash
    model = model or "gemini-3.5-flash"
    logger.info(f"Calling Gemini with model: {model}")

    def _do_call() -> str:
        try:
            from google import genai
            from google.genai import types
        except ImportError as exc:
            raise RuntimeError(
                "Gemini SDK missing. Install with: pip install google-genai"
            ) from exc

        effective_api_key = api_key or ""
        if not effective_api_key:
            import os
            effective_api_key = os.environ.get("GEMINI_API_KEY", "")
        if not effective_api_key:
            raise RuntimeError("Gemini API key missing. Set it in Settings or GEMINI_API_KEY env var.")

        # Create client with explicit timeout via http_options
        client = genai.Client(
            api_key=effective_api_key,
            http_options={"timeout": 90000}  # 90 second timeout in milliseconds
        )

        # Simplified config - no tools or thinking mode to reduce token usage
        generate_content_config = types.GenerateContentConfig(
            temperature=0.3,
            response_mime_type="application/json",
        )

        try:
            logger.info(f"Sending prompt to Gemini ({len(prompt)} chars)...")
            # Use non-streaming for simpler, more reliable responses
            response = client.models.generate_content(
                model=model,
                contents=prompt,
                config=generate_content_config,
            )
            result = response.text or "[]"
            logger.info(f"Gemini response received ({len(result)} chars)")
            return result
        except Exception as e:
            error_str = str(e).lower()
            logger.error(f"Gemini API error: {e}")
            # Handle Gemini rate limit errors
            if "429" in error_str or "resource_exhausted" in error_str or "quota" in error_str:
                logger.warning(f"Gemini rate limit detected: {e}")
                raise RuntimeError(f"Rate limit: {e}")
            # Handle timeout errors
            if "timeout" in error_str or "deadline" in error_str:
                logger.warning(f"Gemini timeout detected: {e}")
                raise RuntimeError(f"Timeout: {e}")
            raise

    # Use asyncio.wait_for with timeout to prevent hanging
    try:
        return await asyncio.wait_for(
            asyncio.to_thread(_do_call),
            timeout=120.0  # 120 second overall timeout
        )
    except asyncio.TimeoutError:
        logger.error("Gemini API call timed out after 120 seconds")
        raise RuntimeError("Gemini API timeout - the model is taking too long to respond")


async def _call_ollama(prompt: str, api_key: str, model: str) -> str:
    model = model or "llama3"
    # Local models are slower than hosted APIs; reasoning models (qwen3) must not
    # think, or their bracket-laden reasoning breaks _parse_llm_json. Default
    # num_ctx (4096) truncates an 8-minute transcript chunk.
    async with httpx.AsyncClient(timeout=600.0) as client:
        resp = await client.post(
            "http://localhost:11434/api/generate",
            json={
                "model": model,
                "prompt": prompt,
                "stream": False,
                "think": False,
                "options": {"num_ctx": 16384},
            },
        )
        resp.raise_for_status()
        data = resp.json()
        return data.get("response", "[]")


# ---------------------------------------------------------------------------
# JSON response parser
# ---------------------------------------------------------------------------

_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL)


def _parse_llm_json(raw: str) -> list[dict]:
    fence_match = _FENCE_RE.search(raw)
    if fence_match:
        raw = fence_match.group(1)

    raw = raw.strip()
    if not raw:
        return []

    # Try to extract just the JSON array if there's extra text around it
    # (some LLMs add explanatory text before/after the JSON)
    if not raw.startswith("["):
        bracket_start = raw.find("[")
        if bracket_start != -1:
            raw = raw[bracket_start:]

    if not raw.endswith("]"):
        bracket_end = raw.rfind("]")
        if bracket_end != -1:
            raw = raw[:bracket_end + 1]

    # Fix trailing commas before ] (common LLM mistake)
    raw = re.sub(r",\s*]", "]", raw)
    # Fix trailing commas before } (common LLM mistake)
    raw = re.sub(r",\s*}", "}", raw)

    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        logger.error("Failed to parse LLM JSON: %.500s", raw)
        return []

    if not isinstance(parsed, list):
        logger.error("LLM returned non-list JSON: %s", type(parsed))
        return []

    required_keys = {"start", "end", "title"}
    valid: list[dict] = []
    for item in parsed:
        if not isinstance(item, dict):
            continue
        if not required_keys.issubset(item.keys()):
            logger.warning("Skipping invalid suggestion: %s", item)
            continue
        try:
            hashtags = item.get("hashtags", [])
            if isinstance(hashtags, str):
                # LLM returned a single string like "#tag1 #tag2" — split it
                hashtags = [h.strip() for h in hashtags.replace(",", " ").split() if h.strip()]
            elif not isinstance(hashtags, list):
                hashtags = []
            hashtags = [str(h) for h in hashtags if h]

            tags = item.get("tags", [])
            if isinstance(tags, str):
                # LLM returned a single string like "keyword1, keyword2" — split it
                tags = [t.strip() for t in tags.replace(",", " ").split() if t.strip()]
            elif not isinstance(tags, list):
                tags = []
            tags = [str(t) for t in tags if t]

            valid.append({
                "start": float(item["start"]),
                "end": float(item["end"]),
                "title": str(item["title"]),
                "reason": str(item.get("reason", "")),
                "description": str(item.get("description", "")),
                "viral_score": int(item.get("viral_score", 5)),
                "hashtags": hashtags,
                "tags": tags,
                # strategy picks (moment-first) carry per-dimension scores and a classification
                **({"scores": {str(k): float(v) for k, v in item["scores"].items() if isinstance(v, (int, float))}}
                   if isinstance(item.get("scores"), dict) else {}),
                **({"moment_type": str(item["moment_type"])} if item.get("moment_type") else {}),
                **({"hook": str(item["hook"])} if item.get("hook") else {}),
            })
        except (ValueError, TypeError):
            logger.warning("Skipping suggestion with bad types: %s", item)

    return valid
