#!/usr/bin/env bash
# Back up the main database with pg_dump.
#
#   DATABASE_URL_BACKUP=postgresql://... scripts/backup.sh [output-directory]
#
# Uses DATABASE_URL_BACKUP only: a separate read-only role with BYPASSRLS. The
# app's own user is refused. Row-level security applies to it, so its dump would
# fail or miss rows. See docs/deploy.md, "Backups".
#
# Optional: BACKUP_DIR (default backend/backups), BACKUP_KEEP_DAYS (delete older dumps
# made by this script; unset keeps everything).
set -euo pipefail
umask 077

die() { echo "backup: $*" >&2; exit 1; }

[ -n "${DATABASE_URL_BACKUP:-}" ] || die "DATABASE_URL_BACKUP is not set. The app's DATABASE_URL_MAIN is never used."
for tool in python3 psql pg_dump pg_restore; do
  command -v "$tool" >/dev/null || die "$tool is not installed"
done
case "${BACKUP_KEEP_DAYS:-1}" in
  *[!0-9]* | 0 | '') die "BACKUP_KEEP_DAYS must be a whole number of days, 1 or more" ;;
esac

work=$(mktemp -d)
partial=""
trap 'rm -rf "$work"; [ -z "$partial" ] || rm -f "$partial"' EXIT

# Connection details go through a private service file, so the password never
# shows in the process list or in this script's output.
PGSERVICEFILE="$work/pg_service.conf" python3 - <<'PY' || exit 1
import os
import sys
from urllib.parse import parse_qsl, unquote, urlsplit


def parse(url):
    u = urlsplit(url)
    if u.scheme not in ("postgresql", "postgres") or not u.username or not u.hostname:
        sys.exit("backup: DATABASE_URL_BACKUP must look like postgresql://user:password@host/database")
    return u


backup = parse(os.environ["DATABASE_URL_BACKUP"])
main = urlsplit(os.environ.get("DATABASE_URL_MAIN", ""))
if main.username and unquote(main.username) == unquote(backup.username):
    sys.exit("backup: DATABASE_URL_BACKUP uses the app's database user. Use a separate backup role.")

values = {
    "host": backup.hostname,
    "port": str(backup.port or 5432),
    "user": unquote(backup.username),
    "password": unquote(backup.password or ""),
    "dbname": unquote(backup.path.lstrip("/")),
    **dict(parse_qsl(backup.query)),
}
if any("\n" in v for v in values.values()):
    sys.exit("backup: DATABASE_URL_BACKUP contains a line break")
with open(os.environ["PGSERVICEFILE"], "w") as f:
    f.write("[backup]\n" + "".join(f"{k}={v}\n" for k, v in values.items() if v))
PY
export PGSERVICEFILE="$work/pg_service.conf" PGSERVICE=backup
unset DATABASE_URL_BACKUP DATABASE_URL_MAIN PGHOST PGPORT PGUSER PGPASSWORD PGDATABASE

allowed=$(psql -XAtqc "SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname = current_user") \
  || die "could not connect with DATABASE_URL_BACKUP"
[ "$allowed" = t ] || die "the backup role needs BYPASSRLS, or row-level security hides rows from the dump"

dir=${1:-${BACKUP_DIR:-"$(dirname "$0")/../backups"}}
mkdir -p "$dir"
file="$dir/mtc-$(date -u +%Y%m%dT%H%M%SZ).dump"
[ ! -e "$file" ] || die "$file already exists"
partial="$file.partial"

pg_dump --format=custom --no-owner --file="$partial"
pg_restore --list "$partial" >/dev/null || die "the dump could not be read back"
mv "$partial" "$file"
partial=""

if [ -n "${BACKUP_KEEP_DAYS:-}" ]; then
  find "$dir" -maxdepth 1 -type f -name 'mtc-*.dump' -mtime "+$BACKUP_KEEP_DAYS" -delete
fi
echo "backup: wrote $file ($(du -h "$file" | cut -f1))"
