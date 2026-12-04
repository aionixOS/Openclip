"""
Take-mix checks on synthetic audio: the clip's bed is a 440 Hz tone, the take a 1 kHz tone, so each can be measured
on its own after the mix. No TTS and no network: speak() is replaced. Run: .venv/bin/python test_commentary.py
"""
import asyncio
import json
import os
import shutil
import subprocess
import sys
import tempfile

import numpy as np

tmp = tempfile.mkdtemp()
os.environ["DB_PATH"] = os.path.join(tmp, "test.db")
os.environ["TMP_DIR"] = tmp
os.environ["LIBRARY_DIR"] = os.path.join(tmp, "library")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import commentary  # noqa: E402
import database  # noqa: E402
import ffbin  # noqa: E402
import library  # noqa: E402

clip, take, out = (os.path.join(tmp, n) for n in ("clip.mp4", "take.wav", "out.mp4"))
subprocess.run([ffbin.ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=270x480:r=30:d=10", "-f", "lavfi", "-i", "sine=f=440:d=10",
                "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest", clip], check=True)
subprocess.run([ffbin.ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=1000:d=3", take], check=True)


def tone_db(path: str, hz: float, a: float, b: float) -> float:
    """Level of one frequency between a and b seconds."""
    pcm = np.frombuffer(subprocess.run([ffbin.ffmpeg(), "-v", "error", "-ss", str(a), "-t", str(b - a), "-i", path, "-ac", "1", "-ar", "48000",
                                        "-f", "f32le", "-"], capture_output=True, check=True).stdout, dtype=np.float32)
    spec = np.abs(np.fft.rfft(pcm * np.hanning(len(pcm)))) / len(pcm)
    return float(20 * np.log10(spec[int(round(hz * len(pcm) / 48000))] + 1e-9))


def video_md5(path: str) -> str:
    return subprocess.run([ffbin.ffmpeg(), "-v", "error", "-i", path, "-map", "0:v", "-c", "copy", "-f", "md5", "-"], capture_output=True, text=True).stdout


r = commentary.add_take(clip, take, out, at=2.0)
assert r == {"at": 2.0, "seconds": 3.0}, r
assert video_md5(out) == video_md5(clip) != "", "the picture must be copied, not re-encoded"
assert abs(commentary._dur(out) - commentary._dur(clip)) < 0.1, "the clip's length must not change"
# the voice is there during the take and gone after it
assert tone_db(out, 1000, 2.5, 4.5) > tone_db(out, 1000, 6.5, 8.5) + 30, "the take isn't audible where it was put"
# the clip's own audio ducks under the voice and comes back afterwards
assert tone_db(out, 440, 2.5, 4.5) < tone_db(out, 440, 6.5, 8.5) - 6, "the clip's audio didn't duck under the take"
for bad_at in (-1.0, 8.0):  # before the start; running past the end
    try:
        commentary.add_take(clip, take, out, at=bad_at)
        raise AssertionError(f"a take at {bad_at}s should not fit")
    except ValueError:
        pass


# the take rule: a label is refused, a take that buries the moment is refused, a real sentence passes anywhere it fits
assert commentary.take_problems("this is the part nobody clipped, and it explains the whole run", 3.0, 10.0, 0.0) == []
assert "only 2 words" in commentary.take_problems("bro what", 1.0, 10.0, 0.0)[0]
assert "covers 60%" in commentary.take_problems("one two three four five six seven eight nine", 6.0, 10.0, 0.0)[0]
assert len(commentary.take_problems("too short", 9.0, 10.0, 0.0)) == 2  # each broken rule gets its own reason


async def db_flow():
    await database.init_db()
    await library.init_schema()
    lib_clip = os.path.join(tmp, "library", "c1.mp4")
    os.makedirs(os.path.dirname(lib_clip))
    shutil.copy2(clip, lib_clip)
    await library._exec("INSERT INTO projects (id, youtube_url, status) VALUES ('p1', 'https://www.youtube.com/watch?v=7mjhCbFi9Wk', 'done')")
    await library.register_clip(clip_id="c1", project_id="p1", channel_id=None, abs_path=lib_clip, thumbnail_path=None, start=0, end=10,
                                meta=library.complete_metadata({"title": "t"}, ""), reason="", viral_score=8, face_count=1,
                                layout_mode="facecam_stacked", caption_style="punch")
    commentary.speak = lambda text, path, voice: shutil.copy2(take, path)  # no TTS in tests
    try:  # a refused take changes nothing: no mix, no kept original, no note
        await commentary.attach("c1", "bro what")
        raise AssertionError("a two-word take must be refused")
    except ValueError as e:
        assert "only 2 words" in str(e), e
    assert video_md5(lib_clip) == video_md5(clip) and tone_db(lib_clip, 1000, 0.5, 2.5) < -60 and not (await library.get_library_clip("c1"))["edit_notes"]
    got = await commentary.attach("c1", "this is the part nobody clipped, and it explains the whole run", at=1.0)
    after = await library.get_library_clip("c1")
    assert after["edit_notes"]["take"] == got and got["voice"] == commentary.VOICE and got["at"] == 1.0, after["edit_notes"]
    assert tone_db(lib_clip, 1000, 1.5, 3.5) > tone_db(lib_clip, 1000, 6.5, 8.5) + 30, "the library file didn't get the take"
    kept = os.path.join(tmp, "library", ".originals", "c1.mp4")
    assert video_md5(kept) == video_md5(clip) and tone_db(kept, 1000, 1.5, 3.5) < -60, "the original must be kept untouched"
    try:  # a second take would duck and talk over the first
        await commentary.attach("c1", "another take")
        raise AssertionError("a clip that has a take must refuse a second one")
    except ValueError:
        pass

asyncio.run(db_flow())
print(json.dumps({"ok": True, "take": r}))
