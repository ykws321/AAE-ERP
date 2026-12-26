"""Скрипт резервных копий ops/backups.sh (T03, D-068) на подставных pg_dump, pg_restore и psql.

Настоящую базу проверяет шаг CI «Резервная копия и восстановление на чистой базе».
Скрипт работает в контейнере Linux. На другой системе тест пропускается.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "backups.sh"

FAKES = {
    "pg_dump": r"""#!/usr/bin/env bash
file=""
for arg in "$@"; do case "$arg" in --file=*) file="${arg#--file=}" ;; esac; done
echo "pg_dump host=${PGHOST:-} user=${PGUSER:-} db=${PGDATABASE:-} pw=${PGPASSWORD:-}" >>"$FAKE_LOG"
case ",${FAKE_FAIL:-}," in *",dump:${PGHOST:-},"*) exit 1 ;; esac
# Дамп, который pg_restore не читает: проверка копии должна его поймать.
case ",${FAKE_FAIL:-}," in *",garbage:${PGHOST:-},"*) echo "garbage" >"$file"; exit 0 ;; esac
printf 'DUMP %s\n' "${PGDATABASE:-}" >"$file"
""",
    "pg_restore": r"""#!/usr/bin/env bash
list=0; out=""; file=""
for arg in "$@"; do
  case "$arg" in --list) list=1 ;; --file=*) out="${arg#--file=}" ;; -*) ;; *) file="$arg" ;; esac
done
grep -q '^DUMP ' "$file" || exit 1
[ "$list" = 1 ] && exit 0
echo "pg_restore $(head -1 "$file") host=${PGHOST:-}" >>"$FAKE_LOG"
cp "$file" "$out"
""",
    "psql": r"""#!/usr/bin/env bash
