"""Раздел «Сайт» (W05, D-143–D-146): черновик, предпросмотр, публикация с версиями, фото,
агент сайта и заявки с сайта. Сайт в тесте — запись запросов вместо Cloudflare Worker."""

import io
import json
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from django.utils import timezone
from PIL import Image

from apps.accounts.models import Role
from apps.agent import service as agent
from apps.audit.models import AuditLog
from apps.catalog.models import Price, PriceType, Product
from apps.clients.models import Client
from apps.deals.models import Deal
from apps.vault import service as vault
from apps.website import content, service, worker
from apps.website.models import Ask, Lead, Photo, Site, Version

from .conftest import do_login, post_json

URL = "/api/v1/site"
ROOT = Path(__file__).resolve().parents[2]


class FakeSite:
    """Сайт: пишет каждый запрос CRM и отдаёт заготовленный ответ."""

    def __init__(self):
        self.calls = []
        self.leads = []
        self.fail = ""

    def __call__(self, base, method, path, *, body=None, data=None, content_type=""):
        self.calls.append({"base": base, "method": method, "path": path, "body": body,
                           "data": data, "type": content_type})  # fmt: skip
        if self.fail:
            raise worker.SiteError(self.fail)
        if path == "/api/crm/leads":
            return {"leads": list(self.leads)}
        return {"ok": True}

    def paths(self):
        return [call["path"] for call in self.calls]


@pytest.fixture
def site(monkeypatch, db):
    fake = FakeSite()
    monkeypatch.setattr(worker, "call", fake)
    vault.set_value("site_key", "site-key-0123456789abcdef", actor=None)
    Site.objects.update_or_create(pk=1, defaults={"url": "https://aae.example.kz"})
    return fake


def login(client, make_user, role, email=None):
    make_user(email=email or f"{role}@example.kz", role=role)
    do_login(client, email=email or f"{role}@example.kz")


def test_site_files_are_the_same_as_in_the_site_folder():
    """1 схема полей: CRM проверяет то же содержание, что показывает сайт."""
    for mine, theirs in (("schema.json", "schema.json"), ("defaults.json", "content.json")):
        here = (ROOT / "backend/apps/website" / mine).read_text(encoding="utf-8")
        there = (ROOT / "site" / theirs).read_text(encoding="utf-8")
        assert json.loads(here) == json.loads(there), mine


def test_default_content_has_no_problems():
    checked, problems = content.check(content.defaults())
    assert problems == []
    assert checked["layout"] == "palette"
    assert all(row["crm"] is None for row in checked["products"])


def test_check_names_each_bad_field():
    raw = content.defaults()
    raw["contacts"]["email"] = "sales(at)aae"
    raw["contacts"]["phone"] = "звоните"
    raw["contacts"]["map"] = "http://2gis.kz/x"
    raw["company"]["name"] = ""
    raw["texts"]["meta.title"] = "x" * 71
    raw["texts"]["palette.say.text"] = "Мы {nosuch} везём"
    raw["products"][1]["id"] = raw["products"][0]["id"]
    raw["products"][2]["price"] = "дорого"
    raw["products"][3]["hex"] = "red"
    raw["hits"] = ["nosuch"]
    raw["tasks"][0]["scene"] = "moon"
    raw["layout"] = "label"
    _, problems = content.check(raw)
    found = {(row["path"], row["code"]) for row in problems}
    assert {
        ("contacts.email", "bad_email"),
        ("contacts.phone", "bad_phone"),
        ("contacts.map", "bad_url"),
        ("company.name", "required"),
        ("texts.meta.title", "too_long"),
        ("texts.palette.say.text", "unknown_product"),
        ("products.1.id", "duplicate"),
        ("products.2.price", "bad_number"),
        ("products.3.hex", "bad_color"),
        ("hits", "unknown_product"),
        ("tasks.0.scene", "bad_choice"),
        ("layout", "bad_choice"),
    } <= found


def test_check_drops_unknown_fields_and_reads_numbers_from_text():
    raw = content.defaults()
    raw["secret"] = "x"
    raw["products"][0]["price"] = "1 250"
    raw["products"][0]["extra"] = "<script>"
    checked, problems = content.check(raw)
    assert problems == []
    assert "secret" not in checked
    assert checked["products"][0]["price"] == 1250
    assert "extra" not in checked["products"][0]


def test_section_belongs_to_marketer_director_and_owner(client, make_user, site):
    login(client, make_user, Role.MANAGER)
    assert client.get(URL).status_code == 403
    client.logout()
    login(client, make_user, Role.MARKETER)
    state = client.get(URL).json()
    assert state["draft"]["layout"] == "palette"
    assert state["problems"] == []
    assert state["key_set"] is True
    assert (state["can_publish"], state["can_settings"]) == (False, False)
    # Ключ сайта в ответ не идёт.
    assert "site-key-0123456789abcdef" not in json.dumps(state)


