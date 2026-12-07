import asyncio
import logging
import os
import random
import secrets
import sqlite3
import time

from aiogram import Bot, Dispatcher, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandObject, CommandStart, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputMediaPhoto,
    Message,
)

# =====================================================
# 1. СЮДА ВСТАВЬ ТОКЕН ОТ @BotFather (между кавычек)
# =====================================================
TOKEN = (
    os.environ.get("BOT_TOKEN")
    or os.environ.get("TELEGRAM_BOT_TOKEN")
    or os.environ.get("TELEGRAM_TOKEN")
    or os.environ.get("TOKEN")
    or "ВСТАВЬ_СЮДА_ТОКЕН"
)

# =====================================================
# 2. НАСТРОЙКИ ВРЕМЕНИ
# =====================================================
PREGNANCY_DAYS = 14        # сколько дней длится беременность
DAY_SECONDS = 86400        # длина "игрового дня" в секундах (86400 = настоящие сутки)
# Для быстрой проверки поставь DAY_SECONDS = 60 (тогда 1 день = 1 минута)
REVEAL_DAY = 8             # с какого дня УЗИ показывает пол и количество малышей
TICK_SECONDS = 30          # как часто бот проверяет, что происходит
DECAY_SECONDS = 600        # как часто малыши немного "устают" (600 = раз в 10 минут)
MAX_KIDS = 6               # максимум малышей в семье
TWINS_CHANCE = 0.2         # шанс двойни (0.2 = 20%)
CARE_COINS = 5             # монет за уход за малышом
PREG_CARE_COINS = 5        # монет за заботу о беременности (раз в день на каждого родителя)
CURE_PRICE = 10

router = Router()
BOT_USERNAME = ""

# ---------------- База данных ----------------
db = sqlite3.connect("babybot.db")
db.row_factory = sqlite3.Row
db.executescript(
    """
CREATE TABLE IF NOT EXISTS families (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT UNIQUE,
    coins INTEGER DEFAULT 0,
    preg_start INTEGER,
    preg_genders TEXT,
    reveal_mode TEXT,
    revealed INTEGER DEFAULT 0,
    party_code TEXT,
    preg_notified INTEGER DEFAULT 0,
    created INTEGER
);
CREATE TABLE IF NOT EXISTS parents (
    user_id INTEGER PRIMARY KEY,
    family_id INTEGER,
    name TEXT,
    cares INTEGER DEFAULT 0,
    preg_day INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS babies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    family_id INTEGER,
    name TEXT,
    gender TEXT,
    photo TEXT,
    outfit TEXT,
    food INTEGER DEFAULT 80,
    mood INTEGER DEFAULT 80,
    sleep INTEGER DEFAULT 80,
    clean INTEGER DEFAULT 80,
    xp INTEGER DEFAULT 0,
    sick INTEGER DEFAULT 0,
    bad_ticks INTEGER DEFAULT 0,
    alert INTEGER DEFAULT 0,
    created INTEGER
);
CREATE TABLE IF NOT EXISTS wardrobe (
    family_id INTEGER,
    item TEXT,
    PRIMARY KEY (family_id, item)
);
"""
)
db.commit()


def q1(sql, *a):
    return db.execute(sql, a).fetchone()


def qa(sql, *a):
    return db.execute(sql, a).fetchall()


def ex(sql, *a):
    cur = db.execute(sql, a)
    db.commit()
    return cur


# ---------------- Данные игры ----------------
STATS = ("food", "mood", "sleep", "clean")
LABELS = {
    "food": "🍼 Сытость",
    "mood": "😊 Настроение",
    "sleep": "😴 Бодрость",
    "clean": "🛁 Чистота",
}
DECAY = {"food": 2, "mood": 2, "sleep": 1, "clean": 1}

ACTIONS = {
    "feed": ("food", {"food": 30}, "🍼 Малыш покушал!"),
    "play": ("mood", {"mood": 25, "sleep": -5, "food": -5}, "🎮 Поиграли!"),
    "sleep": ("sleep", {"sleep": 40}, "😴 Малыш поспал!"),
    "wash": ("clean", {"clean": 40}, "🛁 Малыш чистенький!"),
}

STAGES = [(0, "Малыш 👶"), (100, "Ребёнок 🧒"), (300, "Подросток 🧑‍🎤"), (700, "Взрослый 🧑")]

# одежда: ключ -> (эмодзи, название, цена)
ITEMS = {
    "sunny": ("🌻", "Жёлтое платьице", 30),
    "sailor": ("⛵", "Матроска", 30),
    "flowers": ("🌸", "Цветочный сарафан", 35),
    "overall": ("🧥", "Тёплый комбинезон", 35),
    "dress": ("👗", "Розовое платье", 40),
    "bunny": ("🐰", "Костюм зайчика", 40),
    "bear": ("🐻", "Костюм мишки", 40),
    "hero": ("🦸", "Костюм супергероя", 45),
    "suit": ("🤵", "Нарядный костюмчик", 45),
    "fairy": ("🧚", "Платье феи", 50),
    "princess": ("👑", "Наряд принцессы", 50),
    "unicorn": ("🦄", "Костюм единорога", 50),
}

