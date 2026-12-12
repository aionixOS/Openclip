"""
Original, procedurally generated meme-style SFX for expressive edits. Seeded, so every run writes identical
files. No samples and no third-party audio, so there are no licensing questions.
Run: .venv/bin/python make_sfx.py  ->  ../assets/sfx/<name>.wav
"""
import os
import wave

import numpy as np

SR = 48000
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets", "sfx")
rng = np.random.default_rng(11)
t = lambda sec: np.arange(int(SR * sec)) / SR


def lowpass(x, cutoff):
    a = np.exp(-2 * np.pi * cutoff / SR)
    y = np.empty_like(x)
    acc = 0.0
    for i, v in enumerate(x):
        acc = (1 - a) * v + a * acc
        y[i] = acc
    return y


def norm(x, peak_db):
    return x / (np.max(np.abs(x)) or 1) * 10 ** (peak_db / 20)


def tone(freq_curve, sec):
    return np.sin(2 * np.pi * np.cumsum(freq_curve) / SR)


def env(sec, attack, decay):
    tt = t(sec)
    return np.minimum(tt / attack, 1) * np.exp(-tt / decay)


def boom():      # deep cinematic hit: falling sub sine + short noise thump (aura / dramatic reveal)
    s = 1.6
    sub = tone(np.linspace(95, 38, len(t(s))), s) * env(s, 0.004, 0.55)
    thump = lowpass(rng.standard_normal(len(t(s))), 300) * env(s, 0.002, 0.06) * 4
    return norm(sub + thump, -9)


def boing():     # cartoon spring: wobbling, rising pitch (funny / clumsy)
    s = 0.7
    tt = t(s)
    f = 180 + 320 * tt / s + 60 * np.sin(2 * np.pi * 14 * tt)
    return norm(tone(f, s) * env(s, 0.005, 0.25), -14)


def bonk():      # hollow knock (fail / hit on the head)
    s = 0.35
    tt = t(s)
    x = sum(a * np.sin(2 * np.pi * f * tt) for f, a in ((520, 1), (1180, 0.5), (2300, 0.25))) * np.exp(-tt / 0.05)
    return norm(x + 0.3 * lowpass(rng.standard_normal(len(tt)), 2500) * np.exp(-tt / 0.01), -12)


def scratch():   # record scratch: band-limited noise with pitch sweeps back and forth (sudden stop / "wait what")
    s = 0.55
    tt = t(s)
    n = rng.standard_normal(len(tt))
    speed = 1 + 0.9 * np.sin(2 * np.pi * 3.2 * tt)
    idx = np.clip(np.cumsum(speed).astype(int), 0, len(n) - 1)
    x = lowpass(n[idx], 3200) * (0.6 + 0.4 * np.abs(np.sin(2 * np.pi * 3.2 * tt))) * np.minimum((s - tt) / 0.08, 1)
    return norm(x, -13)


def crickets():  # three chirp groups (awkward silence)
    s = 1.8
    tt = t(s)
    gate = ((tt % 0.6) < 0.18) * (((tt * 40) % 1) < 0.5)
    return norm(np.sin(2 * np.pi * 4400 * tt) * gate * np.exp(-(tt % 0.6) / 0.12), -24)


def riser():     # tension build: noise + sine rising, ends abruptly (calm before chaos)
    s = 1.4
    tt = t(s)
    x = tone(220 * 2 ** (2.5 * tt / s), s) * 0.5 + lowpass(rng.standard_normal(len(tt)), 2000) * (tt / s)
    return norm(x * (tt / s) ** 1.5, -16)


def ding():      # bright bell (realisation / "got it")
    s = 1.0
    tt = t(s)
    x = sum(a * np.sin(2 * np.pi * f * tt) * np.exp(-tt / d) for f, a, d in ((1568, 1, 0.5), (3136, 0.4, 0.25), (4700, 0.2, 0.12)))
    return norm(x, -16)


def pop():       # small pop (emoji appears)
    s = 0.12
    tt = t(s)
    return norm(tone(900 * (1 - 0.6 * tt / s), s) * np.exp(-tt / 0.02), -18)


# --- transition and accent kit (2026-12-12). Appended after the originals so the shared rng leaves those byte-identical.
# Transition sounds are 0.4-0.65 s with the tail faded to end with the effect.