def test_marketer_saves_the_draft_and_the_site_does_not_change(client, make_user, site):
    login(client, make_user, Role.MARKETER)
    draft = client.get(URL).json()["draft"]
    draft["layout"] = "task"
    draft["contacts"]["phone"] = "+7 701 111 22 33"
    state = post_json(client, f"{URL}/draft", {"draft": draft}).json()
    assert state["draft"]["layout"] == "task"
    assert state["draft"]["contacts"]["phone"] == "+7 701 111 22 33"
    assert site.calls == []
    log = AuditLog.objects.get(action="site.draft_saved")
    assert set(log.data["parts"]) == {"layout", "contacts"}
    # Публикует директор: у маркетолога кнопки нет, маршрут отвечает 403.
    assert post_json(client, f"{URL}/publish", {}).status_code == 403
    assert Version.objects.count() == 0


def test_director_sees_on_the_day_screen_that_the_draft_waits(client, make_user, site):
    """«Сообщите директору» — писал экран маркетолога, а директор о черновике не знал (круг 75)."""

    def waiting(role, first=False):
        client.logout()
        if first:
            make_user(email=f"{role}@example.kz", role=role)
        do_login(client, email=f"{role}@example.kz")
        return (client.get("/api/v1/today").json().get("approvals") or {}).get("site")

    def save(**parts):
        client.logout()
        do_login(client, email=f"{Role.MARKETER}@example.kz")
        draft = client.get(URL).json()["draft"]
        post_json(client, f"{URL}/draft", {"draft": {**draft, **parts}})

    assert waiting(Role.DIRECTOR, first=True) == 0
    assert waiting(Role.MARKETER, first=True) is None  # публикует не он
    save()  # сохранили без правок
    assert waiting(Role.DIRECTOR) == 0
    save(layout="task")
    assert waiting(Role.DIRECTOR) == 1  # первой версии ещё нет, а черновик есть
    post_json(client, f"{URL}/publish", {})
    assert waiting(Role.DIRECTOR) == 0
    save(layout="palette")
    assert waiting(Role.DIRECTOR) == 1
    # Сайта в CRM ещё нет: экран дня открывается и строки о нём не заводит.
    Site.objects.all().delete()
    assert waiting(Role.DIRECTOR) == 0 and not Site.objects.exists()


def test_draft_with_a_bad_field_is_kept_but_cannot_go_to_the_site(client, make_user, site):
    login(client, make_user, Role.MARKETER)
    draft = client.get(URL).json()["draft"]
    draft["contacts"]["email"] = "нет почты"
    state = post_json(client, f"{URL}/draft", {"draft": draft}).json()
    assert state["problems"] == [{"path": "contacts.email", "code": "bad_email"}]
    answer = post_json(client, f"{URL}/preview")
    assert (answer.status_code, answer.json()) == (422, {"error": "site_invalid"})
    assert site.calls == []


def test_preview_sends_the_draft_with_a_fresh_link(client, make_user, site):
    login(client, make_user, Role.MARKETER)
    links = post_json(client, f"{URL}/preview").json()
    assert set(links) == {"palette", "task"}
    assert links["task"].startswith("https://aae.example.kz/preview?k=")
    call = site.calls[0]
    assert (call["method"], call["path"]) == ("POST", "/api/crm/draft")
    token = call["body"]["token"]
    assert len(token) >= 24 and f"k={token}&" in links["task"]
    again = post_json(client, f"{URL}/preview").json()
    assert again["task"] != links["task"]
    # Токен предпросмотра в журнал не идёт.
    assert token not in json.dumps(list(AuditLog.objects.values_list("data", flat=True)))


def goods(product, price, own):
    return {"id": product.pk, "name": product.name, "unit": product.unit,
            "pack_size": None, "pack_unit": "", "price": price, "own": own}  # fmt: skip


@pytest.mark.parametrize(
    ("name", "unit", "size", "pack", "per_kg"),
    [
        ("Мак", "кг", None, "", 23000),
        ("Мак 10кг", " Кг. ", "10", "кг", 23000),  # цена уже за кг: вес мешка её не делит
        ("Паприка 6*6мм 20кг", "кг", "20", "кг", 23000),
        ("Повидло 10кг", "шт", "10", "кг", 2300),
        ("Мак 500 гр", "шт", "500", "г", 46000),
        ("Повидло 7кг", "шт", "7", "кг", 3285.71),
        ("Повидло", "шт", None, "", 77),  # вес тары неизвестен: остаётся цена формы
        ("Масло 5л", "шт", "5", "л", 77),
        ("Соль", "т", None, "", 23),
        ("Мак", "", None, "", 77),
        ("Сливки 500гр*24шт", "шт", "500", "г", 77),  # цена за пачку или за коробку — не понять
        ("Пудра 6х1кг", "шт", "1", "кг", 77),
        ("Пудра 1кг (коробка 6шт)", "шт", "1", "кг", 77),
    ],
)
def test_site_gets_the_price_per_kg_not_per_1c_unit(client, make_user, site, name, unit, size,
                                                    pack, per_kg):  # fmt: skip
    """Сайт показывает цену за кг, а 1С держит её за «шт»: ведро ушло бы на сайт в 10 раз дороже
    (T62, круг 76)."""
    product = Product.objects.create(onec_ref="p1", name=name, name_key="проба", unit=unit,
                                     pack_size=size and Decimal(size), pack_unit=pack,
                                     synced_at=timezone.now())  # fmt: skip
    kind = PriceType.objects.create(use="sale", onec_ref="t1", name="Сайт")
    Price.objects.create(product=product, price_type=kind, value=Decimal("23000.00"),
                         period=timezone.localdate())  # fmt: skip
    Site.objects.filter(pk=1).update(price_type_id=kind.pk)
    login(client, make_user, Role.DIRECTOR)
    draft = client.get(URL).json()["draft"]
    draft["products"][0].update(crm=product.pk, price=77)
    link = post_json(client, f"{URL}/draft", {"draft": draft}).json()["crm"][str(product.pk)]
    assert (link["own"], link["pack_unit"]) == ("23000.00", pack)
    assert (link["pack_size"] and Decimal(link["pack_size"])) == (size and Decimal(size))
    assert (link["price"] is None) == (per_kg == 77)
    post_json(client, f"{URL}/publish", {"note": ""})
    assert site.calls[-1]["body"]["content"]["products"][0]["price"] == per_kg


