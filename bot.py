"""
GRIND.system v2 — Button-driven, minimal cognitive load.
"""

import os
import logging
from datetime import datetime, timedelta, timezone
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler,
    MessageHandler, filters, ContextTypes,
)
from supabase import create_client

BOT_TOKEN = os.environ["BOT_TOKEN"]
SUPABASE_URL = os.environ["SUPABASE_URL"]
SUPABASE_KEY = os.environ["SUPABASE_KEY"]
OWNER_ID = int(os.environ.get("OWNER_ID", "0"))

logging.basicConfig(level=logging.INFO)
db = create_client(SUPABASE_URL, SUPABASE_KEY)
TZ = timezone(timedelta(hours=5))

EMOJI = {
    "career": "💼", "health": "💪", "learning": "📚",
    "discipline": "🔒", "misc_task": "⚡",
    "material": "🛒", "activity": "🎮", "experience": "✈️",
    "slack": "😴", "misc_reward": "🎁",
}
LABELS = {
    "career": "Карьера", "health": "Здоровье", "learning": "Обучение",
    "discipline": "Дисциплина", "misc_task": "Прочее",
    "material": "Покупка", "activity": "Активность", "experience": "Опыт",
    "slack": "Послабление", "misc_reward": "Прочее",
}
TASK_CATS = ["career", "health", "learning", "discipline", "misc_task"]
REWARD_CATS = ["material", "activity", "experience", "slack", "misc_reward"]

def today_str():
    return datetime.now(TZ).strftime("%Y-%m-%d")

# ─── DB ───

def get_user(uid):
    res = db.table("users").select("*").eq("tid", uid).execute()
    if res.data:
        return res.data[0]
    user = {"tid": uid, "balance": 0}
    db.table("users").insert(user).execute()
    return user

def update_balance(uid, delta):
    user = get_user(uid)
    nb = user["balance"] + delta
    db.table("users").update({"balance": nb}).eq("tid", uid).execute()
    return nb

def add_item(uid, kind, name, points, category):
    db.table("items").insert({"tid": uid, "kind": kind, "name": name, "points": points, "category": category}).execute()

def get_items(uid, kind):
    return (db.table("items").select("*").eq("tid", uid).eq("kind", kind).order("category").execute()).data or []

def delete_item(item_id):
    db.table("items").delete().eq("id", item_id).execute()

def add_log(uid, action, name, points, category):
    db.table("log").insert({"tid": uid, "action": action, "name": name, "points": points, "category": category, "ts": datetime.now(TZ).isoformat()}).execute()

def get_today_log(uid):
    ts = datetime.now(TZ).replace(hour=0, minute=0, second=0).isoformat()
    return (db.table("log").select("*").eq("tid", uid).gte("ts", ts).order("ts", desc=True).execute()).data or []

def get_streak(uid):
    res = db.table("log").select("ts").eq("tid", uid).eq("action", "earn").order("ts", desc=True).limit(200).execute()
    if not res.data: return 0
    dates = sorted(set(datetime.fromisoformat(r["ts"]).astimezone(TZ).date() for r in res.data), reverse=True)
    today = datetime.now(TZ).date()
    streak = 0
    for i, d in enumerate(dates):
        if d == today - timedelta(days=i): streak += 1
        else: break
    return streak

def get_week_stats(uid):
    wa = (datetime.now(TZ) - timedelta(days=6)).replace(hour=0, minute=0, second=0).isoformat()
    rows = (db.table("log").select("*").eq("tid", uid).gte("ts", wa).execute()).data or []
    stats = {}
    for i in range(7):
        d = (datetime.now(TZ) - timedelta(days=6 - i)).date()
        stats[str(d)] = {"earned": 0, "spent": 0}
    for r in rows:
        d = str(datetime.fromisoformat(r["ts"]).astimezone(TZ).date())
        if d in stats:
            stats[d]["earned" if r["action"] == "earn" else "spent"] += r["points"]
    return stats

