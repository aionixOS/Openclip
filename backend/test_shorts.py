"""Self-check for shorts.py. Run: .venv/bin/python test_shorts.py [path/to/clip.mp4] (the clip enables the ffmpeg checks)."""
import os
import shutil
import subprocess
import sys
import tempfile

import numpy as np

import ffbin
import shorts

# length comes from the reference median, clamped to 20-45s
assert shorts.target_length(None) == 20.0
assert shorts.target_length({"samples": [1], "median_duration": 9.0}) == 12.0
assert shorts.target_length({"samples": [1], "median_duration": 90}) == 25.0

# window: peak lands ~65% in, stays inside the pick, short picks untouched
assert shorts.place_window(100, 180, 150, 30) == (130.5, 160.5)
assert shorts.place_window(100, 180, 101, 30) == (100, 130)      # peak near the start: clamp
assert shorts.place_window(100, 180, 179, 30) == (150, 180)      # peak near the end: clamp
assert shorts.place_window(100, 120, 110, 30) == (100, 120)

# edges snap to speech; prefer sentence ends; idempotent
segs = [{"start": 98.7, "end": 101.0, "text": "wait wait"}, {"start": 101.2, "end": 104.0, "text": "nah he did not."},
        {"start": 128.0, "end": 129.4, "text": "bro what"}, {"start": 129.5, "end": 131.1, "text": "I'm done!"}]
a, b = shorts.snap_edges(100.0, 130.0, segs, 500)
assert (a, b) == (101.2, 131.35), (a, b)
assert shorts.snap_edges(a, b, segs, 500) == (a, b)
assert shorts.snap_edges(100.0, 130.0, [], 500) == (100.0, 130.0)

# a reaction spike is found only when it stands out
env = np.full(100, -40.0); env[60] = -20.0
assert shorts.loudest_peak(env, 0.1) == 6.0
assert shorts.loudest_peak(np.full(100, -40.0), 0.1) is None
assert shorts.loudest_peak(env, 0.1, skip=7.0) is None

# dead-air ranges: never cut inside the hook, leave air at each cut
assert shorts.keep_ranges([(0.5, 1.4), (5.0, 6.0)], 10.0) == [(0.0, 5.15), (5.85, 10.0)]
assert shorts.keep_ranges([], 10.0) == [(0.0, 10.0)]

# gameplay-heavy clips get the trending-audio note, talky ones don't
assert shorts.audio_note([{"start": 100, "end": 125, "text": "talk"}], 100, 131) is None
assert shorts.audio_note([{"start": 0, "end": 3, "text": "x"}], 0, 30)

# moment signals: calm then spike, plain spike, held silence
env = np.full(80, -30.0); env[20:40] = -40.0; env[40] = -10.0; env[60] = -10.0
kinds = [e["kind"] for e in shorts.audio_events(env, 0.5)]
assert any("after 10s of calm" in k for k in kinds) and any(k.startswith("loud spike") for k in kinds) and any("quiet stretch" in k for k in kinds), kinds

if len(sys.argv) > 1:  # real ffmpeg run on a copy of a clip
    src = sys.argv[1]
    tmp = os.path.join(tempfile.mkdtemp(), "clip.mp4")
    shutil.copy2(src, tmp)
    probe = lambda p, e: subprocess.run([ffbin.ffprobe(), "-v", "error", "-show_entries", e, "-of", "csv=p=0", p],
                                        capture_output=True, text=True).stdout.strip()
    before = float(probe(tmp, "format=duration"))
    out = shorts.polish(tmp, hook=True)
    after = float(probe(tmp, "format=duration"))
    assert "whoosh_in.wav" in out["sfx"], out
    assert abs((before - out["removed_s"]) - after) < 0.5, (before, after, out)
    assert probe(tmp, "stream=codec_type").split() == ["video", "audio"]
    lufs = subprocess.run([ffbin.ffmpeg(), "-v", "info", "-i", tmp, "-af", "ebur128", "-f", "null", "-"], capture_output=True, text=True).stderr
    integrated = float(lufs.rsplit("I:", 1)[1].split("LUFS")[0])
    assert -16 <= integrated <= -12, integrated
    print(f"polish ok: {before:.1f}s -> {after:.1f}s, sfx {out['sfx']}, {integrated} LUFS -> {tmp}")

print("test_shorts: all checks passed")
