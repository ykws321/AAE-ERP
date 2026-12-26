"""Раздел «Кампании» (S40): рассылка WhatsApp по сегменту (вкладка «Кампании и рассылки»).

Правила рассылок:
1. Сообщение получает клиент с записанным согласием, который сам писал компании (D-076).
2. Каждое сообщение даёт способ отказаться: слово «стоп». «Стоп» снимает согласие.
3. Клиент получает не больше 1 сообщения рассылки за 7 дней.
4. Рассылка идёт в часы и дни номера и не раньше 9:00 и не позже 20:00.
5. Ответ клиенту важнее рекламы: клиент ждёт ответа — его сообщение рассылки ждёт.
6. Рассылку больше чем на 100 контактов утверждает РОП.
7. Сегмент от 200 контактов: 10% — контрольная группа без сообщения. 2 варианта текста —
   только в сегменте от 200 контактов.
8. Лимит номера «номера с перепиской в день» и пауза между сообщениями (D-062).
"""

import random
import re
from collections import Counter
from datetime import datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.db import IntegrityError, transaction
from django.db.models import Count, Max, Q
from django.utils import timezone

from apps.accounts.permissions import has_action
from apps.agent import service as agent
from apps.audit.service import named, record
from apps.catalog import service as catalog
from apps.channels import service as channels
from apps.clients import service as clients
from apps.deals import service as deals
from apps.demand import service as demand
from apps.jobs import service as jobs
from apps.onec import service as onec
from apps.orders import service as orders
from apps.printing import service as printing
from apps.reports import service as reports
from config import net
from config.edits import need_seen
from config.errors import ApiProblem
from config.numbers import percent

from .models import AutoMessage, AutoSent, Campaign, Chain, ChainRun, Recipient

# Чем журнал действий называет записи модуля (D-238).
named(Campaign, "name", seen="campaigns")
named(Chain, "name", seen="campaigns")

SEGMENTS = ("all", "risk", "lost", "debtors", "active", "leads", "city", "class_a", "waitlist",
            "product", "white_spot", "stopped")  # fmt: skip
# Окна сегментов, дней: класс A и «белое пятно» — по году отгрузок, товар и лист ожидания — 90.
YEAR_DAYS, PRODUCT_DAYS = 365, 90
APPROVAL_FROM = 100  # больше 100 контактов — решение РОП
CONTROL_FROM = 200  # от 200 контактов — контрольная группа 10%
CONTROL_SHARE = 10
WEEK = timedelta(days=7)
RESULT_DAYS = 14
# Реклама не идёт раньше 9:00 и позже 20:00 по времени клиента.
EARLIEST, LATEST = time(9, 0), time(20, 0)
PAGE = 50  # кампаний в списке этапа сразу; больше — по «Показать ещё»
MAX_NAME, MAX_TEXT = 120, 1000
MAX_NOTE = 500
MAX_SUBJECT = 160  # тема письма кампании с почтового ящика (S75)
STOP_LINE = "\n\nНе хотите получать рассылку — ответьте «стоп»."
SEND_JOB = "campaigns.send"


def _need(user, action: str):
    if not has_action(user, action):
        raise ApiProblem(403, "forbidden")


def _rows():
    """Кампании с числом отправленных сообщений: 1 запрос на список."""
    return Campaign.objects.select_related(
        "channel", "product", "created_by", "approved_by"
    ).annotate(sent_count=Count("recipients", filter=_went("recipients__")))


def _get(campaign_id: int, *, lock=False) -> Campaign:
    rows = Campaign.objects.select_related("channel", "product", "created_by", "approved_by")
    if lock:
        rows = rows.select_for_update(of=("self",))
    found = rows.filter(pk=campaign_id).first()
    if found is None:
        raise ApiProblem(404, "not_found")
    return found


# ---------- Сегмент ----------


def _group(data: dict, field: str) -> str:
    """Группа товара сегмента. Группу переименовали в 1С — отказ: иначе «не берёт группу» взяло бы
    и тех, кто её берёт, и рассылка ушла бы не тем (T62)."""
    name = str(data.get(field) or "").strip()
    if not name:
        raise ApiProblem(422, "group_required")
    if name not in catalog.group_names():
        raise ApiProblem(422, "group_gone")
    return name


def _target(data: dict) -> dict:
    """Сегмент и его параметры: город, товар, группы. 1 проверка для preview, save и launch."""
    segment = str(data.get("segment") or "")
    if segment not in SEGMENTS:
        raise ApiProblem(422, "bad_segment")
    target = {"segment": segment, "city": "", "product_id": None, "group": "",
              "group_without": ""}  # fmt: skip
    if segment == "city":
        target["city"] = " ".join(str(data.get("city") or "").split())
        if not clients.city_name(target["city"]):
            raise ApiProblem(422, "city_required")
    if segment in ("product", "waitlist") and data.get("product_id") is not None:
        if not catalog.known_ids({data["product_id"]}):
            raise ApiProblem(422, "segment_product")
        target["product_id"] = data["product_id"]
    if segment == "product" and target["product_id"] is None:
        raise ApiProblem(422, "product_required")
    if segment == "stopped":
        # Перестали брать группу (S77): брали за год, не брали 90 дней.
        target["group"] = _group(data, "group")
    if segment == "white_spot":
        target["group"] = _group(data, "group")
        target["group_without"] = _group(data, "group_without")
        if target["group"] == target["group_without"]:
            raise ApiProblem(422, "same_group")
    return target


def _target_of(campaign: Campaign) -> dict:
    return {"segment": campaign.segment, "city": campaign.city,
            "product_id": campaign.product_id, "group": campaign.group,
            "group_without": campaign.group_without}  # fmt: skip


def segment_clients(target: dict) -> set[int] | None:
    """Клиенты сегмента до правил рассылки. None — все клиенты с согласием."""
    segment = target["segment"]
    if segment == "class_a":
        return reports.grade_clients("A", YEAR_DAYS)
    if segment == "waitlist":
        return demand.waiting_clients(PRODUCT_DAYS, target["product_id"])
    if segment == "product":
        return orders.product_buyers({target["product_id"]}, PRODUCT_DAYS)
    if segment == "stopped":
        ids = catalog.group_products(target["group"])
        return orders.product_buyers(ids, YEAR_DAYS) - orders.product_buyers(ids, PRODUCT_DAYS)
    if segment == "white_spot":
        have = orders.product_buyers(catalog.group_products(target["group"]), YEAR_DAYS)
        without = orders.product_buyers(catalog.group_products(target["group_without"]), YEAR_DAYS)
        return have - without
    if segment == "risk":
        return deals.rhythm_clients(("risk", "high", "sleeping"))
    if segment == "lost":
        return deals.rhythm_clients(("lost",))
    if segment == "debtors":
        return orders.overdue_clients()
    if segment == "active":
        return orders.buyers(60)
    if segment == "leads":
        return deals.stale_leads(3)
    if segment == "city":
        return clients.in_city(target["city"])
    return None  # «Все клиенты с согласием»


def audience(target: dict, channel_id: int) -> dict:
    """Кому уйдёт рассылка: сегмент → согласие → диалог номера, где клиент писал сам."""
    base = segment_clients(target)
    agreed = clients.consenting(base)
    dialogs = channels.mailing_dialogs(channel_id, agreed)
    total = len(agreed) if base is None else len(base)
    return {
        "segment": total,
        "no_consent": 0 if base is None else len(base) - len(agreed),
        "no_dialog": len(agreed) - len(dialogs),
        "dialogs": dialogs,
    }


# ---------- Сегменты от ИИ (S77, D-138) ----------

