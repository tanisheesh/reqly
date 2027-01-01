---
title: "Upgrading Postgres 16 to 18"
description: "Move a self-hosted Reqly database from Postgres 16 to 18 with a dump and restore, on Docker Compose, Helm or Render, or stay on 16 until you choose to move."
---

# Upgrading Postgres

New installs run Postgres 18 (`timescale/timescaledb-ha:pg18`) since Reqly 1.0. Installs from before
run Postgres 16, which is supported until November 2028: there is no rush, and nothing changes until you
choose to move.

A Postgres major version can't open an older one's data directory, so the move is a dump of the old
database and a restore into a new one. Plan for a few minutes without ingest: SDKs keep events in memory
and retry, but a long gap drops some.

## Keep Postgres 16

| Install | What keeps 16 |
|---|---|
| Docker Compose (all-in-one, Coolify) | `TIMESCALEDB_TAG=pg16` in `.env` |
| Helm | nothing: a release that already runs the database keeps its image. `timescaledb.image.tag` overrides it |
| Render Blueprint | nothing: `render.yaml` stays on `pg16` |

## Move to Postgres 18 (Docker Compose)

Run these next to the `docker-compose.yml` of the [all-in-one install](deploy.md); with Coolify, run the
same commands in its terminal for the database container. The service names are `timescaledb` and `reqly`.

**1. Bring Postgres 16 to the newest TimescaleDB.** The dump and the restore need the same extension
versions, and the newest `pg16` image has the same ones as `pg18`:

```bash
TIMESCALEDB_TAG=pg16 docker compose pull timescaledb
TIMESCALEDB_TAG=pg16 docker compose up -d timescaledb
docker compose exec timescaledb psql -X -U reqly -d reqly -c "ALTER EXTENSION timescaledb UPDATE;"
docker compose exec timescaledb psql -X -U reqly -d reqly -c "ALTER EXTENSION timescaledb_toolkit UPDATE;"
```

**2. Stop ingest and dump:**

```bash
docker compose stop reqly
docker compose exec -T timescaledb pg_dump -U reqly -d reqly -Fc > reqly.dump
```

`pg_dump` warns about circular foreign keys in `continuous_agg`: that's TimescaleDB's catalog, and the
restore below handles it.

**3. Start an empty Postgres 18.** Keep the old volume until the new database checks out: rename the
volume in `docker-compose.yml` (`reqly-data` → `reqly-data-pg18`, in both places), then:

```bash
TIMESCALEDB_TAG=pg18 docker compose up -d timescaledb
docker compose exec timescaledb psql -U reqly -d reqly -c "select version();"
```

Wait until that prints `PostgreSQL 18`: the first start initializes the database and restarts once.

**4. Restore:**

```bash
docker compose exec timescaledb psql -U reqly -d reqly -c "CREATE EXTENSION IF NOT EXISTS timescaledb;" -c "SELECT timescaledb_pre_restore();"
docker compose exec -T timescaledb pg_restore -U reqly -d reqly --no-owner < reqly.dump
docker compose exec timescaledb psql -U reqly -d reqly -c "SELECT timescaledb_post_restore();"
```

**5. Start Reqly on it.** Set `TIMESCALEDB_TAG=pg18` in `.env` (or remove the line: 18 is the default),
then:

```bash
docker compose up -d
docker compose exec timescaledb psql -U reqly -d reqly -c "select count(*) from request_events;"
```

The count matches the old database, and the dashboard shows the same history. Once it does, remove the old
volume (`docker volume ls`, then `docker volume rm <project>_reqly-data`) and `reqly.dump`.

## Helm

The same steps with `kubectl exec` into the database pod: update the extensions on 16, scale the collector
to 0, `pg_dump` to your machine, then install the database fresh on 18 (`--set timescaledb.image.tag=pg18`
with a new PersistentVolumeClaim: delete the StatefulSet with `--cascade=orphan` and rename or delete the
old claim once the dump is safe), restore with the pre/post restore calls above, and scale the collector
back up.

## Render

Create a new private service from `timescale/timescaledb-ha:pg18` with its own disk, restore into it as
above (Render's shell on each service), point the collector's `DATABASE_URL` at it, and delete the old
service when the new one checks out.
