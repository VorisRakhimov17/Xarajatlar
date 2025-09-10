# expenses/bot.py
from __future__ import annotations
from decimal import Decimal, ROUND_HALF_UP
from datetime import timedelta, date
from typing import List, Tuple

from django.conf import settings
from django.utils import timezone
from django.db.models import Sum, Count
from asgiref.sync import sync_to_async

from telegram import Update, InlineKeyboardMarkup, InlineKeyboardButton
from telegram.ext import (
    Application, CommandHandler, MessageHandler, CallbackQueryHandler,
    ContextTypes, filters
)

from .models import TelegramUser, Category, Expense

# ========= Helpers (dates & keyboards) =========
def _today_local() -> date:
    return timezone.localdate()

def _fmt(d: date) -> str:
    return d.strftime("%d.%m.%Y")

def _iso(d: date) -> str:
    return d.isoformat()

def fmt_cur(amount: Decimal | float | int, unit: str = "so'm") -> str:
    """
    10000    -> '10 000 so'm'
    10000.5  -> '10 000.50 so'm'
    10000.00 -> '10 000 so'm'
    """
    s = f"{Decimal(amount):,.2f}".replace(",", " ")
    if s.endswith(".00"):
        s = s[:-3]
    return f"{s} {unit}"

def main_menu_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("1) Xarajat qo‘shish", callback_data="menu:add")],
        [InlineKeyboardButton("2) Xarajatlarim",   callback_data="menu:my")],
        [InlineKeyboardButton("3) Profil",         callback_data="menu:profile")],
        [InlineKeyboardButton("📊 Hisobotlar", callback_data="menu:reports")],
    ])

def reports_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📅 Bugun", callback_data="rep:today")],
        [InlineKeyboardButton("📆 Hafta", callback_data="rep:week")],
        [InlineKeyboardButton("🗓️ Oy",   callback_data="rep:month")],
        [InlineKeyboardButton("🏠 Menu",  callback_data="menu:home")],
    ])

def date_choice_kb() -> InlineKeyboardMarkup:
    today = _today_local()
    tomorrow = today + timedelta(days=1)
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(f"1.1) Bugun ({_fmt(today)})",    callback_data=f"date:{_iso(today)}")],
        [InlineKeyboardButton(f"1.2) Ertaga ({_fmt(tomorrow)})", callback_data=f"date:{_iso(tomorrow)}")],
        [InlineKeyboardButton("🏠 Menu", callback_data="menu:home")],
    ])

def categories_kb(cats: List[Category]) -> InlineKeyboardMarkup:
    rows, row = [], []
    for i, c in enumerate(cats, start=1):
        row.append(InlineKeyboardButton(c.name, callback_data=f"cat:{c.id}"))
        if i % 2 == 0:
            rows.append(row); row = []
    if row: rows.append(row)
    rows.append([InlineKeyboardButton("🏠 Menu", callback_data="menu:home")])
    return InlineKeyboardMarkup(rows)

def my_nav_kb(d: date) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("⬅️ Oldingi kun", callback_data=f"nav:prev:{_iso(d)}"),
            InlineKeyboardButton("➡️ Keyingi kun", callback_data=f"nav:next:{_iso(d)}"),
        ],
        [InlineKeyboardButton(f"📅 Bugun ({_fmt(_today_local())})", callback_data=f"my:{_iso(_today_local())}")],
        [InlineKeyboardButton("🏠 Menu", callback_data="menu:home")],
    ])

# ========= SYNC ORM wrappers =========
def _ensure_user_sync(chat_id: int, username: str|None, first_name: str|None, last_name: str|None) -> TelegramUser:
    obj, _ = TelegramUser.objects.get_or_create(
        chat_id=chat_id,
        defaults={"username": username or "", "first_name": first_name or "", "last_name": last_name or ""}
    )
    changed = False
    if username is not None and obj.username != (username or ""): obj.username = username or ""; changed = True
    if first_name is not None and obj.first_name != (first_name or ""): obj.first_name = first_name or ""; changed = True
    if last_name is not None and obj.last_name != (last_name or ""): obj.last_name = last_name or ""; changed = True
    if changed: obj.save(update_fields=["username", "first_name", "last_name"])
    return obj