SUGGEST_KIND = "segments"  # строка расхода модели
# Виды сегментов, которые предлагает модель: параметры — только группы товаров из сводки.
SUGGESTED = ("stopped", "white_spot", "class_a", "risk", "lost", "waitlist", "active", "leads")
MAX_SUGGESTIONS = 5
SUGGEST_SYSTEM = (
    "Ты помогаешь маркетологу компании AlmatyAgroExport выбрать сегменты клиентов для рассылки. "
    "Компания поставляет сырьё для пищевых производств: начинки, глазури, специи, орехи.\n"
    "Тебе дана сводка: только числа клиентов по готовым сегментам и по группам товаров. "
    "Данных о людях в сводке нет.\n"
    "Предложи до 5 сегментов, где рассылка даст заказы. Каждый сегмент — 1 вид из списка:\n"
    "- stopped: перестали брать группу (брали за год, не брали 90 дней); поле group;\n"
    "- white_spot: берут группу group и не берут группу group_without за год;\n"
    "- class_a, risk, lost, waitlist, active, leads: готовые сегменты без полей.\n"
    "Группы бери только из сводки. Сегмент без клиентов не предлагай.\n"
    'Ответь только объектом JSON: {"segments": [{"title": "название до 60 знаков", '
    '"why": "1 предложение: почему этот сегмент", "segment": "stopped", "group": "", '
    '"group_without": ""}]}.'
)


def _summary() -> str:
    """Сводка для модели: числа клиентов по сегментам и группам. Имён, телефонов, городов нет."""
    lines = ["# Готовые сегменты: клиентов"]
    for kind in ("class_a", "risk", "lost", "waitlist", "active", "leads"):
        lines.append(f"- {kind}: {len(segment_clients({'segment': kind, 'product_id': None}))}")
    lines.append("\n# Группы товаров: клиентов за 90 дней; за год; перестали брать")
    for name in catalog.group_names():
        ids = catalog.group_products(name)
        year = orders.product_buyers(ids, YEAR_DAYS)
        if year:
            recent = orders.product_buyers(ids, PRODUCT_DAYS)
            lines.append(f"- {name}: {len(recent)}; {len(year)}; {len(year - recent)}")
    return "\n".join(lines)


def _proposal(item, taken: set) -> dict | None:
    """1 предложение модели → фильтр сегмента. Фильтр проверяет та же функция, что и форму."""
    if not isinstance(item, dict) or item.get("segment") not in SUGGESTED:
        return None
    try:
        target = _target({"segment": item["segment"], "group": item.get("group"),
                          "group_without": item.get("group_without")})  # fmt: skip
    except ApiProblem:
        return None  # группы нет в базе или группы совпали: такого сегмента нет
    key = tuple(sorted(target.items(), key=lambda pair: pair[0]))
    found = segment_clients(target)
    if key in taken or not found:
        return None
    taken.add(key)
    return {
        "title": " ".join(str(item.get("title") or "").split())[:60],
        "why": " ".join(str(item.get("why") or "").split())[:200],
        "target": target,
        "size": len(found),
        "consent": len(clients.consenting(found)),
    }


def suggest(user, *, request=None) -> list[dict]:
    """Сегменты от модели ИИ по кнопке маркетолога или РОП. Кампанию из них создаёт человек."""
    _need(user, "campaigns.work")
    text = agent.ask_text(SUGGEST_KIND, SUGGEST_SYSTEM, _summary(), max_tokens=1200)
    items = (net.embedded(text) or {}).get("segments")
    taken: set = set()
    result = []
    for item in items if isinstance(items, list) else []:
        made = _proposal(item, taken)
        if made is not None:
            result.append(made)
        if len(result) == MAX_SUGGESTIONS:
            break
    record("campaigns.segments_suggested", actor=user, request=request,
           data={"count": len(result)})  # fmt: skip
    return result


def _control(size: int) -> int:
    return size * CONTROL_SHARE // 100 if size >= CONTROL_FROM else 0


def preview(user, data: dict) -> dict:
    _need(user, "campaigns.work")
    channel = _channel(data.get("channel_id"))
    found = audience(_target(data), channel["id"])
    size = len(found["dialogs"])
    control = _control(size)
    return {
        "segment": found["segment"],
        "no_consent": found["no_consent"],
        "no_dialog": found["no_dialog"],
        "recipients": size - control,
        "control": control,
        "approval": size - control > APPROVAL_FROM,
        "ab": size >= CONTROL_FROM,
    }


def _rules(channel_id) -> dict | None:
    """Правила номера рассылки. Отправку с номера сняли — None."""
    return next((row for row in channels.mailing_channels() if row["id"] == channel_id), None)


def _channel(channel_id) -> dict:
    found = _rules(channel_id)
    if found is None:
        raise ApiProblem(422, "bad_channel")
    return found


def _able() -> set[int]:
    """Номера, с которых рассылка уходит сейчас: отправка включена, номер подключён, паузы нет."""
    return {
        row["id"] for row in channels.mailing_channels() if row["working"] and not row["paused"]
    }


def _known_fields(*texts: str) -> None:
    """Поле в тексте кампании одно: {прайс}. «Здравствуйте, {имя}!» ушло бы клиенту со скобками."""
    if any(PLACEHOLDER.search(text.replace(PRICE_FIELD, "")) for text in texts):
        raise ApiProblem(422, "bad_placeholder")


def _fields(data: dict) -> dict:
    name = " ".join(str(data.get("name") or "").split())[:MAX_NAME]
    text = str(data.get("text") or "").strip()
    text_b = str(data.get("text_b") or "").strip()
    if not name:
        raise ApiProblem(422, "campaign_name_required")
    if not text:
        raise ApiProblem(422, "text_required")
    if len(text) > MAX_TEXT or len(text_b) > MAX_TEXT:
        raise ApiProblem(422, "too_long")
    _known_fields(text, text_b)
    target = _target(data)
    channel = _channel(data.get("channel_id"))
    subject = " ".join(str(data.get("subject") or "").split())
    if len(subject) > MAX_SUBJECT:
        raise ApiProblem(422, "too_long")
    # Письмо без темы попадает в спам чаще: у кампании с ящика тема обязательна (S75).
    if channel["kind"] == "email" and not subject:
        raise ApiProblem(422, "subject_required")
    return {"name": name, "text": text, "text_b": text_b, "channel_id": data.get("channel_id"),
            "subject": subject if channel["kind"] == "email" else "", **target}  # fmt: skip


def save(user, data: dict, campaign_id: int | None = None, *, request=None) -> Campaign:
    """Черновик кампании: создать или изменить. Запущенную кампанию изменить нельзя."""
    _need(user, "campaigns.work")
    fields = _fields(data)
    with transaction.atomic():
        if campaign_id is None:
            campaign = Campaign.objects.create(created_by=user, **fields)
        else:
            campaign = _get(campaign_id, lock=True)
            if campaign.status != Campaign.Status.DRAFT:
                raise ApiProblem(409, "campaign_stage")
            need_seen(request, campaign.updated_at)
            for name, value in fields.items():
                setattr(campaign, name, value)
            campaign.save()
    record("campaigns.saved", actor=user, request=request, obj=campaign,
           data={"segment": campaign.segment})  # fmt: skip
    return campaign


def launch(user, campaign_id: int, *, request=None) -> Campaign:
    """Запуск: список получателей фиксируется. Больше 100 контактов — ждёт РОП."""
    _need(user, "campaigns.work")
    now = timezone.now()
    with transaction.atomic():
        campaign = _get(campaign_id, lock=True)
        if campaign.status != Campaign.Status.DRAFT:
            raise ApiProblem(409, "campaign_stage")
        need_seen(request, campaign.updated_at)
        _known_fields(campaign.text, campaign.text_b)
        if len(campaign.text) > MAX_TEXT:  # черновик системы с длинным названием товара
            raise ApiProblem(422, "too_long")
        # Черновик мог лежать долго: его город, товар и группы проверяем заново.
        found = audience(_target(_target_of(campaign)), campaign.channel_id)["dialogs"]
        if not found:
            raise ApiProblem(409, "no_recipients")
        # 2 варианта текста сравнивают в сегменте от 200 контактов: на малом сегменте разница —
        # случайность.
        if campaign.text_b and len(found) < CONTROL_FROM:
            raise ApiProblem(409, "ab_small")
        people = sorted(found)
        control = set(random.Random(campaign.pk).sample(people, _control(len(people))))
        rows, turn = [], 0
        for client_id in people:
            variant = "a"
            if client_id not in control:
                variant = "b" if campaign.text_b and turn % 2 else "a"
                turn += 1
            rows.append(
                Recipient(
                    campaign=campaign, client_id=client_id, dialog_id=found[client_id],
                    variant=variant, control=client_id in control, due_at=now,
                )
            )  # fmt: skip
        Recipient.objects.bulk_create(rows)
        campaign.size, campaign.control_size = len(people) - len(control), len(control)
        campaign.return_note = ""
        if campaign.size > APPROVAL_FROM and not has_action(user, "campaigns.approve"):
            campaign.status = Campaign.Status.APPROVAL
        else:
            campaign.status = Campaign.Status.RUNNING
            campaign.started_at = now
            if campaign.size > APPROVAL_FROM:
                campaign.approved_by, campaign.approved_at = user, now
        campaign.save()
    record("campaigns.launched", actor=user, request=request, obj=campaign,
           data={"size": campaign.size, "control": campaign.control_size,
                 "status": campaign.status})  # fmt: skip
    return campaign


