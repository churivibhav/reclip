"""folder.jpg artwork for the comics library, so Jellyfin shows something nicer than
a generic folder icon:

  <Publisher>/folder.jpg        publisher logo on a poster-shaped card (or a typographic
                                card with the name, for publishers without a known logo)
  <Publisher>/<Series>/folder.jpg   first page of the series' first issue

    docker exec downloader python folder_art.py            # fill in missing folder.jpg
    docker exec downloader python folder_art.py --force    # regenerate all of them

The /comics page calls ensure_art() after every download, so new publishers and series
get art automatically. Existing folder.jpg files are never overwritten without --force,
so a hand-picked image always wins.
"""
import argparse
import io
import os
import re
import subprocess
import zipfile

import requests
from PIL import Image, ImageDraw, ImageFont

import comics

ART_NAME = "folder.jpg"
POSTER_SIZE = (600, 900)      # 2:3, how Jellyfin lays out book/folder posters
COVER_WIDTH = 600
IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp")
UA = "reclip-folder-art/1.0 (personal media library; https://github.com/churivibhav/reclip)"
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"

# Publisher -> (Wikimedia Commons file, card background). Logos are PNG renders of
# the Commons file; publishers not listed get a typographic card instead.
LOGOS = {
    "DC": ("DC 2024 flat.svg", "#ffffff"),
    "Marvel": ("Marvel Logo.svg", "#151515"),
    "Valiant": ("Valiant Comics logo (April 2012).svg", "#000000"),
    "Dark Horse": ("Dark Horse Comics wordmark.svg", "#ffffff"),
    "IDW": ("IDW Publishing logo 2025.svg", "#ffffff"),
    "Dynamite": ("Dynamite Entertainment Logo.png", "#ffffff"),
}
COMMONS_FILE_URL = "https://commons.wikimedia.org/wiki/Special:FilePath/{}?width=800"


def _natural_key(s):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]


def _save_jpeg(img, path):
    img = img.convert("RGB")
    tmp = path + ".tmp"
    img.save(tmp, "JPEG", quality=88, optimize=True)
    os.replace(tmp, path)


# --- publisher cards ------------------------------------------------------------

def _fetch_logo(filename):
    url = COMMONS_FILE_URL.format(requests.utils.quote(filename.replace(" ", "_")))
    res = requests.get(url, headers={"User-Agent": UA}, timeout=30)
    res.raise_for_status()
    return Image.open(io.BytesIO(res.content)).convert("RGBA")


def _fit_text(draw, text, max_w, start=150):
    size = start
    while size > 24:
        font = ImageFont.truetype(FONT, size)
        if draw.textlength(text, font=font) <= max_w:
            return font
        size -= 6
    return ImageFont.truetype(FONT, size)


