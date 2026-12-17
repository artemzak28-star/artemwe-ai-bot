import asyncio
import base64
from collections import defaultdict, deque
from datetime import datetime, timezone
import html
import json
import os
import re
import time

import aiohttp
from aiohttp import web
from aiogram import Bot, Dispatcher, F
from aiogram.enums import ChatType
from aiogram.filters import Command, CommandStart
from aiogram.types import Message

BOT_TOKEN = os.getenv("BOT_TOKEN", "ВСТАВЬ_ТОКЕН")
PING_URL = os.getenv("PING_URL", "https://artemwe-ai-bot.onrender.com/")
PING_INTERVAL = 300       # 5 минут — пока сайт работает
RETRY_DELAY = 5           # 5 сек — пока сайт упал, пробиваем до восстановления
DELETE_NOTICE_DELAY = 5   # через сколько секунд удалять служебные/ответные сообщения из чата

# Настройки хранения счётчика отзывов в GitHub (один файл, перезаписывается на месте)
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "")
GITHUB_REPO = os.getenv("GITHUB_REPO", "")                  # например: "artemzak28-star/artemwe-ai-bot"
GITHUB_REVIEWS_PATH = os.getenv("GITHUB_REVIEWS_PATH", "reviews_count.json")
GITHUB_BRANCH = os.getenv("GITHUB_BRANCH", "main")

# Настройки склейки сообщений для ловли рекламы по частям
WINDOW_MAX_MESSAGES = 6   # сколько последних сообщений пользователя учитывать
WINDOW_MAX_SECONDS = 90   # в пределах скольких секунд склеивать сообщения

ALLOWED_USERNAME = "artemwesh"
ADMIN_ID: int | None = int(os.getenv("ADMIN_ID")) if os.getenv("ADMIN_ID") else None

REVIEWS_FILE = os.getenv("REVIEWS_FILE", "reviews_data.json")

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

# История последних сообщений: user_history[(chat_id, user_id)] -> deque[(timestamp, text)]
user_history: dict[tuple[int, int], deque[tuple[float, str]]] = defaultdict(
    lambda: deque(maxlen=WINDOW_MAX_MESSAGES)
)

# Ссылки (включая пробелы вокруг точек и доменные зоны)
URL_PATTERN = re.compile(
    r"(https?://|www\.|t\s*\.\s*me|telegram\s*\.\s*me|"
    r"(?<![@\w])[\w-]+\s*\.\s*(?:com|net|org|ru|ua|site|online|info|biz|me|io|xyz|gg|tv|pro|top|shop|store|link|click)(?:/|\b))",
    re.IGNORECASE,
)

# Любые @упоминания (включая короткие и с цифрами/подчёркиваниями)
MENTION_PATTERN = re.compile(r"(?<![\w])@([a-zA-Z0-9_]{2,})")

# Любые #хештеги (латиница, кириллица, цифры, _)
HASHTAG_PATTERN = re.compile(r"#([\wа-яА-ЯёЁіІїЇєЄ]{1,})")