def approve(user, campaign_id: int, *, request=None) -> Campaign:
    _need(user, "campaigns.approve")
    with transaction.atomic():
        campaign = _get(campaign_id, lock=True)
        if campaign.status != Campaign.Status.APPROVAL:
            raise ApiProblem(409, "campaign_stage")
        # Кампанию вернули, исправили и запустили снова: решают по тому тексту, который видят.
        need_seen(request, campaign.updated_at)
        _known_fields(campaign.text, campaign.text_b)
        now = timezone.now()
        campaign.status, campaign.started_at = Campaign.Status.RUNNING, now
        campaign.approved_by, campaign.approved_at = user, now
        campaign.save()
    record("campaigns.approved", actor=user, request=request, obj=campaign)
    return campaign


def give_back(user, campaign_id: int, note: str, *, request=None) -> Campaign:
    """РОП не согласен: кампания снова черновик, автор видит причину. Получателей соберёт запуск."""
    _need(user, "campaigns.approve")
    note = note.strip()
    if not note:
        raise ApiProblem(422, "campaign_note_required")
    if len(note) > MAX_NOTE:
        raise ApiProblem(422, "too_long")
    with transaction.atomic():
        campaign = _get(campaign_id, lock=True)
        if campaign.status != Campaign.Status.APPROVAL:
            raise ApiProblem(409, "campaign_stage")
        need_seen(request, campaign.updated_at)
        campaign.recipients.all().delete()
        campaign.size = campaign.control_size = 0
        campaign.status, campaign.return_note = Campaign.Status.DRAFT, note
        campaign.save()
    record("campaigns.returned", actor=user, request=request, obj=campaign)
    return campaign


def stop(user, campaign_id: int, *, request=None) -> Campaign:
    """Стоп: несланные сообщения не уйдут. Уже отправленные остаются в диалогах.

    Черновик уходит в «Остановлены» так же: CRM готовит их сама каждый месяц, а убрать лишний было
    нельзя. «Повторить кампанию» возвращает его."""
    _need(user, "campaigns.work")
    with transaction.atomic():
        campaign = _get(campaign_id, lock=True)
        if campaign.status in (Campaign.Status.DONE, Campaign.Status.STOPPED):
            raise ApiProblem(409, "campaign_stage")
        campaign.status, campaign.finished_at = Campaign.Status.STOPPED, timezone.now()
        campaign.save()
        campaign.recipients.filter(state=Recipient.State.PENDING).update(
            state=Recipient.State.SKIPPED, reason="stopped"
        )
    record("campaigns.stopped", actor=user, request=request, obj=campaign)
    return campaign


# ---------- Отправка ----------


def join_clients(source_id: int, target_id: int) -> None:
    """Слияние карточек: обе были в 1 рассылке. Остаётся строка, по которой сообщение ушло:
    1 человек не получает рассылку второй раз."""
    own = {row.campaign_id: row for row in Recipient.objects.filter(client_id=target_id)}
    for row in Recipient.objects.filter(client_id=source_id, campaign_id__in=own):
        kept = own[row.campaign_id]
        extra = kept if row.sent_at and not kept.sent_at else row
        extra.delete()


def hold_after_restore() -> dict:
    """База восстановлена из копии: кому уже написали после неё, CRM не знает (D-361).

    Кампании стоят, автосообщения и цепочки выключены. Включит их человек: тогда они идут по новым
    событиям. Шаги цепочек, срок которых пришёл, пропущены — они могли уйти до сбоя."""
    now = timezone.now()
    running = Campaign.objects.filter(status=Campaign.Status.RUNNING)
    Recipient.objects.filter(campaign__in=running, state=Recipient.State.PENDING).update(
        state=Recipient.State.SKIPPED, reason="stopped"
    )
    for run in ChainRun.objects.filter(state=ChainRun.State.RUNNING).select_related("chain"):
        steps = run.chain.steps
        while run.step < len(steps) and now >= run.started_at + timedelta(
            days=steps[run.step]["day"]
        ):
            run.log.append({"step": run.step, "did": "skip", "at": now.isoformat(),
                            "reason": "restored", "message": None})  # fmt: skip
            run.step += 1
        if run.step >= len(steps):
            run.state, run.finished_at = ChainRun.State.DONE, now
        run.save(update_fields=["step", "log", "state", "finished_at"])
    return {
        "campaigns": running.update(status=Campaign.Status.STOPPED, finished_at=now),
        "autos": AutoMessage.objects.filter(enabled=True).update(enabled=False),
        "chains": Chain.objects.filter(enabled=True).update(enabled=False),
    }


def _had_ad(client_id: int, now: datetime) -> bool:
    """Клиент получил рекламу за 7 дней: сообщение кампании, цепочки или рекламное
    автосообщение."""
    since = now - WEEK
    if Recipient.objects.filter(client_id=client_id, state=Recipient.State.SENT,
                                sent_at__gte=since).exists():  # fmt: skip
        return True
    if ChainRun.objects.filter(client_id=client_id, last_message_at__gte=since).exists():
        return True  # сообщение цепочки шагов (S103)
    ads = [kind for kind, spec in AUTO_KINDS.items() if spec["ads"]]
    return AutoSent.objects.filter(client_id=client_id, kind__in=ads, state=AutoSent.State.SENT,
                                   created_at__gte=since).exists()  # fmt: skip


def _in_hours(rules: dict, now: datetime) -> bool:
    local = timezone.localtime(now)
    if str(local.isoweekday()) not in rules["days"]:
        return False
    opens = max(rules["hours_from"], EARLIEST)
    closes = min(rules["hours_to"], LATEST)
    return opens <= local.time() < closes


def _pause(rules: dict, last: Recipient) -> timedelta:
    """Пауза номера между сообщениями рассылки: от и до, своя для каждого сообщения."""
    spread = max(rules["pause_to"] - rules["pause_from"], 0)
    return timedelta(minutes=rules["pause_from"] + (last.pk % (spread + 1)))


def _skip(row: Recipient, reason: str):
    row.state, row.reason = Recipient.State.SKIPPED, reason
    row.save(update_fields=["state", "reason"])


def sent_today(channel_id: int, now: datetime) -> int:
    """Сообщения рассылки с номера за местный день: по ним действует лимит номера (D-062)."""
    today = timezone.localtime(now).date()
    return Recipient.objects.filter(campaign__channel_id=channel_id, state=Recipient.State.SENT,
                                    sent_at__date=today).count()  # fmt: skip