file=""
for arg in "$@"; do case "$arg" in --file=*) file="${arg#--file=}" ;; esac; done
echo "psql host=${PGHOST:-} user=${PGUSER:-} db=${PGDATABASE:-} $*" >>"$FAKE_LOG"
case ",${FAKE_FAIL:-}," in *",psql:${PGHOST:-},"*) exit 1 ;; esac
cp "$file" "$FAKE_RESTORED/${PGDATABASE}.sql"
""",
}

# Подставной sleep для режима loop: 1-й вызов сразу возвращает управление, 2-й завершает скрипт.
SLEEP = r"""#!/usr/bin/env bash
count=$(( $(cat "$FAKE_SLEEPS" 2>/dev/null || echo 0) + 1 ))
echo "$count" >"$FAKE_SLEEPS"
[ "$count" -ge 2 ] && exit 99
exit 0
"""


@unittest.skipUnless(sys.platform == "linux" and shutil.which("bash"), "скрипт работает в Linux")
class Backup(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        for name, body in FAKES.items():
            self.fake(name, body)
        self.backups = self.root / "backups"
        self.media = self.root / "media"
        (self.media / "chat").mkdir(parents=True)
        (self.media / "chat" / "photo.jpg").write_bytes(b"photo")
        self.log = self.root / "calls.log"
        self.restored = self.root / "restored"
        self.restored.mkdir()
        self.env = {
            "PATH": f"{self.bin}:{os.environ['PATH']}",
            "BACKUP_DIR": str(self.backups),
            "MEDIA_DIR": str(self.media),
            "BACKUP_KEEP": "14",
            "PGHOST": "db",
            "PGUSER": "aae",
            "PGDATABASE": "aae_crm",
            "PGPASSWORD": "probe-db-password",
            "GATEWAY_DB_PASSWORD": "probe-gateway-password",
            "FAKE_LOG": str(self.log),
            "FAKE_RESTORED": str(self.restored),
            "FAKE_SLEEPS": str(self.root / "sleeps"),
            "TZ": "Asia/Almaty",
        }

    def fake(self, name, body):
        path = self.bin / name
        path.write_text(body, encoding="utf-8")
        path.chmod(0o755)

    def run_script(self, *args, **env):
        return subprocess.run(
            ["bash", str(SCRIPT), *args],
            env={**self.env, **env},
            capture_output=True,
            text=True,
            timeout=60,
        )

    def calls(self):
        return self.log.read_text(encoding="utf-8").splitlines() if self.log.exists() else []

    def status(self):
        return json.loads((self.backups / "status.json").read_text(encoding="utf-8"))

    def copies(self):
        return sorted(p.name for p in self.backups.iterdir() if p.is_dir() and p.name != "files")

    def stored(self):
        """Файлы людей в общей папке копий: содержимое каждого, по имени."""
        files = self.backups / "files"
        return sorted(p.read_bytes() for p in files.rglob("*") if p.is_file())

    def make_copy(self, **env):
        result = self.run_script("once", **env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return self.backups / self.status()["name"]

    def test_copy_has_dump_files_sums_and_status(self):
        copy = self.make_copy()
        self.assertEqual(
            sorted(p.name for p in copy.iterdir()),
            ["SHA256SUMS", "crm.dump", "done", "files.list", "folders.tar.gz"],
        )
        self.assertEqual(self.stored(), [b"photo"])
        status = self.status()
        self.assertIs(status["ok"], True)
        self.assertEqual(status["error"], "")
        self.assertEqual(status["last_ok_name"], copy.name)
        self.assertEqual(status["keep"], 14)
        self.assertGreater(status["size"], 0)
        self.assertEqual(self.calls(), ["pg_dump host=db user=aae db=aae_crm pw=probe-db-password"])
        self.assertEqual(self.run_script("check", str(copy)).returncode, 0)

    def test_gateway_base_only_with_the_whatsapp_profile(self):
        copy = self.make_copy(COMPOSE_PROFILES="voice,whatsapp")
        self.assertTrue((copy / "gateway.dump").exists())
        self.assertIn("gateway.dump", (copy / "SHA256SUMS").read_text(encoding="utf-8"))
        self.assertIn(
            "pg_dump host=gateway-db user=gateway db=gateway pw=probe-gateway-password",
            self.calls(),
        )
        # Похожее слово в профилях не включает шлюз.
        shutil.rmtree(copy)
        self.log.unlink()
        copy = self.make_copy(COMPOSE_PROFILES="voice,whatsapp-old")
        self.assertFalse((copy / "gateway.dump").exists())
        self.assertEqual(len(self.calls()), 1)

    def test_failed_step_keeps_old_copies_and_last_good_copy(self):
        good = self.make_copy()
        good_size = self.status()["size"]
        good.rename(self.backups / "2000-01-01_0000")
        for env, code in (
            ({"FAKE_FAIL": "dump:db"}, "crm_dump"),
            ({"MEDIA_DIR": str(self.root / "no-such-folder")}, "media"),
            ({"FAKE_FAIL": "dump:gateway-db", "COMPOSE_PROFILES": "whatsapp"}, "gateway_dump"),
            ({"FAKE_FAIL": "garbage:db"}, "check"),
        ):
            with self.subTest(code=code):
                result = self.run_script("once", **env)
                self.assertEqual(result.returncode, 1, result.stdout)
                status = self.status()
                self.assertIs(status["ok"], False)
                self.assertEqual(status["error"], code)
                self.assertEqual(status["last_ok_name"], good.name)
                self.assertEqual(status["size"], good_size)
                self.assertEqual(self.copies(), ["2000-01-01_0000"])

    def test_check_finds_a_changed_file(self):
        copy = self.make_copy()
        with (copy / "files.list").open("ab") as listed:
            listed.write(b"x")
        result = self.run_script("check", str(copy))
        self.assertEqual(result.returncode, 1)
        self.assertIn("суммы не сошлись", result.stdout)
        (copy / "done").unlink()
        self.assertEqual(self.run_script("check", str(copy)).returncode, 1)

    def test_check_finds_a_spoiled_or_lost_file_of_people(self):
        copy = self.make_copy()
        self.assertEqual(self.run_script("check", str(copy)).returncode, 0)
        photo = next(p for p in (self.backups / "files").rglob("*") if p.is_file())
        for spoil in (lambda: photo.write_bytes(b"other"), photo.unlink):
            spoil()
            result = self.run_script("check", str(copy))
            self.assertEqual(result.returncode, 1)
            self.assertIn("файлы людей не сошлись", result.stdout)
        # Без файлов людей восстановление не начинается: база и файлы на месте.
        result = self.run_script("restore", str(copy), CONFIRM="yes")
        self.assertEqual(result.returncode, 1)
        self.assertTrue((self.media / "chat" / "photo.jpg").exists())
        self.assertFalse(any(line.startswith("psql") for line in self.calls()))

    def test_each_file_of_people_is_stored_once(self):
        """D-360: 19 копий несли по 400 МБ одних и тех же файлов."""
        (self.media / "chat" / "same.jpg").write_bytes(b"photo")
        (self.media / "chat" / "film.mp4").write_bytes(b"x" * 300_000)
        first = self.make_copy().rename(self.backups / "2000-01-01_0000")
        film = b"x" * 300_000
        self.assertEqual(self.stored(), [b"photo", film])
        kept = {p: p.stat().st_ino for p in (self.backups / "files").rglob("*") if p.is_file()}
        (self.media / "chat" / "photo.jpg").write_bytes(b"other")  # файл сменили на месте
        second = self.make_copy()
        self.assertEqual(self.stored(), [b"other", b"photo", film])
        # Лежащий файл второй раз не пишется: с диском Windows это минуты.
        self.assertEqual({p: p.stat().st_ino for p in kept}, kept)
        # Размер в консоли — сколько вернёт восстановление, а не сколько заняла новая копия.
        self.assertGreater(self.status()["size"], 300_000)
        for copy, photo in ((first, b"photo"), (second, b"other")):
            result = self.run_script("restore", str(copy), CONFIRM="yes")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual((self.media / "chat" / "photo.jpg").read_bytes(), photo)
            self.assertEqual((self.media / "chat" / "same.jpg").read_bytes(), b"photo")

    def test_a_file_leaves_with_its_last_copy(self):
        self.make_copy().rename(self.backups / "2000-01-01_0000")
        (self.media / "chat" / "photo.jpg").write_bytes(b"other")
        self.make_copy().rename(self.backups / "2000-01-02_0000")
        # Соседний запуск ещё идёт: список есть, метки done нет. Его файл не уходит.
        near = self.backups / ".partial-2999-01-01_0000"
        near.mkdir()
        shutil.copy(self.backups / "2000-01-01_0000" / "files.list", near)
        foreign = self.backups / "files" / "ab"
        foreign.mkdir(exist_ok=True)
        (foreign / "ab.txt").write_bytes(b"note")
        (self.media / "chat" / "photo.jpg").write_bytes(b"third")
        copy = self.make_copy(BACKUP_KEEP="1", BACKUP_LAST="1")
        self.assertEqual(self.copies(), [near.name, copy.name])
        self.assertEqual(self.stored(), [b"note", b"photo", b"third"])
        shutil.rmtree(near)
        copy.rename(self.backups / "2000-01-03_0000")
        self.make_copy(BACKUP_KEEP="1", BACKUP_LAST="1")
        self.assertEqual(self.stored(), [b"note", b"third"])

    def test_no_lists_no_sweep(self):
        """Списков не видно — это сбой чтения, а не повод стереть все файлы."""
        copy = self.make_copy()
        (copy / "files.list").unlink()
        copy.rename(self.backups / "2000-01-01_0000")
        shutil.rmtree(self.media / "chat")
        self.make_copy()
        self.assertEqual(self.stored(), [b"photo"])

    def test_restore_returns_names_folders_and_rights(self):
        odd = self.media / "chat" / " договор № 5  (копия).pdf"
        odd.write_bytes(b"pdf")
        os.utime(odd, (1_000_000_000, 1_000_000_000))
        (self.media / "acts" / "2026").mkdir(parents=True)  # пустая папка
        copy = self.make_copy()
        for path in (self.backups / "files").rglob("*"):
            path.chmod(0o777)  # диск Windows: права у всех файлов такие
        shutil.rmtree(self.media / "chat")
        result = self.run_script("restore", str(copy), CONFIRM="yes")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(odd.read_bytes(), b"pdf")
        self.assertEqual((int(odd.stat().st_mtime), odd.stat().st_mode & 0o777), (10**9, 0o644))
        self.assertEqual(odd.stat().st_uid, self.media.stat().st_uid)
        self.assertTrue((self.media / "acts" / "2026").is_dir())

    def test_copy_without_files_of_people(self):
        shutil.rmtree(self.media / "chat")
        copy = self.make_copy()
        self.assertEqual((copy / "files.list").read_bytes(), b"")
        self.assertEqual(self.run_script("restore", str(copy), CONFIRM="yes").returncode, 0)

    def test_copy_made_before_the_shared_folder_is_restored(self):
        """Копии до D-360 держат файлы в media.tar.gz: они ещё 14 дней лежат рядом с новыми."""
        copy = self.make_copy()
        (copy / "files.list").unlink()
        (copy / "folders.tar.gz").unlink()
        shutil.rmtree(self.backups / "files")
        subprocess.run(["tar", "-czf", copy / "media.tar.gz", "-C", self.media, "."], check=True)
        sums = "sha256sum -- *.dump *.tar.gz >SHA256SUMS"
        subprocess.run(["bash", "-c", sums], cwd=copy, check=True)
        (self.media / "chat" / "photo.jpg").unlink()
        result = self.run_script("restore", str(copy), CONFIRM="yes")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual((self.media / "chat" / "photo.jpg").read_bytes(), b"photo")

    def test_rotation_keeps_newest_complete_copies(self):
        self.backups.mkdir()
        for day in (1, 2, 3):
            old = self.backups / f"2000-01-0{day}_0000"
            old.mkdir()
            (old / "done").write_text("x", encoding="utf-8")
        (self.backups / "2000-01-04_0000").mkdir()  # без метки done: не копия
        stale = self.backups / ".partial-2000-01-05_0000"
        fresh = self.backups / ".partial-2999-01-01_0000"
        stale.mkdir()
        fresh.mkdir()
        two_days_ago = time.time() - 2 * 86400
        os.utime(stale, (two_days_ago, two_days_ago))
        copy = self.make_copy(BACKUP_KEEP="2", BACKUP_LAST="1")
        self.assertEqual(
            self.copies(),
            sorted([".partial-2999-01-01_0000", "2000-01-03_0000", "2000-01-04_0000", copy.name]),
        )

    def test_many_copies_in_one_day_do_not_push_out_the_days_before(self):
        """26.12: за сутки 14 обновлений, у каждого своя копия — и все 14 копий были за 1 день."""
        self.backups.mkdir()
        old = [f"2000-01-{day:02}_{hour}" for day in range(1, 11) for hour in ("0230", "1200")]
        today = [f"2000-02-01_{hour:02}00" for hour in range(20)]
        for name in old + today:
            (self.backups / name).mkdir()
            (self.backups / name / "done").write_text("x", encoding="utf-8")
        copy = self.make_copy()  # правило службы без настроек: 14 дней и 5 новых
        days = [f"2000-01-{day:02}_1200" for day in range(1, 11)]
        self.assertEqual(self.copies(), sorted([*days, *today[-4:], copy.name]))
        # 4 дня вместе с сегодняшним, а 2 новые копии и так среди них.
        copy.rename(self.backups / "2000-02-02_0000")
        copy = self.make_copy(BACKUP_KEEP="4", BACKUP_LAST="2")
        self.assertEqual(self.copies(), [days[-1], today[-1], "2000-02-02_0000", copy.name])

    def test_restore_needs_confirm(self):
        copy = self.make_copy()
        (self.media / "new.txt").write_text("после копии", encoding="utf-8")
        result = self.run_script("restore", str(copy))
        self.assertEqual(result.returncode, 2)
        self.assertIn("CONFIRM=yes", result.stdout)
        self.assertTrue((self.media / "new.txt").exists())
        self.assertFalse(any(line.startswith(("pg_restore", "psql")) for line in self.calls()))

    def test_restore_brings_back_base_and_files(self):
        copy = self.make_copy(COMPOSE_PROFILES="whatsapp")
        (self.media / "new.txt").write_text("после копии", encoding="utf-8")
        (self.media / "chat" / "photo.jpg").unlink()
        result = self.run_script("restore", str(copy), CONFIRM="yes", COMPOSE_PROFILES="whatsapp")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse((self.media / "new.txt").exists())
        self.assertEqual((self.media / "chat" / "photo.jpg").read_bytes(), b"photo")
        crm = [line for line in self.calls() if line.startswith("psql host=db ")]
        gateway = [line for line in self.calls() if line.startswith("psql host=gateway-db ")]
        self.assertEqual(len(crm), 1)
        self.assertIn("user=aae db=aae_crm", crm[0])
        self.assertIn("user=gateway db=gateway", gateway[0])
        for line in crm + gateway:
            self.assertIn("--single-transaction", line)
            self.assertIn("--set=ON_ERROR_STOP=1", line)
            self.assertIn("DROP SCHEMA IF EXISTS public CASCADE", line)
        crm_dump = (self.restored / "aae_crm.sql").read_text(encoding="utf-8")
        self.assertEqual(crm_dump, "DUMP aae_crm\n")
        gateway_dump = (self.restored / "gateway.sql").read_text(encoding="utf-8")
        self.assertEqual(gateway_dump, "DUMP gateway\n")
        # По метке сервер CRM при запуске останавливает рассылки (D-361).
        self.assertEqual((self.media / ".restored").read_text(encoding="utf-8"), f"{copy.name}\n")

    def test_failed_base_restore_leaves_files_alone(self):
        copy = self.make_copy()
        (self.media / "new.txt").write_text("после копии", encoding="utf-8")
        result = self.run_script("restore", str(copy), CONFIRM="yes", FAKE_FAIL="psql:db")
        self.assertEqual(result.returncode, 1)
        self.assertIn("осталась прежней", result.stdout)
        self.assertTrue((self.media / "new.txt").exists())
        self.assertFalse((self.media / ".restored").exists())
        # Прошлое восстановление сервер ещё не видел: его метка остаётся.
        (self.media / ".restored").write_text("2000-01-01_0000\n", encoding="utf-8")
        self.run_script("restore", str(copy), CONFIRM="yes", FAKE_FAIL="psql:db")
        kept = (self.media / ".restored").read_text(encoding="utf-8")
        self.assertEqual(kept, "2000-01-01_0000\n")

    def test_no_mark_no_restore(self):
        """Метка не записалась: сервер не узнает о старой базе, и рассылки ушли бы второй раз."""
        copy = self.make_copy()
        (self.media / ".restored").mkdir()
        result = self.run_script("restore", str(copy), CONFIRM="yes")
        self.assertEqual(result.returncode, 1)
        self.assertIn("метка восстановления не записана", result.stdout)
        self.assertFalse(any(line.startswith("psql") for line in self.calls()))

    def test_broken_copy_is_not_restored(self):
        copy = self.make_copy()
        (copy / "done").unlink()
        result = self.run_script("restore", str(copy), CONFIRM="yes")
        self.assertEqual(result.returncode, 1)
        self.assertFalse(any(line.startswith("psql") for line in self.calls()))

    def test_loop_survives_a_failed_copy(self):
        # В цикле функция once работает без set -e: каждый шаг проверяется явно.
        self.fake("sleep", SLEEP)
        for env, code in (
            ({"FAKE_FAIL": "dump:db"}, "crm_dump"),
            ({"MEDIA_DIR": "/nope"}, "media"),
        ):
            with self.subTest(code=code):
                (self.root / "sleeps").unlink(missing_ok=True)
                result = self.run_script("loop", **env)
                self.assertEqual(result.returncode, 99, result.stdout + result.stderr)
                self.assertIn("копия не сделана", result.stdout)
                self.assertEqual(self.status()["error"], code)
                self.assertEqual([p.name for p in self.backups.iterdir() if p.is_dir()], [])

    def test_loop_works_by_the_new_version_of_the_script(self):
        """Служба живёт неделями: обновление CRM меняет файл, а не процесс."""
        script = self.root / "backups.sh"
        shutil.copy(SCRIPT, script)
        self.fake(
            "sleep",
            SLEEP.replace(
                "exit 0",
                f"""printf '#!/usr/bin/env bash\\necho новая версия: $1\\n' >"{script}.n"
mv "{script}.n" "{script}"
exit 0""",
            ),
        )
        result = subprocess.run(
            ["bash", str(script), "loop"], env=self.env, capture_output=True, text=True, timeout=60
        )
        self.assertEqual(result.returncode, 99, result.stdout + result.stderr)
        self.assertIn("новая версия: once", result.stdout)

    def test_loop_makes_a_copy(self):
        self.fake("sleep", SLEEP)
        result = self.run_script("loop")
        self.assertEqual(result.returncode, 99)
        self.assertIs(self.status()["ok"], True)
        self.assertEqual(len(self.copies()), 1)


if __name__ == "__main__":
    unittest.main()
