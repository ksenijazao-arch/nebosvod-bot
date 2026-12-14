"""
Небосвод, бот для индивидуального натального разбора.

Запуск:
    pip install -r requirements.txt
    export BOT_TOKEN="ваш_токен_от_BotFather"
    python bot.py

Как это работает:
    /start -> дата рождения -> время (можно пропустить) -> город (можно пропустить)
    -> бот присылает разбор по восьми точкам карты
    -> кнопка "Узнать важные даты" присылает прогноз на два года по Юпитеру и Сатурну
"""
import asyncio
import base64
import hashlib
import hmac
import json
import logging
import os
import random
import re
import threading
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer

import psycopg2

from telegram import ForceReply, InlineKeyboardButton, InlineKeyboardMarkup, MenuButtonWebApp, ReplyKeyboardMarkup, ReplyKeyboardRemove, Update, WebAppInfo
from telegram.ext import (
    Application, ApplicationHandlerStop, CallbackQueryHandler, CommandHandler, ContextTypes,
    ConversationHandler, MessageHandler, TypeHandler, filters,
)

import astro_calc as ac
import content as ct
import content_extended as ct2
import gauge
import wheel
import cards
import daily
import venus_retro
import navaratri
import retention
import channel_content
import oracle
import special_days
import matrix
import forecast2027
import forecast2027_life
import forecast2027_pdf

DATABASE_URL = os.environ.get("DATABASE_URL")
BROADCAST_PASSWORD = os.environ.get("BROADCAST_PASSWORD", "")
YOOKASSA_SHOP_ID = os.environ.get("YOOKASSA_SHOP_ID", "")
YOOKASSA_SECRET_KEY = os.environ.get("YOOKASSA_SECRET_KEY", "")

_BASE_PRICE = {"venus_retro": 249, "tomorrow": 100, "compat": 199, "numerology": 99, "money_ritual": 99, "extended_natal": 249, "compat_numerology": 129, "compat_month": 149, "matrix": 149}
# Акция на личный прогноз 2027: 500 ₽ до конца 16 декабря 2026 (по Москве), потом 790 ₽
FORECAST27_PROMO_UNTIL = datetime(2026, 12, 16, 20, 59, tzinfo=timezone.utc)
FORECAST27_FULL_PRICE = 790
FORECAST27_PROMO_PRICE = 500


class _PriceDict(dict):
    def __getitem__(self, k):
        if k == "forecast2027":
            return FORECAST27_PROMO_PRICE if datetime.now(timezone.utc) <= FORECAST27_PROMO_UNTIL else FORECAST27_FULL_PRICE
        return super().__getitem__(k)

    def get(self, k, default=None):
        try:
            return self[k]
        except KeyError:
            return default


def forecast27_label():
    if datetime.now(timezone.utc) <= FORECAST27_PROMO_UNTIL:
        return f"{FORECAST27_PROMO_PRICE} ₽ вместо {FORECAST27_FULL_PRICE}, до 16 декабря"
    return f"{FORECAST27_FULL_PRICE} ₽"


FEATURE_PRICE = _PriceDict(_BASE_PRICE)
FEATURE_LABEL = {"venus_retro": "персональный разбор ретроградной Венеры", "tomorrow": "«Что ждёт меня завтра» на сутки", "compat": "разбор совместимости", "numerology": "число жизненного пути", "money_ritual": "денежный ритуал по карте", "extended_natal": "расширенный разбор натальной карты", "compat_numerology": "числовая формула пары", "compat_month": "прогноз на месяц для пары", "matrix": "матрица судьбы", "forecast2027": "личный прогноз на 2027 год (PDF)"}


ct.FEATURE_PITCH["venus_retro"] = (
    "💗 Ваша ретроградная Венера — разбор именно по вашей карте, а не по знаку.\n\n"
    "Что вы получите:\n"
    "• в какой сфере вашей жизни пройдёт пересмотр любви и денег и что именно может вернуться;\n"
    "• какие ваши личные планеты заденет Венера — с точными датами ваших острых дней;\n"
    "• взгляд джйотиш: что сдвинется в ноябре, когда Венера уйдёт в знак падения, и как это связано с вашим большим периодом жизни;\n"
    "• план по фазам: что делать на каждом этапе до 16 декабря и чего не делать;\n"
    "• личную карточку с петлёй Венеры по вашим домам;\n"
    "• медитацию «Возвращение к себе» на 10 минут: тёплый фон в фа мажоре, музыка, которая «дышит» в ритме спокойного дыхания, и колокольчики, по которым идёт практика."
)


ct.FEATURE_PITCH["matrix"] = matrix.PITCH

def forecast27_pitch():
    promo = datetime.now(timezone.utc) <= FORECAST27_PROMO_UNTIL
    price = (f"💥 Только до конца 16 декабря: {FORECAST27_PROMO_PRICE} ₽ вместо {FORECAST27_FULL_PRICE} ₽.\n"
             "Потом цена вернётся к обычной." if promo else f"Стоимость: {FORECAST27_FULL_PRICE} ₽.")
    return (
        "🔮 Твой личный прогноз на 2027 год\n\n"
        "Выше только малая часть. В полном файле, около 10 страниц:\n\n"
        "📅 Все 12 месяцев по порядку: где можно смело начинать, а где лучше переждать\n"
        "💰 Деньги, отношения, работа и здоровье: по каждой сфере свой вывод и лучшие месяцы\n"
        "✅ Удачные дни для важных дел и дни, когда лучше отложить сложное, с датами в календаре\n"
        "⚠️ Даты затмений и ретроградных периодов: когда не подписывать документы и не начинать большое\n"
        "🧭 Твой жизненный этап и что он даёт именно тебе в этом году\n\n"
        "Написано простым языком, как разговор о твоей жизни, без сложных терминов. "
        "Считается по твоей дате рождения, а не по знаку зодиака: у двух людей одного знака файлы разные.\n\n"
        "Скачаешь один раз, и он остаётся у тебя навсегда. Удобно открыть в начале каждого месяца и свериться.\n\n"
        "⏳ Прогноз готовится вручную по твоей дате рождения: я всё соберу и проверю, чтобы в файле всё было точно. "
        "Он придёт сюда в течение 24 часов после оплаты.\n\n"
        + price
    )


def db_connect():
    return psycopg2.connect(DATABASE_URL, sslmode="require")


def db_init():
    if not DATABASE_URL:
        return
    with db_connect() as conn, conn.cursor() as cur:
        cur.execute("CREATE TABLE IF NOT EXISTS users (chat_id BIGINT PRIMARY KEY, first_seen TIMESTAMPTZ DEFAULT now())")
        cur.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS email TEXT")
        cur.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS chart_json TEXT")
        cur.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS date_str TEXT")
        cur.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS gender TEXT")
        cur.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS source TEXT")
        cur.execute("""
            CREATE TABLE IF NOT EXISTS payments (
                id SERIAL PRIMARY KEY,
                chat_id BIGINT NOT NULL,
                feature TEXT NOT NULL,
                yookassa_payment_id TEXT,
                status TEXT NOT NULL DEFAULT 'pending',
                amount NUMERIC NOT NULL,
                created_at TIMESTAMPTZ DEFAULT now(),
                valid_until TIMESTAMPTZ
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS referrals (
                referred BIGINT PRIMARY KEY,
                referrer BIGINT NOT NULL,
                created_at TIMESTAMPTZ DEFAULT now(),
                rewarded BOOLEAN NOT NULL DEFAULT FALSE
            )
        """)
        cur.execute("CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT)")
        cur.execute("""
            CREATE TABLE IF NOT EXISTS forecast_orders (
                id SERIAL PRIMARY KEY,
                chat_id BIGINT NOT NULL,
                due_at TIMESTAMPTZ NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TIMESTAMPTZ DEFAULT now()
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS game_pairs (
                code TEXT PRIMARY KEY,
                a_id BIGINT NOT NULL, a_name TEXT, a_sign TEXT, a_stars INT NOT NULL DEFAULT 0,
                b_id BIGINT, b_name TEXT, b_sign TEXT, b_stars INT NOT NULL DEFAULT 0,
                created TIMESTAMPTZ DEFAULT now(), updated TIMESTAMPTZ DEFAULT now()
            )
        """)
        cur.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS weekly_off BOOLEAN NOT NULL DEFAULT FALSE")
        cur.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS alerts_off BOOLEAN NOT NULL DEFAULT FALSE")
        cur.execute("ALTER TABLE payments ADD COLUMN IF NOT EXISTS reminded BOOLEAN NOT NULL DEFAULT FALSE")
        cur.execute("CREATE TABLE IF NOT EXISTS oracle_events (id SERIAL PRIMARY KEY, chat_id BIGINT, kind TEXT, created TIMESTAMPTZ DEFAULT now())")
        conn.commit()


def db_remember_user(chat_id, source=None):
    """Запоминает пользователя. Возвращает True, если он пришёл впервые
    (строки в базе не было), иначе False."""
    if not DATABASE_URL:
        return False
    try:
        with db_connect() as conn, conn.cursor() as cur:
            cur.execute(
                "INSERT INTO users (chat_id, source) VALUES (%s, %s) "
                "ON CONFLICT (chat_id) DO UPDATE SET source = COALESCE(users.source, EXCLUDED.source) "
                "RETURNING (xmax = 0)",
                (chat_id, source),
            )
            row = cur.fetchone()
            conn.commit()
            return bool(row and row[0])
    except Exception:
        logging.exception("не удалось сохранить пользователя")
        return False


# ---------- Приглашения друзей ----------
REFERRAL_PREFIX = "ref_"
# Игра «Мой небосвод» (Telegram Mini App), лежит на лендинге
GAME_URL = os.environ.get("GAME_URL", "https://nebosvod-landing.onrender.com/igra.html")
REFERRAL_GIFT_FEATURE = "tomorrow"


def referral_link(chat_id):
    return f"https://t.me/nebosvod_astro_bot?start={REFERRAL_PREFIX}{chat_id}"


def db_add_referral(referred, referrer):
    if not DATABASE_URL or referred == referrer:
        return
    try:
        with db_connect() as conn, conn.cursor() as cur:
            cur.execute(
                "INSERT INTO referrals (referred, referrer) VALUES (%s, %s) ON CONFLICT (referred) DO NOTHING",
                (referred, referrer),
            )
            conn.commit()
    except Exception:
        logging.exception("не удалось сохранить приглашение")


def db_claim_referral_reward(referred):
    """Если человек пришёл по приглашению и награда ещё не выдана, помечает
    её выданной, дарит пригласившему «Что ждёт меня завтра» на сутки и
    возвращает chat_id пригласившего. Иначе None."""
    if not DATABASE_URL:
        return None
    try:
        with db_connect() as conn, conn.cursor() as cur:
            cur.execute(
                "UPDATE referrals SET rewarded=TRUE WHERE referred=%s AND rewarded=FALSE RETURNING referrer",
                (referred,),
            )
            row = cur.fetchone()
            if not row:
                conn.commit()
                return None
            referrer = row[0]
            cur.execute(
                "INSERT INTO payments (chat_id, feature, yookassa_payment_id, status, amount, valid_until) "
                "VALUES (%s, %s, 'referral_gift', 'succeeded', 0, now() + interval '24 hours')",
                (referrer, REFERRAL_GIFT_FEATURE),
            )
            conn.commit()
            return referrer
    except Exception:
        logging.exception("не удалось выдать подарок за приглашение")
        return None


def db_referral_count(referrer):
    if not DATABASE_URL:
        return 0
    try:
        with db_connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM referrals WHERE referrer=%s AND rewarded", (referrer,))
            return cur.fetchone()[0]
    except Exception:
        return 0


def db_all_users():
    with db_connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT chat_id FROM users")
        return [row[0] for row in cur.fetchall()]


def db_get_email(chat_id):
    with db_connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT email FROM users WHERE chat_id=%s", (chat_id,))
        row = cur.fetchone()
        return row[0] if row else None


def db_set_email(chat_id, email):
    with db_connect() as conn, conn.cursor() as cur:
        cur.execute("UPDATE users SET email=%s WHERE chat_id=%s", (email, chat_id))
        conn.commit()


def db_save_chart(chat_id, chart, date_str, gender):
    """Сохраняет готовый разбор в базу, чтобы он пережил перезапуск бота.
    В память (user_data) это не пишет, это отдельная задача вызывающего
    кода, здесь только постоянное хранилище."""
    if not DATABASE_URL:
        return
    with db_connect() as conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE users SET chart_json=%s, date_str=%s, gender=%s WHERE chat_id=%s",
            (json.dumps(chart), date_str, gender, chat_id),
        )
        conn.commit()


def db_get_saved_chart(chat_id):
    """Возвращает {'chart':.., 'date_str':.., 'gender':..} из базы, если
    там есть сохранённый разбор для этого chat_id, иначе None."""
    if not DATABASE_URL:
        return None
    with db_connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT chart_json, date_str, gender FROM users WHERE chat_id=%s", (chat_id,))
        row = cur.fetchone()
        if not row or not row[0]:
            return None
        return {"chart": json.loads(row[0]), "date_str": row[1], "gender": row[2]}


def db_clear_chart(chat_id):
    """Стирает сохранённый разбор в базе. Вызывается только когда человек
    сам нажимает «Начать заново», не при обычной работе бота."""
    if not DATABASE_URL:
        return
    with db_connect() as conn, conn.cursor() as cur:
        cur.execute("UPDATE users SET chart_json=NULL, date_str=NULL, gender=NULL WHERE chat_id=%s", (chat_id,))
        conn.commit()


def db_has_access(chat_id, feature):
    if not DATABASE_URL:
        return False
    with db_connect() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT 1 FROM payments WHERE chat_id=%s AND feature=%s AND status='succeeded' "
            "AND (valid_until IS NULL OR valid_until > now()) LIMIT 1",
            (chat_id, feature),
        )
        return cur.fetchone() is not None


def db_grant_promo(chat_id, feature, valid_until):
    """Бесплатный доступ по промо-ссылке (например, из ManyChat по слову ВЕНЕРА).
    Пишется как оплата на 0 ₽ с пометкой promo, чтобы payment_gate пропускал."""
    if not DATABASE_URL or db_has_access(chat_id, feature):
        return
    with db_connect() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO payments (chat_id, feature, yookassa_payment_id, status, amount, valid_until) "
            "VALUES (%s, %s, 'promo', 'succeeded', 0, %s)",
            (chat_id, feature, valid_until),
        )
        conn.commit()


def db_create_pending_payment(chat_id, feature, yookassa_payment_id, amount):
    with db_connect() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO payments (chat_id, feature, yookassa_payment_id, status, amount) "
            "VALUES (%s, %s, %s, 'pending', %s) RETURNING id",
            (chat_id, feature, yookassa_payment_id, amount),
        )
        row_id = cur.fetchone()[0]
        conn.commit()
        return row_id


def db_latest_pending_payment(chat_id, feature):
    with db_connect() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT id, yookassa_payment_id FROM payments WHERE chat_id=%s AND feature=%s "
            "AND status='pending' ORDER BY created_at DESC LIMIT 1",
            (chat_id, feature),
        )
        return cur.fetchone()


def db_mark_succeeded(row_id, feature):
    valid_until = None if feature != "tomorrow" else "now() + interval '24 hours'"
    with db_connect() as conn, conn.cursor() as cur:
        if valid_until:
            cur.execute(f"UPDATE payments SET status='succeeded', valid_until={valid_until} WHERE id=%s", (row_id,))
        else:
            cur.execute("UPDATE payments SET status='succeeded' WHERE id=%s", (row_id,))
        conn.commit()


def _yookassa_request(method, path, body=None):
    """Синхронный запрос к API ЮKassa, вызывается через executor, чтобы не
    блокировать основной цикл бота. Базовая авторизация shopId/secretKey,
    как того требует документация ЮKassa."""
    auth = base64.b64encode(f"{YOOKASSA_SHOP_ID}:{YOOKASSA_SECRET_KEY}".encode()).decode()
    headers = {"Authorization": f"Basic {auth}", "Content-Type": "application/json"}
    data = None
    if body is not None:
        headers["Idempotence-Key"] = str(uuid.uuid4())
        data = json.dumps(body).encode()
    req = urllib.request.Request(f"https://api.yookassa.ru/v3/{path}", data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        logging.error("ЮKassa HTTP ошибка %s: %s", e.code, e.read().decode(errors="ignore"))
        return None
    except Exception:
        logging.exception("ЮKassa: не удалось выполнить запрос")
        return None


async def yookassa_create_payment(amount, description, return_url, email):
    """Создаёт платёж в ЮKassa, возвращает (payment_id, confirmation_url)
    или (None, None) при ошибке. Чек обязателен по 54-ФЗ, без него ЮKassa
    отвечает 400 invalid_request; email нужен, чтобы было куда его прислать."""
    body = {
        "amount": {"value": f"{amount:.2f}", "currency": "RUB"},
        "confirmation": {"type": "redirect", "return_url": return_url},
        "capture": True,
        "description": description,
        "receipt": {
            "customer": {"email": email},
            "items": [{
                "description": description,
                "quantity": "1.00",
                "amount": {"value": f"{amount:.2f}", "currency": "RUB"},
                "vat_code": 1,
                "payment_mode": "full_payment",
                "payment_subject": "service",
            }],
        },
    }
    loop = asyncio.get_event_loop()
    result = await loop.run_in_executor(None, _yookassa_request, "POST", "payments", body)
    if not result or "id" not in result:
        return None, None
    return result["id"], result.get("confirmation", {}).get("confirmation_url")


async def yookassa_check_payment(payment_id):
    """Возвращает текущий статус платежа ('pending', 'succeeded', 'canceled'
    и т.д.) или None при ошибке связи."""
    loop = asyncio.get_event_loop()
    result = await loop.run_in_executor(None, _yookassa_request, "GET", f"payments/{payment_id}")
    return result.get("status") if result else None


# Все платные функции снова платные. Для теста без оплаты — FREE_MODE = True.
# Чтобы вернуть оплату — поставь FREE_MODE = False.
FREE_MODE = False


async def payment_gate(chat_id: int, context: ContextTypes.DEFAULT_TYPE, feature: str) -> bool:
    """Проверяет доступ к платной функции. Если уже оплачено и действует,
    возвращает True, вызывающий код продолжает как обычно. Иначе сначала
    показывает, что человек получит (один раз за попытку, не повторяет
    при возврате после почты), затем спрашивает почту, если её ещё нет, и
    только потом создаёт платёж в ЮKassa. В обоих случаях, кроме успешного
    доступа, возвращает False, вызывающий код должен остановиться."""
    if FREE_MODE:
        return True
    if db_has_access(chat_id, feature):
        return True

    pitch_flag = f"pitch_shown_{feature}"
    if not context.user_data.get(pitch_flag):
        context.user_data[pitch_flag] = True
        await context.bot.send_message(chat_id=chat_id, text=(forecast27_pitch() if feature == "forecast2027" else ct.FEATURE_PITCH[feature]))

    email = context.user_data.get("email") or db_get_email(chat_id)
    if not email:
        context.user_data["awaiting_email_for"] = feature
        await context.bot.send_message(
            chat_id=chat_id,
            text="Одна короткая деталь перед оплатой: напишите свою почту, чтобы вы получили подтверждение и чек.",
            reply_markup=ForceReply(input_field_placeholder="ваша@почта.ру"),
        )
        return False
    context.user_data["email"] = email

    amount = FEATURE_PRICE[feature]
    payment_id, url = await yookassa_create_payment(
        amount, f"Небосвод: {FEATURE_LABEL[feature]}", "https://t.me/nebosvod_astro_bot", email
    )
    if not payment_id or not url:
        await context.bot.send_message(
            chat_id=chat_id, text="Не получилось создать платёж, попробуйте, пожалуйста, ещё раз через минуту."
        )
        return False
    db_create_pending_payment(chat_id, feature, payment_id, amount)
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("💳 Оплатить", url=url)],
        [InlineKeyboardButton("✅ Я оплатил(а)", callback_data=f"paycheck:{feature}")],
    ])
    await context.bot.send_message(
        chat_id=chat_id,
        text=(f"Твой личный прогноз на 2027 год: {amount} ₽. Нажми «Оплатить», а потом «Я оплатил(а)», и файл придёт сюда сразу же."
              if feature == "forecast2027" else
              f"Эта часть платная, {amount} ₽. Оплатите по кнопке ниже, а после нажмите «Я оплатил(а)», я проверю и сразу продолжу."),
        reply_markup=keyboard,
    )
    return False


EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


async def restore_chart_if_needed(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Самый ранний обработчик из всех, стоит перед абсолютно всем
    остальным и никогда не останавливает обработку. Если бот перезапустился
    (память user_data чистая), но в базе для этого chat_id сохранён прошлый
    разбор, тихо подставляет его обратно в user_data, чтобы человеку не
    приходилось проходить дату, время и город заново только из-за того,
    что сервер перезапустился, не потому что он сам этого просил."""
    if context.user_data is None or context.user_data.get("chart"):
        return  # посты и правки в канале приходят без пользователя
    chat_id = update.effective_chat.id if update.effective_chat else None
    if not chat_id:
        return
    saved = db_get_saved_chart(chat_id)
    if saved:
        context.user_data["chart"] = saved["chart"]
        context.user_data["date_str"] = saved["date_str"]
        context.user_data["gender"] = saved["gender"]


async def text_intercept(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Единый ранний перехватчик для любого текста, который не должен идти
    в обычные диалоги: кнопки постоянного меню, ожидание вопроса в
    поддержку, ожидание почты перед оплатой. Собран в одну функцию
    намеренно: несколько отдельных обработчиков с широким фильтром в
    одной и той же группе конфликтуют между собой, движок отдаёт
    сообщение только первому подходящему и до остальных не доходит."""
    text = (update.message.text or "").strip()
    chat_id = update.effective_chat.id

    if text == "📋 Меню":
        await send_full_menu(update, context)
        raise ApplicationHandlerStop
    if text == "🆘 Поддержка":
        await support_start(update, context)
        raise ApplicationHandlerStop

    if context.user_data.get("awaiting_support_message"):
        del context.user_data["awaiting_support_message"]
        if ADMIN_CHAT_ID:
            try:
                await context.bot.send_message(chat_id=int(ADMIN_CHAT_ID), text=f"🆘 Вопрос от пользователя {chat_id}:\n\n{text}")
            except Exception:
                logging.exception("Не удалось переслать вопрос в поддержку")
        await update.message.reply_text("Спасибо, вопрос передала, отвечу как можно быстрее.", reply_markup=PERSISTENT_KEYBOARD)
        raise ApplicationHandlerStop

    feature = context.user_data.get("awaiting_email_for")
    if feature:
        if not EMAIL_RE.match(text):
            await update.message.reply_text(
                "Это не похоже на почту, пришлите, пожалуйста, в формате имя@почта.ру.",
                reply_markup=ForceReply(input_field_placeholder="ваша@почта.ру"),
            )
            raise ApplicationHandlerStop
        db_set_email(chat_id, text)
        context.user_data["email"] = text
        del context.user_data["awaiting_email_for"]
        await update.message.reply_text("Спасибо, записала. Продолжаю с оплатой.", reply_markup=PERSISTENT_KEYBOARD)
        if feature == "compat":
            await _start_compat_core(chat_id, context)
        elif feature == "numerology":
            await _numerology_core(chat_id, context)
        elif feature == "matrix":
            await _matrix_core(chat_id, context)
        elif feature == "tomorrow":
            await _tomorrow_menu_core(chat_id, context)
        elif feature == "money_ritual":
            await _money_ritual_core(chat_id, context)
        elif feature == "extended_natal":
            await _extended_natal_core(chat_id, context)
        elif feature == "compat_numerology":
            await _compat_numerology_core(chat_id, context)
        elif feature == "compat_month":
            await _compat_month_core(chat_id, context)
        elif feature == "venus_retro":
            await _venus_retro_core(chat_id, context)
        raise ApplicationHandlerStop


async def payment_confirm_compat(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Отдельная точка входа именно для совместимости: это часть compat_conv,
    поэтому обязана вернуть состояние диалога, как и start_compat, иначе бот
    забудет, что дальше ждёт дату партнёра."""
    query = update.callback_query
    await query.answer()
    chat_id = query.message.chat_id
    row = db_latest_pending_payment(chat_id, "compat")
    if not row:
        await context.bot.send_message(chat_id=chat_id, text="Не нашла платёж для проверки. Попробуйте начать заново.")
        return ConversationHandler.END
    row_id, yookassa_payment_id = row
    status = await yookassa_check_payment(yookassa_payment_id)
    if status == "succeeded":
        db_mark_succeeded(row_id, "compat")
        await context.bot.send_message(chat_id=chat_id, text="Оплата прошла! Продолжаю.")
        return await _start_compat_core(chat_id, context)
    elif status in ("pending", "waiting_for_capture"):
        await context.bot.send_message(
            chat_id=chat_id,
            text="Пока не вижу подтверждения оплаты. Если только что оплатили, подождите полминуты и нажмите кнопку ещё раз.",
        )
        return ConversationHandler.END
    else:
        await context.bot.send_message(
            chat_id=chat_id, text="Оплата не прошла или была отменена. Попробуйте начать заново с той же кнопки."
        )
        return ConversationHandler.END


async def payment_confirm(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Для числа жизненного пути и «завтра»: обе не многошаговые, обычный
    обработчик без состояний подходит без проблем."""
    query = update.callback_query
    await query.answer()
    chat_id = query.message.chat_id
    feature = query.data.split(":", 1)[1]

    row = db_latest_pending_payment(chat_id, feature)
    if not row:
        await context.bot.send_message(chat_id=chat_id, text="Не нашла платёж для проверки. Попробуйте начать заново.")
        return
    row_id, yookassa_payment_id = row
    status = await yookassa_check_payment(yookassa_payment_id)

    if status == "succeeded":
        db_mark_succeeded(row_id, feature)
        await context.bot.send_message(chat_id=chat_id, text="Оплата прошла! Продолжаю.")
        if feature == "numerology":
            await _numerology_core(chat_id, context)
        elif feature == "tomorrow":
            await _tomorrow_menu_core(chat_id, context)
        elif feature == "money_ritual":
            await _money_ritual_core(chat_id, context)
        elif feature == "extended_natal":
            await _extended_natal_core(chat_id, context)
        elif feature == "compat_numerology":
            await _compat_numerology_core(chat_id, context)
        elif feature == "compat_month":
            await _compat_month_core(chat_id, context)
        elif feature == "venus_retro":
            await _venus_retro_core(chat_id, context)
        elif feature == "forecast2027":
            await _forecast2027_core(chat_id, context)
    elif status in ("pending", "waiting_for_capture"):
        await context.bot.send_message(
            chat_id=chat_id,
            text="Пока не вижу подтверждения оплаты. Если только что оплатили, подождите полминуты и нажмите кнопку ещё раз.",
        )
    else:
        await context.bot.send_message(
            chat_id=chat_id, text="Оплата не прошла или была отменена. Попробуйте начать заново с той же кнопки."
        )


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
log = logging.getLogger("nebosvod")

ASK_GENDER, ASK_DATE, ASK_TIME, ASK_CITY, ASK_PARTNER_DATE, ASK_PARTNER_TIME, ASK_PARTNER_CITY = range(7)

MONTHS_GEN = ["января", "февраля", "марта", "апреля", "мая", "июня",
              "июля", "августа", "сентября", "октября", "ноября", "декабря"]

SKIP_TIME_CB = "skip_time"
SKIP_CITY_CB = "skip_city"
GENDER_CB_PREFIX = "gender:"
COMPAT_CB = "compat"
NUMEROLOGY_CB = "numerology"
TOMORROW_CB = "tomorrow"
TOMORROW_WESTERN_CB = "tmrw_west"
TOMORROW_CHOGHADIYA_CB = "tmrw_chog"
MONEY_RITUAL_CB = "money_ritual"
SKIP_PARTNER_TIME_CB = "skip_ptime"
SKIP_PARTNER_CITY_CB = "skip_pcity"
FORECAST_CB = "forecast"
FORECAST27_CB = "forecast2027"
RESTART_CB = "restart"
SPHERE_CB_PREFIX = "sphere:"
UNLIVED_CB = "unlived"
HARMONY_CB = "harmony"
EXTENDED_NATAL_CB = "extended_natal"
COMPAT_NUMEROLOGY_CB = "compat_numerology"
COMPAT_MONTH_CB = "compat_month"
SHARE_STORY_CB = "share_story"
SIGN_CHECK_CB = "sign_check_start"
CATEGORY_CHART_CB = "cat_chart"
CATEGORY_MONEY_CB = "cat_money"
CATEGORY_LOVE_CB = "cat_love"
CATEGORY_NOW_CB = "cat_now"
BACK_TO_MENU_CB = "back_menu"
VENUS_RETRO_CB = "venus_retro"
NAVARATRI_CB = "navaratri"
INVITE_CB = "invite"
ORACLE_CB = "oracle"
MATRIX_CB = "matrix"
ORACLE_GET_CB = "oracle_get"
WEEKLY_OFF_CB = "weekly_off"
ALERTS_OFF_CB = "alerts_off"
ALERTS_ON_CB = "alerts_on"
WEEKLY_ON_CB = "weekly_on"


def fmt_date(d: date) -> str:
    return f"{d.day} {MONTHS_GEN[d.month - 1]} {d.year}"


async def typing_delay(context: ContextTypes.DEFAULT_TYPE, chat_id: int, seconds: float):
    await context.bot.send_chat_action(chat_id=chat_id, action="typing")
    await asyncio.sleep(seconds)


async def send_bot(context: ContextTypes.DEFAULT_TYPE, chat_id: int, text: str, delay: float = 1.0, **kwargs):
    await typing_delay(context, chat_id, delay)
    await context.bot.send_message(chat_id=chat_id, text=text, **kwargs)


# ---------- разговор: сбор даты, времени, города ----------

def gender_keyboard():
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("Женщина", callback_data=f"{GENDER_CB_PREFIX}female"),
        InlineKeyboardButton("Мужчина", callback_data=f"{GENDER_CB_PREFIX}male"),
    ]])


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    chat_id = update.effective_chat.id
    source = context.args[0][:60] if context.args else None
    is_new = db_remember_user(chat_id, source)
    try:
        u = update.effective_user
        log.info("START chat=%s new=%s source=%s user=%s @%s", chat_id, is_new, source,
                 u.id if u else "-", (u.username if u else None) or "-")
    except Exception:
        pass
    if is_new and source and source.startswith(REFERRAL_PREFIX) and source[len(REFERRAL_PREFIX):].isdigit():
        db_add_referral(chat_id, int(source[len(REFERRAL_PREFIX):]))
    promo_venus = False  # акция «Венера» закончилась вместе с ретроградом 14.11.2026

    if source == "pair_compat":
        if context.user_data.get("chart"):
            await send_bot(
                context, chat_id,
                "Последняя тайна вашей пары — где вы можете ранить друг друга — живёт в полной совместимости. "
                "Я посчитаю её по датам рождения обоих, по всем планетам, а не только по знакам.",
                0.5,
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton(f"💞 Совместимость с партнёром, {FEATURE_PRICE['compat']} ₽", callback_data=COMPAT_CB)]]),
            )
            return ConversationHandler.END
    elif source and source.startswith("pair_"):
        code = re.sub(r"[^0-9a-f]", "", source[5:])[:8]
        if code:
            await send_bot(
                context, chat_id,
                "Вас позвали в общее небо 💞 Это игра вдвоём: каждый ловит звёзды, когда удобно, "
                "а из ваших звёзд складывается созвездие пары и открывает её тайны.",
                0.5,
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🌌 Войти в наше небо", web_app=WebAppInfo(url=_pair_url(code)))]]),
            )
            if context.user_data.get("chart"):
                return ConversationHandler.END

    if context.user_data.get("chart") and source == "game_forecast":
        await send_bot(
            context, chat_id,
            "Небо завтра будет другим. Что оно готовит лично вам, по часам и по вашей карте, — в прогнозе на завтра.",
            0.5,
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🌅 Открыть прогноз на завтра", callback_data=TOMORROW_CB)],
                [InlineKeyboardButton("🌌 Ещё немного неба", web_app=WebAppInfo(url=GAME_URL))],
            ]),
        )
        return ConversationHandler.END

    if context.user_data.get("chart"):
        await send_bot(context, chat_id, "С возвращением! Ваш разбор уже готов, не нужно проходить его заново.", 0.5)
        if promo_venus:
            context.user_data["promo_venus"] = True
        await send_menu(context, chat_id)
        return ConversationHandler.END

    context.user_data.clear()
    if promo_venus:
        context.user_data["promo_venus"] = True
    avatar_path = os.path.join(os.path.dirname(__file__), "avatar.png")
    if os.path.exists(avatar_path):
        with open(avatar_path, "rb") as f:
            await context.bot.send_photo(chat_id=chat_id, photo=f)
    await send_bot(context, chat_id,
                    "Здравствуйте! Я «Небосвод», бот для индивидуального разбора натальной карты.", 0.6)
    if source and source.startswith("game"):
        await send_bot(
            context, chat_id,
            "Звёзды уже ждут вас: игра открывается кнопкой ниже, и всегда — кнопкой «🌌 Небо» рядом с полем для сообщения. "
            "А чтобы небо заговорило лично о вас, давайте составим вашу карту.",
            0.6,
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🌌 Побыть наедине со звёздами", web_app=WebAppInfo(url=GAME_URL))]]),
        )
    await send_bot(
        context, chat_id,
        "Пришлите дату рождения — сразу покажу вашу накшатру и объясню, что она значит. Бесплатно, минута.\n\n"
        "Формат: ДД.ММ.ГГГГ, например 20.08.1993.",
        0.6,
    )
    return ASK_DATE