SIZES = [
    "🌱 зёрнышко", "🫘 фасолинку", "🫐 черничку", "🍒 вишенку", "🍓 клубничку",
    "🍋 лимон", "🍑 персик", "🍎 яблочко", "🥑 авокадо", "🍌 банан",
    "🥭 манго", "🍍 ананас", "🍈 дыню", "🍉 арбузик",
]
FACTS = [
    "Всё только начинается ✨",
    "Малыш нашёл уютное местечко 🏠",
    "Начинает формироваться сердечко 💓",
    "Сердечко уже стучит!",
    "Появляются крохотные ручки и ножки",
    "Формируются пальчики 🖐",
    "Малыш уже умеет двигаться",
    "Видно на УЗИ! 📸 Можно узнать секрет",
    "Малыш слышит голоса мамы и папы 🎶",
    "Появляются реснички и бровки",
    "Малыш может икать 😄",
    "Малыш учится открывать глазки 👀",
    "Почти готов к встрече с вами!",
    "Сегодня или завтра вы познакомитесь 🎉",
]
HEARTS = [
    "💓 Тук-тук-тук... Сердечко бьётся ровно!",
    "💓💓 Слышно, как малыш ворочается!",
    "🥰 Малыш услышал ваш голос и затих.",
    "💞 Сердечко стучит быстро-быстро!",
]


class Form(StatesGroup):
    name = State()
    photo = State()


# ---------------- Помощники ----------------
def btn(text, data):
    return InlineKeyboardButton(text=text, callback_data=data)


def kb(*rows):
    return InlineKeyboardMarkup(inline_keyboard=[list(r) for r in rows])


def family_of(uid):
    return q1("SELECT f.* FROM families f JOIN parents p ON p.family_id=f.id WHERE p.user_id=?", uid)


def parents_of(fid):
    return qa("SELECT * FROM parents WHERE family_id=?", fid)


def babies_of(fid):
    return qa("SELECT * FROM babies WHERE family_id=? ORDER BY id", fid)


def my_baby(uid, bid):
    return q1("SELECT b.* FROM babies b JOIN parents p ON p.family_id=b.family_id "
              "WHERE p.user_id=? AND b.id=?", uid, bid)


def fam_by_id(fid):
    return q1("SELECT * FROM families WHERE id=?", fid)


def stage_idx(xp):
    idx = 0
    for i, (need, _) in enumerate(STAGES):
        if xp >= need:
            idx = i
    return idx


def bar(v, total=10, max_v=100):
    n = round(v / max_v * total)
    return "🟩" * n + "⬜" * (total - n)


def bname(b):
    if b["name"]:
        return b["name"]
    return "Малышка" if b["gender"] == "girl" else "Малыш"


def gicon(b):
    return "👧" if b["gender"] == "girl" else "👦"


def needs_help(b):
    return min(b[s] for s in STATS) < 30


