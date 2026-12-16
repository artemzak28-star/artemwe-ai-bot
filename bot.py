
import asyncio
import re

from aiogram import Bot, Dispatcher
from aiogram.types import Message
from aiogram.enums import ChatType

# Токен от BotFather
BOT_TOKEN = "ВСТАВЬ_СЮДА_ТОКЕН"

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

# Разрешённое упоминание
ALLOWED_USERNAME = "artemwesh"

# Поиск ссылок
URL_PATTERN = re.compile(
    r"(https?://|www\.|t\.me/|telegram\.me/|"
    r"(?<![@\w])[\w-]+\.(?:com|net|org|ru|ua|site|"
    r"online|info|biz|me|io|xyz)(?:/|\b))",
    re.IGNORECASE
)

# Другие упоминания Telegram
MENTION_PATTERN = re.compile(
    r"(?<![\w])@([a-zA-Z0-9_]{5,})"
)

# Рекламные фразы
AD_WORDS = [
    "подписывайтесь",
    "вступайте в канал",
    "мой канал",
    "наш канал",
    "реклама",
    "накрутка",
    "заработок",
    "переходи по ссылке",
    "купить подписчиков",
    "продвижение канала"
]


def check_spam(text):
    if URL_PATTERN.search(text):
        return True

    mentions = MENTION_PATTERN.findall(text)

    for username in mentions:
        if username.lower() != ALLOWED_USERNAME:
            return True

    lower_text = text.lower()

    for word in AD_WORDS:
        if word in lower_text:
            return True

    return False


@dp.message()
async def anti_spam(message: Message):

    if message.chat.type not in (
        ChatType.GROUP,
        ChatType.SUPERGROUP
    ):
        return

    if not message.from_user:
        return

    # Не проверяем администраторов
    member = await bot.get_chat_member(
        message.chat.id,
        message.from_user.id
    )

    if member.status in ("creator", "administrator"):
        return

    text = message.text or message.caption or ""

    if not text:
        return

    # Проверяем скрытые ссылки
    entities = (
        message.entities or []
    ) + (
        message.caption_entities or []
    )

    hidden_link = any(
        entity.type in ("text_link", "url")
        for entity in entities
    )

    if check_spam(text) or hidden_link:

        try:
            await message.delete()

            await bot.ban_chat_member(
                chat_id=message.chat.id,
                user_id=message.from_user.id
            )

            await message.answer(
                "🚫 РЕКЛАМА ЗАПРЕЩЕНА!\n\n"
                f"Пользователь {message.from_user.full_name} "
                "заблокирован."
            )

        except Exception as error:
            print("Ошибка:", error)


async def main():
    print("🛡 Number Store AntiSpam запущен!")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
