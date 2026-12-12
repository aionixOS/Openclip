"""
fetch_assets.py — download CC0 packs from OpenGameArt (and single CC0 Freesound sounds) with proof of licence.

For every pack: fetch the page, refuse it unless its License(s) field lists CC0, save the page HTML as proof,
download its files, record url / author / fetch date / sha256 in assets/library/proof/packs.json.
Each pack goes into its own new directory under assets/library/_downloads/<slug>/; nothing here runs what it downloads.
Run: cd backend && .venv/bin/python fetch_assets.py
"""
import hashlib
import html
import json
import os
import re
import sys
import urllib.request
import zipfile
from datetime import date

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
LIB = os.path.join(ROOT, "assets", "library")
PROOF = os.path.join(LIB, "proof")
DL = os.path.join(LIB, "_downloads")
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/130 Safari/537.36"

# Hand-picked packs (each single recording's page says the uploader recorded it; au-yeah was dropped because it
# doesn't say). Left out on purpose: uploads of known meme recordings even when labelled CC0 (bruh-sound-effect:
# the uploader is very unlikely to own it), profanity packs, child voices.
PACKS = [
    "100-cc0-sfx", "30-weird-cc0-sfx", "15-strange-retro-sfx", "interface-sounds", "swishes-sound-pack", "wierd-whooshes",
    "air-whoosh", "75-cc0-breaking-falling-hit-sfx", "punch", "impact", "metal-impact-sounds", "4-metal-dingsrings",
    "do-you-remember-laughter", "group-giggling", "applause-in-a-large-hall-or-church", "oooooooooooooo", "mystery-sting",
    "long-sci-fi-sting", "hyper-ultra-fanfare", "voiceover-pack-40-lines", "voiceover-pack-fighter-40-taunts", "gotcha",
    "female-warrior-cheer", "pilot-style-voice-saying-game-over", "reversing-time-stuck-in-time",
    "genuine-sneeze-sound", "old-man-cough", "muffled-distant-explosion", "dynamite-sound-effect", "little-grunts",
    "10-book-page-flips", "54-casino-sound-effects-cards-dice-chips", "keyboard-soundpack-1-typing-and-single-keystrokes",
]  # Kenney's emotes-pack was tried and dropped: 32 px sprites; the Noto emoji stickers are sharper

# Single Freesound sounds (camera shutters) whose own licence element says Creative Commons 0. Originals need a login,
# so we save the page's public HQ preview (mp3) of the same recording. slug -> page path under freesound.org/people/
# Tried and dropped: 271010 and 125318 (a wind or cocking noise before the click).
FREESOUND = {
    "freesound-520684": "Tonik1105/sounds/520684", "freesound-376205": "jdaniel1999/sounds/376205",
    "freesound-87149": "benjohansen/sounds/87149", "freesound-539140": "ristooooo1/sounds/539140",
}


def get(url: str) -> bytes:
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=60).read()


def field(page: str, name: str) -> str:
    """Text of one Drupal field, up to where the next field starts."""
    m = re.search(rf'field-name-{name}\b[^>]*>(.*?)(?=<div class="field field-name-|$)', page, re.S)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", m.group(1)))).strip() if m else ""