# Расширенный список фраз, корней и слов, по которым сообщение распознаётся как отзыв
REVIEW_PATTERNS = [
    # Явные слова «отзыв / відгук / review»
    r"(?:^|\s)\+?отзыв(?:[а-яё]*)(?:\s|$|[!.,:])",
    r"(?:^|\s)\+?відгук(?:[а-яіїєґ]*)(?:\s|$|[!.,:])",
    r"(?:^|\s)\+?review(?:s)?(?:\s|$|[!.,:])",

    # Любые формы корня «кайф» (кайф, кайфом, кайфово, кайфую, кайфанул, кайфовый, в кайф и т.д.)
    r"(?:^|[\s,!?.])кайф(?:[а-яё]*)(?:$|[\s,!?.])",
    r"(?:^|[\s,!?.])кайфо(?:[а-яё]*)(?:$|[\s,!?.])",
    r"(?:^|[\s,!?.])кайфу(?:[а-яё]*)(?:$|[\s,!?.])",
    r"(?:^|[\s,!?.])кайфа(?:[а-яё]*)(?:$|[\s,!?.])",

    # Благодарности (RU / UA / EN)
    r"(?:спасибо|спс|пасиб|благодарю|от души|душевно)\s+(?:за\s+)?(?:отзыв|номер|сим|акк|аккаунт|голду|голда|помощь|сделку|сервис|бота|магазин|скорость|быстроту)?",
    r"(?:дякую|дуже дякую|спасибі|щиро дякую)\s+(?:за\s+)?(?:відгук|номер|сим|акк|аккаунт|голду|голда|допомогу|угоду|сервіс|бота|магазин)?",
    r"(?:thanks|thx|thank you)(?:\s+(?:so much|a lot))?(?:\s+for\s+(?:the\s+)?(?:number|sim|account|acc|gold|help|deal|service|bot))?",

    # Оценки качества, скорости и довольства
    r"(?:всё|все)\s+(?:прекрасно|чётко|четко|чотко|супер|отлично|великолепно|шикарно|быстро|топ|топово|круто|огонь|пушка|бомба|идеально|годно|нормально|ровно)",
    r"(?:усе|усьо|все)\s+(?:чудово|чітко|супер|відмінно|швидко|топ|круто|вогонь|пушка|бомба|ідеально|годно|нормально|рівно)",
    r"(?:быстро|моментально|мгновенно|шустро|чётко|четко|чотко|супер|отлично|шикарно|круто|топ|топово|огонь|пушка|бомба|идеально|годно)",
    r"(?:швидко|миттєво|моментально|чітко|супер|відмінно|шикарно|круто|топ|вогонь|пушка|бомба|ідеально|годно)",

    # Покупка / оформление / получение
    r"(?:купил|взял|оформил|приобрёл|приобрел|получил|забрал)\s+(?:номер|сим|акк|аккаунт|голду|голда|услугу)?(?:\s|,|!|\.)*(?:всё|все|быстро|чётко|четко|супер|отлично|круто|топ|кайф|с кайфом)?",
    r"(?:купив|взяв|оформив|придбав|отримав|забрав)\s+(?:номер|сим|акк|акаунт|голду|голда|послугу)?(?:\s|,|!|\.)*(?:усе|все|швидко|чітко|супер|відмінно|круто|топ|кайф)?",
    r"(?:bought|got|received)\s+(?:a\s+)?(?:number|sim|account|acc|gold)?(?:\s|,|!|\.)*(?:fast|quick|great|awesome|nice|cool)?",

    # Рекомендации и доверие
    r"(?:рекомендую|советую|однозначно\s+рекомендую|буду\s+брать\s+ещё|буду\s+обращаться|надёжно|надежно|без\s+обмана|не\s+кидалово)",
    r"(?:рекомендую|раджу|однозначно\s+рекомендую|буду\s+брати\s+ще|буду\s+звертатися|надійно|без\s+обману)",
    r"(?:recommended|recommend|legit|trusted|reliable|fast delivery)",
]

# Запросы в чате/личке, на которые бот просто отвечает текущим числом отзывов
COUNT_QUERY_PATTERNS = [
    r"^\s*/?отзыв\s*$",
    r"^\s*/?відгук\s*$",
    r"^\s*/?reviews\s*$",
    r"сколько\s+отзывов",
    r"скільки\s+відгуків",
]

