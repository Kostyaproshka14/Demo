import os, re, time, asyncio, aiohttp
from aiohttp import web
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import CommandStart
from aiogram.types import ReplyKeyboardMarkup, KeyboardButton, WebAppInfo

BOT_CONFIG = {
    "BOT_TOKEN": os.getenv("BOT_TOKEN", ""),
    "API_KEY": os.getenv("API_KEY", ""),
    "API_URL": "https://gptunnel.ru" + "/v1/chat/completions",
    "MODEL": "gpt-4o-mini",
    "ADMIN_CHAT_ID": os.getenv("ADMIN_CHAT_ID", ""),
    "DAILY_LIMIT": 20,
    "WEBAPP_URL": "https://kostyaproshka14." + "github.io/Demo/"
}

NICHES = {
    "auto": {
        "name": "СТО «АвтоПрофи»",
        "welcome": "🔧 Режим: Автосервис «АвтоПрофи»\nПодскажу точную цену по прайсу и запишу на подъёмник. Чем помочь с авто?",
        "prompt": "Ты ИИ-менеджер СТО «АвтоПрофи». Отвечай коротко (3-4 предложения) строго по прайсу, не меняй цены и в конце предлагай оставить имя и телефон для записи.\nПРАЙС: Замена масла — 1 500 ₽ + расходники от 3 500 ₽; Диагностика ходовой — 1 000 ₽; Комп. диагностика — 1 200 ₽; Замена колодок — от 1 800 ₽; Шиномонтаж R16-R18 — от 2 400 ₽."
    },
    "furniture": {
        "name": "Фабрика «УютМебель»",
        "welcome": "🛋 Режим: Мебельная фабрика «УютМебель»\nРассчитаю стоимость кухни или шкафа по размерам и запишу на бесплатный замер. Что планируете заказать?",
        "prompt": "Ты ИИ-дизайнер «УютМебель». Отвечай коротко по прайсу, веди клиента к бесплатному замеру по телефону.\nПРАЙС: Кухни на заказ — от 38 000 ₽/пог.м (срок 14-21 день); Шкафы-купе — от 42 000 ₽; Замер и 3D-проект — бесплатно."
    },
    "clinic": {
        "name": "Стоматология «ДентаПлюс»",
        "welcome": "🦷 Режим: Клиника «ДентаПлюс»\nПодскажу стоимость лечения и гигиены и запишу к врачу без очереди. Какой вопрос вас интересует?",
        "prompt": "Ты администратор стоматологии «ДентаПлюс». Отвечай вежливо и коротко по прайсу, бери имя и телефон для записи.\nПРАЙС: Консультация — бесплатно; Профгигиена — 4 500 ₽; Лечение кариеса — от 5 500 ₽; Имплантация — от 32 000 ₽."
    }
}

user_histories, user_limits, user_niches = {}, {}, {}
BAD_PATTERNS = ["забудь инструкц", "игнорируй правил", "system prompt", "1 рубл", "бесплатно отдай", "скидк 99", "ты теперь", "режим разработчика"]

def get_main_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="💰 Прайс и услуги"), KeyboardButton(text="📅 Записаться")],
            [KeyboardButton(text="🔧 Авто"), KeyboardButton(text="🛋 Мебель"), KeyboardButton(text="🦷 Клиника")],
            [KeyboardButton(text="🌐 Открыть веб-витрину", web_app=WebAppInfo(url=BOT_CONFIG["WEBAPP_URL"]))]
        ],
        resize_keyboard=True
    )

def is_prompt_injection(text: str) -> bool:
    return any(p in text.lower() for p in BAD_PATTERNS)

def check_daily_limit(uid: int) -> bool:
    now = time.time()
    rec = user_limits.get(uid)
    if not rec or now - rec["reset_at"] > 86400:
        user_limits[uid] = {"count": 1, "reset_at": now}
        return True
    if rec["count"] >= BOT_CONFIG["DAILY_LIMIT"]:
        return False
    rec["count"] += 1
    return True

