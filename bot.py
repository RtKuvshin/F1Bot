# bot.py
from aiogram import Bot, Dispatcher
from aiogram.filters import Command
from aiogram.types import (
    Message,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    CallbackQuery,
)
import asyncio
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.date import DateTrigger
from datetime import datetime, timedelta, timezone
import requests
import json
import os
import traceback

from config import BOT_TOKEN, ADMIN_CHAT_ID
bot = Bot(token=BOT_TOKEN)


# ---------------- Config / defaults ----------------
SUB_FILE = "subscriptions.json"
DEFAULT_PREFS = {
    "all": True,
    "practice": True,
    "qualifying": True,
    "sprint": True,
    "race": True,
    "utc_offset": 0,
    "lang": "en",
}

MESSAGES = {
    "en": {
        "bot_online": "🏁 F1 Bot online 🏎️\nUse /help to see commands. By default you receive all notifications.",
        "help": (
            "📌 Commands:\n"
            "/next - show next F1 weekend and sessions 🏁\n"
            "/schedule - show full upcoming season schedule 📅\n"
            "/standings - show driver standings 🏆\n"
            "/constructors - show constructor standings 🏁\n"
            "/notify - set notification preferences 🔔\n"
            "/utc - set your UTC offset 🌍\n"
            "/lang - choose language 🗣️\n"
            "/help - this message 🤖"
        ),
        "select_lang": "Choose your language:",
        "lang_set": "Language set ✅",
        "utc_prompt": "Adjust your UTC offset (buttons):",
        "notify_prompt": "Select notifications you want:",
        "no_sessions": "No upcoming sessions found. 📭",
        "no_schedule": "No schedule available. 📭",
        "no_driver_standings": "No driver standings yet. 📭",
        "no_constructor_standings": "No constructor standings yet. 📭",
        "notify_toggle_on": "enabled ✅",
        "notify_toggle_off": "disabled ❌",
    },
    "ru": {
        "bot_online": "🏁 Бот F1 онлайн 🏎️\nИспользуйте /help для списка команд. По умолчанию вы получаете все уведомления.",
        "help": (
            "📌 Команды:\n"
            "/next - показать следующий уикенд F1 и сессии 🏁\n"
            "/schedule - показать календарь сезона 📅\n"
            "/standings - показать таблицу пилотов 🏆\n"
            "/constructors - показать таблицу команд 🏁\n"
            "/notify - настроить уведомления 🔔\n"
            "/utc - установить UTC сдвиг 🌍\n"
            "/lang - выбрать язык 🗣️\n"
            "/help - это сообщение 🤖"
        ),
        "select_lang": "Выберите язык:",
        "lang_set": "Язык установлен ✅",
        "utc_prompt": "Настройте ваш UTC сдвиг (кнопки):",
        "notify_prompt": "Выберите уведомления, которые хотите получать:",
        "no_sessions": "Нет предстоящих сессий. 📭",
        "no_schedule": "Календарь недоступен. 📭",
        "no_driver_standings": "Турнирная таблица пилотов недоступна. 📭",
        "no_constructor_standings": "Турнирная таблица команд недоступна. 📭",
        "notify_toggle_on": "включено ✅",
        "notify_toggle_off": "выключено ❌",
    },
}

# ---------------- Bot + scheduler ----------------
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()
scheduler = AsyncIOScheduler()


