"""Служба расшифровки с поддельной моделью: ключ, размер, длина звука, время работы, очередь."""

import json
import sys
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server  # noqa: E402


class FakeModel:
    def __init__(self):
        self.duration = 12.34
        self.fail = False
        self.files = []
        self.clock = None  # список: время, которое «тратит» модель на каждую часть текста

    def transcribe(self, path, **options):
        self.files.append((Path(path).read_bytes(), options))
        if self.fail:
            raise ValueError("no audio stream")
        parts = [SimpleNamespace(text=" Здравствуйте, "), SimpleNamespace(text="нужна глазурь. ")]
        return self.speak(parts), SimpleNamespace(language="ru", duration=self.duration)

    def speak(self, parts):
        for part in parts:
            if self.clock:
                server.time.sleep(self.clock.pop(0))
            yield part


class FakeTime:
    """Часы теста: sleep двигает время без ожидания."""

    def __init__(self):
        self.now = 1000.0

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class ServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        server.KEY = "test-key"
        cls.model = FakeModel()
        server.STATE["model"] = cls.model
        cls.httpd = server.serve(0)
        cls.url = f"http://127.0.0.1:{cls.httpd.server_address[1]}"
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()

    def post(self, body=b"audio-bytes", key="test-key", path="/transcribe"):
        headers = {"Authorization": f"Bearer {key}"} if key is not None else {}
        request = urllib.request.Request(self.url + path, data=body, method="POST", headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as problem:
            return problem.code, json.loads(problem.read())

    def test_good_audio_gives_text(self):
        self.model.fail, self.model.duration = False, 12.34
        status, body = self.post()
        self.assertEqual(status, 200)
        self.assertEqual(body, {"text": "Здравствуйте, нужна глазурь.", "language": "ru",
                                "seconds": 12.3})  # fmt: skip
        sent, options = self.model.files[-1]
        self.assertEqual(sent, b"audio-bytes")
        # Настройки держат время работы в границах: 1 проход, без повторов с другой температурой.
        self.assertEqual(options, {"beam_size": 1, "temperature": 0.0, "vad_filter": True,
                                   "condition_on_previous_text": False})  # fmt: skip

    def test_key_is_required(self):
        before = len(self.model.files)
        for key in (None, "", "wrong"):
            self.assertEqual(self.post(key=key), (401, {"error": "unauthorized"}))
        server.KEY = ""
        try:
            self.assertEqual(self.post(key="")[0], 401)  # пустой ключ в настройках закрывает службу
        finally:
            server.KEY = "test-key"
        self.assertEqual(len(self.model.files), before)

    def test_size_length_and_bad_audio(self):
        self.assertEqual(self.post(body=b""), (422, {"error": "bad_audio"}))
        limit, server.MAX_BYTES = server.MAX_BYTES, 4
        try:
            self.assertEqual(self.post(body=b"12345"), (413, {"error": "audio_too_big"}))
        finally:
            server.MAX_BYTES = limit
        self.model.duration = server.MAX_SECONDS + 1
        self.assertEqual(self.post(), (422, {"error": "audio_too_long"}))
        self.model.duration, self.model.fail = 5, True
        self.assertEqual(self.post(), (422, {"error": "bad_audio"}))
        self.model.fail = False
        self.assertEqual(self.post(path="/other")[0], 404)

    def test_slow_audio_stops_at_the_work_limit(self):
        clock, real = FakeTime(), server.time
        server.time = clock
        try:
            self.model.fail, self.model.duration = False, 60
            self.model.clock = [server.MAX_WORK - 1, 0.5]  # обе части пришли до границы
            self.assertEqual(self.post()[0], 200)
            self.model.clock = [1, server.MAX_WORK]  # вторая часть пришла после границы
            self.assertEqual(self.post(), (422, {"error": "too_slow"}))
        finally:
            server.time, self.model.clock = real, None

    def test_busy_service_answers_at_once(self):
        wait, server.MAX_WAIT = server.MAX_WAIT, 0.05
        before = len(self.model.files)
        try:
            with server.LOCK:  # идёт другая расшифровка
                started = time.monotonic()
                self.assertEqual(self.post(), (503, {"error": "busy"}))
                self.assertLess(time.monotonic() - started, 2)  # служба ждёт MAX_WAIT, не дольше
            self.assertEqual(len(self.model.files), before)
            self.assertEqual(self.post()[0], 200)  # замок свободен после отказа
        finally:
            server.MAX_WAIT = wait

    def test_warm_loads_the_model_once(self):
        loads, real, model = [], server.load_model, server.STATE["model"]
        server.load_model = lambda: loads.append(1) or model
        try:
            server.STATE["model"] = None
            self.assertTrue(server.warm())
            self.assertIs(server.STATE["model"], model)
            self.assertTrue(server.warm())
            self.assertEqual(loads, [1])
            server.STATE["model"] = None

            def broken():
                raise OSError("no model files")

            server.load_model = broken
            self.assertFalse(server.warm())  # ошибка загрузки не роняет службу
            self.assertEqual(self.post(), (503, {"error": "no_model"}))
        finally:
            server.load_model, server.STATE["model"] = real, model

    def test_health(self):
        with urllib.request.urlopen(self.url + "/health", timeout=10) as response:
            body = json.loads(response.read())
        self.assertEqual(body["status"], "ok")
        self.assertTrue(body["loaded"])


if __name__ == "__main__":
    unittest.main()
