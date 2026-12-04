"""
tts_say.py — speak lines in a synthetic voice (Chatterbox). Runs under the Chatterbox venv, NOT OpenClip's:

  <TTS_PYTHON> tts_say.py '[{"out": "a.wav", "text": "...", "ref": null, "seed": 11, "exaggeration": 0.7, "cfg_weight": 0.4, "temperature": 0.8}]'

ref null = Chatterbox's built-in voice. A ref must be a synthetic sample (see commentary.VOICE), never a person's
recording: this voice speaks on a public channel and must not sound like anyone real.
The model is loaded once for the whole list. Chatterbox watermarks its output (inaudible).
"""
import fcntl
import json
import sys
from pathlib import Path

import soundfile as sf
import torch
from chatterbox.tts import ChatterboxTTS

jobs = json.loads(sys.argv[1])
lock_dir = Path(sys.prefix).parent / ".cache"  # the venv's project: its other Chatterbox runs queue on this same lock
lock_dir.mkdir(exist_ok=True)
with open(lock_dir / "tts.lock", "w") as lock:
    fcntl.flock(lock, fcntl.LOCK_EX)
    device = "mps" if torch.backends.mps.is_available() else "cpu"
    _load = torch.load  # checkpoints are saved for CUDA; map them onto this machine's device
    torch.load = lambda *a, **kw: _load(*a, **{"map_location": torch.device(device), **kw})
    model = ChatterboxTTS.from_pretrained(device=device)
    for j in jobs:
        torch.manual_seed(j["seed"])
        wav = model.generate(j["text"], audio_prompt_path=j.get("ref"), exaggeration=j["exaggeration"], cfg_weight=j["cfg_weight"],
                             temperature=j["temperature"])
        sf.write(j["out"], wav.squeeze(0).cpu().numpy(), model.sr)
        print("wrote", j["out"], flush=True)
