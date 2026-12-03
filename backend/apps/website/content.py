"""Содержание сайта: схема полей, заводское содержание и проверка (W05, D-144).

schema.json и defaults.json — копии site/schema.json и site/content.json. Копию сверяет тест.
Проверка не обрезает текст и не меняет значения: она убирает лишние поля и называет ошибки.
Черновик с ошибкой хранится. Предпросмотр и публикация ждут черновик без ошибок.
"""

import copy
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCHEMA = json.loads((HERE / "schema.json").read_text(encoding="utf-8"))
DEFAULTS = json.loads((HERE / "defaults.json").read_text(encoding="utf-8"))

LAYOUTS = [item["id"] for item in SCHEMA["layouts"]]
LIMITS = SCHEMA["limits"]
TEXTS = {item["key"]: item for item in SCHEMA["texts"]}
PARTS = ("layout", "contacts", "company", "texts", "cats", "products", "tasks", "hits")

ID = re.compile(r"^[a-z0-9-]{1,40}$")
HEX = re.compile(r"^#[0-9a-f]{6}$")
# Фото товара: заводская текстура сайта или фото из CRM (/m/<sha>). Размер добавляет сайт.
PHOTO = re.compile(r"^/(media/tex/[a-z0-9-]{1,40}|m/[a-f0-9]{32})$")
EMAIL = re.compile(r"^[^\s@<>\"']+@[^\s@<>\"']+\.[a-z]{2,}$", re.I)
URL = re.compile(r"^https://[^\s<>\"']+$", re.I)
PHONE = re.compile(r"^[+\d\s()\-]+$")
SAY_WORD = re.compile(r"^\{([a-z0-9-]{1,40})\}$")

# Поля товара, группы и подборки: имя → (наибольшая длина, обязательно).
PRODUCT_TEXT = {"name": (120, True), "short": (40, False), "note": (200, False),
                "pack": (40, False)}  # fmt: skip
CAT_TEXT = {"name": (40, True)}
TASK_TEXT = {"title": (60, True), "short": (30, False), "cap": (120, False),
             "what": (40, False), "base": (40, False)}  # fmt: skip
GROUP_NAME = 40
NUMBER_MAX = 1_000_000_000


def defaults() -> dict:
    return copy.deepcopy(DEFAULTS)


def _text(value) -> str:
    return value if isinstance(value, str) else ("" if value is None else str(value))


def _number(value):
    """Число или None. Строка с числом тоже число: поле формы отдаёт текст."""
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, int | float):
        return int(value) if float(value).is_integer() else value
    try:
        found = float(str(value).replace(",", ".").replace(" ", ""))
    except ValueError:
        return value
    return int(found) if found.is_integer() else found


class Problems:
    def __init__(self):
        self.items: list[dict] = []

    def add(self, path: str, code: str):
        self.items.append({"path": path, "code": code})


def _check_text(problems, path, value, limit, *, required=False, one_line=True):
    if required and not value.strip():
        problems.add(path, "required")
    elif len(value) > limit:
        problems.add(path, "too_long")
    elif one_line and "\n" in value:
        problems.add(path, "one_line")


def _contacts(raw, problems) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    out = {}
    for field in SCHEMA["contacts"]:
        key, kind = field["key"], field["kind"]
        value = _text(raw.get(key, DEFAULTS["contacts"].get(key, ""))).strip()
        out[key] = value
        path = f"contacts.{key}"
        if len(value) > field["max"]:
            problems.add(path, "too_long")
        elif not value:
            continue
        elif kind == "phone":
            digits = re.sub(r"\D", "", value)
            if not PHONE.match(value) or not 7 <= len(digits) <= 15:
                problems.add(path, "bad_phone")
        elif kind == "email" and not EMAIL.match(value):
            problems.add(path, "bad_email")
        elif kind == "url" and not URL.match(value):
            problems.add(path, "bad_url")
        elif kind == "text" and "\n" in value:
            problems.add(path, "one_line")
    return out


def _company(raw, problems) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    out = {}
    for field in SCHEMA["company"]:
        key = field["key"]
        value = _text(raw.get(key, DEFAULTS["company"].get(key, "")))
        out[key] = value
        _check_text(problems, f"company.{key}", value, field["max"], required=key == "name",
                    one_line=field["kind"] != "multiline")  # fmt: skip
    return out


def _texts(raw, problems, product_ids: set) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    out = {}
    for key, field in TEXTS.items():
        value = _text(raw.get(key, DEFAULTS["texts"].get(key, "")))
        out[key] = value
        path = f"texts.{key}"
        _check_text(problems, path, value, field["max"],
                    one_line=field["format"] in ("plain", "say"))  # fmt: skip
        if field["format"] == "say":
            for word in value.split():
                found = SAY_WORD.match(word)
                if found and found.group(1) not in product_ids:
                    problems.add(path, "unknown_product")
                    break
    return out


def _list(raw, key) -> list:
    return raw if isinstance(raw, list) else copy.deepcopy(DEFAULTS[key])


def _ids(rows, part, problems) -> None:
    seen = set()
    for index, row in enumerate(rows):
        path = f"{part}.{index}.id"
        if not ID.match(row["id"]):
            problems.add(path, "bad_id")
        elif row["id"] in seen:
            problems.add(path, "duplicate")
        seen.add(row["id"])


