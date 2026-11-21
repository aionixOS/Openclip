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


SOUNDS = {"boom": boom, "boing": boing, "bonk": bonk, "scratch": scratch, "crickets": crickets, "riser": riser, "ding": ding, "pop": pop}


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
