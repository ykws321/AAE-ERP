"""Сервер и веб-приложение называют разделы, роли и коды ошибок одинаково."""

import ast
import re
from pathlib import Path

from apps.accounts.models import Role
from apps.accounts.roles import ACTIONS, ALL_SECTIONS
from apps.agent import catalog as agent_catalog
from apps.agent import rules as agent_rules
from apps.agent.models import Fact, Launch, Lesson, Profile, Run, Study
from apps.backups import service as backups
from apps.catalog import service as catalog
from apps.channels import service as channels
from apps.channels.models import Channel, Message
from apps.clients import importer
from apps.clients import service as clients
from apps.clients.models import Client
from apps.deals import funnels
from apps.jobs import service as jobs
from apps.onec import service as onec
from apps.pricelists import service as prices
from apps.vault import service as vault
from apps.website import service as website

ROOT = Path(__file__).resolve().parents[2]
STRINGS = (ROOT / "web" / "src" / "strings.ts").read_text(encoding="utf-8")
BACKEND = ROOT / "backend"


def keys_of(block: str) -> set[str]:
    body = re.search(rf"^  {block}: \{{\n(.*?)^  \}}", STRINGS, re.S | re.M).group(1)
    # Ключ с точкой стоит в кавычках: "channels.transcribe".
    return set(re.findall(r'^    "?([\w.]+)"?:', body, re.M))


def error_codes_of_the_server() -> set[str]:
    codes = set()
    for path in [*BACKEND.glob("apps/**/*.py"), *BACKEND.glob("config/*.py")]:
        text = path.read_text(encoding="utf-8")
        codes |= set(re.findall(r'"error": "(\w+)"', text))
        codes |= set(re.findall(r'ApiProblem\(\d+, "(\w+)"\)', text))
        # Код ошибки файла идёт в ответ через ApiProblem(422, problem.code).
        codes |= set(re.findall(r'TableError\("(\w+)"\)', text))
        # Код ошибки фонового задания виден в консоли и в ленте сообщений.
        codes |= set(re.findall(r'jobs\.(?:Failed|Retry)\("(\w+)"\)', text))
        codes |= set(re.findall(r'_fail_message\([\w.]+, "(\w+)"', text))
        codes |= set(re.findall(r'_close\(job, State\.FAILED, "(\w+)"\)', text))
        # Ошибка ящика и Instagram идёт в карточку канала (link_error) и в задание отправки.
        codes |= set(re.findall(r'(?:MailError|InstagramError)\("(\w+)"', text))
    # Правила сообщений первым отдают причину отказа как код: ApiProblem(409, code).
    rules = (BACKEND / "apps/channels/openers.py").read_text(encoding="utf-8")
    codes |= set(re.findall(r'(?:return|code =) "(\w+)"', rules))
    return codes


def audit_actions_of_the_server() -> set[str]:
    """Коды журнала: первый аргумент record(). Переменная — значения из присваивания в функции."""
    codes = set()
    for path in [*BACKEND.glob("apps/**/*.py"), *BACKEND.glob("config/*.py")]:
        if "migrations" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for function in ast.walk(tree):
            if not isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            names = {}
            for node in ast.walk(function):
                if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
                    names[node.targets[0].id] = node.value
            for node in ast.walk(function):
                if not isinstance(node, ast.Call) or not node.args:
                    continue
                name = getattr(node.func, "id", getattr(node.func, "attr", ""))
                if name != "record":
                    continue
                first = node.args[0]
                if isinstance(first, ast.Name):
                    if first.id not in names:
                        continue  # record() самого модуля журнала: action — параметр
                    first = names[first.id]
                for item in ast.walk(first):
                    if isinstance(item, ast.Constant) and isinstance(item.value, str):
                        codes.add(item.value)
    return codes


def test_reports_texts_match_the_server():
    """Раздел «Отчёты»: панели, метрики, сроки долга и столбцы имеют подписи."""
    from apps.reports import metrics, service

    assert keys_of("reportPanels") == set(service.PANELS)
    assert keys_of("reportMetrics") == set(metrics.CATALOG)
    assert keys_of("debtAges") == set(metrics.DEBT_AGES)


