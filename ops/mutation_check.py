"""Мутационная проверка защитных условий сервера.

Скрипт по очереди портит 1 условие в коде и запускает тесты.
Тесты должны упасть на каждой порче. Порча, которую тесты не заметили, — дыра в тестах.

Запуск из корня репозитория: python ops/mutation_check.py
Нужны uv и PostgreSQL, как для обычных тестов. На каждую порчу идёт прогон всех тестов: это часы.
Пока сценарий работает, файлы backend меняются: другие тесты в это время не запускайте.
Новое защитное условие в коде = новая строка в списке MUTATIONS.
"""

import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent / "backend"

# (файл, текст в коде, чем заменить)
MUTATIONS = [
    ("apps/channels/api.py", "@not_in_view\n", ""),
    # «Смотреть как» (S96): запись закрыта и по методу, и базой; право живое, срок конечен.
    ("apps/accounts/viewing.py", "if not reads or request", "if request"),
    ("apps/accounts/viewing.py", " and request.path in COUNTS)", ")"),
    ("apps/accounts/viewing.py", 'request.method == "POST" and request.path', "request.path"),
    (
        "apps/accounts/viewing.py",
        '"/api/v1/campaigns/preview")',
        '"/api/v1/campaigns/preview", "/api/v1/site/preview")',
    ),
    ("apps/accounts/viewing.py", " or request.path.startswith(CLOSED):", ":"),
    ("apps/accounts/viewing.py", 'cursor.execute("SET TRANSACTION READ ONLY")', "pass"),
    (
        "apps/accounts/viewing.py",
        "return _refuse() if isinstance(problem, InternalError) and refused",
        "return _refuse() if isinstance(problem, InternalError)",
    ),
    ("apps/accounts/viewing.py", "timezone.now() >= _until(view) or not may", "not may"),
    ("apps/accounts/viewing.py", " or not may(view.viewer, view.target)", ""),
    ("apps/accounts/viewing.py", "record(**row, actor=viewer, request=request)", "pass"),
    ("apps/agent/service.py", 'if getattr(user, "viewed", False):', "if False:"),
    (
        "apps/channels/transcribe.py",
        "VoicePolicy.objects.filter(pk=1).first() or VoicePolicy(pk=1)",
        "VoicePolicy.objects.get_or_create(pk=1)[0]",
    ),
    ("apps/accounts/viewing.py", "        and not beyond(viewer, target)\n", ""),
    ("apps/accounts/viewing.py", "        and target.is_active\n", ""),
    ("apps/accounts/service.py", "    if not check_code(actor, code):", "    if False:"),
    ("apps/accounts/admin.py", "        if not obj.is_active:", "        if False:"),
    (
        "apps/accounts/management/commands/reset_second_factor.py",
        "        sessions.end(user)",
        "        pass",
    ),
    # Входы (S95): простой закрывает экран, действие его не открывает, чужой вход не закрыть.
    (
        "apps/accounts/sessions.py",
        "            elif is_locked(row) and not request.path.startswith(OPEN):",
        "            elif False:",
    ),
    (
        "apps/accounts/sessions.py",
        "LoginSession.objects.filter(pk=row.pk, locked_at=None).update",
        "LoginSession.objects.filter(pk=row.pk).update",
    ),
    (
        "apps/accounts/sessions.py",
        "    if is_locked(row):\n        _lock(row, request)\n",
        "    if False:\n        _lock(row, request)\n",
    ),
    (
        "apps/accounts/sessions.py",
        "return rows.filter(ended_at=None, active_at__gt=since)",
        "return rows.filter(active_at__gt=since)",
    ),
    ("apps/accounts/sessions.py", "    request.session.modified = True  # срок", "    # срок"),
    (
        "apps/accounts/service.py",
        'raise ApiProblem(403, "forbidden")\n    with transaction.atomic():\n        return',
        "pass\n    with transaction.atomic():\n        return",
    ),
    ("apps/accounts/views.py", "    if tries >= CODE_TRIES:", "    if False:"),
    ("apps/accounts/service.py", "        sessions.end(user, keep=current_id)\n", ""),
    # Подсказки спроса (S80): слабый признак — не пара, чужой вопрос не виден, похожее — не то.
    ("apps/demand/hints.py", "len(was) >= 2 and min(now) > max(was)", "min(now) > max(was)"),
    ("apps/demand/hints.py", "min(now) > max(was) and new not in", "new not in"),
    ("apps/demand/hints.py", "count / docs[pair[0]] >= TOGETHER_SHARE", "True"),
    ("apps/demand/hints.py", "found[0] if exact else None, True", "found[0], True"),
    (
        "apps/demand/service.py",
        "state=Ask.State.NEW, message__dialog__in=channels.dialog_ids(user)",
        "state=Ask.State.NEW",
    ),
    (
        "apps/demand/hints.py",
        "kind=Pair.Kind.TOGETHER, state=Pair.State.ACCEPTED, product_id__in=inside",
        "kind=Pair.Kind.TOGETHER, product_id__in=inside",
    ),
    # Разделы человека (S97): убранный раздел закрыт, роль — максимум, ведёт только владелец.
    (
        "apps/accounts/permissions.py",
        "return role_sections(user) - sections_off(user) if",
        "return role_sections(user) if",
    ),
    (
        "apps/accounts/permissions.py",
        "    if not sections_for(action) & sections_of(user):\n        return False\n",
        "",
    ),
    (
        "apps/accounts/permissions.py",
        "return bool(removed & sections_of(user)) or any(",
        "return any(",
    ),
    (
        "apps/accounts/permissions.py",
        " or any(has_action(user, code) for code in lost)",
        "",
    ),
    (
        "apps/accounts/permissions.py",
        "removed = sections_off(actor) | (SECTIONS.get(actor.role, set()) - sections_of(actor))",
        "removed = sections_off(actor)",
    ),
    (
        "apps/accounts/service.py",
        'if "role" in done or (active and not user.is_active):',
        'if "role" in done:',
    ),
    ("apps/reports/service.py", '    if "reports" not in sections_of(user):', "    if False:"),
    (
        "apps/summary/service.py",
        'return user.role in HEADS and "reports" in sections_of(user)',
        "return user.role in HEADS",
    ),
    (
        "apps/accounts/service.py",
        '    if actor.role != OWNER:\n        raise ApiProblem(403, "forbidden")\n'
        "    user = _target(actor, user_id)\n",
        "    user = _target(actor, user_id)\n",
    ),
    ("apps/accounts/service.py", "    if user.role in (OWNER, Role.AGENT):", "    if False:"),
    ("apps/accounts/service.py", "        if code not in most:\n", "        if False:\n"),
    (
        "apps/accounts/service.py",
        "            if not most - off - {code}:",
        "            if False:",
    ),
    # Файл Instagram только с хостов Meta (T41): проверка хоста и перенаправления.
    (
        "apps/channels/instagram.py",
        '        and any(host == name or host.endswith("." + name) for name in FILE_HOSTS)\n',
        "\n",
    ),
    ("apps/channels/instagram.py", "        if not meta_file(newurl):", "        if False:"),
    # Расшифровка по кнопке (T30): задание вместо ожидания службы; причина отказа в сообщении.
    (
        "apps/channels/service.py",
        "    if not jobs.alive():\n        raise ApiProblem(503",
        "    if False:\n        raise ApiProblem(503",
    ),
    (
        "apps/channels/service.py",
        "        message.transcript_error = code\n"
        '        message.save(update_fields=["transcript_error"])\n',
        "",
    ),
    # Накладная без связи — ближайший заказ (T44): ничья не даёт пары ни с одной стороны.
    (
        "apps/payments/service.py",
        "        if any(i == index for i, _ in rivals):",
        "        if False:",
    ),
    (
        "apps/payments/service.py",
        "        elif any(k == key for _, k in rivals):",
        "        elif False:",
    ),
    ("apps/payments/service.py", "        and _gap(order, sale) <= NEAR_DAYS\n", "\n"),
    ("config/api.py", "    except DatabaseError:", "    except ZeroDivisionError:"),
    ("apps/accounts/views.py", "    if user.role == Role.AGENT:", "    if False:"),
    (
        "apps/accounts/service.py",
        "if count >= settings.LOGIN_FAILURE_LIMIT}",
        "if count > settings.LOGIN_FAILURE_LIMIT}",
    ),
    (
        "apps/accounts/service.py",
        ' for row in failures if row["created_at"] > fresh)',
        " for row in failures)",
    ),
    (
        "apps/accounts/service.py",
        'return "too_many_attempts" if ip in state["held"] else None',
        'return "too_many_attempts" if state["held"] else None',
    ),
    (
        "apps/accounts/service.py",
        'elif row["action"] == "auth.login_failed" and row["data"].get("email") == email:',
        'elif row["action"] == "auth.login_failed":',
    ),
    (
        "apps/accounts/permissions.py",
        "        wrapper.section = sections[0] if len(sections) == 1 else sections\n",
        "",
    ),
    ("apps/audit/service.py", "    if settings.TRUST_PROXY_HEADERS:", "    if True:"),
    ("apps/audit/api.py", "rows.filter(id__lt=filters.before)", "rows"),
    ("apps/audit/admin.py", "return False", "return True"),
    ("config/settings.py", 'DEBUG = APP_ENV == "dev"', "DEBUG = True"),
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
        "visible_dialogs(user).filter(unread__gt=0)",
        "Dialog.objects.filter(unread__gt=0)",
    ),
    # Журнал (D-238): имя и поиск — только по записям, которые человеку открыты.
    (
        "apps/audit/service.py",
        "if seen is not EVERYONE and not seen & sections_of(user):",
        "if False:",
    ),
    ("apps/audit/service.py", "rows(user) if rows else model", "model"),
    (
        "apps/orders/service.py",
        'clients.with_phone(text) if "clients" in sections_of(user) else None',
        "clients.with_phone(text)",
    ),
    # Журнал действий (S37): группа по модулю, сотрудник, границы периода.
    ("apps/audit/api.py", 'Q(action__startswith=f"{name}.")', "Q(action__startswith=name)"),
    ("apps/audit/api.py", "rows = rows.filter(actor_email=filters.actor)", "pass"),
    (
        "apps/audit/api.py",
        "created_at__date__lte=filters.day_to",
        "created_at__date__lt=filters.day_to",
    ),
    (
        "apps/audit/api.py",
        "created_at__date__gte=filters.day_from",
        "created_at__date__gt=filters.day_from",
    ),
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
        "        _moving(order)\n"
        "        if order.lines.filter(missing=True).exists():\n"
        '            raise ApiProblem(409, "missing_lines")\n'
        "        order.shipped_at",
        "        _moving(order)\n        order.shipped_at",
    ),
    ("apps/orders/service.py", '"pick": early.filter(packed_at=None),', '"pick": early,'),
    # Заказ стоит в 1 очереди склада, метки дел одинаковые в «Складе» и в «Ждут вас» (D-206).
    (
        "apps/orders/service.py",
        "early = live.filter(stage__in=EARLY, shipped_at=None)",
        "early = live.filter(stage__in=HELD, shipped_at=None)",
    ),
    (
        "apps/orders/service.py",
        'add("pack", soon.filter(stage__in=HELD,',
        'add("pack", soon.filter(stage__in=EARLY,',
    ),
    ("apps/orders/service.py", "        if missing and order.packed_at:", "        if False:"),
    # Отчёты (S39): границы сроков долга, классы ABC, ожидание ответа, права панелей.
    ("apps/reports/metrics.py", "    if days <= 30:", "    if days < 30:"),
    ("apps/reports/metrics.py", "if before < limit)", "if before <= limit)"),
    ("apps/reports/metrics.py", "waiting.setdefault(dialog, row)", "waiting[dialog] = row"),
    (
        "apps/reports/metrics.py",
        'HUMAN = ("phone", "system")',
        'HUMAN = ("phone", "system", "agent")',
    ),
    (
        "apps/reports/service.py",
        '"debts": {Role.DIRECTOR,',
        '"debts": {Role.SALES_HEAD, Role.DIRECTOR,',
    ),
    ("apps/reports/service.py", "    if start > end or", "    if False or"),
    # Кампании (S40): согласие, клиент сам писал, «стоп», часы, неделя, РОП, контроль, результат.
    (
        "apps/campaigns/service.py",
        "    if not clients.consenting({row.client_id}):",
        "    if False:",
    ),
    ("apps/campaigns/service.py", "    since = now - WEEK\n", "    since = now\n"),
    (
        "apps/campaigns/service.py",
        "opens <= local.time() < closes",
        "opens <= local.time() <= closes",
    ),
    ("apps/campaigns/service.py", 'max(rules["hours_from"], EARLIEST)', 'rules["hours_from"]'),
    ("apps/campaigns/service.py", 'min(rules["hours_to"], LATEST)', 'rules["hours_to"]'),
    (
        "apps/campaigns/service.py",
        "if last and now < last.sent_at + _pause(rules, last):",
        "if False:",
    ),
    ("apps/campaigns/service.py", '>= rules["known_limit"]:', '> rules["known_limit"]:'),
    ("apps/campaigns/service.py", "size >= CONTROL_FROM else 0", "size > CONTROL_FROM else 0"),
    (
        "apps/campaigns/service.py",
        'if campaign.size > APPROVAL_FROM and not has_action(user, "campaigns.approve"):',
        "if False:",
    ),
    ("apps/campaigns/service.py", "if campaign.text_b and len(found) < CONTROL_FROM:", "if False:"),
    (
        "apps/campaigns/service.py",
        "waiting = campaign.recipients.filter(state=Recipient.State.PENDING, control=False)",
        "waiting = campaign.recipients.filter(state=Recipient.State.PENDING)",
    ),
    (
        "apps/campaigns/service.py",
        "if since[client_id] < moment <= since[client_id] + window:",
        "if True:",
    ),
    ("apps/campaigns/service.py", '("risk", "high", "sleeping")', '("risk", "sleeping")'),
    (
        "apps/orders/service.py",
        "due_on__lt=timezone.localdate()",
        "due_on__lte=timezone.localdate()",
    ),
    (
        "apps/orders/service.py",
        "rows = Order.objects.exclude(stage=Stage.CANCELLED).filter(shipped_at__gte=since)",
        "rows = Order.objects.filter(shipped_at__gte=since)",
    ),
    (
        "apps/deals/service.py",
        "result=Deal.Result.OPEN, created_at__lt=since)",
        "result=Deal.Result.OPEN)",
    ),
    (
        "apps/orders/service.py",
        "        Order.objects.exclude(stage=Stage.CANCELLED)\n"
        "        .filter(client_id__in=list(client_ids), created_at__gt=since",
        "        Order.objects.filter(client_id__in=list(client_ids), created_at__gt=since",
    ),
    ("apps/channels/service.py", ".filter(Exists(wrote))", ""),
    (
        "apps/channels/service.py",
        "if dialog.client_id in found or openers.stopped(dialog):",
        "if dialog.client_id in found:",
    ),
    ("apps/channels/service.py", "    clients.drop_consent(dialog.client_id)", "    pass"),
    ("apps/channels/service.py", 'if row["last"] > since[row["dialog_id"]]', ""),
    ("apps/channels/service.py", "if moment > since[pk]", ""),
    # Автосообщения (S42): окно события, режим документов, оплата, согласие, ответ, 1 раз.
    (
        "apps/orders/service.py",
        "rows = rows.filter(stage=Stage.RESERVE, stage_at__gte=since)",
        "rows = rows.filter(stage=Stage.RESERVE)",
    ),
    (
        "apps/orders/service.py",
        "rows.filter(docs=Order.Docs.WITH, docs_ready_at__gte=since)",
        "rows.filter(docs_ready_at__gte=since)",
    ),
    (
        "apps/orders/service.py",
        "rows.filter(packed_at__gte=since, shipped_at=None)",
        "rows.filter(packed_at__gte=since)",
    ),
    (
        "apps/orders/service.py",
        "unpaid = rows.filter(OWES, shipped_at__isnull=False, paid_at=None)",
        "unpaid = rows.filter(OWES, paid_at=None)",
    ),
    (
        "apps/orders/service.py",
        ", due_on__gte=today - timedelta(days=OVERDUE_DAYS))",
        ")",
    ),
    (
        "apps/orders/service.py",
        'if count != (0 if fact == "first_shipped" else 2):',
        "if False:",
    ),
    (
        "apps/campaigns/service.py",
        '    if spec["ads"]:\n        if not clients.consenting',
        "    if False:\n        if not clients.consenting",
    ),
    (
        "apps/campaigns/service.py",
        "    return AutoSent.objects.filter(client_id=client_id, kind__in=ads,",
        "    return False and AutoSent.objects.filter(client_id=client_id, kind__in=ads,",
    ),
    ("apps/campaigns/service.py", 'if fact["id"] not in seen:', "if True:"),
    (
        "apps/campaigns/service.py",
        '    if claim is None:\n        return "taken"',
        '    if False:\n        return "taken"',
    ),
    (
        "apps/campaigns/service.py",
        "if any(name not in _fields_of(kind) for name in PLACEHOLDER.findall(text)):",
        "if False:",
    ),
    (
        "apps/campaigns/service.py",
        "        if enabled and not row.enabled:\n",
        "        if enabled:\n",
    ),
    (
        "apps/channels/service.py",
        "    if wait_answer and not openers.is_opener(",
        "    if not openers.is_opener(",
    ),
    (
        "apps/channels/service.py",
        "        if not openers.stopped(dialog):\n            return dialog.pk",
        "        return dialog.pk",
    ),
    # Сегменты (S41): лист ожидания, покупатели товара, класс A, «белое пятно», проверки.
    (
        "apps/orders/service.py",
        "Line.objects.filter(missing=True, missing_at__gte=timezone.now() - timedelta(days=days))",
        "Line.objects.filter(missing=True)",
    ),
    (
        "apps/orders/service.py",
        "    if product_id is not None:\n        rows = rows.filter(product_id=product_id)",
        "    if False:\n        rows = rows.filter(product_id=product_id)",
    ),
    (
        "apps/orders/service.py",
        "product_id__in=product_ids, missing=False,",
        "product_id__in=product_ids,",
    ),
    (
        "apps/orders/service.py",
        "                               order__shipped_at__gte=since).exclude(",
        "                               ).exclude(",
    ),
    (
        "apps/orders/service.py",
        "        order__stage=Stage.CANCELLED\n    )  # fmt: skip\n    found = "
        'set(rows.values_list("order__client_id"',
        '        order__stage="none"\n    )  # fmt: skip\n    found = '
        'set(rows.values_list("order__client_id"',
    ),
    (
        "apps/reports/service.py",
        'if row["grade"] == grade and _card(row["client_id"])',
        'if _card(row["client_id"])',
    ),
    ("apps/reports/metrics.py", "if before < limit), ABC_LIMITS[-1][0])", "if before < limit))"),
    ("apps/orders/service.py", "for row in _before_crm(sales):", "for row in sales:"),
    ("apps/orders/service.py", "bought(ledger.first_sales(docs))", "bought(ledger.first_sales())"),
    ("apps/orders/service.py", 'Min(Least("created_at", "shipped_at"))', 'Min("shipped_at")'),
    ("apps/orders/service.py", 'and row["client_id"] in (None, key[0])', ""),
    ("apps/orders/service.py", "            free[order] -= 1\n", ""),
    ("apps/campaigns/service.py", "        return have - without", "        return have"),
    (
        "apps/campaigns/service.py",
        '        if target["group"] == target["group_without"]:',
        "        if False:",
    ),
    (
        "apps/campaigns/service.py",
        '    if segment == "product" and target["product_id"] is None:',
        "    if False:",
    ),
    (
        "apps/campaigns/service.py",
        '        if not catalog.known_ids({data["product_id"]}):',
        "        if False:",
    ),
    # Меню и области (T06): свой журнал, журнал отдела, свои показатели.
    (
        "apps/audit/api.py",
        "        return rows.filter(actor__role__in=SALES)",
        "        return rows",
    ),
    (
        "apps/audit/api.py",
        '    rows = _scope(AuditLog.objects.exclude(actor_email=""), request.user)',
        '    rows = (AuditLog.objects.exclude(actor_email=""))',
    ),
    (
        "apps/reports/service.py",
        'return [row for row in rows if row["owner_id"] == user.pk]',
        "return list(rows)",
    ),
    # Общий лимит входа на почту (T08): окно, сброс входом и снятием блока, 1 запись на блок.
    (
        "apps/accounts/views.py",
        '{"error": block}, status=429',
        '{"error": "too_many_attempts"}, status=429',
    ),
    ("apps/accounts/service.py", ', "access.password_reset", "access.totp_reset")', ")"),
    (
        "apps/accounts/service.py",
        '            "held": bool(state["held"]),',
        '            "held": False,',
    ),
    (
        "apps/accounts/service.py",
        '        "locked": len(failures) >= settings.LOGIN_EMAIL_FAILURE_LIMIT,',
        '        "locked": len(failures) > settings.LOGIN_EMAIL_FAILURE_LIMIT,',
    ),
    (
        "apps/accounts/service.py",
        '        if row["action"] == "auth.login" and row["actor_email"] == email:',
        "        if False:",
    ),
    (
        "apps/accounts/service.py",
        '        elif row["action"] in LOGIN_RESETS and row["data"].get("email") == email:',
        "        elif False:",
    ),
    (
        "apps/accounts/service.py",
        '                and row["created_at"] > state["reset"] for row in rows)',
        "                for row in rows) and False",
    ),
    # T12 второй фактор.
    (
        "apps/accounts/permissions.py",
        "            if totp_setup_needed(request.user):",
        "            if False:",
    ),
    (
        "apps/accounts/permissions.py",
        "    return totp_required(user) and user.totp_on is None",
        "    return totp_required(user)",
    ),
    (
        "apps/accounts/totp.py",
        "        if step > last_step and",
        "        if step >= last_step and",
    ),
    (
        "apps/accounts/totp.py",
        "range(now - DRIFT, now + DRIFT + 1)",
        "range(now - DRIFT, now + DRIFT)",
    ),
    (
        "apps/accounts/totp.py",
        'number_text("".join(code.split()), DIGITS)',
        '"".join(code.split())',
    ),
    ("apps/accounts/totp.py", "    if code is None:\n        return None\n", ""),
    ("config/text.py", "        if value is not None:\n", "        if sign.isdigit():\n"),
    ("config/text.py", "    if not clean or len(clean) > longest:", "    if not clean:"),
    (
        "config/text.py",
        "    return digits if len(digits) == len(clean) else None",
        "    return digits or None",
    ),
    ("apps/accounts/views.py", "    if user.totp_on is not None:", "    if False:"),
    (
        "apps/accounts/views.py",
        "> timedelta(minutes=settings.SECOND_FACTOR_MINUTES)",
        "> timedelta(minutes=settings.SECOND_FACTOR_MINUTES * 100)",
    ),
    (
        "apps/accounts/views.py",
        '        if pending["tries"] >= CODE_TRIES:',
        '        if pending["tries"] > CODE_TRIES:',
    ),
    ("apps/accounts/views.py", "    if user is None or expired:", "    if expired:"),
    ("apps/accounts/service.py", '        fresh.save(update_fields=["totp_step"])', "        pass"),
    (
        "apps/accounts/service.py",
        "        token = fresh.totp_pending if pending else fresh.totp_token",
        "        token = fresh.totp_token",
    ),
    (
        "apps/accounts/service.py",
        '    if totp_required(user):\n        raise ApiProblem(409, "totp_required")',
        "    if False:\n        pass",
    ),
    (
        "apps/accounts/service.py",
        '    if not user.check_password(password or ""):\n        raise ApiProblem(403, '
        '"wrong_password")\n    drop_totp(user)',
        "    drop_totp(user)",
    ),
    (
        "config/settings.py",
        '"SECOND_FACTOR_ROLES", "director,platform_owner"',
        '"SECOND_FACTOR_ROLES", "platform_owner"',
    ),
    # T17 строки загрузок клиентов старше 30 дней.
    (
        "apps/clients/service.py",
        "timedelta(days=IMPORT_ROWS_DAYS)",
        "timedelta(days=IMPORT_ROWS_DAYS + 1)",
    ),
    (
        "apps/clients/service.py",
        "timedelta(days=IMPORT_ROWS_DAYS)",
        "timedelta(days=IMPORT_ROWS_DAYS - 1)",
    ),
    ("apps/clients/service.py", " or batch.rows_pruned_at is not None:", ":"),
    ("apps/clients/service.py", "), rows_pruned_at=None\n", ")\n"),
    (
        "apps/clients/service.py",
        "    if batches:\n        record(",
        "    if True:\n        record(",
    ),
    # S44 образцы.
    (
        "apps/samples/service.py",
        'return rows if has_action(user, "samples.all") else rows.filter(owner=user)',
        "return rows",
    ),
    (
        "apps/samples/service.py",
        "        _status(item, Status.REQUESTED)\n        if not item.lines",
        "        if not item.lines",
    ),
    ("apps/samples/service.py", "        _status(item, Status.ISSUED)\n", ""),
    (
        "apps/samples/service.py",
        "        _status(item, Status.REQUESTED)\n        item.status, item.cancelled_at",
        "        item.status, item.cancelled_at",
    ),
    ("apps/samples/service.py", "clean.get(product_id, Decimal(0)) + quantity", "quantity"),
    ("apps/samples/service.py", "owner=deal.owner or user", "owner=user"),
    ("apps/samples/service.py", "        deals.get_deal(user, deal_id)  #", "        #"),
    ("apps/samples/service.py", "not 0 < quantity <= MAX_QUANTITY", "not 0 < quantity"),
    (
        "apps/samples/service.py",
        'if not has_action(user, "samples.request"):\n'
        '        raise ApiProblem(403, "forbidden")\n    deal_id',
        "deal_id",
    ),
    ("apps/deals/service.py", "        if sample and deal.stage == sample:", "        if sample:"),
    ("apps/deals/service.py", "timedelta(days=funnels.SAMPLE_FEEDBACK_DAYS)", "timedelta(days=7)"),
    (
        "apps/deals/service.py",
        "    Task.objects.filter(pk__in=done).update(\n        state=Task.State.DONE,",
        "    Task.objects.filter(pk__in=done).update(\n        state=Task.State.CANCELLED,",
    ),
    ("apps/deals/service.py", '        raise ApiProblem(422, "sample_funnel")', "        pass"),
    # S45 претензии.
    (
        "apps/claims/service.py",
        'return rows if has_action(user, "claims.all") else rows.filter(deal__owner=user)',
        "return rows",
    ),
    (
        "apps/claims/service.py",
        "            if order.client_id != client_id:",
        "            if False:",
    ),
    ("apps/claims/service.py", '    if not facts.get("problem"):', "    if False:"),
    ("apps/claims/service.py", "or not (item.order_id or item.product_id)", ""),
    (
        "apps/claims/service.py",
        "            if item.photos.count() >= MAX_PHOTOS:",
        "            if False:",
    ),
    ("apps/claims/service.py", "images_only=True", "images_only=False"),
    (
        "apps/claims/service.py",
        "        if decision == Claim.Decision.REFUSE:",
        "        if False:",
    ),
    ("apps/claims/service.py", "    if source not in Claim.Source.values:", "    if False:"),
    ("apps/claims/service.py", "        if moment.weekday() < 5:", "        if True:"),
    ("apps/claims/service.py", '    _need(user, "claims.check")', "    pass"),
    ("apps/claims/service.py", '    _need(user, "claims.decide")', "    pass"),
    ("apps/claims/service.py", '    _need(user, "claims.execute")', "    pass"),
    ("apps/claims/service.py", '        _stage(item, "check")', "        pass"),
    (
        "apps/claims/service.py",
        '        _stage(item, "accepted")\n        # Прежний заказ',
        "        # Прежний заказ",
    ),
    ("apps/claims/service.py", 'if data.get("order_id") == item.order_id:', "if False:"),
    (
        "apps/orders/service.py",
        "visible(user).filter(pk__in=ids)",
        "Order.objects.filter(pk__in=ids)",
    ),
    (
        "apps/claims/service.py",
        '"late": status != "closed" and item.decided_at is None and due < timezone.now()',
        '"late": False',
    ),
    (
        "apps/claims/service.py",
        'status != "closed" and item.decided_at is None and due',
        'status != "closed" and due',
    ),
    (
        "apps/deals/service.py",
        "        _not_claim(deal)\n        deal.lost_reason",
        "        deal.lost_reason",
    ),
    # Экран дня (S46): менеджер видит только свои номера, блоки руководителя — по праву.
    (
        "apps/channels/service.py",
        'visible_dialogs(user).select_related("client")',
        'Dialog.objects.select_related("client")',
    ),
    # «Сообщения», список «Ждут ответа» (T62): чужие номера и личные диалоги не в счёт.
    (
        "apps/channels/service.py",
        "    rows = visible_dialogs(user)\n    order",
        "    rows = Dialog.objects.all()\n    order",
    ),
    (
        "apps/channels/service.py",
        "rows.filter(is_personal=False, is_staff=False)\n        .annotate(",
        "rows.annotate(",
    ),
    (
        "apps/agent/service.py",
        "status=Draft.Status.READY, dialog__channel__in=channels.visible_channels(user)",
        "status=Draft.Status.READY",
    ),
    ("apps/today/service.py", '    if has_action(user, "campaigns.approve"):', "    if True:"),
    ("apps/today/service.py", '    if has_action(user, "claims.decide"):', "    if True:"),
    ("apps/today/service.py", '    if has_action(user, "agent.review"):', "    if True:"),
    ("apps/today/service.py", '    if has_action(user, "deals.approve"):', "    if True:"),
    # Главные экраны директора и бухгалтера (S47): деньги по панелям отчётов, 1С — бухгалтеру.
    ("apps/reports/service.py", '    if "debts" not in panels:\n        return []', "    pass"),
    ("apps/today/service.py", '    if has_action(user, "orders.documents"):', "    if True:"),
    (
        "apps/today/service.py",
        '    if sales and has_action(user, "deals.all"):',
        '    if has_action(user, "deals.all"):',
    ),
    # Передача работы (S48): только руководитель, только активному сотруднику продаж.
    (
        "apps/deals/service.py",
        '    if not has_action(user, "deals.all"):\n'
        '        raise ApiProblem(403, "forbidden")\n    target',
        "    target",
    ),
    (
        "apps/deals/service.py",
        "    found = {person.pk: person for person in people()}\n    if not to_ids",
        "    found = {person.pk: person for person in User.objects.all()}\n    if not to_ids",
    ),
    # Почтовый ящик (S25): пароль в журнал не идёт, действия WhatsApp закрыты.
    # Рассылка (S75): номер и ящик, не Instagram; у письма кампании есть тема.
    (
        "apps/channels/service.py",
        '        done["mail_password"] = True',
        '        done["mail_password"] = password',
    ),
    (
        "apps/channels/service.py",
        "MAILING_KINDS = (Channel.Kind.WHATSAPP, Channel.Kind.EMAIL)",
        "MAILING_KINDS = tuple(Channel.Kind)",
    ),
    (
        "apps/campaigns/service.py",
        '    if channel["kind"] == "email" and not subject:',
        "    if False:",
    ),
    (
        "apps/channels/service.py",
        '    extra = {"subject": subject[:255]} if subject and mail_box else {}',
        "    extra = {}",
    ),
    (
        "apps/channels/openers.py",
        "    return letter and bare(first) in STOP_WORDS",
        "    return False",
    ),
    (
        "apps/channels/openers.py",
        "    return letter and bare(first) in STOP_WORDS",
        "    return bare(first) in STOP_WORDS",
    ),
    (
        "apps/channels/service.py",
        "openers.is_stop(text, letter=channel.kind == Channel.Kind.EMAIL)",
        "openers.is_stop(text)",
    ),
    (
        "apps/channels/service.py",
        "    _messenger_only(message.dialog)\n    if message.kind == Message.Kind.CALL:",
        "    if message.kind == Message.Kind.CALL:",
    ),
    ("apps/channels/mail.py", "address == own_address.lower() or _robot(message)", "False"),
    # Скиллы агента в базе (S73): проба до рабочей версии, проба вместо рабочей, свой скилл.
    (
        "apps/agent/skillset.py",
        '            if probe is None or probe["dialogs"] < PROBE_DIALOGS:',
        "            if False:",
    ),
    ("apps/agent/skillset.py", "        found[probe.skill.code] = probe.text", "        pass"),
    (
        "apps/agent/skillset.py",
        "        if version.skill.active_id == version.pk:",
        "        if False:",
    ),
    (
        "apps/agent/skillset.py",
        "        if version.probes.filter(state=Launch.State.ON).exists():",
        "        if False:",
    ),
    (
        "apps/agent/skillset.py",
        "part=Skill.Part.OWN, active__isnull=False))",
        "part=Skill.Part.OWN))",
    ),
    (
        "apps/agent/runner.py",
        "        groups.setdefault((own, probe.pk if probe else None), []).append(launch)",
        "        groups.setdefault(((), None), []).append(launch)",
    ),
    (
        "apps/agent/service.py",
        "            if launch.probe_id is not None:",
        "            if False:",
    ),
    (
        "apps/agent/skillset.py",
        '            if probe["reviews"].get(Run.Review.CRITICAL):',
        "            if False:",
    ),
    (
        "apps/agent/service.py",
        "    if verdict == Run.Review.CRITICAL and run.probe_id is None:",
        "    if verdict == Run.Review.CRITICAL:",
    ),
    (
        "apps/agent/service.py",
        "        rows = Run.objects.filter(skill=skill, probe__isnull=True)",
        "        rows = Run.objects.filter(skill=skill)",
    ),
    # Сегменты от ИИ (S77): вид из списка, без повтора, «перестали брать» — без последних 90 дней.
    (
        "apps/campaigns/service.py",
        '    if not isinstance(item, dict) or item.get("segment") not in SUGGESTED:',
        "    if not isinstance(item, dict):",
    ),
    ("apps/campaigns/service.py", "    if key in taken or not found:", "    if not found:"),
    (
        "apps/campaigns/service.py",
        "        return orders.product_buyers(ids, YEAR_DAYS) - orders.product_buyers("
        "ids, PRODUCT_DAYS)",
        "        return orders.product_buyers(ids, YEAR_DAYS)",
    ),
    # Поиск компаний (S78): второго касания нет, лимит номера, только подходящие, дубли с базой.
    (
        "apps/channels/service.py",
        '        if never_answered(phone):\n            raise ApiProblem(409, "no_second_touch")\n',
        "",
    ),
    (
        "apps/channels/service.py",
        "    return wrote.exists() and not answered.exists()",
        "    return wrote.exists()",
    ),
    ("apps/prospects/service.py", '        if not left:\n            skip("new_limit")\n', ""),
    (
        "apps/prospects/service.py",
        "        if row.state != Prospect.State.NEW or not row.fit:",
        "        if row.state != Prospect.State.NEW:",
    ),
    (
        "apps/prospects/service.py",
        "                    state=Prospect.State.IN_BASE if known else Prospect.State.NEW,",
        "                    state=Prospect.State.NEW,",
    ),
    (
        "apps/prospects/service.py",
        "    for row in criteria.prospects.filter(state=Prospect.State.NEW):",
        "    for row in criteria.prospects.all():",
    ),
    (
        "apps/prospects/service.py",
        '    if version.need_whatsapp and not row["whatsapp"]:',
        "    if False:",
    ),
    # Отчёты (S50): права панелей и выгрузки, скидка ниже прайса, текст «=» в Excel, журнал.
    (
        "apps/reports/service.py",
        '"quality": {Role.PLATFORM_OWNER},',
        '"quality": {Role.SALES_HEAD},',
    ),
    (
        "apps/accounts/roles.py",
        '"reports.export": {Role.SALES_HEAD,',
        '"reports.export": {Role.MANAGER, Role.SALES_HEAD,',
    ),
    ("apps/reports/metrics.py", 'if row["price"] < row["list_price"]:', "if True:"),
    (
        "apps/reports/export.py",
        "    return printing.workbook_bytes(book)\n",
        "    import io\n\n    out = io.BytesIO()\n    book.save(out)\n    return out.getvalue()\n",
    ),
    (
        "apps/reports/service.py",
        '    record("reports.exported",',
        '    (lambda *args, **kwargs: None)("reports.exported",',
    ),
    ("apps/reports/service.py", "    if len(raw) > MAX_LABELS:", "    if False:"),
    # Telegram (S55, D-098): выключено по умолчанию; выключено — к Telegram не идём.
    (
        "apps/telegram/models.py",
        "on = models.BooleanField(default=False)",
        "on = models.BooleanField(default=True)",
    ),
    (
        "apps/telegram/service.py",
        "    if not is_on() or not token or not summary.is_time(now):",
        "    if not token or not summary.is_time(now):",
    ),
    # Маржа 1С (S58, D-103): выручка без НДС, проведённый документ, окно, связь по БИН.
    # Прогноз месяца (D-104): база по вчера.
    (
        "apps/ledger/service.py",
        '                 "revenue": _money(record.get("Сумма")) - _money(record.get("НДС")),',
        '                 "revenue": _money(record.get("Сумма")),',
    ),
    (
        "apps/ledger/service.py",
        '    return bool(item.get("Posted") and item.get("Date")) and not item.get("DeletionMark")',
        '    return bool(item.get("Posted") and item.get("Date"))',
    ),
    (
        "apps/onec/service.py",
        "            window = mine.filter(entity=entity, **{field: day})",
        "            window = mine.filter(entity=entity)",
    ),
    (
        "apps/ledger/service.py",
        '                  "client_id": chosen.get(ref) or (bins.get(code) if code else None),',
        '                  "client_id": None,',
    ),
    (  # ответ человека сильнее БИН: обмен связь не снимает (D-249)
        "apps/ledger/service.py",
        '                  "client_id": chosen.get(ref) or (bins.get(code) if code else None),',
        '                  "client_id": bins.get(code) if code else None,',
    ),
    (  # накладная идёт контрагенту с БИН карточки (D-249)
        "apps/ledger/service.py",
        "    found = (twin.first() or same_bin.first() or own.first() or Counterparty()).onec_ref",
        "    found = (twin.first() or own.first() or Counterparty()).onec_ref",
    ),
    (  # у клиента ТОО и ИП: на кого документ, говорит человек, а не порядок записей (D-331)
        "apps/orders/service.py",
        "    if now is None and _buyers(order):",
        "    if False:",
    ),
    (  # занятый или неверный БИН в карточку не пишем (D-249)
        "apps/clients/service.py",
        "    if not bin_checked(code) or Client.objects.filter(bin=code).exists():",
        "    if not bin_checked(code):",
    ),
    (
        "apps/reports/service.py",
        '    if docs == "without" or not ledger.has_sales():',
        "    if not ledger.has_sales():",
    ),
    (
        "apps/reports/forecast.py",
        "    weeks = week_sums(days, today - timedelta(days=1), BASE_WEEKS)",
        "    weeks = week_sums(days, today, BASE_WEEKS)",
    ),
    # Прогноз и закуп (S57, D-102): сезон от 24 полных месяцев, рост — не сезон, ошибка — к
    # выручке (D-272); закуп вверх до целого, окно ритма, права.
    (
        "apps/reports/forecast.py",
        "        if month < first:\n            return {}\n",
        "",
    ),
    (
        "apps/reports/forecast.py",
        "around = sum(rate for _, rate in months[place - 6 : place + 6]) / 12",
        "around = sum(rate for _, rate in months) / 24",
    ),
    ("apps/reports/forecast.py", "    fact = sum(weeks[BASE_WEEKS:])", "    fact = sum(weeks)"),
    (
        "apps/reports/forecast.py",
        "quantize(Decimal(1), rounding=ROUND_CEILING)",
        "quantize(Decimal(1), rounding=ROUND_HALF_UP)",
    ),
    # Закуп вычитает остаток 1С (D-205): без остатка — лишний закуп, минус в 1С его не растит.
    (
        "apps/reports/forecast.py",
        " - max(have or Decimal(0), Decimal(0))",
        "",
    ),
    (
        "apps/reports/forecast.py",
        " - max(have or Decimal(0), Decimal(0))",
        " - (have or Decimal(0))",
    ),
    (
        "apps/catalog/service.py",
        "base_stock(ids, Base.SECOND if two_bases() else Base.MAIN)",
        "base_stock(ids, Base.MAIN)",
    ),
    (
        "apps/deals/service.py",
        "        expected_on__gte=start, expected_on__lte=end",
        "        expected_on__lte=end",
    ),
    (
        "apps/reports/service.py",
        '    if user.role not in PANELS["forecast"]:\n        raise ApiProblem(403, "forbidden")',
        "    pass",
    ),
    # Сводка в WhatsApp (S56, D-100): выключена, до 5 сотрудников, свой набор чисел,
    # служебный диалог без лида и агента.
    (
        "apps/summary/models.py",
        "    on = models.BooleanField(default=False)",
        "    on = models.BooleanField(default=True)",
    ),
    (
        "apps/summary/service.py",
        "    if not switch.on or switch.channel_id is None or not is_time(now):",
        "    if switch.channel_id is None or not is_time(now):",
    ),
    (
        "apps/summary/service.py",
        "        if Recipient.objects.count() >= MAX_RECIPIENTS:",
        "        if Recipient.objects.count() > MAX_RECIPIENTS:",
    ),
    (
        "apps/summary/service.py",
        "    if clients.find_by_phone(phone) is not None:",
        "    if False:",
    ),
    (
        "apps/summary/service.py",
        "    rows = [LINES[key](numbers) for key in METRICS if key in metrics]",
        "    rows = [LINES[key](numbers) for key in METRICS]",
    ),
    (
        "apps/telegram/service.py",
        "            _send(token, link.chat_id, summary.text(day, link.metrics, numbers))",
        "            _send(token, link.chat_id, summary.text(day, list(METRICS), numbers))",
    ),
    (
        "apps/channels/service.py",
        "            Dialog.objects.filter(pk=dialog.pk).update(is_staff=True, human_only=True)",
        "            pass",
    ),
    (
        "apps/channels/service.py",
        "    if not dialog.phone or dialog.is_staff:",
        "    if not dialog.phone:",
    ),
    ("apps/channels/service.py", '    if dialog.is_staff:\n        return "staff"\n', ""),
    (
        "apps/channels/service.py",
        "        dialog.channel = channel\n        _check_open(dialog)\n",
        "        dialog.channel = channel\n",
    ),
    (
        "apps/agent/service.py",
        '    if dialog.is_staff:\n        raise ApiProblem(409, "staff_dialog")',
        "",
    ),
    # Агенты (S54): быстрый ответ за 5 минут, контрольная группа возврата клиентов.
    (
        "apps/reports/metrics.py",
        "if (moment - asked[dialog]).total_seconds() <= FAST_MINUTES * 60)",
        "if True)",
    ),
    (
        "apps/reports/service.py",
        '    control = [row for row in returns if row["client_id"] not in spoke]',
        "    control = returns",
    ),
    # Сверка с прайсом (T16, D-106): ключ без фасовки, 2 цены, решение человека, фасовка.
    (
        "apps/catalog/service.py",
        '    return name_key(WEIGHT.sub(" ", NUMBER_BRACKET.sub(" ", name)))',
        "    return name_key(name)",
    ),
    (
        "apps/catalog/service.py",
        "    return numbers[0], numbers[-1], False",
        "    return numbers[-1], numbers[0], False",
    ),
    (
        "apps/catalog/service.py",
        "    link = links.get(row.name_key)",
        "    link = None",
    ),
    (
        "apps/catalog/service.py",
        "        from_price = size is None and product.pk in packs",
        "        from_price = product.pk in packs",
    ),
    # Сетки бонусов (S59, D-105): ступени нового клиента, личная ставка, черновик, срок сетки.
    (
        "apps/reports/bonus.py",
        '        return month_index(row["day"]) - month_index(first) + 1',
        '        return month_index(row["day"]) - month_index(first)',
    ),
    (
        "apps/reports/bonus.py",
        '    rate = rule["rates"].get(str(person), rule["rate"])',
        '    rate = rule["rate"]',
    ),
    (
        "apps/plans/service.py",
        "    if since.day != 1 or since < timezone.localdate().replace(day=1):",
        "    if since.day != 1:",
    ),
    (
        "apps/plans/service.py",
        '    rows = rows.filter(Q(until=None) | Q(until__gte=month)).order_by("-since", "-id")',
        '    rows = rows.order_by("-since", "-id")',
    ),
    # План и бонус (S53): правка ждёт директора, порог бонуса, права на план.
    (
        "apps/plans/service.py",
        "        plan.status = Plan.Status.APPROVED if back else Plan.Status.APPROVAL\n",
        "",
    ),
    (
        "apps/reports/bonus.py",
        '    return data["own_shipped"].get(person, ZERO) * 100 / target < rule["gate"]',
        '    return data["own_shipped"].get(person, ZERO) * 100 / target <= rule["gate"]',
    ),
    (
        "apps/accounts/roles.py",
        '"plans.approve": {Role.DIRECTOR, Role.PLATFORM_OWNER},',
        '"plans.approve": {Role.SALES_HEAD, Role.DIRECTOR, Role.PLATFORM_OWNER},',
    ),
    # Работа с клиентами (S52): ответ человека, не принятый звонок.
    ("apps/reports/metrics.py", 'and row["origin"] in HUMAN', ""),
    ("apps/reports/metrics.py", 'CALL_LOST = ("missed", "declined")', 'CALL_LOST = ("missed",)'),
    # Клиенты (S51): граница оттока по сроку ритма, граница XYZ, автор ответа.
    ("apps/reports/metrics.py", 'if start <= row["shipped_on"] + gap <= end}', "if True}"),
    ("apps/reports/metrics.py", 'if spread <= limit), "Z")', 'if spread < limit), "Z")'),
    (
        "apps/channels/service.py",
        "person = row.author or row.dialog.channel.owner",
        "person = row.dialog.channel.owner",
    ),
    # Рынок (S60): верхняя четверть, спящие клиенты, сегмент по деятельности и названию.
    ("apps/reports/metrics.py", "    high = min(low + 1, len(values) - 1)", "    high = low"),
    (
        "apps/reports/metrics.py",
        "        sleeping = (len(ids) - len(monthly)) * middle if middle else Decimal(0)",
        "        sleeping = len(ids) * middle if middle else Decimal(0)",
    ),
    (
        "apps/pricelists/service.py",
        '    live = Industry.objects.filter(archived_at=None).order_by("name")',
        '    live = Industry.objects.order_by("name")',
    ),
    # Экономика клиента (S61): цена мешка на кг, прочие расходы, сегмент, право на правку.
    (
        "apps/pricelists/service.py",
        "price = None if price is None or moved else price / divisor",
        "price = None if price is None or moved else price",
    ),
    (
        "apps/pricelists/service.py",
        "    margin = card.sale_price - cost - other",
        "    margin = card.sale_price - cost",
    ),
    (
        "apps/pricelists/service.py",
        '        "segment_month": economics["month_ours"] * clients_count,',
        '        "segment_month": economics["month_ours"],',
    ),
    (
        "apps/pricelists/service.py",
        "    if set(ids) - set(products):",
        "    if set(ids) - catalog.known_ids(ids):",
    ),
    (
        "apps/pricelists/api.py",
        '    return {"items": service.cards(), "can_edit": has_action(user, "prices.edit")}',
        '    return {"items": service.cards(), "can_edit": True}',
    ),
    # Обмен с 1С по расписанию (T15): пропуск сборки только без изменений и без отставания.
    ("apps/onec/service.py", "        if gone == 0 and not behind:", "        if gone == 0:"),
    (
        "apps/onec/service.py",
        '        sync.save(update_fields=["stats", "finished_at"])',
        "        sync.save()",
    ),
    # Раздел «Обмен с 1С» консоли (S63): ключ выдаёт владелец, журнал без ключа, имя занято.
    (
        "apps/onec/api.py",
        '@require_section("console")\n@require_action("console.onec")\ndef issue',
        '@require_section("console")\ndef issue',
    ),
    (
        "apps/onec/api.py",
        '@require_section("console")\n@require_action("console.onec")\ndef switch_off',
        '@require_section("console")\ndef switch_off',
    ),
    (
        "apps/onec/service.py",
        'data={"name": name, "base": base})',
        'data={"k": plain})',
    ),
    (
        "apps/onec/service.py",
        "    if ConnectorToken.objects.filter(name=name).exists():\n        raise",
        "    if False:\n        raise",
    ),
    (
        "apps/onec/service.py",
        "    if token.is_active:\n        token.is_active = False",
        "    if True:\n        token.is_active = False",
    ),
    ("apps/onec/service.py", '        if read:\n            stats["read"] = read\n', ""),
    # Остаток 1С и резерв (S35): замок товаров при отправке, свой резерв, отгрузка снимает резерв.
    ("apps/orders/service.py", "        catalog.lock_products(", "        list("),
    ("apps/orders/service.py", "rows.exclude(order_id=exclude)", "rows"),
    ("apps/orders/service.py", "HELD, order__shipped_at=None,\n", "HELD\n"),
    ("apps/orders/service.py", "        rows = rows.filter(order__docs=docs)", "        pass"),
    (
        "apps/orders/service.py",
        "(catalog.two_bases() or not catalog.shared_stock()):",
        "True:",
    ),
    (
        "apps/catalog/service.py",
        "filter(docs__in=[docs, Warehouse.Docs.BOTH])",
        "filter(docs=docs)",
    ),
    (
        "apps/catalog/service.py",
        "StockLine.objects.filter(stores, product_id__in=[*out, *mains])",
        "StockLine.objects.filter(product_id__in=[*out, *mains])",
    ),
    ("apps/orders/service.py", "        elif short:", "        elif False:"),
    # Накладная 1С снимает резерв CRM только после среза 1С (A-025).
    ("apps/orders/service.py", "WAYBILL, added_at__lte=read_at)", "WAYBILL)"),
    ("apps/orders/service.py", "kind=File.Kind.WAYBILL, added_at", "added_at"),
    (
        "apps/orders/service.py",
        '        rows = rows.exclude(order_id__in=posted.values("order_id"))',
        "        pass",
    ),
    # Замены, лист ожидания, упущенный спрос (S35, D-141).
    (
        "apps/orders/service.py",
        "if item.pk in free and free[item.pk][1] > 0]",
        "if item.pk in free]",
    ),
    (
        "apps/orders/service.py",
        "stock[line.product_id][1] < line.quantity]",
        "stock[line.product_id][1] <= line.quantity]",
    ),
    (
        "apps/catalog/service.py",
        "filter(pk__in=added).exclude(pk=product.pk)",
        "filter(pk__in=added)",
    ),
    (
        "apps/catalog/service.py",
        "        if _on_sale().filter(pk__in=after).count() > SUBSTITUTES_MAX:",
        "        if False:",
    ),
    # Длинный текст не режется молча (D-352).
    (
        "apps/campaigns/service.py",
        "        if len(text) <= MAX_TEXT or len(names) == 1:\n",
        "        if True:\n",
    ),
    (
        "apps/deals/service.py",
        '    return text[:TASK_MAX].rsplit(" ", 1)[0][: TASK_MAX - 1].rstrip() + "…"',
        "    return text[:TASK_MAX]",
    ),
    (
        "apps/prospects/service.py",
        '    if len(text) > limit:\n        raise ApiProblem(422, "too_long")\n    return text',
        "    return text[:limit]",
    ),
    # Список внутри записи: чужое добавленное остаётся, чужое убранное не возвращается (D-351).
    ("config/edits.py", "if item in have or item not in seen]", "]"),
    ("config/edits.py", "if item not in seen and item not in asked]", "if False]"),
    (
        "apps/demand/service.py",
        "        if have <= 0 or (not other and have < row.quantity):\n",
        "        if False:\n",
    ),
    (
        "apps/demand/service.py",
        "            if fresh is None:\n                continue\n",
        "",
    ),
    ("apps/demand/service.py", "        if row.state not in OPEN:", "        if False:"),
    (
        "apps/demand/service.py",
        "        if reason != Lost.Reason.NOT_IN_RANGE:",
        "        if False:",
    ),
    (
        "apps/reports/metrics.py",
        'parts[row["product_id"] or ("name", row["product"])]',
        'parts[row["product_id"]]',
    ),
    (
        "apps/demand/service.py",
        'row.owner_id != user.pk and not has_action(user, "orders.all")',
        "False",
    ),
    # Закуп (S65, D-147): новая отметка — новая задача; поступление 1С после «Заказали» закрывает.
    (
        "apps/orders/service.py",
        'line.purchase_ordered_at, line.purchase_ordered_by, line.purchase_note = None, None, ""',
        'line.purchase_note = ""',
    ),
    ("apps/orders/service.py", "if line.pk not in received]", "]"),
    ("apps/orders/service.py", 'if row["day"] >= day), None)', "), None)"),
    (
        "apps/orders/service.py",
        "filter(pk=line_id, missing=True).first()",
        "filter(pk=line_id).first()",
    ),
    # «Склад работает в CRM» (S65, D-148): выключен — отметки у отдела продаж, включён — у склада.
    (
        "apps/orders/service.py",
        '    return has_action(user, "orders.work") and not warehouse_active()',
        '    return has_action(user, "orders.work")',
    ),
    (
        "apps/orders/service.py",
        '    ship = has_action(user, "orders.ship") or (work and can_ship(user))',
        '    ship = has_action(user, "orders.ship")',
    ),
    ("apps/orders/service.py", "    if before != active:", "    if True:"),
    ("apps/orders/service.py", "    if not isinstance(active, bool):", "    if False:"),
    (
        "apps/orders/service.py",
        "    _need_ship(user)\n    note = note_text(note, MAX_NOTE)\n",
        "    note = note_text(note, MAX_NOTE)\n",
    ),
    (
        "apps/orders/service.py",
        "    _need_ship(user)\n    note = note_text(note, MAX_MISSING_NOTE)\n",
        "    note = note_text(note, MAX_MISSING_NOTE)\n",
    ),
    # Раздел «Сайт» (W05, D-146): публикует директор, адрес задаёт владелец, агент без цен,
    # черновик с ошибкой не идёт на сайт, правка агента с ошибкой не идёт в черновик.
    ("apps/website/api.py", '@require_action("site.publish")\n', ""),
    ("apps/website/api.py", '@require_action("site.settings")\n', ""),
    ("apps/website/service.py", 'LOCKED_FIELDS = {"price", "crm"}', "LOCKED_FIELDS = set()"),
    ("apps/website/service.py", "    if url and not SITE_URL.match(url):", "    if False:"),
    ("apps/website/service.py", "    elif fresh:\n", "    elif False:\n"),
    ("apps/website/service.py", '        raise ApiProblem(422, "site_invalid")', "        pass"),
    (
        "apps/website/worker.py",
        '    if not key:\n        raise SiteError("site_key_missing")\n',
        "",
    ),
    ("apps/website/content.py", 'elif kind == "email" and not EMAIL.match(value):', "elif False:"),
    # Проверка оплат (T32, D-168): менеджер — свои строки, право в сервисе, «Не проверено»
    # ставит только CRM, отменённая оплата 1С не возвращается, неполная оплата не отмечается,
    # журнал кассира — свои действия, отменённый заказ не открывается, повтор оплаты — без записи.
    (
        "apps/payments/service.py",
        'rows if has_action(user, "payments.all") else rows.filter(owner=user)',
        "rows",
    ),
    (
        "apps/payments/service.py",
        "    _need_check(user)\n    # «Не проверено»",
        "    # «Не проверено»",
    ),
    (
        "apps/payments/service.py",
        "if state not in MARKABLE:",
        "if state not in Check.State.values:",
    ),
    (
        "apps/payments/service.py",
        'new = [pay for pay in strong if pay["ref"] not in row.seen]',
        "new = list(strong)",
    ),
    ("apps/payments/service.py", "paid > due - SMALL", "paid > ZERO"),
    # Меньше 1 ₸ — не долг (D-357): тиынами не платят.
    ("apps/payments/service.py", "SMALL = Decimal(1)", 'SMALL = Decimal("0.01")'),
    (
        "apps/audit/api.py",
        "ALL = (Role.DIRECTOR, Role.PLATFORM_OWNER)",
        "ALL = (Role.DIRECTOR, Role.PLATFORM_OWNER, Role.CASHIER, Role.PURCHASER)",
    ),
    (
        "apps/orders/service.py",
        "(not refunded and _unpay_block(actor, order))",
        "(order.refund_asked_at and not refunded)",
    ),
    (
        "apps/orders/service.py",
        "if order is None or (order.paid_at is not None) == paid:",
        "if order is None:",
    ),
    # Окно заказа (T35): оплату 1С видит тот, у кого есть право проверки и право на заказ.
    (
        "apps/payments/service.py",
        "    _need_check(user)\n    orders.get_order(user, order_id)\n",
        "    orders.get_order(user, order_id)\n",
    ),
    (
        "apps/payments/service.py",
        "    _need_check(user)\n    orders.get_order(user, order_id)\n",
        "    _need_check(user)\n",
    ),
    # 2 базы 1С (S69, D-169): записи, пропажа, товары, задания и остатки — каждая в своей базе.
    (
        "apps/onec/service.py",
        "                base=token.base, entity=entity, key__in=keys\n",
        "                entity=entity, key__in=keys\n",
    ),
    (
        "apps/onec/service.py",
        "        mine = RawRecord.objects.filter(base=token.base, gone=False)\n",
        "        mine = RawRecord.objects.filter(gone=False)\n",
    ),
    # Накладная при 2 базах (T43): коннектор берёт, печатает и закрывает задания своей базы;
    # акты — только официальная; ссылка клиента — только из официальной базы.
    (
        "apps/onec/service.py",
        "    mine = WriteTask.objects.filter(base=token.base)\n",
        "    mine = WriteTask.objects.all()\n",
    ),
    (
        "apps/onec/service.py",
        "(_take_acts() if token.base == Base.MAIN else [])",
        "_take_acts()",
    ),
    (
        "apps/onec/service.py",
        '    if token.base != task.base:\n        raise ApiProblem(403, "wrong_base")\n',
        "",
    ),
    ("apps/onec/service.py", " and task.base == Base.MAIN\n", "\n"),
    (
        "apps/orders/service.py",
        "    if any(line.product_id not in refs for line in lines):",
        "    if False:",
    ),
    (
        "apps/onec/service.py",
        "    return {ref: order for ref, order in found if ref in wanted}",
        "    return dict(found)",
    ),
    (
        "apps/catalog/service.py",
        "    found = dict(Product.objects.filter(pk__in=ids, base=base).values_list",
        "    found = dict(Product.objects.filter(pk__in=ids).values_list",
    ),
    (
        "apps/onec/service.py",
        '    if token.base != Base.MAIN:\n        raise ApiProblem(403, "wrong_base")\n',
        "",
    ),
    (
        "apps/catalog/service.py",
        "    products = {row.onec_ref: row for row in Product.objects.filter(base=base)}\n",
        "    products = {row.onec_ref: row for row in Product.objects.all()}\n",
    ),
    (
        "apps/catalog/service.py",
        "        Product.objects.filter(base=base, is_active=True)\n",
        "        Product.objects.filter(is_active=True)\n",
    ),
    (
        "apps/catalog/service.py",
        "        pool = [item for item in items if item.base == Base.MAIN] or items\n",
        "        pool = items\n",
    ),
    (
        "apps/catalog/service.py",
        "        extra = sum(1 for item in items if item is not main and item.base == main.base)\n",
        "        extra = len(items) - 1\n",
    ),
    (
        "apps/catalog/service.py",
        '    return rows.exclude(duplicate_of=None).filter(base=F("duplicate_of__base"))\n',
        "    return rows.exclude(duplicate_of=None)\n",
    ),
    (
        "apps/catalog/service.py",
        "    return [copy for copy in product.copies.all() if copy.base == product.base]\n",
        "    return list(product.copies.all())\n",
    ),
    (
        "apps/catalog/service.py",
        "WITHOUT if base == Base.SECOND else Warehouse.Docs.UNSET\n",
        "UNSET if base == Base.SECOND else Warehouse.Docs.UNSET\n",
    ),
    (
        "apps/catalog/service.py",
        "        stores |= Q(base=base, warehouse_ref=ref)\n",
        "        stores |= Q(warehouse_ref=ref)\n",
    ),
    (
        "apps/catalog/service.py",
        "    if row.base == Base.SECOND and docs != Warehouse.Docs.WITHOUT:\n",
        "    if False:\n",
    ),
    # Остаток по схеме владельца (D-169): без документов — склад второй базы и резерв всех
    # заказов; с документами — меньшее из официальной базы и склада.
    (
        "apps/catalog/service.py",
        "    return Warehouse.objects.filter(base=Base.SECOND, is_active=True).exists()\n",
        "    return False\n",
    ),
    (
        "apps/catalog/service.py",
        "docs = Warehouse.Docs.WITHOUT if base == Base.SECOND else Warehouse.Docs.UNSET\n",
        "docs = Warehouse.Docs.UNSET\n",
    ),
    (
        "apps/catalog/service.py",
        "    return _stock_on(ids, Q(base=base))\n",
        "    return _stock_on(ids, Q())\n",
    ),
    (
        "apps/orders/service.py",
        "    if not every_mode and (catalog.two_bases() or not catalog.shared_stock()):\n",
        "    if not every_mode and not catalog.shared_stock():\n",
    ),
    (
        "apps/orders/service.py",
        "    if not every_mode and (catalog.two_bases() or not catalog.shared_stock()):\n",
        "    if catalog.two_bases() or not catalog.shared_stock():\n",
    ),
    (
        "apps/orders/service.py",
        "            return stock, _reserved(ids, docs, exclude=exclude, every_mode=True)\n",
        "            return stock, _reserved(ids, docs, exclude=exclude)\n",
    ),
    (
        "apps/orders/service.py",
        "pid: (min(have, shelf[pid]), min(free, shelf[pid] - every.get(pid, Decimal(0))))",
        "pid: (have, free)",
    ),
    (
        "apps/orders/service.py",
        "        out[pid] = (on_shelf, min(papers[pid] - held.get(pid, Decimal(0)), on_shelf))\n",
        "        out[pid] = (on_shelf, papers[pid] - held.get(pid, Decimal(0)))\n",
    ),
    (
        "apps/orders/service.py",
        "            if not (catalog.two_bases() and docs_mode == Order.Docs.WITHOUT):\n",
        "            if True:\n",
    ),
    # Права ролей (T37, D-172): поправки руководителя поверх умолчаний и пределы правки.
    (
        "apps/accounts/permissions.py",
        "            if not sections_of(request.user) & set(sections):\n",
        "            if False:\n",
    ),
    (
        "apps/accounts/permissions.py",
        "            if not has_action(request.user, action):\n",
        "            if request.user.role not in ACTIONS[action]:\n",
    ),
    (
        "apps/accounts/permissions.py",
        "                sections.discard(code)\n",
        "                pass\n",
    ),
    (
        "apps/accounts/permissions.py",
        "                sections.add(code)\n",
        "                pass\n",
    ),
    (
        "apps/accounts/permissions.py",
        "    if found is not None:\n        return found\n",
        "",
    ),
    (
        "apps/accounts/roles.py",
        "    return [home, *rest] if home in sections else rest\n",
        "    return [home, *rest]\n",
    ),
    ("apps/accounts/roles.py", "    if role in LEADS:\n", "    if role:\n"),
    (
        "apps/accounts/service.py",
        "    if _locked(kind, code) and actor.role != OWNER:\n",
        "    if False:\n",
    ),
    (
        "apps/accounts/service.py",
        "        if wanted != was and not _may_set(actor, kind, code, wanted):\n",
        "        if False:\n",
    ),
    ("apps/accounts/service.py", "    return has_action(actor, code)\n", "    return True\n"),
    (
        "apps/accounts/service.py",
        "    if role not in editable_roles(actor.role):\n"
        '        raise ApiProblem(403, "forbidden")\n',
        "",
    ),
    (
        "apps/accounts/service.py",
        "        if wanted == default:\n            if row is not None:\n"
        "                row.delete()\n        elif",
        "        if",
    ),
    (
        "apps/accounts/service.py",
        "    if actor.role == Role.SALES_HEAD:\n        return []\n",
        "",
    ),
    (
        "apps/accounts/service.py",
        "    if wanted != was:\n        data = ",
        "    if False:\n        data = ",
    ),
    ("apps/audit/api.py", "    return rows.filter(actor=user)\n", "    return rows\n"),
    ("config/api.py", '        "menu": menu_of(user),\n', '        "menu": [],\n'),
    # Проверка защиты (T40): вход в консоль, контролёр агента, чужой текст в запросе, формулы.
    ("config/urls.py", "admin.site.login = admin_login\n", ""),
    ("apps/agent/rules.py", r'r"\bя\W+(\w+\W+){0,3}?(', r'r"\bя\W+(\w+\W+){0}('),
    ("apps/agent/rules.py", ")|живой человек|", ")|"),
    ("apps/agent/rules.py", '|реальный человек"\n', '"\n'),
    ("apps/agent/rules.py", 'r"|настоящий человек|', 'r"|'),
    ("apps/agent/rules.py", r"|не бот\b|", "|"),
    ("apps/agent/rules.py", r"не робот\b|не (ии", "не (ии"),
    ("apps/agent/rules.py", r'|не (ии|нейросеть)\b"', '"'),
    ("apps/agent/rules.py", "(говорит|общается|пишет) человек", "(говорит|общается) человек"),
    ("apps/agent/rules.py", "|адаммын|", "|"),
    ("apps/agent/rules.py", '|бот емес"', '"'),
    ("apps/agent/rules.py", 'rf"(?<![{LETTER}])(тг|', 'rf"(тг|'),
    ("apps/agent/rules.py", 'cny)(?![{LETTER}])"', 'cny)"'),
    (
        "apps/agent/rules.py",
        r'AMOUNT_BEFORE = r"(\d[\d\s.,]*)$"',
        r'AMOUNT_BEFORE = r"(\d[\d\s.,]*)"',
    ),
    (
        "apps/agent/rules.py",
        r'AMOUNT_AFTER = r"\s?(\d[\d\s.,]*)"',
        r'AMOUNT_AFTER = r"\s?(\d[\d\s.,]*)x"',
    ),
    (
        "apps/agent/rules.py",
        "        found.append(_amount(near.group(1)) if near else None)\n",
        "        found += [_amount(near.group(1))] if near else []\n",
    ),
    (
        "apps/agent/rules.py",
        "    found += [_amount(match.group(1)) for match in re.finditer(PER_UNIT, low)]\n",
        "",
    ),
    (
        "apps/agent/rules.py",
        "    if any(value not in allowed for value in _sums(low)):\n",
        "    if False:\n",
    ),
    ("apps/agent/rules.py", '    if re.search(PROMISE, low):\n        return "money"\n', ""),
    ("apps/agent/rules.py", r'r"скидк\w*|скидочк\w*|уступ', 'r"уступ'),
    ("apps/agent/rules.py", r"|бесплатн\w*|", "|"),
    ("apps/agent/rules.py", r'|тегин\b"', '"'),
    (
        "apps/agent/prompt.py",
        'lambda found: found.group(1) + "＃", text or "")\n',
        'lambda found: found.group(1) + "#", text or "")\n',
    ),
    (
        "apps/agent/prompt.py",
        "    body = quote(message.text or message.transcript)\n",
        "    body = message.text or message.transcript\n",
    ),
    ("apps/agent/prompt.py", "{quote(item['excerpt'])}", "{item['excerpt']}"),
    ("apps/agent/prompt.py", " + quote(previous))", " + previous)"),
    (
        "apps/agent/learning.py",
        'out.append(prompt.quote("\\n".join(lines)))',
        'out.append("\\n".join(lines))',
    ),
    ("apps/agent/learning.py", "{prompt.quote(lesson.situation)}", "{lesson.situation}"),
    ("apps/agent/learning.py", "{prompt.quote(lesson.answer) or", "{lesson.answer or"),
    ("apps/agent/profiles.py", " + prompt.quote(said)]", " + said]"),
    (
        "apps/printing/service.py",
        '                    cell.data_type = "s"\n',
        "                    pass\n",
    ),
    (
        "apps/pricelists/render.py",
        "    return printing.workbook_bytes(book)\n",
        "    import io\n\n    out = io.BytesIO()\n    book.save(out)\n    return out.getvalue()\n",
    ),
    # Вторая база 1С в книге продаж и проверке оплат (T38, D-171).
    (
        "apps/ledger/service.py",
        'return ref if base == Base.MAIN else f"{SECOND_MARK}{ref}"',
        "return ref",
    ),
    (
        "apps/ledger/service.py",
        "    return Base.SECOND if Sale.objects.filter(base=Base.SECOND).exists() else Base.MAIN\n",
        "    return Base.MAIN\n",
    ),
    ("apps/ledger/service.py", '    if docs == "with":\n        return Base.MAIN\n', ""),
    (
        "apps/ledger/service.py",
        '    rows = Counterparty.objects.filter(base=base, is_active=True).order_by("pk")',
        '    rows = Counterparty.objects.filter(is_active=True).order_by("pk")',
    ),
    (
        "apps/ledger/service.py",
        "for row in Counterparty.objects.filter(base=base)}",
        "for row in Counterparty.objects.all()}",
    ),
    (
        "apps/ledger/service.py",
        "    rows = model.objects.filter(base=base).only(",
        "    rows = model.objects.only(",
    ),
    (
        "apps/ledger/service.py",
        "    rows = Payment.objects.filter(base=base).only(",
        "    rows = Payment.objects.only(",
    ),
    (
        "apps/ledger/service.py",
        "Sale.objects.filter(base=base, kind=Sale.Kind.SALE, onec_ref__in=raw)",
        "Sale.objects.filter(kind=Sale.Kind.SALE, onec_ref__in=raw)",
    ),
    (
        "apps/ledger/service.py",
        "    return rate / times if rate > 0 and times > 0 else None",
        "    return rate / times if rate > 0 and times > 0 else Decimal(1)",
    ),
    (
        "apps/ledger/service.py",
        "            amount = _tenge(_net(line, included), rate)",
        "            amount = _net(line, included)",
    ),
    (
        "apps/catalog/service.py",
        "        if in_tenge(price):\n            return price.value, price.period",
        "        if True:\n            return price.value, price.period",
    ),
    (
        "apps/catalog/service.py",
        "(vat and not kind.with_vat)",
        "False",
    ),
    (
        "apps/catalog/service.py",
        'item.get("ЦенаВключаетНДС") is not False',
        "True",
    ),
    (
        "apps/ledger/service.py",
        "            products = catalog.ids_by_ref(base)\n",
        "            products = catalog.ids_by_ref()\n",
    ),
    (
        "apps/payments/service.py",
        'if (sale["base"] != Base.MAIN or order["docs"] == "with")',
        'if order["docs"] == "with"',
    ),
    # Заказы в карточке клиента (T62, круг 66): число — только тех, что видит сотрудник.
    ("apps/orders/service.py", '"orders_total": own.count(),', '"orders_total": len(last),'),
    # Долг — остаток (D-296): часть оплаты и возврат вычтены. Оплата за 2 заказа — человеку (D-297).
    (
        "apps/orders/service.py",
        "return order.total if order.left_sum is None else order.left_sum",
        "return order.total",
    ),
    (
        "apps/payments/service.py",
        'pay["total"] if len(named) == 1 else ZERO',
        'pay["total"] if len(found) == 1 else ZERO',
    ),
    # Количество помнит свою единицу (D-298). Штучный товар — целым числом (D-299).
    (
        "apps/orders/service.py",
        "shown if shown and shown == (units or {}).get(product.pk) else product.unit",
        "product.unit",
    ),
    (
        "apps/orders/service.py",
        "if catalog.by_piece(line.unit) and line.quantity % 1)",
        "if False)",
    ),
    # Состав заказа сменился (D-304), отказ от оплаченного заказа (D-305).
    (
        "apps/orders/service.py",
        "        if order.stage in AFTER_DOCUMENTS:",
        "        if False:",
    ),
    (
        "apps/orders/service.py",
        '    if order.refund_asked_at:\n        raise ApiProblem(409, "refund_asked")\n',
        "    pass\n",
    ),
    (
        "apps/orders/service.py",
        "    order.reserved_until, order.refund_asked_at = None, None\n",
        "    order.reserved_until = None\n",
    ),
    # Вернули весь товар (D-317): заказ закрыт без «Оплачено», оплату человека CRM не возвращает.
    (
        "apps/orders/service.py",
        "if whole and order.stage == Stage.PAYMENT and order.shipped_at is not None:",
        "if whole and order.shipped_at is not None:",
    ),
    (
        "apps/payments/service.py",
        "and strong and (new or part) and",
        "and strong and",
    ),
    (
        "apps/payments/service.py",
        "whole = returned > ZERO and due < SMALL",
        "whole = returned > ZERO",
    ),
    # Исправленная накладная (D-319): состав сверяется, каждая база — отдельно.
    (
        "apps/orders/service.py",
        "if _composition(now) != _composition(lines):",
        "if False:",
    ),
    (
        "apps/orders/service.py",
        "    if task.base != _own_base(order):  # форму",
        "    if False:  # форму",
    ),
    # Общий поиск (D-320): складу суммы не подтверждает, чужой номер накладной не находит.
    (
        "apps/orders/service.py",
        "money_text(text) if sees_prices(user) else None",
        "money_text(text)",
    ),
    (
        "apps/onec/service.py",
        "WriteTask.objects.filter(same, doc=doc, status=WriteTask.Status.DONE)",
        "WriteTask.objects.filter(same)",
    ),
    # Долг по 1С (D-316): «не знаем» — не ноль, пропавший покупатель без долга, заказ не держит.
    (
        "apps/ledger/service.py",
        '"owed": owed.get(ref, Decimal(0)) if owed else None',
        '"owed": owed.get(ref, Decimal(0))',
    ),
    (
        "apps/ledger/service.py",
        "lost.update(is_active=False, owed=None)",
        "lost.update(is_active=False)",
    ),
    ("apps/orders/service.py", '"onec_debt": "info"', '"onec_debt": "approval"'),
    # Уведомление на устройство (D-314): закрытый вход молчит, чужой адрес не проходит.
    ("apps/alerts/service.py", "        login__ended_at=None,\n", ""),
    ("apps/alerts/service.py", "HOURS = (8, 20)", "HOURS = (0, 24)"),
    ("apps/alerts/webpush.py", "        and HOST.fullmatch(host) is not None\n", ""),
    # Отказ и возвращение клиента (D-313): прежний менеджер, срок, чужая сделка.
    (
        "apps/deals/service.py",
        "        _came_back(client_id, source=source, pick=pick)\n        return\n",
        "        return\n",
    ),
    (
        "apps/deals/service.py",
        '"note": old.lost_note if seen else ""',
        '"note": old.lost_note',
    ),
    (
        "apps/deals/service.py",
        "        if not can_return(deal):\n"
        '            raise ApiProblem(409, "deal_stays_closed")\n',
        "",
    ),
    # Лист ожидания (D-312): заказ закрывает запись, разобранный товар клиенту не обещают.
    (
        "apps/orders/service.py",
        "    demand.order_took(order, list(order.lines.all()))\n",
        "",
    ),
    (
        "apps/demand/service.py",
        "            if have <= 0:\n                _sold_again(row)\n",
        "",
    ),
    (
        "apps/demand/service.py",
        " + own.get((row.order_id, row.product_id), Decimal(0))",
        "",
    ),
    # Документ о качестве (D-310): просроченный не уходит, просьба снимается вместе с заказом.
    (
        "apps/orders/service.py",
        "        if any(library.expired(known[pk]) for pk in wanted):",
        "        if False:",
    ),
    (
        "apps/orders/service.py",
        "    order.save()\n    library.drop_asks(order.pk)\n",
        "    order.save()\n",
    ),
    ("apps/agent/rules.py", r"|\bжалу\w+|", r"|жалу\w+|"),
    # Образцы (D-309): отказ снимает заявку, «Готово» не закрывает отзыв, отзыв не для склада.
    (
        "apps/samples/service.py",
        "        if not item.lines.filter(missing=False).exists():",
        "        if False:",
    ),
    (
        "apps/deals/service.py",
        "    done = done[: max(len(done) - waiting, 0)]\n",
        "",
    ),
    (
        "apps/stock/service.py",
        "    if item.status not in SAMPLE_VIEWS:",
        "    if False:",
    ),
    # Резерв и коробка (D-306, D-307): снятый резерв свободен, отметка — на свой состав.
    (
        "apps/orders/service.py",
        "        Q(order__reserve_released_at=None) | Q(order__paid_at__isnull=False)\n"
        "        | Q(order__packed_at__isnull=False),\n",
        "",
    ),
    (
        "apps/orders/service.py",
        "            if seen is not None and seen != stamp(order.changed_at):",
        "            if False:",
    ),
    (
        "apps/orders/service.py",
        "        _leave_box(order)  # лишнее надо выложить: сборка заново",
        "        order.packed_at, order.packed_by = None, None",
    ),
    # Склад не видит сумм (D-308).
    (
        "apps/orders/service.py",
        "exclude(kind__in=(File.Kind.ORDER, File.Kind.INVOICE))",
        "all()",
    ),
    # Отпуск (D-302): лиды идут мимо отпускника, возврат не трогает чужое. Раздача (D-303).
    (
        "apps/channels/service.py",
        "    takers -= set(deals.away())\n",
        "",
    ),
    (
        "apps/deals/service.py",
        'items.get("clients", []), created_at__gt=row.made_at)',
        'items.get("clients", []))',
    ),
    (
        "apps/deals/service.py",
        "            given[who] += 1\n",
        "",
    ),
    # CRM пишет сама только людям карточки (D-300). Переписка идёт за телефоном (D-301).
    (
        "apps/channels/service.py",
        'known = Q(phone="") | clients.on_card()',
        "known = Q()",
    ),
    (
        "apps/channels/service.py",
        "return rows.exclude(client_id=client_id).update(client_id=client_id)",
        "return rows.filter(client_id=None).update(client_id=client_id)",
    ),
    # Заявка с сайта с негодным номером (D-294): карточка и сделка есть, номер — в заметке.
    (
        "apps/website/service.py",
        "        lead.problem = problem.code\n        contacts = []",
        "        lead.problem = problem.code",
    ),
    # Кто не видит переписку клиентов (D-293): имена номеров — тому, кто видит все номера.
    (
        "apps/channels/service.py",
        '    if not has_action(user, "chat.all"):\n        return []\n    found = Counter(',
        "    found = Counter(",
    ),
    (
        "apps/orders/service.py",
        "    own = visible(user).filter(client=client)\n",
        "    own = Order.objects.filter(client=client)\n",
    ),
]


def run_tests() -> bool:
    result = subprocess.run(
        ["uv", "run", "pytest", "-q", "-x", "-p", "no:cacheprovider"],
        cwd=BACKEND,
        capture_output=True,
        text=True,
    )
    return result.returncode == 0


def main(args: list[str]) -> int:
    # Ключей нет. «--help» раньше запускал порчи поверх чужого прогона (уроки 141 и 406).
    if args:
        print(__doc__)
        return 0 if args[0] in ("-h", "--help") else 2
    if not run_tests():
        print("STOP: tests fail before any mutation. Fix the tests first.")
        return 2
    bad = 0
    for path, old, new in MUTATIONS:
        target = BACKEND / path
        source = target.read_bytes().decode("utf-8")
        if old not in source:
            print(f"STALE     {path}: text not found: {old[:50]!r}")
            bad += 1
            continue
        target.write_bytes(source.replace(old, new).encode("utf-8"))
        try:
            survived = run_tests()
        finally:
            target.write_bytes(source.encode("utf-8"))
        print(f"{'SURVIVED' if survived else 'killed  '}  {path}: {old[:50]!r}")
        bad += 1 if survived else 0
    print(f"Mutations: {len(MUTATIONS)}. Problems: {bad}.")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
