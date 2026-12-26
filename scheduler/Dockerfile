# Build from the repository root: docker build -f scheduler/Dockerfile .
FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1
WORKDIR /app
RUN useradd --uid 10001 --create-home cortex \
    && mkdir /artifacts \
    && chown cortex /artifacts

COPY common /tmp/common
COPY scheduler/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt /tmp/common

COPY scheduler/src ./src
COPY scheduler/trainers ./trainers

USER cortex
EXPOSE 8005

# One worker per container keeps Prometheus counters accurate. Scale with replicas.
CMD ["uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8005"]