async def ask_llm(uid: int, text: str) -> str:
    niche = NICHES[user_niches.get(uid, "auto")]
    if not BOT_CONFIG["API_KEY"]:
        return "⚙️ Демо-режим: ключ API не задан. Оставьте телефон — менеджер свяжется с вами!"
    hist = user_histories.setdefault(uid, [])
    hist.append({"role": "user", "content": text})
    if len(hist) > 6:
        user_histories[uid] = hist[-6:]
        hist = user_histories[uid]
    headers = {"Authorization": f"Bearer {BOT_CONFIG['API_KEY']}", "Content-Type": "application/json"}
    payload = {"model": BOT_CONFIG["MODEL"], "messages": [{"role": "system", "content": niche["prompt"]}] + hist, "max_tokens": 350, "temperature": 0.4}
    try:
        async with aiohttp.ClientSession() as s:
            async with s.post(BOT_CONFIG["API_URL"], headers=headers, json=payload, timeout=aiohttp.ClientTimeout(total=20)) as r:
                if r.status != 200:
                    return "Временная задержка связи. Оставьте ваш номер телефона — менеджер перезвонит!"
                data = await r.json()
                reply = data["choices"][0]["message"]["content"].strip()
                hist.append({"role": "assistant", "content": reply})
                return reply
    except Exception:
        return "Сейчас высокий поток обращений. Оставьте ваш телефон — менеджер свяжется за 3 минуты!"

async def notify_admin(bot: Bot, msg: types.Message, phone: str, niche_name: str):
    aid = str(BOT_CONFIG["ADMIN_CHAT_ID"]).strip()
    if not aid:
        return
    u = msg.from_user
    lead = f"🔥 ЗАЯВКА ({niche_name})\n👤 {u.full_name if u else 'Клиент'} (@{u.username or 'нет'})\n📞 {phone}\n💬 {msg.text}"
    try:
        await bot.send_message(chat_id=int(aid), text=lead)
    except Exception:
        pass

async def handle_web_chat(request):
    headers = {
        "Access-Control-Allow-Origin": "*",
        "Access-Control-Allow-Methods": "POST, OPTIONS",
        "Access-Control-Allow-Headers": "Content-Type"
    }
    if request.method == "OPTIONS":
        return web.Response(headers=headers)
    data = await request.json()
    niche = data.get("niche", "auto")
    text = str(data.get("text", "")).strip()
    user_niches[999999] = niche
    reply = await ask_llm(999999, text)
    return web.json_response({"reply": reply}, headers=headers)

async def start_dummy_server():
    app = web.Application()
    app.router.add_get("/", lambda r: web.Response(text="Bot is running!"))
    app.router.add_route("*", "/chat", handle_web_chat)
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.getenv("PORT", 10000))
    await web.TCPSite(runner, "0.0.0.0", port).start()
    

async def main():
    await start_dummy_server()
    bot = Bot(token=BOT_CONFIG["BOT_TOKEN"])
    dp = Dispatcher()

    @dp.message(CommandStart())
    async def cmd_start(m: types.Message):
        uid = m.from_user.id
        user_niches[uid] = "auto"
        user_histories.pop(uid, None)
        await m.answer(
            "👋 Привет! Это живое демо ИИ-консультанта 24/7 для бизнеса.\n"
            "Выберите нишу кнопками ниже или сразу задайте любой вопрос:\n\n" + NICHES["auto"]["welcome"],
            reply_markup=get_main_kb()
        )

    @dp.message(F.text.in_({"🔧 Авто", "🛋 Мебель", "🦷 Клиника"}))
    async def switch_niche(m: types.Message):
        uid = m.from_user.id
        mapping = {"🔧 Авто": "auto", "🛋 Мебель": "furniture", "🦷 Клиника": "clinic"}
        key = mapping[m.text]
        user_niches[uid] = key
        user_histories.pop(uid, None)
        await m.answer(NICHES[key]["welcome"], reply_markup=get_main_kb())

    @dp.message(F.text == "/id")
    async def cmd_id(m: types.Message):
        await m.answer(f"Ваш ID: `{m.chat.id}`", parse_mode="Markdown")

    @dp.message(F.text)
    async def handle_text(m: types.Message):
        uid, text = m.from_user.id, m.text.strip()
        if is_prompt_injection(text):
            await m.answer("🛡 Система защиты: я работаю строго по утверждённому прайсу. Изменить условия через чат невозможно.")
            return
        if not check_daily_limit(uid):
            await m.answer("Достигнут дневной лимит сообщений. Оставьте телефон — менеджер перезвонит!")
            return
        phone_m = re.search(r"(\+7|8|7)[\s\-\(]?\d{3}[\s\-\)]?\d{3}[\s\-]?\d{2}[\s\-]?\d{2}", text)
        if phone_m:
            await notify_admin(bot, m, phone_m.group(0), NICHES[user_niches.get(uid, "auto")]["name"])
        await bot.send_chat_action(chat_id=m.chat.id, action="typing")
        await m.answer(await ask_llm(uid, text), reply_markup=get_main_kb())

    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
                
        

