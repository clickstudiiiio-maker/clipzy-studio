# Clipzy Studio — Real Cliphi-style working website

Chrome mein chalne wali asli (non-simulated) long-video-to-short-clips app.

## Chalana
```sh
cd clipzy-studio
PORT=8787 python3 server.py
# browser: http://localhost:8787
```

## Permanent free public site (LIVE)
**https://clipzy-studio-bxp9.onrender.com** · GitHub: https://github.com/clickstudiiiio-maker/clipzy-studio

Deploy / rebuild: dekho `DEPLOY.md`
```sh
GITHUB_TOKEN=ghp_... RENDER_API_KEY=rnd_... python3 deploy.py
```

> YouTube note: Google shared cloud IPs (Render free) par kabhi-kabhi bot-check lagata hai. UI mein **🔑 YouTube cookies (optional)** se apna `cookies.txt` daal sakte ho, ya video upload karo. Direct URL + upload + Whisper + render sab 100% kaam karte hain.

Is device par active temporary tunnel:
`https://devwe-2409-40e3-406b-1636-50f8-8cff-fe6f-14c4.run.pinggy-free.link`

Tunnel dobara shuru karne ke liye:
```sh
ssh -T -p 443 -R0:127.0.0.1:8787 -o StrictHostKeyChecking=no a.pinggy.io < /dev/null
```

## Asli pipeline
1. **Fetch** — `yt-dlp --js-runtimes node` se YouTube/Twitch/Kick/etc. ya direct URL; ya local video upload.
2. **Moment detection** — `ffmpeg` se 16 kHz PCM audio energy + low-res frame motion; top non-overlapping windows ko viral score + tag ke saath rank karta hai; har moment ka real thumbnail + speaker-focus position.
3. **Auto captions** — on-device `sherpa-onnx` Whisper tiny (int8, `models/whisper-tiny/`) se timed words; SRT/WebVTT paste/upload bhi supported.
4. **Render** — `ffmpeg` + `libass` se real H.264/AAC MP4 (540×960 / 720×720 / 960×540): smart crop, blurred background, animated word captions (12 styles), hook, speed, music mix, optional PNG logo.
5. **Music** — 6 procedural royalty-free WAV tracks (`music.py`), browser preview + volume mix.

## Dependencies (is device par pehle se installed)
`python3`, `ffmpeg` (libass, libx264), `ffprobe`, `yt-dlp`, `node` (yt-dlp JS challenge solver), `sherpa-onnx==1.13.8`.

Data/projects: `$TMPDIR/clipzy-studio-data` (override with `CLIPZY_DATA`).
Whisper language force karne ke liye: `CLIPZY_WHISPER_LANG=hi` (default auto-detect).
