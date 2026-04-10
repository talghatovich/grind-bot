"""
GRIND.system — Telegram-бот для персональной системы мотивации.
Зарабатывай очки за полезные действия, трать на хотелки.
"""

import os
import logging
from datetime import datetime, timedelta, timezone
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler,
    ConversationHandler, MessageHandler, filters, ContextTypes,
)
from supabase import create_client

# ─── Config ───────────────────────────────────────────────────────────────────

BOT_TOKEN = os.environ["BOT_TOKEN"]
SUPABASE_URL = os.environ["SUPABASE_URL"]
SUPABASE_KEY = os.environ["SUPABASE_KEY"]
OWNER_ID = int(os.environ.get("OWNER_ID", "0"))  # твой Telegram ID

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("grind")

db = create_client(SUPABASE_URL, SUPABASE_KEY)

# Timezone — Astana = UTC+5
TZ = timezone(timedelta(hours=5))

CATEGORY_EMOJI = {
    "career": "💼", "health": "💪", "learning": "📚",
    "discipline": "🔒", "misc_task": "⚡",
    "material": "🛒", "activity": "🎮", "experience": "✈️",
    "slack": "😴", "misc_reward": "🎁",
}

TASK_CATEGORIES = ["career", "health", "learning", "discipline", "misc_task"]
REWARD_CATEGORIES = ["material", "activity", "experience", "slack", "misc_reward"]

CAT_LABELS = {
    "career": "Карьера", "health": "Здоровье", "learning": "Обучение",
    "discipline": "Дисциплина", "misc_task": "Прочее",
    "material": "Покупка", "activity": "Активность", "experience": "Опыт",
    "slack": "Послабление", "misc_reward": "Прочее",
}

# ─── DB helpers ───────────────────────────────────────────────────────────────

def get_user(uid: int) -> dict:
    res = db.table("users").select("*").eq("tid", uid).execute()
    if res.data:
        return res.data[0]
    # auto-create
    user = {"tid": uid, "balance": 0}
    db.table("users").insert(user).execute()
    return user


def update_balance(uid: int, delta: int):
    user = get_user(uid)
    new_bal = user["balance"] + delta
    db.table("users").update({"balance": new_bal}).eq("tid", uid).execute()
    return new_bal


def add_item(uid: int, kind: str, name: str, points: int, category: str):
    db.table("items").insert({
        "tid": uid, "kind": kind, "name": name,
        "points": points, "category": category,
    }).execute()


def get_items(uid: int, kind: str) -> list:
    res = db.table("items").select("*").eq("tid", uid).eq("kind", kind).order("category").execute()
    return res.data or []


def delete_item(item_id: int):
    db.table("items").delete().eq("id", item_id).execute()


def add_log(uid: int, action: str, name: str, points: int, category: str):
    db.table("log").insert({
        "tid": uid, "action": action, "name": name,
        "points": points, "category": category,
        "ts": datetime.now(TZ).isoformat(),
    }).execute()


def get_today_log(uid: int) -> list:
    today_start = datetime.now(TZ).replace(hour=0, minute=0, second=0).isoformat()
    res = db.table("log").select("*").eq("tid", uid).gte("ts", today_start).order("ts", desc=True).execute()
    return res.data or []


def get_streak(uid: int) -> int:
    """Count consecutive days with at least one 'earn' entry."""
    res = db.table("log").select("ts").eq("tid", uid).eq("action", "earn").order("ts", desc=True).limit(200).execute()
    if not res.data:
        return 0
    dates = sorted(set(
        datetime.fromisoformat(r["ts"]).astimezone(TZ).date()
        for r in res.data
    ), reverse=True)
    today = datetime.now(TZ).date()
    streak = 0
    for i, d in enumerate(dates):
        expected = today - timedelta(days=i)
        if d == expected:
            streak += 1
        else:
            break
    return streak


def get_week_stats(uid: int) -> list:
    week_ago = (datetime.now(TZ) - timedelta(days=6)).replace(hour=0, minute=0, second=0).isoformat()
    res = db.table("log").select("*").eq("tid", uid).gte("ts", week_ago).execute()
    rows = res.data or []
    stats = {}
    for i in range(7):
        d = (datetime.now(TZ) - timedelta(days=6 - i)).date()
        stats[str(d)] = {"earned": 0, "spent": 0}
    for r in rows:
        d = str(datetime.fromisoformat(r["ts"]).astimezone(TZ).date())
        if d in stats:
            if r["action"] == "earn":
                stats[d]["earned"] += r["points"]
            else:
                stats[d]["spent"] += r["points"]
    return stats


# ─── Access check ─────────────────────────────────────────────────────────────

