# PostgreSQL with age, which encrypts the backups. Build from infra/backup.
# The `backup` service runs the same image: rclone copies backups to another place, and httpd serves its metrics.
FROM postgres:18-alpine@sha256:8b91ad9fee480dd9c050dd82285299bd6922db2a7cf19afb00fdb936ec561ce5
# Alpine drops old package versions, so a pinned one breaks later.
# hadolint ignore=DL3018
RUN apk add --no-cache age busybox-extras rclone
COPY --chmod=755 archive-wal.sh /usr/local/bin/archive-wal
COPY --chmod=755 unpack.sh /usr/local/bin/unpack-backup
COPY --chmod=755 take.sh /usr/local/bin/take-backup
COPY --chmod=755 copy.sh /usr/local/bin/copy-backups
COPY --chmod=755 schedule.sh /usr/local/bin/schedule-backups
