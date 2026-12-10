# syntax=docker/dockerfile:1.7
FROM python:3.12-slim

ARG REQUIREMENTS=requirements.txt

RUN rm -f /etc/apt/apt.conf.d/docker-clean

RUN --mount=type=cache,target=/var/cache/apt,sharing=locked \
    --mount=type=cache,target=/var/lib/apt,sharing=locked \
    apt-get update && \
    apt-get install -y --no-install-recommends ffmpeg curl fonts-dejavu-core fonts-noto-color-emoji \
        libpangoft2-1.0-0 libharfbuzz-subset0

WORKDIR /app

RUN install -d -o 1000 -g 1000 -m 0700 /app/container-logs

COPY requirements*.txt ./
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install -r ${REQUIREMENTS}

COPY . .
