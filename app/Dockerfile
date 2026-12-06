# Scavenger image.
#   target "runtime": the product (default)
#   target "dev":     tests and lint
FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN useradd --uid 10001 --create-home scavenger
WORKDIR /src/app

# The ARP helper: the only program with a network privilege (docs/THREAT-MODEL.md §3).
FROM base AS helper
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends gcc libc6-dev >/dev/null
COPY app/helper/arpsweep.c /tmp/arpsweep.c
RUN gcc -O2 -Wall -Wextra -Werror -D_FORTIFY_SOURCE=2 -fstack-protector-strong -fPIE -pie \
        -Wl,-z,relro,-z,now -o /tmp/arpsweep /tmp/arpsweep.c

# The web app (Svelte), built once and served by the Python app.
FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

FROM base AS deps
COPY app/pyproject.toml ./
RUN mkdir scavenger && pip install . && pip uninstall -y scavenger && rm -rf scavenger build

FROM deps AS dev
RUN mkdir scavenger && pip install -e ".[dev]" && rm -rf scavenger
COPY app/ ./
COPY schema/ /src/schema/
COPY CHANGELOG.md /src/CHANGELOG.md
USER scavenger
CMD ["pytest", "-q"]

FROM deps AS runtime
COPY --from=helper /tmp/arpsweep /usr/local/libexec/scavenger/arpsweep
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends libcap2-bin >/dev/null \
 && chown root:root /usr/local/libexec/scavenger/arpsweep && chmod 0755 /usr/local/libexec/scavenger/arpsweep \
 && setcap cap_net_raw+ep /usr/local/libexec/scavenger/arpsweep \
 && apt-get purge -y -qq libcap2-bin >/dev/null && apt-get autoremove -y -qq >/dev/null \
 && rm -rf /var/lib/apt/lists/* \
 && find / -xdev -type f -perm /6000 -exec chmod a-s {} + \
 && test -z "$(find / -xdev -type f -perm /6000)"
COPY app/ ./
COPY --from=web /web/dist ./scavenger/web
RUN pip install --no-deps . && rm -rf build && mkdir -p /data && chown scavenger:scavenger /data
USER scavenger
VOLUME ["/data"]
EXPOSE 8088
HEALTHCHECK --interval=60s --timeout=5s --start-period=30s --retries=3 \
  CMD python -c "import os,urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"SCAVENGER_PORT\",\"8088\")}/healthz', timeout=3)"
CMD ["python", "-m", "scavenger"]
