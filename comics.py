"""Comic naming / library-layout rules, shared by the /comics page (app.py) and the
one-off library migration (reorganize_comics.py).

Library layout:  <COMICS_DIR>/<Publisher>/<Series (Year)>/<original filename>
"""
import os
import re
from urllib.parse import urlparse

from bs4 import BeautifulSoup

COMIC_EXTS = {".cbz", ".cbr", ".cb7", ".cbt", ".pdf", ".epub"}

# GetComics URL category slug -> publisher folder name.
PUBLISHERS = {
    "marvel": "Marvel",
    "dc": "DC",
    "image": "Image",
    "dark-horse": "Dark Horse",
    "idw": "IDW",
    "boom-studios": "Boom! Studios",
    "dynamite": "Dynamite",
    "valiant": "Valiant",
    "indie": "Indie",
    "manga": "Manga",
    "other-comics": "Other",
}
DEFAULT_PUBLISHERS = [
    "Marvel", "DC", "Image", "Dark Horse", "IDW", "Boom! Studios", "Dynamite",
    "Valiant", "Oni Press", "Europe Comics", "Manga", "Other",
]

# Where the series name ends: an issue number ("#16", "001", "1-22"), a volume
# ("v06", "Vol. 3", "Volume 2", "Book 1") or "TPB". Bare 4-digit numbers only count
# when they can't be a year/title ("Action Comics 1050" yes, "Spider-Man 2099" no).
_ISSUE_RE = re.compile(
    r"""\s+(?:
        \#\s*\d
      | (?:\d{1,3}|(?!19\d\d|20\d\d)\d{4})(?:\.\d+)?(?:\s*[-–]\s*\d+)?(?=\s|$|[(+])
      | v\d+\b
      | vol(?:ume)?\.?\s*\d
      | book\s+\d
      | tpb\b
    )""",
    re.IGNORECASE | re.VERBOSE,
)
_PAREN_YEAR_RE = re.compile(r"\((\d{4})(?:\s*[-–]\s*\d{4})?\)")
_BARE_YEAR_RE = re.compile(r"\b(19[3-9]\d|20\d\d)\b")


def safe_segment(name, fallback="Unknown"):
    """One path segment that's valid on NTFS (the library lives on a Windows bind mount)."""
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "", name or "")
    name = re.sub(r"\s+", " ", name).strip()[:120].strip(" .")
    return name or fallback


def parse_comic_name(name):
    """Return (series, year) from a GetComics title or a scene-style filename.

    'Deadpool-Wolverine 001 (2025) (Digital) (Kileko-Empire).cbz' -> ('Deadpool-Wolverine', 2025)
    'Northlanders v03 - Blood In the Snow (2010) GetComics.INFO.cbr' -> ('Northlanders', 2010)
    'Batman #16 (2026)' -> ('Batman', 2026)
    """
    base, head, year = _split_year(name)
    cut = _ISSUE_RE.search(" " + head)
    series = (" " + head)[:cut.start()] if cut else head
    if year is None:
        rest = head[len(series):] if cut else ""
        ym = _BARE_YEAR_RE.search(rest) or _BARE_YEAR_RE.search(base)
        year = int(ym.group(1)) if ym else None

    series = re.sub(r"\([^)]*\)", "", series)     # "(Story Arc)", "(Graphic Novel)"
    series = re.sub(r"\s+", " ", series).strip(" -–:,.")
    return (series or base.strip()), year


def _split_year(name):
    """Normalise a title/filename and split it at the '(YYYY)' -> (base, head, year)."""
    base = name
    if os.path.splitext(base)[1].lower() in COMIC_EXTS | {".zip"}:
        base = os.path.splitext(base)[0]
    if " " not in base and "_" in base:  # A_A_002__2012___digital_TheGroup_
        base = base.replace("_", " ")
    base = re.sub(r"\s+", " ", base).strip()
    m = _PAREN_YEAR_RE.search(base)
    if m:
        return base, base[:m.start()], int(m.group(1))
    return base, base, None


def is_standalone(name):
    """True for books with no issue/volume number (omnibus, graphic novel, one-shot event):
    these live directly in the publisher folder instead of a one-file series folder.
    'Secret Wars By Jonathan Hickman Omnibus (2025)' -> True, 'Radioactive Spider-Man 001 (2025)' -> False
    """
    _base, head, _year = _split_year(name)
    return not _ISSUE_RE.search(" " + head)


def is_zip(path):
    with open(path, "rb") as f:
        return f.read(4) == b"PK\x03\x04"


def series_folder(series, year):
    return safe_segment(f"{series} ({year})" if year else series)