def lowpass_sweep(x, cutoffs):  # one-pole lowpass whose cutoff moves per sample
    a = np.exp(-2 * np.pi * cutoffs / SR)
    y = np.empty_like(x)
    acc = 0.0
    for i, v in enumerate(x):
        acc = (1 - a[i]) * v + a[i] * acc
        y[i] = acc
    return y


def tail(x, sec=0.03):  # fade the last bit so a hard end doesn't click
    n = int(SR * sec)
    x = x.copy()
    x[-n:] *= np.linspace(1, 0, n)
    return x


def whoosh(s, lo, hi, peak, width, deep=False):  # noise through a moving band: builds to `peak` (0-1 of its length), then falls fast
    u = t(s) / s
    shape = np.where(u < peak, (u / peak) ** 2, np.exp(-((u - peak) / width) ** 2))
    cut = lo + (hi - lo) * shape
    n = rng.standard_normal(len(u))
    lp2 = lambda c: lowpass_sweep(lowpass_sweep(n, c), c)
    x = lp2(cut) if deep else lp2(cut) - lp2(cut * 0.3)
    return tail(x * shape, 0.04)


def sub_boom():  # generic sub drop (no meme recording): falling sine with a soft click on the front
    s = 1.2
    x = tone(np.geomspace(72, 36, len(t(s))), s) * env(s, 0.003, 0.45)
    x += 0.2 * tone(np.geomspace(144, 72, len(t(s))), s) * env(s, 0.003, 0.12)
    return norm(tail(x + lowpass(rng.standard_normal(len(t(s))), 900) * env(s, 0.001, 0.008), 0.1), -9)


def bass_hit():  # short punchy low hit
    s = 0.5
    x = tone(np.geomspace(95, 45, len(t(s))), s) * env(s, 0.002, 0.12)
    return norm(tail(x + 0.6 * lowpass(rng.standard_normal(len(t(s))), 1200) * env(s, 0.001, 0.012)), -9)


