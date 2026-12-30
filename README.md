# ReClip

A self-hosted, open-source video and audio downloader with a clean web UI. Paste links from YouTube, TikTok, Instagram, Twitter/X, and 1000+ other sites — download as MP4 or MP3.

![Python](https://img.shields.io/badge/python-3.8+-blue)
![License](https://img.shields.io/badge/license-MIT-green)

https://github.com/user-attachments/assets/419d3e50-c933-444b-8cab-a9724986ba05

![ReClip MP3 Mode](assets/preview-mp3.png)

## Features

- Download videos from 1000+ supported sites (via [yt-dlp](https://github.com/yt-dlp/yt-dlp))
- MP4 video or MP3 audio extraction
- Quality/resolution picker
- Bulk downloads — paste multiple URLs at once
- Automatic URL deduplication
- Clean, responsive UI — no frameworks, no build step
- Single Python file backend (~150 lines)

## Quick Start

```bash
brew install yt-dlp ffmpeg    # or apt install ffmpeg && pip install yt-dlp
git clone https://github.com/averygan/reclip.git
cd reclip
./reclip.sh
```

Open **http://localhost:8899**.

Or with Docker:

```bash
docker build -t reclip . && docker run -p 8899:8899 reclip
```

## Usage

1. Paste one or more video URLs into the input box
2. Choose **MP4** (video) or **MP3** (audio)
3. Click **Fetch** to load video info and thumbnails
4. Select quality/resolution if available
5. Click **Download** on individual videos, or **Download All**

## Supported Sites

Anything [yt-dlp supports](https://github.com/yt-dlp/yt-dlp/blob/master/supportedsites.md), including:

YouTube, TikTok, Instagram, Twitter/X, Reddit, Facebook, Vimeo, Twitch, Dailymotion, SoundCloud, Loom, Streamable, Pinterest, Tumblr, Threads, LinkedIn, and many more.

## Stack

- **Backend:** Python + Flask (~150 lines)
- **Frontend:** Vanilla HTML/CSS/JS (single file, no build step)
- **Download engine:** [yt-dlp](https://github.com/yt-dlp/yt-dlp) + [ffmpeg](https://ffmpeg.org/)
- **Dependencies:** 2 (Flask, yt-dlp)

## Disclaimer

This tool is intended for personal use only. Please respect copyright laws and the terms of service of the platforms you download from. The developers are not responsible for any misuse of this tool.

## License

[MIT](LICENSE)

## Fork changes (churivibhav/reclip)

Customisations for running alongside Jellyfin. Upstream base: `averygan/reclip@1d161d1`.

- **Save to server** button (per card) and **Save All to Server**: downloads go straight into `LIBRARY_DIR` (default `./library`; `/app/library` in Docker) named by video title, with `(2)`, `(3)` on collisions. The existing **Download** button still sends the file to the browser, from the scratch `downloads/` dir.
- Files are named by title instead of job ID; filenames are sanitised for Windows/NTFS.
- `deno` + `yt-dlp[default]` in the image for full YouTube support.
- `DOWNLOAD_TIMEOUT` env var (seconds, default 1800) replaces the hard-coded 5 min limit.
- `.gitattributes` forces LF endings (shell scripts break with CRLF).
- **Comics** page (`/comics`): GetComics posts are downloaded with get-comics (main/mirror servers, Mega, MediaFire). Books it can't get, including posts that only have Pixeldrain / Terabox / Vikingfile buttons, are fetched by `hosts.py` instead: Pixeldrain first, then Terabox. Packs shipped as `.zip` are unpacked and RAR `.cbr` files are repacked as `.cbz` (with `bsdtar`).
  - `PIXELDRAIN_API_KEY` (optional): a Pixeldrain account API key, sent with every Pixeldrain request (may lift free-tier limits).
  - `TERABOX_COOKIE` (optional, off by default): the `ndus` cookie of a logged-in Terabox account (`ndus=...` or just the value). Terabox only gives download links to logged-in sessions; the cookie expires after a while.
  - Vikingfile is not supported (its downloads sit behind a Cloudflare Turnstile captcha). The preview card warns when a post only has hosts that can't be used.

Sync upstream: `git fetch upstream && git merge upstream/main`.
