# ClipGenius — YouTube approval preparation (not submitted)

Prepared December 30, 2026. This is a request for guidance and express permission, not a claim of approval. Do not submit an audit/extension request under an inaccurate reason.

## Project facts

- Application: ClipGenius, independent developer (confirm legal/business status with operator).
- Website: https://esclips.net (public demo; private beta processes locally).
- Contact: sotoedgar137@gmail.com.
- Google Cloud project ID: clipgenius-519401.
- Google Cloud project number: 362053248728.
- YouTube Data API v3 enabled; OAuth branding configured. No YouTube token collection, API video ingestion or publishing is implemented.
- Privacy: https://esclips.net/privacy.html
- Terms: https://esclips.net/terms.html
- Existing features: authorized local file upload, eligible Twitch clip import through official API, CPU transcription, highlight ranking, burned-in captions, 9:16 MP4 export, manual review/download. Private beta single user; no paid service or public user accounts.
- Proposed audience: creators and their authorized editors. Proposed business model: still under development; current private beta is free, potential future paid plans not launched.

## Written request to YouTube API Services

Subject: Request for written approval and supported media access — ClipGenius

Hello YouTube API Services team,

I am developing ClipGenius (https://esclips.net), a video-editing tool that helps creators and their authorized editors turn long videos into shorter vertical clips with captions. The current private beta processes creator-supplied recordings on a local worker; the public website is a demo. No automatic downloading from YouTube is enabled.

I would like to request guidance and, if available, express written authorization for direct import of YouTube video and audio for temporary processing, excerpt selection, editing, captioning, reframing and export under the YouTube Developer Policies, including section III.E.1 and any applicable restrictions on modification and redistribution. The intended use is content for which the user owns or has obtained the necessary rights to edit and republish.

Could you confirm whether this use case is eligible, which application or contact process is appropriate, which authorized media-access mechanism is available, and what proof of creator permission, security, consent, retention and review requirements would apply? We will not enable this feature unless the required permission and approved technical method are established. We are not requesting an increase in quota solely for this feature.

Google Cloud project: clipgenius-519401 (362053248728).
Website: https://esclips.net
Privacy policy: https://esclips.net/privacy.html
Terms: https://esclips.net/terms.html
Contact: sotoedgar137@gmail.com

Thank you for your guidance.

Edgar Soto, ClipGenius

## Application route and outstanding requirements

The [official form](https://support.google.com/youtube/contact/yt_api_form?hl=en) currently offers quota expansion/audit or requested re-audit, not a standalone media import exception. Confirm the appropriate route with YouTube before submitting. Normal OAuth verification or quota approval does not itself grant permission to import or edit video. If a form requests it, supply the correct contact details, actual API usage, and accurately disclose that media importing is proposed rather than implemented. Do not invent usage, claim a working YouTube integration, or expose the beta key or Twitch secret.

Official references:
- https://developers.google.com/youtube/terms/developer-policies/
- https://developers.google.com/youtube/terms/developer-policies-guide
- https://developers.google.com/terms/api-services-user-data-policy

## Current technical architecture

```mermaid
flowchart LR
  A["Public site | Vercel static demo"]:::existing
  B["Local browser | private beta"]:::existing
  C["User-owned or authorized video file"]:::existing
  D["Authenticated processing worker | localhost Docker"]:::existing
  E["Temporary local storage"]:::existing
  F["Whisper speech recognition | local model"]:::existing
  G["Highlight ranking | semantic and audio cues"]:::existing
  H["FFmpeg | vertical clips and captions"]:::existing
  I["Review and MP4 download"]:::existing
  T["Twitch OAuth + official eligible clip download"]:::existing
  Y["YouTube URL | reference only"]:::existing
  A -. "separate prototype" .-> B
  C --> B --> D
  T --> D
  Y --> B
  D --> E --> F --> G --> H --> I
  I --> J["Manual publishing by user with rights"]
  classDef existing fill:#f1efff,stroke:#6657e8,color:#17191f;
```

## Proposed user flow — not enabled

```mermaid
flowchart TD
  A["User pastes YouTube URL"] --> B["Confirm source ownership or creator edit/publish permission"]
  B --> C{"Approved YouTube media access established?"}
  C -- No --> D["Require authorized original/source file"]
  C -- Yes --> E["Use only the media access method expressly approved by YouTube"]
  E --> F["Temporary processing and clip generation"]
  D --> F
  F --> G["Review clips, edit/caption and download"]
  G --> H["Delete temporary source and output under actual retention controls"]
```

The future import mechanism is intentionally unspecified pending YouTube guidance. Before a public launch, implement individual authentication, reliable deletion and data retention, rights workflow, approved scopes, revocation and isolation; update policies to actual practices.

## Demo video checklist (record locally using your own footage)

1. Show esclips.net public demo and policy links; clearly identify demo.
2. Open http://localhost:8001 and show the working private beta. Do not show access keys or secrets.
3. Upload a short recording you created or have express permission to use. Confirm rights.
4. Show progress, generated highlights, captioned vertical MP4 preview, download and deletion.
5. Show YouTube tab: URL is a source reference; it still requires authorized file. Explain the proposed feature is not yet enabled.
6. Save the screencast and provide it if YouTube requests materials. Avoid personal details, copyrighted music or unauthorized footage.

Application not submitted. No quota extension requested; no approval or response received.
