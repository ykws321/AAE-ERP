"""Проверка при сборке образа: библиотека расшифровки читает звук.

Несовместимая версия библиотеки av роняет сборку здесь, а не первую расшифровку в работе.
"""

import math
import struct
import wave

from faster_whisper.audio import decode_audio

PATH = "/tmp/selfcheck.wav"  # noqa: S108
with wave.open(PATH, "wb") as sound:
    sound.setnchannels(1)
    sound.setsampwidth(2)
    sound.setframerate(16000)
    sound.writeframes(
        b"".join(struct.pack("<h", int(8000 * math.sin(i / 6))) for i in range(8000))
    )
samples = decode_audio(PATH)
assert len(samples) == 8000, len(samples)
print("selfcheck ok")