def _get_active_categories_sync() -> List[Category]:
    qs = Category.objects.filter(is_active=True).order_by("name")
    if not qs.exists():
        for n in ["Yegulik","Transport","Kommunal","Kiyim","Ko‘ngilochar","Uydagi xarajatlar","Boshqa"]:
            Category.objects.get_or_create(name=n, defaults={"is_active": True})
        qs = Category.objects.filter(is_active=True).order_by("name")
    return list(qs)

def _create_expense_sync(chat_id: int, category_id: int, amount: Decimal, spent_at: date) -> Expense:
    user = TelegramUser.objects.get(chat_id=chat_id)
    cat  = Category.objects.filter(id=category_id).first()
    return Expense.objects.create(user=user, category=cat, amount=amount, spent_at=spent_at)

def _list_by_date_sync(chat_id: int, d: date) -> Tuple[List[Expense], Decimal]:
    items = list(Expense.objects.select_related("category")
                 .filter(user__chat_id=chat_id, spent_at=d).order_by("-created_at"))
    agg = sum((x.amount for x in items), Decimal(0))
    return items, agg

def _profile_sync(chat_id: int) -> TelegramUser:
    return TelegramUser.objects.get(chat_id=chat_id)

# ========= Handlers =========
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user
    await sync_to_async(_ensure_user_sync, thread_sensitive=True)(u.id, u.username, u.first_name, u.last_name)
    if update.message:
        await update.message.reply_text("Asosiy menyu:", reply_markup=main_menu_kb())
    else:
        await update.callback_query.message.reply_text("Asosiy menyu:", reply_markup=main_menu_kb())

async def on_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    code = q.data.split(":", 1)[1]
    if code == "add":
        await q.edit_message_text("1) Xarajat qo‘shish → Sana tanlang:", reply_markup=date_choice_kb())
    elif code == "my":
        await show_my_for_date(q, context, _today_local(), edit=True)
    elif code == "profile":
        await show_profile(q, context)
    elif code == "home":
        await q.edit_message_text("Asosiy menyu:", reply_markup=main_menu_kb())
    elif code == "reports":
        await q.edit_message_text("📊 Hisobotlar:", reply_markup=reports_kb())

