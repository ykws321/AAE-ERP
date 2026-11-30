"""Служба расшифровки с поддельной моделью: ключ, размер, длина звука, ошибка модели."""

import json
import sys
import threading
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

    def transcribe(self, path, **options):
        self.files.append((Path(path).read_bytes(), options))
        if self.fail:
            raise ValueError("no audio stream")
        parts = [SimpleNamespace(text=" Здравствуйте, "), SimpleNamespace(text="нужна глазурь. ")]
        return iter(parts), SimpleNamespace(language="ru", duration=self.duration)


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
        self.assertTrue(options["vad_filter"])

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

    def test_health(self):
        with urllib.request.urlopen(self.url + "/health", timeout=10) as response:
            body = json.loads(response.read())
        self.assertEqual(body["status"], "ok")
        self.assertTrue(body["loaded"])


if __name__ == "__main__":
    unittest.main()
