"""Настройки отказывают небезопасной среде. Каждая проверка импортирует настройки заново."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent


def _import_settings(**env):
    clean = {
        k: v for k, v in os.environ.items() if k not in {"APP_ENV", "SECRET_KEY", "DB_PASSWORD"}
    }
    clean.update(env)
    return subprocess.run(
        [sys.executable, "-c", "import config.settings"],
        cwd=BACKEND_DIR,
        env=clean,
        capture_output=True,
        text=True,
        timeout=60,
    )


@pytest.mark.parametrize(
    ("env", "word"),
    [
        ({"APP_ENV": "prod", "DB_PASSWORD": "x"}, "SECRET_KEY"),
        ({"APP_ENV": "test", "SECRET_KEY": "x"}, "DB_PASSWORD"),
        ({"APP_ENV": "stage"}, "APP_ENV"),
    ],
)
def test_settings_refuse_an_unsafe_environment(env, word):
    result = _import_settings(**env)
    assert result.returncode != 0
    assert word in result.stderr


def test_settings_accept_a_full_prod_environment():
    result = _import_settings(APP_ENV="prod", SECRET_KEY="x", DB_PASSWORD="x")
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    ("app_env", "debug"), [("dev", "True"), ("test", "False"), ("prod", "False")]
)
def test_debug_is_on_only_in_dev(app_env, debug):
    clean = {
        k: v for k, v in os.environ.items() if k not in {"APP_ENV", "SECRET_KEY", "DB_PASSWORD"}
    }
    clean.update(APP_ENV=app_env, SECRET_KEY="x", DB_PASSWORD="x")
    result = subprocess.run(
        [sys.executable, "-c", "import config.settings as s; print(s.DEBUG)"],
        cwd=BACKEND_DIR,
        env=clean,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.stdout.strip() == debug, result.stderr