# ---------------- Subscriptions storage ----------------
def load_subs():
    if not os.path.exists(SUB_FILE):
        return {}
    try:
        with open(SUB_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_subs(subs: dict):
    with open(SUB_FILE, "w", encoding="utf-8") as f:
        json.dump(subs, f, indent=2, ensure_ascii=False)


def ensure_chat(chat_id):
    subs = load_subs()
    if str(chat_id) not in subs:
        subs[str(chat_id)] = DEFAULT_PREFS.copy()
        save_subs(subs)
    return subs


def set_pref(chat_id, key, value):
    subs = load_subs()
    subs.setdefault(str(chat_id), DEFAULT_PREFS.copy())
    subs[str(chat_id)][key] = value
    save_subs(subs)


def get_prefs(chat_id):
    subs = load_subs()
    return subs.get(str(chat_id), DEFAULT_PREFS.copy())


# ---------------- Helpers ----------------
def session_type_from_name(name: str):
    n = (name or "").lower()
    if "practice" in n or "free practice" in n or "fp" in n:
        return "practice"
    if "qualifying" in n and "sprint" not in n:
        return "qualifying"
    if "sprint" in n:
        return "sprint"
    if "race" in n:
        return "race"
    return "practice"


# ---------------- Data sources ----------------
# Primary: f1api.dev (no key). Fallback: Ergast/OpenF1 as needed.

def fetch_calendar_from_f1api():
    """Return list of races from f1api.dev; each item has 'raceName', 'date', 'time', 'round'"""
    url = "https://f1api.dev/api/current/races"
    try:
        r = requests.get(url, timeout=8)
        r.raise_for_status()
        data = r.json().get("data", [])
        return data
    except Exception:
        return []


def fetch_f1_sessions():
    """Build session list from f1api.dev race calendar. Each session has meeting_name, meeting_id, session_name, date_start (ISO UTC)."""
    races = fetch_calendar_from_f1api()
    if not races:
        # fallback: try OpenF1 sessions endpoint
        try:
            r = requests.get("https://api.openf1.org/v1/sessions", timeout=8)
            r.raise_for_status()
            data = r.json()
            # normalize like earlier code
            now = datetime.now(timezone.utc)
            upcoming = []
            for s in data:
                start_str = s.get("date_start")
                if not start_str:
                    continue
                try:
                    start_dt = datetime.fromisoformat(start_str.replace("Z", "+00:00"))
                except Exception:
                    continue
                if start_dt > now:
                    upcoming.append({
                        "meeting_name": s.get("meeting_name") or s.get("race_name") or "Unknown",
                        "meeting_id": s.get("meeting_id"),
                        "session_name": s.get("session_name") or s.get("name") or "",
                        "date_start": start_dt.isoformat(),
                    })
            upcoming.sort(key=lambda x: x["date_start"])
            return upcoming
        except Exception:
            return []

    now = datetime.now(timezone.utc)
    sessions = []
    for race in races:
        # f1api provides 'date' and 'time' fields - time might be missing
        date_str = race.get("date")  # YYYY-MM-DD
        time_str = race.get("time") or race.get("timeLocal") or "15:00:00Z"
        if not date_str:
            continue
        # parse race datetime (race start)
        try:
            # ensure ISO format with timezone
            iso_time = f"{date_str}T{time_str}"
            # replace trailing Z with +00:00 if necessary
            iso_time = iso_time.replace("Z", "+00:00")
            race_dt = datetime.fromisoformat(iso_time)
        except Exception:
            # fallback: treat date at 15:00 UTC
            try:
                race_dt = datetime.fromisoformat(f"{date_str}T15:00:00+00:00")
            except Exception:
                continue

        # Typical weekend session distribution (approx):
        # FP1: race_dt - 2 days at 14:00
        # FP2: race_dt - 2 days at 17:00
        # FP3: race_dt - 1 day at 14:00
        # Qualifying: race_dt - 1 day at 17:00
        # Race: race_dt (time provided)
        try:
            round_id = race.get("round") or race.get("roundNumber") or None
            meeting_name = race.get("raceName") or race.get("race_name") or "Unknown GP"
            base_date = race_dt
            fp1 = (base_date - timedelta(days=2)).replace(hour=14, minute=0, second=0, microsecond=0)
            fp2 = (base_date - timedelta(days=2)).replace(hour=17, minute=0, second=0, microsecond=0)
            fp3 = (base_date - timedelta(days=1)).replace(hour=14, minute=0, second=0, microsecond=0)
            qual = (base_date - timedelta(days=1)).replace(hour=17, minute=0, second=0, microsecond=0)
            race_sess = base_date
            sess_list = [
                ("Practice 1", fp1),
                ("Practice 2", fp2),
                ("Practice 3", fp3),
                ("Qualifying", qual),
                ("Race", race_sess),
            ]
            for name, dt in sess_list:
                if dt > now:
                    sessions.append({
                        "meeting_name": meeting_name,
                        "meeting_id": round_id,
                        "session_name": name,
                        "date_start": dt.astimezone(timezone.utc).isoformat(),
                    })
        except Exception:
            continue

    sessions.sort(key=lambda x: x["date_start"])
    return sessions


# ---------------- Scheduling alerts ----------------
async def send_f1_alert_for_session(session):
    try:
        stype = session_type_from_name(session.get("session_name", ""))
        meeting = session.get("meeting_name", "Unknown")
        session_name = session.get("session_name", "Session")
        start_dt = datetime.fromisoformat(session["date_start"])
        subs = load_subs()
        for chat_id, prefs in subs.items():
            offset = prefs.get("utc_offset", 0)
            local_time = start_dt + timedelta(hours=offset)
            lang = prefs.get("lang", "en")
            text = f"⏰ {session_name} — {meeting}\nStarts at {local_time.strftime('%Y-%m-%d %H:%M')} UTC{offset:+d} (5 min left)"
            allowed = prefs.get("all", True) or prefs.get(stype, False)
            if allowed:
                try:
                    await bot.send_message(chat_id=int(chat_id), text=text)
                except Exception:
                    # ignore chat send errors
                    pass
    except Exception:
        print("Error in send_f1_alert_for_session:")
        traceback.print_exc()


def schedule_f1_alerts():
    # remove previous jobs
    for job in scheduler.get_jobs():
        job.remove()
    sessions = fetch_f1_sessions()
    now = datetime.now(timezone.utc)
    for s in sessions:
        try:
            session_time = datetime.fromisoformat(s["date_start"])
        except Exception:
            continue
        alert_time = session_time - timedelta(minutes=5)
        if alert_time > now:
            trigger = DateTrigger(run_date=alert_time)
            scheduler.add_job(send_f1_alert_for_session, trigger, args=[s])
    if not scheduler.running:
        scheduler.start()


# ---------------- Keyboards (aiogram v3 syntax) ----------------
def get_notify_keyboard(chat_id):
    prefs = get_prefs(chat_id)
    buttons = []
    for typ in ["all", "practice", "qualifying", "sprint", "race"]:
        val = prefs.get(typ, True)
        text = f"{typ.capitalize()}: {'✅' if val else '❌'}"
        buttons.append([InlineKeyboardButton(text=text, callback_data=f"notify_toggle:{typ}")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_utc_keyboard(chat_id):
    prefs = get_prefs(chat_id)
    offset = prefs.get("utc_offset", 0)
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="-1h", callback_data="utc_dec"),
        InlineKeyboardButton(text=f"UTC{offset:+d}", callback_data="utc_none"),
        InlineKeyboardButton(text="+1h", callback_data="utc_inc"),
    ]])