def test_product_without_a_1c_price_keeps_the_price_of_the_form(client, make_user, site):
    """Цены выбранного типа у товара нет: связь стоит, на сайт идёт цена формы (T62, круг 76)."""
    product = Product.objects.create(onec_ref="p1", name="Мак", name_key="мак", unit="кг",
                                     synced_at=timezone.now())  # fmt: skip
    kind = PriceType.objects.create(use="sale", onec_ref="t1", name="Сайт")
    Site.objects.filter(pk=1).update(price_type_id=kind.pk)
    login(client, make_user, Role.DIRECTOR)
    draft = client.get(URL).json()["draft"]
    draft["products"][0].update(crm=product.pk, price=77)
    link = post_json(client, f"{URL}/draft", {"draft": draft}).json()["crm"][str(product.pk)]
    assert (link["price"], link["own"]) == (None, None)
    post_json(client, f"{URL}/publish", {"note": ""})
    assert site.calls[-1]["body"]["content"]["products"][0]["price"] == 77


def test_director_publishes_a_version_with_crm_prices(client, make_user, site):
    product = Product.objects.create(onec_ref="p1", name="Начинка яблоко (10кг)",
                                     name_key="начинка яблоко 10кг", unit="кг",
                                     synced_at=timezone.now())  # fmt: skip
    kind = PriceType.objects.create(use="sale", onec_ref="t1", name="Сайт")
    Price.objects.create(product=product, price_type=kind, value=Decimal("1390.00"),
                         period=timezone.localdate())  # fmt: skip
    Site.objects.filter(pk=1).update(price_type_id=kind.pk)
    login(client, make_user, Role.DIRECTOR)
    draft = client.get(URL).json()["draft"]
    draft["products"][0]["crm"] = product.pk
    bare = Product.objects.create(onec_ref="p2", name="Без цены", name_key="без цены",
                                  synced_at=timezone.now())  # fmt: skip
    draft["products"][1]["crm"] = bare.pk
    assert client.get(URL).json()["crm"] == {}
    saved = post_json(client, f"{URL}/draft", {"draft": draft}).json()
    # Форма называет связанный товар и цену, которая уйдёт на сайт, а не номер (T62, круг 76).
    assert saved["crm"] == {
        str(product.pk): goods(product, "1390.00", "1390.00"),
        str(bare.pk): goods(bare, None, None),
    }
    state = post_json(client, f"{URL}/publish", {"note": "Цены из 1С"}).json()
    assert state["version"]["number"] == 1
    assert state["unpublished"] == []
    sent = site.calls[-1]
    assert (sent["path"], sent["body"]["version"]) == ("/api/crm/publish", 1)
    assert sent["body"]["content"]["products"][0]["price"] == 1390
    found = client.get(f"{URL}/catalog", {"q": "яблоко"}).json()
    assert found == [goods(product, "1390.00", "1390.00")]
    # В версии — черновик, а не цена из 1С: откат вернёт связь с товаром, цену даст 1С снова.
    assert Version.objects.get().content["products"][0]["crm"] == product.pk
    assert AuditLog.objects.filter(action="site.published").count() == 1