def test_every_report_table_has_a_title():
    """Таблица панели без подписи показала бы код вместо заголовка (A-032: «clients»)."""
    text = (BACKEND / "apps/reports/service.py").read_text(encoding="utf-8")
    server = set(re.findall(r'"key": "(\w+)",\s+"columns"', text))
    assert {"managers", "clients", "top"} <= server
    block = re.search(r"^    tables: \{\n(.*?)^    \}", STRINGS, re.S | re.M).group(1)
    titles = set(re.findall(r"^      (\w+):", block, re.M))
    assert server <= titles, server - titles


def test_browser_probe_covers_every_role_of_people():
    """Проба в браузере (T04) входит под каждой ролью людей: новая роль не выпадает из пробы."""
    from apps.accounts.models import Role

    spec = (ROOT / "web" / "e2e" / "roles.spec.ts").read_text(encoding="utf-8")
    block = spec.split("const ROLES = [", 1)[1].split("];", 1)[0]
    roles = re.findall(r'"([a-z_]+)"', block)
    assert len(roles) == len(set(roles))
    assert set(roles) == set(Role.values) - {Role.AGENT}


def test_role_home_texts_match_the_server():
    """Главный экран роли (S47): имя экрана по роли и состояния обмена с 1С имеют подписи."""
    from apps.accounts.models import Role
    from apps.onec import service as onec

    assert keys_of("homeNames") <= set(Role.values)
    assert keys_of("homeShort") == keys_of("homeNames")
    assert keys_of("exchangeStates") == set(onec.EXCHANGE_STATES)


def test_every_audit_action_has_a_label():
    codes = audit_actions_of_the_server()
    # Проверка видит условные коды: «да» и «нет» обеих веток.
    assert {"orders.approved", "orders.rejected", "prices.hint_declined", "user.created"} <= codes
    assert keys_of("auditActions") == codes


def test_every_cause_of_a_step_has_a_label():
    """Кто или что сделало шаг: «Кто: sale» в журнале ничего не говорит."""
    found = set()
    for path in BACKEND.glob("apps/**/service.py"):
        found |= set(re.findall(r'\bby(?:": |: str = |=)"(\w+)"', path.read_text(encoding="utf-8")))
    assert {"order", "sale", "samples", "claims"} <= found
    assert found - keys_of("auditBy") == set()


def _constants(keys) -> set[str]:
    return {key.value for key in keys if isinstance(key, ast.Constant)}


def _recorded(nodes) -> tuple[set[str], set[str]]:
    """Коды полей из словаря в самом вызове record(data=…) и имена переменных в data."""
    fields, names = set(), set()
    for node in nodes:
        if not isinstance(node, ast.Call):
            continue
        if getattr(node.func, "id", getattr(node.func, "attr", "")) != "record":
            continue
        for value in [item.value for item in node.keywords if item.arg == "data"]:
            parts = [value]
            if isinstance(value, ast.Dict):
                fields |= _constants(value.keys)
                parts = [v for k, v in zip(value.keys, value.values, strict=True) if k is None]
            names |= {part.id for part in parts if isinstance(part, ast.Name)}
    return fields, names


def _audit_fields(source: str) -> set[str]:
    """Поля журнала 1 файла: и те, что функция собрала в переменную раньше, — data=done, где выше
    done["hours"] = …. Правки (done) собирают и помощники функции: их смотрим во всём файле."""
    tree = ast.parse(source)
    fields, spread = _recorded(ast.walk(tree))
    for function in [node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)]:
        nodes = list(ast.walk(function))
        names = _recorded(nodes)[1] | (spread & {"done"})
        for node in [node for node in nodes if isinstance(node, ast.Assign)]:
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id in names:
                    fields |= _constants(getattr(node.value, "keys", []))
                if isinstance(target, ast.Subscript) and getattr(target.value, "id", "") in names:
                    fields |= _constants([target.slice])
    return fields


