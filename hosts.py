"""Direct downloads from the file hosts GetComics posts link to, for books get-comics
can't fetch: it only downloads from the main/mirror servers, Mega, MediaFire, Zippyshare
and UsersCloud, while many posts now carry only Pixeldrain / Terabox / Vikingfile links.

Each resolver turns a post link into a list of files ({name, size, url, auth}) that
download() then streams into the job's scratch folder. finish() applies the same
post-processing get-comics does with -z: unpack .zip packs, convert RAR .cbr to .cbz.
"""
import os
import re
import shutil
import subprocess
import time
import uuid
import zipfile
from urllib.parse import parse_qs, urlparse

import requests

import comics

PIXELDRAIN_API_KEY = os.environ.get("PIXELDRAIN_API_KEY", "")
# Cookie string from a logged-in Terabox session: "ndus=..." (or just the ndus value).
TERABOX_COOKIE = os.environ.get("TERABOX_COOKIE", "")

# Hosts get-comics downloads from itself.
GETCOMICS_HOSTS = {"main", "mirror", "mega", "mediafire", "zippyshare", "userscloud"}
LABELS = {
    "main": "Main server", "mirror": "Mirror", "mega": "Mega", "mediafire": "MediaFire",
    "zippyshare": "Zippyshare", "userscloud": "UsersCloud", "pixeldrain": "Pixeldrain",
    "terabox": "Terabox", "vikingfile": "Vikingfile",
}


class HostError(Exception):
    pass


def new_session(user_agent):
    s = requests.Session()
    s.headers["User-Agent"] = user_agent
    return s


def resolve_redirect(session, url):
    """GetComics wraps some host links in getcomics.org/dls/... redirects."""
    host = (urlparse(url).hostname or "").lower()
    if not host.endswith(("getcomics.org", "getcomics.info")):
        return url
    res = session.get(url, allow_redirects=False, timeout=20)
    location = res.headers.get("Location")
    if res.is_redirect and location:
        return location
    raise HostError(f"GetComics link didn't redirect (HTTP {res.status_code})")


# --- Pixeldrain -----------------------------------------------------------------

PIXELDRAIN_RE = re.compile(r"pixeldrain\.[a-z]+/(?:(u|l)|api/(file|list))/([A-Za-z0-9]+)", re.I)


def pixeldrain_files(session, url):
    m = PIXELDRAIN_RE.search(url)
    if not m:
        raise HostError(f"unrecognised Pixeldrain link {url}")
    is_list = (m.group(1) or "").lower() == "l" or (m.group(2) or "").lower() == "list"
    file_id = m.group(3)
    auth = ("", PIXELDRAIN_API_KEY) if PIXELDRAIN_API_KEY else None
    api = "https://pixeldrain.com/api"
    res = session.get(f"{api}/list/{file_id}" if is_list else f"{api}/file/{file_id}/info",
                      auth=auth, timeout=20)
    if res.status_code == 404:
        raise HostError("file not found (removed?)")
    try:
        data = res.json()
    except ValueError:
        raise HostError(f"unexpected API response (HTTP {res.status_code})")
    if res.status_code >= 400 or data.get("success") is False:
        raise HostError(data.get("message") or data.get("value") or f"HTTP {res.status_code}")
    files = data.get("files", []) if is_list else [data]
    if not files:
        raise HostError("list is empty")
    out = []
    for f in files:
        # Popular files get hotlink protection ("availability" set): the download then
        # needs a captcha in a browser, which we can't do.
        if f.get("availability") or f.get("can_download") is False:
            raise HostError(f.get("availability_message") or f.get("availability")
                            or "download not allowed")
        out.append({"name": f["name"], "size": f.get("size"),
                    "url": f"{api}/file/{f['id']}?download", "auth": auth})
    return out


# --- Terabox --------------------------------------------------------------------

JSTOKEN_RE = re.compile(r'fn%28%22([0-9A-Fa-f]+)%22%29|fn\("([0-9A-Fa-f]+)"\)')


def _terabox_cookies(session):
    # Domain-less cookies are sent to every host, which matters because Terabox bounces
    # between 1024terabox.com, 1024tera.com and its download CDN.
    for part in TERABOX_COOKIE.split(";"):
        name, sep, value = part.strip().partition("=")
        if not sep:
            name, value = "ndus", name
        if name and value:
            session.cookies.set(name.strip(), value.strip())


def terabox_files(session, url):
    if not TERABOX_COOKIE:
        raise HostError("needs TERABOX_COOKIE (the ndus cookie of a logged-in account)")
    _terabox_cookies(session)
    page = session.get(url, timeout=20)  # /s/1<id> -> /sharing/link?surl=<id>
    page.raise_for_status()
    surl = parse_qs(urlparse(page.url).query).get("surl", [None])[0]
    if not surl:
        m = re.search(r"/s/1([\w-]+)", url)
        surl = m and m.group(1)
    m = JSTOKEN_RE.search(page.text)
    if not surl or not m:
        raise HostError("share page layout changed (no share id / jsToken)")
    parsed = urlparse(page.url)
    api = f"{parsed.scheme}://{parsed.netloc}/share/list"
    base = {"app_id": "250528", "web": "1", "channel": "dubox", "clienttype": "0",
            "jsToken": m.group(1) or m.group(2), "shorturl": surl,
            "page": "1", "num": "1000", "by": "name", "order": "asc"}

    def listing(extra, depth=0):
        data = session.get(api, params={**base, **extra}, timeout=20).json()
        if data.get("errno"):
            raise HostError(f"share/list failed (errno {data.get('errno')})")
        files = []
        for e in data.get("list", []):
            if str(e.get("isdir")) == "1":
                if depth < 3:
                    files += listing({"dir": e["path"]}, depth + 1)
            else:
                files.append(e)
        return files

    out = []
    for e in listing({"root": "1"}):
        if not e.get("dlink"):
            raise HostError("no download link returned; TERABOX_COOKIE may have expired")
        out.append({"name": e["server_filename"], "size": int(e.get("size") or 0) or None,
                    "url": e["dlink"], "auth": None})
    if not out:
        raise HostError("share is empty")
    return out