def fetch(slug: str) -> dict:
    url = f"https://opengameart.org/content/{slug}"
    page = get(url).decode("utf-8", "replace")
    lic = field(page, "field-art-licenses")
    if not re.search(r"\bCC0\b", lic.split("Collections:")[0]):
        return {"slug": slug, "url": url, "status": "rejected", "why": f"licence field is not CC0: {lic[:80]!r}"}
    title = html.unescape(re.search(r"<title>(.*?)\s*\|", page).group(1)) if "<title>" in page else slug
    author = field(page, "author-submitter").replace("Author:", "").strip()
    files = sorted(set(re.findall(r'https://opengameart\.org/sites/default/files/(?!styles/|license_images/|pictures/)[^"\s]+\.(?:zip|7z|ogg|wav|mp3|flac|png)',
                                  field_html(page, "field-art-files"))))
    os.makedirs(os.path.join(DL, slug), exist_ok=True)
    with open(os.path.join(PROOF, f"{slug}.html"), "w") as f:
        f.write(page)
    got = []
    for fu in files:
        data = get(fu)
        dest = os.path.join(DL, slug, os.path.basename(fu))
        with open(dest, "wb") as f:
            f.write(data)
        got.append({"url": fu, "file": os.path.relpath(dest, LIB), "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)})
        if dest.endswith(".zip"):  # unpacked next to the archive (x/), the way the earlier packs were; nothing is run
            zipfile.ZipFile(dest).extractall(os.path.join(DL, slug, "x"))
    return {"slug": slug, "url": url, "status": "ok" if got else "no files", "title": title, "author": author, "license": "CC0 1.0",
            "license_url": "https://creativecommons.org/publicdomain/zero/1.0/", "license_field": lic.split("Collections:")[0].strip(),
            "proof_page": f"proof/{slug}.html", "fetched": date.today().isoformat(), "files": got}


def fetch_freesound(slug: str, path: str) -> dict:
    url = f"https://freesound.org/people/{path}/"
    page = get(url).decode("utf-8", "replace")
    m = re.search(r'title="Go to the full license text" href="([^"]+)"[^>]*>([^<]+)</a>', page)  # the sound's own licence
    if not m or "publicdomain/zero" not in m.group(1):
        return {"slug": slug, "url": url, "status": "rejected", "why": f"licence is not CC0: {m.group(2) if m else 'not found'!r}"}
    title, author = html.unescape(re.search(r"<title>Freesound - (.*?)</title>", page).group(1)).rsplit(" by ", 1)
    preview = re.search(r'https://cdn\.freesound\.org/previews/[^"]+-hq\.mp3', page).group(0)
    name = re.sub(r"[^a-z0-9]+", "-", re.sub(r"\.(wav|mp3|ogg|flac|aiff?)$", "", title.lower())).strip("-") + ".mp3"
    os.makedirs(os.path.join(DL, slug), exist_ok=True)
    with open(os.path.join(PROOF, f"{slug}.html"), "w") as f:
        f.write(page)
    data = get(preview)
    dest = os.path.join(DL, slug, name)
    with open(dest, "wb") as f:
        f.write(data)
    return {"slug": slug, "url": url, "status": "ok", "title": f"Freesound: {title}", "author": author, "license": "CC0 1.0",
            "license_url": "https://creativecommons.org/publicdomain/zero/1.0/",
            "license_field": f"License: {m.group(2)} (CC0 1.0, {m.group(1)}); file is the page's HQ preview",
            "proof_page": f"proof/{slug}.html", "fetched": date.today().isoformat(),
            "files": [{"url": preview, "file": os.path.relpath(dest, LIB), "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}]}


def field_html(page: str, name: str) -> str:
    i = page.find(f"field-name-{name}")
    return page[i:i + 6000] if i >= 0 else ""


if __name__ == "__main__":
    os.makedirs(PROOF, exist_ok=True)
    path = os.path.join(PROOF, "packs.json")
    done = {p["slug"]: p for p in json.load(open(path))} if os.path.exists(path) else {}
    for slug in sys.argv[1:] or PACKS + list(FREESOUND):
        if done.get(slug, {}).get("status") == "ok":
            continue
        try:
            done[slug] = fetch_freesound(slug, FREESOUND[slug]) if slug in FREESOUND else fetch(slug)
        except Exception as e:
            done[slug] = {"slug": slug, "status": "error", "why": f"{type(e).__name__}: {e}"}
        p = done[slug]
        print(f"{p['status']:9} {slug:40} {p.get('author', '')[:25]:25} {len(p.get('files', []))} files {p.get('why', '')}")
        json.dump(list(done.values()), open(path, "w"), indent=1)
