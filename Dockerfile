FROM python:3.12-slim

# Optional yt-dlp + ffmpeg gives stronger TikTok subtitle/caption fallback without API keys
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir yt-dlp

WORKDIR /app
COPY . /app

ENV HOST=0.0.0.0
ENV PORT=8000
ENV DATA_DIR=/app/data

EXPOSE 8000
VOLUME ["/app/data"]

CMD ["python3", "app.py"]
