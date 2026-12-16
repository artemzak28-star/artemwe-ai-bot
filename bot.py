import asyncio
from collections import defaultdict, deque
import html
import os
import re
import time

import aiohttp
from aiohttp import web
from aiogram import Bot, Dispatcher, F
from aiogram.enums import ChatType
from aiogram.filters import CommandStart
from aiogram.types import Message

BOT_TOKEN = os.getenv("BOT_TOKEN", "ВСТАВЬ_ТОКЕН")
PING_URL = os.getenv("PING_URL", "https://artemwe-ai-bot.onrender.com/")
PING_INTERVAL = 300       # 5 минут — пока сайт работает
RETRY_DELAY = 5           # 5 сек — пока сайт упал, пробиваем до восстановления
DELETE_NOTICE_DELAY = 5   # через сколько секунд удалять плашку о бане из чата

# Настройки склейки сообщений для ловли рекламы по частям
WINDOW_MAX_MESSAGES = 6   # сколько последних сообщений пользователя учитывать
WINDOW_MAX_SECONDS = 90   # в пределах скольких секунд склеивать сообщения

ALLOWED_USERNAME = "artemwesh"
ADMIN_ID: int | None = int(os.getenv("ADMIN_ID")) if os.getenv("ADMIN_ID") else None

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

# Другие Telegram-упоминания
MENTION_PATTERN = re.compile(r"(?<![\w])@([a-zA-Z0-9_]{5,})")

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


def normalize_for_spam(text: str) -> str:
    # Убираем невидимые символы и переводим в нижний регистр
    cleaned = re.sub(r"[\u200b-\u200f\ufeff]", "", text.lower())
    cleaned = cleaned.translate(OBFUSCATION_MAP)
    # Оставляем только буквы, цифры и пробелы
    cleaned = re.sub(r"[^а-яёa-z0-9\s]+", " ", cleaned)
    # Сжимаем множественные пробелы
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def collapse_letters(text: str) -> str:
    # Склеивает разбитые пробелами буквы вроде "п о д п и ш и с ь" -> "подпишись"
    return re.sub(r"\s+", "", normalize_for_spam(text))


def check_spam(text: str) -> bool:
    if URL_PATTERN.search(text):
        return True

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


def get_window_text(chat_id: int, user_id: int, current_text: str) -> str:
    now = time.monotonic()
    history = user_history[(chat_id, user_id)]

    # Удаляем старые сообщения за пределами WINDOW_MAX_SECONDS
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


# 1. Команда /start в личных сообщениях
@dp.message(CommandStart())
async def cmd_start(message: Message):
    global ADMIN_ID

    if message.chat.type != ChatType.PRIVATE:
        return

    is_owner = (
        message.from_user
        and (message.from_user.username or "").lower() == ALLOWED_USERNAME.lower()
    )

    if is_owner:
        ADMIN_ID = message.from_user.id
        await message.answer(
            "🛡 <b>Здравствуйте! Я Number Store | AntiSpam.</b>\n\n"
            f"Админ-уведомления подключены (ID: <code>{ADMIN_ID}</code>).\n"
            "Сюда я буду присылать текст сообщений всех заблокированных пользователей.",
            parse_mode="HTML",
        )
    else:
        await message.answer(
            "🛡 <b>Здравствуйте! Я Number Store | AntiSpam.</b>\n\n"
            "Я защищаю чаты от рекламы, ссылок и спама.",
            parse_mode="HTML",
        )


# 2. Удаление системного сообщения «Number Store | AntiSpam исключил(а) ...»
@dp.message(F.left_chat_member)
async def delete_kick_service_message(message: Message):
    me = await bot.get_me()
    if message.from_user and message.from_user.id == me.id:
        try:
            await message.delete()
        except Exception:
            pass


# 3. Основной антиспам-фильтр
@dp.message()
async def anti_spam(message: Message):
    if message.chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
        return

    if not message.from_user:
        return

    member = await bot.get_chat_member(message.chat.id, message.from_user.id)

    # Администраторы не проверяются
    if member.status in ("creator", "administrator"):
        return

    parts: list[str] = []
    if message.text:
        parts.append(message.text)
    if message.caption:
        parts.append(message.caption)

    # Если сообщение переслано из канала/чата, добавляем название источника для проверки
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

    entities = (message.entities or []) + (message.caption_entities or [])

    hidden_link = any(entity.type in ("text_link", "url") for entity in entities)
    combined_text = get_window_text(message.chat.id, message.from_user.id, text)

    if check_spam(text) or check_spam(combined_text) or hidden_link:
        user = message.from_user
        chat_title = html.escape(message.chat.title or "Без названия")
        user_name = html.escape(user.full_name)
        username_str = f"@{user.username}" if user.username else "нет username"
        logged_text = combined_text if check_spam(combined_text) and not check_spam(text) else text
        safe_text = html.escape(logged_text)

        try:
            # Удаляем спам-сообщение нарушителя
            await message.delete()

            # Баним нарушителя
            await bot.ban_chat_member(
                chat_id=message.chat.id,
                user_id=user.id,
            )

            # Очищаем историю пользователя после бана
            user_history.pop((message.chat.id, user.id), None)

            # Отправляем лог тебе в личку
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

            # Временное уведомление в группу (удалится через DELETE_NOTICE_DELAY сек)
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


async def main():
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
