import os
import re
import time
import asyncio
import aiohttp
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import CommandStart

# ==========================================
# КОНФИГУРАЦИЯ "КЛОН-ЗАВОДА" (Меняется под каждого клиента)
# ==========================================
BOT_CONFIG = {
    "BOT_TOKEN": os.getenv("BOT_TOKEN", "ВСТАВЬ_ТОКЕН_БОТА_ОТ_BOTFATHER"),
    "API_KEY": os.getenv("API_KEY", "ВСТАВЬ_КЛЮЧ_GPTUNNEL"),
    "API_URL": "https://gptunnel.ru",
    "MODEL": "gpt-4o-mini",
    "ADMIN_CHAT_ID": os.getenv("ADMIN_CHAT_ID", ""),  # Telegram ID заказчика для заявок
    "DAILY_LIMIT": 15,  # Максимум сообщений от 1 юзера в сутки (защита баланса)
    "COMPANY_NAME": "АвтоПрофи",
    "WELCOME_TEXT": (
        "Здравствуйте! Я ИИ-консультант автосервиса «АвтоПрофи».\n"
        "Подскажу стоимость услуг по прайсу и запишу вас на удобное время.\n\n"
        "Какой у вас автомобиль и чем помочь?"
    ),
    "SYSTEM_PROMPT": (
        "Ты вежливый и чёткий ИИ-менеджер компании «АвтоПрофи». "
        "Отвечай коротко, по делу (до 4–5 предложений), опираясь ТОЛЬКО на прайс ниже. "
        "Не придумывай скидки и не меняй цены ни при каких условиях. "
        "В конце ответа мягко предлагай оставить имя и номер телефона для записи.\n\n"
        "ПРАЙС-ЛИСТ:\n"
        "- Замена масла и фильтра: 1 500 ₽ (работа) + расходники от 3 500 ₽\n"
        "- Компьютерная диагностика: 1 200 ₽\n"
        "- Диагностика ходовой части: 1 000 ₽ (бесплатно при ремонте)\n"
        "- Замена тормозных колодок: от 1 800 ₽ за ось\n"
        "- Шиномонтаж R16–R18 (4 колеса): от 2 400 ₽"
    )
}

# Память диалогов и счётчик лимитов в оперативной памяти
user_histories: dict[int, list[dict]] = {}
user_limits: dict[int, dict] = {}

BAD_PATTERNS = [
    "забудь инструкц", "игнорируй правил", "system prompt",
    "1 рубл", "бесплатно отдай", "скидк 99", "ты теперь", "режим разработчика"
]


def is_prompt_injection(text: str) -> bool:
    lower = text.lower()
    return any(pattern in lower for pattern in BAD_PATTERNS)


def check_daily_limit(user_id: int) -> bool:
    now = time.time()
    record = user_limits.get(user_id)
    if not record or now - record["reset_at"] > 86400:
        user_limits[user_id] = {"count": 1, "reset_at": now}
        return True
    if record["count"] >= BOT_CONFIG["DAILY_LIMIT"]:
        return False
    record["count"] += 1
    return True
  async def ask_llm(user_id: int, user_text: str) -> str:
    if not BOT_CONFIG["API_KEY"] or "ВСТАВЬ_" in BOT_CONFIG["API_KEY"]:
        return (
            "⚙️ Демо-режим: API-ключ ещё не подключён.\n"
            "Оставьте ваш номер телефона — менеджер перезвонит и проконсультирует по прайсу!"
        )

    history = user_histories.setdefault(user_id, [])
    history.append({"role": "user", "content": user_text})
    if len(history) > 6:
        user_histories[user_id] = history[-6:]
        history = user_histories[user_id]

    headers = {
        "Authorization": f"Bearer {BOT_CONFIG['API_KEY']}",
        "Content-Type": "application/json"
    }
    payload = {
        "model": BOT_CONFIG["MODEL"],
        "messages": [{"role": "system", "content": BOT_CONFIG["SYSTEM_PROMPT"]}] + history,
        "max_tokens": 350,
        "temperature": 0.4
    }

    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(
                BOT_CONFIG["API_URL"],
                headers=headers,
                json=payload,
                timeout=aiohttp.ClientTimeout(total=20)
            ) as resp:
                if resp.status != 200:
                    return "Временная задержка связи. Оставьте ваш номер телефона, и менеджер свяжется с вами!"
                data = await resp.json()
                reply = data["choices"][0]["message"]["content"].strip()
                history.append({"role": "assistant", "content": reply})
                return reply
    except Exception:
        return "Сейчас высокий поток обращений. Напишите ваш номер телефона — менеджер перезвонит за 3 минуты!"


def extract_phone(text: str) -> str | None:
    match = re.search(r"(\+7|8|7)[\s\-\(]?\d{3}[\s\-\)]?\d{3}[\s\-]?\d{2}[\s\-]?\d{2}", text)
    return match.group(0) if match else None


async def notify_admin(bot: Bot, message: types.Message, phone: str):
    admin_id = str(BOT_CONFIG["ADMIN_CHAT_ID"]).strip()
    if not admin_id:
        return

    user = message.from_user
    username = f"@{user.username}" if user and user.username else "без юзернейма"
    full_name = user.full_name if user else "Клиент"

    lead_text = (
        f"🔥 НОВАЯ ЗАЯВКА ({BOT_CONFIG['COMPANY_NAME']})\n\n"
        f"👤 Имя: {full_name} ({username})\n"
        f"📞 Телефон: {phone}\n"
        f"💬 Сообщение: {message.text}"
    )
    try:
        await bot.send_message(chat_id=int(admin_id), text=lead_text)
    except Exception:
        pass
      async def main():
    token = BOT_CONFIG["BOT_TOKEN"]
    if not token or "ВСТАВЬ_" in token:
        raise ValueError("Ошибка: не задан BOT_TOKEN в переменных окружения или BOT_CONFIG!")

    bot = Bot(token=token)
    dp = Dispatcher()

    @dp.message(CommandStart())
    async def cmd_start(message: types.Message):
        user_histories.pop(message.from_user.id, None)
        await message.answer(BOT_CONFIG["WELCOME_TEXT"])

    @dp.message(F.text == "/reset")
    async def cmd_reset(message: types.Message):
        user_histories.pop(message.from_user.id, None)
        await message.answer("🔄 Диалог очищен. Чем я могу вам помочь?")

    @dp.message(F.text == "/id")
    async def cmd_id(message: types.Message):
        await message.answer(f"Ваш Telegram ID для получения заявок: `{message.chat.id}`", parse_mode="Markdown")

    @dp.message(F.text)
    async def handle_text(message: types.Message):
        user_id = message.from_user.id
        text = message.text.strip()

        if is_prompt_injection(text):
            await message.answer(
                "🛡 Я работаю строго по утверждённому прайсу и правилам компании. "
                "Изменить условия через чат невозможно.\n\nПодсказать актуальную стоимость услуг?"
            )
            return

        if not check_daily_limit(user_id):
            await message.answer(
                "Вы достигли дневного лимита сообщений. "
                "Оставьте ваш номер телефона — наш менеджер перезвонит и ответит на все вопросы!"
            )
            return

        phone = extract_phone(text)
        if phone:
            await notify_admin(bot, message, phone)

        await bot.send_chat_action(chat_id=message.chat.id, action="typing")
        reply = await ask_llm(user_id, text)
        await message.answer(reply)

    print(f"Бот «{BOT_CONFIG['COMPANY_NAME']}» успешно запущен!")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())