def send_next(campaign: Campaign, now: datetime) -> str:
    """1 сообщение кампании, если правила номера позволяют. Ответ — что произошло."""
    # Отправку сняли при идущей рассылке: ждёт только эта кампания. Отказ здесь останавливал
    # весь обход, и кампании после неё молчали (T62, круг 60).
    rules = _rules(campaign.channel_id)
    if rules is None or rules["paused"] or not rules["working"]:
        return "channel_off"
    if not _in_hours(rules, now):
        return "hours"
    lane = Recipient.objects.filter(campaign__channel_id=campaign.channel_id,
                                    state=Recipient.State.SENT)  # fmt: skip
    last = lane.order_by("-sent_at", "-id").first()
    if last and now < last.sent_at + _pause(rules, last):
        return "pause"
    if sent_today(campaign.channel_id, now) >= rules["known_limit"]:
        return "limit"
    waiting = campaign.recipients.filter(state=Recipient.State.PENDING, control=False)
    row = waiting.filter(due_at__lte=now).order_by("due_at", "id").first()
    if row is None:
        if not waiting.exists():
            campaign.status, campaign.finished_at = Campaign.Status.DONE, now
            campaign.save(update_fields=["status", "finished_at"])
            record("campaigns.done", obj=campaign, data={"size": campaign.size})
            return "done"
        return "later"
    if not clients.consenting({row.client_id}):
        _skip(row, "no_consent")
        return "skipped"
    if _had_ad(row.client_id, now):
        row.due_at = now + timedelta(days=1)  # 1 рекламное сообщение в неделю
        row.save(update_fields=["due_at"])
        return "week"
    text = campaign.text_b if row.variant == "b" and campaign.text_b else campaign.text
    if PRICE_FIELD in text:
        prices = _price_text(row.client_id)
        if prices is None:
            _skip(row, "no_price")  # нет типа цен клиента или цен его товаров
            return "skipped"
        text = text.replace(PRICE_FIELD, prices)
    try:
        message_id = channels.send_mailing(row.dialog_id, text + STOP_LINE,
                                           subject=campaign.subject)  # fmt: skip
    except ApiProblem as problem:
        if problem.code == "client_waiting":
            row.due_at = now + timedelta(hours=3)
            row.save(update_fields=["due_at"])
            return "waiting"
        if problem.code == "number_paused":
            return "channel_off"
        _skip(row, problem.code)
        return "skipped"
    row.state, row.message_id, row.sent_at = Recipient.State.SENT, message_id, now
    row.save(update_fields=["state", "message_id", "sent_at"])
    return "sent"


@jobs.handler(SEND_JOB, every=60)
def _send_job(payload: dict) -> None:
    send_round()


def send_round(now: datetime | None = None) -> list[str]:
    """Раз в минуту: по 1 сообщению на номер от каждой идущей кампании."""
    now = now or timezone.now()
    done = []
    for campaign in Campaign.objects.filter(status=Campaign.Status.RUNNING).order_by("id"):
        with transaction.atomic():
            locked = Campaign.objects.select_for_update().get(pk=campaign.pk)
            if locked.status == Campaign.Status.RUNNING:
                done.append(send_next(locked, now))
    return done


# ---------- Списки и результат ----------


def _measure(sent: list, states: dict, replied: set, bought: dict) -> dict:
    """Метрики группы отправленных: доставка, прочтение, ответ, конверсия, выручка.

    База конверсии и выручки на сообщение — доставленные (вкладка «Кампании и рассылки»)."""
    delivered = [row for row in sent if states.get(row.message_id) in ("delivered", "read")]
    read = [row for row in delivered if states.get(row.message_id) == "read"]
    base = len(delivered) or len(sent)
    buyers = {row.client_id for row in sent if row.client_id in bought}
    revenue = sum((bought[client] for client in buyers), Decimal(0))
    return {
        "sent": len(sent),
        "delivered": percent(len(delivered), len(sent)),
        "read": percent(len(read), len(delivered)),
        "replied": percent(sum(1 for row in delivered if row.dialog_id in replied), len(delivered)),
        "conversion": percent(len(buyers), base),
        "revenue": revenue,
        "revenue_per_message": (revenue / base).quantize(Decimal("0.01"), ROUND_HALF_UP)
        if base
        else None,
        "base": base,
    }


def _bought(since: dict) -> dict[int, Decimal]:
    """Клиент → сумма заказов за 14 дней после его момента (сообщения или старта кампании)."""
    if not since:
        return {}
    window = timedelta(days=RESULT_DAYS)
    found = {}
    for client_id, moment, total in orders.orders_between(
        since, min(since.values()), max(since.values()) + window
    ):
        if since[client_id] < moment <= since[client_id] + window:
            found[client_id] = found.get(client_id, Decimal(0)) + (total or Decimal(0))
    return found


def results(campaign: Campaign) -> dict:
    """Метрики кампании: доставка, прочтение, ответ, заказы за 14 дней, отписка, чистый эффект."""
    rows = list(campaign.recipients.all())
    taken = [row for row in rows if row.state == Recipient.State.SENT]
    states = channels.message_states([row.message_id for row in taken])
    # Номер принял сообщение, а клиент его не получил: в метрики оно не входит (T62).
    sent = [row for row in taken if states.get(row.message_id) != "failed"]
    pairs = [(row.dialog_id, row.sent_at) for row in sent]
    replied = channels.replied_after(pairs)
    stopped = channels.stopped_since(pairs)
    bought = _bought({row.client_id: row.sent_at for row in sent})
    total = _measure(sent, states, replied, bought)
    control = [row for row in rows if row.control]
    control_bought = {}
    if control and campaign.started_at:
        control_bought = _bought({row.client_id: campaign.started_at for row in control})
    control_conversion = percent(len(control_bought), len(control))
    effect = None
    if total["conversion"] is not None and control_conversion is not None:
        effect = total["conversion"] - control_conversion
    variants = []
    if campaign.text_b:
        for variant in ("a", "b"):
            part = _measure([row for row in sent if row.variant == variant], states, replied,
                            bought)  # fmt: skip
            part.pop("base")
            variants.append({"variant": variant, **part})
    base = total.pop("base")
    return {
        "recipients": campaign.size,
        "control": campaign.control_size,
        "pending": sum(
            1 for row in rows if row.state == Recipient.State.PENDING and not row.control
        ),
        "skipped": sum(1 for row in rows if row.state == Recipient.State.SKIPPED),
        "lost": len(taken) - len(sent),
        **total,
        "unsubscribed": percent(sum(1 for row in sent if row.dialog_id in stopped), base),
        "control_conversion": control_conversion,
        "effect": effect,
        "variants": variants,
    }


def out(campaign: Campaign, user, *, full=False, able: set | None = None) -> dict:
    running = campaign.status == Campaign.Status.RUNNING
    data = {
        "id": campaign.pk,
        "name": campaign.name,
        "segment": campaign.segment,
        "city": campaign.city,
        "product_id": campaign.product_id,
        "product": campaign.product.name if campaign.product else "",
        "group": campaign.group,
        "group_without": campaign.group_without,
        "channel_id": campaign.channel_id,
        "channel": campaign.channel.title,
        "text": campaign.text,
        "text_b": campaign.text_b,
        "subject": campaign.subject,
        "channel_kind": campaign.channel.kind,
        "status": campaign.status,
        # Кампания идёт, а номер не отправляет: экран называет причину.
        "held": running and campaign.channel_id not in (_able() if able is None else able),
        "origin": campaign.origin,
        "size": campaign.size,
        "control_size": campaign.control_size,
        "sent": _sent(campaign),
        "created_by": _person(campaign.created_by),
        "created_at": campaign.created_at,
        "updated_at": campaign.updated_at,
        "approved_by": _person(campaign.approved_by),
        "return_note": campaign.return_note,
        "started_at": campaign.started_at,
        "finished_at": campaign.finished_at,
        "actions": _actions(user, campaign),
    }
    if full:
        data["results"] = results(campaign)
    return data


def _sent(campaign: Campaign) -> int:
    counted = getattr(campaign, "sent_count", None)
    if counted is not None:
        return counted
    return campaign.recipients.filter(_went()).count()


def _went(path: str = "") -> Q:
    """Получатель, которому сообщение ушло. Номер принял, а отправить не смог — не ушло (T62)."""
    lost = Q(**{f"{path}message_id__in": channels.failed_messages()})
    return Q(**{f"{path}state": Recipient.State.SENT}) & ~lost


def _person(user) -> str:
    return (user.get_full_name() or user.email) if user else ""


def _actions(user, campaign: Campaign) -> list[str]:
    work = has_action(user, "campaigns.work")
    if campaign.status == Campaign.Status.DRAFT:
        return ["edit", "launch", "stop"] if work else []
    if campaign.status == Campaign.Status.APPROVAL:
        # РОП утверждает или возвращает с причиной. «Остановить» — для автора: он передумал.
        if has_action(user, "campaigns.approve"):
            return ["approve", "return"]
        return ["stop"] if work else []
    return ["stop"] if work and campaign.status == Campaign.Status.RUNNING else []


