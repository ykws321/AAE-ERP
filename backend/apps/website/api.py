"""Раздел «Сайт» (W05): содержание сайта, предпросмотр, публикация, фото, агент, заявки."""

from django.http import HttpResponse
from ninja import Field, File, Router, Schema
from ninja.files import UploadedFile

from apps.accounts.permissions import require_action, require_section

from . import content, service

router = Router(tags=["site"])


class DraftIn(Schema):
    draft: dict


class PublishIn(Schema):
    note: str = Field("", max_length=200)


class AskIn(Schema):
    text: str = Field(..., max_length=service.ASK_MAX)


class SettingsIn(Schema):
    url: str = Field("", max_length=200)
    price_type_id: int | None = None


@router.get("", response=dict)
@require_section("site")
def get_state(request):
    """Черновик, ошибки полей, версии, состояние обмена с сайтом и поля формы."""
    return service.state(request.user)


@router.post("/draft", response=dict)
@require_section("site")
def save_draft(request, body: DraftIn):
    return service.save_draft(request.user, body.draft, request=request)


@router.post("/preview", response=dict)
@require_section("site")
def preview(request):
    """Ссылки предпросмотра обоих макетов. Главная страница сайта не меняется."""
    return service.preview(request.user, request=request)


@router.post("/publish", response=dict)
@require_section("site")
@require_action("site.publish")
def publish(request, body: PublishIn):
    return service.publish(request.user, body.note, request=request)


@router.post("/versions/{version_id}/restore", response=dict)
@require_section("site")
def restore(request, version_id: int):
    """Версия идёт в черновик. На сайт её снова выпускает «Опубликовать»."""
    return service.restore(request.user, version_id, request=request)


@router.post("/settings", response=dict)
@require_section("site")
@require_action("site.settings")
def save_settings(request, body: SettingsIn):
    return service.set_settings(request.user, body.dict(), request=request)


@router.get("/catalog", response=list[dict])
@require_section("site")
def catalog(request, q: str = ""):
    """Поиск товара 1С для связи с товаром сайта."""
    return service.catalog_search(q)


@router.post("/photos", response=dict)
@require_section("site")
def upload_photo(request, file: File[UploadedFile]):
    data = file.read(content.LIMITS["photo_bytes"] + 1)
    return service.upload_photo(request.user, data, request=request)


@router.get("/photos/{sha}")
@require_section("site")
def photo(request, sha: str):
    """Малая копия фото для экрана раздела."""
    answer = HttpResponse(service.thumb(sha), content_type="image/webp")
    answer["Cache-Control"] = "private, max-age=86400"
    return answer


@router.post("/ask", response=dict)
@require_section("site")
def ask(request, body: AskIn):
    """Команда агенту сайта. Агент меняет только черновик."""
    return service.ask(request.user, body.text, request=request)


@router.get("/asks", response=list[dict])
@require_section("site")
def asks(request):
    return service.asks()


@router.post("/leads/poll", response=dict)
@require_section("site")
def poll_leads(request):
    """Забрать заявки с сайта сейчас, не ждать опроса раз в 2 минуты."""
    new = service.take_leads()
    return {"new": new, "leads": service.leads()}


@router.get("/leads", response=list[dict])
@require_section("site")
def leads(request):
    """Последние заявки с сайта и карточки клиентов, которые они дали."""
    return service.leads()
