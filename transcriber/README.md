# Расшифровка голосовых

Служба переводит голосовое сообщение в текст. Модель Whisper работает на процессоре сервера.
Модель лежит в образе. Служба стоит в закрытой сети: выхода в интернет нет (D-043).
Ключ службы лежит в файле `.env`: `TRANSCRIBER_KEY`.

- `server.py` — служба. Адрес внутри Docker: `http://transcriber:8090`.
- `tests/` — тесты с поддельной моделью: `python -m unittest discover -s transcriber/tests`.
- `requirements.txt` — версии и хеши библиотек. Команда нового списка стоит в начале файла.
- Модель задаёт `WHISPER_MODEL` при сборке: `small`, `base` или `medium`.

Здесь нет кода CRM. Сервер CRM зовёт службу из `backend/apps/channels/transcribe.py`.