def _products(raw, problems) -> list:
    rows = []
    for index, item in enumerate(_list(raw, "products")):
        item = item if isinstance(item, dict) else {}
        path = f"products.{index}"
        row = {"id": _text(item.get("id")).strip(), "cat": _text(item.get("cat")).strip()}
        for key, (limit, required) in PRODUCT_TEXT.items():
            row[key] = _text(item.get(key))
            _check_text(problems, f"{path}.{key}", row[key], limit, required=required)
        for key in ("kg", "price"):
            row[key] = _number(item.get(key))
            value = row[key]
            if value is not None and (
                isinstance(value, bool | str) or not 0 <= value <= NUMBER_MAX
            ):
                problems.add(f"{path}.{key}", "bad_number")
        row["hex"] = _text(item.get("hex")).strip().lower()
        if not HEX.match(row["hex"]):
            problems.add(f"{path}.hex", "bad_color")
        row["mat"] = _text(item.get("mat")).strip()
        if row["mat"] not in SCHEMA["materials"]:
            problems.add(f"{path}.mat", "bad_choice")
        row["photo"] = _text(item.get("photo")).strip()
        if row["photo"] and not PHOTO.match(row["photo"]):
            problems.add(f"{path}.photo", "bad_photo")
        row["hidden"] = bool(item.get("hidden"))
        crm = item.get("crm")
        row["crm"] = crm if isinstance(crm, int) and not isinstance(crm, bool) and crm > 0 else None
        rows.append(row)
    if len(rows) > LIMITS["products"]:
        problems.add("products", "too_many")
    _ids(rows, "products", problems)
    return rows


def _cats(raw, problems, product_ids: set) -> list:
    rows = []
    for index, item in enumerate(_list(raw, "cats")):
        item = item if isinstance(item, dict) else {}
        path = f"cats.{index}"
        row = {"id": _text(item.get("id")).strip()}
        for key, (limit, required) in CAT_TEXT.items():
            row[key] = _text(item.get(key))
            _check_text(problems, f"{path}.{key}", row[key], limit, required=required)
        row["band"] = _text(item.get("band")).strip()
        if row["band"] not in product_ids:
            problems.add(f"{path}.band", "unknown_product")
        row["flow"] = _text(item.get("flow")).strip()
        if row["flow"] not in SCHEMA["flows"]:
            problems.add(f"{path}.flow", "bad_choice")
        rows.append(row)
    if len(rows) > LIMITS["cats"]:
        problems.add("cats", "too_many")
    _ids(rows, "cats", problems)
    return rows


def _tasks(raw, problems, product_ids: set) -> list:
    rows = []
    for index, item in enumerate(_list(raw, "tasks")):
        item = item if isinstance(item, dict) else {}
        path = f"tasks.{index}"
        row = {"id": _text(item.get("id")).strip()}
        for key, (limit, required) in TASK_TEXT.items():
            row[key] = _text(item.get(key))
            _check_text(problems, f"{path}.{key}", row[key], limit, required=required)
        row["hex"] = _text(item.get("hex")).strip().lower()
        if not HEX.match(row["hex"]):
            problems.add(f"{path}.hex", "bad_color")
        row["scene"] = _text(item.get("scene")).strip()
        if row["scene"] not in SCHEMA["scenes"]:
            problems.add(f"{path}.scene", "bad_choice")
        groups = item.get("groups") if isinstance(item.get("groups"), list) else []
        row["groups"] = []
        for number, group in enumerate(groups):
            group = group if isinstance(group, dict) else {}
            name = _text(group.get("name"))
            ids = [_text(one).strip() for one in group.get("ids") or [] if one is not None]
            where = f"{path}.groups.{number}"
            _check_text(problems, f"{where}.name", name, GROUP_NAME, required=True)
            if len(ids) > LIMITS["group_items"]:
                problems.add(f"{where}.ids", "too_many")
            if any(one not in product_ids for one in ids):
                problems.add(f"{where}.ids", "unknown_product")
            row["groups"].append({"name": name, "ids": ids})
        if len(row["groups"]) > LIMITS["groups"]:
            problems.add(f"{path}.groups", "too_many")
        rows.append(row)
    if len(rows) > LIMITS["tasks"]:
        problems.add("tasks", "too_many")
    _ids(rows, "tasks", problems)
    return rows


def check(raw) -> tuple[dict, list[dict]]:
    """Содержание в порядке схемы и список ошибок [{path, code}]. Пустой список — можно на сайт."""
    raw = raw if isinstance(raw, dict) else {}
    problems = Problems()
    layout = _text(raw.get("layout", DEFAULTS["layout"]))
    if layout not in LAYOUTS:
        problems.add("layout", "bad_choice")
    products = _products(raw.get("products"), problems)
    product_ids = {row["id"] for row in products}
    hits = [_text(one).strip() for one in _list(raw.get("hits"), "hits") if one is not None]
    if len(hits) > LIMITS["hits"]:
        problems.add("hits", "too_many")
    if any(one not in product_ids for one in hits):
        problems.add("hits", "unknown_product")
    cats = _cats(raw.get("cats"), problems, product_ids)
    cat_ids = {row["id"] for row in cats}
    for index, row in enumerate(products):
        if row["cat"] not in cat_ids:
            problems.add(f"products.{index}.cat", "unknown_cat")
    content = {
        "layout": layout,
        "contacts": _contacts(raw.get("contacts"), problems),
        "company": _company(raw.get("company"), problems),
        "texts": _texts(raw.get("texts"), problems, product_ids),
        "cats": cats,
        "products": products,
        "tasks": _tasks(raw.get("tasks"), problems, product_ids),
        "hits": hits,
    }
    return content, problems.items


def changed_parts(old: dict, new: dict) -> list[str]:
    """Части содержания, которые отличаются. Для журнала и для отметки «есть правки»."""
    return [part for part in PARTS if old.get(part) != new.get(part)]
