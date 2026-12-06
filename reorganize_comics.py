"""One-off: reshuffle an existing comics folder into <Publisher>/<Series (Year)>/.

    docker exec downloader python reorganize_comics.py           # dry run: print + write plan CSV
    docker exec downloader python reorganize_comics.py --apply   # actually move files

Nothing is deleted: exact duplicates (same name + size) go to _duplicates/, and only
folders left completely empty afterwards are removed.
"""
import argparse
import csv
import os
import re
import sys
from collections import defaultdict

import comics

# Top-level folders that are curated reading orders: moved whole, never split by series.
KEEP_AS_UNIT = {
    "Infinity": ("Marvel", "Infinity Saga (1991)"),
}

# Filename regex -> overrides for files the name alone can't place.
FILE_OVERRIDES = [
    (r"^Northlanders\b", {"publisher": "DC"}),
    (r"^(Nobody|ODR) \(", {"publisher": "Europe Comics"}),
    (r"^Season of the Bruja\b", {"publisher": "Oni Press"}),
    (r"^A_A_\d", {"publisher": "Valiant", "series": "A&A"}),
]

# Current top-level folder -> publisher.
FOLDER_PUBLISHER = {
    "Marvel Misc": "Marvel", "Avengers": "Marvel", "Ultimate Universe": "Marvel",
    "X Men": "Marvel", "Alias": "Marvel", "Secret Wars 2015": "Marvel",
    "Star Wars": "Dark Horse",
}

# Series-name keywords that mean Marvel for loose files in the root.
MARVEL_KEYWORDS = re.compile(
    r"\b(Daredevil|Deadpool|Wolverine|Fantastic Four|Spider-Man|Captain America|Kahori|"
    r"X-Men|Avengers|Thor|Hulk|Iron Man|Ultimate|Black Panther|Marvel)\b", re.IGNORECASE)

PLAN_CSV = "_reorganize_plan.csv"
DUP_DIR = "_duplicates"


def normalise_ext(name):
    base, ext = os.path.splitext(name)
    return base + ext.lower()


def lone_file(dirpath):
    """True if the folder holds exactly one file and no subfolders."""
    entries = os.listdir(dirpath)
    return len(entries) == 1 and os.path.isfile(os.path.join(dirpath, entries[0]))


def guess_publisher(top, name, series):
    if top in comics.DEFAULT_PUBLISHERS:
        return top, "already in publisher folder"
    if top in FOLDER_PUBLISHER:
        return FOLDER_PUBLISHER[top], f"from folder '{top}'"
    if MARVEL_KEYWORDS.search(series):
        return "Marvel", "series keyword"
    return "Other", "UNKNOWN - review"


