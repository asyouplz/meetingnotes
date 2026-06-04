FROM python:3.11-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        bash \
        ca-certificates \
        tzdata \
        util-linux \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

CMD ["python3", "/app/scripts/scheduler.py"]
