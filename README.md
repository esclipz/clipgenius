# ClipGenius v2 — private beta

This upgrades the original minimal white/purple dashboard. Vercel remains the static frontend and a separate Python worker performs real media processing.

## Features
- Upload an authorized local video file, including an original Twitch/YouTube recording or creator-provided file.
- CPU speech recognition via faster-whisper (Whisper base).
- AI-assisted highlight ranking via FastEmbed BAAI/bge-small-en-v1.5, multiple highlight/filler descriptions, reaction phrases, speech density, phrase boundaries, and recording-relative audio dynamics. No overlapping clips in a single job. If semantic inference is unavailable, speech/audio cues can still rank moments; for speechless videos, audio energy ranks events and quiet or flat audio uses spaced samples. Best suited to English speech. Audio energy is not recognition of laughter or gameplay, and no score predicts virality.
- Target lengths 15/30/45/60 seconds, 1–10 clips (fewer if the source is short).
- Fit or center crop to 720×1280 (9:16), H.264/AAC MP4.
- Optional timed burned-in captions and downloadable SRT when speech is detected.
- Processing status, preview, download and deletion.
- Private beta access key for processing and downloads.

## Local test (no hosting fees)
Use Python 3.11/3.12 plus FFmpeg (libx264, libass, DejaVu Sans font), or Docker Desktop. The first AI job downloads the model weights from their repositories; internet access is needed. No paid AI API key is required. CPU processing may take several minutes.

Docker commands, from the extracted project folder:

    docker build -t clipgenius-v2 .
    docker run --rm -p 127.0.0.1:8000:8000 -e CLIPGENIUS_TOKEN=REPLACE_WITH_YOUR_OWN_LONG_RANDOM_KEY clipgenius-v2

Alternatively, install Python requirements in a virtual environment:

    python -m venv .venv
    python -m pip install -r requirements.txt

Activate the environment first (Windows PowerShell: .venv/Scripts/Activate.ps1; macOS/Linux: source .venv/bin/activate). Set CLIPGENIUS_TOKEN in your shell (PowerShell: $env:CLIPGENIUS_TOKEN="YOUR_LONG_RANDOM_KEY"; macOS/Linux: export CLIPGENIUS_TOKEN="YOUR_LONG_RANDOM_KEY"), then start:

    python -m uvicorn backend.app:app --host 127.0.0.1 --port 8000

Use Docker on Windows to avoid FFmpeg subtitle filter path-escaping differences. Ensure FFmpeg/ffprobe are on PATH if using Python directly.

Open http://localhost:8000, select Settings, connect to http://localhost:8000 with your access key, and upload a short authorized recording. Do not share the key.

## Deploy to the existing GitHub/Vercel project
Do not change Domain.com DNS. The domain can remain connected to Vercel.

1. Back up the current repository. In GitHub Desktop, clone esclipz/clipgenius, create a new branch called clipgenius-v2, and copy the extracted project contents into the clone (not the containing folder). Review changes, commit and push the branch. Vercel can create a preview deployment.
2. Deploy the worker separately to a Docker-capable service using the Dockerfile. Configure one instance and one process. Render is one possible provider. Do not purchase a plan until you have tested locally and approved the cost.
3. Set CLIPGENIUS_TOKEN to a private random key in the worker environment. Set ALLOWED_ORIGINS to the exact Vercel preview origin and production origins https://esclips.net,https://www.esclips.net, comma-separated, no wildcard or paths.
4. Open the preview, use Settings to connect to the worker HTTPS URL and key, then test upload, inference, render, preview, download and deletion. Check logs and model memory/CPU consumption.
5. Only after the preview works, merge your branch into the production branch configured by Vercel and verify https://esclips.net. No DNS changes are needed.

### Worker settings
- CLIPGENIUS_TOKEN: required random private key; set as server environment secret.
- ALLOWED_ORIGINS: exact comma-separated frontend origins; defaults to esclips.net, www.esclips.net and localhost.
- MAX_UPLOAD_MB: default 4096 (4 GiB).
- MAX_VIDEO_SECONDS: default 7200 (two hours).
- UPLOAD_TIMEOUT_SECONDS: default 1800 (30 minutes to transfer a file).
- WHISPER_MODEL: default base CPU int8.
- CLIP_DATA_DIR: default /tmp/clipgenius-jobs.
- PORT: hosting provider's port, defaults to 8000 in Docker.

## Limitations and production requirements
One active job, ten retained jobs and one shared private key. Anyone with the key can access all jobs, so do not share it publicly. Job state is in memory; restarts can lose the library. Outputs are temporary; expired jobs are removed on API cleanup after 24 hours. Download immediately. One process/instance only. Before a public launch, add individual authentication, database, durable job queue/storage, independent scheduled cleanup, quotas, isolated media sandbox, monitoring, privacy policies and abuse controls. Uploads are streamed and size-limited. No arbitrary network URL is fetched.

Authorized existing Twitch clip links are supported through the official clip download API (see setup below). Full Twitch VODs and YouTube videos require an original/officially exported or creator-provided copy with permission to republish. YouTube API developer policies restrict downloading audiovisual content without prior written approval: https://developers.google.com/youtube/terms/developer-policies/. Public links do not establish rights. Automated YouTube/TikTok posting and public registration are future milestones, requiring approved OAuth apps, consent, scopes and policy checks. This release supports manual MP4 downloads.

