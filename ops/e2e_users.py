"""Пользователи сквозной пробы в браузере (T04): 1 пользователь на каждую роль людей.

Запуск: docker compose exec -T backend python manage.py shell < ops/e2e_users.py
Пароль: E2E_PASSWORD или пароль пробы по умолчанию. В среде prod скрипт не работает.
"""

import os

from django.conf import settings

from apps.accounts.models import Role, User
from apps.accounts.service import GUIDE_CHAPTERS

if settings.APP_ENV == "prod":
    raise SystemExit("e2e_users: среда prod, пользователи пробы не создаются")

password = os.environ.get("E2E_PASSWORD", "Probe-E2e-2026")
for role in Role:
    if role == Role.AGENT:
        continue
    email = f"e2e-{role.value.replace('_', '-')}@example.kz"
    user = User.objects.filter(email=email).first() or User(email=email)
    user.role, user.is_active, user.first_name = role.value, True, f"Проба {role.label}"
    user.totp_token, user.totp_pending, user.totp_on, user.totp_step = "", "", None, 0
    # Обучение первого входа (T103) закрыло бы экран: его проходит своя проба, guide.spec.ts.
    user.guide = {chapter: "done" for chapter in GUIDE_CHAPTERS}
    user.set_password(password)
    user.save()
    print("e2e:", email, role.value)
