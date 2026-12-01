"""Права на разделы. Каждый маршрут API называет раздел, к которому он относится."""

from functools import wraps

from django.conf import settings

from config.errors import ApiProblem

from .roles import ACTIONS, ALL_SECTIONS, menu_for


def totp_required(user) -> bool:
    """Роль обязана входить с кодом: директор и владелец платформы (SECOND_FACTOR_ROLES, T12)."""
    return user.role in settings.SECOND_FACTOR_ROLES


def totp_setup_needed(user) -> bool:
    """Код обязателен, а второй фактор не настроен: экран настройки до работы."""
    return totp_required(user) and user.totp_on is None


def require_section(section: str):
    """Пускает только роль, у которой есть этот раздел. Иначе ответ 403 forbidden."""
    if section not in ALL_SECTIONS:
        raise ValueError(f"Unknown section: {section}")

    def decorator(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if section not in menu_for(request.user.role):
                raise ApiProblem(403, "forbidden")
            # Директор и владелец платформы работают только с настроенным вторым фактором.
            if totp_setup_needed(request.user):
                raise ApiProblem(403, "second_factor_setup")
            return view(request, *args, **kwargs)

        wrapper.section = section
        return wrapper

    return decorator


def has_action(user, action: str) -> bool:
    """Есть ли у человека право на действие. Для выбора внутри маршрута."""
    return user.role in ACTIONS[action]


def require_action(action: str):
    """Пускает только роль, которой разрешено это действие. Ставьте под require_section."""
    if action not in ACTIONS:
        raise ValueError(f"Unknown action: {action}")

    def decorator(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if request.user.role not in ACTIONS[action]:
                raise ApiProblem(403, "forbidden")
            return view(request, *args, **kwargs)

        wrapper.action = action
        return wrapper

    return decorator
