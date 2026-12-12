"""
research.py — each channel's research as one read-only index, for the Research page and for pipelines that make reels and carousels.

Per channel it merges two libraries kept outside this repo, each with its own single writer that this file never bypasses:
- launches: <launch_library_dir>/<channel>/launches.json, written only by _library/launches/update.mjs (daily launch tracker);
- trends:   <trend_library_dir>/<channel>/trends.json, written only by _library/trends/update.mjs (weekly Instagram scout).

Every item has
  id           launch:<key> | hook:<code> | meme:<code>, stable across runs
  type         launch | hook | meme
  title, summary, url, date (published), seen (first seen), traction
  credibility  {stage, source_type}. A launch's stage is lead | source_saved | claim_checked; only `update.mjs --stage` changes it,
               and a missing or unknown stage reads as lead, never as anything verified. Its source_type is the entry's kind.
               Hooks and memes are format references, not claims: stage null, source_type instagram_sample.
plus the type's own fields as the library has them (launch: claim, evidence, hook, why_it_matters...; hook: formula, opening...;
meme: format, why_it_works...). Built from the files on every request; nothing here writes.

Without a token, the way the daily producers read Content Garden:  backend/.venv/bin/python backend/research.py <channel>
"""
import json
import os
from typing import Optional

from fastapi import APIRouter, HTTPException  # type: ignore

import library  # type: ignore
import settings as settings_mod  # type: ignore
import trends  # type: ignore

router = APIRouter()

LAUNCH_ROOT = os.path.expanduser("~/personal/cs-projects/_library/launches")
STAGES = ("lead", "source_saved", "claim_checked")
KINDS = ("official", "paper", "model", "demo", "repo", "launch", "news", "social")


def _read(path: str) -> Optional[dict]:
    """A library file as its writer left it; None when it's missing or caught mid-write (the next read gets it)."""
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def merge(launches: Optional[dict], lib: Optional[dict]) -> list[dict]:
    """The two libraries' entries as normalised items: launches first, then hooks, then memes, each in its file's order."""
    items = []
    for x in (launches or {}).get("launches", []):
        own = {k: v for k, v in x.items() if k not in ("stage", "kind")}  # those two live in credibility only
        items.append({**own, "id": f"launch:{x.get('key') or x['url']}", "type": "launch", "title": x.get("title"),
                      "summary": x.get("one_liner"), "url": x.get("url"), "date": x.get("date"), "seen": x.get("seen"),
                      "traction": x.get("traction"),
                      "credibility": {"stage": x.get("stage") if x.get("stage") in STAGES else "lead",
                                      "source_type": x.get("kind") if x.get("kind") in KINDS else "unknown"}})
    for kind, lead, text in (("hook", "formula", "opening"), ("meme", "format", "why_it_works")):
        for x in (lib or {}).get(kind + "s", []):
            items.append({**x, "id": f"{kind}:{x.get('code') or x['url']}", "type": kind, "title": x.get(lead), "summary": x.get(text),
                          "date": x.get("posted"),
                          "traction": f"{x.get('shares') or 'not shown'} shares, {x.get('likes') or 'not shown'} likes (as Instagram showed them)",
                          "credibility": {"stage": None, "source_type": "instagram_sample"}})
    return items


def channel_research(channel: str, trend_root: str, launch_root: str) -> Optional[dict]:
    """One channel's index; None when neither library exists yet. A missing library is null in `libraries`, an empty one isn't."""
    launches = _read(os.path.join(launch_root, channel, "launches.json"))
    lib = _read(os.path.join(trend_root, channel, "trends.json"))
    if launches is None and lib is None:
        return None
    meta = lambda d, keys: None if d is None else {k: d.get(k) for k in keys}
    return {"channel": channel,
            "libraries": {"launches": meta(launches, ("updated", "last_run", "keep", "max_age_days")),
                          "trends": meta(lib, ("updated", "last_run", "labels"))},
            "items": merge(launches, lib)}


async def _roots() -> tuple[str, str]:
    return (await settings_mod.get_setting("trend_library_dir") or trends.LIBRARY_ROOT,
            await settings_mod.get_setting("launch_library_dir") or LAUNCH_ROOT)


def _slugs(root: str) -> set[str]:
    try:
        return {d for d in os.listdir(root) if trends.SLUG.fullmatch(d) and os.path.isdir(os.path.join(root, d))}
    except OSError:
        return set()


@router.get("/api/research")
async def api_channels():
    """A channel per library folder, with the upload channels whose name starts with it ('goldengeekofficial' and 'Golden Geeks'
    both go to golden-geek; the longest folder name wins); then each upload channel that matches none (channel null), so its
    YouTube niche trends still have a tab."""
    trend_root, launch_root = await _roots()
    dests = await library._rows("SELECT id, name FROM destinations ORDER BY name")
    slugs = sorted(_slugs(trend_root) | _slugs(launch_root))
    sq = trends._squash
    owner = {d["id"]: max((s for s in slugs if sq(d["name"]).startswith(sq(s))), key=len, default=None) for d in dests}
    out = []
    for slug in slugs:
        mine = [d for d in dests if owner[d["id"]] == slug]
        exact = [d for d in mine if sq(d["name"]) == sq(slug)]  # "Golden Geeks" names the tab, not "goldengeekofficial"
        out.append({"channel": slug, "name": (exact or mine)[0]["name"] if mine else slug.replace("-", " ").title(),
                    "destination_ids": [d["id"] for d in mine],
                    "launches": os.path.isfile(os.path.join(launch_root, slug, "launches.json")),
                    "trends": os.path.isfile(os.path.join(trend_root, slug, "trends.json"))})
    matched = {i for c in out for i in c["destination_ids"]}
    return out + [{"channel": None, "name": d["name"], "destination_ids": [d["id"]], "launches": False, "trends": False}
                  for d in dests if d["id"] not in matched]


@router.get("/api/research/{channel}")
async def api_channel(channel: str):
    if not trends.SLUG.fullmatch(channel):  # keeps the path inside the roots
        raise HTTPException(400, "A channel is lowercase letters, digits and dashes")
    r = channel_research(channel, *await _roots())
    if r is None:
        raise HTTPException(404, f"No research for {channel} yet: neither its launch tracker nor its Instagram scout has written a library")
    return r


if __name__ == "__main__":
    import asyncio
    import sys
    os.chdir(os.path.dirname(os.path.abspath(__file__)))  # backend/.env gives DB_PATH relative to the backend dir (as petals.py)
    try:
        print(json.dumps(asyncio.run(api_channel(sys.argv[1])), indent=2))
    except HTTPException as e:
        sys.exit(e.detail)
