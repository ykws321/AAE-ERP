"""Скиллы агента в базе (S73, D-137): тексты с версиями, свои скиллы, проба на 20 диалогах.

Папка skills — исходные тексты версии 1. Система заносит в базу каждый файл, которого там нет.
Правка файла после этого текст в базе не меняет: новый текст — новая версия на экране.
"""

from pathlib import Path

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.accounts.permissions import has_action
from apps.audit.service import record
from config.errors import ApiProblem

from . import catalog
from .models import Launch, Run, Skill, SkillVersion

FOLDER = Path(__file__).parent / "skills"
PROBE_DIALOGS = 20  # проба версии: ответы в стол на 20 диалогах, потом решение человека
MAX_TITLE, MAX_TEXT, MAX_NOTE = 120, 20000, 300


def _title(text: str, code: str) -> str:
    head = next((line for line in text.splitlines() if line.startswith("# ")), "")
    return head[2:].strip()[:MAX_TITLE] or code


def seed() -> None:
    """Файлы папки skills, которых нет в базе: скилл и рабочая версия 1."""
    known = set(Skill.objects.values_list("code", flat=True))
    for path in sorted(FOLDER.glob("aae-*.md")):
        if path.stem in known:
            continue
        text = path.read_text(encoding="utf-8").strip()
        part = Skill.Part.CROSS if path.stem in catalog.CROSS else Skill.Part.TASK
        try:
            with transaction.atomic():
                skill = Skill.objects.create(code=path.stem, title=_title(text, path.stem),
                                             part=part)  # fmt: skip
                first = SkillVersion.objects.create(skill=skill, number=1, text=text,
                                                    activated_at=timezone.now())  # fmt: skip
                Skill.objects.filter(pk=skill.pk).update(active=first)
        except IntegrityError:
            continue  # другой процесс занёс этот скилл в ту же секунду


def texts(codes, *, probe: SkillVersion | None = None) -> str:
    """Тексты скиллов по кодам в этом порядке: рабочие версии, проба — вместо рабочей."""
    seed()
    found = {
        row.code: row.active.text
        for row in Skill.objects.filter(code__in=codes).select_related("active")
        if row.active is not None
    }
    if probe is not None:
        found[probe.skill.code] = probe.text
    return "\n\n".join(found[code].strip() for code in codes if code in found)


# --- Экран «Скиллы» ---------------------------------------------------------------------------


def _need(user, action: str) -> None:
    if not has_action(user, action):
        raise ApiProblem(403, "forbidden")


def _probe_launch(version: SkillVersion) -> Launch | None:
    return version.probes.order_by("-id").first()


def probe_out(version: SkillVersion) -> dict | None:
    """Проба версии: диалогов из 20 и оценки разбора её ответов в стол."""
    launch = _probe_launch(version)
    if launch is None:
        return None
    runs = Run.objects.filter(probe=version)
    reviews = {key: runs.filter(review=key).count() for key in Run.Review.values}
    return {
        "launch_id": launch.pk,
        "task": launch.skill,
        "state": launch.state,
        "dialogs": runs.values("dialog").distinct().count(),
        "of": PROBE_DIALOGS,
        "reviews": reviews,
    }


def tasks_of(skill: Skill) -> list[str]:
    """Задачи, где скилл работает сам. Свой скилл работает только у агента, где он выбран."""
    return [key for key, files in catalog.SKILLS.items() if skill.code in files]


def all_skills() -> list[Skill]:
    seed()
    return list(Skill.objects.select_related("active").order_by("part", "id"))


def get_skill(skill_id: int) -> Skill:
    seed()
    skill = Skill.objects.select_related("active").filter(pk=skill_id).first()
    if skill is None:
        raise ApiProblem(404, "not_found")
    return skill


def _text(data: dict) -> tuple[str, str]:
    text = str(data.get("text") or "").strip()
    note = " ".join(str(data.get("note") or "").split())
    if not text:
        raise ApiProblem(422, "skill_text_required")
    if len(text) > MAX_TEXT or len(note) > MAX_NOTE:
        raise ApiProblem(422, "too_long")
    return text, note


