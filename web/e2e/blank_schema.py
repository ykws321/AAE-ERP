"""Схема ответов для обхода с пустыми полями (AUDIT_BLANK, blank.cjs; T62, круг 129).

Из папки backend, на пробной копии базы:
python manage.py shell -v 0 -c "exec(open('../web/e2e/blank_schema.py', encoding='utf-8').read())"
Файл схемы: переменная среды BLANK_SCHEMA."""

import json
import os

from django.apps import apps
from django.db import models

from config.api import api

# Пустым в ответе не бывает: значение собирает сервер, или от него зависит вид экрана.
KEPT = {
    "call_state", "client_name", "currency", "deleted", "lane", "layout", "matched_by",
    "supply", "target", "task_status", "text_state",
}  # fmt: skip

doc = api.get_openapi_schema()
seen = {}
for model in apps.get_models():
    if model.__module__.startswith("apps."):
        for field in model._meta.fields:
            if isinstance(field, models.CharField | models.TextField):
                seen.setdefault(field.name, set()).add(field.blank)
paths = {}
for path, methods in doc["paths"].items():
    answer = methods.get("get", {}).get("responses", {}).get(200, {})
    schema = answer.get("content", {}).get("application/json", {}).get("schema")
    if schema:
        paths[path] = schema
blank = sorted(name for name, kinds in seen.items() if kinds == {True} and name not in KEPT)
with open(os.environ["BLANK_SCHEMA"], "w", encoding="utf-8") as file:
    json.dump({"paths": paths, "schemas": doc["components"]["schemas"], "blank": blank}, file)
print(f"путей {len(paths)}, пустых строк {len(blank)}")
