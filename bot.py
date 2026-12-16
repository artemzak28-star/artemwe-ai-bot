import asyncio
import html
import os
import re

import aiohttp
from aiogram import Bot, Dispatcher, F
from aiogram.enums import ChatType
from aiogram.filters import CommandStart
from aiogram.types import Message

BOT_TOKEN = os.getenv("BOT_TOKEN", "ВСТАВЬ_ТОКЕН")
PING_URL = os.getenv("PING_URL", "https://artemwe-ai-bot.onrender.com/")
PING_INTERVAL = 300       # 5 минут
RETRY_DELAY = 5           # пауза между попытками пинга при ошибке
DELETE_NOTICE_DELAY = 5   # через сколько секунд удалять плашку о бане из чата

ALLOWED_USERNAME = "artemwesh"
# Можно указать свой числовой Telegram ID в env или прямо здесь (например, 123456789),
# чтобы логи приходили сразу даже до первого нажатия /start после перезапуска:
ADMIN_ID: int | None = int(os.getenv("ADMIN_ID")) if os.getenv("ADMIN_ID") else None

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

# Ссылки
URL_PATTERN = re.compile(
    r"(https?://|www\.|t\.me/|telegram\.me/|"
    r"(?<![@\w])[\w-]+\.(?:com|net|org|ru|ua|site|"
    r"online|info|biz|me|io|xyz)(?:/|\b))",
    re.IGNORECASE,
)

# Другие Telegram-упоминания
MENTION_PATTERN = re.compile(r"(?<![\w])@([a-zA-Z0-9_]{5,})")

# Запрещённые рекламные фразы
AD_WORDS = [
    # Подписки и каналы
    "подпишись",
    "подписывайся",
    "подписывайтесь",
    "подписаться",
    "подписка на канал",
    "вступай в канал",
    "вступайте в канал",
    "заходи в канал",
    "мой канал",
    "наш канал",
    "мой телеграм",
    "телеграм канал",
    "новый канал",
    # Реклама и продвижение
    "реклама",
    "рекламирую",
    "продвижение",
    "пиар",
    "пропиарь",
    "взаимный пиар",
    "рекламное сотрудничество",
    "предлагаю сотрудничество",
    # Продажи
    "покупай у меня",
    "покупайте у меня",
    "продаю номера",
    "продам номера",
    "купить у меня",
    "заказывайте у меня",
    "дешёвые номера",
    "дешевые номера",
    "лучшие цены",
    "принимаю заказы",
    # Заработок
    "заработок",
    "лёгкие деньги",
    "легкие деньги",
    "быстрый доход",
    "пассивный доход",
    "ищу партнёров",
    "ищу партнеров",
    "набор команды",
    # Накрутка
    "накрутка",
    "накручу подписчиков",
    "подписчики недорого",
    "лайки недорого",
    "просмотры недорого",
    # Призывы перейти
    "переходи по ссылке",
    "перейди по ссылке",
    "жми сюда",
    "нажми сюда",
    "ссылка в профиле",
    "пиши мне в личку",
    "пишите мне в личку",
    "пиши в лс",
    "пишите в лс",
    "всем в лс",
    "подробности в лс",
    # Другие
    "розыгрыш",
    "конкурс репостов",
    "бесплатные подарки",
    "промокод",
    "реферальная ссылка",
    "реферальная программа",
    "приглашаю в группу",
    "приглашаю в чат",
    "вступай в группу",
    "вступайте в группу",
]


def check_spam(text: str) -> bool:
    lower_text = text.lower()

    if URL_PATTERN.search(text):
        return True

    mentions = MENTION_PATTERN.findall(text)

    for username in mentions:
        if username.lower() != ALLOWED_USERNAME.lower():
            return True

    for word in AD_WORDS:
        if word in lower_text:
            return True

    return False


async def delete_later(chat_id: int, message_id: int, delay: int) -> None:
    await asyncio.sleep(delay)
    try:
        await bot.delete_message(chat_id=chat_id, message_id=message_id)
    except Exception:
        pass


async def ping_until_success(session: aiohttp.ClientSession, url: str) -> None:
    attempt = 0
    while True:
        attempt += 1
        try:
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=15)) as resp:
                if 200 <= resp.status < 400:
                    print(f"🌐 Пинг успешен ({resp.status}) с попытки #{attempt}: {url}")
                    return
                print(f"⚠️ Неуспешный статус {resp.status} (попытка #{attempt}) для {url}, пробую снова...")
        except asyncio.CancelledError:
            raise
        except Exception as error:
            print(f"⚠️ Не удалось зайти на {url} (попытка #{attempt}): {error}. Пробую снова...")

        await asyncio.sleep(RETRY_DELAY)


async def auto_ping_loop(url: str, interval: int) -> None:
    async with aiohttp.ClientSession() as session:
        while True:
            await ping_until_success(session, url)
            await asyncio.sleep(interval)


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

    text = message.text or message.caption or ""

    if not text:
        return

    entities = (message.entities or []) + (message.caption_entities or [])

    hidden_link = any(entity.type in ("text_link", "url") for entity in entities)

    if check_spam(text) or hidden_link:
        user = message.from_user
        chat_title = html.escape(message.chat.title or "Без названия")
        user_name = html.escape(user.full_name)
        username_str = f"@{user.username}" if user.username else "нет username"
        safe_text = html.escape(text)

        try:
            # Удаляем спам-сообщение нарушителя
            await message.delete()

            # Баним нарушителя
            await bot.ban_chat_member(
                chat_id=message.chat.id,
                user_id=user.id,
            )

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
    ping_task = asyncio.create_task(auto_ping_loop(PING_URL, PING_INTERVAL))
    print("🛡 Number Store AntiSpam запущен!")
    try:
        await dp.start_polling(bot)
    finally:
        ping_task.cancel()
        await asyncio.gather(ping_task, return_exceptions=True)


if __name__ == "__main__":
    asyncio.run(main())
