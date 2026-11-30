"""Служба расшифровки голосовых сообщений. Модель Whisper работает на процессоре сервера.

Запрос: POST /transcribe, тело — файл звука, заголовок Authorization: Bearer <TRANSCRIBER_KEY>.
Ответ: {"text": "...", "language": "ru", "seconds": 12.3}. Звук служба не хранит.
Модель лежит в образе. Служба работает без выхода в интернет.
"""

import hmac
import json
import os
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

KEY = os.environ.get("TRANSCRIBER_KEY", "")
MODEL = os.environ.get("WHISPER_MODEL", "small")
MODELS_DIR = os.environ.get("MODELS_DIR", "/models")
THREADS = int(os.environ.get("WHISPER_THREADS", "4"))
MAX_BYTES = 16 * 1024 * 1024
MAX_SECONDS = 300
# Границы времени. Сервер CRM ждёт ответ 100 секунд: ожидание и работа вместе короче.
MAX_WAIT = 15  # секунд ждать, пока идёт другая расшифровка
MAX_WORK = 80  # секунд работы на 1 сообщение
# 1 проход без повторов: повтор с другой температурой умножает время в 6 раз на плохом звуке.
DECODE = {
    "beam_size": 1,
    "temperature": 0.0,
    "condition_on_previous_text": False,
    "vad_filter": True,
}
# Модель занимает процессор: служба расшифровывает 1 сообщение за раз.
LOCK = threading.Lock()
STATE = {"model": None}


class Refused(Exception):
    """Служба не расшифровала звук. code идёт в ответ."""

    def __init__(self, status: int, code: str):
        super().__init__(code)
        self.status, self.code = status, code


def load_model():
    from faster_whisper import WhisperModel  # импорт долгий: он идёт при старте службы

    return WhisperModel(
        MODEL,
        device="cpu",
        compute_type="int8",
        cpu_threads=THREADS,
        download_root=MODELS_DIR,
        local_files_only=True,  # модель лежит в образе; сети у службы нет
    )


def warm() -> bool:
    """Загрузка модели при старте: первый запрос не ждёт. Ошибка не роняет службу."""
    with LOCK:
        if STATE["model"] is None:
            try:
                STATE["model"] = load_model()
            except Exception as problem:
                print(f"model load failed: {type(problem).__name__}", file=sys.stderr, flush=True)
                return False
    return True


def transcribe(path: str) -> dict:
    if not LOCK.acquire(timeout=MAX_WAIT):
        raise Refused(503, "busy")
    try:
        model = STATE["model"]
        if model is None:
            raise Refused(503, "no_model")
        deadline = time.monotonic() + MAX_WORK
        try:
            segments, info = model.transcribe(path, **DECODE)
            if info.duration > MAX_SECONDS:
                raise Refused(422, "audio_too_long")
            parts = []
            for part in segments:  # модель отдаёт текст частями: граница времени идёт между ними
                if time.monotonic() > deadline:
                    raise Refused(422, "too_slow")
                parts.append(part.text.strip())
        except Refused:
            raise
        except Exception as problem:
            # В вывод идёт только вид ошибки. Звук и текст в вывод не идут.
            print(f"transcribe failed: {type(problem).__name__}", file=sys.stderr, flush=True)
            raise Refused(422, "bad_audio") from None
    finally:
        LOCK.release()
    text = " ".join(parts).strip()
    return {"text": text, "language": info.language, "seconds": round(info.duration, 1)}


def key_is_good(header: str) -> bool:
    scheme, _, given = header.partition(" ")
    return bool(KEY) and scheme.lower() == "bearer" and hmac.compare_digest(KEY, given.strip())


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # журнал доступа выключен
        pass

    def answer(self, status: int, body: dict):
        raw = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.path == "/health":
            return self.answer(
                200, {"status": "ok", "model": MODEL, "loaded": bool(STATE["model"])}
            )
        return self.answer(404, {"error": "not_found"})

    def do_POST(self):
        if self.path != "/transcribe":
            return self.answer(404, {"error": "not_found"})
        if not key_is_good(self.headers.get("Authorization", "")):
            return self.answer(401, {"error": "unauthorized"})
        try:
            size = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            size = 0
        if size <= 0:
            return self.answer(422, {"error": "bad_audio"})
        if size > MAX_BYTES:
            return self.answer(413, {"error": "audio_too_big"})
        with tempfile.NamedTemporaryFile(suffix=".audio") as file:
            file.write(self.rfile.read(size))
            file.flush()
            try:
                return self.answer(200, transcribe(file.name))
            except Refused as problem:
                return self.answer(problem.status, {"error": problem.code})


def serve(port: int) -> ThreadingHTTPServer:
    return ThreadingHTTPServer(("0.0.0.0", port), Handler)  # noqa: S104


if __name__ == "__main__":
    threading.Thread(target=warm, daemon=True).start()
    serve(int(sys.argv[1]) if len(sys.argv) > 1 else 8090).serve_forever()
