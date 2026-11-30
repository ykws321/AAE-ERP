# Расшифровка голосовых

Служба переводит голосовое сообщение в текст. Модель Whisper работает на процессоре сервера.
Звук не уходит из сети компании. Ключ службы лежит в файле `.env`: `TRANSCRIBER_KEY`.

- `server.py` — служба. Адрес внутри Docker: `http://transcriber:8090`.
- `tests/` — тесты с поддельной моделью: `python -m unittest discover -s transcriber/tests`.
- Модель задаёт `WHISPER_MODEL`: `small` (по умолчанию), `base` для слабого ПК, `medium` для сильного.

Здесь нет кода CRM. Сервер CRM зовёт службу из `backend/apps/channels/transcribe.py`.
