FROM python:3.12.16-slim-trixie@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b AS python-base

FROM python-base AS app-build
WORKDIR /build
COPY requirements-build.lock ./
RUN python -m pip install --no-cache-dir --require-hashes --only-binary=:all: -r requirements-build.lock
COPY pyproject.toml README.md LICENSE ./
COPY app ./app
RUN --network=none python -m pip wheel --no-index --no-deps --no-build-isolation --wheel-dir /wheel .

FROM python-base

ARG APP_UID=1000
ARG APP_GID=1000

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DATABASE_URL=sqlite:////data/anime.db \
    METADATA_ARTWORK_DIRECTORY=/data/artwork

COPY deploy/docker/debian.sources /etc/apt/sources.list.d/debian.sources
RUN apt-get -o APT::Update::Error-Mode=any update \
    && apt-get install -y --no-install-recommends ffmpeg=7:7.1.5-0+deb13u1 \
    && rm -rf /var/lib/apt/lists/*
RUN groupadd --gid "$APP_GID" animedb \
    && useradd --uid "$APP_UID" --gid "$APP_GID" --no-create-home \
       --home-dir /data --shell /usr/sbin/nologin animedb \
    && mkdir -p /data/artwork \
    && chown -R "$APP_UID:$APP_GID" /data

WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY app ./app
RUN --mount=type=bind,source=requirements-runtime.lock,target=/tmp/requirements-runtime.lock \
    python -m pip install --no-cache-dir --require-hashes --only-binary=:all: --force-reinstall \
        -r /tmp/requirements-runtime.lock
RUN --mount=type=bind,from=app-build,source=/wheel,target=/wheel --network=none \
    python -m pip install --no-index --no-deps /wheel/anime_db-*.whl \
    && python -m pip check
COPY deploy/nexus/preflight.py /usr/local/libexec/anime-db/nexus_preflight.py
COPY deploy/nexus/first_run.py /usr/local/libexec/anime-db/nexus_first_run.py

ARG APP_BUILD_SHA=""
LABEL org.opencontainers.image.revision="${APP_BUILD_SHA}"
RUN case "$APP_BUILD_SHA" in \
      "") ;; \
      *[!0-9a-f]*) exit 1 ;; \
      *) test "${#APP_BUILD_SHA}" -eq 40 && printf '%s\n' "$APP_BUILD_SHA" > /app/.build-sha ;; \
    esac

USER animedb
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
