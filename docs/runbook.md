# Запуск и обслуживание

Документ имеет 4 части: разработка, проба в Docker, сервер, первый пользователь.

## Часть 1. Разработка на своём компьютере (Windows)

Нужны 4 программы: Git, uv, Node.js 22 или новее, PostgreSQL 17.

1. Поставьте программы. Пример для Scoop:
   ```
   scoop install git uv nodejs-lts postgresql
   ```
2. Создайте базу и пользователя базы. Откройте `psql -U postgres` и выполните:
   ```
   CREATE ROLE aae LOGIN PASSWORD 'aae' CREATEDB;
   CREATE DATABASE aae_crm OWNER aae;
   ```
   Эти значения годятся только для среды `dev`.
3. Запустите сервер:
   ```
   cd backend
   uv sync
   uv run python manage.py migrate
   uv run python manage.py runserver
   ```
4. В другом окне запустите веб-приложение:
   ```
   cd web
   npm install
   npm run dev
   ```
5. Откройте `http://localhost:5173`.

Файл `.env` для разработки не нужен. Сервер сам берёт значения среды `dev`.

## Часть 2. Проба всей системы в Docker

Связка проверена в CI 30 ноября 2026 года: задание `compose` собирает образы, запускает 3 контейнера и открывает экран через Caddy. На компьютере с Windows и на сервере с доменом связка ещё не запускалась.

Нужен Docker Desktop.

1. Скопируйте `.env.example` в `.env`.
2. Задайте `SECRET_KEY` и `DB_PASSWORD` в файле `.env`.
3. Запустите:
   ```
   docker compose up -d --build --wait
   ```
4. Откройте `http://localhost`.
5. Остановка: `docker compose down`. Данные базы остаются в томе `db_data`.

## Часть 3. Сервер с доменом

1. Направьте запись домена на адрес сервера.
2. В файле `.env` на сервере задайте:
   ```
   APP_ENV=prod
   SITE_ADDRESS=crm.example.kz
   ALLOWED_HOSTS=crm.example.kz
   ```
   Строку `COOKIE_SECURE=false` удалите.
3. Запустите `docker compose up -d --build --wait`. Caddy сам получит сертификат HTTPS.
4. Обновление: `git pull`, затем та же команда запуска.

Резервные копии ещё не настроены: задача T03 в `registry/queue.csv`. Не начинайте пилот без этой задачи.

## Часть 4. Первый пользователь

Первый пользователь — владелец платформы. Команда спросит почту и пароль.

- Разработка: `cd backend && uv run python manage.py createsuperuser`
- Docker: `docker compose exec backend python manage.py createsuperuser`

Остальных пользователей владелец платформы создаёт в консоли: `/admin/`, раздел «Пользователи». Роль задаёт меню человека.

## Установка значка на компьютер и телефон

1. Откройте адрес системы в Chrome или Edge.
2. Компьютер: нажмите значок установки в строке адреса.
3. Телефон: откройте меню браузера и выберите «Добавить на главный экран».

Установка работает по HTTPS и на адресе `localhost`.
