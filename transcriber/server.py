"""Служба расшифровки голосовых сообщений. Модель Whisper работает на процессоре сервера.

Запрос: POST /transcribe, тело — файл звука, заголовок Authorization: Bearer <TRANSCRIBER_KEY>.
Ответ: {"text": "...", "language": "ru", "seconds": 12.3}. Звук служба не хранит.
Модели лежат в образе. Служба работает без выхода в интернет.

Набор моделей задаёт WHISPER_MODEL (см. catalog.py). Основная модель определяет язык
среди языков компании (WHISPER_LANGUAGES). Язык со своей моделью расшифровывает она.
"""

import hmac
import json
import os
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import catalog

KEY = os.environ.get("TRANSCRIBER_KEY", "")
MODEL = os.environ.get("WHISPER_MODEL", "duo")
MODELS_DIR = os.environ.get("MODELS_DIR", "/models")
THREADS = int(os.environ.get("WHISPER_THREADS", "4"))
# Языки компании. Служба выбирает язык звука только из этого списка.
LANGUAGES = tuple(
    code.strip() for code in os.environ.get("WHISPER_LANGUAGES", "ru,kk").split(",") if code.strip()
)
RATE = 16000  # отсчётов звука в секунду после чтения файла
MAX_BYTES = 16 * 1024 * 1024
MAX_SECONDS = 300
# Границы времени. Сервер CRM ждёт ответ 100 секунд: ожидание и работа вместе короче.
MAX_WAIT = 15  # секунд ждать, пока идёт другая расшифровка
MAX_WORK = 80  # секунд работы на 1 сообщение
# Запрос службы заданий (заголовок X-Patient: 1) не держит экран: границы шире.
PATIENT_WAIT = 30
PATIENT_WORK = 420
# 1 проход без повторов: повтор с другой температурой умножает время в 6 раз на плохом звуке.
DECODE = {
    "beam_size": 1,
    "temperature": 0.0,
    "condition_on_previous_text": False,
    "vad_filter": True,
}
# Модель занимает процессор: служба расшифровывает 1 сообщение за раз.
LOCK = threading.Lock()
# Загруженные модели: {"main": модель, "<код языка>": модель}.
STATE = {"models": None}


class Refused(Exception):
    """Служба не расшифровала звук. code идёт в ответ."""

    def __init__(self, status: int, code: str):
        super().__init__(code)
        self.status, self.code = status, code


def load_models() -> dict:
    from faster_whisper import WhisperModel  # импорт долгий: он идёт при старте службы

    return {
        role: WhisperModel(
            f"{MODELS_DIR}/{name}",
            device="cpu",
            compute_type="int8",
            cpu_threads=THREADS,
            local_files_only=True,  # модели лежат в образе; сети у службы нет
        )
        for role, name in catalog.preset(MODEL).items()
    }


def decode(path: str):
    """Звук файла: массив отсчётов с частотой RATE."""
    from faster_whisper.audio import decode_audio

    return decode_audio(path, sampling_rate=RATE)


def silence():
    import numpy

    return numpy.zeros(RATE, dtype=numpy.float32)


def pick_language(main, audio) -> str | None:
    """Язык звука из списка языков компании. Пустой список: язык выбирает модель."""
    if not LANGUAGES:
        return None
    if len(LANGUAGES) == 1:
        return LANGUAGES[0]
    _language, _probability, scores = main.detect_language(audio)
    known = [(score, code) for code, score in scores if code in LANGUAGES]
    return max(known)[1] if known else LANGUAGES[0]


def read(models: dict, audio, deadline: float | None = None) -> tuple[str, str]:
    """Текст и язык звука. Язык со своей моделью расшифровывает она."""
    language = pick_language(models["main"], audio)
    model = models.get(language, models["main"])
    segments, info = model.transcribe(audio, language=language, **DECODE)
    parts = []
    for part in segments:  # модель отдаёт текст частями: граница времени идёт между ними
        if deadline is not None and time.monotonic() > deadline:
            raise Refused(422, "too_slow")
        parts.append(part.text.strip())
    return " ".join(parts).strip(), language or info.language


def warm() -> bool:
    """Загрузка моделей при старте: первый запрос не ждёт. Ошибка не роняет службу.

    Каждая модель читает 1 секунду тишины: служба здорова, когда модели готовы к работе.
    """
    with LOCK:
        if STATE["models"] is None:
            try:
                models = load_models()
                for role in models:
                    read({"main": models[role]}, silence())
                STATE["models"] = models
            except Exception as problem:
                print(f"model load failed: {type(problem).__name__}", file=sys.stderr, flush=True)
                return False
    return True


def transcribe(path: str, *, wait: float | None = None, work: float | None = None) -> dict:
    if not LOCK.acquire(timeout=MAX_WAIT if wait is None else wait):
        raise Refused(503, "busy")
    try:
        models = STATE["models"]
        if models is None:
            raise Refused(503, "no_model")
        deadline = time.monotonic() + (MAX_WORK if work is None else work)
        try:
            audio = decode(path)
            seconds = len(audio) / RATE
            if seconds > MAX_SECONDS:
                raise Refused(422, "audio_too_long")
            text, language = read(models, audio, deadline)
        except Refused:
            raise
        except Exception as problem:
            # В вывод идёт только вид ошибки. Звук и текст в вывод не идут.
            print(f"transcribe failed: {type(problem).__name__}", file=sys.stderr, flush=True)
            raise Refused(422, "bad_audio") from None
    finally:
        LOCK.release()
    return {"text": text, "language": language, "seconds": round(seconds, 1)}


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
                200, {"status": "ok", "model": MODEL, "loaded": bool(STATE["models"])}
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
            patient = self.headers.get("X-Patient") == "1"
            limits = {"wait": PATIENT_WAIT, "work": PATIENT_WORK} if patient else {}
            try:
                return self.answer(200, transcribe(file.name, **limits))
            except Refused as problem:
                return self.answer(problem.status, {"error": problem.code})


def serve(port: int) -> ThreadingHTTPServer:
    return ThreadingHTTPServer(("0.0.0.0", port), Handler)  # noqa: S104


if __name__ == "__main__":
    threading.Thread(target=warm, daemon=True).start()
    serve(int(sys.argv[1]) if len(sys.argv) > 1 else 8090).serve_forever()