def publisher_card(name):
    """A 2:3 poster: logo centred on its brand background, or the name set in type."""
    w, h = POSTER_SIZE
    if name in LOGOS:
        filename, bg = LOGOS[name]
        try:
            logo = _fetch_logo(filename)
            card = Image.new("RGBA", POSTER_SIZE, bg)
            logo.thumbnail((int(w * 0.8), int(h * 0.5)), Image.LANCZOS)
            card.alpha_composite(logo, ((w - logo.width) // 2, (h - logo.height) // 2))
            return card
        except Exception as e:  # offline / Commons hiccup: fall back to the type card
            print(f"  logo fetch failed for {name}: {e}")

    card = Image.new("RGBA", POSTER_SIZE, "#18181b")
    draw = ImageDraw.Draw(card)
    words = name.split()
    # One word per line reads better on a tall card ("Europe / Comics", "Oni / Press").
    lines = words if len(words) > 1 else [name]
    fonts = [_fit_text(draw, line, w * 0.82) for line in lines]
    font = min(fonts, key=lambda f: f.size)
    line_h = font.size * 1.15
    y = (h - line_h * len(lines)) / 2
    for line in lines:
        tw = draw.textlength(line, font=font)
        draw.text(((w - tw) / 2, y), line, font=font, fill="#fafafa")
        y += line_h
    draw.rectangle([w * 0.38, h - 120, w * 0.62, h - 112], fill="#dc2626")  # reclip red rule
    return card


# --- series covers ----------------------------------------------------------------

BSDTAR_ENV = {**os.environ, "LC_ALL": "C.UTF-8"}  # else non-ASCII entry names fail to extract
CBR_HELPER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cbr_page.mjs")


def _first_page(comic_path):
    """Bytes of the first page image inside a .cbz/.cbr/.cb7 (None if unreadable)."""
    def pick(names):
        pages = [n for n in names if n.lower().endswith(IMAGE_EXTS)
                 and "__macosx" not in n.lower() and not os.path.basename(n).startswith(".")]
        return min(pages, key=_natural_key) if pages else None

    if comics.is_zip(comic_path):
        try:
            with zipfile.ZipFile(comic_path) as z:
                name = pick(z.namelist())
                return z.read(name) if name else None
        except zipfile.BadZipFile:
            pass  # damaged central directory: bsdtar can often still stream it
    # RAR / 7z / tar: libarchive's bsdtar reads them all (incl. RAR5).
    listing = subprocess.run(["bsdtar", "-tf", comic_path], capture_output=True, text=True,
                             timeout=60, env=BSDTAR_ENV)
    name = pick(listing.stdout.splitlines())
    if not name:
        return None
    out = subprocess.run(["bsdtar", "-xOf", comic_path, name], capture_output=True, timeout=60, env=BSDTAR_ENV)
    if out.returncode != 0 or not out.stdout:
        # libarchive can list but not decode some older RAR methods; fall back to the
        # official unrar (WASM build bundled with get-comics).
        out = subprocess.run(["node", CBR_HELPER, comic_path, name], capture_output=True, timeout=120)
    return out.stdout or None


def _comics_in_order(folder):
    """Comic files in reading order, searching subfolders (reading-order units)."""
    for dirpath, dirs, files in os.walk(folder):
        dirs.sort(key=_natural_key)
        for f in sorted(files, key=_natural_key):
            if os.path.splitext(f)[1].lower() in comics.COMIC_EXTS - {".pdf", ".epub"}:
                yield os.path.join(dirpath, f)


def series_cover(folder, tries=3):
    """First page of the first readable issue (skips up to `tries` damaged files)."""
    for i, comic in enumerate(_comics_in_order(folder)):
        if i >= tries:
            break
        try:
            data = _first_page(comic)
            if not data:
                continue
            img = Image.open(io.BytesIO(data))
            img.load()
        except Exception:
            continue
        if img.width > COVER_WIDTH:
            img = img.resize((COVER_WIDTH, round(img.height * COVER_WIDTH / img.width)), Image.LANCZOS)
        return img
    return None


# --- library walk -------------------------------------------------------------------

def _write(path, make, force, log):
    if os.path.exists(path) and not force:
        return False
    try:
        img = make()
    except Exception as e:
        log(f"  skipped {path}: {e}")
        return False
    if img is None:
        return False
    _save_jpeg(img, path)
    return True


def ensure_art(root, publisher, series_dir=None, force=False, log=print):
    """Make folder.jpg for one publisher (and optionally one series folder under it)."""
    pub_dir = os.path.join(root, publisher)
    made = []
    if os.path.isdir(pub_dir) and _write(os.path.join(pub_dir, ART_NAME),
                                         lambda: publisher_card(publisher), force, log):
        made.append(os.path.join(publisher, ART_NAME))
    if series_dir and os.path.normpath(series_dir) != os.path.normpath(pub_dir) and os.path.isdir(series_dir):
        if _write(os.path.join(series_dir, ART_NAME), lambda: series_cover(series_dir), force, log):
            made.append(os.path.relpath(os.path.join(series_dir, ART_NAME), root))
    return made


def ensure_library_art(root, force=False, log=print):
    made = []
    for publisher in sorted(os.listdir(root)):
        pub_dir = os.path.join(root, publisher)
        if publisher.startswith(("_", ".")) or not os.path.isdir(pub_dir):
            continue
        made += ensure_art(root, publisher, force=force, log=log)
        # Every folder below the publisher that holds comics (series folders, and the
        # parts of reading-order units like Infinity Saga/1 TheInfinityGauntlet).
        for dirpath, dirs, _files in os.walk(pub_dir):
            dirs[:] = [d for d in dirs if not d.startswith((".", "_"))]
            for d in dirs:
                sub = os.path.join(dirpath, d)
                if _write(os.path.join(sub, ART_NAME), lambda: series_cover(sub), force, log):
                    made.append(os.path.relpath(os.path.join(sub, ART_NAME), root))
    return made


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default=os.environ.get("COMICS_DIR", "/app/comics"))
    ap.add_argument("--force", action="store_true", help="regenerate existing folder.jpg files")
    args = ap.parse_args()
    made = ensure_library_art(os.path.abspath(args.root), force=args.force)
    for m in made:
        print(m)
    print(f"{len(made)} folder.jpg written")


if __name__ == "__main__":
    main()
