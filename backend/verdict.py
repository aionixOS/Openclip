"""
Record a review verdict on a clip (a recommendation, never an approval):
    .venv/bin/python verdict.py <clip_id> approve|reject|revise "reason" ["reason" ...] [--by NAME]
"approve" makes the clip appear under "Approve recommended" in the Library until the clip changes; a person still clicks.
"""
import argparse
import asyncio

import library  # type: ignore

ap = argparse.ArgumentParser()
ap.add_argument("clip_id")
ap.add_argument("verdict", choices=["approve", "reject", "revise"])
ap.add_argument("reasons", nargs="+")
ap.add_argument("--by", default="advisor review")
a = ap.parse_args()
c = asyncio.run(library.record_verdict(a.clip_id, a.verdict, a.reasons, a.by))
print(f"{c['title']}: {a.verdict} · recommended={c['recommended']}" + (f" · blocked by: {'; '.join(c['approval_problems'])}" if c["approval_problems"] else ""))