def get_lang_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="English 🇬🇧", callback_data="lang_en"),
        InlineKeyboardButton(text="Русский 🇷🇺", callback_data="lang_ru"),
    ]])


def get_next_weekend_keyboard(index, total):
    buttons = []
    row = []
    if index > 0:
        row.append(InlineKeyboardButton(text="⬅️ Prev", callback_data=f"next_weekend:{index-1}"))
    if index < total - 1:
        row.append(InlineKeyboardButton(text="Next ➡️", callback_data=f"next_weekend:{index+1}"))
    if row:
        buttons.append(row)
    return InlineKeyboardMarkup(inline_keyboard=buttons)


# ---------------- Commands ----------------
@dp.message(Command("start"))
async def cmd_start(msg: Message):
    ensure_chat(msg.chat.id)
    lang = get_prefs(msg.chat.id).get("lang", "en")
    await msg.answer(MESSAGES[lang]["bot_online"])


@dp.message(Command("help"))
async def cmd_help(msg: Message):
    lang = get_prefs(msg.chat.id).get("lang", "en")
    await msg.answer(MESSAGES[lang]["help"])


@dp.message(Command("lang"))
async def cmd_lang(msg: Message):
    ensure_chat(msg.chat.id)
    lang = get_prefs(msg.chat.id).get("lang", "en")
    await msg.answer(MESSAGES[lang]["select_lang"], reply_markup=get_lang_keyboard())


@dp.callback_query(lambda c: c.data and c.data.startswith("lang_"))
async def lang_cb(query: CallbackQuery):
    chat_id = query.message.chat.id
    new_lang = query.data.split("_")[1]
    if new_lang not in ("en", "ru"):
        await query.answer("Unknown language")
        return
    set_pref(chat_id, "lang", new_lang)
    # localized confirmation
    await query.message.edit_text(MESSAGES[new_lang]["lang_set"])
    await query.answer()


@dp.message(Command("utc"))
async def cmd_utc(msg: Message):
    ensure_chat(msg.chat.id)
    lang = get_prefs(msg.chat.id).get("lang", "en")
    await msg.answer(MESSAGES[lang]["utc_prompt"], reply_markup=get_utc_keyboard(msg.chat.id))


