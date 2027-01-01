"""AvtoQuiz REST API. Run beside the Telegram bot using the SAME SQLite file."""
import os, secrets, sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta
from fastapi import FastAPI, HTTPException, Header, Depends
from telegram import Bot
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


# ---------- Ilova bo'limlari: bot funksiyalari qayta ishlatiladi ----------
import asyncio, json, logging
from datetime import date
import AvtoQuiz3_FINAL_v7 as B

DB_FILE = B.DB_FILE
JOBS = {}  # user_id -> holat matni
TASKS = set()

@app.on_event('startup')
def bot_tables():
    B.init_db()
    B.ensure_extra_column()

def auth(authorization: str | None = Header(default=None)):
    return current_user(authorization)

def rows(sql, *args):
    with db() as con:
        return [dict(r) for r in con.execute(sql, args).fetchall()]

def person(uid):
    r = rows('SELECT username, full_name FROM users WHERE user_id=?', uid)
    return r[0] if r else {'username': '', 'full_name': 'Foydalanuvchi'}

@app.get('/tests')
def tests(uid: int = Depends(auth)):
    return rows('SELECT t.test_id, t.title, COUNT(q.question_id) AS n FROM tests t '
                'LEFT JOIN questions q ON q.test_id=t.test_id WHERE t.owner_id=? '
                'GROUP BY t.test_id ORDER BY t.test_id DESC LIMIT 50', uid)

@app.get('/tests/{test_id}')
def test_detail(test_id: int, uid: int = Depends(auth)):
    qs = rows('SELECT question, options_json FROM questions WHERE test_id=? ORDER BY position', test_id)
    if not qs:
        raise HTTPException(404, 'Test topilmadi')
    return [{'question': q['question'], 'options': json.loads(q['options_json'])} for q in qs]

class Answers(BaseModel):
    answers: list[int]

@app.post('/tests/{test_id}/submit')
def submit(test_id: int, data: Answers, uid: int = Depends(auth)):
    qs = rows('SELECT correct_index FROM questions WHERE test_id=? ORDER BY position', test_id)
    if not qs or len(qs) != len(data.answers):
        raise HTTPException(400, 'Javoblar soni mos emas')
    score = sum(q['correct_index'] == a for q, a in zip(qs, data.answers))
    u = person(uid)
    with db() as con:
        con.execute('INSERT INTO results(test_id,user_id,username,full_name,chat_id,score,total,percent,finished_at) '
                    'VALUES(?,?,?,?,?,?,?,?,?)', (test_id, uid, u['username'], u['full_name'], uid, score, len(qs),
                    round(100 * score / len(qs), 1), datetime.now().isoformat(timespec='seconds')))
    return {'score': score, 'total': len(qs)}

class NewTest(BaseModel):
    title: str = Field(min_length=1, max_length=100)
    text: str = Field(min_length=3, max_length=30000)

@app.post('/tests')
def create_test(data: NewTest, uid: int = Depends(auth)):
    parsed = []
    for i, block in enumerate(data.text.replace('\r', '').strip().split('\n\n'), 1):
        head, _, opts = block.strip().partition('\n')
        q, error = B.build_manual_question(head, '', opts)
        if error:
            raise HTTPException(400, f'{i}-savol: {error}')
        parsed.append(q)
    with db() as con:
        tid = con.execute('INSERT INTO tests(owner_id,title,source_name,created_at) VALUES(?,?,?,?)',
                          (uid, data.title, 'android', datetime.now().isoformat(timespec='seconds'))).lastrowid
        for i, q in enumerate(parsed, 1):
            con.execute('INSERT INTO questions(test_id,position,question,options_json,correct_index,image) '
                        'VALUES(?,?,?,?,?,?)', (tid, i, q['question'],
                        json.dumps(q['options'], ensure_ascii=False), q['correct'], ''))
    return {'test_id': tid}

