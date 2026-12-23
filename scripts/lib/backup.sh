# Shared by backup.sh and restore.sh, after common.sh.
# shellcheck shell=bash
# shellcheck disable=SC2034 # the scripts that read this file use these

backup_dir="$(setting BACKUP_DIR backups)"
case "$backup_dir" in /*) ;; *) backup_dir="$ROOT/${backup_dir#./}" ;; esac
key_file="$(setting BACKUP_KEY_FILE "$HOME/.config/trading-harness/backup.key")"
case "$key_file" in /*) ;; *) key_file="$ROOT/${key_file#./}" ;; esac
case "$key_file" in
  "$backup_dir"/*) die "BACKUP_KEY_FILE is inside BACKUP_DIR. Keep the key somewhere else." ;;
esac
project="$(setting COMPOSE_PROJECT_NAME trading-harness)"
postgres_image="trading-harness/postgres:$(setting IMAGE_TAG local)"
