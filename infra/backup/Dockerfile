# PostgreSQL with age, which encrypts the backups. Build from infra/backup.
FROM postgres:18-alpine@sha256:8b91ad9fee480dd9c050dd82285299bd6922db2a7cf19afb00fdb936ec561ce5
# Alpine drops old package versions, so a pinned one breaks later.
# hadolint ignore=DL3018
RUN apk add --no-cache age
COPY --chmod=755 archive-wal.sh /usr/local/bin/archive-wal
COPY --chmod=755 unpack.sh /usr/local/bin/unpack-backup