def preg_day(f):
    return int((time.time() - f["preg_start"]) // DAY_SECONDS) + 1


def gword(g):
    return "👧 девочка" if g == "girl" else "👦 мальчик"


def reveal_text(f):
    gs = f["preg_genders"].split(",")
    if len(gs) == 1:
        return gword(gs[0])
    return "двойня! " + " и ".join(gword(g) for g in gs)


def party_link(f):
    return f"https://t.me/{BOT_USERNAME}?start=party_{f['party_code']}"


def invite_link(f):
    return f"https://t.me/{BOT_USERNAME}?start=join_{f['code']}"


async def show(msg, text, markup, photo=None):
    """Показывает экран: правит старое сообщение или заменяет его."""
    try:
        if photo is None and not msg.photo:
            await msg.edit_text(text, reply_markup=markup)
            return
        if photo and msg.photo:
            await msg.edit_media(InputMediaPhoto(media=photo, caption=text), reply_markup=markup)
            return
    except TelegramBadRequest as e:
        if "not modified" in str(e):
            return
    try:
        await msg.delete()
    except Exception:
        pass
    if photo:
        await msg.bot.send_photo(msg.chat.id, photo, caption=text, reply_markup=markup)
    else:
        await msg.bot.send_message(msg.chat.id, text, reply_markup=markup)


async def send_screen(bot, chat_id, screen):
    text, markup, photo = screen
    if photo:
        await bot.send_photo(chat_id, photo, caption=text, reply_markup=markup)
    else:
        await bot.send_message(chat_id, text, reply_markup=markup)


async def tell_parents(bot, fid, text, markup=None, skip_uid=None, silent=False):
    for p in parents_of(fid):
        if p["user_id"] == skip_uid:
            continue
        try:
            await bot.send_message(p["user_id"], text, reply_markup=markup, disable_notification=silent)
        except Exception:
            pass


# ---------------- Экраны ----------------
def home_screen(f):
    kids = babies_of(f["id"])
    names = " и ".join(p["name"] for p in parents_of(f["id"]))
    text = f"🏠 Семья: {names}\n🪙 Монет: {f['coins']}\n\n"
    if kids:
        text += "Ваши малыши:\n"
        for b in kids:
            flag = " 🤒" if b["sick"] else (" ⚠️" if needs_help(b) else "")
            text += f"{gicon(b)} {bname(b)} — {STAGES[stage_idx(b['xp'])][1]}{flag}\n"
    else:
        text += "Пока малышей нет. Нажмите «💕 Зачать малыша» 🥰\n"
    if f["preg_start"]:
        text += f"\n🤰 Беременность: день {preg_day(f)} из {PREGNANCY_DAYS}"
    rows, row = [], []
    for b in kids:
        flag = " 🤒" if b["sick"] else (" ⚠️" if needs_help(b) else "")
        row.append(btn(f"{gicon(b)} {bname(b)}{flag}", f"baby:{b['id']}"))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    if f["preg_start"]:
        rows.append([btn("🤰 Беременность", "preg")])
    elif len(kids) < MAX_KIDS:
        rows.append([btn("💕 Зачать малыша", "conceive")])
    rows.append([btn("🛍 Магазин одежды", "shop"), btn("📊 Статистика", "stats")])
    if len(parents_of(f["id"])) < 2:
        rows.append([btn("🔗 Позвать второго родителя", "invite")])
    return text, kb(*rows), None


def baby_screen(b):
    stage = STAGES[stage_idx(b["xp"])][1]
    outfit = ITEMS.get(b["outfit"])
    head = f"{gicon(b)} {bname(b)}" + (f" {outfit[0]}" if outfit else "")
    status = "🤒 БОЛЕЕТ — нужно лечить 💊" if b["sick"] else "✅ Всё хорошо"
    lines = [head, stage, status]
    if outfit:
        lines.append(f"Наряд: {outfit[0]} {outfit[1]}")
    lines.append("")
    for s in STATS:
        lines.append(f"{LABELS[s]} {b[s]}\n{bar(b[s])}")
    lines += ["", f"⭐ Опыт: {b['xp']}"]
    bid = b["id"]
    rows = [
        [btn("🍼 Покормить", f"act:feed:{bid}"), btn("🎮 Поиграть", f"act:play:{bid}")],
        [btn("😴 Уложить спать", f"act:sleep:{bid}"), btn("🛁 Помыть", f"act:wash:{bid}")],
    ]
    if b["sick"]:
        rows.append([btn(f"💊 Лечить ({CURE_PRICE} 🪙)", f"cure:{bid}")])
    rows.append([btn("👗 Гардероб", f"wardrobe:{bid}"), btn("📷 Фото", f"photo:{bid}")])
    rows.append([btn("✏️ Имя", f"rename:{bid}"), btn("🏠 К семье", "home")])
    return "\n".join(lines), kb(*rows), b["photo"]


def preg_screen(f):
    day = min(preg_day(f), PREGNANCY_DAYS)
    text = (f"🤰 Беременность\nДень {day} из {PREGNANCY_DAYS}\n"
            f"{bar(day, PREGNANCY_DAYS, PREGNANCY_DAYS)}\n\n"
            f"Сейчас малыш размером с {SIZES[day - 1]}\n{FACTS[day - 1]}\n\n")
    rows = []
    if day >= REVEAL_DAY:
        mode = f["reveal_mode"]
        if not mode:
            text += "📸 УЗИ готово! Как хотите узнать пол и сколько малышей?"
            rows.append([btn("👀 Узнаем сами", "mode:self")])
            rows.append([btn("🎉 Гендер-пати: узнают друзья", "mode:friends")])
        elif f["revealed"]:
            text += f"🎊 Вас ждёт: {reveal_text(f)}"
        elif mode == "self":
            text += "📸 Секрет готов! Нажмите, когда будете готовы."
            rows.append([btn("🔎 Узнать пол", "reveal")])
        else:
            text += ("🤫 Секрет знают только друзья. Отправьте им ссылку: когда друг "
                     "раскроет секрет, вы всё узнаете. Или в день родов 🥰")
            rows.append([btn("🔗 Ссылка для друзей", "plink")])
    else:
        text += f"❓ Пол и количество малышей пока неизвестны. УЗИ будет на {REVEAL_DAY}-й день."
    rows.append([btn("💓 Послушать сердечко", "pheart"), btn(f"🍎 Витамины и отдых (+{PREG_CARE_COINS}🪙)", "pcare")])
    rows.append([btn("🏠 К семье", "home")])
    return text, kb(*rows), None


def shop_screen(f):
    owned = {r["item"] for r in qa("SELECT item FROM wardrobe WHERE family_id=?", f["id"])}
    text = (f"🛍 Магазин одежды\nУ вас {f['coins']} 🪙\n\n"
            "Одежда попадает в общий гардероб — наряжать можно любого малыша.")
    rows, row = [], []
    for key, (emoji, title, price) in ITEMS.items():
        label = f"✅ {emoji} {title}" if key in owned else f"{emoji} {title} — {price}🪙"
        row.append(btn(label, f"buy:{key}"))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([btn("🏠 К семье", "home")])
    return text, kb(*rows), None


def wardrobe_screen(b):
    owned = [r["item"] for r in qa("SELECT item FROM wardrobe WHERE family_id=?", b["family_id"])]
    text = f"👗 Гардероб — {bname(b)}\n"
    text += "Выбери наряд:" if owned else "Пока пусто. Загляни в магазин 🛍"
    rows, row = [], []
    for key in ITEMS:
        if key in owned:
            emoji, title, _ = ITEMS[key]
            mark = " ✅" if b["outfit"] == key else ""
            row.append(btn(f"{emoji} {title}{mark}", f"wear:{b['id']}:{key}"))
            if len(row) == 2:
                rows.append(row)
                row = []
    if row:
        rows.append(row)
    if b["outfit"]:
        rows.append([btn("🚫 Снять наряд", f"wear:{b['id']}:none")])
    rows.append([btn("🛍 В магазин", "shop")])
    rows.append([btn("⬅️ Назад", f"baby:{b['id']}")])
    return text, kb(*rows), None


def stats_screen(f):
    lines = ["📊 Статистика семьи", "", "Кто сколько заботился:"]
    ps = sorted(parents_of(f["id"]), key=lambda p: -p["cares"])
    for i, p in enumerate(ps):
        crown = "🏆 " if i == 0 and len(ps) > 1 and p["cares"] > ps[1]["cares"] else ""
        lines.append(f"{crown}{p['name']}: {p['cares']} раз")
    lines += ["", "Малыши:"]
    kids = babies_of(f["id"])
    for b in kids:
        days = (int(time.time()) - b["created"]) // DAY_SECONDS
        lines.append(f"{gicon(b)} {bname(b)} — {days} дн., опыт {b['xp']}")
    if not kids:
        lines.append("пока нет")
    return "\n".join(lines), kb([btn("🏠 К семье", "home")]), None


# ---------------- Старт, семья, приглашения ----------------
@router.message(CommandStart())
async def start(m: Message, command: CommandObject, state: FSMContext):
    await state.clear()
    uid = m.from_user.id
    f = family_of(uid)
    arg = command.args or ""

    # --- второй родитель ---
    if arg.startswith("join_"):
        if f:
            await m.answer("У тебя уже есть семья 🙂")
            await send_screen(m.bot, m.chat.id, home_screen(f))
            return
        target = q1("SELECT * FROM families WHERE code=?", arg[5:])
        if not target:
            await m.answer("Эта ссылка не работает 😕 Попроси прислать новую.")
            return
        if len(parents_of(target["id"])) >= 2:
            await m.answer("В этой семье уже два родителя 🙂")
            return
        ex("INSERT INTO parents (user_id, family_id, name) VALUES (?,?,?)",
           uid, target["id"], m.from_user.first_name)
        await tell_parents(m.bot, target["id"], f"🎉 {m.from_user.first_name} теперь второй родитель!", skip_uid=uid)
        await m.answer("🎉 Вы теперь родители! Добро пожаловать в семью 🏠")
        await send_screen(m.bot, m.chat.id, home_screen(family_of(uid)))
        return

    # --- друг на гендер-пати ---
    if arg.startswith("party_"):
        pf = q1("SELECT * FROM families WHERE party_code=?", arg[6:])
        if not pf or not pf["preg_start"]:
            await m.answer("Праздник уже закончился или ссылка не работает 🎈")
            return
        if f and f["id"] == pf["id"]:
            await m.answer("Ты же родитель 🙈 Секрет должны узнать друзья!")
            return
        if pf["revealed"]:
            await m.answer(f"🎊 Секрет уже раскрыт! Там будет: {reveal_text(pf)}")
            return
        text = (f"🎉 Гендер-пати!\nТебя пригласили узнать секрет.\n\n"
                f"Там будет: {reveal_text(pf)}\n\n🤫 Родители пока не знают!")
        await m.answer(text, reply_markup=kb([btn("🎊 Раскрыть родителям", f"preveal:{pf['party_code']}")]))
        await tell_parents(m.bot, pf["id"], f"🤫 {m.from_user.first_name} уже знает секрет!", silent=True)
        return

    # --- обычный старт ---
    if f:
        await send_screen(m.bot, m.chat.id, home_screen(f))
        return
    code = secrets.token_hex(4)
    cur = ex("INSERT INTO families (code, created) VALUES (?,?)", code, int(time.time()))
    ex("INSERT INTO parents (user_id, family_id, name) VALUES (?,?,?)",
       uid, cur.lastrowid, m.from_user.first_name)
    f = family_of(uid)
    await m.answer("Привет! 💕 Мы создали вашу семью.\n\n"
                   "Чтобы растить малышей вдвоём, отправь эту ссылку второму родителю:\n"
                   f"{invite_link(f)}")
    await send_screen(m.bot, m.chat.id, home_screen(f))


@router.message(Command("menu"))
async def menu(m: Message, state: FSMContext):
    await state.clear()
    f = family_of(m.from_user.id)
    if f:
        await send_screen(m.bot, m.chat.id, home_screen(f))
    else:
        await m.answer("Сначала нажми /start")


@router.callback_query(F.data == "home")
async def home(cb: CallbackQuery):
    f = family_of(cb.from_user.id)
    if f:
        text, markup, photo = home_screen(f)
        await show(cb.message, text, markup, photo)
    await cb.answer()


@router.callback_query(F.data == "invite")
async def invite(cb: CallbackQuery):
    f = family_of(cb.from_user.id)
    if f:
        await cb.message.answer(f"Отправь эту ссылку второму родителю:\n{invite_link(f)}")
    await cb.answer()


@router.callback_query(F.data == "stats")
async def stats(cb: CallbackQuery):
    f = family_of(cb.from_user.id)
    if f:
        await show(cb.message, *stats_screen(f))
    await cb.answer()


# ---------------- Беременность ----------------
@router.callback_query(F.data == "conceive")
async def conceive(cb: CallbackQuery):
    uid = cb.from_user.id
    f = family_of(uid)
    if not f:
        await cb.answer("Нажми /start", show_alert=True)
        return
    kids = len(babies_of(f["id"]))
    if f["preg_start"]:
        await cb.answer("Беременность уже идёт 🤰", show_alert=True)
        return
    if kids >= MAX_KIDS:
        await cb.answer("В семье уже много малышей 😊", show_alert=True)
        return
    twins = random.random() < TWINS_CHANCE and kids + 2 <= MAX_KIDS
    genders = [random.choice(["boy", "girl"]) for _ in range(2 if twins else 1)]
    ex("UPDATE families SET preg_start=?, preg_genders=?, reveal_mode=NULL, revealed=0, "
       "party_code=NULL, preg_notified=1 WHERE id=?", int(time.time()), ",".join(genders), f["id"])
    ex("UPDATE parents SET preg_day=0 WHERE family_id=?", f["id"])
    f = family_of(uid)
    await show(cb.message, *preg_screen(f))
    await tell_parents(cb.bot, f["id"], "💕 У вас будет малыш! Началась беременность 🤰\nСледите за развитием в разделе «Беременность».",
                       skip_uid=uid)
    await cb.answer("💕 Беременность началась!")


@router.callback_query(F.data == "preg")
async def preg(cb: CallbackQuery):
    f = family_of(cb.from_user.id)
    if f and f["preg_start"]:
        await show(cb.message, *preg_screen(f))
    await cb.answer()


@router.callback_query(F.data == "pheart")
async def pheart(cb: CallbackQuery):
    await cb.answer(random.choice(HEARTS), show_alert=True)


@router.callback_query(F.data == "pcare")
async def pcare(cb: CallbackQuery):
    uid = cb.from_user.id
    f = family_of(uid)
    if not f or not f["preg_start"]:
        await cb.answer()
        return
    day = preg_day(f)
    p = q1("SELECT * FROM parents WHERE user_id=?", uid)
    if p["preg_day"] == day:
        await cb.answer("Сегодня ты уже позаботился(ась) 🥰 Приходи завтра!", show_alert=True)
        return
    ex("UPDATE parents SET preg_day=?, cares=cares+1 WHERE user_id=?", day, uid)
    ex("UPDATE families SET coins=coins+? WHERE id=?", PREG_CARE_COINS, f["id"])
    await cb.answer(f"🍎 Витамины и отдых! +{PREG_CARE_COINS} 🪙")
    await show(cb.message, *preg_screen(fam_by_id(f["id"])))
    await tell_parents(cb.bot, f["id"], f"🍎 {cb.from_user.first_name} позаботился(ась) о беременности",
                       skip_uid=uid, silent=True)


@router.callback_query(F.data.startswith("mode:"))
async def set_mode(cb: CallbackQuery):
    uid = cb.from_user.id
    f = family_of(uid)
    if not f or not f["preg_start"] or f["reveal_mode"] or preg_day(f) < REVEAL_DAY:
        await cb.answer()
        return
    mode = cb.data.split(":")[1]
    party = secrets.token_hex(6) if mode == "friends" else None
    ex("UPDATE families SET reveal_mode=?, party_code=? WHERE id=?", mode, party, f["id"])
    f = fam_by_id(f["id"])
    await show(cb.message, *preg_screen(f))
    if mode == "friends":
        await cb.message.answer(
            "🎉 Гендер-пати! Отправьте эту ссылку друзьям. Только не открывайте её сами 🙈\n"
            f"{party_link(f)}")
        await tell_parents(cb.bot, f["id"], "🎉 Вы выбрали гендер-пати! Секрет узнают друзья.", skip_uid=uid)
    else:
        await tell_parents(cb.bot, f["id"], "👀 Вы решили узнать секрет сами.", skip_uid=uid)
    await cb.answer()


@router.callback_query(F.data == "reveal")
async def reveal(cb: CallbackQuery):
    uid = cb.from_user.id
    f = family_of(uid)
    if not f or not f["preg_start"] or f["reveal_mode"] != "self" or f["revealed"]:
        await cb.answer()
        return
    ex("UPDATE families SET revealed=1 WHERE id=?", f["id"])
    f = fam_by_id(f["id"])
    await show(cb.message, *preg_screen(f))
    await tell_parents(cb.bot, f["id"], f"🎊🎊🎊 Вас ждёт: {reveal_text(f)}", skip_uid=uid)
    await cb.answer("🎊 Ура!")


@router.callback_query(F.data == "plink")
async def plink(cb: CallbackQuery):
    f = family_of(cb.from_user.id)
    if f and f["party_code"]:
        await cb.message.answer(f"🎉 Ссылка для друзей (сами не открывайте!):\n{party_link(f)}")
    await cb.answer()


@router.callback_query(F.data.startswith("preveal:"))
async def party_reveal(cb: CallbackQuery):
    f = q1("SELECT * FROM families WHERE party_code=?", cb.data.split(":")[1])
    if not f or not f["preg_start"]:
        await cb.answer("Праздник уже закончился 🎈", show_alert=True)
        return
    if not f["revealed"]:
        ex("UPDATE families SET revealed=1 WHERE id=?", f["id"])
        f = fam_by_id(f["id"])
        await tell_parents(cb.bot, f["id"],
                           f"🎊🎊🎊 {cb.from_user.first_name} раскрыл(а) секрет!\nВас ждёт: {reveal_text(f)}")
    await cb.message.edit_text(f"🎊 Готово! Родители узнали: {reveal_text(f)}")
    await cb.answer("🎉")


# ---------------- Малыши: карточка, уход ----------------
@router.callback_query(F.data.startswith("baby:"))
async def open_baby(cb: CallbackQuery):
    b = my_baby(cb.from_user.id, int(cb.data.split(":")[1]))
    if b:
        await show(cb.message, *baby_screen(b))
    await cb.answer()


@router.callback_query(F.data.startswith("act:"))
async def act(cb: CallbackQuery):
    uid = cb.from_user.id
    _, key, bid = cb.data.split(":")
    b = my_baby(uid, int(bid))
    if not b:
        await cb.answer()
        return
    if b["sick"]:
        await cb.answer("Малыш болеет! Сначала нужно вылечить 💊", show_alert=True)
        return
    main_stat, effects, done = ACTIONS[key]
    if b[main_stat] >= 90:
        await cb.answer("Пока не нужно 😊")
        return
    vals = {s: b[s] for s in STATS}
    for s, d in effects.items():
        vals[s] = max(0, min(100, vals[s] + d))
    gain = 3 if sum(vals.values()) / 4 >= 60 else 1  # хороший уход = быстрее растёт
    old = stage_idx(b["xp"])
    xp = b["xp"] + gain
    ex("UPDATE babies SET food=?, mood=?, sleep=?, clean=?, xp=? WHERE id=?",
       vals["food"], vals["mood"], vals["sleep"], vals["clean"], xp, b["id"])
    ex("UPDATE families SET coins=coins+? WHERE id=?", CARE_COINS, b["family_id"])
    ex("UPDATE parents SET cares=cares+1 WHERE user_id=?", uid)
    b = my_baby(uid, b["id"])
    await cb.answer(f"{done} +{CARE_COINS} 🪙")
    await show(cb.message, *baby_screen(b))
    await tell_parents(cb.bot, b["family_id"], f"{cb.from_user.first_name}: {done} ({bname(b)})",
                       skip_uid=uid, silent=True)
    if stage_idx(xp) > old:
        await tell_parents(cb.bot, b["family_id"],
                           f"🎉 {bname(b)} вырос(ла)! Теперь: {STAGES[stage_idx(xp)][1]}")


@router.callback_query(F.data.startswith("cure:"))
async def cure(cb: CallbackQuery):
    uid = cb.from_user.id
    b = my_baby(uid, int(cb.data.split(":")[1]))
    if not b or not b["sick"]:
        await cb.answer("Малыш здоров 😊")
        return
    f = fam_by_id(b["family_id"])
    if f["coins"] < CURE_PRICE:
        await cb.answer(f"Не хватает монет. Нужно {CURE_PRICE} 🪙", show_alert=True)
        return
    ex("UPDATE families SET coins=coins-? WHERE id=?", CURE_PRICE, f["id"])
    ex("UPDATE babies SET sick=0, bad_ticks=0 WHERE id=?", b["id"])
    ex("UPDATE parents SET cares=cares+1 WHERE user_id=?", uid)
    b = my_baby(uid, b["id"])
    await cb.answer("💊 Малыш выздоровел!")
    await show(cb.message, *baby_screen(b))
    await tell_parents(cb.bot, b["family_id"], f"💊 {cb.from_user.first_name} вылечил(а) {bname(b)}!",
                       skip_uid=uid, silent=True)


# ---------------- Одежда ----------------
@router.callback_query(F.data == "shop")
async def shop(cb: CallbackQuery):
    f = family_of(cb.from_user.id)
    if f:
        await show(cb.message, *shop_screen(f))
    await cb.answer()


@router.callback_query(F.data.startswith("buy:"))
async def buy(cb: CallbackQuery):
    f = family_of(cb.from_user.id)
    key = cb.data.split(":")[1]
    if not f or key not in ITEMS:
        await cb.answer()
        return
    emoji, title, price = ITEMS[key]
    if q1("SELECT 1 FROM wardrobe WHERE family_id=? AND item=?", f["id"], key):
        await cb.answer("Это уже куплено 🙂", show_alert=True)
        return
    if f["coins"] < price:
        await cb.answer(f"Не хватает монет. Нужно {price} 🪙", show_alert=True)
        return
    ex("UPDATE families SET coins=coins-? WHERE id=?", price, f["id"])
    ex("INSERT INTO wardrobe (family_id, item) VALUES (?,?)", f["id"], key)
    await cb.answer(f"{emoji} {title} куплено!")
    await show(cb.message, *shop_screen(fam_by_id(f["id"])))
    await tell_parents(cb.bot, f["id"], f"🛍 {cb.from_user.first_name} купил(а): {emoji} {title}",
                       skip_uid=cb.from_user.id, silent=True)


@router.callback_query(F.data.startswith("wardrobe:"))
async def wardrobe(cb: CallbackQuery):
    b = my_baby(cb.from_user.id, int(cb.data.split(":")[1]))
    if b:
        await show(cb.message, *wardrobe_screen(b))
    await cb.answer()


@router.callback_query(F.data.startswith("wear:"))
async def wear(cb: CallbackQuery):
    _, bid, key = cb.data.split(":")
    b = my_baby(cb.from_user.id, int(bid))
    if not b:
        await cb.answer()
        return
    if key == "none":
        ex("UPDATE babies SET outfit=NULL WHERE id=?", b["id"])
        await cb.answer("Наряд снят")
    else:
        if key not in ITEMS or not q1("SELECT 1 FROM wardrobe WHERE family_id=? AND item=?", b["family_id"], key):
            await cb.answer()
            return
        if b["outfit"] != key:
            ex("UPDATE babies SET outfit=?, mood=MIN(100, mood+5) WHERE id=?", key, b["id"])
        await cb.answer(f"{ITEMS[key][0]} Как красиво!")
    await show(cb.message, *wardrobe_screen(my_baby(cb.from_user.id, b["id"])))


# ---------------- Имя и фото ----------------
@router.callback_query(F.data.startswith("rename:"))
async def ask_name(cb: CallbackQuery, state: FSMContext):
    b = my_baby(cb.from_user.id, int(cb.data.split(":")[1]))
    if b:
        await state.set_state(Form.name)
        await state.update_data(bid=b["id"])
        await cb.message.answer("✏️ Напиши имя малыша:")
    await cb.answer()


@router.message(StateFilter(Form.name), F.text)
async def got_name(m: Message, state: FSMContext):
    data = await state.get_data()
    b = my_baby(m.from_user.id, data.get("bid", 0))
    await state.clear()
    if not b:
        return
    ex("UPDATE babies SET name=? WHERE id=?", m.text.strip()[:20], b["id"])
    await send_screen(m.bot, m.chat.id, baby_screen(my_baby(m.from_user.id, b["id"])))


@router.callback_query(F.data.startswith("photo:"))
async def ask_photo(cb: CallbackQuery, state: FSMContext):
    b = my_baby(cb.from_user.id, int(cb.data.split(":")[1]))
    if b:
        await state.set_state(Form.photo)
        await state.update_data(bid=b["id"])
        await cb.message.answer("📷 Пришли фото малыша (просто отправь картинку).")
    await cb.answer()


@router.message(StateFilter(Form.photo), F.photo)
async def got_photo(m: Message, state: FSMContext):
    data = await state.get_data()
    b = my_baby(m.from_user.id, data.get("bid", 0))
    await state.clear()
    if not b:
        return
    ex("UPDATE babies SET photo=? WHERE id=?", m.photo[-1].file_id, b["id"])
    b = my_baby(m.from_user.id, b["id"])
    await send_screen(m.bot, m.chat.id, baby_screen(b))
    await tell_parents(m.bot, b["family_id"], f"📷 {m.from_user.first_name} поставил(а) новое фото: {bname(b)}",
                       skip_uid=m.from_user.id, silent=True)


@router.message(StateFilter(Form.photo))
async def not_photo(m: Message):
    await m.answer("Это не фото 🙂 Пришли именно картинку.")


# ---------------- Таймер: беременность, роды, усталость, болезни ----------------
async def give_birth(bot, f):
    genders = f["preg_genders"].split(",")
    ids = []
    for g in genders:
        cur = ex("INSERT INTO babies (family_id, gender, created) VALUES (?,?,?)", f["id"], g, int(time.time()))
        ids.append(cur.lastrowid)
    ex("UPDATE families SET preg_start=NULL, preg_genders=NULL, reveal_mode=NULL, revealed=0, "
       "party_code=NULL, preg_notified=0 WHERE id=?", f["id"])
    if len(genders) == 1:
        text = "🎉 Родилась девочка! 👧" if genders[0] == "girl" else "🎉 Родился мальчик! 👦"
    else:
        text = "🎉🎉 Родилась двойня! " + " и ".join(gword(g) for g in genders)
    text += "\n\nОткройте малыша и нажмите «✏️ Имя», чтобы дать имя 💕"
    rows = [[btn(f"{'👧' if g == 'girl' else '👦'} Открыть малыша", f"baby:{i}")] for g, i in zip(genders, ids)]
    await tell_parents(bot, f["id"], text, kb(*rows))


async def pregnancy_step(bot):
    for f in qa("SELECT * FROM families WHERE preg_start IS NOT NULL"):
        day = preg_day(f)
        if day > PREGNANCY_DAYS:
            await give_birth(bot, f)
            continue
        if day > f["preg_notified"]:
            ex("UPDATE families SET preg_notified=? WHERE id=?", day, f["id"])
            text = f"🤰 День {day} из {PREGNANCY_DAYS}\nМалыш размером с {SIZES[day - 1]}\n{FACTS[day - 1]}"
            if day == REVEAL_DAY and not f["reveal_mode"]:
                text += "\n\n📸 Пора на УЗИ! Выберите, как узнать пол."
            await tell_parents(bot, f["id"], text, kb([btn("🤰 Открыть беременность", "preg")]), silent=True)


async def decay_step(bot):
    for b in qa("SELECT * FROM babies"):
        vals = {s: max(0, b[s] - DECAY[s]) for s in STATS}
        bad = b["bad_ticks"] + 1 if min(vals.values()) <= 10 else 0
        sick, alert = b["sick"], b["alert"]
        msgs = []
        if not sick and bad >= 6:
            sick = 1
            msgs.append(f"🤒 {bname(b)} заболел(а)! Нужно вылечить 💊 ({CURE_PRICE} 🪙)")
        need = [LABELS[s] for s in STATS if vals[s] < 30]
        if need and not alert:
            alert = 1
            msgs.append(f"⚠️ {bname(b)} нужна помощь!\n" + "\n".join(need))
        elif not need:
            alert = 0
        ex("UPDATE babies SET food=?, mood=?, sleep=?, clean=?, bad_ticks=?, sick=?, alert=? WHERE id=?",
           vals["food"], vals["mood"], vals["sleep"], vals["clean"], bad, sick, alert, b["id"])
        for text in msgs:
            await tell_parents(bot, b["family_id"], text, kb([btn("👶 Открыть малыша", f"baby:{b['id']}")]))


async def ticker(bot: Bot):
    next_decay = time.time() + DECAY_SECONDS
    while True:
        await asyncio.sleep(TICK_SECONDS)
        try:
            await pregnancy_step(bot)
            if time.time() >= next_decay:
                next_decay = time.time() + DECAY_SECONDS
                await decay_step(bot)
        except Exception:
            logging.exception("Ошибка в таймере")


async def main():
    global BOT_USERNAME
    logging.basicConfig(level=logging.INFO)
    bot = Bot(TOKEN)
    me = await bot.get_me()
    BOT_USERNAME = me.username
    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(router)
    task = asyncio.create_task(ticker(bot))  # noqa: F841
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