def test_a_new_1c_price_is_not_on_the_site_until_someone_publishes(client, make_user, site):
    """На сайте стоит цена дня публикации, а CRM писала, что правок нет (круг 81)."""
    product = Product.objects.create(onec_ref="p1", name="Мак", name_key="мак", unit="кг",
                                     synced_at=timezone.now())  # fmt: skip
    kind = PriceType.objects.create(use="sale", onec_ref="t1", name="Сайт")
    price = Price.objects.create(product=product, price_type=kind, value=Decimal(1390),
                                 period=timezone.localdate())  # fmt: skip
    Site.objects.filter(pk=1).update(price_type_id=kind.pk)
    login(client, make_user, Role.DIRECTOR)
    draft = client.get(URL).json()["draft"]
    draft["products"][0]["crm"] = product.pk
    post_json(client, f"{URL}/draft", {"draft": draft})
    waits = lambda: client.get("/api/v1/today").json()["approvals"]["site"]  # noqa: E731
    state = post_json(client, f"{URL}/publish", {}).json()
    assert (state["prices_moved"], state["unpublished"], waits()) == ([], [], 0)

    price.value = Decimal("1500.50")
    price.save()
    state = client.get(URL).json()
    name = draft["products"][0]["name"]
    assert state["prices_moved"] == [{"name": name, "site": 1390, "now": 1500.5}]
    assert (state["unpublished"], waits()) == ([], 1)
    # Правка товара в черновике и новая цена — 1 и тот же раздел «Товары».
    draft["products"][1]["name"] = "Другое имя"
    post_json(client, f"{URL}/draft", {"draft": draft})
    assert (client.get(URL).json()["unpublished"], waits()) == (["products"], 1)
    state = post_json(client, f"{URL}/publish", {}).json()
    assert (state["prices_moved"], waits()) == ([], 0)
    assert site.calls[-1]["body"]["content"]["products"][0]["price"] == 1500.5
    # Версия до круга 81 цен не помнит: CRM о них не гадает.
    Version.objects.update(prices=None)
    price.delete()
    assert client.get(URL).json()["prices_moved"] == []


def test_site_refuses_and_no_version_appears(client, make_user, site):
    login(client, make_user, Role.DIRECTOR)
    site.fail = "site_key_wrong"
    answer = post_json(client, f"{URL}/publish", {})
    assert (answer.status_code, answer.json()) == (502, {"error": "site_key_wrong"})
    assert Version.objects.count() == 0
    assert client.get(URL).json()["push_error"] == "site_key_wrong"


def test_site_without_address_asks_for_setup(client, make_user, site):
    Site.objects.filter(pk=1).update(url="")
    site.fail = "site_url_missing"
    login(client, make_user, Role.DIRECTOR)
    answer = post_json(client, f"{URL}/publish", {})
    assert (answer.status_code, answer.json()) == (409, {"error": "site_url_missing"})


def test_rollback_puts_the_version_into_the_draft(client, make_user, site):
    login(client, make_user, Role.DIRECTOR)
    post_json(client, f"{URL}/publish", {})
    draft = client.get(URL).json()["draft"]
    draft["company"]["about"] = "Новый текст о компании"
    state = post_json(client, f"{URL}/draft", {"draft": draft}).json()
    assert state["unpublished"] == ["company"]
    version = Version.objects.get()
    state = post_json(client, f"{URL}/versions/{version.pk}/restore").json()
    assert state["draft"]["company"]["about"] == content.DEFAULTS["company"]["about"]
    assert state["unpublished"] == []
    assert post_json(client, f"{URL}/versions/999/restore").status_code == 404


def test_only_owner_sets_the_site_address(client, make_user, site):
    login(client, make_user, Role.DIRECTOR)
    assert post_json(client, f"{URL}/settings", {"url": "https://a.kz"}).status_code == 403
    client.logout()
    login(client, make_user, Role.PLATFORM_OWNER)
    bad = post_json(client, f"{URL}/settings", {"url": "javascript:alert(1)"})
    assert (bad.status_code, bad.json()) == (422, {"error": "site_url_bad"})
    state = post_json(client, f"{URL}/settings", {"url": "https://aae.kz/"}).json()
    assert state["url"] == "https://aae.kz"
    local = post_json(client, f"{URL}/settings", {"url": "http://localhost:8787"}).json()
    assert local["url"] == "http://localhost:8787"
    missing = post_json(client, f"{URL}/settings", {"url": "", "price_type_id": 999})
    assert missing.status_code == 404


def png(width=1200, height=900) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (width, height), (200, 120, 40)).save(out, "PNG")
    return out.getvalue()


def test_photo_goes_to_the_site_in_two_sizes(client, make_user, site):
    login(client, make_user, Role.MARKETER)
    answer = client.post(f"{URL}/photos", {"file": io.BytesIO(png())})
    path = answer.json()["photo"]
    sha = path.removeprefix("/m/")
    assert len(sha) == 32
    puts = [call for call in site.calls if call["method"] == "PUT"]
    assert [call["path"] for call in puts] == [f"/api/crm/media/{sha}-l.webp",
                                               f"/api/crm/media/{sha}-s.webp"]  # fmt: skip
    big = Image.open(io.BytesIO(puts[0]["data"]))
    assert (big.format, big.size) == ("WEBP", (960, 1200))
    assert Photo.objects.filter(sha=sha).exists()
    thumb = client.get(f"{URL}/photos/{sha}")
    assert (thumb.status_code, thumb["Content-Type"]) == (200, "image/webp")
    # Фото с сайта — путь, который проверка содержания принимает.
    draft = client.get(URL).json()["draft"]
    draft["products"][0]["photo"] = path
    assert post_json(client, f"{URL}/draft", {"draft": draft}).json()["problems"] == []


