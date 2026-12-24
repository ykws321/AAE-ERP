"""Клиент прислал не текст (T77): место на карте, заказ из каталога, ответ кнопкой, пачка фото."""

import pytest

from apps.channels import gateway, service
from apps.channels.models import Dialog, Message

from . import test_channels as base

hook, upsert, make_channel = base.hook, base.upsert, base.make_channel
gateway_settings, gw, staff = base.gateway_settings, base.gw, base.staff
POINT = {"degreesLatitude": 43.238293, "degreesLongitude": 76.945465}
LINK = "https://www.google.com/maps/search/?api=1&query=43.238293,76.945465"


def read(message, **fields):
    """Событие из сообщения WhatsApp. None — в ленту оно не идёт."""
    rows = gateway.parse(upsert("wa1", "K1", message=message, **fields))[1]
    return rows[0] if rows else None


def words(message):
    event = read(message)
    assert event["kind"] == "text" and "card" not in event
    return event["text"]


def test_a_place_on_the_map_comes_with_its_address_and_a_link():
    full = {**POINT, "name": "Кафе «Мёд»", "address": "ул. Абая, 5"}
    assert words({"locationMessage": full}) == f"Место на карте: Кафе «Мёд»\nул. Абая, 5\n{LINK}"
    assert words({"locationMessage": POINT}) == f"Место на карте\n{LINK}"
    live = {**POINT, "caption": "Еду к вам"}
    assert words({"liveLocationMessage": live}) == f"Место на карте: Еду к вам\n{LINK}"
    south = {"degreesLatitude": "-90", "degreesLongitude": 180}
    assert words({"locationMessage": south}).endswith("query=-90.000000,180.000000")


@pytest.mark.parametrize("point", [
    {},
    {"degreesLatitude": 43.2},
    {"degreesLatitude": "x", "degreesLongitude": 1},
    {"degreesLatitude": None, "degreesLongitude": 1},
    {"degreesLatitude": 91, "degreesLongitude": 1},
    {"degreesLatitude": 1, "degreesLongitude": -181},
    {"degreesLatitude": "nan", "degreesLongitude": 1},
])  # fmt: skip
def test_a_broken_place_is_not_a_wrong_place(point):
    event = read({"locationMessage": {**point, "name": "Склад"}})
    assert (event["kind"], event["text"]) == ("other", "")
    assert event["card"] == {"type": "locationMessage"}


def test_an_order_from_the_catalog_names_goods_and_sum():
    tail = "Список товаров откройте в телефоне."
    order = {"itemCount": 3, "totalAmount1000": 45_000_000, "totalCurrencyCode": "KZT",
             "message": "Хочу заказать"}  # fmt: skip
    text = f"Заказ из каталога WhatsApp: товаров: 3, сумма 45\u00a0000\u00a0₸. {tail}"
    assert words({"orderMessage": order}) == f"{text}\nХочу заказать"
    # Длинное число шлюз шлёт 2 половинами: 5 000 000 ₸ не помещается в 1.
    long = {**order, "totalAmount1000": {"low": 705032704, "high": 1, "unsigned": False}}
    assert "сумма 5\u00a0000\u00a0000\u00a0₸" in words({"orderMessage": long})
    signed = {**order, "totalAmount1000": {"low": -1294967296, "high": 0}}
    assert "сумма 3\u00a0000\u00a0000\u00a0₸" in words({"orderMessage": signed})
    assert words({"orderMessage": {"itemCount": 2}}) == (
        f"Заказ из каталога WhatsApp: товаров: 2. {tail}"
    )
    broken = {"totalAmount1000": {"low": 5}, "itemCount": float("inf")}
    assert words({"orderMessage": broken}) == f"Заказ из каталога WhatsApp. {tail}"


def test_a_product_from_the_catalog_names_itself():
    product = {"title": "Какао-порошок", "priceAmount1000": 3_100_500, "currencyCode": "KZT"}
    message = {"productMessage": {"product": product, "body": "Есть в наличии?"}}
    assert words(message) == (
        "Товар из каталога WhatsApp: Какао-порошок, 3\u00a0100,50\u00a0₸\nЕсть в наличии?"
    )
    bare = {"productMessage": {"product": {"title": "Какао"}}}
    assert words(bare) == "Товар из каталога WhatsApp: Какао"
    assert read({"productMessage": {"product": "x"}})["kind"] == "other"


