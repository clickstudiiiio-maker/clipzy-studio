FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=10000 \
    HOST=0.0.0.0 \
    CLIPZY_DATA=/tmp/clipzy-studio-data \
    CLIPZY_WHISPER_THREADS=2

RUN apt-get update && apt-get install -y --no-install-recommends \
      ffmpeg ca-certificates curl bzip2 xz-utils \
    && rm -rf /var/lib/apt/lists/*

# Node 22 for yt-dlp's JS challenge solver (YouTube etc.)
RUN curl -fsSL https://nodejs.org/dist/v22.14.0/node-v22.14.0-linux-x64.tar.xz \
      | tar -xJ -C /usr/local --strip-components=1

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# On-device Whisper tiny int8 (downloaded at build, keeps git repo small)
RUN mkdir -p /app/models/whisper-tiny \
    && curl -fsSL https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-whisper-tiny.tar.bz2 \
       | tar -xj -C /tmp \
    && cp /tmp/sherpa-onnx-whisper-tiny/tiny-encoder.int8.onnx \
          /tmp/sherpa-onnx-whisper-tiny/tiny-decoder.int8.onnx \
          /tmp/sherpa-onnx-whisper-tiny/tiny-tokens.txt \
          /app/models/whisper-tiny/ \
    && rm -rf /tmp/sherpa-onnx-whisper-tiny

COPY . .
# Pre-render 14 royalty-free WAV tracks at build time so cold starts stay instant
RUN python3 -c "from pathlib import Path; import music; music.ensure_tracks(Path('/app/music_assets'))" \
    && mkdir -p "$CLIPZY_DATA" && chmod +x server.py

EXPOSE 10000
HEALTHCHECK --interval=60s --timeout=10s --start-period=90s \
  CMD curl -fsS http://127.0.0.1:$PORT/api/health || exit 1

CMD ["python3", "server.py"]