async def got_gender(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    chat_id = query.message.chat_id
    value = query.data[len(GENDER_CB_PREFIX):]
    if value not in ("male", "female"):
        return ASK_GENDER
    context.user_data["gender"] = value
    await query.edit_message_reply_markup(reply_markup=None)
    await send_bot(context, chat_id,
                    "Чтобы найти ваше Солнце, Луну и ещё шесть точек карты, мне нужны дата, время и город рождения.\n\n"
                    "Начнём с даты. Пришлите её в формате ДД.ММ.ГГГГ, например 20.08.1993.", 0.8)
    return ASK_DATE


async def got_date(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    text = update.message.text.strip()
    m = re.match(r"^(\d{1,2})\.(\d{1,2})\.(\d{4})$", text)
    if not m:
        await update.message.reply_text("Не разобрала дату. Пришлите в формате ДД.ММ.ГГГГ, например 20.08.1993.")
        return ASK_DATE
    day, month, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
    try:
        date(year, month, day)
    except ValueError:
        await update.message.reply_text("Такой даты не существует. Проверьте число и месяц, и пришлите ещё раз.")
        return ASK_DATE

    context.user_data["date_str"] = f"{year:04d}-{month:02d}-{day:02d}"
    chat_id = update.effective_chat.id

    # Бесплатная польза сразу по дате: накшатра без времени и города.
    try:
        ch0 = ac.compute_chart(context.user_data["date_str"], "", "")
        if not ch0:
            raise ValueError("chart is None")
        moon0 = ac.sidereal_lon(ac.point_lon(ch0["moon"]), ch0["birth_jd"])
        nak0 = ac.nakshatra_of(moon0)
        nak_text = ct.NAKSHATRA_TEXTS.get(nak0["name"], "") or f"Ваша накшатра — {nak0['name']}."
        await send_bot(
            context, chat_id,
            f"{nak_text}\n\n"
            "Это только Луна, одна из 27 лунных стоянок. Полный разбор — Солнце, асцендент "
            "и ещё шесть точек карты — соберу за минуту.",
            1.0,
        )
    except Exception as e:
        log.warning("teaser failed: %s", e)

    keyboard = InlineKeyboardMarkup([[InlineKeyboardButton("Не знаю точно", callback_data=SKIP_TIME_CB)]])
    await send_bot(
        context, chat_id,
        "А время рождения знаете? Чем точнее время, тем точнее выйдет асцендент.\n\n"
        "Пришлите время в формате ЧЧ:ММ или ЧЧ.ММ (например 14:15 или 14.15), или нажмите кнопку ниже, если не знаете.",
        0.8, reply_markup=keyboard,
    )
    return ASK_TIME


async def got_time(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    text = update.message.text.strip()
    m = re.match(r"^(\d{1,2})[:.,](\d{2})$", text)
    if not m or not (0 <= int(m.group(1)) <= 23) or not (0 <= int(m.group(2)) <= 59):
        await update.message.reply_text("Не разобрала время. Напишите часы и минуты через двоеточие или точку, например 14:15 или 14.15, или нажмите «Не знаю точно» выше.")
        return ASK_TIME
    context.user_data["time_str"] = f"{int(m.group(1)):02d}:{int(m.group(2)):02d}"
    return await ask_city(update, context)


async def skip_time(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    context.user_data["time_str"] = ""
    await query.edit_message_reply_markup(reply_markup=None)
    return await ask_city(update, context, chat_id=query.message.chat_id)


async def ask_city(update: Update, context: ContextTypes.DEFAULT_TYPE, chat_id: int = None) -> int:
    chat_id = chat_id or update.effective_chat.id
    keyboard = InlineKeyboardMarkup([[InlineKeyboardButton("Пропустить", callback_data=SKIP_CITY_CB)]])
    await send_bot(
        context, chat_id,
        "И последнее: город рождения, он нужен для расчёта асцендента. Пришлите название города.",
        0.8, reply_markup=keyboard,
    )
    return ASK_CITY


async def got_city(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data["city"] = update.message.text.strip()
    return await deliver_chart(update, context, chat_id=update.effective_chat.id)


async def skip_city(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    context.user_data["city"] = ""
    await query.edit_message_reply_markup(reply_markup=None)
    return await deliver_chart(update, context, chat_id=query.message.chat_id)


# ---------- совместимость (синастрия) ----------

async def start_compat(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    return await _start_compat_core(query.message.chat_id, context)


async def _start_compat_core(chat_id: int, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not context.user_data.get("chart"):
        await context.bot.send_message(chat_id=chat_id, text="Сначала пройдите разбор заново: /start")
        return ConversationHandler.END
    if not await payment_gate(chat_id, context, "compat"):
        return ConversationHandler.END
    avatar_path = os.path.join(os.path.dirname(__file__), "avatar.png")
    if os.path.exists(avatar_path):
        with open(avatar_path, "rb") as f:
            await context.bot.send_photo(chat_id=chat_id, photo=f, caption="💞 Совместимость двух карт")
    await send_bot(
        context, chat_id,
        "Хорошо, сравним карты. Дата рождения партнёра, в формате ДД.ММ.ГГГГ, например 20.08.1993.",
        0.6,
    )
    return ASK_PARTNER_DATE


async def got_partner_date(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    text = update.message.text.strip()
    m = re.match(r"^(\d{1,2})\.(\d{1,2})\.(\d{4})$", text)
    if not m:
        await update.message.reply_text("Не разобрала дату. Пришлите в формате ДД.ММ.ГГГГ, например 20.08.1993.")
        return ASK_PARTNER_DATE
    day, month, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
    try:
        date(year, month, day)
    except ValueError:
        await update.message.reply_text("Такой даты не существует. Проверьте число и месяц, и пришлите ещё раз.")
        return ASK_PARTNER_DATE

    context.user_data["partner_date_str"] = f"{year:04d}-{month:02d}-{day:02d}"
    chat_id = update.effective_chat.id
    keyboard = InlineKeyboardMarkup([[InlineKeyboardButton("Не знаю точно", callback_data=SKIP_PARTNER_TIME_CB)]])
    await send_bot(
        context, chat_id,
        "Время рождения партнёра, если известно, в формате ЧЧ:ММ. Если нет, нажмите кнопку ниже.",
        0.6, reply_markup=keyboard,
    )
    return ASK_PARTNER_TIME


async def got_partner_time(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    text = update.message.text.strip()
    m = re.match(r"^(\d{1,2})[:.,](\d{2})$", text)
    if not m or not (0 <= int(m.group(1)) <= 23) or not (0 <= int(m.group(2)) <= 59):
        await update.message.reply_text("Не разобрала время. Формат ЧЧ:ММ, например 14:15, или нажмите «Не знаю точно» выше.")
        return ASK_PARTNER_TIME
    context.user_data["partner_time_str"] = f"{int(m.group(1)):02d}:{int(m.group(2)):02d}"
    return await ask_partner_city(update, context)


async def skip_partner_time(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    context.user_data["partner_time_str"] = ""
    await query.edit_message_reply_markup(reply_markup=None)
    return await ask_partner_city(update, context, chat_id=query.message.chat_id)


async def ask_partner_city(update: Update, context: ContextTypes.DEFAULT_TYPE, chat_id: int = None) -> int:
    chat_id = chat_id or update.effective_chat.id
    keyboard = InlineKeyboardMarkup([[InlineKeyboardButton("Пропустить", callback_data=SKIP_PARTNER_CITY_CB)]])
    await send_bot(
        context, chat_id,
        "И город рождения партнёра, если известен.",
        0.6, reply_markup=keyboard,
    )
    return ASK_PARTNER_CITY


async def got_partner_city(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data["partner_city"] = update.message.text.strip()
    return await deliver_synastry(update, context, chat_id=update.effective_chat.id)


async def skip_partner_city(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    context.user_data["partner_city"] = ""
    await query.edit_message_reply_markup(reply_markup=None)
    return await deliver_synastry(update, context, chat_id=query.message.chat_id)


async def deliver_synastry(update: Update, context: ContextTypes.DEFAULT_TYPE, chat_id: int) -> int:
    await send_bot(context, chat_id, "Смотрю, как соотносятся ваши карты…", 1.2)

    chart = context.user_data["chart"]
    partner_chart = ac.compute_chart(
        context.user_data["partner_date_str"],
        context.user_data.get("partner_time_str", ""),
        context.user_data.get("partner_city", ""),
    )

    moon_a_sid = ac.sidereal_lon(ac.point_lon(chart["moon"]), chart["birth_jd"])
    moon_b_sid = ac.sidereal_lon(ac.point_lon(partner_chart["moon"]), partner_chart["birth_jd"])
    nak_a = ac.nakshatra_of(moon_a_sid)["name"]
    nak_b = ac.nakshatra_of(moon_b_sid)["name"]
    gana_a, gana_b = ac.GANA_OF_NAKSHATRA[nak_a], ac.GANA_OF_NAKSHATRA[nak_b]
    nadi_a, nadi_b = ac.NADI_OF_NAKSHATRA[nak_a], ac.NADI_OF_NAKSHATRA[nak_b]
    gana_key = "_".join(sorted([gana_a, gana_b])) if gana_a != gana_b else f"{gana_a}_{gana_a}"
    gana_key = gana_key if gana_key in ct.GANA_TEXTS else "_".join(sorted([gana_a, gana_b], reverse=True))
    nadi_key = "same" if nadi_a == nadi_b else "different"

    await send_bot(
        context, chat_id,
        f"🕉️ Начнём с ведического: ваша накшатра {nak_a}, у партнёра {nak_b}.\n\n"
        f"{ct.GANA_TEXTS[gana_key]}\n\n{ct.NADI_TEXTS[nadi_key]}",
        2.0,
    )

    lines = []
    summary_entries = []  # (label, aspect, content_key) в порядке приоритета, для итоговой сводки

    def headline(aspect):
        percent, tag = ct.ASPECT_HEADLINE[aspect]
        return f"{tag}: {percent}" if percent else tag

    for key_a, key_b, label in ct.SYNASTRY_PAIRS:
        aspect = ac.natal_aspect(ac.point_lon(chart[key_a]), ac.point_lon(partner_chart[key_b]))
        text = ct.SYNASTRY_TEXTS[f"{key_a}_{key_b}"][aspect]
        lines.append(f"{label}. {headline(aspect)}\n{text}")
        summary_entries.append((label, aspect, f"{key_a}_{key_b}"))

    venus_mars_aspect = "none"
    for key_a, key_b, label, content_key in ct.SYNASTRY_CROSS_PAIRS:
        aspect1 = ac.natal_aspect(ac.point_lon(chart[key_a]), ac.point_lon(partner_chart[key_b]))
        aspect2 = ac.natal_aspect(ac.point_lon(chart[key_b]), ac.point_lon(partner_chart[key_a]))
        text1 = ct.SYNASTRY_TEXTS[content_key][aspect1]
        if aspect2 == aspect1:
            lines.append(f"{label}. {headline(aspect1)}\n{text1}")
        else:
            text2 = ct.SYNASTRY_TEXTS[content_key][aspect2]
            lines.append(
                f"{label}. {headline(aspect1)}\n{text1}\n\n"
                f"И в обратную сторону, {headline(aspect2)}: {text2}"
            )
        summary_entries.append((label, aspect1, content_key))
        if content_key == "venus_mars":
            venus_mars_aspect = aspect1

    if chart["has_time"] and chart["rising"] and partner_chart["has_time"] and partner_chart["rising"]:
        asc_aspect = ac.natal_aspect(ac.point_lon(chart["rising"]), ac.point_lon(partner_chart["rising"]))
        lines.append(f"{ct.SYNASTRY_ASC_LABEL}. {headline(asc_aspect)}\n{ct.SYNASTRY_TEXTS['asc_asc'][asc_aspect]}")
        summary_entries.append((ct.SYNASTRY_ASC_LABEL, asc_aspect, "asc_asc"))

    for chunk_start in range(0, len(lines), 2):
        chunk = lines[chunk_start:chunk_start + 2]
        await send_bot(context, chat_id, "\n\n".join(chunk), 1.8)

    strengths = [(label, key) for label, aspect, key in summary_entries if aspect in ("conjunction", "trine")]
    growth = [(label, key) for label, aspect, key in summary_entries if aspect in ("square", "opposition")]
    harmonious_count = len(strengths)
    total_count = len(summary_entries)

    compat_weight = {"conjunction": 1.0, "trine": 0.85, "square": -0.55, "opposition": -0.75, "none": 0.1}
    raw_score = sum(compat_weight[aspect] for _, aspect, _ in summary_entries)
    lo_score, hi_score = -0.75 * total_count, 1.0 * total_count
    compat_percent = 50 if hi_score <= lo_score else round((raw_score - lo_score) / (hi_score - lo_score) * 100)
    compat_percent = max(0, min(100, compat_percent))

    # сохраняем для кросс-продаж (числовая формула, прогноз на месяц) и шеринга,
    # чтобы не пересчитывать карту партнёра заново
    context.user_data["partner_chart"] = partner_chart
    context.user_data["compat_percent"] = compat_percent
    context.user_data["compat_harmonious_count"] = harmonious_count
    context.user_data["compat_total_count"] = total_count

    gauge_path = os.path.join("/tmp", f"compat_{chat_id}.png")
    gauge.render_compatibility_gauge(compat_percent, harmonious_count, total_count, gauge_path)
    with open(gauge_path, "rb") as f:
        await context.bot.send_photo(chat_id=chat_id, photo=f)
    try:
        os.remove(gauge_path)
    except OSError:
        pass
    await send_bot(context, chat_id, ct2.compat_level_text(compat_percent), 1.8)

    heat = ct2.VENUS_MARS_HEAT[venus_mars_aspect]
    await send_bot(
        context, chat_id,
        f"🔥 Отдельно про химию притяжения: {heat}/10\n\n{ct2.VENUS_MARS_SPOTLIGHT[venus_mars_aspect]}",
        1.8,
    )

    summary_parts = [f"📊 По цифрам: {harmonious_count} {ac.axis_word(harmonious_count)} из {total_count} гармоничные."]
    if strengths:
        summary_parts.append("🌟 Сильные стороны этой пары: " + ", ".join(l for l, k in strengths[:3]) + ".")
    if growth:
        summary_parts.append(f"🎯 Главная точка роста: {growth[0][0]}.")
    await send_bot(context, chat_id, "\n\n".join(summary_parts), 1.6)

    advice_key = growth[0][1] if growth else "fallback"
    await send_bot(context, chat_id, f"📝 Совет на эту неделю: {ct.SYNASTRY_WEEKLY_ADVICE[advice_key]}", 1.3)

    share_url = "https://t.me/share/url?url=" + urllib.parse.quote(
        "https://t.me/nebosvod_astro_bot?start=compat_share"
    ) + "&text=" + urllib.parse.quote(
        f"Прошла разбор совместимости в Небосводе — {compat_percent}%. Проверь свою пару 👇"
    )
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton(f"🔢 Числовая формула вашей пары — {FEATURE_PRICE['compat_numerology']} ₽", callback_data=COMPAT_NUMEROLOGY_CB)],
        [InlineKeyboardButton(f"🌙 Прогноз на месяц для пары — {FEATURE_PRICE['compat_month']} ₽", callback_data=COMPAT_MONTH_CB)],
        [InlineKeyboardButton("📲 Картинка для сторис", callback_data=SHARE_STORY_CB)],
        [InlineKeyboardButton("↗️ Отправить другу / партнёру", url=share_url)],
    ])
    await context.bot.send_message(
        chat_id=chat_id,
        text="Можно копнуть глубже или просто похвастаться результатом:",
        reply_markup=keyboard,
    )

    await send_menu(context, chat_id)
    return ConversationHandler.END


async def compat_numerology(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    await _compat_numerology_core(query.message.chat_id, context)


async def _compat_numerology_core(chat_id: int, context: ContextTypes.DEFAULT_TYPE):
    date_str = context.user_data.get("date_str")
    partner_date_str = context.user_data.get("partner_date_str")
    if not date_str or not partner_date_str:
        await context.bot.send_message(chat_id=chat_id, text="Сначала пройдите разбор совместимости: /start")
        return
    if not await payment_gate(chat_id, context, "compat_numerology"):
        return
    y1, m1, d1 = (int(x) for x in date_str.split("-"))
    y2, m2, d2 = (int(x) for x in partner_date_str.split("-"))
    n1 = ac.life_path_number(d1, m1, y1)
    n2 = ac.life_path_number(d2, m2, y2)
    await send_bot(context, chat_id, "Считаю числа жизненного пути для вас двоих…", 0.9)
    await send_bot(context, chat_id, ct2.compat_numerology_text(n1, n2), 1.8)
    await send_menu(context, chat_id)


async def compat_month(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    await _compat_month_core(query.message.chat_id, context)


async def _compat_month_core(chat_id: int, context: ContextTypes.DEFAULT_TYPE):
    chart = context.user_data.get("chart")
    partner_chart = context.user_data.get("partner_chart")
    if not chart or not partner_chart:
        await context.bot.send_message(chat_id=chat_id, text="Сначала пройдите разбор совместимости: /start")
        return
    if not await payment_gate(chat_id, context, "compat_month"):
        return

    await send_bot(context, chat_id, "Смотрю транзиты Венеры и Марса на ближайший месяц…", 1.0)

    now_jd = ac.to_jd(date.today().year, date.today().month, date.today().day, 0, 0)
    points = [
        ("sun", "me", ac.point_lon(chart["sun"])),
        ("venus", "me", ac.point_lon(chart["venus"])),
        ("sun", "partner", ac.point_lon(partner_chart["sun"])),
        ("venus", "partner", ac.point_lon(partner_chart["venus"])),
    ]
    candidates = []
    for transit_planet in ("venus", "mars"):
        for point_key, who, lon in points:
            for hit in ac.find_transit_hits(lon, transit_planet, now_jd, 30):
                candidates.append({
                    "transit_planet": transit_planet,
                    "aspect_key": hit["aspect_key"],
                    "day_offset": hit["day_offset"],
                    "point_key": point_key,
                    "who": who,
                })

    if not candidates:
        await send_bot(
            context, chat_id,
            "В ближайший месяц Венера и Марс проходят мимо ваших ключевых точек без выраженных аспектов — "
            "спокойный, ровный период без резких скачков в паре, ни ярких всплесков, ни трудных дней.",
            1.6,
        )
        await send_menu(context, chat_id)
        return

    best = min(candidates, key=lambda c: c["day_offset"])
    event_jd = now_jd + best["day_offset"]
    ey, em, ed = ac.jd_to_ymd(event_jd)
    date_label = f"{ed} {MONTHS_GEN[em - 1]}"
    target_label = ct2.MONTH_TARGET_INSTR[(best["point_key"], best["who"])]

    await send_bot(context, chat_id, ct2.MONTH_PAIR_INTRO, 1.4)
    intro_line = (
        f"{ct2.TRANSIT_PLANET_PHRASE[best['transit_planet']]} образует "
        f"{ct2.ASPECT_ACC[best['aspect_key']]} {target_label} — ориентировочно {date_label}."
    )
    body = ct2.MONTH_PAIR_TEXTS[(best["transit_planet"], best["aspect_key"])]
    await send_bot(context, chat_id, intro_line + "\n\n" + body, 1.8)
    await send_menu(context, chat_id)


def invite_keyboard(chat_id):
    link = referral_link(chat_id)
    share_url = "https://t.me/share/url?" + urllib.parse.urlencode({
        "url": link,
        "text": "В индийской астрологии у каждого есть накшатра — лунная стоянка, которая говорит о человеке точнее знака зодиака. Узнай свою в Небосводе 🌙",
    })
    return InlineKeyboardMarkup([[InlineKeyboardButton("💌 Поделиться с близким", url=share_url)]])


async def send_vedic_story(context, chat_id, sun_west, sun_vedic, moon_vedic, nakshatra):
    """Карточка для сторис после бесплатного разбора и приглашение в бот."""
    story_path = os.path.join("/tmp", f"vedic_story_{chat_id}.png")
    try:
        cards.render_vedic_story(sun_west, sun_vedic, moon_vedic, nakshatra["name"], nakshatra["pada"], story_path, gauge.SIGN_GLYPH)
        with open(story_path, "rb") as f:
            await context.bot.send_photo(
                chat_id=chat_id, photo=f,
                caption=(
                    f"🌙 Ваша накшатра — {nakshatra['name']}. В джйотиш это главный ключ к человеку: "
                    "по ней считают большие периоды жизни, совместимость пары и даже первый слог имени.\n\n"
                    "На карточке собрано самое важное о вас сразу по двум системам: накшатра, ведические Солнце и Луна "
                    "и ваш привычный западный знак. Возвращайтесь к ней, когда нужно опереться на свою природу: "
                    "принять решение, понять, почему вас тянет к одним людям и отталкивает от других, "
                    "или выбрать время для важного шага.\n\n"
                    "Сохраните её, чтобы ваше небо всегда было под рукой."
                ),
            )
    except Exception:
        logging.exception("не удалось отправить карточку для сторис")
    finally:
        try:
            os.remove(story_path)
        except OSError:
            pass
    await send_bot(
        context, chat_id,
        "Если захочется поделиться этим знанием с близким человеком, вот ваша личная ссылка. "
        "Когда он пройдёт разбор, я подарю вам «Что ждёт меня завтра» на сутки 🎁",
        1.0, reply_markup=invite_keyboard(chat_id),
    )


async def reward_referrer_if_any(context, chat_id):
    referrer = db_claim_referral_reward(chat_id)
    if not referrer:
        return
    try:
        await context.bot.send_message(
            chat_id=referrer,
            text="🎁 Человек, которого вы пригласили, только что прошёл разбор в Небосводе. Спасибо! "
                 "Дарю вам «Что ждёт меня завтра» на сутки.",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🌅 Открыть прогноз на завтра", callback_data=TOMORROW_CB)]]),
        )
    except Exception:
        logging.exception("не удалось уведомить пригласившего")


async def invite_friend(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Кнопка меню и команда /invite: личная ссылка для приглашения."""
    chat_id = update.effective_chat.id
    if update.callback_query:
        await update.callback_query.answer()
    count = db_referral_count(chat_id)
    extra = f"\n\nПо вашим ссылкам уже прошли разбор: {count}." if count else ""
    await context.bot.send_message(
        chat_id=chat_id,
        text="Если хочется поделиться Небосводом с близким человеком, отправьте ему свою личную ссылку. "
             "Когда он пройдёт разбор, я подарю вам «Что ждёт меня завтра» на сутки 🎁 "
             "За каждого нового человека — новые сутки.\n\n"
             f"Ваша личная ссылка:\n{referral_link(chat_id)}{extra}",
        reply_markup=invite_keyboard(chat_id),
        disable_web_page_preview=True,
    )


async def share_story(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    chat_id = query.message.chat_id
    percent = context.user_data.get("compat_percent")
    if percent is None:
        await context.bot.send_message(chat_id=chat_id, text="Сначала пройдите разбор совместимости: /start")
        return
    story_path = os.path.join("/tmp", f"compat_story_{chat_id}.png")
    gauge.render_compatibility_story(percent, story_path)
    with open(story_path, "rb") as f:
        await context.bot.send_photo(
            chat_id=chat_id, photo=f,
            caption="Сохраните и выложите в сторис — пусть и другие проверят свою пару 💫",
        )
    try:
        os.remove(story_path)
    except OSError:
        pass


def sign_keyboard(prefix):
    rows, row = [], []
    for i, sign in enumerate(ac.SIGNS, 1):
        row.append(InlineKeyboardButton(sign, callback_data=f"{prefix}:{sign}"))
        if i % 3 == 0:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    return InlineKeyboardMarkup(rows)


async def sign_check_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    await context.bot.send_message(
        chat_id=query.message.chat_id,
        text="Быстрая проверка по знаку Солнца — без даты и времени, только сами знаки. Ваш знак:",
        reply_markup=sign_keyboard("sc_a"),
    )


async def sign_check_a(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    context.user_data["sc_sign_a"] = query.data.split(":", 1)[1]
    await context.bot.send_message(
        chat_id=query.message.chat_id,
        text="Теперь знак партнёра:",
        reply_markup=sign_keyboard("sc_b"),
    )


async def sign_check_b(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    chat_id = query.message.chat_id
    sign_a = context.user_data.get("sc_sign_a")
    sign_b = query.data.split(":", 1)[1]
    if not sign_a:
        await context.bot.send_message(chat_id=chat_id, text="Начните заново: нажмите «Быстрая проверка по знаку».")
        return
    e1, e2 = ac.ELEMENT_OF_SIGN[sign_a], ac.ELEMENT_OF_SIGN[sign_b]
    key = ct2.element_pair_key(sign_a, sign_b, ac.ELEMENT_OF_SIGN)
    resonance = ct2.ELEMENT_PAIR_RESONANCE[key]

    await send_bot(context, chat_id, f"Смотрю, как взаимодействуют {sign_a} и {sign_b}…", 0.8)

    card_path = os.path.join("/tmp", f"signcard_{chat_id}.png")
    gauge.render_sign_pair_card(sign_a, sign_b, e1, e2, resonance, card_path)
    with open(card_path, "rb") as f:
        await context.bot.send_photo(chat_id=chat_id, photo=f)
    try:
        os.remove(card_path)
    except OSError:
        pass

    await send_bot(
        context, chat_id,
        f"{sign_a} ({ct2.ELEMENT_RU[e1]}) и {sign_b} ({ct2.ELEMENT_RU[e2]}):\n\n{ct2.ELEMENT_PAIR_TEXTS[key]}",
        2.2,
    )
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton(f"💞 Полный разбор по датам рождения — {FEATURE_PRICE['compat']} ₽", callback_data=COMPAT_CB)],
    ])
    await context.bot.send_message(
        chat_id=chat_id,
        text="Это только по знаку Солнца — самый грубый срез, какой вообще бывает в астрологии. "
             "Полный разбор смотрит на десять точек карты у каждого из вас, а не на одну.",
        reply_markup=keyboard,
    )


async def numerology(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    await _numerology_core(query.message.chat_id, context)


async def _numerology_core(chat_id: int, context: ContextTypes.DEFAULT_TYPE):
    date_str = context.user_data.get("date_str")
    if not date_str:
        await context.bot.send_message(chat_id=chat_id, text="Сначала пройдите разбор заново: /start")
        return
    if not await payment_gate(chat_id, context, "numerology"):
        return
    year, month, day = (int(x) for x in date_str.split("-"))
    steps = ac.life_path_steps(day, month, year)
    number = steps[-1]

    digits = f"{day:02d}{month:02d}{year:04d}"
    digit_sum = " + ".join(digits)
    chain = " → ".join(str(s) for s in steps)
    date_label = f"{day:02d}.{month:02d}.{year:04d}"

    await send_bot(context, chat_id, "Считаю число жизненного пути по дате рождения…", 0.9)
    await send_bot(
        context, chat_id,
        "В нумерологии число жизненного пути получают одним и тем же способом уже больше века: "
        "складывают все цифры полной даты рождения и сворачивают сумму до одной цифры, "
        "кроме чисел 11, 22 и 33, их принято оставлять как есть, если они выпали по пути.\n\n"
        f"Ваша дата {date_label}: {digit_sum} = {chain}.",
        1.8,
    )
    await send_bot(context, chat_id, ct.LIFE_PATH_TEXTS[str(number)], 1.5)

    this_year = date.today().year
    py_number = ac.personal_year_number(day, month, this_year)
    await send_bot(
        context, chat_id,
        f"И ещё одно число, которое обновляется каждый год само: число {this_year} года для вас {py_number}.\n\n"
        f"{ct.PERSONAL_YEAR_TEXTS[str(py_number)]}",
        1.6,
    )

    karmic = ac.karmic_debt_number(day)
    if karmic:
        await send_bot(context, chat_id, ct.KARMIC_DEBT_TEXTS[str(karmic)], 1.4)

    chart = context.user_data.get("chart")
    if chart and chart["has_time"] and chart["rising"]:
        natal_sun_lon = ac.point_lon(chart["sun"])
        sr_jd = ac.find_solar_return_jd(natal_sun_lon, this_year, month, day)
        today_jd = ac.to_jd(date.today().year, date.today().month, date.today().day, 0, 0)
        if sr_jd < today_jd:
            sr_jd = ac.find_solar_return_jd(natal_sun_lon, this_year + 1, month, day)
        sr_rising = ac.sign_of(ac.ascendant(sr_jd, chart["city"]["lat"], chart["city"]["lon"]))
        sr_year, sr_month, sr_day = ac.jd_to_ymd(sr_jd)
        await send_bot(
            context, chat_id,
            f"И западный аналог того же вопроса, солнечное возвращение: точный момент, когда Солнце в этом году "
            f"встаёт ровно на ваше натальное место, {sr_day} {['янв','фев','мар','апр','мая','июн','июл','авг','сен','окт','ноя','дек'][sr_month-1]} {sr_year}.\n\n"
            f"{ct.SOLAR_RETURN_TEXTS[sr_rising['sign']]}",
            1.8,
        )

    today = date.today()
    age = today.year - year - (1 if (today.month, today.day) < (month, day) else 0)
    pins = ac.pinnacles(day, month, year)
    lines = ["И ещё один слой, числа вершин, четыре периода жизни, у каждого своё число и свои годы:\n"]
    for i, p in enumerate(pins, 1):
        end_label = f"до {p['end_age']} лет" if p["end_age"] is not None else "до конца жизни"
        is_current = p["start_age"] <= age and (p["end_age"] is None or age < p["end_age"])
        marker = " 👈 сейчас у вас этот период" if is_current else ""
        lines.append(f"{i}. Число {p['number']}, с {p['start_age']} {end_label}{marker}")
    await send_bot(context, chat_id, "\n".join(lines), 1.6)

    current_pin = next(p for p in pins if p["start_age"] <= age and (p["end_age"] is None or age < p["end_age"]))
    await send_bot(context, chat_id, ct.PINNACLE_TEXTS[str(current_pin["number"])], 1.4)

    card_path = os.path.join(os.path.dirname(__file__), f"{number}.png")
    if os.path.exists(card_path):
        with open(card_path, "rb") as f:
            await context.bot.send_photo(
                chat_id=chat_id, photo=f,
                caption="Сохраните эту карточку и поставьте на заставку телефона. Видеть своё число каждый день, простая практика: она помогает держать в уме главное направление, особенно когда строите планы вперёд.",
            )

    await send_menu(context, chat_id)


async def tomorrow_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    await _tomorrow_menu_core(query.message.chat_id, context)


async def _tomorrow_menu_core(chat_id: int, context: ContextTypes.DEFAULT_TYPE):
    chart = context.user_data.get("chart")
    if not chart or not (chart["has_time"] and chart["city"].get("lat")):
        await context.bot.send_message(
            chat_id=chat_id,
            text="Для этого нужен город рождения с известными координатами. Пройдите разбор заново и укажите город.",
        )
        return
    if not await payment_gate(chat_id, context, "tomorrow"):
        return
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("⏰ Западные часы", callback_data=TOMORROW_WESTERN_CB)],
        [InlineKeyboardButton("🕉️ Чогхадия", callback_data=TOMORROW_CHOGHADIYA_CB)],
    ])
    await send_bot(
        context, chat_id,
        "Есть две традиции для этого, обе настоящие, просто разные: западные планетные часы или ведическая чогхадия. Что показать?",
        0.8, reply_markup=keyboard,
    )


async def money_ritual(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    await _money_ritual_core(query.message.chat_id, context)


async def _money_ritual_core(chat_id: int, context: ContextTypes.DEFAULT_TYPE):
    chart = context.user_data.get("chart")
    if not chart or not chart["has_time"]:
        await context.bot.send_message(
            chat_id=chat_id,
            text="Для этого нужно точное время рождения, чтобы верно вычислить асцендент. Пройдите разбор заново и укажите время.",
        )
        return
    if not await payment_gate(chat_id, context, "money_ritual"):
        return
    planet = ac.money_planet(chart["rising"]["sign"])
    second_house_sign = ac.sign_in_house(chart["rising"]["sign"], 2)
    full_text = ct.MONEY_RITUAL_TEXTS[planet]
    planet_label = ct.PLANET_LABEL[planet]

    reasoning = (
        f"В вашей карте на втором доме, доме денег, стоит {second_house_sign}, управитель этого знака, "
        f"{planet_label}. Вот почему {planet_label} и есть ваша денежная планета.\n\n"
    )
    header_marker = f"{planet_label}, ваш день"
    idx = full_text.index(header_marker)
    line_end = full_text.index("\n\n", idx) + 2
    full_text = full_text[:line_end] + reasoning + full_text[line_end:]

    part1, rest = full_text.split("\n\nСам ритуал, по шагам:\n", 1)
    steps, rest = rest.split("\n\nКак часто:", 1)
    freq_and_rest = "Как часто:" + rest
    freq, avoid = freq_and_rest.split("\n\nЧего избегать:", 1)

    await send_bot(context, chat_id, part1, 1.8)
    await send_bot(context, chat_id, f"🪙 {planet_label}\n\nСам ритуал, по шагам:\n" + steps, 1.6)
    await send_bot(context, chat_id, freq, 1.4)
    await send_bot(context, chat_id, "Чего избегать:" + avoid, 1.0)

    image_path = os.path.join(os.path.dirname(__file__), f"{planet}.png")
    if os.path.exists(image_path):
        with open(image_path, "rb") as f:
            await context.bot.send_photo(
                chat_id=chat_id, photo=f,
                caption="Это ваша числовая янтра, настоящая традиционная геометрия, не просто картинка. По традиции на неё смотрят несколько секунд перед тем, как произнести денежное намерение, задерживая взгляд на центре сетки, это способ сосредоточиться именно на этой планете. Сохраните изображение, чтобы использовать его каждую неделю в свой день.",
            )
    await send_menu(context, chat_id)


def _tomorrow_setup(chart):
    tomorrow = date.today() + timedelta(days=1)
    tz_offset = ac.utc_offset_hours(chart["city"]["tz"], tomorrow.year, tomorrow.month, tomorrow.day, 12, 0)
    jd_midnight = ac.to_jd(tomorrow.year, tomorrow.month, tomorrow.day, 0, 0) - tz_offset / 24
    return tomorrow, jd_midnight, tz_offset


def _fmt_hm(h):
    h = h % 24
    hh, mm = int(h), int(round((h % 1) * 60))
    if mm == 60:
        mm = 0
        hh = (hh + 1) % 24
    return f"{hh:02d}:{mm:02d}"


async def tomorrow_western(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    chat_id = query.message.chat_id
    chart = context.user_data.get("chart")
    if not chart:
        return
    tomorrow, jd_midnight, tz_offset = _tomorrow_setup(chart)
    hours = ac.planetary_hours(jd_midnight, chart["city"]["lat"], chart["city"]["lon"], tz_offset, tomorrow.weekday())
    day_hours = hours[:12]

    best_priority = ["jupiter", "venus", "mercury", "moon"]
    worst_priority = ["saturn", "mars", "sun"]
    best = next(h for p in best_priority for h in day_hours if h["planet"] == p)
    worst = next(h for p in worst_priority for h in day_hours if h["planet"] == p)

    date_label = tomorrow.strftime("%d.%m.%Y")
    await send_bot(
        context, chat_id,
        f"⏰ Завтра, {date_label}, по западным часам (время местное, по вашему городу рождения):\n\n"
        f"✅ Лучшее окно: {_fmt_hm(best['start'])}–{_fmt_hm(best['end'])}, {ct.PLANET_LABEL[best['planet']].lower()}. "
        f"{ct.PLANET_HOUR_TEXTS[best['planet']]}\n\n"
        f"⚠️ Стоит быть осторожнее: {_fmt_hm(worst['start'])}–{_fmt_hm(worst['end'])}, {ct.PLANET_LABEL[worst['planet']].lower()}. "
        f"{ct.PLANET_HOUR_TEXTS[worst['planet']]}",
        1.8,
    )

    lines = [
        "🔭 Полная сетка часов, если нужна точность. ✅ благоприятный час, 🟡 нейтральный, ⚠️ стоит быть аккуратнее:",
        "\nДнём:",
    ]
    for h in hours[:12]:
        lines.append(
            f"{_fmt_hm(h['start'])}–{_fmt_hm(h['end'])} {ct.PLANET_HOUR_MARK[h['planet']]} "
            f"{ct.PLANET_LABEL[h['planet']]} ({ct.PLANET_HOUR_GLOSS[h['planet']]})"
        )
    lines.append("\nНочью:")
    for h in hours[12:]:
        lines.append(
            f"{_fmt_hm(h['start'])}–{_fmt_hm(h['end'])} {ct.PLANET_HOUR_MARK[h['planet']]} "
            f"{ct.PLANET_LABEL[h['planet']]} ({ct.PLANET_HOUR_GLOSS[h['planet']]})"
        )
    await send_bot(context, chat_id, "\n".join(lines), 1.3)

    switch_kb = InlineKeyboardMarkup([[InlineKeyboardButton("🕉️ А что скажет чогхадия?", callback_data=TOMORROW_CHOGHADIYA_CB)]])
    await context.bot.send_message(chat_id=chat_id, text="Хотите посмотреть и вторую систему на тот же день?", reply_markup=switch_kb)

    await send_menu(context, chat_id)


async def tomorrow_choghadiya(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    chat_id = query.message.chat_id
    chart = context.user_data.get("chart")
    if not chart:
        return
    tomorrow, jd_midnight, tz_offset = _tomorrow_setup(chart)
    slots = ac.choghadiya(jd_midnight, chart["city"]["lat"], chart["city"]["lon"], tz_offset, tomorrow.weekday())
    day_slots = slots[:8]

    best_priority = ["amrit", "shubh", "labh", "chal"]
    worst_priority = ["kaal", "rog", "udveg"]
    best = next(s for p in best_priority for s in day_slots if s["name"] == p)
    worst = next(s for p in worst_priority for s in day_slots if s["name"] == p)

    date_label = tomorrow.strftime("%d.%m.%Y")
    await send_bot(
        context, chat_id,
        f"🕉️ Завтра, {date_label}, по чогхадии (время местное, по вашему городу рождения):\n\n"
        f"✅ Лучшее окно: {_fmt_hm(best['start'])}–{_fmt_hm(best['end'])}, {ct.CHOGHADIYA_LABEL[best['name']]}. "
        f"{ct.CHOGHADIYA_TEXTS[best['name']]}\n\n"
        f"⚠️ Стоит быть осторожнее: {_fmt_hm(worst['start'])}–{_fmt_hm(worst['end'])}, {ct.CHOGHADIYA_LABEL[worst['name']]}. "
        f"{ct.CHOGHADIYA_TEXTS[worst['name']]}",
        1.8,
    )

    lines = [
        "🔭 Полная сетка на день, если нужна точность. ✅ благоприятная чогхадия, 🟡 нейтральная, ❌ лучше переждать:",
        "\nДнём:",
    ]
    for s in slots[:8]:
        lines.append(f"{_fmt_hm(s['start'])}–{_fmt_hm(s['end'])} {ct.CHOGHADIYA_LABEL[s['name']]}")
    lines.append("\nНочью:")
    for s in slots[8:]:
        lines.append(f"{_fmt_hm(s['start'])}–{_fmt_hm(s['end'])} {ct.CHOGHADIYA_LABEL[s['name']]}")
    await send_bot(context, chat_id, "\n".join(lines), 1.3)

    switch_kb = InlineKeyboardMarkup([[InlineKeyboardButton("⏰ А что скажут западные часы?", callback_data=TOMORROW_WESTERN_CB)]])
    await context.bot.send_message(chat_id=chat_id, text="Хотите посмотреть и вторую систему на тот же день?", reply_markup=switch_kb)

    await send_menu(context, chat_id)


# ---------- сборка и отправка разбора ----------

SPHERE_EMOJI = {"money": "💰", "love": "❤️", "career": "💼", "health": "🌿"}


VENUS_RETRO_UNTIL = date(2026, 11, 14)  # после разворота Венеры вперёд кнопка прячется


def _venus_retro_active():
    return datetime.now(timezone.utc).date() <= VENUS_RETRO_UNTIL


def main_menu_keyboard():
    """Главное меню: шесть кнопок по вопросам, с которыми приходит человек."""
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(f"🔮 Твой личный прогноз на 2027 год, {forecast27_label()}", callback_data=FORECAST27_CB)],
        [InlineKeyboardButton("🌌 ИГРА. Побудь наедине со звёздами", web_app=WebAppInfo(url=GAME_URL))],
        [InlineKeyboardButton("🌙 Сейчас на небе  ›", callback_data=CATEGORY_NOW_CB)],
        [InlineKeyboardButton("❤️ Любовь  ›", callback_data=CATEGORY_LOVE_CB)],
        [InlineKeyboardButton("💰 Деньги и работа  ›", callback_data=CATEGORY_MONEY_CB)],
        [InlineKeyboardButton("🔮 Я и моя карта  ›", callback_data=CATEGORY_CHART_CB)],
        [InlineKeyboardButton("✨ Ответ на вопрос", callback_data=ORACLE_CB)],
    ])


def category_keyboard(buttons):
    rows = [[InlineKeyboardButton(text, callback_data=cb)] for text, cb in buttons]
    rows.append([InlineKeyboardButton("« Назад в меню", callback_data=BACK_TO_MENU_CB)])
    return InlineKeyboardMarkup(rows)


async def category_now(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    today = datetime.now(timezone.utc).date()
    buttons = [("🌅 Что ждёт меня завтра, 100 ₽/сутки", TOMORROW_CB)]
    if _venus_retro_active():
        buttons.append((f"💗 Ваша ретроградная Венера, {FEATURE_PRICE['venus_retro']} ₽", VENUS_RETRO_CB))
    if navaratri.feature_active(today):
        buttons.append(("🪔 Ваша Богиня Наваратри", NAVARATRI_CB))
    buttons.append((f"🔮 Твой личный прогноз на 2027 год, {forecast27_label()}", FORECAST27_CB))
    buttons.append(("🔭 Важные даты на два года", FORECAST_CB))
    await context.bot.send_message(
        chat_id=query.message.chat_id,
        text="Что сейчас происходит на небе и как это ложится на вашу карту.",
        reply_markup=category_keyboard(buttons),
    )


async def category_chart(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    kb = category_keyboard([
        ("🌡️ Гармония моей карты", HARMONY_CB),
        (f"🪐 Расширенный разбор карты, {FEATURE_PRICE['extended_natal']} ₽", EXTENDED_NATAL_CB),
        (f"🌀 Матрица судьбы, {FEATURE_PRICE['matrix']} ₽", MATRIX_CB),
        ("✨ Жизнь, которую вы не прожили", UNLIVED_CB),
        (f"{SPHERE_EMOJI['health']} {ct.SPHERES['health']['title']}", f"{SPHERE_CB_PREFIX}health"),
        ("🔄 Пройти разбор заново", RESTART_CB),
    ])
    await context.bot.send_message(
        chat_id=query.message.chat_id,
        text="Всё о вас самих: ваша карта, её гармония, матрица судьбы и жизнь, которая могла бы быть.",
        reply_markup=kb,
    )


async def category_money(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    kb = category_keyboard([
        ("💰 Разбор денежной сферы", f"{SPHERE_CB_PREFIX}money"),
        (f"🪙 Денежный ритуал по карте, {FEATURE_PRICE.get('money_ritual', 99)} ₽", MONEY_RITUAL_CB),
        (f"{SPHERE_EMOJI['career']} {ct.SPHERES['career']['title']}", f"{SPHERE_CB_PREFIX}career"),
    ])
    await context.bot.send_message(
        chat_id=query.message.chat_id,
        text="Деньги и работа: как устроена ваша денежная сфера, личный ритуал под вашу денежную планету и где ваше дело.",
        reply_markup=kb,
    )


async def category_love(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    buttons = [
        ("❤️ Разбор сферы отношений", f"{SPHERE_CB_PREFIX}love"),
        ("💫 Быстрая проверка по знаку", SIGN_CHECK_CB),
        (f"💞 Совместимость с партнёром, {FEATURE_PRICE.get('compat', 199)} ₽", COMPAT_CB),
    ]
    if _venus_retro_active():
        buttons.append((f"💗 Ваша ретроградная Венера, {FEATURE_PRICE['venus_retro']} ₽", VENUS_RETRO_CB))
    await context.bot.send_message(
        chat_id=query.message.chat_id,
        text="Что посмотреть про отношения: вашу сферу любви или совместимость с конкретным человеком.",
        reply_markup=category_keyboard(buttons),
    )


async def back_to_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    await send_full_menu(update, context)


def db_log_oracle(chat_id: int, kind: str):
    if not DATABASE_URL:
        return
    try:
        with db_connect() as conn, conn.cursor() as cur:
            cur.execute("INSERT INTO oracle_events (chat_id, kind) VALUES (%s, %s)", (chat_id, kind))
            conn.commit()
    except Exception:
        logging.exception("oracle: не удалось записать событие")


async def matrix_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    chat_id = query.message.chat_id
    date_str = context.user_data.get("date_str")
    if not date_str:
        await context.bot.send_message(chat_id=chat_id, text="Сначала пройдите разбор заново: /start")
        return
    year, month, day = (int(x) for x in date_str.split("-"))
    points = matrix.compute(day, month, year)
    await send_bot(context, chat_id, "Считаю вашу матрицу по дате рождения…", 0.9)
    await send_bot(context, chat_id, matrix.teaser_text(points), 1.6)
    if not await payment_gate(chat_id, context, "matrix"):
        return
    await _matrix_full(chat_id, context, points)


async def _matrix_core(chat_id: int, context: ContextTypes.DEFAULT_TYPE):
    date_str = context.user_data.get("date_str")
    if not date_str:
        await context.bot.send_message(chat_id=chat_id, text="Сначала пройдите разбор заново: /start")
        return
    year, month, day = (int(x) for x in date_str.split("-"))
    await _matrix_full(chat_id, context, matrix.compute(day, month, year))


async def _matrix_full(chat_id: int, context: ContextTypes.DEFAULT_TYPE, points: dict):
    parts = matrix.full_parts(points)
    for i, text in enumerate(parts):
        await send_bot(context, chat_id, text, 1.4 if i else 1.0)
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("« Назад в меню", callback_data=BACK_TO_MENU_CB)]])
    await context.bot.send_message(chat_id=chat_id, text="Что посмотрим дальше?", reply_markup=kb)


async def oracle_intro(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton(oracle.GET_BUTTON, callback_data=ORACLE_GET_CB)],
        [InlineKeyboardButton("« Назад в меню", callback_data=BACK_TO_MENU_CB)],
    ])
    db_log_oracle(query.message.chat_id, "open")
    await context.bot.send_message(chat_id=query.message.chat_id, text=oracle.INTRO_TEXT, reply_markup=kb)


async def oracle_answer(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    chat_id = query.message.chat_id
    await send_bot(context, chat_id, oracle.LISTENING_TEXT, 1.2)
    await asyncio.sleep(1.0)
    text, seen = oracle.pick_answer(context.user_data.get("oracle_seen", []))
    context.user_data["oracle_seen"] = seen
    db_log_oracle(chat_id, "answer")
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton(oracle.AGAIN_BUTTON, callback_data=ORACLE_GET_CB)],
        [InlineKeyboardButton("« Назад в меню", callback_data=BACK_TO_MENU_CB)],
    ])
    await context.bot.send_message(chat_id=chat_id, text=f"{text}\n\n{oracle.FOOTER}", reply_markup=kb)


PERSISTENT_KEYBOARD = ReplyKeyboardMarkup([["📋 Меню", "🆘 Поддержка"]], resize_keyboard=True)
MENU_BUTTON_TEXTS = ("📋 Меню", "🆘 Поддержка")
ADMIN_CHAT_ID = os.environ.get("ADMIN_CHAT_ID", "")


async def send_menu(context, chat_id):
    await context.bot.send_message(chat_id=chat_id, text="Готово.", reply_markup=PERSISTENT_KEYBOARD)
    if context.user_data.pop("promo_venus", False):
        await context.bot.send_message(
            chat_id=chat_id,
            text="💗 А теперь обещанный подарок: ваш личный разбор ретроградной Венеры, бесплатно. Нажмите кнопку ниже.",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("💗 Открыть разбор Венеры", callback_data=VENUS_RETRO_CB)]]),
        )


async def send_full_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    avatar_path = os.path.join(os.path.dirname(__file__), "avatar.png")
    if os.path.exists(avatar_path):
        with open(avatar_path, "rb") as f:
            await context.bot.send_photo(chat_id=chat_id, photo=f, caption="Что дальше?", reply_markup=main_menu_keyboard())
    else:
        await context.bot.send_message(chat_id=chat_id, text="Что дальше?", reply_markup=main_menu_keyboard())


async def support_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["awaiting_support_message"] = True
    await update.message.reply_text(
        "Опишите, пожалуйста, что случилось или что хотели спросить, одним сообщением, отвечу как можно быстрее.",
        reply_markup=ForceReply(input_field_placeholder="ваш вопрос"),
    )


async def deliver_chart(update: Update, context: ContextTypes.DEFAULT_TYPE, chat_id: int) -> int:
    await send_bot(context, chat_id, "Секунду, считаю положение светил на момент вашего рождения…", 1.1)

    chart = ac.compute_chart(
        context.user_data["date_str"],
        context.user_data.get("time_str", ""),
        context.user_data.get("city", ""),
    )
    context.user_data["chart"] = chart
    db_save_chart(chat_id, chart, context.user_data["date_str"], context.user_data.get("gender"))

    await send_bot(context, chat_id, "Готово. Начнём с большой тройки.", 0.6)

    await send_bot(
        context, chat_id,
        f"☀️ Ваше Солнце в знаке {ac.SIGN_GENITIVE[chart['sun']['sign']]}.\n\n{ct.SUN_TEXTS[chart['sun']['sign']]}",
        1.3,
    )
    await send_bot(
        context, chat_id,
        f"🌙 Луна {ac.v_predlog(chart['moon']['sign'])} {ac.SIGN_PREPOSITIONAL[chart['moon']['sign']]}. {ct.MOON_TEXTS[chart['moon']['sign']]}",
        1.0,
    )
    if chart["has_time"]:
        note = " (город не указан, расчёт приблизительный, по Москве)" if chart["used_default_city"] else ""
        await send_bot(
            context, chat_id,
            f"⬆️ Восходящий знак: {chart['rising']['sign']}{note}. {ct.RISING_TEXTS[chart['rising']['sign']]}",
            1.0,
        )
    else:
        await send_bot(
            context, chat_id,
            "Без точного времени рождения асцендент посчитать нельзя: он меняется примерно раз в два часа. "
            "Вернитесь с точным временем, и я его найду.",
            1.0,
        )

    await send_bot(context, chat_id, "Это только три точки из восьми. Идём глубже.", 0.9)

    await send_bot(
        context, chat_id,
        f"💬 Меркурий {ac.v_predlog(chart['mercury']['sign'])} {ac.SIGN_PREPOSITIONAL[chart['mercury']['sign']]}. {ct.MERCURY_TEXTS[chart['mercury']['sign']]}\n\n"
        f"🌸 Венера {ac.v_predlog(chart['venus']['sign'])} {ac.SIGN_PREPOSITIONAL[chart['venus']['sign']]}. {ct.VENUS_TEXTS[chart['venus']['sign']]}",
        1.4,
    )
    await send_bot(
        context, chat_id,
        f"🔥 Марс {ac.v_predlog(chart['mars']['sign'])} {ac.SIGN_PREPOSITIONAL[chart['mars']['sign']]}. {ct.MARS_TEXTS[chart['mars']['sign']]}\n\n"
        f"🍀 Юпитер {ac.v_predlog(chart['jupiter']['sign'])} {ac.SIGN_PREPOSITIONAL[chart['jupiter']['sign']]}. {ct.JUPITER_TEXTS[chart['jupiter']['sign']]}",
        1.4,
    )
    await send_bot(
        context, chat_id,
        f"⏳ Сатурн {ac.v_predlog(chart['saturn']['sign'])} {ac.SIGN_PREPOSITIONAL[chart['saturn']['sign']]}. {ct.SATURN_TEXTS[chart['saturn']['sign']]}",
        1.2,
    )

    balance = ac.chart_balance(chart)
    element_names = " и ".join(ct.ELEMENT_LABEL[e] for e in balance["dominant_elements"])
    element_texts = " ".join(ct.ELEMENT_PROFILES[e] for e in balance["dominant_elements"])
    modality_names = " и ".join(ct.MODALITY_LABEL[m] for m in balance["dominant_modalities"])
    modality_texts = " ".join(ct.MODALITY_PROFILES[m] for m in balance["dominant_modalities"])
    await send_bot(
        context, chat_id,
        f"И ещё один слой, общий баланс карты. По стихиям у вас сильнее всего {element_names}.\n\n{element_texts}",
        1.5,
    )
    await send_bot(
        context, chat_id,
        f"А по качествам сильнее всего {modality_names}.\n\n{modality_texts}",
        1.4,
    )

    ayanamsa = ac.lahiri_ayanamsa(chart["birth_jd"])
    moon_sid_lon = ac.sidereal_lon(ac.point_lon(chart["moon"]), chart["birth_jd"])
    moon_sid_sign = ac.sign_of(moon_sid_lon)
    sun_sid_sign = ac.sign_of(ac.sidereal_lon(ac.point_lon(chart["sun"]), chart["birth_jd"]))
    nakshatra = ac.nakshatra_of(moon_sid_lon)

    diff_note = ""
    if moon_sid_sign["sign"] != chart["moon"]["sign"]:
        diff_note = (
            f" Это отличается от вашей западной Луны в {ac.SIGN_PREPOSITIONAL[chart['moon']['sign']]}, "
            "и это другой, тоже настоящий зодиак, не ошибка."
        )
    await send_bot(
        context, chat_id,
        f"🕉️ И последний слой, ведический. Индийская астрология считает знаки от неподвижных звёзд, не от точки равноденствия, "
        f"и сейчас разница между двумя зодиаками около {ayanamsa:.0f}°. По этой системе ваше Солнце "
        f"{ac.v_predlog(sun_sid_sign['sign'])} {ac.SIGN_PREPOSITIONAL[sun_sid_sign['sign']]}, "
        f"а Луна {ac.v_predlog(moon_sid_sign['sign'])} {ac.SIGN_PREPOSITIONAL[moon_sid_sign['sign']]}.{diff_note}",
        1.6,
    )
    await send_bot(
        context, chat_id,
        f"Точнее Луну описывает накшатра, одна из 27 лунных стоянок: ваша {nakshatra['name']}, {nakshatra['pada']}-я четверть.\n\n"
        f"{ct.NAKSHATRA_TEXTS[nakshatra['name']]}",
        1.7,
    )

    now_jd = ac.to_jd(date.today().year, date.today().month, date.today().day, 0, 0)
    timeline = ac.dasha_timeline(chart["birth_jd"], moon_sid_lon, years_ahead=130)
    planet, start_jd, end_jd = ac.current_dasha(timeline, now_jd)
    current_idx = timeline.index((planet, start_jd, end_jd))
    next_planet, next_start_jd, _ = timeline[current_idx + 1]
    await send_bot(
        context, chat_id,
        f"И ещё один ведический слой: даша, система больших периодов жизни, у каждой планеты свой, от шести до двадцати лет, "
        f"и сейчас у вас идёт период {ct.DASHA_LABEL[planet]}, с {ac.jd_to_date_label(start_jd)} по {ac.jd_to_date_label(end_jd)}.\n\n"
        f"{ct.DASHA_TEXTS[planet]}\n\n"
        f"Следующий период {ct.DASHA_LABEL[next_planet]} начнётся {ac.jd_to_date_label(next_start_jd)}.",
        2.2,
    )

    await send_vedic_story(context, chat_id, chart["sun"]["sign"], sun_sid_sign["sign"], moon_sid_sign["sign"], nakshatra)
    await reward_referrer_if_any(context, chat_id)

    await send_menu(context, chat_id)
    return ConversationHandler.END


# ---------- сферы жизни ----------

async def sphere(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    chat_id = query.message.chat_id
    sphere_key = query.data[len(SPHERE_CB_PREFIX):]
    s = ct.SPHERES.get(sphere_key)
    chart = context.user_data.get("chart")
    if not s or not chart:
        await context.bot.send_message(chat_id=chat_id, text="Сначала пройдите разбор заново: /start")
        return

    await send_bot(context, chat_id, f"Смотрю, что карта говорит про {ct.SPHERE_ACCUSATIVE[sphere_key]}…", 0.7)

    planet_sign = chart[s["planet_key"]]["sign"]
    if chart["has_time"] and chart["rising"]:
        house_sign = ac.sign_in_house(chart["rising"]["sign"], s["house_num"])
        await send_bot(context, chat_id, f"{s['house_texts'][house_sign]}\n\nЧто с этим делать: {s['advice'][house_sign]}", 1.4)

        cache_key = f"house_ingress_{s['house_num']}"
        ingress_hits = context.user_data.get(cache_key)
        if ingress_hits is None:
            now = ac.to_jd(date.today().year, date.today().month, date.today().day, 0, 0)
            raw_hits = []
            for planet_key in ["mercury", "venus", "mars", "jupiter", "saturn"]:
                for t in ac.find_house_ingresses(planet_key, s["house_num"], chart["rising"]["sign"], now, 730):
                    raw_hits.append({
                        "planet_key": planet_key, "day_offset": t,
                        "date_label": ac.jd_to_date_label(now + t),
                        "retrograde": ac.is_retrograde(planet_key, now + t),
                    })
            raw_hits.sort(key=lambda h: h["day_offset"])
            seen_count = {}
            for h in raw_hits:
                idx = seen_count.get(h["planet_key"], 0)
                h["variant"] = idx % 2
                seen_count[h["planet_key"]] = idx + 1
            ingress_hits = raw_hits
            context.user_data[cache_key] = ingress_hits

        if ingress_hits:
            lines = ["🔭 Ближайшие даты, когда эта сфера особенно активна:"]
            for h in ingress_hits[:5]:
                bank = ct.PLANET_SPHERE_ACTION if h["variant"] == 0 else ct.PLANET_SPHERE_ACTION_V2
                action = bank[h["planet_key"]][sphere_key]
                weight_bank = ct.PLANET_WEIGHT if h["variant"] == 0 else ct.PLANET_WEIGHT_V2
                if h["retrograde"]:
                    lead = f"{ct.PLANET_LABEL[h['planet_key']]} сейчас здесь, но движется попятно"
                else:
                    reason_bank = ct.PLANET_REASON if h["variant"] == 0 else ct.PLANET_REASON_V2
                    lead = reason_bank[h["planet_key"]]
                lines.append(f"\n📅 {h['date_label']}. {lead}: {action}. {weight_bank[h['planet_key']]}")
            await send_bot(context, chat_id, "\n".join(lines), 1.6)
        else:
            await send_bot(
                context, chat_id,
                f"По сфере «{s['title']}» на ближайшие два года дат не находится, это редкое, но возможное совпадение.",
                0.9,
            )
    else:
        await send_bot(
            context, chat_id,
            f"Без точного времени рождения не вижу, в каком доме у вас сейчас {s['title'].lower()}, "
            f"но кое-что скажу и так. {s['planet_texts'][planet_sign]}",
            1.2,
        )

    moon_sid_lon = ac.sidereal_lon(ac.point_lon(chart["moon"]), chart["birth_jd"])
    now_jd_dasha = ac.to_jd(date.today().year, date.today().month, date.today().day, 0, 0)
    dasha_timeline = ac.dasha_timeline(chart["birth_jd"], moon_sid_lon, years_ahead=130)
    current_planet, _, _ = ac.current_dasha(dasha_timeline, now_jd_dasha)
    await send_bot(context, chat_id, ct.SPHERE_DASHA_TEXTS[sphere_key][current_planet], 1.0)

    await send_menu(context, chat_id)


# ---------- сканер непрожитых жизней ----------

async def unlived(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    chat_id = query.message.chat_id
    chart = context.user_data.get("chart")
    if not chart:
        await context.bot.send_message(chat_id=chat_id, text="Сначала пройдите разбор заново: /start")
        return

    if not (chart["has_time"] and chart["rising"]):
        await send_bot(
            context, chat_id,
            "Этот сканер смотрит на дом Северного узла в вашей карте, а для домов нужно точное время рождения. "
            "Начните разбор заново и укажите время, тогда я смогу его включить.",
            1.0,
        )
        return

    await send_bot(context, chat_id, "Смотрю на узлы и Сатурн в вашей карте…", 1.0)

    house_num = ac.house_of_sign(chart["north_node"]["sign"], chart["rising"]["sign"])
    saturn_sentence = f"Ваш Сатурн в {ac.SIGN_PREPOSITIONAL[chart['saturn']['sign']]} показывает, что вы способны {ct.SATURN_MAGNITUDE[chart['saturn']['sign']]}."
    potential = ct.HOUSE_POTENTIAL[str(house_num)].format(saturn=saturn_sentence)
    parallel_now = ct2.UNLIVED_PARALLEL_NOW_BY_HOUSE[str(house_num)]
    validation = ct.VALIDATION[str(house_num)]
    advice1 = ct.HOUSE_RETURN_ADVICE[str(house_num)]
    advice2 = ct.HOUSE_RETURN_ADVICE_2[str(house_num)]
    tie = ct2.UNLIVED_TIE[str(house_num)]
    birth_jd = chart["birth_jd"]

    # 1. приметы — узнаёт ли человек себя вообще
    await send_bot(
        context, chat_id,
        "Прежде чем говорить о карте — вот как это обычно ощущается в жизни, ещё до всякой астрологии. "
        "Посмотрите, откликается ли хоть что-то:\n\n" + ct2.UNLIVED_SIGNS[str(house_num)],
        2.2,
    )

    # 2. почему — корень паттерна
    await send_bot(
        context, chat_id,
        "Если хоть одно из этого — про вас, вот что за этим стоит в вашей карте.\n\n" + potential,
        2.2,
    )

    # 3. когда — реальная развилка в прошлом (транзит Сатурна на узел), если она уже случилась
    now = ac.to_jd(date.today().year, date.today().month, date.today().day, 0, 0)
    lifespan_days = int(now - birth_jd)
    by, bm, bd = ac.jd_to_ymd(birth_jd)
    past_age = None
    if lifespan_days > 0:
        past_hits = ac.find_transit_hits(chart["north_node_lon"], "saturn", birth_jd, lifespan_days)
        major_past = [h for h in past_hits if h["aspect_key"] in ("conjunction", "opposition")]
        if major_past:
            last = major_past[-1]
            event_jd = birth_jd + last["day_offset"]
            ey, em, _ = ac.jd_to_ymd(event_jd)
            past_age = ey - by - (1 if (em, 1) < (bm, bd) else 0)
            month_year = f"{ct.MONTHS_PREP[em - 1]} {ey}"
            template = ct.NODE_SATURN_PAST[last["aspect_key"]]
            await send_bot(
                context, chat_id,
                template.format(age=past_age, year_word=ac.year_word(past_age), month_year=month_year, tie=tie),
                2.4,
            )
    if past_age is None:
        await send_bot(
            context, chat_id,
            "У большинства людей эта развилка уже случилась в прошлом — Сатурн успевает дойти до узла в "
            "молодости. В вашем случае он до него ещё не дошёл: значит, самая мощная развилка не позади, а "
            "впереди. Дальше расскажу, когда именно.",
            1.8,
        )

    # 4. кто — параллельная версия прямо сейчас
    await send_bot(context, chat_id, "А вот какая вы сейчас в той реальности, где тогда выбрали иначе.", 1.0)
    await send_bot(context, chat_id, parallel_now, 2.0)

    # 5. где — географическая точка, реально вычисленная по моменту рождения
    mc_lon = ac.mc_line_longitude(chart["north_node_lon"], birth_jd)
    city_a, city_b = ac.nearest_astrocarto_cities(mc_lon, 2)
    lon_label = f"{abs(round(mc_lon))}° {'в.д.' if mc_lon >= 0 else 'з.д.'}"
    await send_bot(
        context, chat_id,
        f"И ещё кое-что неожиданное: в момент вашего рождения эта же точка карты стояла точно в зените "
        f"неба над одним конкретным меридианом Земли — {lon_label} Он проходит рядом с {city_a} и "
        f"{city_b}. Это реальный расчёт, не догадка: похоже, именно в ту сторону вас тянуло с самого "
        f"начала. Если у этой параллельной реальности вообще есть географические координаты — она, "
        f"скорее всего, где-то там.",
        2.4,
    )

    # 6. ценность уже прожитого — чтобы не обесценить настоящую жизнь
    await send_bot(context, chat_id, validation, 1.4)

    # 7. шанс — ближайшее окно, когда легче сделать шаг в эту сторону
    power_hits = []
    for planet_key in ["mercury", "venus", "mars", "jupiter", "saturn"]:
        for t in ac.find_house_ingresses(planet_key, house_num, chart["rising"]["sign"], now, 730):
            power_hits.append({"planet_key": planet_key, "day_offset": t, "date_label": ac.jd_to_date_label(now + t)})
    power_hits.sort(key=lambda h: h["day_offset"])
    if power_hits:
        h = power_hits[0]
        await send_bot(
            context, chat_id,
            f"Хорошая новость: граница между этими двумя реальностями не окончательная. 📅 {h['date_label']}. "
            f"{ct.PLANET_REASON[h['planet_key']]}, прямо там, где живёт этот нереализованный путь. "
            f"Особенно легко в этот день сделать шаг в сторону {tie}. {ct.PLANET_WEIGHT[h['planet_key']]}",
            1.8,
        )

    # 8. что делать — теперь все три этапа сразу и бесплатно
    phase3 = ct2.UNLIVED_PLAN_PHASE_3[str(house_num)]
    await send_bot(
        context, chat_id,
        f"✅ Что можно сделать уже сейчас — план на три месяца:\n\n"
        f"📍 Первые 30 дней\n{advice1}\n\n"
        f"📍 Следующие 30 дней\n{advice2}\n\n"
        f"📍 Последние 30 дней\n{phase3}",
        2.4,
    )

    # 9. следующая большая развилка (или первая, если прошлой ещё не было)
    future_hits = ac.find_transit_hits(chart["north_node_lon"], "saturn", now, 6570)
    future_major = [h for h in future_hits if h["aspect_key"] in ("conjunction", "opposition")]
    if future_major:
        nxt = future_major[0]
        event_jd = now + nxt["day_offset"]
        ey, em, _ = ac.jd_to_ymd(event_jd)
        future_age = ey - by - (1 if (em, 1) < (bm, bd) else 0)
        month_year = f"{ct.MONTHS_PREP[em - 1]} {ey}"
        template = ct.NODE_SATURN_FUTURE[nxt["aspect_key"]]
        await send_bot(
            context, chat_id,
            template.format(age=future_age, year_word=ac.year_word(future_age), month_year=month_year, tie=tie),
            2.2,
        )

    for planet_key in ["venus", "mars", "mercury", "jupiter", "saturn"]:
        if ac.is_retrograde(planet_key, birth_jd):
            await send_bot(context, chat_id, "✨ " + ct.RETRO_NARRATIVES[planet_key], 2.2)
            break

    moon_sid_lon = ac.sidereal_lon(ac.point_lon(chart["moon"]), birth_jd)
    dasha_tl = ac.dasha_timeline(birth_jd, moon_sid_lon, years_ahead=130)
    current_planet, _, _ = ac.current_dasha(dasha_tl, now)
    supports = ct.DASHA_SUPPORTS_RETURN[current_planet]
    await send_bot(
        context, chat_id,
        ct.DASHA_RETURN_TEXT[supports].format(planet=ct.DASHA_LABEL[current_planet]),
        1.3,
    )

    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("🔮 Гармония моей карты", callback_data=HARMONY_CB)],
    ])
    await context.bot.send_message(
        chat_id=chat_id,
        text="Увидеть эту дверь — не то же самое, что войти в неё. Но план у вас уже есть, шаг за шагом, "
             "на три месяца вперёд.",
        reply_markup=keyboard,
    )

    await send_menu(context, chat_id)


# ---------- гармония карты (бесплатный спидометр) и расширенный разбор (платный) ----------

async def harmony(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    chat_id = query.message.chat_id
    chart = context.user_data.get("chart")
    if not chart:
        await context.bot.send_message(chat_id=chat_id, text="Сначала пройдите разбор заново: /start")
        return

    await send_bot(context, chat_id, "Считаю аспекты между планетами и балл гармонии вашей карты…", 1.0)

    ext = ac.compute_extended_chart(chart)
    h = ac.harmony_score(ext)

    gauge_path = os.path.join("/tmp", f"harmony_{chat_id}.png")
    gauge.render_harmony_gauge(h["total"], h["planets_in_harmony"], gauge_path)

    with open(gauge_path, "rb") as f:
        await context.bot.send_photo(chat_id=chat_id, photo=f)
    try:
        os.remove(gauge_path)
    except OSError:
        pass

    await send_bot(context, chat_id, "*Как это работает*\n\n" + ct2.HARMONY_GAUGE_INTRO, 1.4, parse_mode="Markdown")
    await send_bot(context, chat_id, "*Что показывает ваш балл*\n\n" + ct2.harmony_level_text(h["total"]), 1.6, parse_mode="Markdown")

    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton(f"🪐 Узнать, какие именно планеты — {FEATURE_PRICE['extended_natal']} ₽", callback_data=EXTENDED_NATAL_CB)],
    ])
    await context.bot.send_message(
        chat_id=chat_id,
        text="Спидометр показывает общий балл. В расширенном разборе видно, какая именно планета — ваш источник силы, а какая просит больше внимания.",
        reply_markup=keyboard,
    )
    await send_menu(context, chat_id)


async def navaratri_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    chat_id = query.message.chat_id
    chart = context.user_data.get("chart")
    if not chart:
        await context.bot.send_message(chat_id=chat_id, text="Чтобы узнать свою Богиню, сначала пройдите разбор: /start")
        return
    moon_sid = ac.sidereal_lon(ac.point_lon(chart["moon"]), chart["birth_jd"])
    nak = ac.nakshatra_of(moon_sid)
    idx = ac.NAKSHATRAS.index(nak["name"])
    goddess_idx, _ = navaratri.goddess_for_nakshatra(idx)
    for i, msg in enumerate(navaratri.build_personal(nak["name"], idx, datetime.now(timezone.utc).date())):
        if i == 1:
            try:
                with open(navaratri.image_path(goddess_idx), "rb") as f:
                    await context.bot.send_photo(chat_id=chat_id, photo=f)
            except Exception as e:
                log.warning("navaratri photo failed: %s", e)
        await send_bot(context, chat_id, msg, 1.5)
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("💌 Поделиться с близким", callback_data=INVITE_CB)],
        [InlineKeyboardButton("« Назад в меню", callback_data=BACK_TO_MENU_CB)],
    ])
    await context.bot.send_message(
        chat_id=chat_id,
        text="Если хочется, чтобы близкий человек тоже узнал свою Богиню, отправьте ему ссылку на бот.",
        reply_markup=kb,
    )


async def forecast2027_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    chat_id = query.message.chat_id
    chart = context.user_data.get("chart")
    if not chart or not context.user_data.get("date_str"):
        await context.bot.send_message(chat_id=chat_id, text="Сначала пройдите разбор: /start")
        return
    if not db_has_access(chat_id, "forecast2027"):
        try:
            await send_bot(context, chat_id, "Смотрю, как 2027 год ложится на вашу карту…", 1.0)
            await send_bot(context, chat_id, forecast2027_life.teaser_text(chart, context.user_data["date_str"]), 1.6)
        except Exception:
            logging.exception("прогноз 2027: не удалось собрать тизер")
    await _forecast2027_core(chat_id, context)


FORECAST27_DELAY_HOURS = 24


def f27_get_order(chat_id):
    with db_connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT id, due_at, status FROM forecast_orders WHERE chat_id=%s ORDER BY id DESC LIMIT 1", (chat_id,))
        return cur.fetchone()


def f27_create_order(chat_id):
    delay = timedelta(minutes=2) if str(chat_id) == str(ADMIN_CHAT_ID) else timedelta(hours=FORECAST27_DELAY_HOURS)
    due = datetime.now(timezone.utc) + delay
    with db_connect() as conn, conn.cursor() as cur:
        cur.execute("INSERT INTO forecast_orders (chat_id, due_at) VALUES (%s, %s)", (chat_id, due))
        conn.commit()
    return due


def _msk(dt):
    return (dt + timedelta(hours=3)).strftime("%d.%m в %H:%M")


async def _forecast2027_core(chat_id: int, context: ContextTypes.DEFAULT_TYPE):
    chart = context.user_data.get("chart")
    date_str = context.user_data.get("date_str")
    if not chart or not date_str:
        await context.bot.send_message(chat_id=chat_id, text="Сначала пройди разбор: /start")
        return
    if not await payment_gate(chat_id, context, "forecast2027"):
        return
    order = f27_get_order(chat_id)
    if order and order[2] == "delivered":
        await _f27_deliver(context.bot, chat_id, chart, date_str, repeat=True)
        return
    if order:
        await context.bot.send_message(
            chat_id=chat_id,
            text="Мы уже работаем над твоим прогнозом. Как только он будет готов, он придёт сюда, в этот чат.")
        return
    due = f27_create_order(chat_id)
    await context.bot.send_message(
        chat_id=chat_id,
        text=("Оплата прошла, спасибо! 🔮\n\n"
              "Мы начали работу над твоим личным прогнозом на 2027 год. Собираем всё по твоей дате рождения "
              "и перепроверяем расчёты и даты, чтобы в файле всё было точно.\n\n"
              "Как только он будет готов, он придёт сюда, в этот чат. Ничего делать не нужно."))
    if ADMIN_CHAT_ID:
        try:
            await context.bot.send_message(chat_id=int(ADMIN_CHAT_ID), text=f"Новый заказ прогноза 2027: чат {chat_id}, срок до {_msk(due)} МСК.")
        except Exception:
            pass


def _f27_check(path):
    """Простая проверка файла перед отправкой: размер и число страниц."""
    if os.path.getsize(path) < 20000:
        return False
    try:
        import pymupdf
        d = pymupdf.open(path)
        text = "".join(p.get_text() for p in d)
        return len(d) >= 8 and "\ufffd" not in text
    except ImportError:
        return True


async def _f27_deliver(bot, chat_id, chart, date_str, repeat=False):
    path = os.path.join("/tmp", f"forecast2027_{chat_id}.pdf")
    try:
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, forecast2027_pdf.build, chart, date_str, path)
        if not _f27_check(path):
            raise RuntimeError("файл не прошёл проверку")
        caption = ("Твой личный прогноз на 2027 год готов. Сохрани файл: к нему удобно возвращаться в начале каждого месяца."
                   if not repeat else "Твой личный прогноз на 2027 год.")
        with open(path, "rb") as f:
            await bot.send_document(chat_id=chat_id, document=f, filename="Мой_2027_Небосвод.pdf",
                                    caption=caption, read_timeout=120, write_timeout=120)
        if ADMIN_CHAT_ID and not repeat and str(chat_id) != str(ADMIN_CHAT_ID):
            with open(path, "rb") as f:
                await bot.send_document(chat_id=int(ADMIN_CHAT_ID), document=f, filename=f"prognoz2027_{chat_id}.pdf",
                                        caption=f"Копия: отправлено клиенту {chat_id}")
        return True
    except Exception:
        logging.exception("прогноз 2027: не удалось собрать или отправить PDF (чат %s)", chat_id)
        return False
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


async def forecast27_tick(bot):
    with db_connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT id, chat_id FROM forecast_orders WHERE status='pending' AND due_at <= now() ORDER BY id LIMIT 5")
        rows = cur.fetchall()
    for oid, chat_id in rows:
        saved = db_get_saved_chart(chat_id)
        ok = False
        if saved:
            ok = await _f27_deliver(bot, chat_id, saved["chart"], saved["date_str"])
        if ok:
            with db_connect() as conn, conn.cursor() as cur:
                cur.execute("UPDATE forecast_orders SET status='delivered' WHERE id=%s", (oid,))
                conn.commit()
        else:
            with db_connect() as conn, conn.cursor() as cur:
                cur.execute("UPDATE forecast_orders SET due_at = now() + interval '15 minutes' WHERE id=%s", (oid,))
                conn.commit()
            if ADMIN_CHAT_ID:
                try:
                    await bot.send_message(chat_id=int(ADMIN_CHAT_ID), text=f"Прогноз 2027 для чата {chat_id} не собрался, повторю через 15 минут. Проверь лог.")
                except Exception:
                    pass


async def forecast27_scheduler(application):
    while True:
        try:
            if DATABASE_URL:
                await forecast27_tick(application.bot)
        except Exception:
            logging.exception("ошибка в forecast27_scheduler")
        await asyncio.sleep(60)


async def venus_retro_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    await _venus_retro_core(query.message.chat_id, context)


async def _venus_retro_core(chat_id: int, context: ContextTypes.DEFAULT_TYPE):
    chart = context.user_data.get("chart")
    if not chart:
        await context.bot.send_message(chat_id=chat_id, text="Сначала пройдите разбор: /start")
        return
    if not await payment_gate(chat_id, context, "venus_retro"):
        return
    await send_bot(context, chat_id, "Считаю, как ретроградная Венера проходит по вашей карте…", 1.0)
    from datetime import datetime as _dt, timezone as _tz
    now = _dt.now(_tz.utc)
    today_jd = ac.to_jd(now.year, now.month, now.day, 0, 0)
    data = venus_retro.compute(chart)
    dasha_label = ct.DASHA_LABEL.get(data["dasha"]) if data["dasha"] else None
    card_path = os.path.join("/tmp", f"venus_card_{chat_id}.png")
    try:
        venus_retro.render_card(chart, data, card_path, gauge.SIGN_GLYPH, today_jd=today_jd)
        with open(card_path, "rb") as f:
            await context.bot.send_photo(chat_id=chat_id, photo=f, caption="Ваша карта ретроградной Венеры. Сохраните: к ней удобно возвращаться до 16 декабря.")
    except Exception:
        logging.exception("не удалось нарисовать карточку Венеры")
    finally:
        try:
            os.remove(card_path)
        except OSError:
            pass
    for msg in venus_retro.build_messages(chart, data, dasha_label, today_jd=today_jd):
        await send_bot(context, chat_id, msg, 1.6)
    await send_venus_meditation(context, chat_id)
    await send_menu(context, chat_id)


async def send_venus_meditation(context, chat_id):
    """Медитация отправляется один раз файлом, дальше по сохранённому file_id."""
    file_id = db_kv_get("venus_meditation_file_id")
    caption = "🔔 Медитация «Возвращение к себе», 10 минут. Лучше в наушниках на тихой громкости. Включите, закройте глаза, позвольте дыханию подстроиться под музыку и следуйте за колокольчиками."
    try:
        if file_id:
            await context.bot.send_audio(chat_id=chat_id, audio=file_id, caption=caption)
            return
    except Exception:
        logging.exception("file_id медитации не сработал, отправляю файлом")
    path = os.path.join(os.path.dirname(__file__), "venus_meditation.mp3")
    with open(path, "rb") as f:
        msg = await context.bot.send_audio(
            chat_id=chat_id, audio=f, caption=caption,
            title="Возвращение к себе", performer="Небосвод", read_timeout=120, write_timeout=120,
        )
    if msg and msg.audio:
        db_kv_set("venus_meditation_file_id", msg.audio.file_id)


async def extended_natal(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    await _extended_natal_core(query.message.chat_id, context)


async def _extended_natal_core(chat_id: int, context: ContextTypes.DEFAULT_TYPE):
    chart = context.user_data.get("chart")
    if not chart:
        await context.bot.send_message(chat_id=chat_id, text="Сначала пройдите разбор заново: /start")
        return
    if not await payment_gate(chat_id, context, "extended_natal"):
        return

    if not (chart["has_time"] and chart["rising"]):
        await send_bot(
            context, chat_id,
            "Дома считаются только по точному времени рождения. Для этого разбора мне нужно и время, и город: "
            "пройдите разбор заново и укажите их, тогда пришлю полную версию, включая дома.",
            1.2,
        )

    ext = ac.compute_extended_chart(chart)
    has_houses = ext["houses"] is not None
    h = ac.harmony_score(ext)

    await send_bot(context, chat_id, ct2.EXTENDED_METHODOLOGY_TEXT, 1.6, parse_mode="Markdown")
    await send_bot(context, chat_id, "Собираю расширенный разбор — десять планет и три дополнительные точки…", 1.0)

    wheel_path = os.path.join("/tmp", f"wheel_{chat_id}.png")
    lons = {key: ac.SIGNS.index(ext[key]["sign"]) * 30 + ext[key]["deg"] for key in ac.EXTENDED_PLANET_KEYS}
    asc_lon = ac.ascendant(chart["birth_jd"], chart["city"]["lat"], chart["city"]["lon"]) if has_houses else 0
    wheel.render_natal_wheel(lons, asc_lon, h["pairs"], wheel_path, has_houses=has_houses)
    with open(wheel_path, "rb") as f:
        await context.bot.send_photo(chat_id=chat_id, photo=f)
    try:
        os.remove(wheel_path)
    except OSError:
        pass

    planet_order = ac.EXTENDED_PLANET_KEYS
    planet_label = {
        "sun": "☀️ Солнце", "moon": "🌙 Луна", "mercury": "☿️ Меркурий", "venus": "♀️ Венера",
        "mars": "♂️ Марс", "jupiter": "♃ Юпитер", "saturn": "♄ Сатурн",
        "uranus": "♅ Уран", "neptune": "♆ Нептун", "pluto": "♇ Плутон",
    }
    planet_name_clean = {
        "sun": "Солнце", "moon": "Луна", "mercury": "Меркурий", "venus": "Венера", "mars": "Марс",
        "jupiter": "Юпитер", "saturn": "Сатурн", "uranus": "Уран", "neptune": "Нептун", "pluto": "Плутон",
    }
    sign_texts_by_planet = ct2.EXT_SIGN_TEXTS

    for key in planet_order:
        p = ext[key]
        sign_idx = ac.SIGNS.index(p["sign"])
        house_num = ext["houses"][key] if has_houses else None

        card_path = os.path.join("/tmp", f"card_{chat_id}_{key}.png")
        cards.render_point_card(
            wheel.PLANET_GLYPH[key], planet_name_clean[key], wheel.ZODIAC_GLYPH[sign_idx], p["sign"],
            house_num, h["per_planet"][key], card_path,
        )
        with open(card_path, "rb") as f:
            await context.bot.send_photo(chat_id=chat_id, photo=f)
        try:
            os.remove(card_path)
        except OSError:
            pass

        lines = [f"*{planet_label[key]} в {ac.SIGN_PREPOSITIONAL[p['sign']]}*", "", sign_texts_by_planet[key][p["sign"]]]
        if has_houses:
            lines.append("")
            lines.append(ct2.PLANET_HOUSE_TEXTS[key][house_num])
        lines.append("")
        lines.append(f"*{ct2.PRACTICE_LABEL[key]}.* {ct2.PLANET_PRACTICE_TEXTS[key]}")
        await send_bot(context, chat_id, "\n".join(lines), 1.3, parse_mode="Markdown")

    point_label = {"lilith": "⚸ Лилит", "vertex": "🔺 Вертекс", "fortune": "🍀 Парс Фортуны"}
    point_sign_texts = {"lilith": ct2.LILITH_TEXTS, "vertex": ct2.VERTEX_TEXTS, "fortune": ct2.FORTUNE_TEXTS}
    point_house_texts = {"lilith": ct2.LILITH_HOUSE_TEXTS, "vertex": ct2.VERTEX_HOUSE_TEXTS, "fortune": ct2.FORTUNE_HOUSE_TEXTS}

    point_glyph = {"lilith": "⚸", "vertex": "Vx", "fortune": "⊗"}
    point_name_clean = {"lilith": "Лилит", "vertex": "Вертекс", "fortune": "Парс Фортуны"}

    for key in ac.POINT_KEYS:
        p = ext.get(key)
        if p is None:
            continue
        sign_idx = ac.SIGNS.index(p["sign"])
        house_num = ext["houses"][key] if has_houses else None

        card_path = os.path.join("/tmp", f"card_{chat_id}_{key}.png")
        cards.render_point_card(
            point_glyph[key], point_name_clean[key], wheel.ZODIAC_GLYPH[sign_idx], p["sign"],
            house_num, None, card_path,
        )
        with open(card_path, "rb") as f:
            await context.bot.send_photo(chat_id=chat_id, photo=f)
        try:
            os.remove(card_path)
        except OSError:
            pass

        lines = [f"*{point_label[key]} в {ac.SIGN_PREPOSITIONAL[p['sign']]}*", "", point_sign_texts[key][p["sign"]]]
        if has_houses:
            lines.append("")
            lines.append(point_house_texts[key][house_num])
        lines.append("")
        lines.append(f"*{ct2.PRACTICE_LABEL[key]}.* {ct2.PLANET_PRACTICE_TEXTS[key]}")
        await send_bot(context, chat_id, "\n".join(lines), 1.3, parse_mode="Markdown")

    h = ac.harmony_score(ext)
    strongest = max(h["per_planet"], key=h["per_planet"].get)
    weakest = min(h["per_planet"], key=h["per_planet"].get)
    await send_bot(
        context, chat_id,
        f"*Главный вывод по гармонии карты*\n\n"
        f"{planet_label[strongest]} у вас в самых слаженных аспектах с остальными планетами — это ваш надёжный "
        f"источник силы, на него стоит опираться в первую очередь, когда решение даётся тяжело.\n\n"
        f"А {planet_label[weakest]} чаще в напряжении с другими планетами — с этой сферой стоит работать "
        f"осознанно, не пускать на самотёк: именно там практика из разбора выше принесёт больше всего пользы.",
        1.8, parse_mode="Markdown",
    )

    await send_menu(context, chat_id)


# ---------- прогноз ----------

async def forecast(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    chat_id = query.message.chat_id
    chart = context.user_data.get("chart")
    if not chart:
        await context.bot.send_message(chat_id=chat_id, text="Сначала пройдите разбор заново: /start")
        return

    await send_bot(context, chat_id,
                    "Смотрю, где транзитный Юпитер и Сатурн подходят к вашим Солнцу и Луне в ближайшие два года…",
                    1.2)

    now = ac.to_jd(date.today().year, date.today().month, date.today().day, 0, 0)
    hits = context.user_data.get("forecast")
    if hits is None:
        hits = ac.compute_forecast(chart, now, window_days=730)
        context.user_data["forecast"] = hits

    if not hits:
        await send_bot(
            context, chat_id,
            "В ближайшие два года Юпитер и Сатурн не образуют точных аспектов к вашим Солнцу и Луне. "
            "Это не значит, что ничего не происходит, просто главные переключатели сейчас не здесь. "
            "Более полная картина потребует остальных планет и домов.",
            1.2,
        )
    else:
        moon_sid_lon = ac.sidereal_lon(ac.point_lon(chart["moon"]), chart["birth_jd"])
        dasha_tl = ac.dasha_timeline(chart["birth_jd"], moon_sid_lon, years_ahead=130)
        for h in hits[:6]:
            text = ct.TRANSIT_TEXTS[h["planet_key"]][h["point_key"]][h["aspect_key"]]
            text = text[0].upper() + text[1:]
            house_note = ""
            if chart["has_time"] and chart["rising"]:
                house_num = ac.house_of_sign(h["transit_sign"], chart["rising"]["sign"])
                info = ct.HOUSE_INFO[house_num]
                house_note = (f" Сейчас {ct.PLANET_LABEL[h['planet_key']]} идёт через ваш {info['label']}, "
                              f"и заметнее всего это отразится на {info['tie']}.")
            event_jd = now + h["day_offset"]
            event_planet, _, _ = ac.current_dasha(dasha_tl, event_jd)
            dasha_note = f" К этой дате у вас будет идти период {ct.DASHA_LABEL[event_planet]}."
            await send_bot(
                context, chat_id,
                f"{h['date_label']}: {ct.PLANET_LABEL[h['planet_key']]} образует {ct.ASPECT_ACCUSATIVE[h['aspect_key']]} "
                f"с {ct.NATAL_INSTRUMENTAL[h['point_key']]}. {text}{house_note}{dasha_note}",
                0.95,
            )
        if len(hits) > 6:
            await send_bot(context, chat_id,
                            f"Это первые 6 дат из {len(hits)} найденных на два года вперёд, остальные дальше по времени.",
                            0.7)

    natal_points = {"sun": ac.point_lon(chart["sun"]), "moon": ac.point_lon(chart["moon"])}
    if chart["has_time"] and chart["rising"]:
        natal_points["rising"] = ac.point_lon(chart["rising"])
    eclipse_hits = ac.find_personal_eclipses(natal_points, now)
    if eclipse_hits:
        h = eclipse_hits[0]
        await send_bot(
            context, chat_id,
            f"🌑 И ещё, отдельно: {ac.jd_to_date_label(h['jd'])} затмение, одно из самых сильных, редких событий в астрологии вообще, "
            f"ложится почти точно на вашу личную точку карты, с орбисом {h['orb']}°.\n\n"
            f"{ct.ECLIPSE_TEXTS[h['type'] + '_' + h['point']]}",
            2.0,
        )

    await send_menu(context, chat_id)


async def restart_button(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    chat_id = query.message.chat_id
    context.user_data.clear()
    db_clear_chart(chat_id)
    await send_bot(context, chat_id,
                    "Хорошо, начинаем заново.", 0.5,
                    reply_markup=gender_keyboard())
    return ASK_GENDER


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    await update.message.reply_text("Хорошо, остановились. Наберите /start, когда захотите начать заново.",
                                     reply_markup=ReplyKeyboardRemove())
    return ConversationHandler.END


# Ссылки на приложение и его цикл событий: нужны HTTP-потоку, чтобы отправлять сообщения
_APP = None
_LOOP = None
GAME_ORIGIN = "https://nebosvod-landing.onrender.com"


def _check_webapp_init_data(init_data):
    """Проверка подписи Telegram Mini App. Возвращает id пользователя или None."""
    token = os.environ.get("BOT_TOKEN", "")
    try:
        pairs = dict(urllib.parse.parse_qsl(init_data, keep_blank_values=True))
        their_hash = pairs.pop("hash", "")
        check = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
        secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
        ours = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
        if not their_hash or not hmac.compare_digest(ours, their_hash):
            return None
        if int(pairs.get("auth_date", "0")) < datetime.now(timezone.utc).timestamp() - 86400:
            return None
        return int(json.loads(pairs.get("user", "{}")).get("id"))
    except Exception:
        return None


async def _send_game_story(chat_id, jpeg_bytes):
    share_url = "https://t.me/share/url?" + urllib.parse.urlencode({
        "url": "https://t.me/nebosvod_astro_bot?start=game_story",
        "text": "Я собираю своё созвездие в Небосводе. Попробуй, это минута тишины среди звёзд 🌌",
    })
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("↗️ Отправить подруге", url=share_url)],
        [InlineKeyboardButton("🌌 Вернуться к звёздам", web_app=WebAppInfo(url=GAME_URL))],
    ])
    await _APP.bot.send_photo(
        chat_id=chat_id, photo=jpeg_bytes,
        caption="Ваше созвездие ✨\n\nСохраните картинку и выложите в сторис. "
                "Или отправьте подруге: пусть соберёт своё.",
        reply_markup=kb,
    )


# ---------- «Две орбиты»: игра вдвоём ----------
PAIR_SIGNS = {"Овен", "Телец", "Близнецы", "Рак", "Лев", "Дева", "Весы", "Скорпион", "Стрелец", "Козерог", "Водолей", "Рыбы"}
PAIR_COLS = "code, a_id, a_name, a_sign, a_stars, b_id, b_name, b_sign, b_stars"


def _pair_row(cur, code):
    cur.execute(f"SELECT {PAIR_COLS} FROM game_pairs WHERE code=%s", (code,))
    r = cur.fetchone()
    if not r:
        return None
    keys = ["code", "a_id", "a_name", "a_sign", "a_stars", "b_id", "b_name", "b_sign", "b_stars"]
    return dict(zip(keys, r))


def _pair_public(p, me):
    side = "a" if p["a_id"] == me else ("b" if p["b_id"] == me else None)
    return {
        "code": p["code"], "me": side,
        "a": {"name": p["a_name"], "sign": p["a_sign"], "stars": p["a_stars"]},
        "b": {"name": p["b_name"], "sign": p["b_sign"], "stars": p["b_stars"]} if p["b_id"] else None,
    }


def pair_create(uid, name, sign):
    code = uuid.uuid4().hex[:8]
    with db_connect() as conn, conn.cursor() as cur:
        cur.execute("INSERT INTO game_pairs (code, a_id, a_name, a_sign) VALUES (%s,%s,%s,%s)", (code, uid, name, sign))
        conn.commit()
        return _pair_public(_pair_row(cur, code), uid)


def pair_join_or_get(uid, name, sign, code):
    with db_connect() as conn, conn.cursor() as cur:
        p = _pair_row(cur, code)
        if not p:
            return None, None
        joined = None
        if p["a_id"] != uid and not p["b_id"] and sign in PAIR_SIGNS:
            cur.execute("UPDATE game_pairs SET b_id=%s, b_name=%s, b_sign=%s, updated=now() WHERE code=%s AND b_id IS NULL",
                        (uid, name, sign, code))
            conn.commit()
            p = _pair_row(cur, code)
            joined = p["a_id"] if p["b_id"] == uid else None
        return _pair_public(p, uid), joined


def pair_add_stars(uid, code, stars):
    stars = max(0, min(int(stars), 300))
    with db_connect() as conn, conn.cursor() as cur:
        p = _pair_row(cur, code)
        if not p:
            return None, None
        if p["a_id"] == uid:
            cur.execute("UPDATE game_pairs SET a_stars=a_stars+%s, updated=now() WHERE code=%s", (stars, code))
            other = p["b_id"]
        elif p["b_id"] == uid:
            cur.execute("UPDATE game_pairs SET b_stars=b_stars+%s, updated=now() WHERE code=%s", (stars, code))
            other = p["a_id"]
        else:
            return None, None
        conn.commit()
        return _pair_public(_pair_row(cur, code), uid), other


def _pair_url(code):
    return f"{GAME_URL}?pair={code}"


async def _pair_notify(chat_id, text, code):
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("🌌 В наше небо", web_app=WebAppInfo(url=_pair_url(code)))]])
    await _APP.bot.send_message(chat_id=chat_id, text=text, reply_markup=kb)


def _webapp_user(init_data):
    """id и имя пользователя из подписанных данных Mini App."""
    uid = _check_webapp_init_data(init_data)
    if not uid:
        return None, None
    try:
        user = json.loads(dict(urllib.parse.parse_qsl(init_data)).get("user", "{}"))
        name = (user.get("first_name") or "").strip()[:40] or "Ваша пара"
    except Exception:
        name = "Ваша пара"
    return uid, name


def handle_pair_request(path, data):
    """Возвращает (статус, ответ). Вызывается из HTTP-потока."""
    uid, name = _webapp_user(data.get("initData", ""))
    if not uid:
        return 403, {"ok": False}
    if not DATABASE_URL:
        return 503, {"ok": False}
    sign = data.get("sign", "")
    code = re.sub(r"[^0-9a-f]", "", str(data.get("code", "")))[:8]
    if path == "/pair/create":
        if sign not in PAIR_SIGNS:
            return 400, {"ok": False}
        return 200, {"ok": True, "pair": pair_create(uid, name, sign)}
    if path == "/pair/state":
        pair, joined_owner = pair_join_or_get(uid, name, sign, code)
        if not pair:
            return 404, {"ok": False}
        if joined_owner and _APP and _LOOP:
            asyncio.run_coroutine_threadsafe(_pair_notify(
                joined_owner, f"{name} принял(а) приглашение 💞 Теперь у вас общее небо. Ловите звёзды вместе: "
                              f"чем больше соберёте, тем больше небо расскажет о вашей паре.", code), _LOOP)
        return 200, {"ok": True, "pair": pair}
    if path == "/pair/score":
        stars = data.get("stars", 0)
        pair, other = pair_add_stars(uid, code, stars)
        if not pair:
            return 404, {"ok": False}
        if other and int(stars) > 0 and _APP and _LOOP:
            total = pair["a"]["stars"] + (pair["b"]["stars"] if pair["b"] else 0)
            asyncio.run_coroutine_threadsafe(_pair_notify(
                other, f"{name} поймал(а) {int(stars)} звёзд в ваше общее небо. Всего у вас уже {total} 🌌\nТвой ход.", code), _LOOP)
        return 200, {"ok": True, "pair": pair}
    return 404, {"ok": False}


class _HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"Nebosvod bot is running")

    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", GAME_ORIGIN)
        self.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.end_headers()

    def do_POST(self):
        """Картинка для сторис из игры: проверяем подпись Telegram и шлём картинку в чат."""
        status = 400
        try:
            if self.path.rstrip("/").startswith("/pair/"):
                length = int(self.headers.get("Content-Length", "0"))
                data = json.loads(self.rfile.read(min(length, 100_000)).decode("utf-8")) if length else {}
                status, body = handle_pair_request(self.path.rstrip("/"), data)
                self.send_response(status)
                self._cors()
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(body, ensure_ascii=False).encode("utf-8"))
                return
            if self.path.rstrip("/") == "/game/me":
                length = int(self.headers.get("Content-Length", "0"))
                data = json.loads(self.rfile.read(min(length, 100_000)).decode("utf-8")) if length else {}
                uid = _check_webapp_init_data(data.get("initData", ""))
                body = {"ok": False}
                if uid and DATABASE_URL:
                    with db_connect() as conn, conn.cursor() as cur:
                        cur.execute("SELECT date_str FROM users WHERE chat_id=%s", (uid,))
                        row = cur.fetchone()
                    if row and row[0] and re.match(r"^\d{4}-\d{2}-\d{2}$", row[0]):
                        body = {"ok": True, "date": row[0]}
                self.send_response(200 if uid else 403)
                self._cors()
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(body).encode("utf-8"))
                return
            if self.path.rstrip("/") == "/game/story":
                length = int(self.headers.get("Content-Length", "0"))
                if 0 < length <= 4_000_000:
                    data = json.loads(self.rfile.read(length).decode("utf-8"))
                    chat_id = _check_webapp_init_data(data.get("initData", ""))
                    image = data.get("image", "")
                    if not chat_id:
                        status = 403
                    elif image.startswith("data:image/jpeg;base64,") and _APP and _LOOP:
                        jpeg = base64.b64decode(image.split(",", 1)[1])
                        fut = asyncio.run_coroutine_threadsafe(_send_game_story(chat_id, jpeg), _LOOP)
                        fut.result(timeout=30)
                        status = 200
                        log.info("картинка игры для сторис отправлена %s", chat_id)
                else:
                    status = 413
            else:
                status = 404
        except Exception:
            logging.exception("ошибка при отправке картинки игры")
            status = 500
        self.send_response(status)
        self._cors()
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"ok":true}' if status == 200 else b'{"ok":false}')

    def log_message(self, format, *args):
        pass  # не засоряем логи проверками на живость


def _run_health_server(server):
    try:
        server.serve_forever()
    except Exception:
        logging.exception("health-сервер упал и больше не отвечает на проверки Render/UptimeRobot")


def start_health_server():
    """Render (и похожие площадки) ждут, что сервис слушает порт.
    Сам бот работает через постоянный опрос Telegram и порт не использует,
    так что здесь просто открываем его для проверки, что сервис жив.
    Ошибку в потоке теперь обязательно логируем, раньше поток мог тихо
    упасть, а основной бот продолжал бы работать как ни в чём не бывало,
    снаружи же Render показывал бы 502, будто всё мертво."""
    port = int(os.environ.get("PORT", "8080"))
    try:
        server = ThreadingHTTPServer(("0.0.0.0", port), _HealthHandler)
    except OSError:
        logging.exception("health-сервер не смог занять порт %s, вероятно порт уже занят", port)
        return
    threading.Thread(target=_run_health_server, args=(server,), daemon=True).start()
    log.info("health-сервер слушает порт %s", port)


async def broadcast(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    text = update.message.text or ""
    parts = text.split(maxsplit=2)
    if len(parts) < 3 or parts[1] != BROADCAST_PASSWORD or not BROADCAST_PASSWORD:
        await update.message.reply_text("Формат: /broadcast пароль текст сообщения")
        return
    message = parts[2]
    users = db_all_users()
    sent, failed = 0, 0
    for uid in users:
        try:
            await context.bot.send_message(chat_id=uid, text=message)
            sent += 1
        except Exception:
            failed += 1
        await asyncio.sleep(0.05)
    await update.message.reply_text(f"Разослано: {sent}, не доставлено: {failed}, всего в базе: {len(users)}.")


async def stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    text = update.message.text or ""
    parts = text.split(maxsplit=1)
    if len(parts) < 2 or parts[1] != BROADCAST_PASSWORD or not BROADCAST_PASSWORD:
        await update.message.reply_text("Формат: /stats пароль")
        return
    if not DATABASE_URL:
        await update.message.reply_text("База данных не подключена.")
        return
    try:
        with db_connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM users")
            total = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM users WHERE first_seen > now() - interval '7 days'")
            week = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM users WHERE first_seen > now() - interval '1 day'")
            day = cur.fetchone()[0]
            cur.execute(
                "SELECT CASE WHEN source LIKE 'ref\\_%%' THEN 'приглашения друзей' WHEN source LIKE 'pair\\_%%' THEN 'игра вдвоём' ELSE COALESCE(source, 'без метки') END AS src, COUNT(*) FROM users "
                "WHERE first_seen > now() - interval '14 days' "
                "GROUP BY src ORDER BY COUNT(*) DESC LIMIT 15"
            )
            by_source = cur.fetchall()
            cur.execute("SELECT COUNT(*) FROM users WHERE chart_json IS NOT NULL")
            finished = cur.fetchone()[0]
            cur.execute(
                "SELECT feature, COUNT(*), COALESCE(SUM(amount),0) FROM payments "
                "WHERE status='succeeded' AND amount > 0 GROUP BY feature ORDER BY COUNT(*) DESC"
            )
            by_feature = cur.fetchall()
            cur.execute("SELECT COUNT(*), COALESCE(SUM(amount),0) FROM payments WHERE status='succeeded' AND amount > 0")
            paid_count, paid_sum = cur.fetchone()
            cur.execute("SELECT COUNT(*), COUNT(*) FILTER (WHERE rewarded) FROM referrals")
            ref_total, ref_done = cur.fetchone()
            cur.execute(
                "SELECT COUNT(DISTINCT chat_id) FILTER (WHERE kind='open'), "
                "COUNT(DISTINCT chat_id) FILTER (WHERE kind='answer'), "
                "COUNT(*) FILTER (WHERE kind='answer'), "
                "COUNT(DISTINCT chat_id) FILTER (WHERE kind='open' AND created > now() - interval '7 days'), "
                "COUNT(*) FILTER (WHERE kind='answer' AND created > now() - interval '7 days'), "
                "COUNT(DISTINCT chat_id) FILTER (WHERE kind='open' AND created > now() - interval '1 day'), "
                "COUNT(*) FILTER (WHERE kind='answer' AND created > now() - interval '1 day') "
                "FROM oracle_events"
            )
            o_open, o_users, o_answers, o_open7, o_ans7, o_open1, o_ans1 = cur.fetchone()
    except Exception as e:
        await update.message.reply_text(f"Не удалось посчитать: {e}")
        return
    source_lines = "\n".join(f"  {name}: {count}" for name, count in by_source) or "  нет данных"
    feature_lines = "\n".join(
        f"  {FEATURE_LABEL.get(name, name)}: {count} шт. на {amount:.0f}₽" for name, count, amount in by_feature
    ) or "  пока нет оплат"
    await update.message.reply_text(
        f"Всего заходило в бота: {total}.\nЗа последние 7 дней: {week}.\nЗа последние сутки: {day}.\n"
        f"Дошли до бесплатного разбора: {finished}.\n\n"
        f"По источникам за 14 дней:\n{source_lines}\n\n"
        f"Оплаты всего: {paid_count} шт. на {paid_sum:.0f}₽\n{feature_lines}\n\n"
        f"Приглашения друзей: пришли по ссылкам {ref_total}, прошли разбор и принесли подарок {ref_done}.\n\n"
        f"Квантовый оракул (с момента запуска):\n"
        f"  открыли раздел: {o_open} чел. (за 7 дней {o_open7}, за сутки {o_open1})\n"
        f"  получили ответ: {o_users} чел., всего ответов {o_answers} (за 7 дней {o_ans7}, за сутки {o_ans1})\n"
        f"  ответов на человека: {(o_answers / o_users) if o_users else 0:.1f}"
    )


# ---------- Ежедневный пост в канал ----------
CHANNEL_ID = os.environ.get("CHANNEL_ID", "@nebosvod_astro")
CHANNEL_POST_UTC_HOUR = 5  # 08:00 по Москве
CHANNEL_BOT_LINK = "https://t.me/nebosvod_astro_bot?start=channel"


def db_kv_get(key):
    if not DATABASE_URL:
        return None
    try:
        with db_connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT value FROM kv WHERE key=%s", (key,))
            row = cur.fetchone()
            return row[0] if row else None
    except Exception:
        logging.exception("kv: не удалось прочитать")
        return None


def db_kv_set(key, value):
    if not DATABASE_URL:
        return
    try:
        with db_connect() as conn, conn.cursor() as cur:
            cur.execute("INSERT INTO kv (key, value) VALUES (%s, %s) ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value", (key, value))
            conn.commit()
    except Exception:
        logging.exception("kv: не удалось записать")


def _msk_today():
    from datetime import datetime as _dt, timezone as _tz
    return (_dt.now(_tz.utc) + timedelta(hours=3)).date()


async def post_daily_to_channel(bot, force=False):
    """Публикует пост «Небо на сегодня» в канал. Не повторяет пост, если
    сегодня он уже вышел (дата хранится в базе, переживает перезапуски)."""
    today = _msk_today()
    if not force and db_kv_get("channel_last_post") == today.isoformat():
        return False
    text = daily.build_daily_post(today, CHANNEL_BOT_LINK)
    await bot.send_message(chat_id=CHANNEL_ID, text=text, parse_mode="HTML", disable_web_page_preview=True)
    db_kv_set("channel_last_post", today.isoformat())
    log.info("Пост дня опубликован в %s", CHANNEL_ID)
    return True


async def post_midday_to_channel(bot, force=False):
    today = _msk_today()
    if not force and db_kv_get("channel_mid_last") == today.isoformat():
        return False
    kind, payload = channel_content.midday_item(today)
    if kind == "poll":
        q, opts = payload
        await bot.send_poll(chat_id=CHANNEL_ID, question=q, options=opts, is_anonymous=True)
    else:
        await bot.send_message(chat_id=CHANNEL_ID, text=payload, parse_mode="HTML", disable_web_page_preview=True)
    db_kv_set("channel_mid_last", today.isoformat())
    return True


async def post_evening_to_channel(bot, force=False):
    today = _msk_today()
    if not force and db_kv_get("channel_eve_last") == today.isoformat():
        return False
    await bot.send_message(chat_id=CHANNEL_ID, text=channel_content.nakshatra_post(today),
                           parse_mode="HTML", disable_web_page_preview=True)
    db_kv_set("channel_eve_last", today.isoformat())
    return True


async def channel_scheduler(application):
    """Раз в 5 минут проверяет, не пора ли публиковать. Окно публикации —
    с 08:00 до 13:00 по Москве, чтобы после перезапуска сервера утренний
    пост всё равно вышел, но не посреди ночи."""
    from datetime import datetime as _dt, timezone as _tz
    while True:
        try:
            now = _dt.now(_tz.utc)
            if CHANNEL_POST_UTC_HOUR <= now.hour < CHANNEL_POST_UTC_HOUR + 5:
                await post_daily_to_channel(application.bot)
        except Exception:
            logging.exception("не удалось опубликовать пост дня")
        try:
            mins = now.hour * 60 + now.minute
            if 10 * 60 <= mins < 13 * 60:          # 13:00–16:00 мск
                await post_midday_to_channel(application.bot)
            if 16 * 60 + 30 <= mins < 19 * 60:     # 19:30–22:00 мск
                await post_evening_to_channel(application.bot)
        except Exception:
            logging.exception("не удалось опубликовать дневной/вечерний пост")
        await asyncio.sleep(300)


def db_weekly_targets():
    with db_connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT chat_id, chart_json FROM users WHERE chart_json IS NOT NULL AND NOT weekly_off")
        return cur.fetchall()


def db_set_weekly_off(chat_id, off):
    with db_connect() as conn, conn.cursor() as cur:
        cur.execute("UPDATE users SET weekly_off=%s WHERE chat_id=%s", (off, chat_id))
        conn.commit()


def db_due_reminders():
    """Неоплаченные попытки старше суток (но не старше двух), по которым не было
    оплаты. Напоминание приходит человеку только один раз за всё время."""
    with db_connect() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT DISTINCT p.chat_id, p.feature FROM payments p "
            "WHERE p.status='pending' AND NOT p.reminded "
            "AND p.created_at < now() - interval '24 hours' AND p.created_at > now() - interval '48 hours' "
            "AND NOT EXISTS (SELECT 1 FROM payments q WHERE q.chat_id=p.chat_id AND q.feature=p.feature "
            "AND q.status='succeeded' AND q.created_at > p.created_at - interval '1 hour') "
            "AND NOT EXISTS (SELECT 1 FROM payments r WHERE r.chat_id=p.chat_id AND r.reminded)"
        )
        return cur.fetchall()


def db_mark_reminded(chat_id, feature):
    with db_connect() as conn, conn.cursor() as cur:
        cur.execute("UPDATE payments SET reminded=TRUE WHERE chat_id=%s AND feature=%s", (chat_id, feature))
        conn.commit()


def weekly_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📋 Открыть меню", callback_data=BACK_TO_MENU_CB)],
        [InlineKeyboardButton("🔕 Не присылать недельный прогноз", callback_data=WEEKLY_OFF_CB)],
    ])


async def send_weekly_all(bot, week_start):
    sent = 0
    for chat_id, chart_json in db_weekly_targets():
        try:
            text = retention.build_weekly(json.loads(chart_json), week_start)
            await bot.send_message(chat_id=chat_id, text=text, reply_markup=weekly_keyboard())
            sent += 1
        except Exception as e:
            logging.info("недельный прогноз не доставлен %s: %s", chat_id, e)
        await asyncio.sleep(0.15)
    return sent


async def retention_tick(bot):
    from datetime import datetime as _dt
    now_msk = _dt.now(retention.MSK)
    # понедельник, 08:00–13:00 по Москве
    if now_msk.weekday() == 0 and 8 <= now_msk.hour < 13:
        week_start = now_msk.replace(hour=0, minute=0, second=0, microsecond=0)
        key = f"weekly_moon_{week_start.date().isoformat()}"
        if not db_kv_get(key):
            db_kv_set(key, "sending")
            n = await send_weekly_all(bot, week_start)
            db_kv_set(key, f"sent {n}")
            logging.info("недельный прогноз отправлен: %s", n)
    # важные дни и объявления: в свой час по Москве (по умолчанию 19:00), не позже 22:00
    for ev in special_days.due(now_msk.date().isoformat()):
        if ev.get("hour", 19) <= now_msk.hour < 22:
            key = f"special_{ev['id']}"
            if db_kv_get(key):
                continue
            db_kv_set(key, "sending")
            n = await send_special_all(bot, ev)
            db_kv_set(key, f"sent {n}")
            logging.info("важный день %s отправлен: %s", ev["id"], n)
    # напоминания об оплате только днём
    if 10 <= now_msk.hour < 21:
        done = set()
        for chat_id, feature in db_due_reminders():
            db_mark_reminded(chat_id, feature)
            if chat_id in done:
                continue
            done.add(chat_id)
            label = FEATURE_LABEL.get(feature)
            if not label:
                continue
            kb = InlineKeyboardMarkup([[InlineKeyboardButton("🌙 Открыть", callback_data=feature)],
                                       [InlineKeyboardButton("📋 Меню", callback_data=BACK_TO_MENU_CB)]])
            try:
                await bot.send_message(chat_id=chat_id, text=retention.reminder_text(label, feature), reply_markup=kb)
            except Exception as e:
                logging.info("напоминание не доставлено %s: %s", chat_id, e)


def db_alert_targets():
    with db_connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT chat_id FROM users WHERE NOT alerts_off")
        return [row[0] for row in cur.fetchall()]


def db_set_alerts_off(chat_id, off):
    with db_connect() as conn, conn.cursor() as cur:
        cur.execute("UPDATE users SET alerts_off=%s WHERE chat_id=%s", (off, chat_id))
        conn.commit()


def special_keyboard(kinds):
    labels = {
        "tomorrow": ("🌅 Что ждёт меня завтра", TOMORROW_CB),
        "navaratri": ("🪔 Моя Богиня Наваратри", NAVARATRI_CB),
        "forecast": ("🔭 Мои важные даты", FORECAST_CB),
        "oracle": ("✨ Задать вопрос", ORACLE_CB),
    }
    rows = []
    for k in kinds:
        if k == "game":
            rows.append([InlineKeyboardButton("🌌 Немного неба: игра", web_app=WebAppInfo(url=GAME_URL))])
        elif k in labels:
            text, cb = labels[k]
            rows.append([InlineKeyboardButton(text, callback_data=cb)])
    rows.append([InlineKeyboardButton("🔕 Не присылать о важных днях", callback_data=ALERTS_OFF_CB)])
    return InlineKeyboardMarkup(rows)


async def send_special_all(bot, ev):
    sent = 0
    kb = special_keyboard(ev.get("buttons", []))
    for chat_id in db_alert_targets():
        try:
            await bot.send_message(chat_id=chat_id, text=ev["text"], reply_markup=kb)
            sent += 1
        except Exception as e:
            logging.info("важный день не доставлен %s: %s", chat_id, e)
        await asyncio.sleep(0.05)
    return sent


async def alerts_off(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    db_set_alerts_off(query.message.chat_id, True)
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("🔔 Включить обратно", callback_data=ALERTS_ON_CB)]])
    await context.bot.send_message(chat_id=query.message.chat_id,
                                   text="Хорошо, о важных днях больше писать не буду. Если захотите вернуть, нажмите кнопку ниже.",
                                   reply_markup=kb)


async def alerts_on(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    db_set_alerts_off(query.message.chat_id, False)
    await context.bot.send_message(chat_id=query.message.chat_id,
                                   text="Готово, накануне важных дней снова напишу 🌙")


async def special_preview(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/special_preview пароль — прислать себе ближайшие сообщения о важных днях (никому больше не уходят)."""
    parts = (update.message.text or "").split(maxsplit=1)
    if len(parts) < 2 or parts[1] != BROADCAST_PASSWORD or not BROADCAST_PASSWORD:
        await update.message.reply_text("Формат: /special_preview пароль")
        return
    from datetime import datetime as _dt
    today = _dt.now(retention.MSK).date().isoformat()
    for ev in special_days.upcoming(today):
        await update.message.reply_text(f"[уйдёт {ev['send_on']} в {ev.get('hour', 19)}:00 мск]\n\n{ev['text']}",
                                        reply_markup=special_keyboard(ev.get("buttons", [])))


async def retention_scheduler(application):
    while True:
        try:
            if DATABASE_URL:
                await retention_tick(application.bot)
        except Exception:
            logging.exception("ошибка в retention_scheduler")
        await asyncio.sleep(600)


async def weekly_off(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    db_set_weekly_off(query.message.chat_id, True)
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("🔔 Включить обратно", callback_data=WEEKLY_ON_CB)]])
    await context.bot.send_message(chat_id=query.message.chat_id,
                                   text="Хорошо, недельный прогноз больше не придёт. Если захотите вернуть, нажмите кнопку ниже.",
                                   reply_markup=kb)


async def weekly_on(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    db_set_weekly_off(query.message.chat_id, False)
    await context.bot.send_message(chat_id=query.message.chat_id, text="Готово, по понедельникам снова пришлю вашу неделю по Луне 🌙")


async def weekly_preview(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/weekly_preview пароль — прислать себе свою неделю по Луне (с текущего понедельника)."""
    from datetime import datetime as _dt, timedelta as _td
    parts = (update.message.text or "").split(maxsplit=1)
    if len(parts) < 2 or parts[1] != BROADCAST_PASSWORD or not BROADCAST_PASSWORD:
        await update.message.reply_text("Формат: /weekly_preview пароль")
        return
    chart = context.user_data.get("chart")
    if not chart:
        await update.message.reply_text("Сначала пройдите разбор: /start")
        return
    now_msk = _dt.now(retention.MSK)
    week_start = (now_msk - _td(days=now_msk.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    await update.message.reply_text(retention.build_weekly(chart, week_start), reply_markup=weekly_keyboard())


async def _post_init(application):
    global _APP, _LOOP
    _APP = application
    _LOOP = asyncio.get_running_loop()
    try:
        await application.bot.set_chat_menu_button(
            menu_button=MenuButtonWebApp(text="🌌 Небо", web_app=WebAppInfo(url=GAME_URL))
        )
    except Exception as e:
        log.warning("Не удалось поставить кнопку игры в меню: %s", e)
    application.create_task(channel_scheduler(application))
    application.create_task(retention_scheduler(application))
    application.create_task(forecast27_scheduler(application))


async def channel_preview(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/channel_preview пароль — присылает сегодняшний пост вам в личку, в канал не публикует."""
    parts = (update.message.text or "").split(maxsplit=1)
    if len(parts) < 2 or parts[1] != BROADCAST_PASSWORD or not BROADCAST_PASSWORD:
        await update.message.reply_text("Формат: /channel_preview пароль")
        return
    text = daily.build_daily_post(_msk_today(), CHANNEL_BOT_LINK)
    await update.message.reply_text(text, parse_mode="HTML", disable_web_page_preview=True)


async def channel_preview_more(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/channel_preview2 пароль — дневной и вечерний посты сегодняшнего дня вам в личку."""
    parts = (update.message.text or "").split(maxsplit=1)
    if len(parts) < 2 or parts[1] != BROADCAST_PASSWORD or not BROADCAST_PASSWORD:
        await update.message.reply_text("Формат: /channel_preview2 пароль")
        return
    today = _msk_today()
    kind, payload = channel_content.midday_item(today)
    if kind == "poll":
        await context.bot.send_poll(chat_id=update.effective_chat.id, question=payload[0], options=payload[1], is_anonymous=True)
    else:
        await update.message.reply_text(payload, parse_mode="HTML", disable_web_page_preview=True)
    await update.message.reply_text(channel_content.nakshatra_post(today), parse_mode="HTML", disable_web_page_preview=True)


async def channel_post_now(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/channel_post пароль — публикует сегодняшний пост в канал прямо сейчас."""
    parts = (update.message.text or "").split(maxsplit=1)
    if len(parts) < 2 or parts[1] != BROADCAST_PASSWORD or not BROADCAST_PASSWORD:
        await update.message.reply_text("Формат: /channel_post пароль")
        return
    try:
        await post_daily_to_channel(context.bot, force=True)
        await update.message.reply_text(f"Опубликовано в {CHANNEL_ID}.")
    except Exception as e:
        await update.message.reply_text(f"Не получилось опубликовать: {e}. Проверьте, что бот — администратор канала с правом публикации.")


async def reply_to_user(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/reply chat_id текст, только для администратора (ADMIN_CHAT_ID),
    отправляет указанному пользователю сообщение от имени бота. Так можно
    ответить на вопрос, пришедший через кнопку «Поддержка»."""
    chat_id = update.effective_chat.id
    if not ADMIN_CHAT_ID or str(chat_id) != str(ADMIN_CHAT_ID):
        return
    text = update.message.text or ""
    parts = text.split(maxsplit=2)
    if len(parts) < 3 or not parts[1].lstrip("-").isdigit():
        await update.message.reply_text("Формат: /reply id_пользователя текст ответа")
        return
    target_id, message = int(parts[1]), parts[2]
    try:
        await context.bot.send_message(chat_id=target_id, text=f"Ответ от поддержки:\n\n{message}")
        await update.message.reply_text("Отправлено.")
    except Exception as e:
        await update.message.reply_text(f"Не удалось отправить: {e}")


def main():
    token = os.environ.get("BOT_TOKEN")
    if not token:
        raise SystemExit("Задайте переменную окружения BOT_TOKEN с токеном от @BotFather.")

    start_health_server()
    db_init()

    application = Application.builder().token(token).post_init(_post_init).build()

    conv = ConversationHandler(
        entry_points=[CommandHandler("start", start), CallbackQueryHandler(restart_button, pattern=f"^{RESTART_CB}$")],
        states={
            ASK_GENDER: [CallbackQueryHandler(got_gender, pattern=f"^{GENDER_CB_PREFIX}")],
            ASK_DATE: [MessageHandler(filters.TEXT & ~filters.COMMAND, got_date)],
            ASK_TIME: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, got_time),
                CallbackQueryHandler(skip_time, pattern=f"^{SKIP_TIME_CB}$"),
            ],
            ASK_CITY: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, got_city),
                CallbackQueryHandler(skip_city, pattern=f"^{SKIP_CITY_CB}$"),
            ],
        },
        fallbacks=[CommandHandler("cancel", cancel), CommandHandler("start", start)],
    )

    application.add_handler(TypeHandler(Update, restore_chart_if_needed), group=-2)
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, text_intercept), group=-1)
    application.add_handler(conv)

    compat_conv = ConversationHandler(
        entry_points=[
            CallbackQueryHandler(start_compat, pattern=f"^{COMPAT_CB}$"),
            CallbackQueryHandler(payment_confirm_compat, pattern="^paycheck:compat$"),
        ],
        states={
            ASK_PARTNER_DATE: [MessageHandler(filters.TEXT & ~filters.COMMAND, got_partner_date)],
            ASK_PARTNER_TIME: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, got_partner_time),
                CallbackQueryHandler(skip_partner_time, pattern=f"^{SKIP_PARTNER_TIME_CB}$"),
            ],
            ASK_PARTNER_CITY: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, got_partner_city),
                CallbackQueryHandler(skip_partner_city, pattern=f"^{SKIP_PARTNER_CITY_CB}$"),
            ],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
    )
    application.add_handler(compat_conv)

    application.add_handler(CallbackQueryHandler(forecast, pattern=f"^{FORECAST_CB}$"))
    application.add_handler(CallbackQueryHandler(sphere, pattern=f"^{SPHERE_CB_PREFIX}"))
    application.add_handler(CallbackQueryHandler(unlived, pattern=f"^{UNLIVED_CB}$"))
    application.add_handler(CallbackQueryHandler(harmony, pattern=f"^{HARMONY_CB}$"))
    application.add_handler(CallbackQueryHandler(extended_natal, pattern=f"^{EXTENDED_NATAL_CB}$"))
    application.add_handler(CallbackQueryHandler(category_now, pattern=f"^{CATEGORY_NOW_CB}$"))
    application.add_handler(CallbackQueryHandler(category_chart, pattern=f"^{CATEGORY_CHART_CB}$"))
    application.add_handler(CallbackQueryHandler(category_money, pattern=f"^{CATEGORY_MONEY_CB}$"))
    application.add_handler(CallbackQueryHandler(category_love, pattern=f"^{CATEGORY_LOVE_CB}$"))
    application.add_handler(CallbackQueryHandler(back_to_menu, pattern=f"^{BACK_TO_MENU_CB}$"))
    application.add_handler(CallbackQueryHandler(numerology, pattern=f"^{NUMEROLOGY_CB}$"))
    application.add_handler(CallbackQueryHandler(tomorrow_menu, pattern=f"^{TOMORROW_CB}$"))
    application.add_handler(CallbackQueryHandler(money_ritual, pattern=f"^{MONEY_RITUAL_CB}$"))
    application.add_handler(CallbackQueryHandler(tomorrow_western, pattern=f"^{TOMORROW_WESTERN_CB}$"))
    application.add_handler(CallbackQueryHandler(tomorrow_choghadiya, pattern=f"^{TOMORROW_CHOGHADIYA_CB}$"))
    application.add_handler(CallbackQueryHandler(payment_confirm, pattern="^paycheck:(numerology|matrix|tomorrow|money_ritual|extended_natal|compat_numerology|compat_month|venus_retro|forecast2027)$"))
    application.add_handler(CallbackQueryHandler(compat_numerology, pattern=f"^{COMPAT_NUMEROLOGY_CB}$"))
    application.add_handler(CallbackQueryHandler(compat_month, pattern=f"^{COMPAT_MONTH_CB}$"))
    application.add_handler(CallbackQueryHandler(share_story, pattern=f"^{SHARE_STORY_CB}$"))
    application.add_handler(CallbackQueryHandler(sign_check_start, pattern=f"^{SIGN_CHECK_CB}$"))
    application.add_handler(CallbackQueryHandler(sign_check_a, pattern="^sc_a:"))
    application.add_handler(CallbackQueryHandler(sign_check_b, pattern="^sc_b:"))
    application.add_handler(CallbackQueryHandler(invite_friend, pattern=f"^{INVITE_CB}$"))
    application.add_handler(CallbackQueryHandler(matrix_start, pattern=f"^{MATRIX_CB}$"))
    application.add_handler(CallbackQueryHandler(forecast2027_handler, pattern=f"^{FORECAST27_CB}$"))
    application.add_handler(CallbackQueryHandler(oracle_intro, pattern=f"^{ORACLE_CB}$"))
    application.add_handler(CallbackQueryHandler(oracle_answer, pattern=f"^{ORACLE_GET_CB}$"))
    application.add_handler(CallbackQueryHandler(venus_retro_handler, pattern=f"^{VENUS_RETRO_CB}$"))
    application.add_handler(CallbackQueryHandler(navaratri_handler, pattern=f"^{NAVARATRI_CB}$"))
    application.add_handler(CallbackQueryHandler(weekly_off, pattern=f"^{WEEKLY_OFF_CB}$"))
    application.add_handler(CallbackQueryHandler(alerts_off, pattern=f"^{ALERTS_OFF_CB}$"))
    application.add_handler(CallbackQueryHandler(alerts_on, pattern=f"^{ALERTS_ON_CB}$"))
    application.add_handler(CommandHandler("special_preview", special_preview))
    application.add_handler(CallbackQueryHandler(weekly_on, pattern=f"^{WEEKLY_ON_CB}$"))
    application.add_handler(CommandHandler("invite", invite_friend))
    application.add_handler(CommandHandler("broadcast", broadcast))
    application.add_handler(CommandHandler("stats", stats))
    application.add_handler(CommandHandler("reply", reply_to_user))
    application.add_handler(CommandHandler("channel_preview", channel_preview))
    application.add_handler(CommandHandler("weekly_preview", weekly_preview))
    application.add_handler(CommandHandler("channel_preview2", channel_preview_more))
    application.add_handler(CommandHandler("channel_post", channel_post_now))

    log.info("Небосвод запущен, жду сообщений…")
    application.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