@pytest.mark.parametrize(("message", "text"), [
    ({"buttonsResponseMessage": {"selectedDisplayText": "Да"}}, "Да"),
    ({"templateButtonReplyMessage": {"selectedDisplayText": "Позвоните"}}, "Позвоните"),
    ({"listResponseMessage": {"title": "Доставка", "description": "Завтра"}}, "Доставка\nЗавтра"),
    ({"interactiveResponseMessage": {"body": {"text": "Готово"}}}, "Готово"),
    ({"buttonsMessage": {"contentText": "Заказ принят?", "footerText": "Банк"}},
     "Заказ принят?\nБанк"),
    ({"listMessage": {"title": "Меню", "description": "Выберите"}}, "Меню\nВыберите"),
    ({"interactiveMessage": {"header": {"title": "Счёт"}, "body": {"text": "Оплатите"},
                             "footer": {"text": "Банк"}}}, "Счёт\nОплатите\nБанк"),
    # 1 текст лежит в 2 полях: повтора в ленте нет.
    ({"templateMessage": {"hydratedTemplate": {"hydratedContentText": "Код 1"},
                          "hydratedFourRowTemplate": {"hydratedContentText": "Код 1"}}}, "Код 1"),
    ({"templateMessage": {"hydratedFourRowTemplate": {"hydratedContentText": "Код 4"}}}, "Код 4"),
    ({"templateMessage": {"interactiveMessageTemplate": {"body": {"text": "Код 2"}}}}, "Код 2"),
    ({"highlyStructuredMessage": {"hydratedHsm": {"hydratedTemplate": {
        "hydratedTitleText": "Банк", "hydratedContentText": "Код 3"}}}}, "Банк\nКод 3"),
    ({"pollCreationMessageV3": {"name": "Когда?", "options": [
        {"optionName": "Утром"}, "x", {"optionName": "Днём"}]}}, "Опрос: Когда?\n• Утром\n• Днём"),
    ({"eventMessage": {"name": "Дегустация", "startTime": 1764576000,
                       "location": {"name": "Офис"}, "description": "Возьмите образцы",
                       "joinLink": "https://call.whatsapp.com/x"}},
     "Встреча: Дегустация\nНачало: 01.12.2025 13:00\nОфис\nВозьмите образцы\n"
     "https://call.whatsapp.com/x"),
    ({"eventMessage": {"name": "Созвон"}}, "Встреча: Созвон"),
    ({"groupInviteMessage": {"groupName": "Кондитеры", "caption": "Заходите"}},
     "Приглашение в группу «Кондитеры»\nЗаходите"),
])  # fmt: skip
def test_buttons_polls_and_letters_are_read_as_text(message, text):
    assert words(message) == text


@pytest.mark.parametrize("wrapper", [
    "botForwardedMessage", "botInvokeMessage", "commentMessage", "deviceSentMessage",
    "groupMentionedMessage", "questionMessage", "questionReplyMessage", "associatedChildMessage",
    "pollCreationMessageV4",
])  # fmt: skip
def test_the_real_message_is_inside_the_wrapper(wrapper):
    assert words({wrapper: {"message": {"conversation": "Цена?"}}}) == "Цена?"


def test_an_animated_sticker_has_no_broken_picture():
    moving = {"stickerMessage": {"mimetype": "application/was", "isLottie": True}}
    event = read({"lottieStickerMessage": {"message": moving}})
    assert (event["kind"], event["text"], event["media"]) == ("text", "Стикер", None)
    still = read({"stickerMessage": {"mimetype": "image/webp"}})
    assert still["kind"] == "image" and still["media"]["mime"] == "image/webp"
    assert still["text"] == "Стикер"  # в списке диалогов он назывался «Фото»


@pytest.mark.parametrize("kind", [
    "albumMessage", "encEventResponseMessage", "encReactionMessage",
    "fastRatchetKeySenderKeyDistributionMessage", "groupStatusMentionMessage",
    "limitSharingMessage", "messageHistoryBundle", "messageHistoryNotice", "pinInChatMessage",
    "statusMentionMessage", "stickerSyncRmrMessage",
])  # fmt: skip
def test_a_service_mark_is_not_a_message(kind):
    assert read({kind: {"expectedImageCount": 4}}) is None


@pytest.mark.parametrize("link", [5, 10, 12, 19, "HD_VIDEO_DUAL_UPLOAD", "HD_IMAGE_DUAL_UPLOAD",
                                  "MOTION_PHOTO", "HEVC_VIDEO_DUAL_UPLOAD"])  # fmt: skip
