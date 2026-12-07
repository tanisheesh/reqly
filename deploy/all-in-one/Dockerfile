# Reqly all-in-one: the collector serving the dashboard on one port.
# Build from the repository root:
#   docker build -f deploy/all-in-one/Dockerfile -t reqly .

FROM node:26-alpine AS dashboard
WORKDIR /app
# Node 25+ no longer ships corepack: install it, then it runs the pnpm in package.json
RUN npm install -g corepack@0.37.0 && corepack enable
COPY dashboard/package.json dashboard/pnpm-lock.yaml* dashboard/pnpm-workspace.yaml* ./
RUN pnpm install --frozen-lockfile
COPY dashboard/ ./
# The collector writes /config.js at run time (this origin, and the read key
# when the dashboard is public), so nothing is baked into the bundle.
ENV VITE_COLLECTOR_URL="" VITE_READ_KEY=""
RUN pnpm run build

FROM python:3.14-slim
WORKDIR /srv

# Debian's security fixes reach the archive before the next python image.
RUN apt-get update && apt-get upgrade -y && rm -rf /var/lib/apt/lists/*

COPY collector/requirements.txt ./
RUN pip install --no-cache-dir --require-hashes -r requirements.txt

COPY collector/pyproject.toml ./
COPY collector/app ./app
COPY collector/migrations ./migrations
# pip (and the libraries it vendors) isn't needed at run time.
RUN pip install --no-cache-dir --no-deps . && pip uninstall -y pip \n    && useradd --system --uid 1000 --no-create-home reqly

COPY --from=dashboard /app/dist ./dashboard
ENV DASHBOARD_DIR=/srv/dashboard

# Not root: uid 1000 matches the Helm chart's runAsUser.
USER 1000

# 8000: HTTP (API, OTLP/HTTP, MCP, dashboard). 4317: OTLP/gRPC.
ENV OTLP_GRPC_PORT=4317
EXPOSE 8000 4317

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
