# Scavenger app image. M1: development/test target only; the runtime target arrives in M2.
FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN useradd --uid 10001 --create-home scavenger
WORKDIR /src/app

FROM base AS dev
COPY app/pyproject.toml ./
RUN mkdir scavenger && pip install -e ".[dev]" && rm -rf scavenger
COPY app/ ./
COPY schema/ /src/schema/
USER scavenger
CMD ["pytest", "-q"]
