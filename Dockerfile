FROM python:3.11-slim

RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY . /app

ENV DIRECTOR_HOST=0.0.0.0
ENV PORT=8767
EXPOSE 8767

CMD ["sh", "-c", "python3 -m backend.server --port ${PORT:-8767}"]
