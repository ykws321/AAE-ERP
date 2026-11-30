"""Проверка при сборке образа: модель лежит в образе и читает звук без сети.

Несовместимая версия библиотеки или пустая папка модели роняет сборку здесь,
а не первую расшифровку в работе.
"""

import math
import struct
import wave

import server

PATH = "/tmp/selfcheck.wav"  # noqa: S108
with wave.open(PATH, "wb") as sound:
    sound.setnchannels(1)
    sound.setsampwidth(2)
    sound.setframerate(16000)
    sound.writeframes(
        b"".join(struct.pack("<h", int(8000 * math.sin(i / 6))) for i in range(16000))
    )
assert server.warm(), "модель не загружена"
answer = server.transcribe(PATH)
assert answer["seconds"] == 1.0, answer
print("selfcheck ok:", server.MODEL, answer["seconds"])