def test_not_a_picture_is_refused(client, make_user, site):
    login(client, make_user, Role.MARKETER)
    answer = client.post(f"{URL}/photos", {"file": io.BytesIO(b"%PDF-1.4 not a picture")})
    assert (answer.status_code, answer.json()) == (422, {"error": "photo_bad"})
    iphone = client.post(f"{URL}/photos", {"file": io.BytesIO(b"\0\0\0\x18ftypmif1\0\0")})
    assert (iphone.status_code, iphone.json()) == (422, {"error": "photo_heic"})
    # Пустой файл: раньше ответ говорил «Файл сообщения не найден на сервере» (T62).
    empty = client.post(f"{URL}/photos", {"file": io.BytesIO(b"")})
    assert (empty.status_code, empty.json()) == (422, {"error": "file_required"})
    assert site.calls == []


def test_photo_from_a_phone_is_made_smaller_by_the_system(client, make_user, site):
    """48 мегапикселей и больше 3 МБ: сотрудник не уменьшает фото сам (T62)."""
    login(client, make_user, Role.MARKETER)
    out = io.BytesIO()
    phone = Image.new("RGB", (8000, 6000), (200, 120, 40))
    exif = phone.getexif()
    exif[0x0112] = 6  # снято вертикально: поворот записан отдельно
    phone.save(out, "JPEG", exif=exif)
    data = out.getvalue() + b"\0" * 4_000_000
    answer = client.post(f"{URL}/photos", {"file": io.BytesIO(data)})
    assert answer.status_code == 200, answer.content
    puts = [call for call in site.calls if call["method"] == "PUT"]
    assert [Image.open(io.BytesIO(call["data"])).size for call in puts] == [(960, 1200), (480, 600)]
    assert all(len(call["data"]) < content.LIMITS["photo_bytes"] for call in puts)


@pytest.mark.parametrize(
    ("kind", "extra", "size", "code"),
    [("JPEG", {}, (8000, 7000), None), ("JPEG", {}, (8000, 7600), "photo_too_large"),
     ("JPEG", {}, (50000, 1000), "photo_too_large"),
     ("JPEG", {"progressive": True}, (8000, 5100), "photo_too_large"),
     ("JPEG", {"progressive": True}, (4000, 3000), None),
     ("PNG", {}, (8000, 5100), "photo_too_large"), ("WEBP", {}, (8000, 5100), "photo_too_large")],
)  # fmt: skip
def test_the_limit_looks_at_the_source_size(
    client, make_user, site, monkeypatch, kind, extra, size, code
):
    """JPG в несколько проходов декодер держит в памяти целиком: draft его не спасает."""
    login(client, make_user, Role.MARKETER)
    out = io.BytesIO()
    Image.new("RGB", size, (200, 120, 40)).save(out, kind, **extra)
    read = []
    real = service.ImageOps.exif_transpose
    monkeypatch.setattr(
        service.ImageOps, "exif_transpose", lambda image: read.append(image.size) or real(image)
    )
    answer = client.post(f"{URL}/photos", {"file": io.BytesIO(out.getvalue())})
    if code:
        assert (answer.status_code, answer.json(), read) == (422, {"error": code}, [])
        return
    assert answer.status_code == 200 and len(read) == 1
    assert read[0][0] < size[0]  # точки прочитаны уже уменьшенными


def jpeg(size=(64, 48), mode="RGB", **extra) -> bytes:
    out = io.BytesIO()
    Image.new(mode, size).save(out, "JPEG", **extra)
    return out.getvalue()


def by_colors(data: bytes) -> bytes:
    """Обычный JPG, где цвета идут отдельными проходами: метки progressive у него нет."""
    whole = bytes.fromhex("ffda000c03010002110311003f00")
    assert data.count(whole) == 1
    return data.replace(whole, bytes.fromhex("ffda0008010100003f00"))


def test_colors_in_separate_passes_have_the_common_limit(client, make_user, site):
    login(client, make_user, Role.MARKETER)
    data = by_colors(jpeg((8000, 5100)))
    assert not Image.open(io.BytesIO(data)).info.get("progressive")
    answer = client.post(f"{URL}/photos", {"file": io.BytesIO(data)})
    assert (answer.status_code, answer.json()) == (422, {"error": "photo_too_large"})


def test_one_pass_is_read_from_the_file_itself():
    assert service._one_pass(jpeg()) and service._one_pass(jpeg(mode="L"))
    assert service._one_pass(jpeg(exif=b"Exif\x00\x00" + b"\xff\xda" * 40, comment=b"\xff\xc2"))
    for bad in (
        jpeg(progressive=True),
        by_colors(jpeg()),
        jpeg()[:200],  # до точек не дошли
        # Метка без длины: за ней progressive, а чтение «с длиной» перепрыгнуло бы его.
        b"\xff\xd8\xff\xd0" + jpeg(progressive=True)[2:].ljust(0xFFDF, b"\0") + jpeg()[2:],
        b"\xff\xd8\xff\xd0\x00\x04\x00\x00" + jpeg()[2:],
        jpeg()[:2] + b"\x00" + jpeg()[2:],  # мусор между метками
        jpeg()[:2] + b"\xff\xfe\x00\x00" + jpeg()[2:],  # длина 0
        b"",
    ):
        assert not service._one_pass(bad)


