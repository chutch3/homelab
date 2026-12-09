FROM python:3.12-slim-bookworm AS base

COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

# Match pg_dump's major version to the source database.
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates gnupg \
    && install -d /usr/share/postgresql-common/pgdg \
    && curl -o /usr/share/postgresql-common/pgdg/apt.postgresql.org.asc https://www.postgresql.org/media/keys/ACCC4CF8.asc \
    && echo "deb [signed-by=/usr/share/postgresql-common/pgdg/apt.postgresql.org.asc] http://apt.postgresql.org/pub/repos/apt bookworm-pgdg main" > /etc/apt/sources.list.d/pgdg.list \
    && apt-get update && apt-get install -y --no-install-recommends postgresql-client-14 postgresql-client-15 postgresql-client-16 \
    && apt-get install -y --no-install-recommends mariadb-client \
    && curl -fsSL -o /tmp/mydumper.deb "https://github.com/mydumper/mydumper/releases/download/v1.0.3-1/mydumper_1.0.3-1.bookworm_amd64.deb" \
    && apt-get install -y --no-install-recommends /tmp/mydumper.deb \
    && rm -f /tmp/mydumper.deb \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY app/pyproject.toml app/uv.lock ./

FROM base AS test
RUN uv sync --no-install-project
COPY app/fiber /app/fiber
COPY app/tests /app/tests

# Keep production last: it is the default build target.
FROM base AS production
RUN uv sync --no-dev --no-install-project
COPY app/fiber /app/fiber
RUN mkdir -p /backups /state
EXPOSE 9090
CMD ["uv", "run", "python", "-m", "fiber.main"]