def waiting_approval() -> int:
    """Кампании, которые ждут утверждения РОП: для экрана дня."""
    return Campaign.objects.filter(status=Campaign.Status.APPROVAL).count()


def listing(user, status: str = "", limit: int = PAGE) -> dict:
    rows = _rows()
    counts = {name: 0 for name in Campaign.Status.values}
    for row in Campaign.objects.values("status").annotate(total=Count("id")).order_by():
        counts[row["status"]] = row["total"]
    if status:
        if status not in Campaign.Status.values:
            raise ApiProblem(422, "bad_status")
        rows = rows.filter(status=status)
    able = _able()
    return {"items": [out(row, user, able=able) for row in rows[:limit]], "counts": counts}


def products(query: str) -> list[dict]:
    """Товары для сегмента: поиск по названию, коду или артикулу, 20 строк."""
    if len(query.strip()) < 2:
        return []
    found, _ = catalog.search_products(query, limit=catalog.PICK_ROWS)
    return [{"id": row.pk, "name": row.name, "code": row.code} for row in found]


def get(user, campaign_id: int) -> dict:
    return out(_get(campaign_id), user, full=True)


def setup(user) -> dict:
    return {
        "segments": list(SEGMENTS),
        "channels": [
            {
                "id": row["id"],
                "title": row["title"],
                "kind": row["kind"],
                "limit": row["known_limit"],
                "sent_today": sent_today(row["id"], timezone.now()),
            }
            for row in channels.mailing_channels()
        ],  # fmt: skip
        "groups": catalog.group_names(),
        "can_work": has_action(user, "campaigns.work"),
        "can_approve": has_action(user, "campaigns.approve"),
        "approval_from": APPROVAL_FROM,
        "control_from": CONTROL_FROM,
        "stop_line": STOP_LINE.strip(),
    }


# ---------- Автосообщения: событие заказа → текст клиенту ----------

# Вид кампаний 1–3 и 11 вкладки «Кампании и рассылки». fact — событие заказа (orders.ORDER_FACTS).
# ads: реклама — нужно согласие и 1 рекламное сообщение в 7 дней.
# wait: клиент ждёт ответа менеджера — сообщение ждёт. Сервис о заказе идёт сразу.
# source: чьё событие — заказ или запись листа ожидания («Снова в наличии», S43, D-186).
AUTO_KINDS = {
    "order_reserved": {"fact": "reserved", "ads": False, "wait": False, "source": "order"},
    "order_documents": {"fact": "docs_ready", "ads": False, "wait": False, "source": "order"},
    "order_packed": {"fact": "packed", "ads": False, "wait": False, "source": "order"},
    "payment_before": {"fact": "due_tomorrow", "ads": False, "wait": False, "source": "order"},
    "payment_overdue": {"fact": "overdue", "ads": False, "wait": True, "source": "order"},
    "first_order": {"fact": "first_shipped", "ads": True, "wait": True, "source": "order"},
    "survey": {"fact": "third_shipped", "ads": False, "wait": True, "source": "order"},
    # Клиент сам просил сообщить о приходе: сервис, согласие не нужно. Срез 1С покрыл запись.
    "back_in_stock": {"fact": "arrived", "ads": False, "wait": True, "source": "waiting"},
    # Кампании 5 и 6 (S102, D-188): событие 1С готовит черновик кампании по сегменту «Активные».
    # Реклама: согласие, 1 рекламное сообщение в 7 дней; больше 100 контактов утверждает РОП.
    "new_product": {"fact": "new_product", "ads": True, "wait": True, "source": "campaign"},
    "personal_price": {"fact": "month", "ads": True, "wait": True, "source": "campaign"},
}
AUTO_TEXT = {
    "order_reserved": (
        "Заказ № {номер} подтверждён. Сумма: {сумма}. Сообщим, когда товар будет готов."
    ),
    "order_documents": "Документы по заказу № {номер} готовы.",
    "order_packed": "Заказ № {номер} собран и готов к выдаче.",
    "payment_before": "Напоминаем: срок оплаты заказа № {номер} на {сумма} — завтра, {срок}.",
    "payment_overdue": (
        "Срок оплаты заказа № {номер} на {сумма} прошёл {срок}. "
        "Если оплата уже ушла, ответьте на это сообщение."
    ),
    "first_order": "Спасибо за первый заказ! Нужен прайс или образцы новинок — напишите нам.",
    "survey": "Спасибо, что работаете с нами! Оцените наш сервис от 1 до 5 одним сообщением.",
    "back_in_stock": "Товар «{товар}» снова в наличии. Оформить заказ? Ответьте на это сообщение.",
    "new_product": "Новинки AlmatyAgroExport: {товары}. Хотите образец? Ответьте на это сообщение.",
    "personal_price": "Ваши цены на сегодня:\n{прайс}\nЗаказать — ответьте на это сообщение.",
}
# Поля текста. {срок} — только у напоминаний об оплате, {товар} — у «Снова в наличии».
AUTO_FIELDS = ("номер", "сумма", "срок")
WAITING_FIELDS = ("товар",)
# Поля черновика по событию: {товары} — список новинок, {прайс} — личный прайс получателя.
CAMPAIGN_FIELDS = {"new_product": ("товары",), "personal_price": ("прайс",)}
PRICE_FIELD = "{прайс}"
PAYMENT_KINDS = ("payment_before", "payment_overdue")
# Обмен с 1С стоит — эти сообщения ждут его: клиент мог уже заплатить, а товар — уйти (T62).
ONEC_KINDS = (*PAYMENT_KINDS, "back_in_stock")
PLACEHOLDER = re.compile(r"\{([^{}]*)\}")
AUTO_JOB = "campaigns.auto"
AUTO_DAYS = 30


def _fields_of(kind: str) -> list[str]:
    if AUTO_KINDS[kind]["source"] == "campaign":
        return list(CAMPAIGN_FIELDS[kind])
    if AUTO_KINDS[kind]["source"] == "waiting":
        return list(WAITING_FIELDS)
    return list(AUTO_FIELDS) if kind in PAYMENT_KINDS else list(AUTO_FIELDS[:2])


def _auto_rows(*, create: bool) -> dict[str, AutoMessage]:
    """Все виды автосообщений. Нового вида нет в базе — он выключен. Чтение строк не пишет (S96)."""
    rows = {row.kind: row for row in AutoMessage.objects.select_related("channel", "updated_by")}
    for kind in AUTO_KINDS:
        if kind not in rows and create:
            rows[kind], _ = AutoMessage.objects.get_or_create(
                kind=kind, defaults={"text": AUTO_TEXT[kind]}
            )
        elif kind not in rows:
            rows[kind] = AutoMessage(kind=kind, text=AUTO_TEXT[kind])
    return rows


def _auto_edited(row: AutoMessage) -> datetime | None:
    """Время правки человеком. Строку с текстом по умолчанию ещё никто не правил."""
    return row.updated_at if row.updated_by_id else None


def auto_list(user) -> dict:
    rows = _auto_rows(create=False)
    since = timezone.now() - timedelta(days=AUTO_DAYS)
    stats = {}
    for row in (
        AutoSent.objects.filter(created_at__gte=since)
        .values("kind", "state").annotate(total=Count("id")).order_by()
    ):  # fmt: skip
        stats[(row["kind"], row["state"])] = row["total"]
    last = dict(
        AutoSent.objects.filter(state=AutoSent.State.SENT)
        .values("kind").annotate(last=Max("created_at")).values_list("kind", "last").order_by()
    )  # fmt: skip
    drafts = dict(
        Campaign.objects.filter(created_at__gte=since).exclude(origin="")
        .values("origin").annotate(total=Count("id")).values_list("origin", "total").order_by()
    )  # fmt: skip
    lost = Counter(row.kind for row in _auto_lost(AutoSent.objects.filter(created_at__gte=since)))
    items = []
    able = _able()
    for kind, spec in AUTO_KINDS.items():
        row = rows[kind]
        items.append({
            "kind": kind,
            "enabled": row.enabled,
            "text": row.text,
            "channel_id": row.channel_id,
            "channel": row.channel.title if row.channel else "",
            "held": row.enabled and row.channel_id is not None and row.channel_id not in able,
            "ads": spec["ads"],
            "fields": _fields_of(kind),
            "sent": stats.get((kind, AutoSent.State.SENT), 0) - lost[kind],
            "lost": lost[kind],
            "skipped": stats.get((kind, AutoSent.State.SKIPPED), 0),
            "last_sent_at": last.get(kind),
            # Черновики кампаний по событию за 30 дней (S102); у автосообщений — None.
            "drafts": drafts.get(kind, 0) if spec["source"] == "campaign" else None,
            "updated_by": _person(row.updated_by),
            "updated_at": _auto_edited(row),
        })  # fmt: skip
    return {"items": items, "days": AUTO_DAYS, "can_work": has_action(user, "campaigns.work")}