async def on_date(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    _, iso = q.data.split(":", 1)
    spent_at = date.fromisoformat(iso)
    context.user_data["spent_at"] = spent_at
    cats = await sync_to_async(_get_active_categories_sync, thread_sensitive=True)()
    await q.edit_message_text(f"Sana: {_fmt(spent_at)}\nEndi xarajat turini tanlang:", reply_markup=categories_kb(cats))

async def on_category(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    _, cid = q.data.split(":", 1)
    context.user_data["category_id"] = int(cid)
    context.user_data["await_amount"] = True
    await q.edit_message_text("Endi summani kiriting (masalan: 12000 yoki 12000.50). Bekor qilish: /cancel")

async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    # faqat summa kutilayotgan bo‘lsa ishlaymiz
    if not context.user_data.get("await_amount"):
        return  # boshqa textlar e’tibordan chetda qoladi (xohlasangiz menuga qaytarish xabarini yozishingiz mumkin)

    text = update.message.text
    try:
        amount = Decimal(text.replace(",", "."))
        if amount <= 0: raise ValueError
    except Exception:
        await update.message.reply_text("Summani to‘g‘ri kiriting. Masalan: 15000 yoki 15000.50")
        return

    spent_at: date = context.user_data.get("spent_at") or _today_local()
    category_id: int = context.user_data.get("category_id")
    chat_id = update.effective_user.id

    u = update.effective_user
    await sync_to_async(_ensure_user_sync, thread_sensitive=True)(chat_id, u.username, u.first_name, u.last_name)
    await sync_to_async(_create_expense_sync, thread_sensitive=True)(chat_id, category_id, amount, spent_at)

    context.user_data.clear()
    await update.message.reply_text(
        f"✅ Saqlandi: {fmt_cur(amount)} ({_fmt(spent_at)}).",
        reply_markup=main_menu_kb()
    )

async def on_my(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    _, iso = q.data.split(":", 1)
    d = date.fromisoformat(iso)
    await show_my_for_date(q, context, d, edit=True)

async def on_nav(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    _, direction, iso = q.data.split(":", 2)
    cur = date.fromisoformat(iso)
    d = cur - timedelta(days=1) if direction == "prev" else cur + timedelta(days=1)
    await show_my_for_date(q, context, d, edit=True)


def _fmt_money(amount: Decimal, currency: str = "UZS") -> str:
    """UZS uchun ming ajratkich bilan va kasrsiz, boshqa valyutalarda 2 kasr bilan."""
    amt = (amount or Decimal(0))
    if currency == "UZS":
        q = amt.quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        return f"{q:,.0f}".replace(",", " ") + " so‘m"  # 10 000 so‘m
    q = amt.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return f"{q:,.2f}".replace(",", " ") + f" {currency}"  # masalan: 1 234.50 USD

async def show_my_for_date(q_or_update, context: ContextTypes.DEFAULT_TYPE, d: date, edit: bool = False):
    chat_id = (q_or_update.from_user.id if hasattr(q_or_update, "from_user") else q_or_update.effective_user.id)
    items, total = await sync_to_async(_list_by_date_sync, thread_sensitive=True)(chat_id, d)

    if items:
        lines = [f"📅 Sana: {_fmt(d)}", ""]
        for e in items[:20]:
            cat = e.category.name if e.category else "—"
            cur = getattr(e, "currency", "UZS")
            lines.append(f"• {_fmt_money(e.amount, cur)} — {cat}")
        # Jami uchun valyuta (agar hammasi UZS bo‘lsa UZS deb olamiz)
        total_cur = getattr(items[0], "currency", "UZS")
        lines += ["", f"Jami (kun): {_fmt_money(total, total_cur)}"]
        text = "\n".join(lines)
    else:
        text = f"📅 Sana: {_fmt(d)}\nBu kunga yozuv topilmadi.\n\nJami (kun): {_fmt_money(Decimal(0), 'UZS')}"

    kb = my_nav_kb(d)
    if edit and hasattr(q_or_update, "edit_message_text"):
        await q_or_update.edit_message_text(text, reply_markup=kb)
    else:
        await q_or_update.message.reply_text(text, reply_markup=kb)
async def show_profile(q, context: ContextTypes.DEFAULT_TYPE):
    u = q.from_user
    user = await sync_to_async(_profile_sync, thread_sensitive=True)(u.id)
    text = (
        "👤 Profil\n"
        f"Username: @{user.username or '-'}\n"
        f"F.I.O: {user.first_name or ''} {user.last_name or ''}\n"
        f"Telefon: {user.phone or '-'}"
    )
    await q.edit_message_text(text, reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🏠 Menu", callback_data="menu:home")]]))

async def _show_report_cb(q, period: str):
    today = _today_local()
    if period == "today":
        dfrom = dto = today
        title = f"📅 Bugun ({_fmt(today)})"
    elif period == "week":
        dfrom, dto = today - timedelta(days=6), today
        title = f"📆 Haftalik ({_fmt(dfrom)} — {_fmt(dto)})"
    else:
        dfrom, dto = today.replace(day=1), today
        title = f"🗓️ Oylik ({_fmt(dfrom)} — {_fmt(dto)})"

    total, cats = await sync_to_async(_sum_and_cats_sync, thread_sensitive=True)(q.from_user.id, dfrom, dto)
    lines = [f"{title}: {total} so‘m", ""]
    for c in cats:
        name = c["category__name"] or "—"
        lines.append(f"• {name}: {c['total']} ({c['cnt']} ta)")
    await q.edit_message_text("\n".join(lines), reply_markup=reports_kb())

async def rep_today(update, context):  await _show_report_cb(update.callback_query, "today")
async def rep_week(update, context):   await _show_report_cb(update.callback_query, "week")
async def rep_month(update, context):  await _show_report_cb(update.callback_query, "month")

async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    await update.message.reply_text("Bekor qilindi.", reply_markup=main_menu_kb())

async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE):
    try:
        if isinstance(update, Update) and update.effective_message:
            await update.effective_message.reply_text("Xatolik yuz berdi. Keyinroq urinib ko‘ring.")
    except Exception:
        pass

def _sum_and_cats_sync(chat_id: int, date_from, date_to):
    qs = (Expense.objects.select_related("category")
          .filter(user__chat_id=chat_id, spent_at__gte=date_from, spent_at__lte=date_to))
    agg = qs.aggregate(total=Sum("amount"))
    by_cat = (qs.values("category__name")
                .annotate(total=Sum("amount"), cnt=Count("id"))
                .order_by("-total"))
    return (agg["total"] or Decimal(0)), list(by_cat)


async def cmd_today(update, context):
    d = _today_local()
    total, cats = await sync_to_async(_sum_and_cats_sync, thread_sensitive=True)(update.effective_user.id, d, d)
    lines = [f"📅 Bugun ({_fmt(d)}): {total} so‘m", ""]
    for c in cats:
        name = c["category__name"] or "—"
        lines.append(f"• {name}: {c['total']} ({c['cnt']} ta)")
    await update.message.reply_text("\n".join(lines), reply_markup=main_menu_kb())

async def cmd_week(update, context):
    today = _today_local()
    dfrom = today - timedelta(days=6)  # 7 kun, bugun ham kiradi
    total, cats = await sync_to_async(_sum_and_cats_sync, thread_sensitive=True)(update.effective_user.id, dfrom, today)
    lines = [f"📅 Haftalik ({_fmt(dfrom)} — {_fmt(today)}): {total} so‘m", ""]
    for c in cats:
        name = c["category__name"] or "—"
        lines.append(f"• {name}: {c['total']} ({c['cnt']} ta)")
    await update.message.reply_text("\n".join(lines), reply_markup=main_menu_kb())

async def cmd_month(update, context):
    today = _today_local()
    dfrom = today.replace(day=1)
    total, cats = await sync_to_async(_sum_and_cats_sync, thread_sensitive=True)(update.effective_user.id, dfrom, today)
    lines = [f"📅 Oylik ({_fmt(dfrom)} — {_fmt(today)}): {total} so‘m", ""]
    for c in cats:
        name = c["category__name"] or "—"
        lines.append(f"• {name}: {c['total']} ({c['cnt']} ta)")
    await update.message.reply_text("\n".join(lines), reply_markup=main_menu_kb())


# ---- App ----
def build_app() -> Application:
    app = Application.builder().token(settings.TELEGRAM_BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("cancel", cancel))

    app.add_handler(CallbackQueryHandler(on_menu, pattern=r"^menu:"))
    app.add_handler(CallbackQueryHandler(on_date, pattern=r"^date:"))
    app.add_handler(CallbackQueryHandler(on_category, pattern=r"^cat:"))
    app.add_handler(CallbackQueryHandler(on_my, pattern=r"^my:"))
    app.add_handler(CallbackQueryHandler(on_nav, pattern=r"^nav:"))
    app.add_handler(CallbackQueryHandler(rep_today, pattern=r"^rep:today$"))
    app.add_handler(CallbackQueryHandler(rep_week, pattern=r"^rep:week$"))
    app.add_handler(CallbackQueryHandler(rep_month, pattern=r"^rep:month$"))

    # Summani kiritish uchun umumiy TEXT handler
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))

    app.add_error_handler(error_handler)
    return app

def run():
    app = build_app()
    app.run_polling(allowed_updates=["message", "callback_query"])
