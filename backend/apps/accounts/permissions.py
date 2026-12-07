"""Права на разделы. Каждый маршрут API называет раздел, к которому он относится.

Права роли = умолчания roles.py с поправками таблицы RoleGrant (T37, D-172). Все проверки идут
через sections_of и has_action: правка прав действует со следующего запроса."""

from functools import wraps

from django.conf import settings

from config.errors import ApiProblem

from .models import RoleGrant
from .roles import ACTIONS, ALL_SECTIONS, SECTIONS, menu_from


def totp_required(user) -> bool:
    """Роль обязана входить с кодом: директор и владелец платформы (SECOND_FACTOR_ROLES, T12)."""
    return user.role in settings.SECOND_FACTOR_ROLES


def totp_setup_needed(user) -> bool:
    """Код обязателен, а второй фактор не настроен: экран настройки до работы."""
    return totp_required(user) and user.totp_on is None


def grants_of(role: str) -> dict[tuple[str, str], bool]:
    """Поправки прав роли: (вид, код) → включено. Код, которого больше нет в roles.py, не
    действует: старая строка таблицы не открывает новый раздел с тем же именем."""
    rows = RoleGrant.objects.filter(role=role).values_list("kind", "code", "allowed")
    known = {RoleGrant.Kind.SECTION: set(ALL_SECTIONS), RoleGrant.Kind.ACTION: set(ACTIONS)}
    return {(kind, code): allowed for kind, code, allowed in rows if code in known.get(kind, ())}


def _grants(user) -> dict[tuple[str, str], bool]:
    """Поправки прав роли человека. Читаются 1 раз на объект человека, то есть на запрос."""
    role = getattr(user, "role", "")
    cached = getattr(user, "_role_grants", None)
    if cached is None or cached[0] != role:
        cached = (role, grants_of(role) if role else {})
        user._role_grants = cached
    return cached[1]


def sections_of(user) -> set[str]:
    """Разделы человека: умолчание роли с поправками."""
    role = getattr(user, "role", "")
    sections = set(SECTIONS.get(role, ()))
    for (kind, code), allowed in _grants(user).items():
        if kind == RoleGrant.Kind.SECTION:
            if allowed:
                sections.add(code)
            else:
                sections.discard(code)
    return sections


def menu_of(user) -> list[str]:
    return menu_from(getattr(user, "role", ""), sections_of(user))


def has_action(user, action: str) -> bool:
    """Есть ли у человека право на действие. Для выбора внутри маршрута."""
    found = _grants(user).get((RoleGrant.Kind.ACTION, action))
    if found is not None:
        return found
    return getattr(user, "role", "") in ACTIONS[action]


def actions_of(user) -> list[str]:
    return sorted(action for action in ACTIONS if has_action(user, action))


def require_section(section: str):
    """Пускает только роль, у которой есть этот раздел. Иначе ответ 403 forbidden."""
    if section not in ALL_SECTIONS:
        raise ValueError(f"Unknown section: {section}")

    def decorator(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if section not in sections_of(request.user):
                raise ApiProblem(403, "forbidden")
            # Директор и владелец платформы работают только с настроенным вторым фактором.
            if totp_setup_needed(request.user):
                raise ApiProblem(403, "second_factor_setup")
            return view(request, *args, **kwargs)

        wrapper.section = section
        return wrapper

    return decorator


def require_action(action: str):
    """Пускает только роль, которой разрешено это действие. Ставьте под require_section."""
    if action not in ACTIONS:
        raise ValueError(f"Unknown action: {action}")

    def decorator(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if not has_action(request.user, action):
                raise ApiProblem(403, "forbidden")
            return view(request, *args, **kwargs)

        wrapper.action = action
        return wrapper

    return decorator
