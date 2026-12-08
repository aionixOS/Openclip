"""
Mark a clip "Needs edit" from a terminal or Claude Code, by the short id the Library shows (#03f83497) or the full id:
    .venv/bin/python needs_edit.py <id> [branding] [hook] [originality] [--note "what else"]
Holds it out of scheduling, records the fixes and runs the edit pass (hook, logo) before exiting.
Approving it again stays a person's click in the Library.
"""
import argparse
import asyncio

import library  # type: ignore
import repair  # type: ignore

ap = argparse.ArgumentParser()
ap.add_argument("clip")
ap.add_argument("fixes", nargs="*", help="branding, hook, originality (the pass acts on branding and hook)")
ap.add_argument("--note", default="")
a = ap.parse_args()


async def main() -> dict:
    cid = await library.find_clip_id(a.clip)
    await library.api_needs_edit(cid, library.NeedsEdit(fixes=a.fixes, note=a.note))
    await asyncio.gather(*repair._running.values())
    return await library.get_library_clip(cid)


try:
    c = asyncio.run(main())
except library.HTTPException as e:
    raise SystemExit(e.detail)
p = c["edit_notes"].get("edit_pass") or {}
done = [x for x in ("hook" if p.get("hook") else "", f"logo {p['logo']}" if p.get("logo") else "") if x]
print(f"#{c['id'][:8]} {c['title']}: needs edit · edit pass: {p.get('error') or ', '.join(done) or 'nothing added'}"
      + (f" · skipped: {'; '.join(p['skipped'])}" if p.get("skipped") else ""))