def test_the_second_file_of_a_photo_is_not_a_second_photo(link):
    photo = {"imageMessage": {"mimetype": "image/jpeg"}}
    info = {"messageContextInfo": {"messageAssociation": {"associationType": link}}}
    assert read({"associatedChildMessage": {"message": {**photo, **info}}}) is None
    assert read({**info, "associatedChildMessage": {"message": photo}}) is None
    # Фото из пачки связано с пачкой, но пришло само: оно в ленте.
    assert read({**photo, **info})["kind"] == "image"


def test_an_unknown_child_stays_in_the_feed():
    photo = {"imageMessage": {"mimetype": "image/jpeg"}}
    info = {"messageContextInfo": {"messageAssociation": {"associationType": 7}}}
    assert read({"associatedChildMessage": {"message": {**photo, **info}}})["kind"] == "image"
    odd = {"messageContextInfo": {"messageAssociation": "x"}}
    assert read({"associatedChildMessage": {"message": {**photo, **odd}}})["kind"] == "image"
    assert read({"associatedChildMessage": "x"})["kind"] == "other"
    assert read({"associatedChildMessage": {"message": "x"}})["kind"] == "other"


def test_an_unknown_kind_leaves_its_name(client, staff, gw):
    """Без имени вида 17 сообщений рабочей базы остались загадкой."""
    channel = make_channel(staff)
    hook(client, upsert(channel.code, "K1", message={"futureMessage": {"x": 1}}))
    row = Message.objects.get()
    assert (row.kind, row.text, row.card) == ("other", "", {"type": "futureMessage"})
    # Имя вида приходит снаружи: длинное не роняет запись.
    assert len(read({"x" * 500: {}})["card"]["type"]) == 60


def test_a_pack_of_photos_counts_as_its_photos(client, staff, gw):
    channel = make_channel(staff)
    hook(client, upsert(channel.code, "K1", message={"albumMessage": {"expectedImageCount": 2}}))
    assert not Message.objects.exists() and not Dialog.objects.exists()


@pytest.mark.parametrize("start", [10**30, float("inf"), "x", None, {"low": 1}, [1]])
def test_an_impossible_time_does_not_lose_the_meeting(start):
    assert words({"eventMessage": {"name": "Созвон", "startTime": start}}) == "Встреча: Созвон"


@pytest.mark.parametrize("message", [
    {"locationMessage": {"degreesLatitude": 10**400, "degreesLongitude": 1}},
    {"locationMessage": {"degreesLatitude": float("inf"), "degreesLongitude": 1}},
])  # fmt: skip
def test_an_impossible_number_is_not_a_place(message):
    assert read(message)["kind"] == "other"


def test_one_broken_row_does_not_lose_the_others(caplog):
    """История чатов идёт пачкой: 1 сообщение с чужим устройством роняло весь запрос (T77)."""
    good, bad = upsert("wa1", "K1")["data"], upsert("wa1", "K2")["data"]
    bad["key"] = "СЕКРЕТ"
    body = {"event": "messages.set", "instance": "wa1", "data": [bad, good], "progress": 40}
    code, events = gateway.parse(body)
    assert code == "wa1" and [event["type"] for event in events] == ["message", "history"]
    assert events[0]["remote_id"] == "K1" and events[0]["history"] is True
    assert "messages.set" in caplog.records[0].getMessage()
    assert "СЕКРЕТ" not in caplog.text


def test_an_edited_message_with_buttons_keeps_its_words():
    row = {"key": {"remoteJid": base.JID, "id": "K1"}, "type": "MESSAGE_EDIT",
           "editedMessage": {"imageMessage": {"caption": "Новая цена"}}}  # fmt: skip
    body = {"event": "messages.edited", "instance": "wa1", "data": row}
    assert gateway.parse(body)[1][0]["text"] == "Новая цена"
    row["editedMessage"] = {"conversation": "Да"}
    assert gateway.parse(body)[1][0]["text"] == "Да"


def test_instagram_message_without_words_is_not_an_empty_text():
    event = {"chat_id": "1", "from_me": False, "name": "a", "sent_at": 1.0, "remote_id": "m",
             "files": []}  # fmt: skip
    assert service._instagram_events({**event, "text": ""})[0]["kind"] == "other"
    assert service._instagram_events({**event, "text": "Да"})[0]["kind"] == "text"
