#!/usr/bin/env bash
# Резервные копии CRM (T03, D-068). Скрипт работает в контейнере postgres:17: pg_dump той же версии,
# что и база.
#
# Команды:
#   backups.sh loop             — копия каждый день в BACKUP_AT по времени TZ
#   backups.sh once             — 1 копия сейчас
#   backups.sh check <папка>    — проверка копии: суммы, оглавление дампа, архив файлов
#   backups.sh restore <папка>  — восстановление базы CRM и файлов; нужен CONFIRM=yes
#
# Копия — папка BACKUP_DIR/ГГГГ-ММ-ДД_ЧЧММ: crm.dump, media.tar.gz, gateway.dump (если шлюз
# WhatsApp включён), SHA256SUMS и метка done. Папка без метки done — неполная копия.
# Состояние последней копии — BACKUP_DIR/status.json: его читает консоль платформы.
set -euo pipefail

BACKUP_DIR="${BACKUP_DIR:-/backups}"
MEDIA_DIR="${MEDIA_DIR:-/srv/media}"
BACKUP_AT="${BACKUP_AT:-02:30}"
# За сколько дней хранится по 1 копии и сколько новых копий хранится всегда.
BACKUP_KEEP="${BACKUP_KEEP:-14}"
BACKUP_LAST="${BACKUP_LAST:-5}"
# База шлюза WhatsApp входит в копию, только когда шлюз включён: слово whatsapp в COMPOSE_PROFILES.
GATEWAY_HOST=""
case ",${COMPOSE_PROFILES:-}," in
  *,whatsapp,*) GATEWAY_HOST="${GATEWAY_DB_HOST:-gateway-db}" ;;
esac

