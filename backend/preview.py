"""
preview.py — before/after review of the editing engine on real footage, outside the job queue.

For each case: render the clip as the channel's strategy makes it WITHOUT the effect plan (before), plan effects with
the live model and render again (after), run qa.check on the after, and write a side-by-side (after's audio) plus a
contact sheet. Nothing is registered in the library, nothing is queued, nothing is published.

  .venv/bin/python preview.py cases.json out_dir
cases.json: [{"name", "source", "start", "end", "strategy": "streamer|chilled", "moment_type", "reason",
              "transcript": [{"start", "end", "text"} in source seconds], "streamer": "Kai Cenat"}]
"""
import asyncio
import json
import os
import subprocess
import sys

import copywriter  # type: ignore
import effects  # type: ignore
import ffbin  # type: ignore
import qa  # type: ignore
import render  # type: ignore
import shorts  # type: ignore
import strategies  # type: ignore

FONT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets", "fonts", "Anton-Regular.ttf")


def side_by_side(before: str, after: str, out: str) -> None:
    lab = lambda txt: f"drawtext=fontfile='{FONT}':text='{txt}':fontsize=44:fontcolor=white:borderw=4:bordercolor=black:x=(w-text_w)/2:y=24"
    subprocess.run([ffbin.ffmpeg(), "-v", "error", "-y", "-i", before, "-i", after, "-filter_complex",
                    f"[0:v]scale=540:960,setsar=1,{lab('BEFORE - no effects')}[l];[1:v]scale=540:960,setsar=1,{lab('AFTER - new edit')}[r];"
                    f"[l][r]hstack=inputs=2:shortest=0[v]", "-map", "[v]", "-map", "1:a", "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
                    "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", out], check=True)


def contact_sheet(after: str, fx: list, keep: list, out: str) -> None:
    """One still per effect beat (output time, 0.3s in), side by side, so the edit can be judged at a glance."""
    from PIL import Image
    freezes = [e for e in fx if e["type"] == "freeze"]
    ts = sorted({round(render.shift_for_freezes(o, keep, freezes) + 0.3, 2) for e in fx if (o := render.map_time(e["t"], keep)) is not None})[:7] or [1.0]
    tiles = []
    for t in ts:
        raw = subprocess.run([ffbin.ffmpeg(), "-v", "error", "-ss", f"{t:.2f}", "-i", after, "-frames:v", "1", "-vf", "scale=216:384",
                              "-f", "image2pipe", "-vcodec", "png", "-"], capture_output=True).stdout
        if raw:
            import io
            tiles.append(Image.open(io.BytesIO(raw)).convert("RGB"))
    if tiles:
        sheet = Image.new("RGB", (216 * len(tiles), 384))
        for k, im in enumerate(tiles):
            sheet.paste(im, (216 * k, 0))
        sheet.save(out)


async def run(case: dict, out_dir: str) -> dict:
    strat = strategies.get(case["strategy"])
    s0, s1 = case["start"], case["end"]
    tx = case["transcript"]
    lines = [{"start": g["start"] - s0, "end": g["end"] - s0, "text": g["text"]} for g in tx if s0 <= g["start"] < s1]
    excerpt = copywriter.clip_excerpt(tx, s0, s1)
    hook = None
    if strat.burn_hook:
        copy = await copywriter.write_copy(copy_style="", streamer=case.get("streamer", "") if strat.name_streamer else "", voice=strat.copy_voice,
                                           source_title=case.get("source_title", ""), excerpt=excerpt, reason=case["reason"], used_titles=[],
                                           used_angles=[], fallback_title=case["name"])
        hook = copy["hook"] if copy else None
    talky = shorts.audio_note(tx, s0, s1) is None
    style = strat.caption_style if talky or not strat.captions_need_talk else None
    common = dict(layout=strat.layout, transcript=tx, caption_style=style, hook=hook, sfx=strat.sfx, min_silence=strat.min_silence,
                  banner=strat.banner, face_open=strat.face_open)
    before = os.path.join(out_dir, f"{case['name']}_before.mp4")
    after = os.path.join(out_dir, f"{case['name']}_after.mp4")
    if await asyncio.to_thread(render.render_clip, case["source"], s0, s1, before, effects=None, **common) is None:
        return {"name": case["name"], "hook": hook, "plan": None, "qa": {"ok": False, "findings": [
            {"level": "info", "check": "layout", "message": "no facecam in this window: production uses the legacy renderer, which has no effects"}]}}
    env = shorts.rms_envelope(case["source"], s0, s1 - s0)
    import numpy as np
    peaks = sorted(i * 0.1 for i in env.argsort()[::-1][:20] if env[i] > float(np.median(env)) + 10)[:4]
    plan = await effects.plan(case.get("moment_type"), case["reason"], lines, peaks, s1 - s0, strategy=strat.key,
                              recent=set(case.get("recent", [])), seed=case["name"])
    r = await asyncio.to_thread(render.render_clip, case["source"], s0, s1, after, effects=plan, **common)
    report = qa.check(after, r, r.get("ass_text", ""), lines, set(case.get("recent", [])))
    side_by_side(before, after, os.path.join(out_dir, f"{case['name']}_compare.mp4"))
    contact_sheet(after, r["effects"], r["keep"], os.path.join(out_dir, f"{case['name']}_beats.jpg"))
    res = {"name": case["name"], "strategy": strat.key, "moment_type": case.get("moment_type"), "hook": hook, "reason": case["reason"],
           "plan": r["effects"], "qa": report}
    json.dump(res, open(os.path.join(out_dir, f"{case['name']}.json"), "w"), indent=1, ensure_ascii=False)
    return res


if __name__ == "__main__":
    cases, out_dir = json.load(open(sys.argv[1])), sys.argv[2]
    os.makedirs(out_dir, exist_ok=True)
    only = set(sys.argv[3:])
    for c in cases:
        if only and c["name"] not in only:
            continue
        res = asyncio.run(run(c, out_dir))
        print(json.dumps({k: res[k] for k in ("name", "hook", "plan")}, ensure_ascii=False))
        print("  QA:", "ok" if res["qa"]["ok"] else "FAIL", [f"{f['level']}: {f['message']}" for f in res["qa"]["findings"]])