def build_plan(root):
    moves = []          # (src_abs, dst_abs, publisher, reason)
    groups = defaultdict(list)   # (publisher, series_lower) -> [(src, name, series, year, reason)]

    for top in sorted(os.listdir(root)):
        top_abs = os.path.join(root, top)
        if top.startswith(("_", ".")):
            continue
        if top in KEEP_AS_UNIT and os.path.isdir(top_abs):
            pub, folder = KEEP_AS_UNIT[top]
            moves.append((top_abs, os.path.join(root, pub, folder), pub, "reading order, moved whole"))
            continue
        # Already-organised publisher folders: leave Publisher/Series (Year)/file alone.
        organised = top in comics.DEFAULT_PUBLISHERS
        for dirpath, _dirs, files in os.walk(top_abs) if os.path.isdir(top_abs) else [(root, [], [top])]:
            for name in files:
                ext = os.path.splitext(name)[1].lower()
                if ext not in comics.COMIC_EXTS:
                    continue
                src = os.path.join(dirpath, name)
                rel_parts = os.path.relpath(src, root).split(os.sep)
                if organised and len(rel_parts) >= 3:
                    # Already Publisher/Series (Year)/... - only lift a lone standalone
                    # book out of its one-file folder; never touch deeper reading orders.
                    if len(rel_parts) == 3 and comics.is_standalone(name) and lone_file(dirpath):
                        moves.append((src, os.path.join(root, top, normalise_ext(name)), top,
                                      "standalone, lifted out of one-file folder"))
                    continue
                series, year = comics.parse_comic_name(name)
                over = {}
                for pat, o in FILE_OVERRIDES:
                    if re.search(pat, name, re.IGNORECASE):
                        over = o
                        break
                series = over.get("series", series)
                if "publisher" in over:
                    pub, reason = over["publisher"], "override"
                else:
                    pub, reason = guess_publisher(top if os.path.isdir(top_abs) else "", name, series)
                groups[(pub, series.lower())].append((src, name, series, year, reason))

    # One folder per series; its year is the earliest issue year (files with no year
    # just follow their siblings). A lone standalone book (omnibus, graphic novel,
    # one-shot) sits directly in the publisher folder instead.
    for (pub, _key), items in groups.items():
        if len(items) == 1 and comics.is_standalone(items[0][1]):
            src, name, _s, _y, reason = items[0]
            moves.append((src, os.path.join(root, pub, normalise_ext(name)), pub, reason + ", standalone"))
            continue
        years = [y for *_, y, _r in items if y]
        year = min(years) if years else None
        folder = comics.series_folder(items[0][2], year)
        for src, name, _s, _y, reason in items:
            moves.append((src, os.path.join(root, pub, folder, normalise_ext(name)), pub, reason))

    # Resolve collisions: identical duplicates -> _duplicates/, different files -> " (2)".
    taken = {}
    final = []
    for src, dst, pub, reason in sorted(moves, key=lambda m: (m[1].lower(), len(m[0]), m[0])):
        key = dst.lower()
        if key in taken and os.path.isfile(src):
            if os.path.getsize(src) == os.path.getsize(taken[key]):
                dst = os.path.join(root, DUP_DIR, os.path.relpath(src, root))
                reason = f"duplicate of {os.path.relpath(taken[key], root)}"
            else:
                base, ext = os.path.splitext(dst)
                n = 2
                while f"{base} ({n}){ext}".lower() in taken:
                    n += 1
                dst = f"{base} ({n}){ext}"
        taken.setdefault(dst.lower(), src)
        if os.path.normcase(src) != os.path.normcase(dst):
            final.append((src, dst, pub, reason))
    return final


def empty_dirs(root):
    """Folders that contain no files at all (bottom-up), excluding root."""
    out = []
    for dirpath, _dirs, files in os.walk(root, topdown=False):
        if dirpath == root:
            continue
        if not files and all(os.path.join(dirpath, d) in out for d in os.listdir(dirpath)
                             if os.path.isdir(os.path.join(dirpath, d))):
            out.append(dirpath)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default=os.environ.get("COMICS_DIR", "/app/comics"))
    ap.add_argument("--apply", action="store_true", help="move files (default is a dry run)")
    args = ap.parse_args()
    root = os.path.abspath(args.root)

    plan = build_plan(root)
    rel = lambda p: os.path.relpath(p, root)

    with open(os.path.join(root, PLAN_CSV), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["src", "dst", "publisher", "reason"])
        for src, dst, pub, reason in plan:
            w.writerow([rel(src), rel(dst), pub, reason])

    by_dst_dir = defaultdict(list)
    for src, dst, pub, reason in plan:
        by_dst_dir[os.path.dirname(rel(dst)) if os.path.isfile(src) else rel(dst)].append((src, reason))
    for d in sorted(by_dst_dir, key=str.lower):
        items = by_dst_dir[d]
        flags = sorted({r for _s, r in items if "UNKNOWN" in r or "duplicate" in r})
        print(f"{d}/  <- {len(items)} item(s){'  [' + '; '.join(flags) + ']' if flags else ''}")
    unknown = sum(1 for *_x, r in plan if "UNKNOWN" in r)
    dups = sum(1 for *_x, r in plan if r.startswith("duplicate"))
    print(f"\n{len(plan)} move(s), {dups} duplicate(s) -> {DUP_DIR}/, {unknown} with unknown publisher")
    print(f"Plan written to {rel(os.path.join(root, PLAN_CSV))}")

    if not args.apply:
        print("Dry run - nothing moved. Re-run with --apply.")
        return

    for src, dst, _pub, _reason in plan:
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if os.path.exists(dst):
            print(f"SKIP (exists): {rel(src)} -> {rel(dst)}", file=sys.stderr)
            continue
        os.replace(src, dst)
    removed = empty_dirs(root)
    for d in removed:
        os.rmdir(d)
    print(f"Moved {len(plan)} item(s), removed {len(removed)} empty folder(s).")


if __name__ == "__main__":
    main()
