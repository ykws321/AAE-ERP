"""Права на разделы. Каждый маршрут API называет раздел, к которому он относится."""

from functools import wraps

from config.errors import ApiProblem

from .roles import ACTIONS, ALL_SECTIONS, menu_for


def require_section(section: str):
    """Пускает только роль, у которой есть этот раздел. Иначе ответ 403 forbidden."""
    if section not in ALL_SECTIONS:
        raise ValueError(f"Unknown section: {section}")

    def decorator(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if section not in menu_for(request.user.role):
                raise ApiProblem(403, "forbidden")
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
