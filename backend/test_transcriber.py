"""whisper.cpp transcript conversion and fallback checks. Run: .venv/bin/python test_transcriber.py"""
import asyncio
import os
import stat
import tempfile

import transcriber

# --- conversion: integer ms -> seconds, empty lines dropped, monotonic, back-to-back repeats merged
doc = {"transcription": [
    {"offsets": {"from": 0, "to": 1500}, "text": " hello there"},
    {"offsets": {"from": 1500, "to": 1500}, "text": "  "},
    {"offsets": {"from": 1400, "to": 2600}, "text": "okay"},          # starts before the previous start: clamped
    {"offsets": {"from": 2600, "to": 3000}, "text": "okay"},          # repeat loop: merged
    {"offsets": {"from": 3200, "to": 4100}, "text": "done."},
    {"text": "no offsets"},
]}
segs = transcriber.cpp_segments(doc)
assert segs == [{"start": 0.0, "end": 1.5, "text": "hello there"}, {"start": 1.4, "end": 3.0, "text": "okay"},
                {"start": 3.2, "end": 4.1, "text": "done."}], segs
assert transcriber.cpp_segments({}) == []

# --- fallbacks: every whisper.cpp failure lands on openai-whisper
tmp = tempfile.mkdtemp()
calls = []


async def fake_openai(path, whisper_model="base"):
    calls.append((path, whisper_model))
    return [{"start": 0.0, "end": 1.0, "text": "fallback"}]

transcriber._get_openai_whisper_transcript = fake_openai
transcriber.TRANSCRIBER = "cpp"
real_cli, real_model = transcriber.WHISPER_CLI, transcriber.WHISPER_CPP_MODEL

clip = os.path.join(tmp, "a.mp4")  # 40s of tone so "no speech" counts as a failure
os.system(f"'{transcriber.ffbin.ffmpeg()}' -v error -y -f lavfi -i sine=d=40 -f lavfi -i color=s=64x64:d=40 -shortest '{clip}'")


def fake_cli(body: str) -> str:
    p = os.path.join(tmp, f"cli{len(os.listdir(tmp))}.sh")
    open(p, "w").write("#!/bin/bash\n" + body)
    os.chmod(p, os.stat(p).st_mode | stat.S_IEXEC)
    return p


def write_json(content: str) -> str:  # whisper-cli writes <-of>.json; find -of in "$@"
    return 'while [ "$1" != "-of" ]; do shift; done; echo \'' + content + '\' > "$2.json"'


cases = {
    "missing binary": dict(cli="/nonexistent/whisper-cli", model=real_model),
    "missing model": dict(cli=real_cli, model=os.path.join(tmp, "ggml-large-v3-turbo.bin")),
    "non-zero exit": dict(cli=fake_cli("exit 3"), model=real_model),
    "unparseable json": dict(cli=fake_cli(write_json("{not json")), model=real_model),
    "no speech": dict(cli=fake_cli(write_json('{"transcription": []}')), model=real_model),
}
open(cases["missing model"]["model"], "wb").write(b"partial")  # incomplete file must be refused too
for name, c in cases.items():
    transcriber.WHISPER_CLI, transcriber.WHISPER_CPP_MODEL = c["cli"], c["model"]
    before = len(calls)
    out = asyncio.run(transcriber._get_whisper_transcript(clip))
    assert out == [{"start": 0.0, "end": 1.0, "text": "fallback"}] and len(calls) == before + 1, name

# timeout: a hung whisper-cli is killed and we fall back
transcriber.CPP_TIMEOUT_MIN, transcriber.CPP_TIMEOUT_PER_AUDIO_S = 1.0, 0.0
transcriber.WHISPER_CLI, transcriber.WHISPER_CPP_MODEL = fake_cli("sleep 10"), real_model
before = len(calls)
import time  # noqa: E402
t0 = time.time()
assert asyncio.run(transcriber._get_whisper_transcript(clip))[0]["text"] == "fallback" and len(calls) == before + 1
assert time.time() - t0 < 8, "timeout did not fire"
transcriber.CPP_TIMEOUT_MIN, transcriber.CPP_TIMEOUT_PER_AUDIO_S = 600.0, 1.0

# a working fake CLI is used without falling back
transcriber.WHISPER_CLI = fake_cli(write_json('{"transcription": [{"offsets": {"from": 250, "to": 1250}, "text": " hi"}]}'))
before = len(calls)
assert asyncio.run(transcriber._get_whisper_transcript(clip)) == [{"start": 0.25, "end": 1.25, "text": "hi"}] and len(calls) == before

# openai mode never touches whisper.cpp
transcriber.TRANSCRIBER = "openai"
assert asyncio.run(transcriber._get_whisper_transcript(clip))[0]["text"] == "fallback"

# no captions anywhere and no Gemini key: extract_captions reaches local Whisper with the chosen model
async def no_captions(*a, **k):
    return []
transcriber._get_transcript_api_captions = transcriber._get_manual_captions = transcriber._get_auto_captions = no_captions
os.environ.pop("GEMINI_API_KEY", None)
out = asyncio.run(transcriber.extract_captions("https://youtu.be/x", clip, whisper_model="small"))
assert out[0]["text"] == "fallback" and calls[-1] == (clip, "small"), calls[-1]
print("test_transcriber: all checks passed")
