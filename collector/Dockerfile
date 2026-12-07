FROM python:3.14-slim

WORKDIR /srv

# Debian's security fixes reach the archive before the next python image.
RUN apt-get update && apt-get upgrade -y && rm -rf /var/lib/apt/lists/*

# Dependencies first, from the hash-pinned lock (requirements.txt), so the
# layer is cached until the lock changes and every build gets the same
# packages; then the collector itself, without re-resolving.
COPY requirements.txt ./
RUN pip install --no-cache-dir --require-hashes -r requirements.txt

COPY pyproject.toml ./
COPY app ./app
COPY migrations ./migrations

# pip (and the libraries it vendors) isn't needed at run time.
RUN pip install --no-cache-dir --no-deps . && pip uninstall -y pip \n    && useradd --system --uid 1000 --no-create-home reqly

# Not root: uid 1000 matches the Helm chart's runAsUser.
USER 1000

# 8000: HTTP (API, OTLP/HTTP, MCP, dashboard). 4317: OTLP/gRPC.
ENV OTLP_GRPC_PORT=4317
EXPOSE 8000 4317

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