def test_every_audit_field_has_a_label():
    """Подробности записи журнала (T62): код поля из record(data=…) имеет подпись."""
    from apps.channels import service as channels

    paths = BACKEND.glob("apps/**/*.py")
    fields = set().union(*(_audit_fields(path.read_text(encoding="utf-8")) for path in paths))
    # Ключ приходит из перечня: done[name] = value.
    fields |= {*channels.MAIL_FIELDS, *channels.TEMPO, "work_from", "work_to"}
    assert {"reason", "phones_added", "client"} <= fields  # словарь в самом вызове
    assert {"mailing_pause", "unchanged", "wait_minutes"} <= fields  # собран до вызова
    assert fields - keys_of("auditFields") == set()


def test_every_section_has_a_label():
    assert keys_of("menu") == set(ALL_SECTIONS)
    # Короткое имя для тёмной колонки и нижнего меню телефона.
    assert keys_of("menuShort") == set(ALL_SECTIONS)


def test_every_role_has_a_label():
    assert keys_of("roles") == set(Role.values)


def test_every_right_has_a_name_and_a_group():
    """Экран «Права ролей» (T37): имя каждого действия и группа по началу кода."""
    assert keys_of("rightNames") == set(ACTIONS)
    groups = re.search(r"^    rightGroups: \{\n(.*?)^    \}", STRINGS, re.S | re.M).group(1)
    named = set(re.findall(r"^      (\w+):", groups, re.M))
    assert {action.split(".")[0] for action in ACTIONS} <= named


def test_every_error_code_has_a_text():
    codes = error_codes_of_the_server()
    assert {"invalid_credentials", "forbidden", "unauthorized", "xls_not_supported"} <= codes
    assert {"no_file", "gateway_refused", "send_unsure", "stale", "unknown_kind"} <= codes
    assert codes <= keys_of("errors")


def test_import_fields_problems_and_statuses_have_labels():
    assert keys_of("importFields") == set(importer.FIELDS)
    assert keys_of("importProblems") == set(importer.PROBLEMS)
    assert keys_of("importActions") == {"new", "merge_existing", "merge_file", "skip"}
    assert keys_of("clientStatus") == {value or "unknown" for value in Client.Status.values}


def test_every_row_problem_of_the_code_is_in_the_list():
    text = (BACKEND / "apps/clients/importer.py").read_text(encoding="utf-8")
    text += (BACKEND / "apps/clients/service.py").read_text(encoding="utf-8")
    used = set(re.findall(r'problems(?:\.append\(| = \[)"(\w+)"', text))
    used |= set(re.findall(r'notes\.append\("(\w+)"\)', text))
    assert used == set(importer.PROBLEMS)


def test_every_reason_of_a_client_pair_has_a_label():
    text = (BACKEND / "apps/clients/dedup.py").read_text(encoding="utf-8")
    used = set(re.findall(r'reasons\.append\("(\w+)"\)', text))
    used |= set(re.findall(r'reasons = [\d.]+(?: \+ [\d.]+ \* \w+)?, \["(\w+)"\]', text))
    assert {"same_phone", "same_name", "similar_name", "generic_name"} <= used
    assert keys_of("pairReasons") == used


def test_deal_codes_have_labels():
    stages = {f"{name}_{code}" for name, order in funnels.FUNNELS.items() for code, _ in order}
    assert keys_of("dealFunnels") == set(funnels.FUNNELS)
    assert keys_of("dealStages") == stages
    # Задача этапа носит код этапа, задача об образцах — свой код (S44, D-309).
    kinds = (funnels.SAMPLE_FEEDBACK, funnels.SAMPLE_MISSING)
    samples = {f"{name}_{kind}" for name in funnels.SAMPLE_STAGES for kind in kinds}
    assert keys_of("dealTasks") == stages | samples
    assert keys_of("dealReasons") == set(funnels.LOST_REASONS)
    assert keys_of("dealSources") == set(funnels.SOURCES)
    assert keys_of("dealFacts") == set(funnels.FACTS)
    text = (BACKEND / "apps/deals/service.py").read_text(encoding="utf-8")
    events = set(re.findall(r'record\(\s*"deals\.(\w+)"', text))
    assert len(events) >= 8 and keys_of("dealEvents") == events


