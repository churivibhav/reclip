# --- get-comics (csandman/get-comics) build stage -----------------------------
# npm's get-comics@1.2.0 (Dec 2023) no longer matches getcomics.org markup; the
# fixes (DOWNLOAD NOW rename, puppeteer page loading) only exist on GitHub main.
FROM node:22-slim AS get-comics
ARG GET_COMICS_REF=34f365f
ENV PUPPETEER_SKIP_DOWNLOAD=1
RUN apt-get update && \
    apt-get install -y --no-install-recommends git ca-certificates && \
    rm -rf /var/lib/apt/lists/*
WORKDIR /opt
RUN git clone https://github.com/csandman/get-comics.git && \
    cd get-comics && git checkout "$GET_COMICS_REF"
WORKDIR /opt/get-comics
# Chromium can't use its sandbox as a non-root container user, and /dev/shm is tiny.
RUN sed -i 's/puppeteer.launch()/puppeteer.launch({ args: ["--no-sandbox", "--disable-dev-shm-usage"] })/' \
        src/utils/load-page.ts && \
    grep -q -- "--no-sandbox" src/utils/load-page.ts
RUN npm ci --ignore-scripts && npm run build && npm prune --omit=dev --ignore-scripts

# --- app ----------------------------------------------------------------------
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

# chromium: headless browser get-comics uses (via puppeteer) to load GetComics pages.
# libarchive-tools (bsdtar): reads .cbr/.cb7 covers for folder art; dejavu: card font.
RUN apt-get update && \
    apt-get install -y --no-install-recommends ffmpeg chromium libarchive-tools fonts-dejavu-core && \
    rm -rf /var/lib/apt/lists/*

# JS runtime yt-dlp needs for full YouTube support (used with yt-dlp-ejs from yt-dlp[default]).
COPY --from=denoland/deno:bin /deno /usr/local/bin/deno

# Node + the built get-comics CLI.
COPY --from=get-comics /usr/local/bin/node /usr/local/bin/node
COPY --from=get-comics /opt/get-comics /opt/get-comics
RUN ln -s /opt/get-comics/bin/get-comics.js /usr/local/bin/get-comics && \
    chmod +x /opt/get-comics/bin/get-comics.js
ENV PUPPETEER_EXECUTABLE_PATH=/usr/bin/chromium \
    PUPPETEER_SKIP_DOWNLOAD=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt gunicorn

COPY . .

RUN useradd -m -u 1000 reclip && \
    mkdir -p /app/downloads /app/library /app/comics && \
    chown -R reclip:reclip /app && \
    mkdir -p /home/reclip/.cache && \
    chown -R reclip:reclip /home/reclip/.cache
USER reclip

# Put the reclip user's --user installs first so startup yt-dlp updates take effect.
ENV PATH=/home/reclip/.local/bin:$PATH

EXPOSE 8899

ENTRYPOINT ["sh", "/app/docker-entrypoint.sh"]
CMD ["gunicorn", "-b", "0.0.0.0:8899", "-w", "1", "--threads", "4", "--timeout", "600", "--access-logfile", "-", "app:app"]
