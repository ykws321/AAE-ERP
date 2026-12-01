"""Мутационная проверка защитных условий сервера.

Скрипт по очереди портит 1 условие в коде и запускает тесты.
Тесты должны упасть на каждой порче. Порча, которую тесты не заметили, — дыра в тестах.

Запуск из корня репозитория: python ops/mutation_check.py
Нужны uv и PostgreSQL, как для обычных тестов. Время: около 1 минуты.
Новое защитное условие в коде = новая строка в списке MUTATIONS.
"""

import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent / "backend"

# (файл, текст в коде, чем заменить)
MUTATIONS = [
    ("config/api.py", "    except DatabaseError:", "    except ZeroDivisionError:"),
    ("apps/accounts/views.py", "    if user.role == Role.AGENT:", "    if False:"),
    ("apps/accounts/views.py", ">= settings.LOGIN_FAILURE_LIMIT", "> settings.LOGIN_FAILURE_LIMIT"),
    ("apps/accounts/views.py", "    if last_success:\n        since = last_success\n", ""),
    ("apps/accounts/views.py", "created_at__gt=since\n", "created_at__gt=since - timedelta(days=1)\n"),
    (
        "apps/accounts/views.py",
        "failures.filter(ip__isnull=True) if ip is None else failures.filter(ip=ip)",
        "failures",
    ),
    ("apps/accounts/views.py", "data__email=email, ", ""),
    ("apps/accounts/permissions.py", "if section not in menu_for(request.user.role):", "if False:"),
    ("apps/accounts/permissions.py", "        wrapper.section = section\n", ""),
    ("apps/audit/service.py", "    if settings.TRUST_PROXY_HEADERS:", "    if True:"),
    ("apps/audit/api.py", "rows.filter(id__lt=before)", "rows"),
    ("apps/audit/admin.py", "return False", "return True"),
    ("config/settings.py", "DEBUG = APP_ENV == \"dev\"", "DEBUG = True"),
    # Заказы (S09): менеджер видит свои заказы, склад — без цен, отступление ждёт РОП.
    ("apps/orders/service.py", "    return rows.filter(owner=user)\n", "    return rows\n"),
    (
        "apps/orders/service.py",
        '    return has_action(user, "orders.work") or has_action(user, "orders.all")',
        "    return True",
    ),
    ("apps/orders/service.py", '        if "approval" in levels:', "        if False:"),
    # Представления разделов (D-074): счётчики «Мои заказы» и «Диалоги», отсрочка в строке списка.
    ("apps/orders/service.py", '"mine": rows.filter(owner=user).count(),', '"mine": rows.count(),'),
    (
        "apps/orders/service.py",
        '        "docs": order.docs,\n        "deferral_days": order.deferral_days,\n',
        '        "docs": order.docs,\n        "deferral_days": 0,\n',
    ),
    ("apps/channels/service.py", "unread__gt=0).count()", "unread__gte=0).count()"),
    (
        "apps/channels/service.py",
        "Dialog.objects.filter(channel__in=visible_channels(user), unread__gt=0)",
        "Dialog.objects.filter(unread__gt=0)",
    ),
    # Журнал действий (S37): группа по модулю, сотрудник, границы периода.
    ("apps/audit/api.py", 'Q(action__startswith=f"{name}.")', "Q(action__startswith=name)"),
    ("apps/audit/api.py", "rows = rows.filter(actor_email=filters.actor)", "pass"),
    ("apps/audit/api.py", "created_at__date__lte=filters.day_to", "created_at__date__lt=filters.day_to"),
    ("apps/audit/api.py", "created_at__date__gte=filters.day_from", "created_at__date__gt=filters.day_from"),
    # Склад (S38): «товара нет» не пускает сборку и отгрузку; сборка снимается.
    (
        "apps/orders/service.py",
        "            if order.lines.filter(missing=True).exists():\n"
        '                raise ApiProblem(409, "missing_lines")\n'
        "            order.packed_at",
        "            order.packed_at",
    ),
    (
        "apps/orders/service.py",
        "        _stage(order, Stage.SHIPMENT)\n"
        "        if order.lines.filter(missing=True).exists():\n"
        '            raise ApiProblem(409, "missing_lines")\n',
        "        _stage(order, Stage.SHIPMENT)\n",
    ),
    ("apps/orders/service.py", '"pick": waiting.filter(packed_at=None),', '"pick": waiting,'),
    ("apps/orders/service.py", "        if missing and order.packed_at:", "        if False:"),
    # Отчёты (S39): границы сроков долга, классы ABC, ожидание ответа, права панелей.
    ("apps/reports/metrics.py", "    if days <= 30:", "    if days < 30:"),
    ("apps/reports/metrics.py", "if before < limit)", "if before <= limit)"),
    ("apps/reports/metrics.py", "waiting.setdefault(dialog, row)", "waiting[dialog] = row"),
    ("apps/reports/metrics.py", 'HUMAN = ("phone", "system")', 'HUMAN = ("phone", "system", "agent")'),
    ("apps/reports/service.py", '"debts": {Role.DIRECTOR,', '"debts": {Role.SALES_HEAD, Role.DIRECTOR,'),
    ("apps/reports/service.py", "    if start > end or", "    if False or"),
]


def run_tests() -> bool:
    result = subprocess.run(
        ["uv", "run", "pytest", "-q", "-x", "-p", "no:cacheprovider"],
        cwd=BACKEND,
        capture_output=True,
        text=True,
    )
    return result.returncode == 0


def main() -> int:
    if not run_tests():
        print("STOP: tests fail before any mutation. Fix the tests first.")
        return 2
    bad = 0
    for path, old, new in MUTATIONS:
        target = BACKEND / path
        source = target.read_text(encoding="utf-8")
        if old not in source:
            print(f"STALE     {path}: text not found: {old[:50]!r}")
            bad += 1
            continue
        target.write_text(source.replace(old, new), encoding="utf-8")
        try:
            survived = run_tests()
        finally:
            target.write_text(source, encoding="utf-8")
        print(f"{'SURVIVED' if survived else 'killed  '}  {path}: {old[:50]!r}")
        bad += 1 if survived else 0
    print(f"Mutations: {len(MUTATIONS)}. Problems: {bad}.")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