## Costs and credentials
Local testing requires no paid API or hosting, but uses your computer, internet and electricity. Vercel remains the frontend under your existing plan and terms. Separate hosted worker compute, disk and bandwidth may cost money. Example Render pricing: 1 CPU/2 GB $25/month, 2 CPU/4 GB $85/month (https://render.com/pricing). Neither tier is benchmarked for this app. 512 MB free instances are not recommended for both models plus FFmpeg. Check current prices before buying. Vercel Functions have execution, memory, bundle and body-size limits; upload directly to the worker: https://vercel.com/docs/functions/limitations.

## Verification
Run python -m unittest discover -s tests -v (httpx needed for FastAPI TestClient) and node --check public/app.js. Tests verify authenticated API lifecycle with mocked worker, highlight scoring with fixture model, and actual FFmpeg render with synthetic video and fixture transcript (H.264 720×1280, AAC, captions). AI weights were unavailable in the development workspace, so actual inference/model download, remote hosting and production deployment remain unverified. The fixture transcript is not evidence of working speech recognition.

## Authorized Twitch and YouTube URL workflow

The Twitch tab now supports an existing clip link through the official Helix Get Clips Download endpoint. It requires a Twitch account that owns the clip's channel or is an authorized channel editor. A valid public link does not mean it can be downloaded or republished. Full Twitch VOD links and YouTube watch/Shorts links are source references: upload an officially exported file or creator-provided copy. YouTube Studio can download the channel owner's videos; the YouTube API does not provide a general media download feature. ClipGenius never scrapes media from a public YouTube link.

### Configure Twitch local testing
1. Log into https://dev.twitch.tv/console/apps and register a Twitch application. Twitch requires a verified account and two-factor authentication. Give it a unique name, select the closest application category, and choose a confidential client (server-side secret).
2. Register exactly http://localhost:8001/api/twitch/callback as the OAuth redirect URL.
3. Copy the Client ID and generate a Client Secret. Keep the secret private. In the extracted project's folder create a file named .env from .env.example and replace the placeholder values. Never commit .env or share the secret or access tokens in screenshots or messages.
4. Download any existing clips before stopping the old container (the beta library is temporary). Build the new Docker image, then start it:

    docker build -t clipgenius-v2 .
    docker run --rm --name clipgenius-beta -p 127.0.0.1:8001:8000 --env-file .env clipgenius-v2

5. Open http://localhost:8001, connect the processing server in Settings using your private CLIPGENIUS_TOKEN, select My own channel or Authorized channel editor, click Connect Twitch, then Continue to Twitch authorization. Log in/authorize only on Twitch. When the callback confirms the account connection, return to ClipGenius.
6. Create clips > Twitch > Import an authorized Twitch clip link. Paste the clip URL, select processing options, confirm your rights to edit and republish all included material, and click Generate clips.
7. For a Twitch VOD, use Creator Dashboard > Video Producer to download your own video and select Upload an exported VOD or clip file. For YouTube, open YouTube Studio > Content > menu > Download, or use an authorized original copy; paste the source link and upload the file.

Tokens are scoped, validated before import, held in server memory only, and must be reauthorized after expiration or restart. Disconnect clears the local token. The user may revoke app access in Twitch's connections settings. Only Twitch's official returned clip CDN URLs are accepted; redirects and arbitrary URL downloads are blocked. The source link is stored as a canonical reference, not proof of ownership. The default processing limits are 4 GiB and two hours, configurable through worker settings. These are private-beta integrations, not a public multi-user account system. Do not expose the shared beta key or Twitch secrets publicly.

Official documentation:
- https://dev.twitch.tv/docs/authentication/register-app
- https://dev.twitch.tv/docs/api/reference/clips
- https://help.twitch.tv/s/article/video-on-demand
- https://support.google.com/youtube/answer/56100
- https://developers.google.com/youtube/terms/developer-policies/

The provider flow was tested with simulated Twitch responses, including token validation, denied access, restricted CDN addresses, redirect blocking, size limits and the job lifecycle. Live OAuth and real Twitch clip downloads need a configured app and authorized Twitch account for verification.


## Longer recordings (local beta)

The default maximum is now 4 GiB per file and two hours of video. Up to ten non-overlapping clips can be requested per job (the engine may return fewer). Uploads stream to disk, report browser upload progress, enforce configured limits, and reserve 512 MiB of space for processing. Speech recognition uses three-minute PCM sections with two seconds of context at each boundary and absolute timestamps. The ranking shortlists candidates across time buckets to keep late-stream moments in consideration. Processing is still CPU-based; a two-hour recording can take substantial time. Keep the computer awake, and have ample free disk space for the original file, extracted audio, model weights, and clips. The app still retains jobs temporarily and supports one active job.

The default size and time limits can be reduced in the private server environment file. No direct full-VOD or public YouTube download is enabled. Regression tests cover synthetic chunk boundaries and a two-hour transcript, the size/disk checks, and actual short FFmpeg rendering. A real two-hour/4 GiB end-to-end test was not run in development; begin with a 30–60 minute authorized file and monitor local memory and disk.
