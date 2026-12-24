"""Права на разделы. Каждый маршрут API называет раздел, к которому он относится.

Права роли = умолчания roles.py с поправками таблицы RoleGrant (T37, D-172). У человека из
разделов роли убраны строки SectionOff (S97). Все проверки идут через sections_of и has_action:
правка прав действует со следующего запроса."""

from functools import wraps

from django.conf import settings

from config.errors import ApiProblem

from .models import RoleGrant, SectionOff
from .roles import ACTIONS, ALL_SECTIONS, SECTIONS, menu_from, sections_for


def totp_required(user) -> bool:
    """Роль обязана входить с кодом: директор и владелец платформы (SECOND_FACTOR_ROLES, T12)."""
    return user.role in settings.SECOND_FACTOR_ROLES


def totp_setup_needed(user) -> bool:
    """Код обязателен, а второй фактор не настроен: экран настройки до работы. В просмотре
    чужого экрана (S96) код уже ввёл тот, кто смотрит."""
    return totp_required(user) and user.totp_on is None and not getattr(user, "viewed", False)


def grants_of(role: str) -> dict[tuple[str, str], bool]:
    """Поправки прав роли: (вид, код) → включено. Код, которого больше нет в roles.py, ничего
    не открывает: меню строится по ALL_SECTIONS, действия — по ACTIONS."""
    rows = RoleGrant.objects.filter(role=role).values_list("kind", "code", "allowed")
    return {(kind, code): allowed for kind, code, allowed in rows}


def _grants(user) -> dict[tuple[str, str], bool]:
    """Поправки прав роли человека. Читаются 1 раз на объект человека, то есть на запрос."""
    role = getattr(user, "role", "")
    cached = getattr(user, "_role_grants", None)
    if cached is None or cached[0] != role:
        cached = (role, grants_of(role) if role else {})
        user._role_grants = cached
    return cached[1]


def sections_off(user) -> set[str]:
    """Разделы, убранные у этого человека (S97). Читаются 1 раз на объект человека."""
    cached = getattr(user, "_sections_off", None)
    if cached is None:
        pk = getattr(user, "pk", None)
        rows = SectionOff.objects.filter(user_id=pk) if pk else SectionOff.objects.none()
        cached = user._sections_off = set(rows.values_list("code", flat=True))
    return cached


def sections_of(user) -> set[str]:
    """Разделы человека: разделы его роли без убранных у него лично."""
    return role_sections(user) - sections_off(user) if getattr(user, "role", "") else set()


def role_sections(user) -> set[str]:
    """Разделы роли человека: умолчание с поправками. Это максимум для человека (S97)."""
    role = getattr(user, "role", "")
    sections = set(SECTIONS.get(role, ()))
    for (kind, code), allowed in _grants(user).items():
        if kind == RoleGrant.Kind.SECTION:
            if allowed:
                sections.add(code)
            else:
                sections.discard(code)
    return sections


def sees_stock(user) -> bool:
    """Остаток 1С (и «без документов») видят люди с заказами или складом. Технолог и
    ответственный за справочник видят товары и цены, но не остатки."""
    return bool({"orders", "stock"} & sections_of(user))


def menu_of(user) -> list[str]:
    return menu_from(getattr(user, "role", ""), sections_of(user))


def has_action(user, action: str) -> bool:
    """Есть ли у человека право на действие. Для выбора внутри маршрута.

    Раздел действия убран — действия тоже нет: экран дня и чужой раздел его данных не покажут."""
    if not sections_for(action) & sections_of(user):
        return False
    found = _grants(user).get((RoleGrant.Kind.ACTION, action))
    if found is not None:
        return found
    return getattr(user, "role", "") in ACTIONS[action]


def beyond(actor, user) -> bool:
    """Есть ли у user раздел или действие, снятые у actor: у его роли (T37) или лично (S97)."""
    removed = sections_off(actor) | (SECTIONS.get(actor.role, set()) - sections_of(actor))
    lost = [code for code in ACTIONS if actor.role in ACTIONS[code] and not has_action(actor, code)]
    return bool(removed & sections_of(user)) or any(has_action(user, code) for code in lost)


def actions_of(user) -> list[str]:
    return sorted(action for action in ACTIONS if has_action(user, action))


def require_section(*sections: str):
    """Пускает только роль, у которой есть этот раздел. Иначе ответ 403 forbidden.

    Разделов несколько — маршрут нужен экранам их всех, хватает 1 из них."""
    if not sections or not set(sections) <= set(ALL_SECTIONS):
        raise ValueError(f"Unknown section: {sections}")

    def decorator(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if not sections_of(request.user) & set(sections):
                raise ApiProblem(403, "forbidden")
            # Директор и владелец платформы работают только с настроенным вторым фактором.
            if totp_setup_needed(request.user):
                raise ApiProblem(403, "second_factor_setup")
            return view(request, *args, **kwargs)

        wrapper.section = sections[0] if len(sections) == 1 else sections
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


def not_in_view(func):
    """GET с действием вне базы или с ключом входа: в просмотре экрана сотрудника (S96) закрыт.
    Транзакция READ ONLY держит только базу, шлюз и чужую службу она не остановит."""

    @wraps(func)
    def inner(request, *args, **kwargs):
        if getattr(request.user, "viewed", False):
            raise ApiProblem(403, "view_only")
        return func(request, *args, **kwargs)

    return inner