log() { printf '%s %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*"; }

# Статус пишется во временный файл и встаёт на место 1 командой mv: консоль не читает половину.
# Поля last_ok_name, last_ok_at и size описывают последнюю целую копию: ошибка их не стирает.
write_status() { # ok name error size
  local now tmp last_ok_name last_ok_at size
  now="$(date -Iseconds)"
  last_ok_name=""
  last_ok_at=""
  size=""
  if [ -f "$BACKUP_DIR/status.json" ]; then
    last_ok_name="$(sed -n 's/.*"last_ok_name": "\([^"]*\)".*/\1/p' "$BACKUP_DIR/status.json")"
    last_ok_at="$(sed -n 's/.*"last_ok_at": "\([^"]*\)".*/\1/p' "$BACKUP_DIR/status.json")"
    size="$(sed -n 's/.*"size": \([0-9]*\).*/\1/p' "$BACKUP_DIR/status.json")"
  fi
  if [ "$1" = "true" ]; then
    last_ok_name="$2"
    last_ok_at="$now"
    size="${4:-0}"
  fi
  tmp="$BACKUP_DIR/.status.json.tmp"
  printf '{"ok": %s, "finished_at": "%s", "name": "%s", "error": "%s", "size": %s, "last_ok_name": "%s", "last_ok_at": "%s", "keep": %s}\n' \
    "$1" "$now" "$2" "$3" "${size:-0}" "$last_ok_name" "$last_ok_at" "$BACKUP_KEEP" >"$tmp"
  mv -f "$tmp" "$BACKUP_DIR/status.json"
}

check_copy() { # папка
  local dir="$1"
  [ -f "$dir/done" ] || { log "нет метки done: $dir"; return 1; }
  (cd "$dir" && sha256sum --quiet -c SHA256SUMS) || { log "суммы не сошлись: $dir"; return 1; }
  pg_restore --list "$dir/crm.dump" >/dev/null || { log "дамп базы не читается: $dir"; return 1; }
  tar -tzf "$dir/media.tar.gz" >/dev/null || { log "архив файлов не читается: $dir"; return 1; }
  if [ -f "$dir/gateway.dump" ]; then
    pg_restore --list "$dir/gateway.dump" >/dev/null || { log "дамп шлюза не читается: $dir"; return 1; }
  fi
  log "копия цела: $dir"
}

# Старые копии. Остаются BACKUP_LAST новых и последняя копия каждого из BACKUP_KEEP дней, за которые
# копии есть (D-359). Копия делается и перед обновлением: счёт без дней за 14 обновлений стёр все
# прошлые дни, и вчерашней базы уже не было. Неполные папки старше суток уходят.
rotate() {
  local path name day="" days=0 count=0
  while IFS= read -r path; do
    name="$(basename "$path")"
    count=$((count + 1))
    if [ "${name%%_*}" != "$day" ]; then # новые первыми: 1-я копия дня — последняя за день
      day="${name%%_*}"
      days=$((days + 1))
      if [ "$days" -le "$BACKUP_KEEP" ]; then continue; fi
    fi
    if [ "$count" -le "$BACKUP_LAST" ]; then continue; fi
    rm -rf -- "$path"
    log "старая копия удалена: $name"
  done < <(find "$BACKUP_DIR" -mindepth 1 -maxdepth 1 -type d -name '20??-??-??_????' \
    -exec test -f '{}/done' ';' -print | sort -r)
  find "$BACKUP_DIR" -mindepth 1 -maxdepth 1 -type d -name '.partial-*' -mmin +1440 \
    -exec rm -rf -- '{}' +
}

once() {
  local name work size
  name="$(date '+%Y-%m-%d_%H%M')"
  if [ -e "$BACKUP_DIR/$name" ]; then
    log "копия $name уже есть"
    return 0
  fi
  work="$BACKUP_DIR/.partial-$name"
  # Каждый шаг проверяется явно: в цикле loop функция работает без set -e.
  # Ошибка шага — статус с кодом шага. Прошлые копии остаются на месте.
  fail() { write_status false "$name" "$1"; rm -rf -- "$work"; log "ошибка шага $1"; }
  rm -rf -- "$work"
  mkdir -p "$work" || { fail folder; return 1; }
  pg_dump --format=custom --compress=6 --file="$work/crm.dump" || { fail crm_dump; return 1; }
  tar --numeric-owner -czf "$work/media.tar.gz" -C "$MEDIA_DIR" . || { fail media; return 1; }
  if [ -n "$GATEWAY_HOST" ]; then
    PGHOST="$GATEWAY_HOST" PGUSER=gateway PGDATABASE=gateway \
      PGPASSWORD="${GATEWAY_DB_PASSWORD:-}" \
      pg_dump --format=custom --compress=6 --file="$work/gateway.dump" ||
      { fail gateway_dump; return 1; }
  fi
  (cd "$work" && sha256sum -- *.dump *.tar.gz >SHA256SUMS) || { fail check; return 1; }
  date -Iseconds >"$work/done" || { fail check; return 1; }
  check_copy "$work" || { fail check; return 1; }
  mv -- "$work" "$BACKUP_DIR/$name" || { fail move; return 1; }
  size="$(du -sb "$BACKUP_DIR/$name" | cut -f1)" || size=0
  write_status true "$name" "" "$size" || return 1
  log "копия готова: $name, байт $size"
  rotate
}

# Восстановление 1 базы из дампа: схема public удаляется и создаётся снова, затем идёт дамп.
# Всё в 1 транзакции psql: при ошибке база остаётся прежней. Соединение берётся из PG*.
restore_db() { # файл дампа
  local sql
  sql="$(mktemp)"
  if ! pg_restore --no-owner --file="$sql" "$1"; then
    rm -f -- "$sql"
    return 1
  fi
  if ! PGOPTIONS="--client-min-messages=warning" psql --quiet --no-psqlrc --output=/dev/null \
    --set=ON_ERROR_STOP=1 --single-transaction \
    --command='DROP SCHEMA IF EXISTS public CASCADE; CREATE SCHEMA public;' --file="$sql"; then
    rm -f -- "$sql"
    return 1
  fi
  rm -f -- "$sql"
}

restore() { # папка
  local dir="$1"
  if [ "${CONFIRM:-}" != "yes" ]; then
    log "восстановление заменит базу и файлы CRM. Запустите с CONFIRM=yes"
    return 2
  fi
  check_copy "$dir" || return 1
  restore_db "$dir/crm.dump" || { log "база CRM не восстановлена, она осталась прежней"; return 1; }
  find "$MEDIA_DIR" -mindepth 1 -delete || return 1
  tar --numeric-owner -xzf "$dir/media.tar.gz" -C "$MEDIA_DIR" || return 1
  if [ -f "$dir/gateway.dump" ] && [ -n "$GATEWAY_HOST" ]; then
    PGHOST="$GATEWAY_HOST" PGUSER=gateway PGDATABASE=gateway \
      PGPASSWORD="${GATEWAY_DB_PASSWORD:-}" restore_db "$dir/gateway.dump" ||
      { log "база шлюза не восстановлена"; return 1; }
  fi
  log "восстановлено из $(basename "$dir")"
}

seconds_until() { # ЧЧ:ММ
  local now target
  now="$(date +%s)"
  target="$(date -d "today $1" +%s)"
  if [ "$target" -le "$now" ]; then
    target="$(date -d "tomorrow $1" +%s)"
  fi
  echo $((target - now))
}

mkdir -p "$BACKUP_DIR"
case "${1:-}" in
  once) once ;;
  check) check_copy "${2:?Назовите папку копии}" ;;
  restore) restore "${2:?Назовите папку копии}" ;;
  loop)
    log "копия каждый день в $BACKUP_AT, хранится по 1 копии за $BACKUP_KEEP дней и $BACKUP_LAST новых"
    while true; do
      sleep "$(seconds_until "$BACKUP_AT")"
      # Файл читается заново: служба живёт неделями и работала бы по правилам прежней версии.
      bash "$0" once || log "копия не сделана: статус в status.json"
    done
    ;;
  *)
    echo "Команды: loop, once, check <папка>, restore <папка>" >&2
    exit 2
    ;;
esac