def auto_save(user, kind: str, data: dict, *, request=None) -> None:
    """Включить, выключить или изменить автосообщение. Включение не пишет по старым заказам."""
    _need(user, "campaigns.work")
    if kind not in AUTO_KINDS:
        raise ApiProblem(404, "not_found")
    text = str(data.get("text") or "").strip()
    if not text:
        raise ApiProblem(422, "text_required")
    if len(text) > MAX_TEXT:
        raise ApiProblem(422, "too_long")
    if any(name not in _fields_of(kind) for name in PLACEHOLDER.findall(text)):
        raise ApiProblem(422, "bad_placeholder")
    channel_id = data.get("channel_id")
    if channel_id is not None:
        _channel(channel_id)
    enabled = bool(data.get("enabled"))
    with transaction.atomic():
        _auto_rows(create=True)
        row = AutoMessage.objects.select_for_update().get(kind=kind)
        need_seen(request, _auto_edited(row))
        if enabled and not row.enabled:
            row.enabled_at = timezone.now()
        row.enabled, row.text, row.channel_id, row.updated_by = enabled, text, channel_id, user
        row.save()
    record("campaigns.auto_changed", actor=user, request=request, obj=row,
           data={"kind": kind, "enabled": enabled})  # fmt: skip


def _render(kind: str, text: str, fact: dict) -> str:
    if AUTO_KINDS[kind]["source"] == "waiting":
        values = {"товар": fact["product"]}
    else:
        total = printing.money(fact["total"], "KZT")
        values = {
            "номер": str(fact["id"]),
            # Часть клиент уже заплатил (T78): «заказа № 5 на остаток 20 000 ₸».
            "сумма": f"остаток {total}" if fact["part"] else total,
            "срок": printing.day(fact["due_on"]),
        }
    return PLACEHOLDER.sub(lambda match: values.get(match.group(1), match.group(0)), text)


def _auto_skip(kind: str, fact: dict, reason: str, dialog_id: int | None = None) -> str:
    _auto_store(kind, fact, AutoSent.State.SKIPPED, reason=reason, dialog_id=dialog_id)
    return "skipped"


def _source_field(kind: str) -> str:
    return "waiting_id" if AUTO_KINDS[kind]["source"] == "waiting" else "order_id"


def _auto_store(kind: str, fact: dict, state: str, **fields) -> AutoSent | None:
    """Запись «отправлено» или «пропущено». Событие уже записано другим обходом — None."""
    try:
        with transaction.atomic():
            return AutoSent.objects.create(kind=kind, client_id=fact["client_id"], state=state,
                                           **{_source_field(kind): fact["id"]},
                                           **fields)  # fmt: skip
    except IntegrityError:
        return None


def _auto_one(row: AutoMessage, fact: dict, now: datetime, rules: dict) -> str:
    """1 автосообщение 1 заказу. Ответ — что произошло; «later» — попробовать в следующий обход."""
    spec = AUTO_KINDS[row.kind]
    dialog_id = channels.client_dialog(fact["client_id"], row.channel_id)
    if dialog_id is None:
        return _auto_skip(row.kind, fact, "no_dialog")
    channel = channels.dialog_channel(dialog_id)
    if channel not in rules or not _in_hours(rules[channel], now):
        return "later"
    if rules[channel]["paused"] or not rules[channel]["working"]:
        return "later"
    if spec["ads"]:
        if not clients.consenting({fact["client_id"]}):
            return _auto_skip(row.kind, fact, "no_consent", dialog_id)
        if _had_ad(fact["client_id"], now):
            return "later"
    # Запись до отправки: 2 обхода одновременно не пишут клиенту 2 раза.
    claim = _auto_store(row.kind, fact, AutoSent.State.SENT, dialog_id=dialog_id)
    if claim is None:
        return "taken"
    try:
        message_id = channels.send_mailing(dialog_id, _render(row.kind, row.text, fact),
                                           wait_answer=spec["wait"],
                                           notice=not spec["ads"])  # fmt: skip
    except ApiProblem as problem:
        if problem.code in ("client_waiting", "number_paused"):
            claim.delete()  # попробовать в следующий обход
            return "later"
        claim.state, claim.reason = AutoSent.State.SKIPPED, problem.code
        claim.save(update_fields=["state", "reason"])
        return "skipped"
    claim.message_id = message_id
    claim.save(update_fields=["message_id"])
    if spec["source"] == "waiting":
        demand.mark_told(fact["id"])  # клиенту сообщили: запись листа ожидания закрыта
    return "sent"


@jobs.handler(AUTO_JOB, every=300)
def _auto_job(payload: dict) -> None:
    auto_round()
    event_round()
    chain_round()


def _auto_lost(rows) -> list[AutoSent]:
    """Автосообщения, которые номер принял, а отправить не смог (T62)."""
    rows = list(rows.filter(state=AutoSent.State.SENT).exclude(message_id=None))
    states = channels.message_states([row.message_id for row in rows])
    return [row for row in rows if states.get(row.message_id) == "failed"]


def _return_untold(now: datetime) -> None:
    """«Снова в наличии» не ушло: запись листа ожидания снова ждёт менеджера, 1 раз."""
    fresh = AutoSent.objects.filter(kind="back_in_stock", reason="",
                                    created_at__gte=now - timedelta(days=AUTO_DAYS))  # fmt: skip
    for row in _auto_lost(fresh):
        AutoSent.objects.filter(pk=row.pk).update(reason="not_sent")
        demand.not_told(row.waiting_id)


def auto_round(now: datetime | None = None) -> list[str]:
    """Раз в 5 минут: включённые автосообщения находят новые события заказов и приходы листа
    ожидания (S43) и пишут клиентам."""
    now = now or timezone.now()
    _return_untold(now)
    rules = {row["id"]: row for row in channels.mailing_channels()}
    blind = onec.silent_since(now) is not None
    done = []
    for row in AutoMessage.objects.filter(enabled=True, enabled_at__isnull=False).order_by("id"):
        if row.kind not in AUTO_KINDS or AUTO_KINDS[row.kind]["source"] == "campaign":
            continue
        if blind and row.kind in ONEC_KINDS:
            continue
        spec = AUTO_KINDS[row.kind]
        if spec["source"] == "waiting":
            facts = demand.arrival_facts(row.enabled_at, now)
        else:
            facts = orders.order_facts(spec["fact"], row.enabled_at, now)
        field = _source_field(row.kind)
        seen = set(
            AutoSent.objects.filter(kind=row.kind, **{field + "__in": [f["id"] for f in facts]})
            .values_list(field, flat=True)
        )  # fmt: skip
        for fact in facts:
            if fact["id"] not in seen:
                done.append(_auto_one(row, fact, now, rules))
    return done


# ---------- Черновики кампаний по событию 1С (S102, D-188) ----------

# Черновики готовятся с 10:00: маркетолог видит их в рабочий день.
EVENT_FROM = time(10, 0)
NEW_LIST = 10  # новинок в тексте; остальные — «и ещё N»