# Запрещённые рекламные фразы и слова (RU + UA + EN + транслит)
AD_WORDS = [
    # Подписки и каналы
    "подпишись",
    "подписывайся",
    "подписывайтесь",
    "подпишитесь",
    "подпи@итес",
    "подписаться",
    "подписка на канал",
    "вступай в канал",
    "вступайте в канал",
    "заходи в канал",
    "мой канал",
    "наш канал",
    "мой телеграм",
    "телеграм канал",
    "тг канал",
    "новый канал",
    "підпишись",
    "підписуйся",
    "підписуйтесь",
    "мій канал",
    "наш канал",
    "subscribe",
    "sub to my",
    "my channel",
    "tg channel",
    "telegram channel",
    "podpishis",
    "podpishites",
    "moy kanal",
    "moi kanal",
    # Реклама и продвижение
    "реклама",
    "рекламирую",
    "продвижение",
    "пиар",
    "пропиарь",
    "взаимный пиар",
    "рекламное сотрудничество",
    "предлагаю сотрудничество",
    "реклама",
    "піар",
    "співпраця",
    "promo",
    "promotion",
    "collab",
    "reklama",
    "piar",
    # Продажи, номера, голда, раздачи и бесплатное
    "покупай у меня",
    "покупайте у меня",
    "продаю номера",
    "продам номера",
    "продаю номери",
    "продам номери",
    "продаю голду",
    "продам голду",
    "голда",
    "голду",
    "раздаю",
    "раздача",
    "бесплатно",
    "безкоштовно",
    "free money",
    "free",
    "giveaway",
    "за грн",
    "за руб",
    "купить у меня",
    "заказывайте у меня",
    "дешёвые номера",
    "дешевые номера",
    "лучшие цены",
    "принимаю заказы",
    "prodayu nomera",
    "prodam nomera",
    "besplatno",
    "razdacha",
    # Заработок и схемы
    "заработок",
    "заробіток",
    "лёгкие деньги",
    "легкие деньги",
    "легкі гроші",
    "быстрый доход",
    "пассивный доход",
    "ищу партнёров",
    "ищу партнеров",
    "набор команды",
    "темка",
    "схема заработка",
    "earn money",
    "make money",
    "zarabotok",
    # Накрутка
    "накрутка",
    "накручу подписчиков",
    "подписчики недорого",
    "лайки недорого",
    "просмотры недорого",
    "накрутка підписників",
    # Призывы перейти и профили/лс
    "переходи по ссылке",
    "перейди по ссылке",
    "жми сюда",
    "нажми сюда",
    "нажми",
    "ссылка в профиле",
    "в профиле",
    "с профиле",
    "ссылка в описании",
    "ссылка в био",
    "в био",
    "пиши мне в личку",
    "пишите мне в личку",
    "пиши в лс",
    "пишите в лс",
    "в лс",
    "в личку",
    "в директ",
    "в особисті",
    "всем в лс",
    "подробности в лс",
    "dm me",
    "pm me",
    "link in bio",
    "in profile",
    "pishi v ls",
    "ssylka v profile",
    # Другие
    "розыгрыш",
    "розіграш",
    "конкурс репостов",
    "бесплатные подарки",
    "промокод",
    "promo code",
    "реферальная ссылка",
    "реферальная программа",
    "приглашаю в группу",
    "приглашаю в чат",
    "вступай в группу",
    "вступайте в группу",
    "вступай в чат",
    "вступайте в чат",
]

# Замены частых спецсимволов, цифр и латинских двойников на русские буквы
OBFUSCATION_MAP = str.maketrans({
    "@": "ш",
    "$": "s",
    "0": "о",
    "3": "з",
    "1": "и",
    "!": "и",
    "+": "т",
    "a": "а",
    "e": "е",
    "o": "о",
    "p": "р",
    "c": "с",
    "x": "х",
    "y": "у",
    "k": "к",
    "m": "м",
    "t": "т",
    "h": "н",
    "b": "в",
    "і": "и",
    "ї": "и",
    "є": "е",
})

_github_sync_lock = asyncio.Lock()


def _today_str() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _parse_reviews_payload(raw_data: dict) -> dict:
    default_state = {"total": 0, "today_date": _today_str(), "today_count": 0}
    try:
        total = int(raw_data.get("total", 0))
        saved_date = str(raw_data.get("today_date", _today_str()))
        today_count = int(raw_data.get("today_count", 0))
        if saved_date != _today_str():
            today_count = 0
            saved_date = _today_str()
        return {
            "total": max(0, total),
            "today_date": saved_date,
            "today_count": max(0, today_count),
        }
    except Exception:
        return default_state


