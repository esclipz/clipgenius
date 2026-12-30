FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 HF_HOME=/models FASTEMBED_CACHE_PATH=/models/fastembed
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg fonts-dejavu-core libgomp1 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend backend
COPY public public
RUN mkdir -p /models /tmp/clipgenius-jobs && useradd -m app && chown -R app:app /models /tmp/clipgenius-jobs /app
USER app
EXPOSE 8000
CMD ["sh","-c","uvicorn backend.app:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1 --no-access-log"]