def _event_channel(row: AutoMessage) -> int | None:
    """Номер черновика: выбранный в автосообщении, иначе первый номер WhatsApp для рассылки."""
    if row.channel_id:
        return row.channel_id
    rows = channels.mailing_channels()
    found = [item for item in rows if item["kind"] != "email"] or rows
    return found[0]["id"] if found else None


def _price_text(client_id: int) -> str | None:
    """{прайс} получателя: его товары и рекомендации с ценой его типа цен. Пусто — None."""
    prices = orders.personal_prices(client_id)
    if not prices or not (prices["mine"] or prices["recommended"]):
        return None
    lines = [f"• {row['name']} — {printing.money(row['price'], 'KZT')}" for row in prices["mine"]]
    if prices["recommended"]:
        lines.append("Рекомендуем:")
        lines += [f"• {row['name']} — {printing.money(row['price'], 'KZT')}"
                  for row in prices["recommended"]]  # fmt: skip
    if not prices["with_vat"]:
        lines.append("Цены без НДС.")
    return "\n".join(lines)


def _news(template: str, fresh: list[dict]) -> str:
    """Текст о новинках. Длинные названия не влезли в предел — короче становится список, а не
    конец сообщения: он срезался молча, и клиент получил бы обрывок (D-352)."""
    names = [item["name"] for item in fresh[:NEW_LIST]]
    while True:
        more = len(fresh) - len(names)
        listed = ", ".join(names) + (f" и ещё {more}" if more else "")
        text = template.replace("{товары}", listed)
        if len(text) <= MAX_TEXT or len(names) == 1:
            return text
        names.pop()


def event_round(now: datetime | None = None) -> list[str]:
    """Раз в 5 минут с 10:00: новинки 1С дают 1 черновик в день, личный прайс — 1 в месяц.

    Черновик — кампания по сегменту «Активные» (покупка за 60 дней) от системы. Маркетолог
    проверяет и запускает: правила рассылки, утверждение РОП и контрольная группа — как у любой
    кампании. Включение не готовит черновик по старым товарам."""
    now = now or timezone.now()
    local = timezone.localtime(now)
    if local.time() < EVENT_FROM:
        return []
    kinds = [kind for kind, spec in AUTO_KINDS.items() if spec["source"] == "campaign"]
    rows = AutoMessage.objects.filter(enabled=True, enabled_at__isnull=False, kind__in=kinds)
    done = []
    for row in rows.order_by("id"):
        made = Campaign.objects.filter(origin=row.kind)
        if row.kind == "new_product":
            last = made.aggregate(last=Max("created_at"))["last"]
            if last and timezone.localtime(last).date() == local.date():
                continue
            fresh = catalog.new_products(max(row.enabled_at, last) if last else row.enabled_at, now)
            if not fresh:
                continue
            name, text = f"Новинки {local:%d.%m.%Y}", _news(row.text, fresh)
        else:
            month = local.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
            if made.filter(created_at__gte=month).exists():
                continue
            name, text = f"Личный прайс {local:%m.%Y}", row.text
        channel_id = _event_channel(row)
        if channel_id is None:
            continue
        campaign = Campaign.objects.create(name=name, segment="active", channel_id=channel_id,
                                           text=text, origin=row.kind)  # fmt: skip
        # Время черновика — время обхода: по нему «1 в день» и «1 в месяц».
        Campaign.objects.filter(pk=campaign.pk).update(created_at=now)
        record("campaigns.event_draft", obj=campaign, data={"kind": row.kind})
        done.append(row.kind)
    return done


# ---------- Цепочки шагов (S103, D-190) ----------

# Событие запуска — сделка воронки открыта: возврат клиента, белое пятно, новый лид.
CHAIN_TRIGGERS = ("return", "growth", "new_client")
CHAIN_IFS = ("always", "no_reply", "no_order")  # условие шага от запуска цепочки
CHAIN_ACTIONS = ("message", "task")
CHAIN_TO = ("owner", "head")  # задача: ответственному сделки или РОП
CHAIN_MAX_STEPS, CHAIN_MAX_DAY = 10, 90
CHAIN_FIELDS = ("прайс",)
# Образец из документа проекта («Кампании и рассылки» → «Цепочки»): цепочка возврата клиента.
CHAIN_SAMPLE = {
    "name": "Возврат клиента",
    "trigger": "return",
    "steps": [
        {"day": 0, "if": "always", "do": "task", "to": "owner",
         "text": "Клиент нарушил ритм заказов: свяжитесь с ним"},
        {"day": 0, "if": "always", "do": "message",
         "text": "Добрый день! Давно не было ваших заказов. Ваши цены на сегодня:\n{прайс}\n"
                 "Заказать — ответьте на это сообщение."},
        {"day": 3, "if": "no_reply", "do": "task", "to": "owner",
         "text": "Клиент не ответил: позвоните ему"},
        {"day": 7, "if": "no_order", "do": "task", "to": "head",
         "text": "Клиент не заказал: утвердите специальное предложение"},
        {"day": 14, "if": "no_order", "do": "task", "to": "owner",
         "text": "Запишите причину: почему клиент не заказывает"},
    ],
}  # fmt: skip


def _chain_action(raw, *, nested: bool) -> dict:
    """Проверенное действие шага: сообщение или задача. Ошибка — bad_steps."""
    if not isinstance(raw, dict) or raw.get("do") not in CHAIN_ACTIONS:
        raise ApiProblem(422, "bad_steps")
    text = str(raw.get("text") or "").strip()
    if not text:
        raise ApiProblem(422, "bad_steps")
    if len(text) > (deals.TASK_MAX if raw["do"] == "task" else MAX_TEXT):
        raise ApiProblem(422, "too_long")
    action = {"do": raw["do"], "text": text}
    if raw["do"] == "task":
        if raw.get("to", "owner") not in CHAIN_TO:
            raise ApiProblem(422, "bad_steps")
        action["to"] = raw.get("to", "owner")
    elif any(name not in CHAIN_FIELDS for name in PLACEHOLDER.findall(text)):
        raise ApiProblem(422, "bad_placeholder")
    if not nested:
        day = raw.get("day")
        if not isinstance(day, int) or isinstance(day, bool) or not 0 <= day <= CHAIN_MAX_DAY:
            raise ApiProblem(422, "bad_steps")
        if raw.get("if", "always") not in CHAIN_IFS:
            raise ApiProblem(422, "bad_steps")
        action = {"day": day, "if": raw.get("if", "always"), **action}
        if raw.get("else"):
            if action["if"] == "always":
                raise ApiProblem(422, "bad_steps")  # у шага «всегда» ветки «иначе» нет
            action["else"] = _chain_action(raw["else"], nested=True)
    return action


def _chain_fields(data: dict) -> dict:
    name = " ".join(str(data.get("name") or "").split())[:MAX_NAME]
    if not name:
        raise ApiProblem(422, "chain_name_required")
    if data.get("trigger") not in CHAIN_TRIGGERS:
        raise ApiProblem(422, "bad_trigger")
    raw = data.get("steps")
    if not isinstance(raw, list) or not 1 <= len(raw) <= CHAIN_MAX_STEPS:
        raise ApiProblem(422, "bad_steps")
    steps = [_chain_action(item, nested=False) for item in raw]
    if any(left["day"] > right["day"] for left, right in zip(steps, steps[1:], strict=False)):
        raise ApiProblem(422, "bad_steps")  # шаги идут по дням
    channel_id = data.get("channel_id")
    if channel_id is not None:
        _channel(channel_id)
    return {"name": name, "trigger": data["trigger"], "steps": steps, "channel_id": channel_id}


def _chain_out(chain: Chain, counts: dict, able: set) -> dict:
    return {
        "id": chain.pk,
        "name": chain.name,
        "trigger": chain.trigger,
        "channel_id": chain.channel_id,
        "channel": chain.channel.title if chain.channel else "",
        "held": chain.enabled and chain.channel_id is not None and chain.channel_id not in able,
        "steps": chain.steps,
        "enabled": chain.enabled,
        "runs": {state: counts.get((chain.pk, state), 0) for state in ChainRun.State.values},
        "updated_by": _person(chain.updated_by),
        "updated_at": chain.updated_at,
    }