def create(user, data: dict, *, request=None) -> Skill:
    """Свой скилл: название и текст версии 1. Версия работает после пробы."""
    _need(user, "agent.skills")
    title = " ".join(str(data.get("title") or "").split())
    if not title:
        raise ApiProblem(422, "skill_title_required")
    if len(title) > MAX_TITLE:
        raise ApiProblem(422, "too_long")
    text, note = _text(data)
    with transaction.atomic():
        skill = Skill.objects.create(code=f"own-{timezone.now():%Y%m%d%H%M%S%f}", title=title,
                                     part=Skill.Part.OWN, created_by=user)  # fmt: skip
        SkillVersion.objects.create(skill=skill, number=1, text=text, note=note, created_by=user)
    record("agent.skill_created", actor=user, request=request, obj=skill,
           data={"title": title})  # fmt: skip
    return skill


def add_version(user, skill_id: int, data: dict, *, request=None) -> SkillVersion:
    """Новая версия текста. Рабочая версия не меняется, пока новая не пройдёт пробу."""
    _need(user, "agent.skills")
    text, note = _text(data)
    with transaction.atomic():
        skill = Skill.objects.select_for_update().filter(pk=skill_id).first()
        if skill is None:
            raise ApiProblem(404, "not_found")
        last = skill.versions.order_by("-number").values_list("number", flat=True).first() or 0
        version = SkillVersion.objects.create(skill=skill, number=last + 1, text=text, note=note,
                                              created_by=user)  # fmt: skip
    record("agent.skill_version", actor=user, request=request, obj=skill,
           data={"number": version.number})  # fmt: skip
    return version


def _version(version_id: int) -> SkillVersion:
    version = SkillVersion.objects.select_related("skill").filter(pk=version_id).first()
    if version is None:
        raise ApiProblem(404, "not_found")
    return version


def start_probe(user, version_id: int, task: str, *, request=None) -> Launch:
    """Проба: запуск «обучение» на 20 диалогов задачи с этой версией. Клиент ответов не видит."""
    _need(user, "agent.skills")
    if task not in catalog.SKILLS:
        raise ApiProblem(422, "bad_skill")
    with transaction.atomic():
        version = _version(version_id)
        SkillVersion.objects.select_for_update().filter(pk=version.pk).first()
        if version.skill.active_id == version.pk:
            raise ApiProblem(409, "version_active")
        if version.probes.filter(state=Launch.State.ON).exists():
            raise ApiProblem(409, "probe_running")
        launch = Launch.objects.create(
            name=f"Проба: {version.skill.title}, версия {version.number}"[:80],
            skill=task, function=Launch.Function.LEARN, probe=version, volume=PROBE_DIALOGS,
            daily_dialogs=PROBE_DIALOGS, created_by=user, started_at=timezone.now(),
        )  # fmt: skip
    record("agent.skill_probe", actor=user, request=request, obj=version.skill,
           data={"number": version.number, "task": task, "launch": launch.pk})  # fmt: skip
    return launch


def activate(user, version_id: int, *, request=None) -> Skill:
    """Версия становится рабочей. Новая — после пробы на 20 диалогах; прежняя рабочая — сразу."""
    _need(user, "agent.launch")
    with transaction.atomic():
        version = _version(version_id)
        skill = Skill.objects.select_for_update().get(pk=version.skill_id)
        if version.activated_at is None:
            probe = probe_out(version)
            if probe is None or probe["dialogs"] < PROBE_DIALOGS:
                raise ApiProblem(409, "probe_not_done")
            if probe["reviews"].get(Run.Review.CRITICAL):
                raise ApiProblem(409, "probe_critical")  # разбор нашёл критичную ошибку
            version.activated_at = timezone.now()
            version.save(update_fields=["activated_at"])
        before = skill.active.number if skill.active else None
        skill.active = version
        skill.save(update_fields=["active"])
        # Проба больше не нужна: рабочая версия идёт во все ответы.
        version.probes.exclude(state=Launch.State.OFF).update(state=Launch.State.OFF, reason="")
    record("agent.skill_activated", actor=user, request=request, obj=skill,
           data={"number": version.number, "before": before})  # fmt: skip
    return skill


def own_skills(ids) -> list[Skill]:
    """Свои скиллы для карточки запуска: только существующие и с рабочей версией."""
    ids = sorted({int(pk) for pk in ids or []})
    rows = list(Skill.objects.filter(pk__in=ids, part=Skill.Part.OWN, active__isnull=False))
    if len(rows) != len(ids):
        raise ApiProblem(422, "bad_own_skill")
    return rows
