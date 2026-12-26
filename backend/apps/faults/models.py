from django.conf import settings
from django.db import models


class ScreenFault(models.Model):
    """1 строка = 1 вид сбоя: место и причина. Повтор растит счётчик (T92)."""

    # Раздел и представление («clients/list») или окно («order»). Пусто — экран не назвал место.
    place = models.CharField("место", max_length=61, blank=True)
    cause = models.CharField("причина", max_length=300, blank=True)
    build = models.CharField("версия экрана", max_length=120, blank=True)
    times = models.PositiveIntegerField("сколько раз", default=1)
    first_at = models.DateTimeField("первый раз")
    last_at = models.DateTimeField("последний раз", db_index=True)
    last_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="у кого последний раз",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )

    class Meta:
        verbose_name = "сбой экрана"
        verbose_name_plural = "сбои экрана"
        ordering = ["-last_at", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["place", "cause"], name="faults_one_row_per_fault")
        ]

    def __str__(self) -> str:
        return f"{self.place}: {self.cause[:60]} ×{self.times}"