def chain_list(user) -> dict:
    rows = ChainRun.objects.values("chain_id", "state").annotate(total=Count("id")).order_by()
    counts = {(row["chain_id"], row["state"]): row["total"] for row in rows}
    chains = Chain.objects.select_related("channel", "updated_by")
    able = _able()
    return {"items": [_chain_out(chain, counts, able) for chain in chains],
            "sample": CHAIN_SAMPLE, "can_work": has_action(user, "campaigns.work")}  # fmt: skip


def chain_save(user, data: dict, chain_id: int | None = None, *, request=None) -> Chain:
    """Создать или изменить цепочку. Включение запускает её только по новым сделкам."""
    _need(user, "campaigns.work")
    fields = _chain_fields(data)
    enabled = bool(data.get("enabled"))
    with transaction.atomic():
        if chain_id is None:
            chain = Chain(created_by=user)
        else:
            chain = Chain.objects.select_for_update().filter(pk=chain_id).first()
            if chain is None:
                raise ApiProblem(404, "not_found")
            need_seen(request, chain.updated_at)
        if enabled and not chain.enabled:
            chain.enabled_at = timezone.now()
        for name, value in fields.items():
            setattr(chain, name, value)
        chain.enabled, chain.updated_by = enabled, user
        chain.save()
    data = {"trigger": chain.trigger, "steps": len(chain.steps), "enabled": enabled}
    record("campaigns.chain_saved", actor=user, request=request, obj=chain, data=data)
    return chain


def _chain_task(run: ChainRun, title: str, *, to_head: bool = False) -> str:
    return "task" if deals.chain_task(run.deal_id, title, to_head=to_head) else "skip"


# Почему сообщение шага не пишет CRM: начало задачи менеджеру. Раньше в скобках стоял код (T62).
CHAIN_WHY = {
    "no_dialog": "Напишите клиенту сами: он ещё не писал компании",
    "no_consent": "Напишите клиенту сами: согласия на рассылку нет",
    "no_price": "Напишите клиенту сами: его цен в 1С нет",
    "client_stopped": "Позвоните клиенту: он просил не писать ему",
}
CHAIN_WHY_ELSE = "Напишите клиенту сами: номер сообщение не взял"


def _chain_message(
    run: ChainRun, text: str, now: datetime, rules: dict
) -> tuple[str, str, int | None]:
    """Сообщение шага. Нельзя написать — задача ответственному: менеджер решает сам.

    Нет диалога, где клиент писал сам, — система не пишет первой второй раз (limits.md, п. 3).
    Ответ: (что сделано, причина, номер сообщения)."""
    reason = ""
    dialog_id = channels.client_dialog(run.client_id, run.chain.channel_id)
    if channels.client_stopped(run.client_id):
        reason = "client_stopped"
    elif dialog_id is None:
        reason = "no_dialog"
    elif not clients.consenting({run.client_id}):
        reason = "no_consent"
    elif PRICE_FIELD in text:
        prices = _price_text(run.client_id)
        if prices is None:
            reason = "no_price"
        else:
            text = text.replace(PRICE_FIELD, prices)
    if not reason:
        channel = channels.dialog_channel(dialog_id)
        rule = rules.get(channel)
        if rule is None or not _in_hours(rule, now) or rule["paused"] or not rule["working"]:
            return "later", "", None
        if _had_ad(run.client_id, now):
            return "later", "", None
        try:
            message_id = channels.send_mailing(dialog_id, text + STOP_LINE, wait_answer=True)
        except ApiProblem as problem:
            if problem.code in ("client_waiting", "number_paused"):
                return "later", "", None
            reason = problem.code
        else:
            # Запись сразу: следующий шаг этого же обхода видит рекламу в счёте 7 дней.
            run.last_message_at = now
            run.save(update_fields=["last_message_at"])
            return "message", "", message_id
    why = CHAIN_WHY.get(reason, CHAIN_WHY_ELSE)
    return _chain_task(run, f"{why}. {text.replace(PRICE_FIELD, 'прайс')}"), reason, None


def _chain_lost(now: datetime) -> None:
    """Номер принял сообщение шага, а отправить не смог (T62): менеджер получает задачу, 1 раз."""
    fresh = ChainRun.objects.filter(last_message_at__gte=now - timedelta(days=7))
    for run in fresh.select_related("chain"):
        sent = [item for item in run.log if item.get("message") and not item["reason"]]
        states = channels.message_states([item["message"] for item in sent])
        lost = [item for item in sent if states.get(item["message"]) == "failed"]
        # «Стоп» мог прийти, пока сообщение стояло в очереди: писать такому клиенту не зовём.
        stopped = bool(lost) and channels.client_stopped(run.client_id)
        why = CHAIN_WHY["client_stopped"] if stopped else "Напишите клиенту сами"
        for item in lost:
            item["reason"] = "client_stopped" if stopped else "not_sent"
            _chain_task(run, f"{why}. Сообщение цепочки «{run.chain.name}» не ушло")
        if lost:
            run.save(update_fields=["log"])


def _chain_met(condition: str, run: ChainRun, now: datetime) -> bool:
    if condition == "no_reply":
        return not channels.client_wrote_since(run.client_id, run.started_at)
    if condition == "no_order":
        return not orders.orders_between({run.client_id}, run.started_at, now)
    return True


def _chain_finish(run: ChainRun, state: str, now: datetime) -> str:
    run.state, run.finished_at = state, now
    run.save(update_fields=["state", "finished_at"])
    record("campaigns.chain_finished", obj=run.chain, data={"deal": run.deal_id, "state": state})
    return state


def _chain_advance(run: ChainRun, now: datetime, rules: dict) -> list[str]:
    """Шаги прохода, срок которых пришёл. Сделка закрыта — проход закончен."""
    result = deals.deal_result(run.deal_id)
    if result == "won":
        return [_chain_finish(run, ChainRun.State.GOAL, now)]
    if result != "open":
        return [_chain_finish(run, ChainRun.State.STOPPED, now)]
    done = []
    steps = run.chain.steps
    while run.step < len(steps):
        step = steps[run.step]
        if now < run.started_at + timedelta(days=step["day"]):
            break
        action = step if _chain_met(step["if"], run, now) else step.get("else")
        did, reason, message_id = "skip", "", None
        if action and action["do"] == "message":
            did, reason, message_id = _chain_message(run, action["text"], now, rules)
        elif action:
            did = _chain_task(run, action["text"], to_head=action.get("to") == "head")
        if did == "later":
            break  # правила номера не пускают: шаг ждёт следующего обхода
        run.log.append({"step": run.step, "did": did, "at": now.isoformat(), "reason": reason,
                        "message": message_id})  # fmt: skip
        run.step += 1
        done.append(did)
    if run.step >= len(steps):
        run.state, run.finished_at = ChainRun.State.DONE, now
    run.save(update_fields=["step", "log", "last_message_at", "state", "finished_at"])
    return done


def chain_round(now: datetime | None = None) -> list[str]:
    """Раз в 5 минут: новые сделки воронки запускают включённые цепочки, проходы делают шаги,
    срок которых пришёл. Выключенная цепочка ждёт: проходы стоят."""
    now = now or timezone.now()
    _chain_lost(now)
    rules = {row["id"]: row for row in channels.mailing_channels()}
    for chain in Chain.objects.filter(enabled=True, enabled_at__isnull=False):
        known = set(chain.runs.values_list("deal_id", flat=True))
        for deal in deals.opened_since(chain.trigger, chain.enabled_at):
            if deal["id"] in known:
                continue
            try:
                with transaction.atomic():
                    ChainRun.objects.create(chain=chain, deal_id=deal["id"], started_at=now,
                                            client_id=deal["client_id"])  # fmt: skip
            except IntegrityError:
                continue  # другой обход запустил проход раньше
    done = []
    running = ChainRun.objects.filter(state=ChainRun.State.RUNNING, chain__enabled=True)
    for run in running.select_related("chain").order_by("id"):
        with transaction.atomic():
            locked = ChainRun.objects.select_for_update().select_related("chain").get(pk=run.pk)
            if locked.state == ChainRun.State.RUNNING:
                done += _chain_advance(locked, now, rules)
    return done
