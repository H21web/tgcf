# Deploying tgcf on Streamlit Community Cloud

## Exact deploy settings

| Setting | Value |
| --- | --- |
| Repository | `H21web/tgcf` |
| Branch | `main` |
| Main file path | `streamlit_app.py` |
| Python version | 3.12 (Advanced settings) |
| Dependencies | `requirements.txt` (auto-detected) |
| System packages | `packages.txt` — ffmpeg, mediainfo, tesseract-ocr (auto-detected) |

## Secrets (App settings → Secrets)

```toml
PASSWORD = "use-a-long-random-password"
MONGO_CON_STR = "mongodb+srv://..."
```

- `PASSWORD` is **required**. There is no default password anymore; the
  web UI stays locked until it is set.
- `MONGO_CON_STR` is strongly recommended: Streamlit Cloud's filesystem
  is ephemeral, so a local `tgcf.config.json` (login, connections,
  plugin settings) can be lost when the app sleeps/restarts. With Mongo
  the config survives. A free MongoDB Atlas cluster is enough.
- Never commit secrets, `tgcf.config.json`, or session files to GitHub.

## First run

1. Open the app, enter the password.
2. **Telegram Login**: API ID/hash + bot token (or session string). Save.
3. **Connections**: add source → destinations. Save.
4. **Plugins** (optional): turn on **mediainfo** for quality/codec/
   duration/audio/subtitle captions. Keep "Show Forwarded from" **off**
   on the Run page or captions cannot be modified.
5. **Run**: keep **Autostart** on, press **Run** once.

## About the "stops after ~2 days" problem

Streamlit Community Cloud puts apps to sleep after inactivity
(currently ~12 hours without a visitor) and kills background
processes. No code can make a sleeping Streamlit app forward messages.

What tgcf now does about it:

- **Autostart on wake**: opening the app (any page) restarts live
  forwarding automatically if autostart is on and login/connections
  are configured. No need to press Run again.
- **Auto-reconnect**: if the Telegram connection drops or the
  forwarding process crashes, it reconnects with exponential backoff
  (5s → 5min) instead of exiting.
- Config in MongoDB survives sleep, so nothing needs re-entering.

For true 24/7 forwarding with no gaps, run the same repo on an
always-on host (VPS / Docker / a home device):

```bash
pip install .
PASSWORD=... MONGO_CON_STR=... tgcf-web   # UI on :8501
# or headless, after configuring once:
MONGO_CON_STR=... tgcf --loud live
```

## MediaInfo plugin notes

- Off by default; toggle in **Plugins → MediaInfo**.
- Smart partial scanning: streams the file once and probes with
  `ffprobe` at 256KB → 1MB → max probe size (default 4 MB, adjustable),
  appending to the same temp file (never re-downloading) and stopping
  early once codec/resolution + duration + audio are known. There is
  no full-download fallback, so big files never block forwarding.
  Total timeout default 10s; on any failure the message is forwarded
  unchanged.
- Some MP4s store metadata at the end of the file, so duration/audio/
  subtitle fields may occasionally be missing from a partial probe;
  unknown fields are omitted.

## Headless worker (always-live, no Streamlit)

For bulk forwarding that must stay live 24/7, run tgcf as a background
worker on an always-on host (Voroa, Render background worker, Koyeb,
alwaysdata, VPS) instead of Streamlit. The worker needs no web UI and
exposes no port.

Start command (any of these):

```bash
tgcf --loud live
python -m tgcf --loud live
docker build -f Dockerfile.worker -t tgcf-worker . && docker run --env-file .env tgcf-worker
```

Configuration, either or both:

1. **MongoDB (recommended)**: set `MONGO_CON_STR` to the same database
   the Streamlit UI uses. Configure login/connections/plugins in the
   UI once; the worker picks them up, including on reconnect.
2. **Environment only** (no UI, no Mongo):

   ```bash
   TGCF_HEADLESS=1
   TGCF_API_ID=12345
   TGCF_API_HASH=...
   TGCF_BOT_TOKEN=...            # bot account, or:
   TGCF_SESSION_STRING=...       # user account
   TGCF_FORWARDS=[{"source": -100111, "dest": [-100222, "@channel"]}]
   TGCF_MEDIAINFO=1              # optional
   TGCF_SHOW_FORWARDED_FROM=0    # keep 0 for mediainfo/caption plugins
   ```

Notes per host type:

- **Render**: create a *Background Worker* (not a Web Service) with the
  start command above, or use `Dockerfile.worker`. Free web services
  sleep; a worker instance that stays running is what you want.
- **Voroa / Koyeb**: deploy `Dockerfile.worker` as a worker/service
  with no public port if the platform allows it; if it requires a web
  port, use the main `Dockerfile` (Streamlit UI) instead and accept
  sleep, or pick a worker-type service.
- **alwaysdata**: run `tgcf --loud live` as a supervised service/program
  with the env vars above; install `ffmpeg` for the mediainfo plugin.
- The worker handles SIGTERM gracefully (clean disconnect), reconnects
  with backoff after Telegram disconnects, and logs a heartbeat every
  10 minutes.
- `ffmpeg`/`mediainfo` are included in `Dockerfile.worker` for the
  MediaInfo plugin. Watermark/OCR extras are not in the worker image.
