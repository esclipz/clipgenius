# ClipGenius starter

This is the first front-end prototype for ClipGenius, a minimal creator dashboard.

## Run it
Open `index.html` in a modern browser. No build tools are needed.

## What is included
- Responsive dashboard layout
- Twitch / YouTube URL entry and basic URL validation
- Clip format and length selectors
- Viral-moment and caption toggles
- Demo recent-clips library
- Navigation and prototype feedback states

## Important: prototype vs. production
This is a front-end prototype, not a deployed production service. It does not download or process third-party videos, generate clips/captions, create accounts, store user data, or publish to YouTube/TikTok yet.

A production build still needs:
1. Authentication and database (for example, Supabase).
2. A secure backend/job queue and video storage.
3. A media pipeline (FFmpeg) plus speech-to-text and highlight scoring.
4. Rights-aware source ingestion for videos the user owns or is authorized to repurpose.
5. OAuth integrations and upload flows for YouTube and TikTok, subject to each platform's API review, scopes, and policies.
6. Hosting, secrets management, rate limits, abuse prevention, and privacy/legal pages.

Never put API secrets in browser code.