def test_channel_codes_have_labels():
    assert keys_of("chatStates") == set(Channel.State.values)
    assert keys_of("chatModes") == set(Channel.Mode.values)
    assert keys_of("chatRules") == set(Channel.LeadRule.values)
    assert keys_of("mailRules") == set(Channel.LeadRule.values)
    assert keys_of("chatKinds") == set(Channel.Kind.values)
    assert keys_of("chatStatus") == set(Message.Status.values)
    assert keys_of("chatPauses") == set(Channel.Pause.values)
    assert keys_of("chatOrigins") == set(Message.Origin.values)
    assert keys_of("messageKinds") == set(Message.Kind.values)
    # Звонок и видеозвонок носят 1 набор итогов.
    assert keys_of("calls") == set(Message.CallState.values)
    assert keys_of("videoCalls") == set(Message.CallState.values)


def test_every_key_of_the_console_has_a_label_and_a_hint():
    assert keys_of("secretNames") == set(vault.NAMES)
    assert keys_of("secretHints") == set(vault.NAMES)


def test_every_state_and_error_of_backups_has_a_text():
    script = (ROOT / "ops" / "backups.sh").read_text(encoding="utf-8")
    steps = set(re.findall(r"\{ fail (\w+); return 1; \}", script))
    assert {"crm_dump", "media", "gateway_dump", "check"} <= steps <= set(backups.ERRORS)
    assert keys_of("backupStates") == set(backups.STATES)
    assert keys_of("backupErrors") == set(backups.ERRORS)


def test_every_reason_and_state_of_a_price_has_a_text():
    assert keys_of("priceReasons") == set(prices.REASONS)
    assert keys_of("priceStates") == set(Message.Status.values) | {"deleted", "gone"}


def test_every_kind_of_a_background_job_has_a_label():
    assert keys_of("jobKinds") == set(jobs.HANDLERS)


def test_every_reason_of_a_handoff_has_a_text():
    # max_messages: запуск с черновиками передаёт диалог после предела сообщений агента.
    extra = {"no_text", "model", "unsafe", "max_messages"}
    reasons = {reason for reason, _ in agent_rules.HANDOFF} | extra
    assert keys_of("draftReasons") == reasons


def test_agent_codes_have_labels():
    assert keys_of("agentSkills") == set(agent_catalog.SKILLS)
    assert keys_of("agentFunctions") == set(agent_catalog.FUNCTIONS) == set(Launch.Function.values)
    assert keys_of("agentCircles") == set(agent_catalog.CIRCLES) == set(Launch.Circle.values)
    assert keys_of("agentHours") == set(Launch.Hours.values)
    assert keys_of("agentStates") == set(Launch.State.values)
    assert keys_of("agentPauses") == set(agent_catalog.PAUSES)
    assert keys_of("agentRuns") == set(Run.Status.values)
    assert keys_of("agentReviews") == set(Run.Review.values)
    assert keys_of("agentVerdicts") == set(agent_rules.VERDICTS)


def test_learning_codes_have_labels():
    assert keys_of("lessonStates") == set(Lesson.State.values)
    assert keys_of("lessonTopics") == set(Lesson.Topic.values)
    assert keys_of("lessonSources") == set(Lesson.Source.values)
    assert keys_of("studyDigests") == {value or "none" for value in Study.Digest.values}


def test_profile_codes_have_labels():
    assert keys_of("profileFields") == set(Fact.Field.values)
    assert keys_of("factStates") == set(Fact.State.values)
    assert keys_of("profileStates") == set(Profile.State.values)