# Tried in this order for each book get-comics couldn't download.
RESOLVERS = {"pixeldrain": pixeldrain_files, "terabox": terabox_files}


def usable(key):
    """Can this app download from the host at all (get-comics or a resolver here)?"""
    if key == "terabox":
        return bool(TERABOX_COOKIE)
    return key in GETCOMICS_HOSTS or key in RESOLVERS


# --- download + post-processing ---------------------------------------------------

def _scratch_name(dest_dir, name):
    base = os.path.basename(name.replace("\\", "/")).strip() or "download"
    stem, ext = os.path.splitext(base)
    path, n = os.path.join(dest_dir, base), 2
    while os.path.exists(path):
        path = os.path.join(dest_dir, f"{stem} ({n}){ext}")
        n += 1
    return path


def download(session, remote, dest_dir, deadline):
    path = _scratch_name(dest_dir, remote["name"])
    part = path + ".part"
    try:
        with session.get(remote["url"], auth=remote.get("auth"), stream=True,
                         timeout=(20, 120)) as res:
            if res.status_code >= 400:
                raise HostError(f"HTTP {res.status_code}")
            if "text/html" in res.headers.get("Content-Type", ""):
                raise HostError("got a web page instead of the file (captcha or rate limit?)")
            with open(part, "wb") as f:
                for chunk in res.iter_content(1 << 20):
                    if time.time() > deadline:
                        raise HostError("timed out")
                    f.write(chunk)
        got = os.path.getsize(part)
        if remote.get("size") and got != remote["size"]:
            raise HostError(f"incomplete download ({got} of {remote['size']} bytes)")
        os.replace(part, path)
    except requests.RequestException as e:
        raise HostError(e.__class__.__name__)
    finally:
        if os.path.exists(part):
            os.remove(part)
    return path


def _unpack_zip(path, dest_dir):
    """A .zip pack holding comic files is unpacked (flat); one holding just images is
    really a comic archive and becomes .cbz."""
    with zipfile.ZipFile(path) as z:
        members = [i for i in z.infolist() if not i.is_dir()
                   and os.path.splitext(i.filename)[1].lower() in comics.COMIC_EXTS]
        if not members:
            target = os.path.splitext(path)[0] + ".cbz"
            os.replace(path, target)
            return [target]
        out = []
        for info in members:
            target = _scratch_name(dest_dir, info.filename)
            with z.open(info) as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst)
            out.append(target)
    os.remove(path)
    return out


def _cbr_to_cbz(path):
    """Repack a RAR .cbr as .cbz with bsdtar (what get-comics -z does with unrar).
    Leaves the .cbr alone if bsdtar is missing or can't read it."""
    with open(path, "rb") as f:
        if f.read(4) != b"Rar!" or not shutil.which("bsdtar"):
            return path
    tmp = os.path.join(os.path.dirname(path), f".temp-{uuid.uuid4().hex[:8]}")
    target = os.path.splitext(path)[0] + ".cbz"
    os.makedirs(tmp)
    try:
        subprocess.run(["bsdtar", "-xf", path, "-C", tmp], check=True,
                       capture_output=True, timeout=600)
        files = sorted(os.path.join(d, f) for d, _, fs in os.walk(tmp) for f in fs)
        if not files or os.path.exists(target):
            return path
        with zipfile.ZipFile(target, "w", zipfile.ZIP_STORED) as z:
            for f in files:
                z.write(f, os.path.relpath(f, tmp))
        os.remove(path)
        return target
    except (subprocess.SubprocessError, OSError, zipfile.BadZipFile):
        if os.path.exists(target):
            os.remove(target)
        return path
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def finish(path, dest_dir):
    paths = [path]
    if path.lower().endswith(".zip"):
        paths = _unpack_zip(path, dest_dir)
    return [_cbr_to_cbz(p) if p.lower().endswith(".cbr") else p for p in paths]


def download_group(session, group, dest_dir, deadline, progress):
    """Fetch one book from the first host that works. Returns the saved paths or raises
    HostError explaining why every host failed."""
    errors = []
    for key, resolver in RESOLVERS.items():
        link = group["links"].get(key)
        if not link:
            continue
        label = LABELS[key]
        saved = []
        try:
            remotes = resolver(session, resolve_redirect(session, link))
            for remote in remotes:
                progress(f"Downloading from {label}: {remote['name']}")
                saved.append(download(session, remote, dest_dir, deadline))
            out = []
            for p in saved:
                progress(f"Unpacking {os.path.basename(p)}")
                out += finish(p, dest_dir)
            return out
        except (HostError, requests.RequestException, zipfile.BadZipFile) as e:
            # Don't leave half of a multi-file share behind for the next host to duplicate.
            for p in saved:
                if os.path.exists(p):
                    os.remove(p)
            errors.append(f"{label}: {e}")
    others = [LABELS[k] for k in group["links"] if k not in RESOLVERS and k not in GETCOMICS_HOSTS]
    if others:
        errors.append(f"{', '.join(others)}: can't be downloaded automatically")
    raise HostError("; ".join(errors) or "no usable download links")