def glitch_boom(s=0.55, seg_ms=18):  # bit-crushed stutter over a sub boom: starts on the first glitched frame
    tt = t(s)
    n, seg = len(tt), int(SR * seg_ms / 1000)
    k = np.arange(n) // seg
    hold = rng.integers(2, 24, k[-1] + 1)
    gate = rng.random(k[-1] + 1) < 0.65
    crushed = rng.standard_normal(n)[(np.arange(n) // hold[k]) * hold[k]]
    sq = np.sign(np.sin(2 * np.pi * rng.choice([220, 440, 880, 1320], k[-1] + 1)[k] * tt))
    g = lowpass((0.6 * crushed + 0.4 * sq) * gate[k] * np.exp(-tt / (s * 0.45)), 6000)
    boom = tone(np.linspace(85, 40, n), s) * env(s, 0.003, s * 0.4)
    return norm(tail(0.5 * g + boom, 0.04), -9)


def riser_drop(root=220.0, rise=1.6):  # pitched riser climbing an octave onto the root, a short silence, then the drop
    u = t(rise) / rise
    f = root * 2 ** (u - 1)
    x = sum(a * tone(f * m, rise) for m, a in ((1, 1), (1.5, 0.5), (2, 0.35)))
    x = tail(x * u ** 2 + 0.3 * lowpass(rng.standard_normal(len(u)), 3000) * u ** 3, 0.01)
    d = 1.0
    drop = tone(np.full(len(t(d)), root / 4), d) * env(d, 0.002, 0.4) + 0.3 * tone(np.full(len(t(d)), root), d) * env(d, 0.002, 0.15)
    return norm(np.concatenate([0.6 * x, np.zeros(int(SR * 0.08)), tail(drop, 0.1)]), -9)


def reverse_cymbal(s=1.4):  # metallic noise decay played backwards: swells to the cut
    tt = t(s)
    n = rng.standard_normal(len(tt))
    metal = sum(np.sin(2 * np.pi * f * tt + p) for f, p in zip(rng.uniform(3000, 9000, 14), rng.uniform(0, 6.3, 14))) / 6
    x = lowpass(lowpass((n - lowpass(n, 4000)) + 0.4 * metal, 7000), 7000) * np.exp(-tt / (s / 3))
    return norm(tail(x[::-1], 0.015), -14)


def reverse_swell(s=1.2):  # a soft chord's decay played backwards (tonal swell into a cut)
    tt = t(s)
    x = sum(a * np.sin(2 * np.pi * f * tt) for f, a in ((220, 1), (277.2, 0.7), (329.6, 0.6), (440, 0.4))) * np.exp(-tt / (s / 3))
    return norm(tail(x[::-1], 0.015), -16)


def buzzer(pattern):  # wrong-answer buzzer: detuned square tones, (on, off) seconds
    parts = []
    for on, off in pattern:
        tt = t(on)
        sq = np.sign(np.sin(2 * np.pi * 110 * tt)) + 0.8 * np.sign(np.sin(2 * np.pi * 113 * tt)) + 0.5 * np.sign(np.sin(2 * np.pi * 165 * tt))
        parts += [lowpass(sq, 3500) * np.minimum(1, np.minimum(tt / 0.005, (on - tt) / 0.01)), np.zeros(int(SR * off))]
    return norm(np.concatenate(parts), -14)


def tape_stop(s=0.6):  # a chord whose playback speed falls to zero
    u = t(s) / s
    speed = (1 - u) ** 1.5
    x = sum(a * tone(np.full(len(u), f) * speed, s) for f, a in ((110, 1), (220, 0.6), (330, 0.4), (165, 0.5)))
    return norm(tail(lowpass(x * speed ** 0.5, 4000)), -14)


def blips(s, count, freqs, pip):  # digital data blips: square pips at seeded pitches, evenly spaced
    x = np.zeros(len(t(s)))
    for i in range(count):
        tt = t(pip)
        st = int(SR * i * s / count)
        x[st:st + len(tt)] += np.sign(np.sin(2 * np.pi * rng.choice(freqs) * tt)) * np.exp(-tt / (pip / 2.5))
    return norm(tail(lowpass(x, 8000), 0.02), -18)


def chirps(s=0.6, count=10):  # "processing" chirps: short upward sine sweeps
    x = np.zeros(len(t(s)))
    for i in range(count):
        c = 0.04
        st = int(SR * i * s / count)
        x[st:st + len(t(c))] += tone(np.linspace(rng.uniform(1200, 1800), rng.uniform(3000, 4000), len(t(c))), c) * np.hanning(len(t(c)))
    return norm(tail(x, 0.02), -18)


SOUNDS = {"boom": boom, "boing": boing, "bonk": bonk, "scratch": scratch, "crickets": crickets, "riser": riser, "ding": ding, "pop": pop,
          "sub_boom": sub_boom, "bass_hit": bass_hit,
          "glitch_boom": glitch_boom, "glitch_boom_short": lambda: glitch_boom(0.42, 12),
          "riser_drop": riser_drop, "riser_drop_long": lambda: riser_drop(196.0, 2.4),
          "reverse_cymbal": reverse_cymbal, "reverse_cymbal_short": lambda: reverse_cymbal(0.6), "reverse_swell": reverse_swell,
          "whoosh_quick": lambda: norm(whoosh(0.26, 300, 2500, 0.7, 0.15), -14),
          "whoosh_snap": lambda: norm(whoosh(0.14, 400, 3500, 0.7, 0.12), -14),
          "whoosh_deep": lambda: norm(whoosh(0.7, 40, 260, 0.75, 0.25, deep=True), -10),
          "whoosh_deep_long": lambda: norm(whoosh(1.1, 30, 220, 0.8, 0.3, deep=True), -10),
          "whip": lambda: norm(whoosh(0.45, 600, 5000, 0.88, 0.06), -14),
          "swipe": lambda: norm(whoosh(0.55, 400, 3000, 0.85, 0.08), -14),
          "buzzer": lambda: buzzer([(0.5, 0)]), "buzzer_double": lambda: buzzer([(0.16, 0.06), (0.3, 0)]),
          "tape_stop": tape_stop, "tape_stop_long": lambda: tape_stop(1.0),
          "data_blips": lambda: blips(0.45, 8, [1200, 1600, 2000, 2400, 3200], 0.03),
          "data_blips_fast": lambda: blips(0.4, 12, [1800, 2400, 3000, 3600], 0.018),
          "processing_chirps": chirps}


def write(name, x):
    os.makedirs(OUT, exist_ok=True)
    pcm = (np.clip(x, -1, 1) * 32767).astype("<i2")
    with wave.open(os.path.join(OUT, f"{name}.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())


if __name__ == "__main__":
    for name, fn in SOUNDS.items():
        write(name, fn())
    print("wrote", ", ".join(SOUNDS), "to", os.path.abspath(OUT))
