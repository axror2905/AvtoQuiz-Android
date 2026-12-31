"""AvtoQuiz REST API. Run beside the Telegram bot using the SAME SQLite file."""
import os, secrets, sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta
from fastapi import FastAPI, HTTPException, Header
from pydantic import BaseModel, Field

DB_FILE = os.getenv('AVTOQUIZ_DB_PATH', 'avtoquiz.sqlite3')
app = FastAPI(title='AvtoQuiz API', version='0.1.0')

@contextmanager
def db():
    con = sqlite3.connect(DB_FILE)
    con.row_factory = sqlite3.Row
    con.execute('PRAGMA journal_mode=WAL')
    try:
        yield con
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()

class LoginIn(BaseModel):
    telegram_id: int = Field(gt=0)
    code: str = Field(min_length=6, max_length=6, pattern=r'^\d{6}$')
@app.on_event('startup')
def startup():
    with db() as con:
        con.execute('''CREATE TABLE IF NOT EXISTS app_login_codes (
            user_id INTEGER PRIMARY KEY, code TEXT NOT NULL, expires_at TEXT NOT NULL)''')
        con.execute('''CREATE TABLE IF NOT EXISTS app_sessions (
            token TEXT PRIMARY KEY, user_id INTEGER NOT NULL, expires_at TEXT NOT NULL)''')

@app.get('/health')
def health():
    return {'ok': True, 'service': 'AvtoQuiz API'}

@app.post('/auth/login')
def login(data: LoginIn):
    with db() as con:
        row = con.execute('SELECT code,expires_at FROM app_login_codes WHERE user_id=?', (data.telegram_id,)).fetchone()
        if not row or row['code'] != data.code or row['expires_at'] < datetime.utcnow().isoformat():
            raise HTTPException(401, 'Kod noto‘g‘ri yoki muddati tugagan. Telegram botda /appcode yuboring.')
        con.execute('DELETE FROM app_login_codes WHERE user_id=?', (data.telegram_id,))
        token = secrets.token_urlsafe(32)
        exp = (datetime.utcnow() + timedelta(days=30)).isoformat()
        con.execute('INSERT INTO app_sessions(token,user_id,expires_at) VALUES(?,?,?)', (token,data.telegram_id,exp))
        user = con.execute('SELECT user_id,username,full_name FROM users WHERE user_id=?', (data.telegram_id,)).fetchone()
        return {'token': token, 'user': dict(user) if user else {'user_id': data.telegram_id}}

def current_user(authorization: str | None):
    if not authorization or not authorization.startswith('Bearer '):
        raise HTTPException(401, 'Avval tizimga kiring')
    token = authorization[7:]
    with db() as con:
        row = con.execute('SELECT user_id,expires_at FROM app_sessions WHERE token=?', (token,)).fetchone()
        if not row or row['expires_at'] < datetime.utcnow().isoformat():
            raise HTTPException(401, 'Sessiya tugagan. Qayta kiring.')
        return int(row['user_id'])

@app.get('/me')
def me(authorization: str | None = Header(default=None)):
    uid = current_user(authorization)
    with db() as con:
        user = con.execute('SELECT user_id,username,full_name,joined_at FROM users WHERE user_id=?',(uid,)).fetchone()
        wallet = con.execute('SELECT free_docs,free_tests,docs_made FROM wallet WHERE user_id=?',(uid,)).fetchone()
        tests = con.execute('SELECT COUNT(*) AS n FROM tests WHERE owner_id=?',(uid,)).fetchone()['n']
    return {'user':dict(user) if user else {'user_id':uid}, 'wallet':dict(wallet) if wallet else {}, 'my_tests':tests}

@app.get('/features')
def features(authorization: str | None = Header(default=None)):
    current_user(authorization)
    return {'features': [
        {'id':'quiz','title':'Test va quiz','description':'Fayldan test yaratish, qo‘lda quiz tuzish, natijalar'},
        {'id':'slides','title':'Professional slayd','description':'Taqdimot yaratish'},
        {'id':'referat','title':'Referat','description':'DOCX hujjat yaratish'},
        {'id':'independent','title':'Mustaqil ish','description':'DOCX hujjat yaratish'},
        {'id':'results','title':'Natijalar va reyting','description':'Test natijalari'},
        {'id':'wallet','title':'Hamyon va to‘lov','description':'Balans, buyurtmalar va to‘lov holati'},
        {'id':'dates','title':'Muhim sanalar','description':'Eslatmalar'},
    ]}
