# Build from the repository root: docker build -f serving/Dockerfile .
FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1
WORKDIR /app
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*
RUN useradd --uid 10001 --create-home cortex \
    && mkdir /artifacts \
    && chown cortex /artifacts

COPY common /tmp/common
COPY serving/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt /tmp/common

COPY serving/src ./src

USER cortex
EXPOSE 8003

# One worker per container keeps Prometheus counters accurate. Scale with replicas.
CMD ["uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8003"]
