# Clipzy Studio — Real Cliphi-style working website

Chrome mein chalne wali asli (non-simulated) long-video-to-short-clips app.
**Creator: Hariom Shakhya**

## Chalana
```sh
cd clipzy-studio
PORT=8787 python3 server.py
# browser: http://localhost:8787
```

## Permanent free public site (LIVE)
**https://clipzy-studio-bxp9.onrender.com** · GitHub: https://github.com/clickstudiiiio-maker/clipzy-studio

Deploy / rebuild: dekho `DEPLOY.md` · Login, credits, Razorpay aur rewarded ads setup: `AUTH_BILLING.md` · Domain + Google indexing: `GSC_SETUP.md`
```sh
GITHUB_TOKEN=ghp_... RENDER_API_KEY=rnd_... python3 deploy.py
```

> YouTube note: Google shared cloud IPs (Render free) par kabhi-kabhi bot-check lagata hai. UI mein **🔑 YouTube cookies (optional)** se apna `cookies.txt` daal sakte ho, ya video upload karo. Direct URL + upload + Whisper + render sab 100% kaam karte hain.

Tools directory (26+ platform converters + transcription/reframe/voiceover/compilation):
**https://clipzy-studio-bxp9.onrender.com/tools**

## Asli pipeline
1. **Fetch** — `yt-dlp --js-runtimes node` se YouTube/Twitch/Kick/etc. ya direct URL; ya local video upload.
2. **Moment detection** — `ffmpeg` se 16 kHz PCM audio energy + low-res frame motion; top non-overlapping windows ko viral score + tag ke saath rank karta hai; har moment ka real thumbnail + speaker-focus position.
3. **Auto captions** — on-device `sherpa-onnx` Whisper tiny (int8, `models/whisper-tiny/`) se timed words; SRT/WebVTT paste/upload bhi supported.
4. **Render** — `ffmpeg` + `libass` se real H.264/AAC MP4 (540×960 / 720×720 / 960×540): smart crop, blurred/solid/custom-image background, animated word captions (14 styles + Hormozi/MrBeast presets), TikTok/Shorts/Reels safe zones, hook, speed, music mix, optional PNG logo, reaction split-screen, Chrome mic voiceover + auto-ducking, audio-only waveform video, real thumbnail.
5. **Music** — 14 procedural royalty-free WAV tracks in 8 categories (`music.py`), browser preview + volume mix.
6. **Viral Caption Pack** — `viral.py`: Whisper words + moment score se Hinglish hook, title, description, hashtags, 3 clip angles, posting tip (har render ke saath + `/api/viral/<pid>`).
6a. **Transcript & Editing** — Whisper 70+ language selector, `.txt`/`.srt`/`.vtt` export (`/api/export/<pid>`), bookmarks, section-targeted scan, more clip ideas, batch render, Whip/Punch/Glitch compilation (`/api/compile`), Markdown + AI chat helper links.
7. **Competitor Trends** — `competitors.py`: public channel/handle/topic se top keywords, hashtags, hook patterns, ideal length aur suggestions (`/api/competitors`).
8. **Official Auto-Post** — `publish.py`: YouTube Data API v3, Instagram Graph API, TikTok v2, X v2 OAuth connectors. Public demo par locked; apni private instance par `CLIPZY_OWNER_KEY` set karke `/publish-setup` se token connect karo.

## Dependencies (is device par pehle se installed)
`python3`, `ffmpeg` (libass, libx264), `ffprobe`, `yt-dlp`, `node` (yt-dlp JS challenge solver), `sherpa-onnx==1.13.8`.

Data/projects: `$TMPDIR/clipzy-studio-data` (override with `CLIPZY_DATA`).
Auto-post enable karne ke liye: `CLIPZY_OWNER_KEY=<strong-secret>` (tokens `publish_tokens.json`, 0600).
Whisper language force karne ke liye: `CLIPZY_WHISPER_LANG=hi` (default auto-detect).
