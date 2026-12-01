"""Скиллы задач, функции и круги клиентов агента общения. Источник: вкладка «Агенты и скиллы».

Скилл задач работает по карточке запуска. Сквозные скиллы (голос, правила, продавец) работают
в каждом ответе: их список — CROSS.
"""

# Сквозные скиллы: файл в папке skills.
CROSS = ("aae-voice", "aae-rules", "aae-salesman")

# Скилл задач -> файлы скилла. Скилл этапа 1 отвечает на сообщение клиента.
SKILLS = {
    "first_reply": ("aae-first-reply",),
    "qualify": ("aae-lead-qualify",),
    "product": ("aae-product", "aae-product-consult"),
    "price": ("aae-product", "aae-price-stock"),
    "complaint": ("aae-complaint",),
}
FUNCTIONS = ("learn", "draft", "auto")
CIRCLES = ("new_leads", "leads", "clients", "all")
# Причины паузы запуска: вручную, объём набран, жалоба клиента, критичная ошибка при разборе.
PAUSES = ("manual", "volume", "complaint", "critical")
# Круг клиентов -> круги, в которые входит диалог этого круга.
WIDER = {
    "new_leads": ("new_leads", "leads", "all"),
    "leads": ("leads", "all"),
    "clients": ("clients", "all"),
}
