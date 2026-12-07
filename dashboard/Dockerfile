FROM node:26-alpine AS build
WORKDIR /app
# Node 25+ no longer ships corepack: install it, then it runs the pnpm in package.json
RUN npm install -g corepack@0.37.0 && corepack enable
COPY package.json pnpm-lock.yaml* pnpm-workspace.yaml* ./
RUN pnpm install --frozen-lockfile
COPY . .
# Build-time defaults. A published image is configured at run time instead,
# with REQLY_COLLECTOR_URL / REQLY_READ_KEY (see docker/entrypoint.mjs).
ARG VITE_COLLECTOR_URL=http://localhost:8000
ARG VITE_READ_KEY=demo-read-key
ENV VITE_COLLECTOR_URL=$VITE_COLLECTOR_URL
ENV VITE_READ_KEY=$VITE_READ_KEY
RUN pnpm run build

FROM node:26-alpine
WORKDIR /app
RUN npm install -g serve@14.2.8
# The collector the bundle was built for, allowed by the CSP when REQLY_COLLECTOR_URL is unset.
ARG VITE_COLLECTOR_URL=http://localhost:8000
ENV REQLY_BUILD_COLLECTOR_URL=$VITE_COLLECTOR_URL
COPY --from=build /app/dist ./dist
COPY docker/entrypoint.mjs docker/serve-config.mjs ./
# The entrypoint writes config.js and serve.json under /tmp, so /app can be
# read-only (readOnlyRootFilesystem in the Helm chart, /tmp an emptyDir).
USER node
EXPOSE 5173
CMD ["node", "entrypoint.mjs"]
