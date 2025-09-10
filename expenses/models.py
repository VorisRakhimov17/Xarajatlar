from __future__ import annotations
from decimal import Decimal
from django.db import models
from django.core.validators import MinValueValidator
from django.utils import timezone

class TelegramUser(models.Model):
    chat_id = models.BigIntegerField(unique=True, db_index=True)
    username = models.CharField(max_length=150, blank=True)
    first_name = models.CharField(max_length=150, blank=True)
    last_name = models.CharField(max_length=150, blank=True)
    phone = models.CharField(max_length=32, blank=True)
    is_active = models.BooleanField(default=True)
    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Telegram foydalanuvchi"
        verbose_name_plural = "Telegram foydalanuvchilar"
        ordering = ["-joined_at"]

    def __str__(self):
        name = (self.username or f"{self.first_name} {self.last_name}".strip())
        return name or str(self.chat_id)

    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}".strip() or self.username or str(self.chat_id)


class Category(models.Model):
    name = models.CharField(max_length=64, unique=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        verbose_name = "Kategoriya"
        verbose_name_plural = "Kategoriyalar"
        ordering = ["name"]

    def __str__(self):
        return self.name


class ExpenseQuerySet(models.QuerySet):
    def between(self, date_from=None, date_to=None):
        qs = self
        if date_from:
            qs = qs.filter(spent_at__gte=date_from)
        if date_to:
            qs = qs.filter(spent_at__lte=date_to)
        return qs

    def for_user(self, chat_id: int):
        return self.filter(user__chat_id=chat_id)

    def totals_by_user(self):
        return (self.values("user__username", "user__chat_id")
                    .annotate(total=models.Sum("amount"), cnt=models.Count("id"))
                    .order_by("-total"))

    def totals_by_category(self):
        return (self.values("category__name")
                    .annotate(total=models.Sum("amount"), cnt=models.Count("id"))
                    .order_by("-total"))


class Expense(models.Model):
    CURRENCIES = (
        ("UZS", "so‘m"),
        ("USD", "USD"),
    )

    user = models.ForeignKey(TelegramUser, on_delete=models.CASCADE, related_name="expenses")
    category = models.ForeignKey(Category, on_delete=models.SET_NULL, null=True, blank=True, related_name="expenses")
    amount = models.DecimalField(
        max_digits=12, decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))]
    )
    currency = models.CharField(max_length=8, choices=CURRENCIES, default="UZS")
    note = models.CharField(max_length=255, blank=True)
    spent_at = models.DateField(default=timezone.localdate)
    created_at = models.DateTimeField(auto_now_add=True)

    objects = ExpenseQuerySet.as_manager()

    class Meta:
        verbose_name = "Xarajat"
        verbose_name_plural = "Xarajatlar"
        ordering = ["-spent_at", "-created_at"]
        indexes = [
            models.Index(fields=["spent_at"]),
            models.Index(fields=["user", "spent_at"]),
        ]

    def __str__(self):
        cat = self.category.name if self.category else "—"
        return f"{self.user} — {self.amount} {self.currency} [{cat}] ({self.spent_at})"
