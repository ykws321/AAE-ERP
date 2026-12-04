"""Служба расшифровки с поддельными моделями: ключ, размер, длина, язык, время, очередь."""

import json
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import catalog  # noqa: E402
import fetch_models  # noqa: E402
import server  # noqa: E402


class FakeAudio:
    """Звук теста: байты файла и длина в секундах."""

    def __init__(self, data: bytes, seconds: float):
        self.data, self.seconds = data, seconds

    def __len__(self):
        return int(self.seconds * server.RATE)


class FakeModel:
    def __init__(self, name="main"):
        self.name = name
        self.fail = False
        self.calls = []  # (звук, настройки) каждой расшифровки
        self.detected = 0
        self.scores = [("ru", 0.9), ("kk", 0.05), ("en", 0.05)]
        self.clock = None  # список: время, которое «тратит» модель на каждую часть текста

    def detect_language(self, audio):
        self.detected += 1
        return self.scores[0][0], self.scores[0][1], self.scores

    def transcribe(self, audio, **options):
        self.calls.append((audio, options))
        if self.fail:
            raise ValueError("no audio stream")
        parts = [SimpleNamespace(text=" Здравствуйте, "), SimpleNamespace(text="нужна глазурь. ")]
        return self.speak(parts), SimpleNamespace(language="en")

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
        cls.real = (server.decode, server.silence, server.LANGUAGES)
        cls.httpd = server.serve(0)
        cls.url = f"http://127.0.0.1:{cls.httpd.server_address[1]}"
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        server.decode, server.silence, server.LANGUAGES = cls.real

    def setUp(self):
        self.seconds = 12.34
        self.model, self.kazakh = FakeModel(), FakeModel("kk")
        server.STATE.update(models={"main": self.model, "kk": self.kazakh}, used=0.0)
        server.LANGUAGES = ("ru", "kk")
        server.decode = lambda path: FakeAudio(Path(path).read_bytes(), self.seconds)
        server.silence = lambda: FakeAudio(b"", 1)

    def post(self, body=b"audio-bytes", key="test-key", path="/transcribe", headers=None):
        headers = dict(headers or {})
        if key is not None:
            headers["Authorization"] = f"Bearer {key}"
        request = urllib.request.Request(self.url + path, data=body, method="POST", headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as problem:
            return problem.code, json.loads(problem.read())

    def test_good_audio_gives_text(self):
        status, body = self.post()
        self.assertEqual(status, 200)
        self.assertEqual(body, {"text": "Здравствуйте, нужна глазурь.", "language": "ru",
                                "seconds": 12.3})  # fmt: skip
        audio, options = self.model.calls[-1]
        self.assertEqual(audio.data, b"audio-bytes")
        # Настройки держат время работы в границах: 1 проход, без повторов с другой температурой.
        wanted = {"beam_size": 1, "temperature": 0.0, "vad_filter": True, "language": "ru"}
        self.assertEqual(options, {**wanted, "condition_on_previous_text": False})
        self.assertEqual(self.kazakh.calls, [])

    def test_language_with_its_own_model_goes_to_it(self):
        self.model.scores = [("kk", 0.7), ("ru", 0.2), ("tr", 0.1)]
        status, body = self.post()
        self.assertEqual((status, body["language"]), (200, "kk"))
        self.assertEqual(self.model.calls, [])  # основная модель только определила язык
        self.assertEqual(self.kazakh.calls[-1][1]["language"], "kk")
        self.assertEqual((self.model.detected, self.kazakh.detected), (1, 0))

    def test_language_comes_only_from_the_company_list(self):
        # Модель назвала азербайджанский. Из языков компании ближе казахский.
        self.model.scores = [("az", 0.5), ("kk", 0.3), ("ru", 0.2)]
        self.assertEqual(self.post()[1]["language"], "kk")
        self.model.scores = [("az", 0.6), ("ru", 0.3), ("kk", 0.1)]
        self.assertEqual(self.post()[1]["language"], "ru")
        self.model.scores = [("az", 0.9), ("lt", 0.1)]  # языков компании в ответе модели нет
        self.assertEqual(self.post()[1]["language"], "ru")
        server.LANGUAGES = ("kk",)  # 1 язык: определять нечего
        before = self.model.detected
        self.assertEqual(self.post()[1]["language"], "kk")
        self.assertEqual(self.model.detected, before)
        server.LANGUAGES = ()  # список пуст: язык выбирает модель
        self.assertEqual(self.post()[1]["language"], "en")
        self.assertEqual(self.model.calls[-1][1]["language"], None)
        self.assertEqual(self.model.detected, before)

    def test_one_model_reads_every_language(self):
        server.STATE["models"] = {"main": self.model}
        self.model.scores = [("kk", 0.8), ("ru", 0.2)]
        self.assertEqual(self.post()[1]["language"], "kk")
        self.assertEqual(self.model.calls[-1][1]["language"], "kk")

    def test_key_is_required(self):
        for key in (None, "", "wrong"):
            self.assertEqual(self.post(key=key), (401, {"error": "unauthorized"}))
        server.KEY = ""
        try:
            self.assertEqual(self.post(key="")[0], 401)  # пустой ключ в настройках закрывает службу
        finally:
            server.KEY = "test-key"
        self.assertEqual(self.model.calls, [])

    def test_size_length_and_bad_audio(self):
        self.assertEqual(self.post(body=b""), (422, {"error": "bad_audio"}))
        limit, server.MAX_BYTES = server.MAX_BYTES, 4
        try:
            self.assertEqual(self.post(body=b"12345"), (413, {"error": "audio_too_big"}))
        finally:
            server.MAX_BYTES = limit
        self.seconds = server.MAX_SECONDS
        self.assertEqual(self.post()[0], 200)
        self.seconds = server.MAX_SECONDS + 1
        self.assertEqual(self.post(), (422, {"error": "audio_too_long"}))
        self.assertEqual(self.model.detected, 1)  # длинный звук модель не трогает
        self.seconds, self.model.fail = 5, True
        self.assertEqual(self.post(), (422, {"error": "bad_audio"}))
        self.model.fail = False

        def broken(path):
            raise ValueError("не звук")

        server.decode = broken
        self.assertEqual(self.post(), (422, {"error": "bad_audio"}))
        self.assertEqual(self.post(path="/other")[0], 404)

    def test_slow_audio_stops_at_the_work_limit(self):
        clock, real = FakeTime(), server.time
        server.time = clock
        try:
            self.model.clock = [server.MAX_WORK - 1, 0.5]  # обе части пришли до границы
            self.assertEqual(self.post()[0], 200)
            self.model.clock = [1, server.MAX_WORK]  # вторая часть пришла после границы
            self.assertEqual(self.post(), (422, {"error": "too_slow"}))
            # Служба заданий не держит экран: её граница шире.
            self.model.clock = [1, server.MAX_WORK]
            self.assertEqual(self.post(headers={"X-Patient": "1"})[0], 200)
            self.model.clock = [1, server.PATIENT_WORK]
            self.assertEqual(self.post(headers={"X-Patient": "1"})[1], {"error": "too_slow"})
            self.model.clock = [1, server.MAX_WORK]
            self.assertEqual(self.post(headers={"X-Patient": "0"})[1], {"error": "too_slow"})
        finally:
            server.time = real

    def test_busy_service_answers_at_once(self):
        saved = (server.MAX_WAIT, server.PATIENT_WAIT)
        server.MAX_WAIT, server.PATIENT_WAIT = 0.05, 0.6
        try:
            with server.LOCK:  # идёт другая расшифровка
                started = time.monotonic()
                self.assertEqual(self.post(), (503, {"error": "busy"}))
                quick = time.monotonic() - started
                self.assertEqual(self.post(headers={"X-Patient": "1"}), (503, {"error": "busy"}))
                patient = time.monotonic() - started - quick
            self.assertLess(quick, 0.5)  # служба ждёт MAX_WAIT, не дольше
            self.assertGreaterEqual(patient, 0.6)  # служба заданий ждёт дольше
            self.assertEqual(self.model.calls, [])
            self.assertEqual(self.post()[0], 200)  # замок свободен после отказа
        finally:
            server.MAX_WAIT, server.PATIENT_WAIT = saved

    def test_warm_loads_and_primes_each_model_once(self):
        loads, real = [], server.load_models
        models = {"main": self.model, "kk": self.kazakh}
        server.load_models = lambda: loads.append(1) or models
        try:
            server.STATE["models"] = None
            self.assertTrue(server.warm())
            self.assertIs(server.STATE["models"], models)
            # Каждая модель прочитала тишину: служба здорова, когда модели готовы к работе.
            self.assertEqual([len(self.model.calls), len(self.kazakh.calls)], [1, 1])
            self.assertTrue(server.warm())
            self.assertEqual(loads, [1])

            server.STATE["models"] = None
            self.kazakh.fail = True  # модель загружена, но не читает звук
            self.assertFalse(server.warm())
            self.assertIsNone(server.STATE["models"])

            def broken():
                raise OSError("no model files")

            server.load_models = broken
            self.assertFalse(server.warm())  # ошибка загрузки не роняет службу
            self.assertEqual(self.post(), (503, {"error": "no_model"}))
        finally:
            server.load_models = real

    def health(self):
        with urllib.request.urlopen(self.url + "/health", timeout=10) as response:
            return json.loads(response.read())

    def test_health(self):
        server.STATE["ready"] = True
        wanted = {"status": "ok", "model": server.MODEL, "loaded": True, "ready": True}
        self.assertEqual(self.health(), wanted)
        # Модели выгружены после простоя: служба здорова, модели загрузятся к следующему звуку.
        server.STATE["models"] = None
        self.assertEqual(self.health(), {**wanted, "loaded": False})
        server.STATE["ready"] = False  # модели ни разу не прочитали звук: служба не готова
        self.assertFalse(self.health()["ready"])

    def test_idle_models_leave_memory_and_come_back(self):
        loads, frees = [], []
        real = (server.load_models, server.IDLE_SECONDS, server.time, server.return_memory)
        models = {"main": self.model, "kk": self.kazakh}
        server.load_models = lambda: loads.append(1) or models
        server.return_memory = lambda: frees.append(1)
        clock = server.time = FakeTime()
        server.IDLE_SECONDS = 600
        try:
            self.assertEqual(self.post()[0], 200)  # модели в памяти: загрузки нет
            self.assertEqual(loads, [])
            clock.now += 599
            self.assertFalse(server.release_idle())  # простой короче границы
            clock.now += 1
            with server.LOCK:  # идёт расшифровка: модели не трогаем
                self.assertFalse(server.release_idle())
            self.assertTrue(server.release_idle())
            self.assertIsNone(server.STATE["models"])
            self.assertEqual(frees, [1])  # память ушла системе, а не осталась у процесса
            self.assertFalse(server.release_idle())  # выгружать уже нечего

            self.assertEqual(self.post()[0], 200)  # следующий звук загружает модели снова
            self.assertEqual(loads, [1])
            self.assertIs(server.STATE["models"], models)
            clock.now += 599
            self.assertFalse(server.release_idle())  # время простоя идёт от последнего звука

            server.IDLE_SECONDS = 0  # 0: модели всегда в памяти
            clock.now += 10**6
            self.assertFalse(server.release_idle())
            self.assertIs(server.STATE["models"], models)
        finally:
            server.load_models, server.IDLE_SECONDS, server.time, server.return_memory = real


class CatalogTest(unittest.TestCase):
    def test_every_preset_names_pinned_models(self):
        for name, roles in catalog.PRESETS.items():
            self.assertIn("main", roles, name)
            for model in roles.values():
                repo, revision, digest = catalog.SOURCES[model]
                self.assertRegex(repo, r"^[\w.-]+/[\w.-]+$")
                self.assertRegex(revision, r"^[0-9a-f]{40}$")  # версия закреплена, не «main»
                self.assertRegex(digest, r"^[0-9a-f]{64}$")
        self.assertIn(server.MODEL, catalog.PRESETS)  # набор по умолчанию существует
        with self.assertRaises(SystemExit):
            catalog.preset("no-such-set")
        # Шаг сборки читает те же данные: модели набора duo и отказ на неизвестный набор.
        self.assertEqual(fetch_models.names("duo"), ["kk-turbo", "turbo"])
        self.assertEqual(fetch_models.names("small"), ["small"])
        with self.assertRaises(SystemExit):
            fetch_models.names("no-such-set")

    def test_model_file_must_match_its_hash(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "model.bin"
            path.write_bytes(b"weights")
            good = "b0a8adc4ea9bd4b6bd4d2bbd4a1d2bf5f0b4bd6c3a8c4a4d3e2f1b0a9c8d7e6f"
            self.assertNotEqual(fetch_models.digest(path), good)
            with self.assertRaises(SystemExit):
                fetch_models.check(Path(folder), good)
            fetch_models.check(Path(folder), fetch_models.digest(path))  # верный хеш проходит


if __name__ == "__main__":
    unittest.main()