def owner_only(func):
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE):
        uid = update.effective_user.id
        if OWNER_ID and uid != OWNER_ID:
            await update.message.reply_text("⛔ Этот бот — персональный.")
            return
        return await func(update, context)
    return wrapper


def owner_only_cb(func):
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE):
        uid = update.effective_user.id
        if OWNER_ID and uid != OWNER_ID:
            await update.callback_query.answer("⛔ Нет доступа")
            return
        return await func(update, context)
    return wrapper


# ─── Handlers ─────────────────────────────────────────────────────────────────

@owner_only
async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    get_user(update.effective_user.id)
    await update.message.reply_text(
        "🔥 *GRIND\\.system* запущен\\!\n\n"
        "Зарабатывай очки за полезные действия,\n"
        "трать на свои хотелки\\.\n\n"
        "📌 Команды:\n"
        "/balance — баланс и статы\n"
        "/tasks — мои задания\n"
        "/rewards — мои награды\n"
        "/add\\_task — добавить задание\n"
        "/add\\_reward — добавить награду\n"
        "/done — выполнить задание\n"
        "/spend — потратить на награду\n"
        "/log — история за сегодня\n"
        "/week — статистика за неделю",
        parse_mode="MarkdownV2",
    )


@owner_only
async def cmd_balance(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    user = get_user(uid)
    streak = get_streak(uid)
    today = get_today_log(uid)
    earned = sum(r["points"] for r in today if r["action"] == "earn")
    spent = sum(r["points"] for r in today if r["action"] == "spend")

    fire = "🔥" * min(streak, 7) if streak else "💤"

    await update.message.reply_text(
        f"💰 *Баланс: {user['balance']} очков*\n\n"
        f"📈 Сегодня: +{earned} / −{spent}\n"
        f"{fire} Стрик: {streak} дн.\n",
        parse_mode="Markdown",
    )


@owner_only
async def cmd_tasks(update: Update, context: ContextTypes.DEFAULT_TYPE):
    items = get_items(update.effective_user.id, "task")
    if not items:
        await update.message.reply_text("Нет заданий. Добавь через /add\\_task", parse_mode="MarkdownV2")
        return
    lines = ["⚡ *Мои задания:*\n"]
    cur_cat = None
    for it in items:
        if it["category"] != cur_cat:
            cur_cat = it["category"]
            lines.append(f"\n{CATEGORY_EMOJI.get(cur_cat, '•')} _{CAT_LABELS.get(cur_cat, cur_cat)}_")
        lines.append(f"  `+{it['points']}` {it['name']}")
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


@owner_only
async def cmd_rewards(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    items = get_items(uid, "reward")
    bal = get_user(uid)["balance"]
    if not items:
        await update.message.reply_text("Нет наград. Добавь через /add\\_reward", parse_mode="MarkdownV2")
        return
    lines = ["🎯 *Мои награды:*\n"]
    cur_cat = None
    for it in items:
        if it["category"] != cur_cat:
            cur_cat = it["category"]
            lines.append(f"\n{CATEGORY_EMOJI.get(cur_cat, '•')} _{CAT_LABELS.get(cur_cat, cur_cat)}_")
        affordable = "✅" if bal >= it["points"] else "🔒"
        lines.append(f"  {affordable} `−{it['points']}` {it['name']}")
    lines.append(f"\n💰 Баланс: {bal}")
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


# ─── Add task / reward conversation ──────────────────────────────────────────

NAME, POINTS, CATEGORY = range(3)


async def add_start(update: Update, context: ContextTypes.DEFAULT_TYPE, kind: str):
    uid = update.effective_user.id
    if OWNER_ID and uid != OWNER_ID:
        await update.message.reply_text("⛔")
        return ConversationHandler.END
    context.user_data["add_kind"] = kind
    label = "задания" if kind == "task" else "награды"
    await update.message.reply_text(f"📝 Название {label}:")
    return NAME


@owner_only
async def cmd_add_task(update: Update, context: ContextTypes.DEFAULT_TYPE):
    return await add_start(update, context, "task")


@owner_only
async def cmd_add_reward(update: Update, context: ContextTypes.DEFAULT_TYPE):
    return await add_start(update, context, "reward")


async def recv_name(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["add_name"] = update.message.text.strip()
    await update.message.reply_text("🔢 Сколько очков?")
    return POINTS


async def recv_points(update: Update, context: ContextTypes.DEFAULT_TYPE):
    txt = update.message.text.strip()
    if not txt.isdigit() or int(txt) < 1:
        await update.message.reply_text("Введи число > 0")
        return POINTS
    context.user_data["add_points"] = int(txt)

    kind = context.user_data["add_kind"]
    cats = TASK_CATEGORIES if kind == "task" else REWARD_CATEGORIES
    buttons = [
        [InlineKeyboardButton(
            f"{CATEGORY_EMOJI[c]} {CAT_LABELS[c]}", callback_data=f"addcat:{c}"
        )]
        for c in cats
    ]
    await update.message.reply_text("📂 Категория:", reply_markup=InlineKeyboardMarkup(buttons))
    return CATEGORY


async def recv_category(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    cat = q.data.split(":")[1]
    uid = q.from_user.id
    kind = context.user_data["add_kind"]
    name = context.user_data["add_name"]
    pts = context.user_data["add_points"]

    add_item(uid, kind, name, pts, cat)

    emoji = CATEGORY_EMOJI.get(cat, "•")
    label = "Задание" if kind == "task" else "Награда"
    sign = "+" if kind == "task" else "−"
    await q.edit_message_text(
        f"✅ {label} добавлено!\n\n"
        f"{emoji} {name}\n"
        f"`{sign}{pts} очков`",
        parse_mode="Markdown",
    )
    return ConversationHandler.END


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Отменено.")
    return ConversationHandler.END


# ─── Done / Spend ────────────────────────────────────────────────────────────

@owner_only
async def cmd_done(update: Update, context: ContextTypes.DEFAULT_TYPE):
    items = get_items(update.effective_user.id, "task")
    if not items:
        await update.message.reply_text("Нет заданий. /add\\_task", parse_mode="MarkdownV2")
        return
    buttons = [
        [InlineKeyboardButton(
            f"{CATEGORY_EMOJI.get(it['category'], '•')} {it['name']} (+{it['points']})",
            callback_data=f"done:{it['id']}"
        )]
        for it in items
    ]
    await update.message.reply_text("⚡ Что выполнил?", reply_markup=InlineKeyboardMarkup(buttons))


@owner_only_cb
async def cb_done(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    item_id = int(q.data.split(":")[1])
    uid = q.from_user.id

    res = db.table("items").select("*").eq("id", item_id).execute()
    if not res.data:
        await q.edit_message_text("❌ Не найдено")
        return
    it = res.data[0]
    new_bal = update_balance(uid, it["points"])
    add_log(uid, "earn", it["name"], it["points"], it["category"])

    await q.edit_message_text(
        f"✅ *Выполнено!*\n\n"
        f"{CATEGORY_EMOJI.get(it['category'], '•')} {it['name']}\n"
        f"`+{it['points']}` очков\n\n"
        f"💰 Баланс: *{new_bal}*",
        parse_mode="Markdown",
    )


@owner_only
async def cmd_spend(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    bal = get_user(uid)["balance"]
    items = get_items(uid, "reward")
    if not items:
        await update.message.reply_text("Нет наград. /add\\_reward", parse_mode="MarkdownV2")
        return
    buttons = []
    for it in items:
        can = bal >= it["points"]
        label = f"{CATEGORY_EMOJI.get(it['category'], '•')} {it['name']} (−{it['points']})"
        if not can:
            label = f"🔒 {it['name']} (−{it['points']})"
        buttons.append([InlineKeyboardButton(label, callback_data=f"spend:{it['id']}")])
    await update.message.reply_text(
        f"🎯 На что потратить? (баланс: {bal})",
        reply_markup=InlineKeyboardMarkup(buttons),
    )


@owner_only_cb
async def cb_spend(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    item_id = int(q.data.split(":")[1])
    uid = q.from_user.id

    res = db.table("items").select("*").eq("id", item_id).execute()
    if not res.data:
        await q.edit_message_text("❌ Не найдено")
        return
    it = res.data[0]
    user = get_user(uid)

    if user["balance"] < it["points"]:
        await q.edit_message_text(
            f"🔒 Не хватает очков!\n\n"
            f"Нужно: {it['points']}, есть: {user['balance']}\n"
            f"Заработай ещё {it['points'] - user['balance']} → /done"
        )
        return

    new_bal = update_balance(uid, -it["points"])
    add_log(uid, "spend", it["name"], it["points"], it["category"])

    await q.edit_message_text(
        f"🎁 *Награда получена!*\n\n"
        f"{CATEGORY_EMOJI.get(it['category'], '•')} {it['name']}\n"
        f"`−{it['points']}` очков\n\n"
        f"💰 Баланс: *{new_bal}*\n\n"
        f"_Заслужил — наслаждайся без вины_ ✨",
        parse_mode="Markdown",
    )


# ─── Log & Stats ─────────────────────────────────────────────────────────────

@owner_only
async def cmd_log(update: Update, context: ContextTypes.DEFAULT_TYPE):
    entries = get_today_log(update.effective_user.id)
    if not entries:
        await update.message.reply_text("📋 Сегодня пока пусто. Давай /done!")
        return
    lines = ["📋 *Сегодня:*\n"]
    for e in entries:
        sign = "+" if e["action"] == "earn" else "−"
        time = datetime.fromisoformat(e["ts"]).astimezone(TZ).strftime("%H:%M")
        emoji = CATEGORY_EMOJI.get(e["category"], "•")
        lines.append(f"`{time}` {emoji} {sign}{e['points']} {e['name']}")
    earned = sum(e["points"] for e in entries if e["action"] == "earn")
    spent = sum(e["points"] for e in entries if e["action"] == "spend")
    lines.append(f"\n📈 Итого: +{earned} / −{spent}")
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


@owner_only
async def cmd_week(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    stats = get_week_stats(uid)
    streak = get_streak(uid)

    lines = ["📊 *Неделя:*\n"]
    days_ru = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"]
    max_e = max((s["earned"] for s in stats.values()), default=1) or 1

    for ds, s in stats.items():
        d = datetime.fromisoformat(ds + "T00:00:00")
        day_name = days_ru[d.weekday()]
        bar_len = int((s["earned"] / max_e) * 8)
        bar = "█" * bar_len + "░" * (8 - bar_len)
        today_mark = " ◀" if ds == datetime.now(TZ).strftime("%Y-%m-%d") else ""
        lines.append(f"`{day_name}` {bar} +{s['earned']}{today_mark}")

    total_earned = sum(s["earned"] for s in stats.values())
    total_spent = sum(s["spent"] for s in stats.values())
    lines.append(f"\n📈 За неделю: +{total_earned} / −{total_spent}")
    lines.append(f"🔥 Стрик: {streak} дн.")

    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


# ─── Delete items ─────────────────────────────────────────────────────────────

@owner_only
async def cmd_delete(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    tasks = get_items(uid, "task")
    rewards = get_items(uid, "reward")
    all_items = tasks + rewards
    if not all_items:
        await update.message.reply_text("Нечего удалять.")
        return
    buttons = []
    for it in all_items:
        emoji = CATEGORY_EMOJI.get(it["category"], "•")
        kind_label = "⚡" if it["kind"] == "task" else "🎯"
        buttons.append([InlineKeyboardButton(
            f"❌ {kind_label} {emoji} {it['name']} ({it['points']})",
            callback_data=f"del:{it['id']}"
        )])
    await update.message.reply_text("Что удалить?", reply_markup=InlineKeyboardMarkup(buttons))


@owner_only_cb
async def cb_delete(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    item_id = int(q.data.split(":")[1])
    delete_item(item_id)
    await q.edit_message_text("🗑 Удалено.")


# ─── Main ─────────────────────────────────────────────────────────────────────

def main():
    app = Application.builder().token(BOT_TOKEN).build()

    # Conversations
    add_task_conv = ConversationHandler(
        entry_points=[CommandHandler("add_task", cmd_add_task)],
        states={
            NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, recv_name)],
            POINTS: [MessageHandler(filters.TEXT & ~filters.COMMAND, recv_points)],
            CATEGORY: [CallbackQueryHandler(recv_category, pattern=r"^addcat:")],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
    )

    add_reward_conv = ConversationHandler(
        entry_points=[CommandHandler("add_reward", cmd_add_reward)],
        states={
            NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, recv_name)],
            POINTS: [MessageHandler(filters.TEXT & ~filters.COMMAND, recv_points)],
            CATEGORY: [CallbackQueryHandler(recv_category, pattern=r"^addcat:")],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
    )

    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("balance", cmd_balance))
    app.add_handler(CommandHandler("tasks", cmd_tasks))
    app.add_handler(CommandHandler("rewards", cmd_rewards))
    app.add_handler(CommandHandler("done", cmd_done))
    app.add_handler(CommandHandler("spend", cmd_spend))
    app.add_handler(CommandHandler("log", cmd_log))
    app.add_handler(CommandHandler("week", cmd_week))
    app.add_handler(CommandHandler("delete", cmd_delete))
    app.add_handler(add_task_conv)
    app.add_handler(add_reward_conv)
    app.add_handler(CallbackQueryHandler(cb_done, pattern=r"^done:"))
    app.add_handler(CallbackQueryHandler(cb_spend, pattern=r"^spend:"))
    app.add_handler(CallbackQueryHandler(cb_delete, pattern=r"^del:"))

    log.info("🔥 GRIND.system started")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