def check_owner(uid):
    return not OWNER_ID or uid == OWNER_ID

# ─── UI ───

def home_kb():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("⚡ Выполнил", callback_data="m:done"),
         InlineKeyboardButton("🎁 Награда", callback_data="m:spend")],
        [InlineKeyboardButton("📊 Неделя", callback_data="m:stats"),
         InlineKeyboardButton("📋 Сегодня", callback_data="m:log")],
        [InlineKeyboardButton("⚙️ Настройки", callback_data="m:set")],
    ])

def back(to="m:home"):
    return [InlineKeyboardButton("← Назад", callback_data=to)]

def home_text(uid, extra=None):
    u = get_user(uid)
    s = get_streak(uid)
    tl = get_today_log(uid)
    e = sum(r["points"] for r in tl if r["action"] == "earn")
    sp = sum(r["points"] for r in tl if r["action"] == "spend")
    fire = "🔥" * min(s, 5) if s else ""
    st = f"{fire} {s} дн." if s else "—"
    base = f"💰 *{u['balance']}* очков\nСегодня  `+{e}` `−{sp}`  ·  {st}"
    return f"{extra}\n\n{base}" if extra else base

# ─── Handlers ───

async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if not check_owner(uid): return
    get_user(uid)
    await update.message.reply_text(
        home_text(uid, "🔥 *GRIND.system*"),
        reply_markup=home_kb(), parse_mode="Markdown")