@app.get('/results')
def results(uid: int = Depends(auth)):
    return rows('SELECT t.title, r.score, r.total, r.percent, r.finished_at FROM results r '
                'JOIN tests t ON t.test_id=r.test_id WHERE r.user_id=? ORDER BY r.result_id DESC LIMIT 30', uid)

@app.get('/wallet')
def wallet(uid: int = Depends(auth)):
    return {'wallet': B.get_wallet(uid), 'price': B.PRICE_PER_UNIT, 'free_max': B.FREE_MAX_UNITS,
            'admin': B.ADMIN_CONTACT,
            'orders': rows('SELECT kind, topic, amount, status FROM orders WHERE user_id=? '
                           'ORDER BY order_id DESC LIMIT 20', uid)}

class NewDate(BaseModel):
    day: str
    title: str = Field(min_length=1, max_length=100)

@app.get('/dates')
def dates(uid: int = Depends(auth)):
    return rows('SELECT event_date, event_year, title FROM important_dates WHERE user_id=? ORDER BY event_date', uid)

@app.post('/dates')
def add_date(data: NewDate, uid: int = Depends(auth)):
    try:
        d = datetime.strptime(data.day.strip(), '%d.%m.%Y').date()
    except ValueError:
        raise HTTPException(400, 'Sana KK.OO.YYYY ko\'rinishida bo\'lsin')
    with db() as con:
        con.execute('INSERT INTO important_dates(user_id,event_date,title,event_year) VALUES(?,?,?,?)',
                    (uid, d.strftime('%m-%d'), data.title, d.year))
    return {'ok': True}

class Doc(BaseModel):
    kind: str = Field(pattern='^(slayd|referat|mustaqil)$')
    topic: str = Field(min_length=3, max_length=300)
    units: int = Field(ge=5, le=20)
    lang: str = Field(pattern='^(uz|ru|en)$')

async def make_doc(uid, d):
    path = None
    async def progress(text):
        JOBS[uid] = text
    try:
        path = await B.generate_work(d.kind, d.topic, d.units, d.lang, person(uid)['full_name'], progress)
        async with Bot(B.BOT_TOKEN) as bot:
            await bot.send_document(uid, path.read_bytes(),
                filename=f"{B.FILE_LABELS[d.kind]}.{B.KIND_INFO[d.kind]['file']}",
                caption='✅ Tayyor! Matn AI yordamida yozilgan, faktlarni tekshiring.')
        if not B.is_admin(uid):
            B.wallet_add(uid, 'free_docs', -1)
        with db() as con:
            con.execute('UPDATE wallet SET docs_made=docs_made+1 WHERE user_id=?', (uid,))
        JOBS[uid] = '✅ Tayyor! Fayl Telegram botga yuborildi.'
    except Exception:
        logging.exception('Hujjat xatosi')
        JOBS[uid] = '❌ Xatolik. Bepul imkoniyatingiz saqlandi, qayta urinib ko\'ring.'
    finally:
        if path and path.exists():
            path.unlink()

def busy(uid):
    return JOBS.get(uid, '').startswith('⏳') or JOBS.get(uid, '').startswith(('✍', '🎨', '📄'))

@app.post('/docs-job')
async def start_doc(data: Doc, uid: int = Depends(auth)):
    if busy(uid):
        raise HTTPException(409, 'Avvalgi ish hali tayyorlanmoqda')
    w = B.get_wallet(uid)
    if not B.is_admin(uid) and not (w['free_docs'] > 0 and data.units <= B.FREE_MAX_UNITS):
        raise HTTPException(402, f'Bepul imkoniyat yetarli emas. To\'lov Telegram bot orqali. Yordam: {B.ADMIN_CONTACT}')
    JOBS[uid] = '⏳ Tayyorlash boshlandi...'
    task = asyncio.create_task(make_doc(uid, data))
    TASKS.add(task)
    task.add_done_callback(TASKS.discard)
    return {'status': JOBS[uid]}

@app.get('/docs-job')
def doc_status(uid: int = Depends(auth)):
    return {'status': JOBS.get(uid, 'Hozircha ish yo\'q')}
