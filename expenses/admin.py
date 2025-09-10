from django.contrib import admin
from django.db.models import Sum, Count, Max
from django.http import HttpResponse
import csv
from .models import TelegramUser, Category, Expense

# ---------- Inlines ----------
class ExpenseInline(admin.TabularInline):
    model = Expense
    extra = 0
    fields = ("spent_at", "amount", "currency", "category", "note")
    autocomplete_fields = ("category",)
    show_change_link = True


# ---------- Custom Filters ----------
class ThisMonthFilter(admin.SimpleListFilter):
    title = "Oy bo‘yicha (tez)"
    parameter_name = "this_month"

    def lookups(self, request, model_admin):
        return (("1", "Joriy oy"), ("prev", "O‘tgan oy"))

    def queryset(self, request, queryset):
        from django.utils import timezone
        today = timezone.localdate()
        if self.value() == "1":
            return queryset.filter(spent_at__year=today.year, spent_at__month=today.month)
        if self.value() == "prev":
            prev_month = today.replace(day=1) - timezone.timedelta(days=1)
            return queryset.filter(spent_at__year=prev_month.year, spent_at__month=prev_month.month)
        return queryset


# ---------- Actions ----------
def export_csv(modeladmin, request, queryset):
    """Tanlangan xarajatlarni CSV qilib yuklab berish."""
    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="expenses.csv"'
    writer = csv.writer(response)
    writer.writerow(["User", "ChatID", "Amount", "Currency", "Category", "Note", "Spent at", "Created at"])
    for e in queryset.select_related("user", "category"):
        writer.writerow([
            e.user.username or e.user.chat_id, e.user.chat_id, e.amount, e.currency,
            getattr(e.category, "name", ""), e.note, e.spent_at, e.created_at,
        ])
    return response
export_csv.short_description = "CSV eksport (tanlanganlar)"


# ---------- Admins ----------
@admin.register(TelegramUser)
class TelegramUserAdmin(admin.ModelAdmin):
    list_display = ("chat_id", "username", "full_name_col", "is_active",
                    "expenses_cnt", "expenses_total", "last_spent_at")
    search_fields = ("chat_id", "username", "first_name", "last_name", "phone")
    list_filter = ("is_active",)
    inlines = [ExpenseInline]

    @admin.display(description="To‘liq ism")
    def full_name_col(self, obj):
        return obj.full_name

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        return qs.annotate(
            _sum=Sum("expenses__amount"),
            _cnt=Count("expenses"),
            _last=Max("expenses__spent_at"),
        )

    @admin.display(description="Jami (so‘m)", ordering="_sum")
    def expenses_total(self, obj):
        return obj._sum or 0

    @admin.display(description="Soni", ordering="_cnt")
    def expenses_cnt(self, obj):
        return obj._cnt or 0

    @admin.display(description="Oxirgi sana", ordering="_last")
    def last_spent_at(self, obj):
        return obj._last


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "is_active", "items_cnt", "items_total")
    list_filter = ("is_active",)
    search_fields = ("name",)

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        return qs.annotate(_sum=Sum("expenses__amount"), _cnt=Count("expenses"))

    @admin.display(description="Soni", ordering="_cnt")
    def items_cnt(self, obj):
        return obj._cnt or 0

    @admin.display(description="Jami (so‘m)", ordering="_sum")
    def items_total(self, obj):
        return obj._sum or 0


@admin.register(Expense)
class ExpenseAdmin(admin.ModelAdmin):
    list_display = ("spent_at", "user", "amount", "currency", "category", "note", "created_at")
    list_filter = (
        ThisMonthFilter,
        ('user', admin.RelatedOnlyFieldListFilter),  # ← user bo‘yicha filter
        "currency", "category",
        ("spent_at", admin.DateFieldListFilter),
        ("created_at", admin.DateFieldListFilter),
    )
    search_fields = ("note", "user__username", "user__first_name", "user__last_name", "user__chat_id")
    # ...

    change_list_template = "admin/expenses/expense/change_list.html"

    def changelist_view(self, request, extra_context=None):
        qs = self.get_queryset(request)  # ← bu yerda allaqachon filterlar qo‘llanadi
        agg = qs.aggregate(total=Sum("amount"), cnt=Count("id"))
        # PK ni ham olamiz: 'user'
        per_user = (
            qs.values('user', 'user__username', 'user__chat_id')
              .annotate(total=Sum('amount'), cnt=Count('id'))
              .order_by('-total')
        )
        extra_context = extra_context or {}
        extra_context.update({
            "summary_total": agg,
            "summary_per_user": per_user,
        })
        return super().changelist_view(request, extra_context=extra_context)