def test_too_large_photo_says_so(client, make_user, site, monkeypatch):
    login(client, make_user, Role.MARKETER)
    send = lambda: client.post(f"{URL}/photos", {"file": io.BytesIO(png())}).json()  # noqa: E731
    with monkeypatch.context() as patch:
        patch.setattr(service, "MAX_PIXELS", 1200 * 900 - 1)
        assert send() == {"error": "photo_too_large"}
    with monkeypatch.context() as patch:
        patch.setattr(service, "MAX_PHOTO", len(png()) - 1)
        assert send() == {"error": "photo_too_large"}
    assert site.calls == []


class FakeAsk:
    def __init__(self, answer):
        self.answer = answer
        self.prompts = []

    def __call__(self, kind, system, user, *, max_tokens=0):
        self.prompts.append((kind, system, user))
        return self.answer


def test_agent_edit_stays_in_the_draft_until_publish(client, make_user, site, monkeypatch):
    """D-144: правка агента не видна на сайте до кнопки «Опубликовать»."""
    answer = {"say": "Поставил телефон и адрес.", "changes": [
        {"set": ["contacts", "phone"], "value": "+7 727 300 00 00"},
        {"set": ["contacts", "address"], "value": "Алматы, ул. Складская 1"},
        {"set": ["texts", "meta.title"], "value": "Сырьё для пекарен — AlmatyAgroExport"},
    ]}  # fmt: skip
    fake = FakeAsk("Готово:\n" + json.dumps(answer, ensure_ascii=False))
    monkeypatch.setattr(agent, "ask_text", fake)
    login(client, make_user, Role.MARKETER)
    out = post_json(client, f"{URL}/ask", {"text": "Телефон +7 727 300 00 00, склад на "
                                                    "Складской 1"}).json()  # fmt: skip
    assert out["ask"]["state"] == "applied"
    assert len(out["ask"]["changes"]) == 3
    assert out["state"]["draft"]["contacts"]["phone"] == "+7 727 300 00 00"
    assert out["state"]["draft_by_agent"] is True
    assert site.calls == []
    assert Version.objects.count() == 0
    kind, system, prompt = fake.prompts[0]
    assert kind == "site" and "Складской 1" in prompt
    # В запрос к модели не идёт ключ сайта.
    assert "site-key-0123456789abcdef" not in system + prompt


def test_agent_does_not_change_prices(client, make_user, site, monkeypatch):
    answer = {"say": "x", "changes": [
        {"set": ["products", "apple", "price"], "value": 1},
        {"add": "products", "value": {"id": "x", "price": 1}},
    ]}  # fmt: skip
    monkeypatch.setattr(agent, "ask_text", FakeAsk(json.dumps(answer)))
    login(client, make_user, Role.MARKETER)
    out = post_json(client, f"{URL}/ask", {"text": "Яблоко по 1 тенге"}).json()
    assert out["ask"]["state"] == "empty"
    assert out["state"]["draft"]["products"][0]["price"] == content.DEFAULTS["products"][0]["price"]


def test_agent_edit_with_a_bad_field_is_refused(client, make_user, site, monkeypatch):
    answer = {"say": "x", "changes": [{"set": ["contacts", "email"], "value": "нет"}]}
    monkeypatch.setattr(agent, "ask_text", FakeAsk(json.dumps(answer)))
    login(client, make_user, Role.MARKETER)
    out = post_json(client, f"{URL}/ask", {"text": "почта нет"}).json()
    assert out["ask"]["state"] == "refused"
    assert out["problems"] == [{"path": "contacts.email", "code": "bad_email"}]
    assert out["state"]["draft"]["contacts"]["email"] == ""
    assert Ask.objects.get().state == "refused"
    monkeypatch.setattr(agent, "ask_text", FakeAsk("не JSON"))
    assert post_json(client, f"{URL}/ask", {"text": "?"}).json()["ask"]["state"] == "empty"


def test_agent_without_a_model_key_says_so(client, make_user, site):
    login(client, make_user, Role.MARKETER)
    answer = post_json(client, f"{URL}/ask", {"text": "Поменяй телефон"})
    assert (answer.status_code, answer.json()) == (409, {"error": "ai_key_missing"})


LEAD = {"id": "2026-12-03T10:00:00.000Z-ab12cd34", "at": "2026-12-03T10:00:00.000Z",
        "name": "Айгерим", "phone": "+7 701 555 44 33", "company": "Пекарня Солнце",
        "comment": "Нужна доставка", "layout": "task",
        "items": [{"id": "apple", "name": "Начинка «Яблоко»", "qty": 3}]}  # fmt: skip


