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
# Копия — папка BACKUP_DIR/ГГГГ-ММ-ДД_ЧЧММ: crm.dump, список файлов files.list, дерево папок
# folders.tar.gz, gateway.dump (если шлюз WhatsApp включён), SHA256SUMS и метка done. Папка без
# метки done — неполная копия.
# Сами файлы людей лежат 1 раз на все копии: BACKUP_DIR/files/<2 знака суммы>/<сумма> (D-360).
# Копия до D-360 держит их у себя в media.tar.gz: скрипт читает оба вида.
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

# Файлы людей: до D-360 каждая копия несла их все заново. 394 МБ за 24 дня с 2 номеров, 19 копий —
# диск кончился бы за 2 месяца с 10 номерами. Файл не меняется, поэтому хватает 1 экземпляра.
# Список пишется раньше файлов: уборка соседнего запуска видит, что они уже нужны.
save_files() { # папка копии
  local work="$1" files="$BACKUP_DIR/files" line sum
  (cd "$MEDIA_DIR" && find . -type d -print0 |
    tar --numeric-owner --no-recursion --null -czf "$work/folders.tar.gz" -T -) || return 1
  (cd "$MEDIA_DIR" && find . -type f -print0 | LC_ALL=C sort -z | xargs -0 -r sha256sum --) \
    >"$work/files.list" || return 1
  mkdir -p "$files" || return 1
  while IFS= read -r line; do
    sum="${line:0:64}"
    # Имя с переводом строки sha256sum пишет с чертой впереди: такую строку не разобрать.
    [[ "$sum" =~ ^[0-9a-f]{64}$ ]] || return 1
    [ -f "$files/${sum:0:2}/$sum" ] && continue
    mkdir -p "$files/${sum:0:2}" || return 1
    cp --preserve=timestamps -- "$MEDIA_DIR/${line:66}" "$files/.new-$$" || return 1
    mv -f -- "$files/.new-$$" "$files/${sum:0:2}/$sum" || return 1
  done <"$work/files.list"
}

check_files() { # папка копии
  local dir="$1"
  tar -tzf "$dir/folders.tar.gz" >/dev/null || return 1
  [ -s "$dir/files.list" ] || return 0
  (cd "$(dirname "$dir")/files" &&
    cut -c1-64 "$dir/files.list" | LC_ALL=C sort -u | sed -E 's#^(..)(.*)$#\1\2  \1/\1\2#' |
    sha256sum --quiet -c -) || return 1
}

restore_files() { # папка копии
  local dir="$1" files line sum folder
  files="$(dirname "$dir")/files"
  tar --numeric-owner -xzf "$dir/folders.tar.gz" -C "$MEDIA_DIR" || return 1
  while IFS= read -r line; do
    sum="${line:0:64}"
    cp --preserve=timestamps -- "$files/${sum:0:2}/$sum" "$MEDIA_DIR/${line:66}" || return 1
  done <"$dir/files.list"
  # Владелец файла — как у его папки: копия лежит на диске Windows и владельцев не хранит.
  find "$MEDIA_DIR" -type f -exec chmod 644 {} + || return 1
  while IFS= read -r -d '' folder; do
    find "$folder" -maxdepth 1 -type f -exec chown --reference="$folder" {} + || return 1
  done < <(find "$MEDIA_DIR" -type d -print0)
}

# Файлы, которых нет ни в 1 списке, уходят. Сначала читаются имена файлов, потом списки: файл
# соседнего запуска попадает в имена, только когда его список уже лежит на диске.
sweep_files() {
  local files="$BACKUP_DIR/files" have used sum
  [ -d "$files" ] || return 0
  have="$(mktemp)" && used="$(mktemp)" || return 0
  if find "$files" -mindepth 2 -maxdepth 2 -type f -printf '%f\n' | LC_ALL=C sort >"$have" &&
    find "$BACKUP_DIR" -mindepth 2 -maxdepth 2 -name files.list -exec cut -c1-64 {} + |
      LC_ALL=C sort -u >"$used" && [ -s "$used" ]; then
    while IFS= read -r sum; do
      [[ "$sum" =~ ^[0-9a-f]{64}$ ]] && rm -f -- "$files/${sum:0:2}/$sum"
    done < <(LC_ALL=C comm -23 "$have" "$used")
  fi
  rm -f -- "$have" "$used"
  find "$files" -maxdepth 1 -type f -name '.new-*' -mmin +1440 -delete
}

check_copy() { # папка
  local dir="$1"
  [ -f "$dir/done" ] || { log "нет метки done: $dir"; return 1; }
  (cd "$dir" && sha256sum --quiet -c SHA256SUMS) || { log "суммы не сошлись: $dir"; return 1; }
  pg_restore --list "$dir/crm.dump" >/dev/null || { log "дамп базы не читается: $dir"; return 1; }
  if [ -f "$dir/files.list" ]; then
    check_files "$dir" || { log "файлы людей не сошлись с суммами: $dir"; return 1; }
  else
    tar -tzf "$dir/media.tar.gz" >/dev/null || { log "архив файлов не читается: $dir"; return 1; }
  fi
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
  sweep_files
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
  save_files "$work" || { fail media; return 1; }
  if [ -n "$GATEWAY_HOST" ]; then
    PGHOST="$GATEWAY_HOST" PGUSER=gateway PGDATABASE=gateway \
      PGPASSWORD="${GATEWAY_DB_PASSWORD:-}" \
      pg_dump --format=custom --compress=6 --file="$work/gateway.dump" ||
      { fail gateway_dump; return 1; }
  fi
  (cd "$work" && sha256sum -- *.dump *.tar.gz files.list >SHA256SUMS) || { fail check; return 1; }
  date -Iseconds >"$work/done" || { fail check; return 1; }
  check_copy "$work" || { fail check; return 1; }
  mv -- "$work" "$BACKUP_DIR/$name" || { fail move; return 1; }
  # Размер — сколько вернёт восстановление: базы и файлы людей.
  size="$(du -sbc "$BACKUP_DIR/$name" "$MEDIA_DIR" | tail -n 1 | cut -f1)" || size=0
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
  # Сервер CRM при запуске прочтёт метку и остановит рассылки: после копии они могли уйти (D-361).
  # Метка раньше базы: не записалась — базу не трогаем. Метка прошлого восстановления остаётся.
  local mark="$MEDIA_DIR/.restored" old=""
  [ -f "$mark" ] && old="$(cat "$mark")"
  basename "$dir" >"$mark" || { log "метка восстановления не записана"; return 1; }
  if ! restore_db "$dir/crm.dump"; then
    if [ -n "$old" ]; then echo "$old" >"$mark"; else rm -f -- "$mark"; fi
    log "база CRM не восстановлена, она осталась прежней"
    return 1
  fi
  find "$MEDIA_DIR" -mindepth 1 ! -path "$mark" -delete || return 1
  if [ -f "$dir/files.list" ]; then
    restore_files "$dir" || { log "файлы людей не восстановлены"; return 1; }
  else
    tar --numeric-owner -xzf "$dir/media.tar.gz" -C "$MEDIA_DIR" || return 1
  fi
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
