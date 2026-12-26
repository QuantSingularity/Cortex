# Build from the repository root: docker build -f feature-store/Dockerfile .
FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1
WORKDIR /app
RUN useradd --uid 10001 --create-home cortex \
    && mkdir /artifacts \
    && chown cortex /artifacts

COPY common /tmp/common
COPY feature-store/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt /tmp/common

COPY feature-store/src ./src

USER cortex
EXPOSE 8001

# One worker per container keeps Prometheus counters accurate. Scale with replicas.
CMD ["uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8001"]
