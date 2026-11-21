These sounds are original and generated procedurally (numpy, seeded): filtered noise and sine, with no samples and
no third-party audio. Where each file comes from:

- `boing`, `bonk`, `boom`, `crickets`, `ding`, `pop`, `riser`, `scratch`: written by `backend/make_sfx.py`
  (`cd backend && .venv/bin/python make_sfx.py`). Seeded, so every run produces identical files.
- `whoosh_in`, `stamp`: generated earlier by Creative Studio's `~/CreativeStudio/engine/scripts/sfx.py`
  (same method). They were copied in, and nothing in this repo regenerates them.
  - `whoosh_in` is mixed in so it ends when the burned-in hook leaves the screen (at 1.5s).
  - `stamp` is mixed in as a soft impact on the clip's loudest reaction spike.

No music is ever embedded in the file. A clip flagged with an audio note is a candidate for adding a trending sound
natively in the YouTube app, where the licence comes with YouTube's own audio library.