def test_lead_from_the_site_gives_a_client_a_deal_and_a_note(site):
    from apps.website import service

    site.leads = [LEAD]
    assert service.take_leads() == 1
    lead = Lead.objects.get()
    assert lead.client.name == "Пекарня Солнце"
    assert Deal.objects.get(client=lead.client).source == "site"
    note = Client.objects.get(pk=lead.client_id).note
    assert note.endswith("Товары: Начинка «Яблоко» × 3. Комментарий: Нужна доставка")
    assert site.calls[-1]["body"] == {"ids": [LEAD["id"]]}
    # Сайт не удалил заявку: повтор опроса не даёт копию.
    assert service.take_leads() == 0
    assert Lead.objects.count() == 1
    assert Deal.objects.count() == 1


def test_lead_names_the_pack_the_client_asked_for(site):
    """Сайт присылает тару и вес, а CRM их теряла: «Глазурь × 2» — 2 чего (круг 86)."""
    from apps.website import service

    goods = [{"id": "a", "name": "Глазурь", "qty": 2, "pack": "мешок", "kg": 25},
             {"id": "b", "name": "Крем", "qty": 1, "pack": "ведро", "kg": 0.5},
             {"id": "c", "name": "Соль", "qty": 4, "pack": "короб", "kg": "много"},
             {"id": "d", "name": "Мёд", "qty": 5, "kg": True}]  # fmt: skip
    site.leads = [{**LEAD, "items": goods}]
    assert service.take_leads() == 1
    lead = Lead.objects.get()
    assert [(row["pack"], row["kg"]) for row in lead.items] == [
        ("мешок", 25), ("ведро", 0.5), ("короб", None), ("", None)]  # fmt: skip
    note = Client.objects.get(pk=lead.client_id).note
    assert ("Товары: Глазурь × 2 (мешок 25 кг); Крем × 1 (ведро 0,5 кг); Соль × 4 (короб); "
            "Мёд × 5.") in note  # fmt: skip


def test_one_broken_lead_does_not_stop_the_others(site):
    """Время «30 февраля» роняло опрос: заявка первая в списке, и за ней не шёл никто (T62)."""
    from apps.website import service

    for number, at in enumerate(("2026-02-30T10:00:00Z", "2026-12-03T10:00:00", 5, None)):
        site.leads = [{**LEAD, "id": f"bad-{number}", "at": at}, {**LEAD, "id": f"ok-{number}"}]
        assert service.take_leads() == 2
        assert Lead.objects.get(key=f"bad-{number}").sent_at is None
        assert Lead.objects.get(key=f"ok-{number}").sent_at is not None


def test_marketer_takes_leads_now(client, make_user, site):
    site.leads = [LEAD]
    login(client, make_user, Role.MARKETER)
    answer = post_json(client, f"{URL}/leads/poll").json()
    assert answer["new"] == 1
    assert answer["leads"][0]["client"] == "Пекарня Солнце"
    assert client.get(f"{URL}/leads").json()[0]["phone"] == LEAD["phone"]
    assert answer["error"] == "" and answer["at"] is not None

    # Сайт молчит: ответ называет причину, а не «Новых заявок нет» (T62).
    def poll():
        got = post_json(client, f"{URL}/leads/poll").json()
        return got["new"], len(got["leads"]), got["at"], got["error"]

    site.fail = "site_unreachable"
    assert poll() == (0, 1, answer["at"], "site_unreachable")
    Site.objects.update(url="")
    assert poll()[-1] == "site_url_missing"
    Site.objects.update(url="https://aae.example.kz")
    vault.clear("site_key", actor=None)
    assert poll()[-1] == "site_key_missing"


def test_lead_with_a_bad_phone_goes_to_the_sales_like_any_other(site, make_user):
    """Клиент ошибся в номере: заявка лежала в «Сайте», которого отдел продаж не видит (T62)."""
    from apps.deals import service as deals
    from apps.website import service

    head = make_user(email="head@example.kz", role=Role.SALES_HEAD)
    blank = {"company": "", "name": "", "comment": "", "items": []}
    site.leads = [{**LEAD, "phone": "255-66-77"},
                  {**LEAD, "id": "no-name", "phone": "12", **blank}]  # fmt: skip
    assert service.take_leads() == 2
    first, second = Lead.objects.order_by("id")
    assert (first.problem, second.problem) == ("bad_phone", "bad_phone")
    assert (first.client.name, second.client.name) == ("Пекарня Солнце", "Заявка с сайта: 12")
    assert not first.client.contacts.exists()
    # Номер не потерян: его и слова клиента читает менеджер в карточке.
    assert "Номер с ошибкой: 255-66-77. Айгерим. Пекарня Солнце. Товары:" in first.client.note
    # Сделка без менеджера стоит на «Моём дне» РОП, как любая другая.
    free = {deal.pk for deal in deals.my_day(head)["free"]}
    assert {first.deal_id, second.deal_id} <= free
    # Тот же номер в новой заявке — тот же клиент: второй карточки нет.
    site.leads = [{**LEAD, "id": "good", "company": "Кафе"}, {**LEAD, "id": "again"}]
    service.take_leads()
    good, again = Lead.objects.get(key="good"), Lead.objects.get(key="again")
    assert "Номер с ошибкой" not in good.client.note
    assert again.client_id == good.client_id


