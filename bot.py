import asyncio
import os
import re

import aiohttp
from aiogram import Bot, Dispatcher
from aiogram.enums import ChatType
from aiogram.types import Message

BOT_TOKEN = os.getenv("BOT_TOKEN", "ВСТАВЬ_ТОКЕН")
PING_URL = os.getenv("PING_URL", "https://artemwe-ai-bot.onrender.com/")
PING_INTERVAL = 300  # 5 минут
RETRY_DELAY = 5      # пауза между попытками, если сайт не ответил

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

ALLOWED_USERNAME = "artemwesh"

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
        if username.lower() != ALLOWED_USERNAME:
            return True

    for word in AD_WORDS:
        if word in lower_text:
            return True

    return False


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
        try:
            await message.delete()

            await bot.ban_chat_member(
                chat_id=message.chat.id,
                user_id=message.from_user.id,
            )

            await message.answer(
                "🚫 РЕКЛАМА ЗАПРЕЩЕНА!\n\n"
                f"Пользователь {message.from_user.full_name} "
                "заблокирован за рекламу."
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