def load_local_reviews_state() -> dict:
    default_state = {"total": 0, "today_date": _today_str(), "today_count": 0}
    if not os.path.exists(REVIEWS_FILE):
        return default_state
    try:
        with open(REVIEWS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return _parse_reviews_payload(data)
    except Exception:
        return default_state


def save_local_reviews_state(state: dict) -> None:
    try:
        with open(REVIEWS_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
    except Exception as err:
        print("Не удалось сохранить локальный счётчик отзывов:", err)


def _github_enabled() -> bool:
    return bool(GITHUB_TOKEN and GITHUB_REPO and GITHUB_REVIEWS_PATH)


def _github_headers() -> dict[str, str]:
    return {
        "Authorization": f"Bearer {GITHUB_TOKEN}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


async def load_reviews_from_github() -> dict | None:
    if not _github_enabled():
        return None
    url = f"https://api.github.com/repos/{GITHUB_REPO}/contents/{GITHUB_REVIEWS_PATH}"
    params = {"ref": GITHUB_BRANCH}
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(
                url,
                headers=_github_headers(),
                params=params,
                timeout=aiohttp.ClientTimeout(total=15),
            ) as resp:
                if resp.status == 404:
                    return None
                if resp.status != 200:
                    body = await resp.text()
                    print(f"⚠️ GitHub GET {resp.status}: {body[:200]}")
                    return None
                payload = await resp.json()
                encoded = payload.get("content", "")
                if not encoded:
                    return None
                decoded = base64.b64decode(encoded).decode("utf-8")
                parsed = _parse_reviews_payload(json.loads(decoded))
                print(f"📥 Загружен счётчик отзывов из GitHub ({GITHUB_REVIEWS_PATH}): {parsed['total']}")
                return parsed
    except Exception as err:
        print("⚠️ Ошибка чтения отзывов из GitHub:", err)
        return None


async def sync_reviews_to_github(state: dict) -> None:
    if not _github_enabled():
        return

    async with _github_sync_lock:
        url = f"https://api.github.com/repos/{GITHUB_REPO}/contents/{GITHUB_REVIEWS_PATH}"
        content_str = json.dumps(state, ensure_ascii=False, indent=2) + "\n"
        content_b64 = base64.b64encode(content_str.encode("utf-8")).decode("ascii")

        try:
            async with aiohttp.ClientSession() as session:
                sha: str | None = None
                async with session.get(
                    url,
                    headers=_github_headers(),
                    params={"ref": GITHUB_BRANCH},
                    timeout=aiohttp.ClientTimeout(total=15),
                ) as get_resp:
                    if get_resp.status == 200:
                        existing = await get_resp.json()
                        sha = existing.get("sha")
                    elif get_resp.status != 404:
                        err_text = await get_resp.text()
                        print(f"⚠️ GitHub SHA lookup {get_resp.status}: {err_text[:200]}")
                        return

                body: dict[str, str] = {
                    "message": f"Update reviews count: {state['total']}",
                    "content": content_b64,
                    "branch": GITHUB_BRANCH,
                }
                if sha:
                    body["sha"] = sha

                async with session.put(
                    url,
                    headers=_github_headers(),
                    json=body,
                    timeout=aiohttp.ClientTimeout(total=15),
                ) as put_resp:
                    if put_resp.status in (200, 201):
                        print(f"☁️ Обновлён файл {GITHUB_REVIEWS_PATH} на GitHub: {state['total']}")
                    else:
                        put_err = await put_resp.text()
                        print(f"⚠️ GitHub PUT {put_resp.status}: {put_err[:200]}")
        except Exception as err:
            print("⚠️ Ошибка записи отзывов в GitHub:", err)


def _schedule_github_sync() -> None:
    snapshot = dict(reviews_state)
    try:
        loop = asyncio.get_running_loop()
        loop.create_task(sync_reviews_to_github(snapshot))
    except RuntimeError:
        pass


reviews_state = load_local_reviews_state()


def sync_today_counter() -> None:
    today = _today_str()
    if reviews_state.get("today_date") != today:
        reviews_state["today_date"] = today
        reviews_state["today_count"] = 0
        save_local_reviews_state(reviews_state)
        _schedule_github_sync()


def add_review_count(delta: int = 1) -> dict:
    sync_today_counter()
    reviews_state["total"] = max(0, int(reviews_state.get("total", 0)) + delta)
    if delta > 0:
        reviews_state["today_count"] = max(0, int(reviews_state.get("today_count", 0)) + delta)
    save_local_reviews_state(reviews_state)
    _schedule_github_sync()
    return reviews_state


def set_review_total(new_total: int) -> dict:
    sync_today_counter()
    reviews_state["total"] = max(0, new_total)
    save_local_reviews_state(reviews_state)
    _schedule_github_sync()
    return reviews_state


def format_reviews_chat_message() -> str:
    sync_today_counter()
    return (
        f"⭐ Всего отзывов: <b>{reviews_state['total']}</b> "
        f"(сегодня: <b>{reviews_state['today_count']}</b>)"
    )


def is_count_query(text: str) -> bool:
    lower = text.lower().strip()
    if not lower or URL_PATTERN.search(text):
        return False
    return any(re.search(pattern, lower) for pattern in COUNT_QUERY_PATTERNS)


def normalize_for_spam(text: str) -> str:
    cleaned = re.sub(r"[\u200b-\u200f\ufeff]", "", text.lower())
    cleaned = cleaned.translate(OBFUSCATION_MAP)
    cleaned = re.sub(r"[^а-яёa-z0-9\s]+", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def collapse_letters(text: str) -> str:
    return re.sub(r"\s+", "", normalize_for_spam(text))


def check_spam(text: str, entities: list | None = None) -> bool:
    if URL_PATTERN.search(text):
        return True

    if entities and any(getattr(entity, "type", None) in ("text_link", "url") for entity in entities):
        return True

    # Любой хештег (#...) в сообщении обычного участника считаем рекламным/промо-маркером
    if HASHTAG_PATTERN.search(text):
        return True

    # Любое @упоминание, кроме разрешённого админа
    mentions = MENTION_PATTERN.findall(text)
    for username in mentions:
        if username.lower() != ALLOWED_USERNAME.lower():
            return True

    norm_text = normalize_for_spam(text)
    collapsed_text = collapse_letters(text)

    for word in AD_WORDS:
        norm_word = normalize_for_spam(word)
        collapsed_word = collapse_letters(word)
        if (norm_word and norm_word in norm_text) or (
            collapsed_word and collapsed_word in collapsed_text
        ):
            return True

    return False


def is_review(text: str, entities: list | None = None) -> bool:
    lower = text.lower().strip()
    if not lower:
        return False
    # Никогда не засчитываем как отзыв сообщения с признаками спама, ссылок, # и @
    if check_spam(text, entities):
        return False
    return any(re.search(pattern, lower) for pattern in REVIEW_PATTERNS)


def get_window_text(chat_id: int, user_id: int, current_text: str) -> str:
    now = time.monotonic()
    history = user_history[(chat_id, user_id)]

    while history and (now - history[0][0]) > WINDOW_MAX_SECONDS:
        history.popleft()

    history.append((now, current_text))
    return "\n".join(msg_text for _, msg_text in history)


async def delete_later(chat_id: int, message_id: int, delay: int) -> None:
    await asyncio.sleep(delay)
    try:
        await bot.delete_message(chat_id=chat_id, message_id=message_id)
    except Exception:
        pass


async def handle_health(request: web.Request) -> web.Response:
    return web.Response(text="OK")


async def start_web_server() -> web.AppRunner:
    app = web.Application()
    app.router.add_get("/", handle_health)
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.getenv("PORT", 10000))
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    print(f"🌍 Веб-сервер запущен на порту {port}")
    return runner


async def check_site_alive(session: aiohttp.ClientSession, url: str) -> tuple[bool, str]:
    try:
        async with session.get(url, timeout=aiohttp.ClientTimeout(total=15)) as resp:
            if 200 <= resp.status < 400:
                return True, f"HTTP {resp.status}"
            return False, f"HTTP {resp.status}"
    except asyncio.CancelledError:
        raise
    except Exception as error:
        return False, str(error)


async def auto_ping_loop(url: str, interval: int, retry_delay: int) -> None:
    site_was_down = False
    fail_streak = 0

    async with aiohttp.ClientSession() as session:
        while True:
            is_ok, info = await check_site_alive(session, url)

            if is_ok:
                if site_was_down:
                    print(
                        f"✅ Сайт {url} снова работает ({info}) после {fail_streak} "
                        f"неудачных попыток! Возвращаюсь к пингу раз в {interval // 60} мин."
                    )
                else:
                    print(f"🌐 Сайт {url} в норме ({info}). Следующий пинг через {interval} сек.")
                site_was_down = False
                fail_streak = 0
                await asyncio.sleep(interval)
            else:
                site_was_down = True
                fail_streak += 1
                print(
                    f"🚨 Сайт {url} недоступен ({info}). "
                    f"Попытка восстановления #{fail_streak} через {retry_delay} сек..."
                )
                await asyncio.sleep(retry_delay)


def _is_admin_user(message: Message) -> bool:
    if not message.from_user:
        return False
    if ADMIN_ID is not None and message.from_user.id == ADMIN_ID:
        return True
    return (message.from_user.username or "").lower() == ALLOWED_USERNAME.lower()


# 1. Команда /start в личных сообщениях
@dp.message(CommandStart())
async def cmd_start(message: Message):
    global ADMIN_ID

    if message.chat.type != ChatType.PRIVATE:
        return

    if _is_admin_user(message) and message.from_user:
        ADMIN_ID = message.from_user.id
        await message.answer(
            "🛡 <b>Здравствуйте! Я Number Store | AntiSpam.</b>\n\n"
            f"Админ-уведомления подключены (ID: <code>{ADMIN_ID}</code>).\n"
            "• Напиши <b>Отзыв</b> или <b>сколько отзывов</b> — покажу статистику.\n"
            "• Напиши <b>+отзыв</b> или <b>-отзыв</b> — изменить счётчик.\n"
            "• Команда <code>/set_reviews число</code> — задать точное число.",
            parse_mode="HTML",
        )
    else:
        await message.answer(
            "🛡 <b>Здравствуйте! Я Number Store | AntiSpam.</b>\n\n"
            "Я защищаю чаты от рекламы, ссылок и спама.",
            parse_mode="HTML",
        )


@dp.message(Command("reviews"))
async def cmd_reviews(message: Message):
    if message.chat.type != ChatType.PRIVATE or not _is_admin_user(message):
        return
    await message.answer(format_reviews_chat_message(), parse_mode="HTML")


@dp.message(Command("add_review"))
async def cmd_add_review(message: Message):
    if message.chat.type != ChatType.PRIVATE or not _is_admin_user(message):
        return
    add_review_count(1)
    await message.answer(f"✅ Засчитан +1 отзыв.\n\n{format_reviews_chat_message()}", parse_mode="HTML")


@dp.message(Command("del_review"))
async def cmd_del_review(message: Message):
    if message.chat.type != ChatType.PRIVATE or not _is_admin_user(message):
        return
    add_review_count(-1)
    await message.answer(f"➖ Убран 1 отзыв.\n\n{format_reviews_chat_message()}", parse_mode="HTML")


@dp.message(Command("set_reviews"))
async def cmd_set_reviews(message: Message):
    if message.chat.type != ChatType.PRIVATE or not _is_admin_user(message):
        return
    parts = (message.text or "").strip().split(maxsplit=1)
    if len(parts) < 2 or not parts[1].isdigit():
        await message.answer("Укажи число: <code>/set_reviews 55</code>", parse_mode="HTML")
        return
    set_review_total(int(parts[1]))
    await message.answer(f"💾 Счётчик обновлён.\n\n{format_reviews_chat_message()}", parse_mode="HTML")


# 2. Удаление системного сообщения «Number Store | AntiSpam исключил(а) ...»
@dp.message(F.left_chat_member)
async def delete_kick_service_message(message: Message):
    me = await bot.get_me()
    if message.from_user and message.from_user.id == me.id:
        try:
            await message.delete()
        except Exception:
            pass


# 3. Личные сообщения админа (не перехватываем команды с "/")
@dp.message(F.chat.type == ChatType.PRIVATE, ~F.text.startswith("/"))
async def private_admin_handler(message: Message):
    global ADMIN_ID
    if not _is_admin_user(message) or not message.from_user:
        return
    ADMIN_ID = message.from_user.id

    raw_text = (message.text or "").strip().lower()
    if raw_text in ("отзыв", "відгук", "сколько отзывов", "скільки відгуків"):
        await message.answer(format_reviews_chat_message(), parse_mode="HTML")
    elif raw_text in ("+отзыв", "+відгук"):
        add_review_count(1)
        await message.answer(f"✅ +1 отзыв засчитан.\n\n{format_reviews_chat_message()}", parse_mode="HTML")
    elif raw_text in ("-отзыв", "-відгук"):
        add_review_count(-1)
        await message.answer(f"➖ -1 отзыв убран.\n\n{format_reviews_chat_message()}", parse_mode="HTML")


# 4. Основной антиспам-фильтр и подсчёт отзывов прямо в группе
@dp.message()
async def anti_spam(message: Message):
    if message.chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
        return

    if not message.from_user:
        return

    parts: list[str] = []
    if message.text:
        parts.append(message.text)
    if message.caption:
        parts.append(message.caption)

    if message.forward_origin:
        origin_title = getattr(getattr(message.forward_origin, "chat", None), "title", None)
        origin_sender = getattr(message.forward_origin, "sender_user_name", None)
        if origin_title:
            parts.append(origin_title)
        if origin_sender:
            parts.append(origin_sender)

    text = "\n".join(parts).strip()

    if not text:
        return

    # Если написали "отзыв" / "сколько отзывов" — просто отвечаем в группе текущим числом
    if is_count_query(text):
        await message.answer(format_reviews_chat_message(), parse_mode="HTML")
        return

    member = await bot.get_chat_member(message.chat.id, message.from_user.id)

    # Администраторы не проверяются
    if member.status in ("creator", "administrator"):
        return

    entities = (message.entities or []) + (message.caption_entities or [])
    combined_text = get_window_text(message.chat.id, message.from_user.id, text)

    # 1) Сначала жёстко проверяем спам, #, @, ссылки и склейку сообщений
    if check_spam(text, entities) or check_spam(combined_text):
        user = message.from_user
        chat_title = html.escape(message.chat.title or "Без названия")
        user_name = html.escape(user.full_name)
        username_str = f"@{user.username}" if user.username else "нет username"
        logged_text = combined_text if check_spam(combined_text) and not check_spam(text, entities) else text
        safe_text = html.escape(logged_text)

        try:
            await message.delete()
            await bot.ban_chat_member(
                chat_id=message.chat.id,
                user_id=user.id,
            )
            user_history.pop((message.chat.id, user.id), None)

            if ADMIN_ID:
                try:
                    await bot.send_message(
                        chat_id=ADMIN_ID,
                        text=(
                            "🚨 <b>Заблокирован спамер</b>\n\n"
                            f"<b>Чат:</b> {chat_title}\n"
                            f"<b>Пользователь:</b> {user_name} ({username_str})\n"
                            f"<b>ID:</b> <code>{user.id}</code>\n\n"
                            f"<b>Отправленный текст:</b>\n<blockquote>{safe_text}</blockquote>"
                        ),
                        parse_mode="HTML",
                    )
                except Exception as log_error:
                    print("Не удалось отправить лог админу:", log_error)

            notice = await message.answer(
                "🚫 РЕКЛАМА ЗАПРЕЩЕНА!\n\n"
                f"Пользователь {user.full_name} "
                "заблокирован за рекламу."
            )
            asyncio.create_task(
                delete_later(message.chat.id, notice.message_id, DELETE_NOTICE_DELAY)
            )

        except Exception as error:
            print("Ошибка:", error)
        return

    # 2) Только если это точно не спам — проверяем, отзыв ли это
    if is_review(text, entities):
        add_review_count(1)
        thanks_msg = await message.answer("Спасибо за отзыв!\n\nSIMStore24Bot ❤️")
        asyncio.create_task(
            delete_later(message.chat.id, thanks_msg.message_id, DELETE_NOTICE_DELAY)
        )
        return


async def main():
    global reviews_state
    gh_state = await load_reviews_from_github()
    if gh_state is not None:
        reviews_state = gh_state
        save_local_reviews_state(reviews_state)
    elif _github_enabled():
        await sync_reviews_to_github(reviews_state)

    runner = await start_web_server()
    ping_task = asyncio.create_task(
        auto_ping_loop(PING_URL, PING_INTERVAL, RETRY_DELAY)
    )
    print("🛡 Number Store AntiSpam запущен!")
    try:
        await dp.start_polling(bot)
    finally:
        ping_task.cancel()
        await asyncio.gather(ping_task, return_exceptions=True)
        await runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main())
