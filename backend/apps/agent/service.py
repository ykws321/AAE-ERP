"""Агент общения: настройка и черновики ответов. Клиенту пишет только человек."""

import json
import re

from django.db import transaction
from django.utils import timezone

from apps.audit.service import record
from apps.channels import service as channels
from apps.deals import service as deals
from apps.vault import service as vault
from config.errors import ApiProblem

from . import llm, prompt, rules
from .models import Draft, Policy

LIVE = (Draft.Status.READY, Draft.Status.HANDOFF)
# Ошибка модели -> код ошибки для экрана.
PROBLEMS = {"auth": "ai_key_rejected", "busy": "ai_busy", "down": "ai_down", "bad": "ai_down"}


def get_policy() -> Policy:
    policy, _ = Policy.objects.get_or_create(pk=1)
    return policy


def policy_view() -> dict:
    policy = get_policy()
    return {
        "drafts_on": policy.drafts_on,
        "intro": policy.intro,
        "model": policy.model,
        "daily_limit": policy.daily_limit,
        "key_set": bool(vault.get("ai_key")),
        "drafts_today": _today().count(),
    }


def set_policy(changes: dict, *, actor, request=None) -> dict:
    """Правка настройки агента. В запросе только те поля, которые человек меняет."""
    with transaction.atomic():
        get_policy()
        policy = Policy.objects.select_for_update().get(pk=1)
        done = {}
        if changes.get("drafts_on") is not None and bool(changes["drafts_on"]) != policy.drafts_on:
            policy.drafts_on = done["drafts_on"] = bool(changes["drafts_on"])
        for name, limit in (("intro", 200), ("model", 60)):
            if changes.get(name) is None:
                continue
            text = " ".join(str(changes[name]).split())
            if len(text) > limit:
                raise ApiProblem(422, "too_long")
            if name == "model" and not re.fullmatch(r"[\w.:-]{3,60}", text):
                raise ApiProblem(422, "bad_model")
            if text != getattr(policy, name):
                setattr(policy, name, text)
                done[name] = text
        if changes.get("daily_limit") is not None:
            limit = changes["daily_limit"]
            if not 1 <= limit <= 5000:
                raise ApiProblem(422, "bad_limit")
            if limit != policy.daily_limit:
                policy.daily_limit = done["daily_limit"] = limit
        if done:
            policy.updated_by = actor
            policy.save()
    if done:
        record("agent.policy_changed", actor=actor, request=request, data=done)
    return policy_view()


def _today():
    """Черновики за сегодня, которые стоили запроса к модели."""
    return Draft.objects.filter(created_at__date=timezone.localdate(), tokens_out__gt=0)


def _close(draft: Draft) -> bool:
    """Сотрудник ответил клиенту: черновик закрыт. Система запоминает ответ для обучения."""
    reply = channels.reply_after(draft.message)
    if reply is None:
        return False
    draft.status = Draft.Status.USED
    draft.final_text = reply.text
    draft.edited = bool(draft.text) and reply.text.strip() != draft.text.strip()
    draft.save(update_fields=["status", "final_text", "edited"])
    return True


def current(user, dialog_id: int) -> Draft | None:
    """Черновик, который ждёт решения сотрудника. Ответ уже отправлен — черновика нет."""
    dialog = channels.get_dialog(user, dialog_id)
    draft = dialog.drafts.filter(status__in=LIVE).first()
    if draft is None or _close(draft):
        return None
    return draft


def _parse(text: str) -> tuple[str, str, str]:
    """Ответ модели: действие, текст клиенту, сводка менеджеру. Не JSON — это текст черновика."""
    found = re.search(r"\{.*\}", text, re.S)
    try:
        data = json.loads(found.group()) if found else None
    except ValueError:
        data = None
    if not isinstance(data, dict):
        return "draft", text.strip(), ""
    action = "handoff" if data.get("action") == "handoff" else "draft"
    return action, str(data.get("text") or "").strip(), str(data.get("note") or "").strip()


def make(user, dialog_id: int, instruction: str = "", *, request=None) -> Draft:
    """Новый черновик ответа на последнее сообщение клиента. Правка менеджера — в instruction."""
    instruction = " ".join(str(instruction or "").split())
    if len(instruction) > 500:
        raise ApiProblem(422, "too_long")
    policy = get_policy()
    if not policy.drafts_on:
        raise ApiProblem(409, "drafts_off")
    dialog = channels.get_dialog(user, dialog_id)
    if dialog.is_personal:
        raise ApiProblem(409, "personal_dialog")
    message = channels.awaiting(dialog)
    if message is None:
        raise ApiProblem(409, "nothing_to_answer")
    old = dialog.drafts.filter(status__in=LIVE, message=message).first()
    draft = Draft(dialog=dialog, message=message, asked_by=user, instruction=instruction)
    if not message.text and not message.transcript and message.kind in ("voice", "audio"):
        # Голосовое без текста: агент просит расшифровку. Службы нет — диалог идёт человеку.
        try:
            message = channels.transcribe_message(user, message.pk, request=request)
        except ApiProblem:
            pass
    said = message.text or message.transcript
    reason = rules.handoff_reason(said) if said else "no_text"
    if reason:
        # Жёсткое правило сработало до модели: запроса к модели нет.
        draft.status, draft.reason = Draft.Status.HANDOFF, reason
    else:
        key = vault.get("ai_key")
        if not key:
            raise ApiProblem(409, "ai_key_missing")
        if _today().count() >= policy.daily_limit:
            raise ApiProblem(429, "agent_limit")
        try:
            answer = llm.complete(
                prompt.system(policy.intro),
                prompt.user(
                    dialog=dialog,
                    messages=channels.history(dialog),
                    deal_facts=deals.lead_facts(dialog.client_id),
                    instruction=instruction,
                    previous=old.text if old is not None and instruction else "",
                ),
                model=policy.model,
                key=key,
            )
        except llm.LlmError as problem:
            raise ApiProblem(502, PROBLEMS[problem.kind]) from None
        action, text, note = _parse(answer.text)
        draft.model, draft.tokens_in, draft.tokens_out = (
            policy.model,
            answer.tokens_in,
            answer.tokens_out,
        )
        draft.note = note[:500]
        if action == "handoff" or not text:
            draft.status, draft.reason = Draft.Status.HANDOFF, "model"
        elif rules.unsafe(text):
            draft.status, draft.reason = Draft.Status.HANDOFF, "unsafe"
        else:
            draft.status, draft.text = Draft.Status.READY, text[: channels.MAX_TEXT]
    with transaction.atomic():
        dialog.drafts.filter(status__in=LIVE).update(status=Draft.Status.DROPPED)
        draft.save()
    # Журнал хранит итог без текста: текст лежит в черновике.
    record("agent.draft_made", actor=user, request=request, obj=dialog,
           data={"draft": draft.pk, "status": draft.status, "reason": draft.reason,
                 "redo": bool(instruction)})  # fmt: skip
    return draft


def drop(user, dialog_id: int, *, request=None) -> None:
    dialog = channels.get_dialog(user, dialog_id)
    changed = dialog.drafts.filter(status__in=LIVE).update(status=Draft.Status.DROPPED)
    if changed:
        record("agent.draft_dropped", actor=user, request=request, obj=dialog)