def test_poll_waits_for_the_site_address_and_key(site):
    from apps.website import service

    Site.objects.filter(pk=1).update(url="")
    assert service.take_leads() == 0
    assert site.calls == []
    Site.objects.filter(pk=1).update(url="https://aae.example.kz")
    site.fail = "site_unreachable"
    assert service.take_leads() == 0
    assert Site.objects.get().leads_error == "site_unreachable"


def test_silent_site_becomes_a_trouble_after_half_an_hour(site, make_user, monkeypatch):
    """«Заявок нет» читалось как тихий день, а сайт их не отдавал (T62)."""
    from apps.website import service

    now = timezone.now()
    monkeypatch.setattr(timezone, "now", lambda: now)

    def trouble(read):
        Site.objects.update(leads_at=read)
        rows = service.troubles()
        assert rows in ([], [{"kind": "site_leads", "free": None, "at": read}])
        return len(rows)

    assert service.troubles() == []  # сайт только подключили: опроса ещё не было
    site.fail = "site_unreachable"
    service.take_leads()
    assert trouble(None) == 1  # первый же опрос получил отказ
    assert trouble(now - timedelta(minutes=29)) == 0
    assert trouble(now - timedelta(minutes=31)) == 1
    boss = make_user(email="boss@example.kz", role=Role.PLATFORM_OWNER)
    # Ключ перестал читаться: CRM сайт не опрашивает и отказа не пишет, а заявки не приходят.
    Site.objects.update(leads_error="")
    monkeypatch.setattr(service.vault, "get", lambda name: "")
    assert service.take_leads() == 0
    assert trouble(now - timedelta(minutes=31)) == 1
    assert service.state(boss)["leads_error"] == "site_key_missing"
    # Сайт отключили: адрес пустой, ждать заявок неоткуда.
    Site.objects.update(url="")
    assert trouble(now - timedelta(minutes=31)) == 0
    Site.objects.all().delete()
    assert service.troubles() == []


def test_worker_sends_the_key_only_in_the_header(db, monkeypatch):
    import urllib.request

    from apps.website.worker import call as real_call

    seen = {}

    class Answer:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, limit):
            return b'{"ok": true}'

    def fake_open(request, timeout):
        seen["url"] = request.full_url
        seen["auth"] = request.get_header("Authorization")
        seen["agent"] = request.get_header("User-agent")
        seen["body"] = request.data
        return Answer()

    monkeypatch.setattr(urllib.request, "urlopen", fake_open)
    with pytest.raises(worker.SiteError, match="site_key_missing"):
        real_call("https://aae.kz", "GET", "/api/crm/leads")
    vault.set_value("site_key", "site-key-0123456789abcdef", actor=None)
    assert real_call("https://aae.kz/", "POST", "/api/crm/publish", body={"a": 1}) == {"ok": True}
    assert seen["url"] == "https://aae.kz/api/crm/publish"
    assert seen["auth"] == "Bearer site-key-0123456789abcdef"
    # Cloudflare не пускает подпись Python-urllib: у CRM своя подпись.
    assert seen["agent"].startswith("AAE-CRM/")
    assert b"site-key" not in seen["body"]


def test_a_field_that_is_gone_is_not_a_change_of_the_site():
    """Сайт опубликован до обновления и хранит снятые поля: ждать публикации нечего (T62)."""
    now = content.defaults()
    before = content.defaults()
    before["products"][0]["mat"] = "paste"
    before["tasks"][0]["what"] = "торт"
    assert content.changed_parts(before, now) == []
    before["products"][0]["name"] = "Другое"
    assert content.changed_parts(before, now) == ["products"]
    fields = service._field_guide()
    assert "flow" in fields and "mat" not in fields.split() and " what," not in fields


def test_every_site_field_has_a_label_in_the_web_app():
    from .test_web_contract import keys_of

    assert keys_of("siteContacts") == {field["key"] for field in content.SCHEMA["contacts"]}
    assert keys_of("siteCompany") == {field["key"] for field in content.SCHEMA["company"]}
    assert keys_of("siteTexts") == set(content.TEXTS)
    assert keys_of("siteFlows") == set(content.SCHEMA["flows"])
    assert keys_of("siteScenes") == {key or "none" for key in content.SCHEMA["scenes"]}


def test_cloudflare_block_has_its_own_code(db, monkeypatch):
    import urllib.error
    import urllib.request

    from apps.website.worker import call as real_call

    def refuse(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 403, "Forbidden", {}, None)

    vault.set_value("site_key", "site-key-0123456789abcdef", actor=None)
    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    with pytest.raises(worker.SiteError, match="site_blocked"):
        real_call("https://aae.kz", "GET", "/api/crm/leads")