@dp.callback_query(lambda c: c.data in ["utc_inc", "utc_dec"])
async def utc_offset_cb(query: CallbackQuery):
    chat_id = query.message.chat.id
    offset = get_prefs(chat_id).get("utc_offset", 0)
    offset += 1 if query.data == "utc_inc" else -1
    set_pref(chat_id, "utc_offset", offset)
    await query.message.edit_reply_markup(reply_markup=get_utc_keyboard(chat_id))
    await query.answer(f"UTC offset set to {offset:+d}h")


@dp.message(Command("notify"))
async def cmd_notify(msg: Message):
    ensure_chat(msg.chat.id)
    lang = get_prefs(msg.chat.id).get("lang", "en")
    await msg.answer(MESSAGES[lang]["notify_prompt"], reply_markup=get_notify_keyboard(msg.chat.id))


@dp.callback_query(lambda c: c.data and c.data.startswith("notify_toggle:"))
async def toggle_notify_cb(query: CallbackQuery):
    chat_id = query.message.chat.id
    typ = query.data.split(":")[1]
    current = get_prefs(chat_id).get(typ, True)
    set_pref(chat_id, typ, not current)
    lang = get_prefs(chat_id).get("lang", "en")
    await query.message.edit_reply_markup(reply_markup=get_notify_keyboard(chat_id))
    state = MESSAGES[lang]["notify_toggle_on"] if not current else MESSAGES[lang]["notify_toggle_off"]
    await query.answer(f"{typ.capitalize()} {state}")


@dp.message(Command("next"))
async def cmd_next(msg: Message):
    sessions = fetch_f1_sessions()
    lang = get_prefs(msg.chat.id).get("lang", "en")
    if not sessions:
        await msg.answer(MESSAGES[lang]["no_sessions"])
        return
    meetings = group_by_meeting(sessions)
    index = 0
    prefs = get_prefs(msg.chat.id)
    offset = prefs.get("utc_offset", 0)
    next_meeting = meetings[index]
    lines = [f"🏎️ Next weekend: {next_meeting['meeting_name']}"]
    for s in next_meeting["sessions"]:
        dt = datetime.fromisoformat(s["date_start"]) + timedelta(hours=offset)
        lines.append(f"- {s['session_name']} — {dt.strftime('%Y-%m-%d %H:%M')} UTC{offset:+d}")
    await msg.answer("\n".join(lines), reply_markup=get_next_weekend_keyboard(index, len(meetings)))


@dp.callback_query(lambda c: c.data and c.data.startswith("next_weekend:"))
async def next_weekend_cb(query: CallbackQuery):
    index = int(query.data.split(":")[1])
    sessions = fetch_f1_sessions()
    meetings = group_by_meeting(sessions)
    if index < 0 or index >= len(meetings):
        await query.answer("No data")
        return
    prefs = get_prefs(query.message.chat.id)
    offset = prefs.get("utc_offset", 0)
    lang = prefs.get("lang", "en")
    next_meeting = meetings[index]
    lines = [f"🏎️ Weekend: {next_meeting['meeting_name']}"]
    for s in next_meeting["sessions"]:
        dt = datetime.fromisoformat(s["date_start"]) + timedelta(hours=offset)
        lines.append(f"- {s['session_name']} — {dt.strftime('%Y-%m-%d %H:%M')} UTC{offset:+d}")
    await query.message.edit_text("\n".join(lines), reply_markup=get_next_weekend_keyboard(index, len(meetings)))


@dp.message(Command("schedule"))
async def cmd_schedule(msg: Message):
    sessions = fetch_f1_sessions()
    lang = get_prefs(msg.chat.id).get("lang", "en")
    if not sessions:
        await msg.answer(MESSAGES[lang]["no_schedule"])
        return
    meetings = group_by_meeting(sessions)
    prefs = get_prefs(msg.chat.id)
    offset = prefs.get("utc_offset", 0)
    lines = []
    for idx, m in enumerate(meetings, start=1):
        lines.append(f"#{idx} — {m['meeting_name']}")
        for s in m["sessions"]:
            dt = datetime.fromisoformat(s["date_start"]) + timedelta(hours=offset)
            lines.append(f"   • {s['session_name']} — {dt.strftime('%Y-%m-%d %H:%M')} UTC{offset:+d}")
    await msg.answer("\n".join(lines[:4000]))


