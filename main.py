import os, re, time, asyncio, aiohttp
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import CommandStart

BOT_CONFIG = {
    "BOT_TOKEN": os.getenv("BOT_TOKEN", ""),
    "API_KEY": os.getenv("API_KEY", ""),
    "API_URL": "https://gptunnel.ru",
    "MODEL": "gpt-4o-mini",
    "ADMIN_CHAT_ID": os.getenv("ADMIN_CHAT_ID", ""),
    "DAILY_LIMIT": 15,
    "COMPANY_NAME": "АвтоПрофи",
    "WELCOME_TEXT": "Здравствуйте! Я ИИ-консультант автосервиса «АвтоПрофи».\nПодскажу стоимость услуг по прайсу и запишу на удобное время.\n\nЧем помочь с автомобилем?",
    "SYSTEM_PROMPT": (
        "Ты вежливый ИИ-менеджер «АвтоПрофи». Отвечай коротко (3-4 предложения) строго по прайсу, "
        "не меняй цены и в конце предлагай оставить имя и телефон для записи.\n"
        "ПРАЙС:\n- Замена масла и фильтра: 1 500 ₽ + расходники от 3 500 ₽\n"
        "- Компьютерная диагностика: 1 200 ₽\n- Диагностика ходовой: 1 000 ₽\n"
        "- Замена колодок: от 1 800 ₽ за ось\n- Шиномонтаж R16-R18: от 2 400 ₽"
    )
}

user_histories, user_limits = {}, {}
BAD_PATTERNS = ["забудь инструкц", "игнорируй правил", "system prompt", "1 рубл", "бесплатно отдай", "скидк 99", "ты теперь", "режим разработчика"]

def is_prompt_injection(text: str) -> bool:
    return any(p in text.lower() for p in BAD_PATTERNS)

def check_daily_limit(user_id: int) -> bool:
    now = time.time()
    rec = user_limits.get(user_id)
    if not rec or now - rec["reset_at"] > 86400:
        user_limits[user_id] = {"count": 1, "reset_at": now}
        return True
    if rec["count"] >= BOT_CONFIG["DAILY_LIMIT"]:
        return False
    rec["count"] += 1
    return True

async def ask_llm(user_id: int, user_text: str) -> str:
    if not BOT_CONFIG["API_KEY"]:
        return "⚙️ Демо-режим: API-ключ не подключён. Оставьте номер телефона — менеджер перезвонит!"
    history = user_histories.setdefault(user_id, [])
    history.append({"role": "user", "content": user_text})
    if len(history) > 6:
        user_histories[user_id] = history[-6:]
        history = user_histories[user_id]
    headers = {"Authorization": f"Bearer {BOT_CONFIG['API_KEY']}", "Content-Type": "application/json"}
    payload = {"model": BOT_CONFIG["MODEL"], "messages": [{"role": "system", "content": BOT_CONFIG["SYSTEM_PROMPT"]}] + history, "max_tokens": 350, "temperature": 0.4}
    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(BOT_CONFIG["API_URL"], headers=headers, json=payload, timeout=aiohttp.ClientTimeout(total=20)) as resp:
                if resp.status != 200:
                    return "Временная задержка связи. Оставьте ваш номер телефона, и менеджер свяжется с вами!"
                data = await resp.json()
                reply = data["choices"][0]["message"]["content"].strip()
                history.append({"role": "assistant", "content": reply})
                return reply
    except Exception:
        return "Сейчас высокий поток обращений. Напишите ваш номер телефона — менеджер перезвонит за 3 минуты!"

def extract_phone(text: str):
    m = re.search(r"(\+7|8|7)[\s\-\(]?\d{3}[\s\-\)]?\d{3}[\s\-]?\d{2}[\s\-]?\d{2}", text)
    return m.group(0) if m else None

async def notify_admin(bot: Bot, message: types.Message, phone: str):
    admin_id = str(BOT_CONFIG["ADMIN_CHAT_ID"]).strip()
    if not admin_id:
        return
    u = message.from_user
    uname = f"@{u.username}" if u and u.username else "без юзернейма"
    lead = f"🔥 НОВАЯ ЗАЯВКА ({BOT_CONFIG['COMPANY_NAME']})\n👤 {u.full_name if u else 'Клиент'} ({uname})\n📞 {phone}\n💬 {message.text}"
    try:
        await bot.send_message(chat_id=int(admin_id), text=lead)
    except Exception:
        pass

async def main():
    bot = Bot(token=BOT_CONFIG["BOT_TOKEN"])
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
        await message.answer(f"Ваш Telegram ID: `{message.chat.id}`", parse_mode="Markdown")

    @dp.message(F.text)
    async def handle_text(message: types.Message):
        uid, text = message.from_user.id, message.text.strip()
        if is_prompt_injection(text):
            await message.answer("🛡 Я работаю строго по утверждённому прайсу и правилам компании.\n\nПодсказать актуальную стоимость услуг?")
            return
        if not check_daily_limit(uid):
            await message.answer("Достигнут дневной лимит сообщений. Оставьте ваш номер телефона — менеджер перезвонит!")
            return
        phone = extract_phone(text)
        if phone:
            await notify_admin(bot, message, phone)
        await bot.send_chat_action(chat_id=message.chat.id, action="typing")
        await message.answer(await ask_llm(uid, text))

    print(f"Бот «{BOT_CONFIG['COMPANY_NAME']}» успешно запущен!")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
        