def test_orders_texts_match_the_server():
    """Раздел «Заказы» (S09): этапы, проверки, поводы, причины, файлы и журнал имеют подписи."""
    from apps.orders import service as orders
    from apps.orders.models import File, Order, Terms

    assert keys_of("orderStages") == set(Order.Stage.values)
    assert keys_of("orderStageHints") == set(Order.Stage.values)
    assert keys_of("orderChecks") == set(orders.CHECKS)
    assert keys_of("orderLevels") == set(orders.CHECKS.values())
    assert keys_of("orderAttention") == set(orders.ATTENTION)
    assert keys_of("orderDocs") == set(Order.Docs.values)
    assert keys_of("orderWays") == set(Order.Way.values)
    assert keys_of("termsDocs") == set(Terms.Docs.values)
    assert keys_of("orderCancel") == set(orders.CANCEL_REASONS)
    assert keys_of("orderFileKinds") == set(File.Kind.values)
    text = (BACKEND / "apps/orders/service.py").read_text(encoding="utf-8")
    events = set(re.findall(r'"(orders\.\w+)"', text)) - {
        "orders.work", "orders.all", "orders.approve", "orders.terms", "orders.documents",
        "orders.pay", "orders.ship", "orders.reserve", "orders.purchase", "orders.settings",
        "orders.onec_sale", "orders.onec_post",
    }  # fmt: skip
    events |= {"orders.approved", "orders.rejected"}  # действие решения собирается в коде
    assert keys_of("orderEvents") == events
    actions = re.search(r"^    actions: \{\n(.*?)^    \}", STRINGS, re.S | re.M).group(1)
    labels = set(re.findall(r"^      (\w+):", actions, re.M))
    # «edit» и «shipping» — не кнопки полосы: правка черновика и строка «День и место отгрузки».
    assert set(orders.ACTIONS) - {"edit", "shipping"} <= labels | {"approve"}


def test_rhythm_texts_match_the_server():
    """Ритм и воронка «Возврат клиента» (S24): статусы, сигналы, результаты, поля настроек."""
    assert keys_of("rhythmStatus") == set(funnels.RHYTHM_STATUSES)
    assert keys_of("rhythmSignals") == set(funnels.SIGNALS)
    assert keys_of("dealOutcomes") == set(funnels.OUTCOMES)
    assert keys_of("rhythmFields") == set(funnels.RHYTHM)


def test_every_auto_message_kind_has_a_label_and_a_rule():
    from apps.campaigns import service as campaigns

    def nested(block: str) -> set[str]:
        body = re.search(rf"^    {block}: \{{\n(.*?)^    \}}", STRINGS, re.S | re.M).group(1)
        return set(re.findall(r'^      "?([\w.]+)"?:', body, re.M))

    # Новый вид автосообщения без подписи на экране показал бы код (S102).
    assert nested("autoKinds") == set(campaigns.AUTO_KINDS)
    assert nested("autoWhen") == set(campaigns.AUTO_KINDS)


def test_site_lists_name_their_limit():
    """«Сайт» показывает последние строки и говорит, сколько их: предел в словах — предел сервера
    (T62, круг 51)."""
    said = {
        "leadsHint": website.LEADS_SHOWN,
        "versionsHint": website.VERSIONS_SHOWN,
        "agentLast": website.ASKS_SHOWN,
    }
    for name, limit in said.items():
        text = re.search(rf"^    {name}:.*?(?=^    \w+:)", STRINGS, re.S | re.M).group(0)
        assert re.search(rf"последние {limit}\b", text.replace("\\u00a0", " ")), name


def test_short_lists_say_the_same_limit_on_both_sides():
    """Подбор и короткий список показывают первые строки, и экран говорит об этом. Предел знают обе
    стороны: с другим числом примечание не появится (T62, круг 66)."""
    web = ROOT / "web" / "src"
    pick = re.search(
        r"PICK = \{ products: (\d+), clients: (\d+)", (web / "hooks.ts").read_text("utf-8")
    )
    assert [int(part) for part in pick.groups()] == [catalog.PICK_ROWS, clients.PICK_ROWS]
    screens = {
        "ActPart": ("ACTS_SHOWN", onec.ACTS_SHOWN),
        "Chat": ("STARRED_SHOWN", channels.MAX_STARRED),
    }
    for name, (label, limit) in screens.items():
        text = (web / "sections" / f"{name}.tsx").read_text("utf-8")
        assert re.search(rf"const {label} = (\d+);", text).group(1) == str(limit)