# ---------------- Standings (f1api.dev fallback to Ergast) ----------------
def get_driver_standings():
    # try f1api.dev
    try:
        r = requests.get("https://f1api.dev/api/current/standings/drivers", timeout=8)
        if r.ok:
            data = r.json().get("data", [])
            if data:
                return data
    except Exception:
        pass
    # fallback Ergast
    try:
        r = requests.get("http://ergast.com/api/f1/current/driverStandings.json", timeout=8)
        rjson = r.json()
        lists = rjson["MRData"]["StandingsTable"]["StandingsLists"]
        if not lists:
            return []
        return lists[0]["DriverStandings"]
    except Exception:
        return []


def get_constructor_standings():
    try:
        r = requests.get("https://f1api.dev/api/current/standings/constructors", timeout=8)
        if r.ok:
            data = r.json().get("data", [])
            if data:
                return data
    except Exception:
        pass
    # fallback Ergast
    try:
        r = requests.get("http://ergast.com/api/f1/current/constructorStandings.json", timeout=8)
        rjson = r.json()
        lists = rjson["MRData"]["StandingsTable"]["StandingsLists"]
        if not lists:
            return []
        return lists[0]["ConstructorStandings"]
    except Exception:
        return []


@dp.message(Command("standings"))
async def cmd_standings(msg: Message):
    lang = get_prefs(msg.chat.id).get("lang", "en")
    drivers = get_driver_standings()
    if not drivers:
        await msg.answer(MESSAGES[lang]["no_driver_standings"])
        return

    lines = []
    if drivers and isinstance(drivers[0], dict) and "driver" in drivers[0]:
        # f1api.dev format
        lines.append("🏆 Driver Standings:" if lang == "en" else "🏆 Турнирная таблица пилотов:")
        for d in drivers[:10]:
            pos = d.get("position")
            drv = d.get("driver", {})
            name = f"{drv.get('givenName','')} {drv.get('familyName','')}".strip()
            pts = d.get("points")
            lines.append(f"{pos}. {name} — {pts} pts")
    else:
        # Ergast format
        lines.append("🏆 Driver Standings:" if lang == "en" else "🏆 Турнирная таблица пилотов:")
        for d in drivers[:10]:
            pos = d.get("position")
            drv = d.get("Driver", {})
            name = f"{drv.get('givenName','')} {drv.get('familyName','')}".strip()
            pts = d.get("points")
            lines.append(f"{pos}. {name} — {pts} pts")

    await msg.answer("\n".join(lines))


@dp.message(Command("constructors"))
async def cmd_constructors(msg: Message):
    lang = get_prefs(msg.chat.id).get("lang", "en")
    cons = get_constructor_standings()
    if not cons:
        await msg.answer(MESSAGES[lang]["no_constructor_standings"])
        return

    lines = []
    # f1api.dev format has 'constructor' key, Ergast uses 'Constructor'
    if cons and isinstance(cons[0], dict) and "constructor" in cons[0]:
        lines.append("🏁 Constructor Standings:" if lang == "en" else "🏁 Турнирная таблица команд:")
        for c in cons[:10]:
            pos = c.get("position")
            constr = c.get("constructor", {})
            name = constr.get("name", "")
            pts = c.get("points")
            lines.append(f"{pos}. {name} — {pts} pts")
    else:
        lines.append("🏁 Constructor Standings:" if lang == "en" else "🏁 Турнирная таблица команд:")
        for c in cons[:10]:
            pos = c.get("position")
            constr = c.get("Constructor", {})
            name = constr.get("name", "")
            pts = c.get("points")
            lines.append(f"{pos}. {name} — {pts} pts")

    await msg.answer("\n".join(lines))


# ---------------- Periodic rescheduler ----------------
async def periodic_reschedule():
    while True:
        try:
            schedule_f1_alerts()
        except Exception:
            print("Error during schedule_f1_alerts:")
            traceback.print_exc()
        await asyncio.sleep(6 * 60 * 60)  # every 6 hours


# ---------------- Main ----------------
async def main():
    print("Bot is starting... 🏁")
    # ensure admin chat exists in subs (optional)
    if ADMIN_CHAT_ID:
        ensure_chat(ADMIN_CHAT_ID)
    # start periodic rescheduler
    asyncio.create_task(periodic_reschedule())
    # start bot polling
    await dp.start_polling(bot)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("Bot stopped by user")
