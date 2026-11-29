"""Run OpenClip's pipeline on a local video (e.g. a recorded live stream) and keep the top N clips.

Usage: backend/.venv/bin/python clip_file.py <video> <channel-profile.json> [top_n]
Run with ffmpeg-full first on PATH so captions can burn in.
"""
import asyncio, json, os, subprocess, sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "backend"))
import captioner, llm, reframer, transcriber  # noqa: E402


async def main(video: str, profile_path: str, top_n: int) -> None:
    s = json.load(open(profile_path))["settings"]
    out_dir = os.path.join(os.path.dirname(os.path.abspath(video)), "clips")
    os.makedirs(out_dir, exist_ok=True)
    dur = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", video]))
    tx = video + ".transcript.json"  # cache: Whisper is the slowest stage, retries shouldn't repeat it
    if os.path.exists(tx):
        segs = json.load(open(tx))
    else:
        segs = await transcriber._get_whisper_transcript(video)
        json.dump(segs, open(tx, "w"))
    picks = await llm.get_clip_suggestions(segs, s["llm_provider"], "", s["llm_model"], dur)
    for p in sorted(picks, key=lambda p: p["viral_score"], reverse=True)[:top_n]:
        clip = await reframer.process_clip(video, p, out_dir, os.path.basename(out_dir))
        os.replace(await captioner.burn_captions(clip["file_path"], segs, p["start"], p["end"], s["caption_style"]), clip["file_path"])
        print(json.dumps({**p, "file": clip["file_path"]}))


if __name__ == "__main__":
    import logging
    logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")
    asyncio.run(main(sys.argv[1], sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 1))