async def on_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    uid = q.from_user.id
    if not check_owner(uid):
        await q.answer("⛔"); return
    await q.answer()
    d = q.data

    if d == "m:home":
        await q.edit_message_text(home_text(uid), reply_markup=home_kb(), parse_mode="Markdown")

    # ── DONE ──
    elif d == "m:done":
        items = get_items(uid, "task")
        if not items:
            await q.edit_message_text("Нет заданий — добавь в ⚙️",
                reply_markup=InlineKeyboardMarkup([back()]))
            return
        kb = [[InlineKeyboardButton(f"{EMOJI.get(i['category'],'•')} {i['name']}  +{i['points']}", callback_data=f"do:{i['id']}")] for i in items]
        kb.append(back())
        await q.edit_message_text("⚡ *Что выполнил?*", reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown")

    elif d.startswith("do:"):
        it = (db.table("items").select("*").eq("id", int(d[3:])).execute()).data
        if not it: await q.edit_message_text("❌"); return
        it = it[0]
        update_balance(uid, it["points"])
        add_log(uid, "earn", it["name"], it["points"], it["category"])
        await q.edit_message_text(
            home_text(uid, f"✅ *{it['name']}*  `+{it['points']}`"),
            reply_markup=home_kb(), parse_mode="Markdown")

    # ── SPEND ──
    elif d == "m:spend":
        bal = get_user(uid)["balance"]
        items = get_items(uid, "reward")
        if not items:
            await q.edit_message_text("Нет наград — добавь в ⚙️",
                reply_markup=InlineKeyboardMarkup([back()]))
            return
        kb = []
        for i in items:
            ok = bal >= i["points"]
            lbl = f"{EMOJI.get(i['category'],'•')} {i['name']}  −{i['points']}" if ok else f"🔒 {i['name']}  −{i['points']}"
            kb.append([InlineKeyboardButton(lbl, callback_data=f"sp:{i['id']}")])
        kb.append(back())
        await q.edit_message_text(f"🎁 *Награда?*  Баланс: `{bal}`",
            reply_markup=InlineKeyboardMarkup(kb), parse_mode="Markdown")

    elif d.startswith("sp:"):
        it = (db.table("items").select("*").eq("id", int(d[3:])).execute()).data
        if not it: return
        it = it[0]
        if get_user(uid)["balance"] < it["points"]:
            need = it["points"] - get_user(uid)["balance"]
            await q.edit_message_text(
                home_text(uid, f"🔒 Не хватает *{need}* очков"),
                reply_markup=home_kb(), parse_mode="Markdown")
            return
        await q.edit_message_text(
            f"🎁 *{it['name']}*\n`−{it['points']}` очков\n\n_Честно заработал?_",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("✅ Забираю", callback_data=f"sy:{it['id']}"),
                 InlineKeyboardButton("← Нет", callback_data="m:spend")]
            ]), parse_mode="Markdown")

    elif d.startswith("sy:"):
        it = (db.table("items").select("*").eq("id", int(d[3:])).execute()).data
        if not it: return
        it = it[0]
        if get_user(uid)["balance"] < it["points"]:
            await q.edit_message_text("🔒 Не хватает очков", reply_markup=InlineKeyboardMarkup([back()]))
            return
        update_balance(uid, -it["points"])
        add_log(uid, "spend", it["name"], it["points"], it["category"])
        await q.edit_message_text(
            home_text(uid, f"🎁 *{it['name']}*\n_Наслаждайся_ ✨"),
            reply_markup=home_kb(), parse_mode="Markdown")

    # ── STATS ──
    elif d == "m:stats":
        stats = get_week_stats(uid)
        streak = get_streak(uid)
        dn = ["пн","вт","ср","чт","пт","сб","вс"]
        mx = max((s["earned"] for s in stats.values()), default=1) or 1
        lines = []
        for ds, s in stats.items():
            dt = datetime.fromisoformat(ds+"T00:00:00")
            bl = int((s["earned"]/mx)*8)
            bar = "█"*bl + "░"*(8-bl)
            mark = " ◀" if ds == today_str() else ""
            lines.append(f"`{dn[dt.weekday()]}` {bar} +{s['earned']}{mark}")
        te = sum(s["earned"] for s in stats.values())
        ts_ = sum(s["spent"] for s in stats.values())
        fire = "🔥"*min(streak,5) if streak else ""
        await q.edit_message_text(
            f"📊 *Неделя*\n\n" + "\n".join(lines) +
            f"\n\n`+{te}` / `−{ts_}`  ·  {fire} {streak} дн.",
            reply_markup=InlineKeyboardMarkup([back()]), parse_mode="Markdown")

    # ── LOG ──
    elif d == "m:log":
        entries = get_today_log(uid)
        if not entries:
            await q.edit_message_text("📋 Сегодня пусто",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("⚡ Выполнил", callback_data="m:done")], back()
                ]))
            return
        lines = []
        for e in entries:
            sign = "+" if e["action"]=="earn" else "−"
            t = datetime.fromisoformat(e["ts"]).astimezone(TZ).strftime("%H:%M")
            lines.append(f"`{t}` {EMOJI.get(e['category'],'•')} {sign}{e['points']} {e['name']}")
        er = sum(e["points"] for e in entries if e["action"]=="earn")
        sp = sum(e["points"] for e in entries if e["action"]=="spend")
        await q.edit_message_text(
            "📋 *Сегодня*\n\n" + "\n".join(lines) + f"\n\nИтого: `+{er}` `−{sp}`",
            reply_markup=InlineKeyboardMarkup([back()]), parse_mode="Markdown")

    # ── SETTINGS ──
    elif d == "m:set":
        await q.edit_message_text("⚙️ *Настройки*", reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("➕ Задание", callback_data="s:at"),
             InlineKeyboardButton("➕ Награда", callback_data="s:ar")],
            [InlineKeyboardButton("📝 Задания", callback_data="s:lt"),
             InlineKeyboardButton("🎯 Награды", callback_data="s:lr")],
            [InlineKeyboardButton("🗑 Удалить", callback_data="s:del")],
            back(),
        ]), parse_mode="Markdown")

    elif d in ("s:at", "s:ar"):
        kind = "task" if d == "s:at" else "reward"
        ctx.user_data["add_kind"] = kind
        cats = TASK_CATS if kind == "task" else REWARD_CATS
        kb = [[InlineKeyboardButton(f"{EMOJI[c]} {LABELS[c]}", callback_data=f"ac:{c}")] for c in cats]
        kb.append(back("m:set"))
        await q.edit_message_text("📂 Выбери категорию:", reply_markup=InlineKeyboardMarkup(kb))

    elif d.startswith("ac:"):
        ctx.user_data["add_cat"] = d[3:]
        ctx.user_data["add_step"] = "name"
        e = EMOJI.get(d[3:],"")
        await q.edit_message_text(f"{e} Напиши название:")

    elif d == "s:lt":
        items = get_items(uid, "task")
        if not items: text = "Пусто"
        else:
            lines, cur = [], None
            for i in items:
                if i["category"] != cur:
                    cur = i["category"]
                    lines.append(f"\n{EMOJI.get(cur,'•')} _{LABELS.get(cur,'')}_")
                lines.append(f"  `+{i['points']}` {i['name']}")
            text = "⚡ *Задания*\n" + "\n".join(lines)
        await q.edit_message_text(text, reply_markup=InlineKeyboardMarkup([back("m:set")]), parse_mode="Markdown")

    elif d == "s:lr":
        items = get_items(uid, "reward")
        bal = get_user(uid)["balance"]
        if not items: text = "Пусто"
        else:
            lines, cur = [], None
            for i in items:
                if i["category"] != cur:
                    cur = i["category"]
                    lines.append(f"\n{EMOJI.get(cur,'•')} _{LABELS.get(cur,'')}_")
                m = "✅" if bal >= i["points"] else "🔒"
                lines.append(f"  {m} `−{i['points']}` {i['name']}")
            text = f"🎯 *Награды*\n" + "\n".join(lines) + f"\n\n💰 {bal}"
        await q.edit_message_text(text, reply_markup=InlineKeyboardMarkup([back("m:set")]), parse_mode="Markdown")

    elif d == "s:del":
        all_i = get_items(uid, "task") + get_items(uid, "reward")
        if not all_i:
            await q.edit_message_text("Нечего удалять", reply_markup=InlineKeyboardMarkup([back("m:set")]))
            return
        kb = [[InlineKeyboardButton(
            f"❌ {'⚡' if i['kind']=='task' else '🎯'} {i['name']} ({i['points']})",
            callback_data=f"dl:{i['id']}")] for i in all_i]
        kb.append(back("m:set"))
        await q.edit_message_text("🗑 Удалить:", reply_markup=InlineKeyboardMarkup(kb))

    elif d.startswith("dl:"):
        delete_item(int(d[3:]))
        await q.edit_message_text("🗑 Удалено", reply_markup=InlineKeyboardMarkup([back("m:set")]))

