"""frames_review.qa_findings never stops a render, and maps findings into qa.py's shape. No model needed.
The model itself is checked by `python frames_review.py --selftest`."""
import os

import frames_review as fr

real_available, real_review = fr.available, fr.review

os.environ["FRAMES_REVIEW"] = "0"
fr.available = lambda model=fr.MODEL: (_ for _ in ()).throw(AssertionError("must not even probe Ollama when switched off"))
assert fr.qa_findings("x.mp4") == []
del os.environ["FRAMES_REVIEW"]

fr.available = lambda model=fr.MODEL: False
assert fr.qa_findings("x.mp4") == []

fr.available = lambda model=fr.MODEL: True
fr.review = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("model crashed"))
assert fr.qa_findings("x.mp4") == []

seen = {}
fr.review = lambda path, captions=None, **k: seen.update(captions=captions) or {"verdict": "fail", "frames": 3, "findings": [
    {"t": 4.0, "type": "text_cut_off", "severity": "fail", "detail": "caption at the bottom edge: 'WE WAITED'"},
    {"t": 6.0, "type": "text_cut_off", "severity": "warn", "detail": "text at the top edge: 'MAP'"}]}
ass = "Dialogue: 0,0:00:00.00,0:00:01.20,Default,,0,0,0,,{\\an2}WE WAITED\\N13 YEARS"
out = fr.qa_findings("x.mp4", ass, "Kai finally plays")
assert out == [{"level": "fail", "check": "frames", "message": "4.0s: caption at the bottom edge: 'WE WAITED'"},
               {"level": "warn", "check": "frames", "message": "6.0s: text at the top edge: 'MAP'"}], out
assert "WE WAITED" in seen["captions"] and "13 YEARS" in seen["captions"] and "Kai finally plays" in seen["captions"], seen

fr.review = lambda *a, **k: {"verdict": "error", "frames": 0, "findings": []}
assert fr.qa_findings("x.mp4")[0]["message"] == "frame review saw no frames"

fr.available, fr.review = real_available, real_review
print("test_frames_review: ok")