def find_existing_series(root, publisher, series, year):
    """Reuse an existing 'Series (YYYY)' folder for a new issue of that series.

    Picks the folder with the latest start year that is <= the issue's year (so issue
    #23 from 2026 lands in 'Ultimate Spider-Man (2024)', but a 2026 relaunch whose
    folder doesn't exist yet still gets its own). Searches the given publisher first,
    then every publisher. Returns (publisher, year) or None.
    """
    if not series or not os.path.isdir(root):
        return None
    pat = re.compile(rf"^{re.escape(safe_segment(series))}(?: \((\d{{4}})\))?$", re.IGNORECASE)
    pubs = [publisher] + sorted(p for p in os.listdir(root) if p != publisher)
    for pub in pubs:
        pub_dir = os.path.join(root, pub)
        if not pub or pub.startswith("_") or not os.path.isdir(pub_dir):
            continue
        best = None
        for d in os.listdir(pub_dir):
            m = pat.match(d)
            if not m or not os.path.isdir(os.path.join(pub_dir, d)):
                continue
            y = int(m.group(1)) if m.group(1) else None
            if year is None or y is None or y <= year:
                if best is None or (y or 0) > (best or 0):
                    best = y if y is not None else 0
        if best is not None:
            return pub, (best or None)
    return None


def publisher_from_url(url):
    """'https://getcomics.org/marvel/batman-16-2026/' -> 'Marvel' (None for unknown/no slug)."""
    parts = [p for p in urlparse(url).path.split("/") if p]
    if len(parts) >= 2:
        slug = parts[0].lower()
        return PUBLISHERS.get(slug, slug.replace("-", " ").title())
    return None


def title_from_url(url):
    """Fallback title from the post slug: 'batman-16-2026' -> 'Batman 16 2026'."""
    parts = [p for p in urlparse(url).path.split("/") if p]
    return parts[-1].replace("-", " ").title() if parts else url


# Download hosts on a GetComics post, matched against a button's title or a pack
# link's text (lowercased, whitespace removed). "mega" goes last so it can't shadow others.
HOST_KEYS = [
    ("downloadnow", "main"), ("mainserver", "main"), ("link1", "main"),
    ("mirror", "mirror"), ("link2", "mirror"),
    ("mediafire", "mediafire"), ("zippyshare", "zippyshare"), ("userscloud", "userscloud"),
    ("pixeldrain", "pixeldrain"), ("terabox", "terabox"), ("vikingfile", "vikingfile"),
    ("mega", "mega"),
]


def _host_key(text):
    t = re.sub(r"\s", "", (text or "").lower())
    for needle, key in HOST_KEYS:
        if needle in t:
            return key
    return None


def _button_title(anchor):
    """Title of a button set in a multi-book post: the first <strong> of the paragraph
    above it (the same rule get-comics uses, so its failure messages match)."""
    p = anchor.find_previous(lambda t: t.name == "p" and t.find("strong"))
    return p.find("strong").get_text(" ", strip=True) if p else ""


def parse_links(content, title=""):
    """Group a post's download links by book: [{"title", "links": {host: url}}].

    Posts use either button sets (a[title="DOWNLOAD NOW" / "PIXELDRAIN" ...], one set per
    book, a repeated host starting the next set) or a <li> per book whose links are named
    "Main Server", "PIXELDRAIN", .... Weekly packs that only link to other posts give [].
    """
    groups = []
    buttons = [(a, _host_key(a.get("title"))) for a in content.select("a[title][href]")]
    buttons = [(a, key) for a, key in buttons if key]
    if buttons:
        current = None
        for a, key in buttons:
            if current is None or key in current["links"]:
                current = {"title": _button_title(a), "links": {}}
                groups.append(current)
            current["links"][key] = a["href"]
        if len(groups) == 1 and title:
            groups[0]["title"] = title
        return groups
    for li in content.select("li"):
        links = {}
        for a in li.find_all("a", href=True):
            key = _host_key(a.get_text())
            if key and key not in links:
                links[key] = a["href"]
        if links:
            text = "".join(li.find_all(string=True, recursive=False)).strip()
            groups.append({"title": text.rstrip(" :"), "links": links})
    return groups


def parse_post(html):
    """Pull preview fields and download links out of a GetComics post page."""
    soup = BeautifulSoup(html, "html.parser")
    info = {}
    h1 = soup.find("h1")
    if h1:
        info["title"] = h1.get_text(" ", strip=True)
    og = soup.find("meta", property="og:image")
    if og and og.get("content"):
        info["cover"] = og["content"]
    content = soup.select_one("section.post-contents") or soup
    text = content.get_text(" ", strip=True)
    m = re.search(r"Year\s*:\s*(\d{4})", text)
    if m:
        info["year"] = int(m.group(1))
    m = re.search(r"Size\s*:\s*([\d.,]+\s*[KMGT]?B)", text, re.IGNORECASE)
    if m:
        info["size"] = m.group(1)
    groups = parse_links(content, info.get("title", ""))
    info["groups"] = groups
    info["sources"] = list(dict.fromkeys(k for g in groups for k in g["links"]))
    if groups:
        info["multi"] = len(groups) > 1
    else:
        # More than one main-server button, or a list of per-issue links = multi-file pack.
        buttons = content.select('a[title="DOWNLOAD NOW" i]')
        info["multi"] = len(buttons) > 1 or (not buttons and bool(content.select("li a")))
    return info