async def on_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if not check_owner(uid): return
    step = ctx.user_data.get("add_step")

    if step == "name":
        ctx.user_data["add_name"] = update.message.text.strip()
        ctx.user_data["add_step"] = "points"
        await update.message.reply_text("🔢 Сколько очков?")

    elif step == "points":
        t = update.message.text.strip()
        if not t.isdigit() or int(t) < 1:
            await update.message.reply_text("Число > 0"); return
        kind = ctx.user_data.get("add_kind","task")
        name = ctx.user_data.get("add_name","?")
        cat = ctx.user_data.get("add_cat","misc_task")
        add_item(uid, kind, name, int(t), cat)
        ctx.user_data["add_step"] = None
        sign = "+" if kind=="task" else "−"
        lbl = "Задание" if kind=="task" else "Награда"
        await update.message.reply_text(
            home_text(uid, f"✅ {lbl}: *{name}* `{sign}{t}`"),
            reply_markup=home_kb(), parse_mode="Markdown")
    else:
        await update.message.reply_text(
            home_text(uid), reply_markup=home_kb(), parse_mode="Markdown")

def main():
    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CallbackQueryHandler(on_callback))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    logging.info("🔥 GRIND.system v2")
    app.run_polling(drop_pending_updates=True)

if __name__ == "__main__":
    main()
