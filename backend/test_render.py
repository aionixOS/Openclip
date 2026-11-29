"""
Single-pass render checks on a synthetic source: a white flash and a 1 kHz beep at the same instant every
second, with silence between beeps so the dead-air trim makes many cuts. After rendering, every flash must
still line up with its beep (error accumulates per cut, so the last pair matters most), and video duration
= audio duration = the kept time. Run: .venv/bin/python test_render.py
"""
import os
import re
import subprocess
import sys
import tempfile

import numpy as np

import ffbin
import render
import shorts

tmp = tempfile.mkdtemp()
src = os.path.join(tmp, "src.mp4")
subprocess.run([ffbin.ffmpeg(), "-v", "error", "-y",
                "-f", "lavfi", "-i", "color=c=black:s=1920x1080:r=30:d=20,drawbox=enable='lt(mod(t\\,1)\\,0.034)':color=white:t=fill",
                "-f", "lavfi", "-i", "sine=f=1000:d=20,volume=enable='gte(mod(t\\,1)\\,0.1)':volume=0",
                "-c:v", "libx264", "-preset", "ultrafast", "-g", "60", "-c:a", "aac", "-shortest", src], check=True)


def flashes(path):
    err = subprocess.run([ffbin.ffmpeg(), "-v", "info", "-i", path, "-vf", "signalstats,metadata=print:key=lavfi.signalstats.YAVG", "-an", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    times = [float(t) for t in re.findall(r"pts_time:([\d.]+)", err)]
    yavg = [float(y) for y in re.findall(r"YAVG=([\d.]+)", err)]
    base = np.median(yavg)
    return [t for t, y, prev in zip(times, yavg, [0] + yavg) if y > base + 30 and prev <= base + 30]


def beeps(path):
    env = shorts.rms_envelope(path, hop=0.005)
    on = env > np.median(env) + 20
    return [i * 0.005 for i in range(len(on)) if on[i] and (i == 0 or not on[i - 1])]


def dur(path, stream):
    return float(subprocess.run([ffbin.ffprobe(), "-v", "error", "-select_streams", stream, "-show_entries", "stream=duration", "-of", "csv=p=0", path],
                                capture_output=True, text=True).stdout.strip())


for enc_list in (["h264_videotoolbox", "libx264"], ["no_such_encoder", "libx264"]):
    out = os.path.join(tmp, f"out_{enc_list[0]}.mp4")
    r = render.render_clip(src, 3.0, 17.0, out, layout="blur_fit", transcript=[], caption_style=None, hook="sync test hook",
                           sfx=False, min_silence=0.6, encoders=enc_list)
    kept = sum(b - a for a, b in r["keep"])
    f, b = flashes(out), beeps(out)
    assert len(r["keep"]) >= 10 and r["removed_s"] > 5, r  # many cuts happened
    assert len(f) == len(b) == 14, (len(f), len(b), f, b)
    worst = max(abs(x - y) for x, y in zip(f, b))
    assert worst <= 0.045, f"flash/beep drift {worst:.3f}s"  # one frame (33ms) + envelope hop
    assert abs(dur(out, "v:0") - kept) < 0.1 and abs(dur(out, "a:0") - kept) < 0.1, (dur(out, "v:0"), dur(out, "a:0"), kept)
    if enc_list[0] == "no_such_encoder":
        assert r["encoder"] == "libx264", r
    print(f"{r['encoder']}: {len(r['keep'])} cuts, {r['removed_s']}s removed, worst flash/beep gap {worst*1000:.0f} ms, "
          f"v {dur(out, 'v:0'):.2f}s a {dur(out, 'a:0'):.2f}s kept {kept:.2f}s")

# --- effects: validation is the safety net for whatever the model proposes
import effects  # noqa: E402
plan = [{"t": 1.0, "type": "sfx", "name": "boom"},                # inside the hook: dropped
        {"t": 3.0, "type": "sfx", "name": "boom"},
        {"t": 4.0, "type": "emoji", "name": "🗿"},                # 1s after the last: too close
        {"t": 6.0, "type": "freeze", "d": 3},                     # clamped to 0.9
        {"t": 9.0, "type": "freeze", "d": 0.5},                   # second freeze: dropped (cap reached anyway)
        {"t": 7.0, "type": "sfx", "name": "airhorn"}]             # unknown: dropped
v = effects.validate(plan, "aura", 20)
assert [(e["type"], e["t"]) for e in v] == [("sfx", 3.0), ("freeze", 6.0)] and v[1]["d"] == 0.9, v
assert effects.validate([{"t": 3, "type": "sfx", "name": "boing"}], "aura", 20) == []        # wrong tone
assert effects.validate([{"t": 3, "type": "zoom"}, {"t": 6, "type": "zoom"}], "cinematic", 20) == [{"t": 3.0, "type": "zoom", "d": 0.9}]
assert effects.validate([{"t": 3, "type": "zoom"}], "atmospheric", 20) == []                 # quiet moments stay quiet
assert len(effects.validate([{"t": t, "type": "sfx", "name": "pop"} for t in (2, 5, 8, 11, 14)], "unexpected", 20)) == 3
assert effects.validate([{"t": 19.8, "type": "sfx", "name": "pop"}], "unexpected", 20) == []  # past the end
assert effects.parse('noise [{"t": 3, "type": "sfx", "name": "pop"}] more') == [{"t": 3, "type": "sfx", "name": "pop"}]
assert effects.parse("no json") == []

# --- effects in a real render: freeze, zoom, emoji, boom; sync must survive the freeze
out = os.path.join(tmp, "fx.mp4")
fx = [{"t": 2.5, "type": "zoom", "d": 0.8}, {"t": 5.5, "type": "freeze", "d": 0.6}, {"t": 8.2, "type": "emoji", "name": "💀", "d": 1.2},
      {"t": 11.0, "type": "sfx", "name": "boom"}]
r = render.render_clip(src, 3.0, 17.0, out, layout="blur_fit", transcript=[], caption_style=None, hook=None,
                       sfx=False, min_silence=0, encoders=["libx264"], effects=fx)
assert abs(dur(out, "v:0") - 14.6) < 0.08, dur(out, "v:0")  # 14s clip + 0.6s freeze
f, bp = flashes(out), beeps(out)
after = [(x, y) for x, y in zip(f, bp) if 6.5 < x < 11.4]  # before the boom, whose tail masks beep onsets
assert after and max(abs(x - y) for x, y in after) <= 0.045, after  # flashes and beeps still together after the freeze
env = shorts.rms_envelope(out, hop=0.05)
boom_at = 11.0 + 0.6  # clip time 11 plus the freeze before it
assert env[int(boom_at / 0.05) + 2] > np.median(env) + 15, "boom missing"
frame = os.path.join(tmp, "emoji.png")
subprocess.run([ffbin.ffmpeg(), "-v", "error", "-y", "-ss", f"{8.6 + 0.6:.2f}", "-i", out, "-frames:v", "1", frame], check=True)
from PIL import Image  # noqa: E402
region = Image.open(frame).convert("RGB").crop((440, 1150, 640, 1350))
assert max(px[0] for px in region.getdata()) > 150, "emoji not drawn"  # the skull is light on a dark frame
print(f"effects: {r['effects']}, v {dur(out, 'v:0'):.2f}s, worst gap after freeze {max(abs(x - y) for x, y in after) * 1000:.0f} ms")

assert render.snap_ranges([(0.0, 1.01), (2.49, 3.0)], 30, 3.0) == [(0.0, 1.0), (2.5, 3.0)]
assert render.map_time(5.0, [(0, 2), (4, 6)]) == 3.0 and render.map_time(3.0, [(0, 2), (4, 6)]) is None
print("test_render: all checks passed")

# --- new effect types in a real render: library sound with a gain, animated sticker, flash, shake, vignette; QA on it
import qa  # noqa: E402
out = os.path.join(tmp, "fx2.mp4")
fx = [{"t": 2.5, "type": "flash", "d": 0.15}, {"t": 5.0, "type": "shake", "d": 0.5}, {"t": 8.0, "type": "emoji", "name": "😳", "d": 1.2},
      {"t": 8.0, "type": "sfx", "name": "interface-sounds-error-001", "asset": "interface-sounds-error-001"}, {"t": 11.0, "type": "vignette", "d": 2.0},
      {"t": 13.0, "type": "sfx", "name": "missing", "asset": "not-in-the-catalogue"}]  # unknown asset: dropped, never a failed render
r = render.render_clip(src, 3.0, 17.0, out, layout="blur_fit", transcript=[], caption_style=None, hook=None,
                       sfx=False, min_silence=0, encoders=["libx264"], effects=fx)
assert abs(dur(out, "v:0") - 14.0) < 0.08 and [e["type"] for e in r["effects"]] == ["flash", "shake", "emoji", "sfx", "vignette"], r["effects"]
assert r["effects"][3]["gain_db"] != 0
frame = os.path.join(tmp, "flash.png")
subprocess.run([ffbin.ffmpeg(), "-v", "error", "-y", "-ss", "2.52", "-i", out, "-frames:v", "1", frame], check=True)
assert sum(Image.open(frame).convert("L").resize((8, 8)).getdata()) / 64 > 180, "flash not drawn"
rep = qa.check(out, r)
assert rep["ok"] and rep["metrics"]["av_diff_s"] is not None and abs(rep["metrics"]["av_diff_s"]) <= 0.1, rep
print(f"test_render: new effects + QA passed ({len(rep['findings'])} findings: {[f['check'] for f in rep['findings']]})")
