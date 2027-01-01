---
title: "API monitoring on Kubernetes with Helm"
description: "Install Reqly on Kubernetes with its Helm chart: collector, dashboard and TimescaleDB, generated keys, ingress, sign-in and an optional external database."
---

# Kubernetes (Helm)

The chart installs the collector, the dashboard and, unless you bring your own database, TimescaleDB (`timescale/timescaledb-ha:pg18`, with the Toolkit). A release installed before chart 1.0 keeps the Postgres 16 image it runs; see [Upgrading Postgres](upgrading-postgres.md).

```bash
helm install reqly oci://ghcr.io/tanisheesh/charts/reqly --namespace reqly --create-namespace
```

The chart is published with every collector release, at the collector's version plus `.0`, because Helm only takes three numbers (chart `1.0.0` installs collector `1.0`). From a clone of the repository, use `helm install reqly deploy/helm/reqly` instead.

## Get the keys

The chart generates the ingest and read keys on first install and keeps them across upgrades:

```bash
kubectl -n reqly get secret reqly-secrets -o jsonpath='{.data.ingest-key}' | base64 -d; echo
kubectl -n reqly get secret reqly-secrets -o jsonpath='{.data.read-key}' | base64 -d; echo
```

Use the ingest key as the SDK's `api_key` or the OTLP `x-reqly-key` header. Apps inside the cluster reach the collector at `http://reqly-collector.reqly:8000`.

## Open the dashboard

Without an ingress, forward both services to your machine:

```bash
kubectl -n reqly port-forward svc/reqly-collector 8000:8000
kubectl -n reqly port-forward svc/reqly-dashboard 5173:5173
```

Then open [localhost:5173](http://localhost:5173). The dashboard runs in your browser and calls the collector directly, which is why the collector needs to be reachable from the browser too.

## With an ingress

The collector and the dashboard each get a host:

```yaml
# values.yaml
ingress:
  enabled: true
  className: nginx
  collector:
    host: reqly-collector.example.com
  dashboard:
    host: reqly.example.com
  tls:
    - secretName: reqly-tls
      hosts: [reqly.example.com, reqly-collector.example.com]

collector:
  config:
    CORS_ORIGINS: https://reqly.example.com
    DASHBOARD_URL: https://reqly.example.com
```

```bash
helm upgrade --install reqly oci://ghcr.io/tanisheesh/charts/reqly -n reqly -f values.yaml
```

The dashboard is pointed at `https://reqly-collector.example.com` automatically. Set `dashboard.collectorUrl` to override it.

## Sign-in, AI and alerts

```yaml
collector:
  config:
    PUBLIC_DASHBOARD: "false"
secrets:
  adminPassword: "at-least-12-characters"   # first admin, user "admin"
  groqApiKey: "gsk_..."                     # weekly AI report and Ask Reqly
  # or llmApiKey, with LLM_BASE_URL / LLM_MODEL under collector.config
  slackWebhookUrl: "https://hooks.slack.com/services/..."
  # also: discordWebhookUrl, teamsWebhookUrl, webhookUrl, pagerdutyRoutingKey,
  # opsgenieApiKey, smtpPassword, resendApiKey (email: ALERT_EMAIL_TO / ALERT_EMAIL_FROM /
  # SMTP_HOST under collector.config)
```

Any other collector setting goes under `collector.config` (plain values) or `collector.extraEnv`. Every setting is listed in [Configuration](configuration.md).

To keep secrets out of values files, create a Secret yourself and pass `secrets.existingSecret`. It needs these keys: `ingest-key`, `read-key`, `database-url`, and optionally `postgres-password`, `groq-api-key`, `llm-api-key`, `admin-password`, `slack-webhook-url`, `discord-webhook-url`, `webhook-url`, `teams-webhook-url`, `pagerduty-routing-key`, `opsgenie-api-key`, `smtp-password` and `resend-api-key`.

## External database

```yaml
timescaledb:
  enabled: false
externalDatabaseUrl: postgresql://reqly:...@db.example.com:5432/reqly?sslmode=require
```

The database must be TimescaleDB with the Toolkit. The collector applies its migrations on start-up.

## What the chart sets up

| Resource | Notes |
|---|---|
| Collector Deployment + Service | Always **1 replica** with the `Recreate` strategy: rate limits, the Ask Reqly budget and caches are per process. (Scheduled checks are claimed in the database, so even two replicas run each once.) Liveness and startup probes on `/v1/health` (the startup probe allows a few minutes for migrations), readiness on `/v1/ready`, so a collector that loses its database leaves the Service without restarting. With the bundled database, an init container waits until it accepts connections |
| Dashboard Deployment + Service | Static; scale with `dashboard.replicas` |
| TimescaleDB StatefulSet + Service | One instance with a `10Gi` PersistentVolumeClaim (`timescaledb.persistence`) |
| Secret | Keys, the database URL and optional secrets. Generated values survive `helm upgrade` |
| Ingress | Optional, one host per component |

Pods run as a non-root user (uid 1000) with the `RuntimeDefault` seccomp profile. Every container has a read-only root filesystem, no Linux capabilities and no privilege escalation; the paths they write (`/tmp`, and Postgres' socket directory) are `emptyDir` volumes. Pods restart when the chart's config or secret changes.

## Values

| Value | Default | Notes |
|---|---|---|
| `collector.image.tag` / `dashboard.image.tag` | the chart's `appVersion` | |
| `collector.config` | public dashboard, alerts on | Environment for the collector |
| `collector.resources` | 100m CPU, 256–512 Mi | |
| `dashboard.enabled` | `true` | |
| `dashboard.collectorUrl` | from the ingress, else `http://localhost:8000` | The URL the browser calls |
| `timescaledb.enabled` | `true` | `false` with `externalDatabaseUrl` |
| `collector.otlpGrpc.enabled` / `collector.otlpGrpc.port` | `true` / `4317` | The [OTLP/gRPC](../instrument/opentelemetry.md#otlpgrpc) receiver and its Service port. Plaintext gRPC: expose it beyond the cluster only through an ingress or load balancer that terminates TLS |
| `timescaledb.image.tag` | empty | Empty: the image a release already runs, else `timescaledb.image.defaultTag` (`pg18`). Set it only to move Postgres versions |
| `timescaledb.persistence.size` | `10Gi` | Raw events are kept 14 days, aggregates 90–180 |
| `timescaledb.shmSize` | `512Mi` | Postgres' shared memory (`/dev/shm`, in RAM, within the memory limit). A pod's default 64 MB runs out under heavy ingest |
| `secrets.*` | generated / empty | `ingestKey`, `readKey` (generated when empty) and the optional ones above |
| `collector.extraEnv` | `[]` | More environment entries, e.g. from your own Secrets |
| `*.nodeSelector` / `*.tolerations` / `*.affinity`, `imagePullSecrets`, `*.image.pullPolicy` | empty / `IfNotPresent` | The usual scheduling and image settings, per component |
| `ingress.*` | disabled | |

The full list with comments is in [`values.yaml`](https://github.com/tanisheesh/reqly/blob/main/deploy/helm/reqly/values.yaml).

## Upgrade and uninstall

```bash
helm upgrade reqly oci://ghcr.io/tanisheesh/charts/reqly -n reqly --reuse-values
helm uninstall reqly -n reqly   # the database PVC is kept; delete it to drop the data
```
