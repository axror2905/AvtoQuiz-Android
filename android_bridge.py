# Android app bridge for the existing AvtoQuiz Telegram bot.
# The Telegram bot and API must run on the same host and share AVTOQUIZ_DB_PATH.
import os, secrets, sqlite3
from datetime import datetime, timedelta
from telegram.ext import CommandHandler

DB_FILE = os.getenv('AVTOQUIZ_DB_PATH', 'avtoquiz.sqlite3')

def _db():
    con = sqlite3.connect(DB_FILE)
    con.row_factory = sqlite3.Row
    return con

async def appcode(update, context):
    user = update.effective_user
    if not user:
        return
    code = f'{secrets.randbelow(1_000_000):06d}'
    expires = (datetime.utcnow() + timedelta(minutes=5)).isoformat()
    with _db() as con:
        con.execute('CREATE TABLE IF NOT EXISTS app_login_codes (user_id INTEGER PRIMARY KEY, code TEXT NOT NULL, expires_at TEXT NOT NULL)')
        con.execute('INSERT OR REPLACE INTO app_login_codes(user_id,code,expires_at) VALUES(?,?,?)', (user.id, code, expires))
    await update.effective_message.reply_text(
        f'📱 AvtoQuiz Android ilovasiga kirish kodi: {code}\n'
        'Kod 5 daqiqa amal qiladi. Uni faqat rasmiy ilovaga kiriting.'
    )

def install(bot_module, app):
    global DB_FILE
    DB_FILE = os.getenv('AVTOQUIZ_DB_PATH', getattr(bot_module, 'DB_FILE', 'avtoquiz.sqlite3'))
    app.add_handler(CommandHandler('appcode', appcode))
