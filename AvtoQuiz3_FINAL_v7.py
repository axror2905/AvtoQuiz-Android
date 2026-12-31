#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
AVTO QUIZ — single-file Telegram quiz bot.
Install:
  pip install -U python-telegram-bot python-dotenv python-docx pypdf openpyxl xlrd python-pptx beautifulsoup4 odfpy pillow pytesseract pypdfium2
  (OCR uchun Termux: pkg install tesseract poppler)
Configure BOT_TOKEN and ADMIN_ID below, or set them in environment variables / .env.
Run:
  python AvtoQuiz.py
"""
import os
import re
import html
import json
import uuid
import random
import shutil
import sqlite3
import logging
import asyncio
import tempfile
import subprocess
from contextlib import contextmanager
from datetime import datetime, date, timedelta, timezone
from pathlib import Path

from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup,
    ReplyKeyboardMarkup, KeyboardButton, InputMediaPhoto, BotCommand
)
from telegram.constants import ParseMode
from telegram.error import Forbidden
from dotenv import load_dotenv

load_dotenv()

from telegram.ext import (
    Application, CommandHandler, MessageHandler, CallbackQueryHandler,
    PollAnswerHandler, TypeHandler, ApplicationHandlerStop, ContextTypes, filters
)

# ========================= SOZLAMALAR =========================
BOT_TOKEN = os.getenv("BOT_TOKEN", "")
ADMIN_ID = int(os.getenv("ADMIN_ID", "6149468647"))  # Telegram raqamli ID; 0 = admin yo'q (/stats yopiq)
# Majburiy obuna: vergul bilan (@kanal1,@guruh2). .env dagi REQUIRED_CHATS ustun turadi; bo'sh qiymat = o'chiq.
REQUIRED_CHATS = [x.strip() for x in os.getenv("REQUIRED_CHATS", "@test_tuzish_uchun").split(",") if x.strip()]
# --- Slayt / referat / mustaqil ish (Gemini bepul API) ---
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-helium")
# Asosiy model band bo'lsa avtomatik sinab ko'riladigan zaxira modellar. .env orqali o'zgartirish mumkin.
GEMINI_FALLBACK_MODELS = [x.strip() for x in os.getenv(
    "GEMINI_FALLBACK_MODELS", "gemini-3.5-flash-lite,gemini-flash-latest"
).split(",") if x.strip()]
PRICE_PER_UNIT = int(os.getenv("PRICE_PER_UNIT", "2000"))   # so'm: 1 bet yoki 1 slayd uchun
FREE_MAX_UNITS = 10             # bepul ish hajmi (bet/slayd) chegarasi
REFERRALS_PER_REWARD = 5        # nechta do'st = 1 ta bepul ish
START_FREE_DOCS = 1             # yangi foydalanuvchiga: bepul ishlar soni
START_FREE_TESTS = 2            # yangi foydalanuvchiga: fayldan bepul test yaratish soni
CARD_NUMBER = os.getenv("CARD_NUMBER", "4073420083264600")
CARD_HOLDER = os.getenv("CARD_HOLDER", "Akhror Khalilov")
ADMIN_CONTACT = os.getenv("ADMIN_CONTACT", "@AXROR_2905")
DB_FILE = os.getenv("AVTOQUIZ_DB_PATH", "avtoquiz.sqlite3")
MEDIA_DIR = Path("media")          # DOCX ichidagi rasmlar shu papkaga saqlanadi
MAX_FILE_MB = 15
SHUFFLE_QUESTIONS = True           # savollar tartibini aralashtirish
SHUFFLE_OPTIONS = True             # variantlarni aralashtirish
QUESTION_LIMIT = 500
REMIND_HOUR = 9                    # muhim sana eslatmasi yuboriladigan soat
try:
    from zoneinfo import ZoneInfo
    TZ = ZoneInfo(os.getenv("TZ_NAME", "Asia/Tashkent"))
except Exception:
    TZ = timezone(timedelta(hours=5))
# ===============================================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s"
)
log = logging.getLogger("AvtoQuiz")

# Har bir ishtirokchining joriy testi: (chat_id, user_id) -> session
SESSIONS = {}
# Quiz-poll ID -> (chat_id, user_id, savol indeksi)
POLLS = {}


# ============================ BAZA ============================
@contextmanager
def db():
    """Ulanishni commit qiladi va albatta yopadi."""
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _ensure_column(con, table, column, decl):
    cols = [r["name"] for r in con.execute(f"PRAGMA table_info({table})")]
    if column not in cols:
        con.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")


def init_db():
    MEDIA_DIR.mkdir(exist_ok=True)
    with db() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS users(
            user_id INTEGER PRIMARY KEY, username TEXT, full_name TEXT,
            joined_at TEXT)""")
        con.execute("""CREATE TABLE IF NOT EXISTS tests(
            test_id INTEGER PRIMARY KEY AUTOINCREMENT,
            owner_id INTEGER NOT NULL, title TEXT NOT NULL,
            source_name TEXT, created_at TEXT)""")
        con.execute("""CREATE TABLE IF NOT EXISTS questions(
            question_id INTEGER PRIMARY KEY AUTOINCREMENT,
            test_id INTEGER NOT NULL, position INTEGER NOT NULL,
            question TEXT NOT NULL, options_json TEXT NOT NULL,
            correct_index INTEGER NOT NULL, image TEXT DEFAULT '',
            FOREIGN KEY(test_id) REFERENCES tests(test_id))""")
        con.execute("""CREATE TABLE IF NOT EXISTS results(
            result_id INTEGER PRIMARY KEY AUTOINCREMENT,
            test_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
            username TEXT, full_name TEXT, chat_id INTEGER,
            score INTEGER NOT NULL, total INTEGER NOT NULL,
            percent REAL NOT NULL, finished_at TEXT)""")
        con.execute("""CREATE TABLE IF NOT EXISTS user_settings(
            user_id INTEGER PRIMARY KEY, timer_seconds INTEGER DEFAULT 0,
            quiet_start TEXT DEFAULT '22:00', quiet_end TEXT DEFAULT '07:00',
            quiet_enabled INTEGER DEFAULT 1)""")
        con.execute("""CREATE TABLE IF NOT EXISTS important_dates(
            event_id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL, event_date TEXT NOT NULL,
            title TEXT NOT NULL, last_sent_year INTEGER DEFAULT 0)""")
        con.execute("""CREATE TABLE IF NOT EXISTS wallet(
            user_id INTEGER PRIMARY KEY, free_docs INTEGER DEFAULT 1,
            free_tests INTEGER DEFAULT 2, ref_rewarded INTEGER DEFAULT 0,
            docs_made INTEGER DEFAULT 0)""")
        con.execute("""CREATE TABLE IF NOT EXISTS referrals(
            invited_id INTEGER PRIMARY KEY, referrer_id INTEGER NOT NULL,
            confirmed INTEGER DEFAULT 0, created_at TEXT)""")
        con.execute("""CREATE TABLE IF NOT EXISTS orders(
            order_id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,
            full_name TEXT, kind TEXT, topic TEXT, units INTEGER, lang TEXT,
            amount INTEGER, status TEXT, receipt_file TEXT, created_at TEXT)""")
        # Eski bazalar uchun yangi ustunlar
        _ensure_column(con, "questions", "image", "TEXT DEFAULT ''")
        _ensure_column(con, "important_dates", "event_year", "INTEGER DEFAULT 0")
        _ensure_column(con, "important_dates", "last_pre_year", "INTEGER DEFAULT 0")
        _ensure_column(con, "orders", "slide_style", "TEXT DEFAULT 'blue'")
        con.execute("CREATE INDEX IF NOT EXISTS idx_dates_user ON important_dates(user_id)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_questions_test ON questions(test_id)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_results_test ON results(test_id)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_results_user ON results(user_id)")


def ensure_extra_column():
    with db() as con:
        _ensure_column(con, "orders", "extra", "TEXT DEFAULT ''")


def save_user(user):
    if not user:
        return
    with db() as con:
        con.execute("""INSERT INTO users(user_id, username, full_name, joined_at)
            VALUES(?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET
            username=excluded.username, full_name=excluded.full_name""",
            (user.id, user.username or "", user.full_name,
             datetime.now().isoformat(timespec="seconds")))


def get_test(test_id):
    with db() as con:
        test = con.execute("SELECT * FROM tests WHERE test_id=?", (test_id,)).fetchone()
        if not test:
            return None, []
        qs = con.execute(
            "SELECT * FROM questions WHERE test_id=? ORDER BY position",
            (test_id,)
        ).fetchall()
        return test, [
            {"question": q["question"], "options": json.loads(q["options_json"]),
             "correct": q["correct_index"], "image": q["image"] or ""}
            for q in qs
        ]


def _question_rows(test_id, start, questions):
    return [(test_id, start + i + 1, q["question"],
             json.dumps(q["options"], ensure_ascii=False), q["correct"],
             q.get("image", "")) for i, q in enumerate(questions)]


def save_test(owner_id, title, source_name, questions):
    with db() as con:
        cur = con.execute(
            "INSERT INTO tests(owner_id,title,source_name,created_at) VALUES(?,?,?,?)",
            (owner_id, title[:100], source_name[:200],
             datetime.now().isoformat(timespec="seconds"))
        )
        test_id = cur.lastrowid
        con.executemany(
            """INSERT INTO questions(test_id,position,question,options_json,correct_index,image)
               VALUES(?,?,?,?,?,?)""",
            _question_rows(test_id, 0, questions)
        )
        return test_id


def append_questions(test_id, questions):
    with db() as con:
        start = con.execute(
            "SELECT COALESCE(MAX(position),0) FROM questions WHERE test_id=?", (test_id,)
        ).fetchone()[0]
        room = max(0, QUESTION_LIMIT - start)
        questions = questions[:room]
        con.executemany(
            """INSERT INTO questions(test_id,position,question,options_json,correct_index,image)
               VALUES(?,?,?,?,?,?)""",
            _question_rows(test_id, start, questions)
        )
        return len(questions)


# ======================= RASM YORDAMCHILARI =======================
RASM_RE = re.compile(r"RASM\s*:\s*(\S+)", re.I)


def split_media(text):
    """'Matn RASM: url' -> ('Matn', 'url'). Rasm bo'lmasa ('Matn', '')."""
    text = text or ""
    m = RASM_RE.search(text)
    if not m:
        return text.strip(), ""
    clean = (text[:m.start()] + "\n" + text[m.end():])
    clean = "\n".join(x.strip() for x in clean.splitlines() if x.strip())
    return clean, m.group(1).strip()


def join_media(text, image):
    if image:
        return (text + "\n" if text else "") + "RASM: " + image
    return text


def _media_value(ref):
    if ref.startswith("file:"):
        path = MEDIA_DIR / Path(ref[5:]).name
        return path.read_bytes() if path.exists() else None
    if ref.startswith("tg:"):
        return ref[3:]
    return ref  # URL


async def send_photo_ref(bot, chat_id, ref, caption=None):
    media = _media_value(ref)
    if media is None:
        await bot.send_message(chat_id, "🖼 Rasm topilmadi.")
        return
    try:
        await bot.send_photo(chat_id, media, caption=caption,
                             parse_mode=ParseMode.HTML if caption else None)
    except Exception as exc:
        log.warning("Rasm yuborilmadi (%s): %s", ref[:60], exc)
        await bot.send_message(chat_id, "🖼 Rasmni yuklab bo'lmadi.")


async def send_option_images(bot, chat_id, items):
    """items: [(harf, matn, ref), ...] — variantlar rasmini albom qilib yuboradi."""
    for start in range(0, len(items), 10):
        chunk = items[start:start + 10]
        captions = [f"<b>{letter})</b> {html.escape(text[:200])}".strip()
                    for letter, text, _ in chunk]
        if len(chunk) == 1:
            await send_photo_ref(bot, chat_id, chunk[0][2], captions[0])
            continue
        medias = []
        for (letter, text, ref), cap in zip(chunk, captions):
            value = _media_value(ref)
            if value is not None:
                medias.append(InputMediaPhoto(value, caption=cap, parse_mode=ParseMode.HTML))
        try:
            if len(medias) >= 2:
                await bot.send_media_group(chat_id, medias)
                continue
        except Exception as exc:
            log.warning("Albom yuborilmadi: %s", exc)
        for (letter, text, ref), cap in zip(chunk, captions):
            await send_photo_ref(bot, chat_id, ref, cap)


# ========================= PARSERLAR =========================
def _clean_marker(line):
    """Return (is_correct, cleaned_option) for common answer markers."""
    raw = line.strip()
    m = re.match(r"^\s*(#|\+|✅|✓)\s*(.*)$", raw, re.S)
    if m:
        return True, m.group(2).strip()
    return False, raw


def _valid_question(question, options, correct, image=""):
    if not (2 <= len(options) <= 12):
        return None
    if correct is None or not (0 <= correct < len(options)):
        return None
    qtext, qimg = split_media(question)
    image = image or qimg
    if not qtext and not image:
        return None
    if not qtext:
        qtext = "Rasmga qarab javob bering"
    clean_opts = []
    for opt in options:
        text, img = split_media(opt)
        if not text and not img:
            return None
        clean_opts.append(join_media(text, img))
    return {"question": qtext, "image": image, "options": clean_opts, "correct": correct}


def _parse_plus_blocks(text):
    """+++ question block, === answer separators; # / + / check mark means correct."""
    results = []
    for block in re.split(r"(?m)^\s*\+{3,}\s*$", text):
        block = block.strip()
        if not block:
            continue
        parts = re.split(r"(?m)^\s*={3,}\s*$", block)
        if len(parts) < 3:
            continue
        question = "\n".join(parts[0].splitlines()).strip()
        options, correct = [], None
        answer_key = None
        for part in parts[1:]:
            value = part.strip()
            if not value:
                continue
            key_match = re.match(r"(?is)^(?:to'g'ri\s+javob|javob)\s*:\s*([A-L])\s*$", value)
            if key_match:
                answer_key = ord(key_match.group(1).upper()) - 65
                continue
            lines = [x.strip() for x in value.splitlines() if x.strip()]
            if not lines:
                continue
            # Variant bir nechta satr bo'lsa (matn + RASM:), bitta variant sifatida saqlanadi.
            is_correct, cleaned = _clean_marker("\n".join(lines))
            options.append(cleaned)
            if is_correct:
                if correct is not None:
                    correct = -999
                else:
                    correct = len(options) - 1
        if correct == -999:
            continue
        if correct is None and answer_key is not None and answer_key < len(options):
            correct = answer_key
        q = _valid_question(question, options, correct)
        if q:
            results.append(q)
    return results


def _parse_question_mark_format(text):
    """? question; )+ correct option; )- incorrect option."""
    results, question, options, correct = [], [], [], None

    def flush():
        nonlocal question, options, correct
        qtext = " ".join(x.strip() for x in question if x.strip()).strip()
        q = _valid_question(qtext, options, correct)
        if q:
            results.append(q)
        question, options, correct = [], [], None

    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("?"):
            if question or options:
                flush()
            question.append(line[1:].strip())
        elif line.startswith(")+"):
            options.append(line[2:].strip())
            if correct is not None:
                correct = -999
            else:
                correct = len(options) - 1
        elif line.startswith(")-"):
            options.append(line[2:].strip())
        elif question and not options:
            question.append(line)
    flush()
    return [q for q in results if q["correct"] >= 0]


def _parse_regular_format(text):
    """Numbered question + A)/B) options; #, +, ✓ or answer-key supported."""
    results = []
    blocks, current = [], []
    q_start = re.compile(r"^\s*(?:savol\s*)?\d+\s*[\.\)\-:]\s*", re.I)
    for raw in text.replace("\r", "\n").splitlines():
        line = raw.strip()
        if not line:
            if current:
                current.append("")
            continue
        if q_start.match(line) and current:
            blocks.append("\n".join(current).strip())
            current = [q_start.sub("", line, count=1)]
        else:
            current.append(line)
    if current:
        blocks.append("\n".join(current).strip())

    for block in blocks:
        q_lines, options, correct = [], [], None
        key_letter = None
        for raw in block.splitlines():
            line = raw.strip()
            if not line:
                continue
            km = re.match(r"(?i)^(?:to'g'ri\s+javob|javob)\s*:\s*([A-L])\s*$", line)
            if km:
                key_letter = ord(km.group(1).upper()) - 65
                continue
            m = re.match(r"^\s*(#|\+|✅|✓)?\s*([A-L])\s*[\)\.\:\-]\s*(.*?)\s*$", line, re.I)
            if m:
                val = m.group(3).strip()
                if val:
                    options.append(val)
                    if m.group(1):
                        if correct is not None:
                            correct = -999
                        else:
                            correct = len(options) - 1
            else:
                q_lines.append(line)
        if correct == -999:
            continue
        if correct is None and key_letter is not None and key_letter < len(options):
            correct = key_letter
        q = _valid_question(" ".join(q_lines), options, correct)
        if q:
            results.append(q)
    return results


def _parse_table_rows(text):
    """Parse simple CSV/TSV/Excel-like rows: question | option A | option B | ... | correct."""
    rows = [line.strip() for line in text.splitlines() if line.strip()]
    if not rows or not any("|" in row for row in rows):
        return []
    split_rows = [[cell.strip() for cell in row.split("|")] for row in rows]
    header = [c.lower() for c in split_rows[0]]
    has_header = any(any(k in c for k in ("savol", "question", "javob", "correct", "answer", "to'g'ri")) for c in header)
    data = split_rows[1:] if has_header else split_rows
    q_col = next((i for i, c in enumerate(header) if "savol" in c or "question" in c), 0) if has_header else 0
    correct_col = next((i for i, c in enumerate(header) if any(k in c for k in ("correct", "answer", "to'g'ri", "kalit"))), None) if has_header else None
    width = max(len(r) for r in split_rows)
    opt_cols = [i for i in range(len(header)) if i != q_col and i != correct_col] if has_header else list(range(1, width))
    result = []
    for row in data:
        if len(row) <= q_col:
            continue
        question = row[q_col]
        opts, correct = [], None
        for col in opt_cols:
            if col >= len(row) or not row[col]:
                continue
            marked, value = _clean_marker(row[col])
            opts.append(value)
            if marked:
                if correct is not None:
                    correct = -999
                else:
                    correct = len(opts) - 1
        if correct_col is not None and correct_col < len(row):
            key = row[correct_col].strip()
            if key:
                if len(key) == 1 and key.upper() in "ABCDEFGHIJKL":
                    correct = ord(key.upper()) - 65
                else:
                    for i, opt in enumerate(opts):
                        if opt.strip().casefold() == key.casefold():
                            correct = i
        if correct == -999:
            continue
        q = _valid_question(question, opts, correct)
        if q:
            result.append(q)
    return result


def parse_questions(text):
    """Parse Avto Quiz templates: +++/===, ?/)+/)-, numbered and table formats."""
    text = text.replace("\ufeff", "").replace("\r\n", "\n").replace("\r", "\n")
    table_result = _parse_table_rows(text)
    if table_result:
        return table_result[:QUESTION_LIMIT]
    if re.search(r"(?m)^\s*\+{3,}\s*$", text):
        parsed = _parse_plus_blocks(text)
    elif re.search(r"(?m)^\s*\?\s*\S", text) and re.search(r"(?m)^\s*\)\+", text):
        parsed = _parse_question_mark_format(text)
    else:
        parsed = _parse_regular_format(text)

    # Fayl oxiridagi javoblar kaliti: "Javoblar: 1-B, 2-A" yoki "1. B"
    if not parsed:
        return []
    key_section = re.search(
        r"(?is)(?:javoblar\s*(?:kaliti)?|to'g'ri\s*javoblar)\s*:\s*(.*)$",
        text
    )
    if key_section:
        pairs = re.findall(r"(\d+)\s*[-.)=:]\s*([A-L])", key_section.group(1), re.I)
        for qnum, letter in pairs:
            idx = int(qnum) - 1
            answer = ord(letter.upper()) - 65
            if 0 <= idx < len(parsed) and 0 <= answer < len(parsed[idx]["options"]):
                parsed[idx]["correct"] = answer
    return parsed[:QUESTION_LIMIT]


# ====================== FAYLDAN MATN OLISH ======================
def _save_media(blob, ext):
    MEDIA_DIR.mkdir(exist_ok=True)
    name = f"{uuid.uuid4().hex}{ext}"
    (MEDIA_DIR / name).write_bytes(blob)
    return f"file:{name}"


def _ocr_image(img):
    try:
        import pytesseract
    except ImportError:
        raise ValueError("Rasm OCR uchun pillow va pytesseract kerak. Termux: pkg install tesseract; pip install pillow pytesseract")
    try:
        langs = pytesseract.get_languages(config="")
        lang = "+".join(x for x in ("uzb", "rus", "eng") if x in langs) or "eng"
        return pytesseract.image_to_string(img, lang=lang)
    except pytesseract.TesseractNotFoundError:
        raise ValueError("Tesseract o'rnatilmagan. Termux: pkg install tesseract")
    except Exception as exc:
        raise ValueError(f"Rasmdan matn o'qilmadi: {exc}")


def _pdf_pages_as_images(file_path, max_pages=3):
    try:
        import pypdfium2 as pdfium
        pdf = pdfium.PdfDocument(file_path)
        return [pdf[i].render(scale=2.5).to_pil() for i in range(min(len(pdf), max_pages))]
    except ImportError:
        pass
    try:
        import fitz
        from PIL import Image
        doc = fitz.open(file_path)
        out = []
        for i in range(min(len(doc), max_pages)):
            pix = doc[i].get_pixmap(dpi=200)
            out.append(Image.frombytes("RGB", [pix.width, pix.height], pix.samples))
        return out
    except ImportError:
        pass
    if shutil.which("pdftoppm"):
        from PIL import Image
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["pdftoppm", "-r", "200", "-l", str(max_pages), "-png",
                            file_path, os.path.join(tmp, "p")], check=True)
            return [Image.open(f).copy() for f in sorted(Path(tmp).glob("p*.png"))]
    raise ValueError("Skan PDF uchun pypdfium2 (pip install pypdfium2) yoki poppler (pkg install poppler) kerak.")


def _docx_text(file_path):
    """DOCX matni (tartib saqlangan). Ichki rasmlar 'RASM: file:...' qatoriga aylanadi."""
    from docx import Document
    from docx.table import Table
    from docx.text.paragraph import Paragraph
    doc = Document(file_path)
    rels = doc.part.related_parts
    ok_ext = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}

    def para_lines(p):
        lines = []
        if p.text.strip():
            lines.append(p.text.strip())
        for rid in dict.fromkeys(p._p.xpath(".//a:blip/@r:embed")):
            part = rels.get(rid)
            if part is None:
                continue
            ext = Path(str(part.partname)).suffix.lower() or ".png"
            if ext in ok_ext:
                lines.append("RASM: " + _save_media(part.blob, ext))
        return lines

    out = []
    for child in doc.element.body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            out.extend(para_lines(Paragraph(child, doc)))
        elif tag == "tbl":
            table = Table(child, doc)
            for row in table.rows:
                cells, seen = [], set()
                for cell in row.cells:
                    if id(cell._tc) in seen:
                        continue
                    seen.add(id(cell._tc))
                    parts = []
                    for p in cell.paragraphs:
                        parts.extend(para_lines(p))
                    cells.append(" ".join(parts))
                out.append(" | ".join(cells))
    return "\n".join(out)


def _json_correct_index(opts, correct):
    if correct is None or isinstance(correct, bool):
        return None
    if isinstance(correct, int):
        return correct if 0 <= correct < len(opts) else None
    s = str(correct).strip()
    for i, o in enumerate(opts):
        if str(o).strip().casefold() == s.casefold():
            return i
    if len(s) == 1 and s.upper() in "ABCDEFGHIJKL":
        return ord(s.upper()) - 65
    if s.isdigit() and 0 <= int(s) < len(opts):
        return int(s)
    return None


def extract_file_text(file_path, extension):
    """Extract text from common office, text, markup and structured formats (sinxron)."""
    extension = extension.lower()
    path = Path(file_path)

    if extension in (".txt", ".md", ".gift", ".csv", ".tsv"):
        import csv
        raw = path.read_text(encoding="utf-8-sig", errors="replace")
        if extension in (".csv", ".tsv"):
            delimiter = "\t" if extension == ".tsv" else None
            if delimiter:
                rows = csv.reader(raw.splitlines(), delimiter=delimiter)
            else:
                try:
                    dialect = csv.Sniffer().sniff(raw[:4096], delimiters=",;|\t")
                    rows = csv.reader(raw.splitlines(), dialect)
                except csv.Error:
                    rows = csv.reader(raw.splitlines())
            return "\n".join(" | ".join(cell.strip() for cell in row) for row in rows)
        if extension == ".gift":
            # GIFT format: { =correct ~wrong ~wrong }
            out = []
            for block in re.findall(r"(?s)(.*?)\{(.*?)\}", raw):
                question, answer_part = block
                opts = []
                for marker, val in re.findall(r"([=~])\s*([^~=]+)", answer_part):
                    opts.append(("#" if marker == "=" else "") + val.strip())
                if question.strip() and opts:
                    out.append("+++\n" + question.strip() + "\n" +
                               "\n".join("===\n" + x for x in opts))
            return "\n".join(out) if out else raw
        return raw

    if extension == ".docx":
        return _docx_text(file_path)

    if extension == ".pdf":
        from pypdf import PdfReader
        reader = PdfReader(file_path)
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
        if len(text.strip()) >= 20:
            return text
        # Matn qatlami yo'q — skan PDF: OCR (1–3 bet)
        if len(reader.pages) > 3:
            raise ValueError("PDF ichida matn topilmadi. Skan PDF 3 betdan oshmasligi kerak.")
        return "\n".join(_ocr_image(img) for img in _pdf_pages_as_images(file_path, 3))

    if extension in (".xlsx", ".xlsm"):
        from openpyxl import load_workbook
        wb = load_workbook(file_path, data_only=True, read_only=True)
        lines = []
        for ws in wb.worksheets:
            for row in ws.iter_rows(values_only=True):
                vals = ["" if v is None else str(v).strip() for v in row]
                while vals and not vals[-1]:
                    vals.pop()
                if any(vals):
                    lines.append(" | ".join(vals))
        return "\n".join(lines)

    if extension == ".xls":
        import xlrd
        book = xlrd.open_workbook(file_path)
        lines = []
        for sheet in book.sheets():
            for row_idx in range(sheet.nrows):
                vals = [str(v).strip() for v in sheet.row_values(row_idx)]
                while vals and not vals[-1]:
                    vals.pop()
                if any(vals):
                    lines.append(" | ".join(vals))
        return "\n".join(lines)

    if extension in (".html", ".htm", ".xml"):
        from bs4 import BeautifulSoup
        raw = path.read_text(encoding="utf-8-sig", errors="replace")
        soup = BeautifulSoup(raw, "html.parser")
        return soup.get_text("\n", strip=True)

    if extension == ".json":
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if isinstance(data, dict):
            data = data.get("questions") or data.get("savollar") or data
        if isinstance(data, list):
            lines = []
            for item in data:
                if not isinstance(item, dict):
                    continue
                q = str(item.get("question") or item.get("savol") or "")
                img = item.get("image") or item.get("rasm")
                opts = item.get("options") or item.get("answers") or item.get("variants") or []
                correct = item.get("correct")
                if correct is None:
                    correct = item.get("answer")
                ci = _json_correct_index(opts, correct)
                lines.append("+++\n" + q + (f"\nRASM: {img}" if img else ""))
                for i, opt in enumerate(opts):
                    lines.append("===\n" + ("#" if i == ci else "") + str(opt))
            return "\n".join(lines)
        return json.dumps(data, ensure_ascii=False, indent=2)

    if extension == ".odt":
        from odf.opendocument import load
        from odf import text as odf_text, table as odf_table
        doc = load(file_path)
        paras = []
        for p in doc.getElementsByType(odf_text.P):
            paras.append("".join(n.data for n in p.childNodes if hasattr(n, "data")))
        for row in doc.getElementsByType(odf_table.TableRow):
            cells = []
            for cell in row.getElementsByType(odf_table.TableCell):
                cells.append(" ".join(
                    "".join(n.data for n in p.childNodes if hasattr(n, "data"))
                    for p in cell.getElementsByType(odf_text.P)
                ))
            paras.append(" | ".join(cells))
        return "\n".join(x for x in paras if x.strip())

    if extension == ".pptx":
        from pptx import Presentation
        prs = Presentation(file_path)
        return "\n".join(
            shape.text for slide in prs.slides for shape in slide.shapes
            if getattr(shape, "has_text_frame", False) and shape.text.strip()
        )

    if extension == ".doc":
        try:
            return subprocess.check_output(
                ["antiword", file_path], stderr=subprocess.STDOUT,
                text=True, errors="replace"
            )
        except FileNotFoundError:
            raise ValueError("DOC fayl uchun Termuxda 'pkg install antiword' o'rnating yoki DOCX formatiga o'tkazing.")

    if extension in (".jpg", ".jpeg", ".png"):
        from PIL import Image
        return _ocr_image(Image.open(file_path))

    raise ValueError(f"{extension} formati hozircha qo'llab-quvvatlanmaydi.")


# ====================== SOZLAMALAR / TAYMER ======================
def get_user_settings(user_id):
    with db() as con:
        con.execute("INSERT OR IGNORE INTO user_settings(user_id) VALUES(?)", (user_id,))
        return dict(con.execute("SELECT * FROM user_settings WHERE user_id=?", (user_id,)).fetchone())


def get_user_timer(user_id):
    return int(get_user_settings(user_id).get("timer_seconds") or 0)


def _set_timer(uid, seconds):
    with db() as con:
        con.execute("INSERT OR IGNORE INTO user_settings(user_id) VALUES(?)", (uid,))
        con.execute("UPDATE user_settings SET timer_seconds=? WHERE user_id=?", (seconds, uid))


async def set_timer_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if not context.args:
        current = get_user_timer(uid)
        keyboard = InlineKeyboardMarkup([
            [InlineKeyboardButton("O'chirilgan", callback_data="timer:0")],
            [InlineKeyboardButton("15 soniya", callback_data="timer:15"),
             InlineKeyboardButton("30 soniya", callback_data="timer:30")],
            [InlineKeyboardButton("60 soniya", callback_data="timer:60"),
             InlineKeyboardButton("120 soniya", callback_data="timer:120")]
        ])
        await update.effective_message.reply_text(
            f"⏱ Hozirgi taymer: {str(current) + ' soniya' if current else 'o‘chirilgan'}",
            reply_markup=keyboard)
        return
    try:
        seconds = int(context.args[0])
        if seconds not in (0, 15, 30, 60, 120):
            raise ValueError
    except ValueError:
        await update.effective_message.reply_text("Foydalanish: /timer 15, 30, 60, 120 yoki /timer 0")
        return
    _set_timer(uid, seconds)
    await update.effective_message.reply_text(
        "⏱ Taymer o'chirildi." if seconds == 0 else f"⏱ Har bir savol uchun {seconds} soniya belgilandi.")


async def timer_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    seconds = int(query.data.split(":")[1])
    _set_timer(query.from_user.id, seconds)
    await query.edit_message_text(
        "⏱ Taymer o'chirildi." if seconds == 0 else f"⏱ Har bir savol uchun {seconds} soniya belgilandi.")


async def contact(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text(
        "📩 Murojaat va yordam: https://t.me/quizavtobotchat"
    )


# ============================ MATNLAR ============================
WELCOME_TEXT = (
    "🎯 <b>Quiz Avto Botga xush kelibsiz, {name}!</b>\n\n"
    "Bu yerda testlar tez, tartibli va chiroyli ko'rinishda yaratiladi. 🎆\n\n"
    "--------------------\n\n"
    "🚀 <b>Imkoniyatlar:</b>\n"
    "- 📄 Fayldan avtomatik quiz yaratish (TXT, CSV, DOC, DOCX, PDF, XLS, XLSX, TSV, MD, GIFT, JPG, JPEG, PNG, JSON, XML, HTML, ODT, PPTX)\n"
    "- ✏️ Qo'lda quiz yaratish\n"
    "- 📊 Natijalar va statistika\n"
    "- 📅 Muhim sanalarni saqlash va eslatmalar olish\n"
    "- 📑 Slayt (taqdimot), referat va mustaqil ish tayyorlash\n\n"
    "--------------------\n\n"
    "📌 <b>Boshlash uchun:</b>\n"
    "- <b>Avtomatik quiz tuzish</b> — fayl yuboring, bot quizga aylantiradi\n"
    "- <b>Quiz tuzish</b> — savollarni qo'lda kiriting\n"
    "- <b>Mening quizlarim</b> — tahrirlash, ulashish va boshqarish\n"
    "- <b>Muhim sanalar</b> — tug'ilgan kun, nikoh yilligi va boshqa sanalarni saqlang\n"
    "- <b>Slayt (taqdimot)</b> — mavzuni yozing, bot tayyor referat, mustaqil ish yoki slayd beradi"
)

FILE_PROMPT = (
    "📄 <b>Fayl yuboring</b>\n\n"
    "📁 Qo'llab-quvvatlanadigan formatlar: TXT, CSV, DOC, DOCX, PDF, XLS, XLSX, TSV, MD, GIFT, JPG, JPEG, PNG, JSON, XML, HTML, ODT, PPTX\n\n"
    "To'g'ri javob <code>#</code>, <code>+</code>, ✅ yoki ✓ belgisi, <code>To'g'ri javob: B</code> qatori, javoblar kaliti "
    "yoki Word/Excel jadvalidagi alohida to'g'ri javob ustuni bilan aniq ko'rsatilishi kerak.\n\n"
    "📋 <b>Asosiy shablon:</b>\n"
    "<pre>+++\nSavol matni?\n===\n#To'g'ri javob\n===\nNoto'g'ri javob 1\n===\nNoto'g'ri javob 2\n+++</pre>\n"
    "Har bir savol alohida +++ blokida bo'lsin. Har savolda aynan bitta to'g'ri javob # bilan belgilansin va 2–12 ta javob varianti yozilsin.\n\n"
    "TXT, CSV, DOC, DOCX va matnli PDF uchun yana bir shablon:\n"
    "<pre>? Savol matni\n)+ To'g'ri javob\n)- Noto'g'ri javob</pre>\n"
    "Har yangi savol ? bilan boshlansin. Aynan bitta javob )+, qolganlari )- bilan belgilansin.\n\n"
    "🖼 <b>Rasmli savol va javoblar:</b>\n"
    "<pre>+++\nRASM: https://example.com/question.jpg\n===\n#RASM: https://example.com/correct.jpg\n===\nRASM: https://example.com/wrong.jpg\n+++</pre>\n"
    "Savol yoki javob matnli bo'lsa, RASM: qatorining oldiga matn yozing. Shu orqali rasmli savol + matnli javob, "
    "matnli savol + rasmli javob, rasmli savol + rasmli javob va oddiy matnli quiz ishlaydi.\n\n"
    "📌 DOCX uchun: +++/=== bo'limlaridagi ichki rasmlar savol yoki tegishli javobga avtomatik biriktiriladi.\n"
    "📌 TXT, CSV, DOC, PDF, XLS, XLSX uchun: savol yoki variant ichida <code>RASM: https://...</code> qatoridan foydalaning.\n"
    "📌 JPG, JPEG, PNG va 1–3 betli skan PDF: aniq matnli fayl yuboring. Javob belgilarini tekshiring.\n\n"
    f"Fayl hajmi {MAX_FILE_MB} MB dan oshmasin."
)

HELP_TEXT = (
    "📚 <b>AVTO QUIZ — Yordam</b>\n\n"
    "🤖 <b>Avtomatik quiz tuzish</b> — fayl yuboring (shablonlar va formatlar tugma bosilganda ko'rsatiladi).\n"
    "✏️ <b>Quiz tuzish</b> — nom, savol (matn yoki rasm) va variantlarni bot so'raganicha kiriting.\n"
    "📚 <b>Mening quizlarim</b> — boshlash, ulashish, natijalar, nomini o'zgartirish, savol qo'shish, o'chirish.\n"
    "📑 <b>Slayt (taqdimot)</b> — referat, mustaqil ish va slayd tayyorlash (birinchisi bepul, 5 do'st = 1 bepul ish).\n"
    "📅 <b>Muhim sanalar</b> — sana va nom saqlang, bot ertaga va o'sha kuni soat 09:00 da eslatadi.\n"
    "☀️ <b>Kun testi</b> — o'z quizlaringizdan 5 ta tasodifiy savol.\n"
    "📊 <b>Natijalar</b> — shaxsiy statistika va TOP 10.\n\n"
    "⏱ Taymer: /timer — tanlash; /timer 15, 30, 60, 120 yoki /timer 0.\n"
    "🌙 Tinch vaqt: /quiet 22:00 07:00 yoki /quiet off (eslatma shu vaqtda yuborilmaydi).\n\n"
    "🔗 /start — menyu | /play ID — test | /stop — testni to'xtatish | /mytests | /top | /daily | /dates | /newquiz\n\n"
    "📩 Murojaat: /murojaat yoki https://t.me/quizavtobotchat"
)


def main_keyboard():
    return ReplyKeyboardMarkup(
        [[KeyboardButton("📝 Test tuzish"), KeyboardButton("📑 Slayt (taqdimot)")],
         [KeyboardButton("ℹ️ Yordam"), KeyboardButton("📩 Murojaat")]],
        resize_keyboard=True
    )


def test_keyboard():
    return ReplyKeyboardMarkup(
        [[KeyboardButton("🤖 Avtomatik quiz tuzish"), KeyboardButton("✏️ Quiz tuzish")],
         [KeyboardButton("📚 Mening quizlarim"), KeyboardButton("📅 Muhim sanalar")],
         [KeyboardButton("☀️ Kun testi"), KeyboardButton("📊 Natijalar")],
         [KeyboardButton("⏱ Taymer"), KeyboardButton("🏆 Musobaqa")],
         [KeyboardButton("⬅️ Bosh menyu"), KeyboardButton("ℹ️ Yordam")]],
        resize_keyboard=True
    )


def is_admin(user_id):
    return ADMIN_ID != 0 and user_id == ADMIN_ID


def _btn(text, data):
    return InlineKeyboardButton(text, callback_data=data)


async def safe_edit(query, text, markup=None):
    try:
        await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=markup)
    except Exception as exc:
        log.debug("edit_message_text: %s", exc)


# ============================ START / HELP ============================
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    record_referral(user.id, context.args)
    save_user(user)
    await confirm_referral(context.bot, user.id)
    # Ulashish havolasi: t.me/bot?start=play_ID
    if context.args and context.args[0].startswith("play_") and context.args[0][5:].isdigit():
        test_id = int(context.args[0][5:])
        test, questions = get_test(test_id)
        if test and questions:
            await begin_session(update.effective_chat.id, user, test_id, test["title"], questions, context)
            return
        await update.message.reply_text("❌ Bunday quiz topilmadi yoki o'chirilgan.")
    await update.message.reply_text(
        WELCOME_TEXT.format(name=html.escape(user.full_name or "do'st")),
        parse_mode=ParseMode.HTML, reply_markup=main_keyboard())


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text(
        HELP_TEXT, parse_mode=ParseMode.HTML, reply_markup=test_keyboard())


async def auto_quiz_info(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text(FILE_PROMPT, parse_mode=ParseMode.HTML)


async def contest_info(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text(
        "🏆 Guruhga botni qo'shing va quiz havolasini (📚 Mening quizlarim → 🔗 Ulashish) yuboring. "
        "Har bir qatnashchi havola orqali botga o'tib, testni o'zi ishlaydi; natijalar TOP ro'yxatda chiqadi.")


# ====================== QO'LDA QUIZ YARATISH ======================
MK_TITLE_PROMPT = "✏️ <b>Yangi quiz</b>\n\nQuiz nomini yuboring:"
MK_QUESTION_PROMPT = (
    "❓ <b>{n}-savolni yuboring</b>\n\n"
    "Matn yozing yoki rasm yuboring (rasm izohiga savol matnini yozing).\n"
    "Matn ichida <code>RASM: https://...</code> qatori ham bo'lishi mumkin."
)
MK_OPTIONS_PROMPT = (
    "📝 <b>Variantlarni yuboring</b> — har biri alohida qatorda, to'g'ri javob oldiga <code>#</code> qo'ying (2–12 ta).\n\n"
    "<pre>#Moskva\nToshkent\nParij</pre>\n"
    "Variant rasmli bo'lsa: <code>Matn RASM: https://...</code>"
)


def mk_cancel_markup():
    return InlineKeyboardMarkup([[_btn("❌ Bekor qilish", "mk:cancel")]])


async def mk_start(update: Update, context: ContextTypes.DEFAULT_TYPE, test_id=None):
    if test_id:
        context.user_data["mk"] = {"step": "question", "title": "", "questions": [],
                                   "cur": None, "test_id": test_id}
        text = MK_QUESTION_PROMPT.format(n="Yangi")
    else:
        context.user_data["mk"] = {"step": "title", "title": "", "questions": [],
                                   "cur": None, "test_id": None}
        text = MK_TITLE_PROMPT
    context.user_data.pop("await", None)
    await update.effective_message.reply_text(
        text, parse_mode=ParseMode.HTML, reply_markup=mk_cancel_markup())


async def newquiz_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await mk_start(update, context)


def build_manual_question(qtext, image, options_text):
    """(savol dict, xato matni)."""
    options, correct = [], None
    for raw in options_text.splitlines():
        line = raw.strip()
        if not line:
            continue
        marked, val = _clean_marker(line)
        val = re.sub(r"^[A-La-l]\)\s*", "", val).strip()
        if not val:
            continue
        options.append(val)
        if marked:
            if correct is not None:
                return None, "❌ Faqat bitta variant # bilan belgilansin. Variantlarni qayta yuboring."
            correct = len(options) - 1
    if not 2 <= len(options) <= 12:
        return None, "❌ 2 tadan 12 tagacha variant bo'lishi kerak. Variantlarni qayta yuboring."
    if correct is None:
        return None, "❌ To'g'ri javob oldiga # qo'ying. Variantlarni qayta yuboring."
    q = _valid_question(qtext, options, correct, image)
    if not q:
        return None, "❌ Savol matni yoki rasmi topilmadi. Variantlarni qayta yuboring."
    return q, None


def mk_more_markup(count):
    return InlineKeyboardMarkup([
        [_btn("➕ Yana savol", "mk:more"), _btn("✅ Tugatish", "mk:done")],
        [_btn("❌ Bekor qilish", "mk:cancel")]
    ])


async def mk_text(update: Update, context: ContextTypes.DEFAULT_TYPE, msg):
    mk = context.user_data.get("mk")
    if not mk:
        return False
    reply = update.message.reply_text
    step = mk["step"]
    if step == "title":
        mk["title"] = msg[:100]
        mk["step"] = "question"
        await reply(MK_QUESTION_PROMPT.format(n=1), parse_mode=ParseMode.HTML,
                    reply_markup=mk_cancel_markup())
    elif step == "question":
        mk["cur"] = {"text": msg, "image": ""}
        mk["step"] = "options"
        await reply(MK_OPTIONS_PROMPT, parse_mode=ParseMode.HTML, reply_markup=mk_cancel_markup())
    elif step == "options":
        q, err = build_manual_question(mk["cur"]["text"], mk["cur"]["image"], msg)
        if err:
            await reply(err)
            return True
        mk["questions"].append(q)
        mk["cur"] = None
        mk["step"] = "more"
        await reply(f"✅ Savol qo'shildi. Jami: {len(mk['questions'])} ta.",
                    reply_markup=mk_more_markup(len(mk["questions"])))
    else:
        await reply("Pastdagi tugmalardan birini tanlang.",
                    reply_markup=mk_more_markup(len(mk["questions"])))
    return True


def created_markup(test_id):
    return InlineKeyboardMarkup([
        [_btn("▶️ Boshlash", f"qz:play:{test_id}"), _btn("🔗 Ulashish", f"qz:share:{test_id}")],
        [_btn("📚 Mening quizlarim", "qz:list")]
    ])


async def mk_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    action = query.data.split(":")[1]
    mk = context.user_data.get("mk")
    if action == "cancel":
        context.user_data.pop("mk", None)
        await safe_edit(query, "❌ Quiz yaratish bekor qilindi.")
        return
    if not mk:
        await safe_edit(query, "Bu sessiya tugagan. ✏️ Quiz tuzish tugmasini qaytadan bosing.")
        return
    uid = query.from_user.id
    if action == "more":
        if len(mk["questions"]) >= QUESTION_LIMIT:
            await query.message.reply_text(f"Savollar soni {QUESTION_LIMIT} tadan oshmasin. ✅ Tugatishni bosing.")
            return
        mk["step"] = "question"
        await query.message.reply_text(
            MK_QUESTION_PROMPT.format(n=len(mk["questions"]) + 1),
            parse_mode=ParseMode.HTML, reply_markup=mk_cancel_markup())
    elif action == "done":
        if not mk["questions"]:
            await query.message.reply_text("Kamida 1 ta savol kiriting.")
            return
        if mk["test_id"]:
            test, _ = get_test(mk["test_id"])
            if not test or test["owner_id"] != uid:
                context.user_data.pop("mk", None)
                await safe_edit(query, "❌ Quiz topilmadi.")
                return
            added = append_questions(mk["test_id"], mk["questions"])
            test_id = mk["test_id"]
            head = f"✅ Quizga {added} ta savol qo'shildi!"
        else:
            test_id = save_test(uid, mk["title"], "Qo'lda yaratilgan", mk["questions"])
            head = "✅ <b>Quiz muvaffaqiyatli yaratildi!</b>"
        context.user_data.pop("mk", None)
        await safe_edit(
            query,
            f"{head}\n\n📄 {html.escape(mk['title'] or 'Quiz')}\n"
            f"❓ Savollar: {len(mk['questions'])} ta\n🆔 Test ID: <code>{test_id}</code>",
            created_markup(test_id))


# ============================ MATN / FAYL / RASM ============================
async def other_docs(update: Update, context: ContextTypes.DEFAULT_TYPE):
    items = [_btn(f"{v[1]} {v[0]}", f"dc:kind:{k}") for k, v in akademik.TYPES.items()
             if k not in ("referat", "mustaqil")]
    await update.effective_message.reply_text(
        "Ish turini tanlang:", reply_markup=InlineKeyboardMarkup([items[i:i + 2] for i in range(0, len(items), 2)]))


def _menu_actions():
    extra_menu = {"🎓 Boshqa ishlar": other_docs}
    return {**extra_menu,
        "📝 Test tuzish": open_test_menu,
        "📑 Slayt (taqdimot)": open_docs_menu,
        "⬅️ Bosh menyu": back_main,
        "📄 Mustaqil ish": mustaqil_cmd,
        "📚 Referat": referat_cmd,
        "🖼 Slayd": slayd_cmd,
        "💳 To'lov": pay_cmd,
        "👥 Do'st taklif qilish": ref_cmd,
        "🤖 Avtomatik quiz tuzish": auto_quiz_info,
        "✏️ Quiz tuzish": mk_start,
        "📚 Mening quizlarim": mytests,
        "📅 Muhim sanalar": dates_cmd,
        "☀️ Kun testi": daily,
        "📊 Natijalar": show_top,
        "⏱ Taymer": set_timer_command,
        "🏆 Musobaqa": contest_info,
        "📩 Murojaat": contact,
        "ℹ️ Yordam": help_cmd,
    }


async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    save_user(update.effective_user)
    msg = update.message.text.strip()
    action = _menu_actions().get(msg)
    if action:
        context.user_data.pop("mk", None)
        context.user_data.pop("await", None)
        context.user_data.pop("doc", None)
        context.args = []
        await action(update, context)
        return
    if await doc_text(update, context, msg):
        return
    if await handle_await_text(update, context, msg):
        return
    if await mk_text(update, context, msg):
        return
    await update.message.reply_text("Menyudan bo'lim tanlang yoki test faylini yuboring.")


async def handle_await_text(update, context, msg):
    state = context.user_data.get("await")
    if not state:
        return False
    uid = update.effective_user.id
    if state == "date_add":
        parsed = parse_date_entry(msg)
        if not parsed:
            await update.message.reply_text(
                "❌ Format noto'g'ri. Misol:\n<code>25.12 Onamning tug'ilgan kuni</code>\n"
                "yoki yil bilan: <code>14.03.1990 Do'stimning tug'ilgan kuni</code>",
                parse_mode=ParseMode.HTML)
            return True
        month, day, year, title = parsed
        with db() as con:
            count = con.execute("SELECT COUNT(*) FROM important_dates WHERE user_id=?", (uid,)).fetchone()[0]
            if count >= 50:
                context.user_data.pop("await", None)
                await update.message.reply_text("❌ Eng ko'pi bilan 50 ta sana saqlash mumkin.")
                return True
            con.execute(
                "INSERT INTO important_dates(user_id,event_date,title,event_year) VALUES(?,?,?,?)",
                (uid, f"{month:02d}-{day:02d}", title[:100], year))
        context.user_data.pop("await", None)
        text, markup = build_dates_view(uid)
        await update.message.reply_text("✅ Sana saqlandi.\n\n" + text,
                                        parse_mode=ParseMode.HTML, reply_markup=markup)
        return True
    if state.startswith("rename:"):
        test_id = int(state.split(":")[1])
        context.user_data.pop("await", None)
        with db() as con:
            cur = con.execute("UPDATE tests SET title=? WHERE test_id=? AND owner_id=?",
                              (msg[:100], test_id, uid))
        if cur.rowcount:
            await update.message.reply_text("✅ Nom o'zgartirildi.", reply_markup=created_markup(test_id))
        else:
            await update.message.reply_text("❌ Quiz topilmadi.")
        return True
    return False


async def handle_task_file(update, context, file_id, ext, size):
    d = context.user_data["doc"]
    if ext not in (".jpg", ".jpeg", ".png", ".pdf", ".docx", ".txt"):
        await update.message.reply_text("Rasm, PDF, DOCX yoki TXT yuboring.")
        return
    if size and size > MAX_FILE_MB * 1024 * 1024:
        await update.message.reply_text(f"❌ Fayl {MAX_FILE_MB} MB dan kichik bo'lishi kerak.")
        return
    status = await update.message.reply_text("🔎 Topshiriq o'qilmoqda...")
    path = f"task_{uuid.uuid4().hex}{ext}"
    try:
        await (await context.bot.get_file(file_id)).download_to_drive(path)
        topic, req, units = await asyncio.to_thread(akademik.analyze, sys.modules[__name__], path, ext)
        if not topic:
            await status.edit_text("Mavzu aniqlanmadi. Mavzuni yozib yuboring.")
            return
        d.update(topic=topic, req=req, step="size")
        info = KIND_INFO[d["kind"]]
        sizes = sorted(set(info["sizes"]) | ({units} if 3 <= units <= 40 else set()))
        kb = [[_btn(str(n), f"dc:size:{n}") for n in sizes[i:i + 4]] for i in range(0, len(sizes), 4)]
        await status.edit_text(f"Mavzu: {topic}\nTalablar: {req[:700] or '-'}\n"
                               f"Hajm ({info['unit']}) tanlang" + (f", topshiriqda: {units}" if units else "") + ":",
                               reply_markup=InlineKeyboardMarkup(kb))
    except Exception:
        log.exception("Topshiriqni o'qishda xato")
        await status.edit_text("❌ Topshiriqni o'qib bo'lmadi. Mavzuni matn bilan yozing.")
    finally:
        if os.path.exists(path):
            os.remove(path)


async def handle_document(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    save_user(user)
    doc = update.message.document
    if (context.user_data.get("doc") or {}).get("step") == "receipt":
        await submit_receipt(update, context, doc.file_id, False)
        return
    name = doc.file_name or "test.txt"
    ext = Path(name).suffix.lower()
    if (context.user_data.get("doc") or {}).get("step") == "topic":
        await handle_task_file(update, context, doc.file_id, ext, doc.file_size)
        return
    allowed_ext = {
        ".txt", ".csv", ".doc", ".docx", ".pdf", ".xls", ".xlsx", ".xlsm",
        ".tsv", ".md", ".gift", ".jpg", ".jpeg", ".png", ".json", ".xml",
        ".html", ".htm", ".odt", ".pptx"
    }
    if ext not in allowed_ext:
        await update.message.reply_text("❌ Bu format qo'llab-quvvatlanmaydi. /help buyrug'ini ko'ring.")
        return
    if doc.file_size and doc.file_size > MAX_FILE_MB * 1024 * 1024:
        await update.message.reply_text(f"❌ Fayl {MAX_FILE_MB} MB dan kichik bo'lishi kerak.")
        return
    if not await test_quota_ok(update):
        return
    status = await update.message.reply_text("⏳ Fayl tekshirilmoqda, savollar ajratilmoqda...")
    temp_path = f"upload_{user.id}_{int(datetime.now().timestamp())}{ext}"
    try:
        tg_file = await context.bot.get_file(doc.file_id)
        await tg_file.download_to_drive(temp_path)
        text = await asyncio.to_thread(extract_file_text, temp_path, ext)
        questions = parse_questions(text)
        if not questions:
            await status.edit_text(
                "❌ Fayldan test savollari topilmadi.\n\n"
                "Har bir savolda kamida 2 ta variant va # bilan belgilangan bitta to'g'ri javob bo'lishi kerak.\n"
                "Namuna uchun 🤖 Avtomatik quiz tuzish tugmasini bosing."
            )
            return
        title = Path(name).stem
        if await tolov.test_needs_payment(update, context, status, title, name, questions):
            return
        test_id = save_test(user.id, title, name, questions)
        consume_test_quota(user.id)
        with_images = sum(1 for q in questions
                          if q.get("image") or any(RASM_RE.search(o) for o in q["options"]))
        await status.edit_text(
            f"✅ <b>Test muvaffaqiyatli yaratildi!</b>\n\n"
            f"📄 Fayl: {html.escape(name)}\n"
            f"❓ Savollar: {len(questions)} ta\n"
            + (f"🖼 Rasmli savollar: {with_images} ta\n" if with_images else "")
            + f"🆔 Test ID: <code>{test_id}</code>\n\n"
            f"▶️ Boshlash: <code>/play {test_id}</code>" + quota_note(user.id),
            parse_mode=ParseMode.HTML, reply_markup=created_markup(test_id)
        )
    except Exception as e:
        log.exception("Faylni qayta ishlashda xato")
        await status.edit_text(f"❌ Faylni o'qishda xato: {str(e)[:300]}")
    finally:
        try:
            if os.path.exists(temp_path):
                os.remove(temp_path)
        except OSError:
            pass


async def handle_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    save_user(user)
    photo = update.message.photo[-1]

    # To'lov cheki
    if (context.user_data.get("doc") or {}).get("step") == "receipt":
        await submit_receipt(update, context, photo.file_id, True)
        return

    if (context.user_data.get("doc") or {}).get("step") == "topic":
        await handle_task_file(update, context, photo.file_id, ".jpg", photo.file_size)
        return

    # Qo'lda quiz yaratish paytida rasm — savol rasmi
    mk = context.user_data.get("mk")
    if mk and mk["step"] == "question":
        mk["cur"] = {"text": (update.message.caption or "").strip(), "image": f"tg:{photo.file_id}"}
        mk["step"] = "options"
        await update.message.reply_text(MK_OPTIONS_PROMPT, parse_mode=ParseMode.HTML,
                                        reply_markup=mk_cancel_markup())
        return

    if not await test_quota_ok(update):
        return
    status = await update.message.reply_text("🖼 Rasm OCR orqali o'qilmoqda...")
    temp_path = f"upload_{user.id}_{int(datetime.now().timestamp())}.jpg"
    try:
        tg_file = await context.bot.get_file(photo.file_id)
        await tg_file.download_to_drive(temp_path)
        text = await asyncio.to_thread(extract_file_text, temp_path, ".jpg")
        questions = parse_questions(text)
        if not questions:
            await status.edit_text(
                "❌ Rasm ichidan test aniqlanmadi. OCR matnni xato o'qigan bo'lishi mumkin. "
                "Aniqroq rasm yoki TXT/DOCX fayl yuboring."
            )
            return
        if await tolov.test_needs_payment(update, context, status, "Rasmdan test", "photo.jpg", questions):
            return
        test_id = save_test(user.id, "Rasmdan test", "photo.jpg", questions)
        consume_test_quota(user.id)
        await status.edit_text(
            f"✅ Rasmdan {len(questions)} ta savol olindi!\n"
            f"🆔 Test ID: <code>{test_id}</code>\n"
            f"▶️ Boshlash: <code>/play {test_id}</code>" + quota_note(user.id),
            parse_mode=ParseMode.HTML, reply_markup=created_markup(test_id)
        )
    except Exception as e:
        log.exception("Rasm OCR xatosi")
        await status.edit_text(f"❌ Rasmni o'qishda xato: {str(e)[:250]}")
    finally:
        try:
            if os.path.exists(temp_path):
                os.remove(temp_path)
        except OSError:
            pass


# ====================== MENING QUIZLARIM ======================
def build_tests_list(uid):
    with db() as con:
        rows = con.execute(
            """SELECT t.test_id, t.title,
                      (SELECT COUNT(*) FROM questions q WHERE q.test_id=t.test_id) AS n
               FROM tests t
               WHERE t.owner_id=? AND COALESCE(t.source_name,'')!='Kun testi'
               ORDER BY t.test_id DESC LIMIT 50""", (uid,)
        ).fetchall()
    if not rows:
        return "Siz hali quiz yaratmagansiz. 🤖 Avtomatik quiz tuzish yoki ✏️ Quiz tuzish tugmasini bosing.", None
    kb = [[_btn(f"🆔{r['test_id']} · {r['title'][:35]} ({r['n']})", f"qz:open:{r['test_id']}")]
          for r in rows]
    return "📚 <b>Mening quizlarim</b>\nBoshqarish uchun quizni tanlang:", InlineKeyboardMarkup(kb)


async def mytests(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text, markup = build_tests_list(update.effective_user.id)
    await update.effective_message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=markup)


def quiz_card(test, count):
    tid = test["test_id"]
    text = (f"📚 <b>{html.escape(test['title'])}</b>\n"
            f"🆔 <code>{tid}</code>\n❓ Savollar: {count} ta\n"
            f"📎 Manba: {html.escape(test['source_name'] or '-')}")
    markup = InlineKeyboardMarkup([
        [_btn("▶️ Boshlash", f"qz:play:{tid}"), _btn("🔗 Ulashish", f"qz:share:{tid}")],
        [_btn("📊 Natijalar", f"qz:stats:{tid}"), _btn("✏️ Nomini o'zgartirish", f"qz:rename:{tid}")],
        [_btn("➕ Savol qo'shish", f"qz:add:{tid}"), _btn("🗑 O'chirish", f"qz:del:{tid}")],
        [_btn("⬅️ Orqaga", "qz:list")]
    ])
    return text, markup


def test_stats_text(test_id, title):
    with db() as con:
        agg = con.execute(
            "SELECT COUNT(*) n, AVG(percent) a, COUNT(DISTINCT user_id) u FROM results WHERE test_id=?",
            (test_id,)).fetchone()
        top = con.execute(
            """SELECT full_name, user_id, MAX(percent) AS best, COUNT(*) AS attempts
               FROM results WHERE test_id=? GROUP BY user_id
               ORDER BY best DESC, attempts ASC LIMIT 10""", (test_id,)).fetchall()
    if not agg["n"]:
        return f"📊 <b>{html.escape(title)}</b>\n\nHali hech kim ishlamagan."
    lines = [f"📊 <b>{html.escape(title)}</b>\n",
             f"👥 Ishtirokchilar: {agg['u']}",
             f"🔁 Urinishlar: {agg['n']}",
             f"📈 O'rtacha natija: {round(agg['a'], 1)}%\n",
             "🏆 <b>Eng yaxshilar:</b>"]
    for i, r in enumerate(top, 1):
        lines.append(f"{i}. {html.escape(r['full_name'] or str(r['user_id']))} — {r['best']}% ({r['attempts']} urinish)")
    return "\n".join(lines)


async def qz_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    parts = query.data.split(":")
    action = parts[1] if len(parts) > 1 else ""
    test_id = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 0
    uid = query.from_user.id

    if action == "list":
        await query.answer()
        text, markup = build_tests_list(uid)
        await safe_edit(query, text, markup)
        return

    test, qs = get_test(test_id)
    if not test:
        await query.answer("Quiz topilmadi.", show_alert=True)
        return

    if action == "play":
        await query.answer()
        if not qs:
            await query.message.reply_text("Bu quizda savol yo'q.")
            return
        await begin_session(query.message.chat_id, query.from_user, test_id, test["title"], qs, context)
        return

    if action == "share":
        await query.answer()
        username = (await context.bot.get_me()).username
        await query.message.reply_text(
            f"🔗 <b>{html.escape(test['title'])}</b>\n\nQuizni ulashish havolasi:\n"
            f"https://t.me/{username}?start=play_{test_id}\n\n"
            f"Yoki botda: <code>/play {test_id}</code>",
            parse_mode=ParseMode.HTML)
        return

    if test["owner_id"] != uid:
        await query.answer("Bu quiz sizga tegishli emas.", show_alert=True)
        return
    await query.answer()

    if action == "open":
        text, markup = quiz_card(test, len(qs))
        await safe_edit(query, text, markup)
    elif action == "stats":
        await query.message.reply_text(test_stats_text(test_id, test["title"]), parse_mode=ParseMode.HTML)
    elif action == "rename":
        context.user_data.pop("mk", None)
        context.user_data["await"] = f"rename:{test_id}"
        await query.message.reply_text("✏️ Yangi nomni yuboring:")
    elif action == "add":
        context.user_data["mk"] = {"step": "question", "title": test["title"], "questions": [],
                                   "cur": None, "test_id": test_id}
        context.user_data.pop("await", None)
        await query.message.reply_text(
            MK_QUESTION_PROMPT.format(n="Yangi"), parse_mode=ParseMode.HTML,
            reply_markup=mk_cancel_markup())
    elif action == "del":
        await safe_edit(
            query, f"🗑 <b>{html.escape(test['title'])}</b> quizini o'chirishni tasdiqlaysizmi?\n"
                   f"Savollar va natijalar ham o'chadi.",
            InlineKeyboardMarkup([[_btn("✅ Ha, o'chirish", f"qz:delok:{test_id}"),
                                   _btn("↩️ Yo'q", f"qz:open:{test_id}")]]))
    elif action == "delok":
        with db() as con:
            con.execute("DELETE FROM questions WHERE test_id=?", (test_id,))
            con.execute("DELETE FROM results WHERE test_id=?", (test_id,))
            con.execute("DELETE FROM tests WHERE test_id=? AND owner_id=?", (test_id, uid))
        text, markup = build_tests_list(uid)
        await safe_edit(query, "🗑 Quiz o'chirildi.\n\n" + text, markup)


# ====================== TEST ISHLASH ======================
async def play(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args or not context.args[0].isdigit():
        await update.effective_message.reply_text("Testni boshlash: /play TEST_ID\nTest ID ni /mytests orqali topasiz.")
        return
    test_id = int(context.args[0])
    test, questions = get_test(test_id)
    if not test or not questions:
        await update.effective_message.reply_text("❌ Bunday test topilmadi.")
        return
    await begin_session(update.effective_chat.id, update.effective_user, test_id,
                        test["title"], questions, context)


def _cancel_timer(session):
    task = session.get("timer_task")
    if task and not task.done():
        task.cancel()
    session["timer_task"] = None


# "Barcha javoblar to'g'ri", "A va B" kabi variantlar o'z joyida qoladi
ANCHOR_RE = re.compile(
    r"(barcha|hamma|hech\s*biri|yuqoridagi|yuqorida|hammasi|all of the|none of the|\b[A-L]\s*(?:va|and)\s*[A-L]\b)",
    re.I)


def shuffle_question(q):
    """Variantlarni aralashtiradi, to'g'ri javob indeksini yangilaydi."""
    opts = q["options"]
    n = len(opts)
    fixed = {i for i, o in enumerate(opts) if ANCHOR_RE.search(split_media(o)[0])}
    free = [i for i in range(n) if i not in fixed]
    order = free[:]
    random.shuffle(order)
    new = list(range(n))  # new[yangi_o'rin] = eski indeks
    for pos, old in zip(free, order):
        new[pos] = old
    return {**q, "options": [opts[o] for o in new], "correct": new.index(q["correct"])}


def prepare_questions(questions):
    qs = [shuffle_question(q) if SHUFFLE_OPTIONS else dict(q) for q in questions]
    if SHUFFLE_QUESTIONS:
        random.shuffle(qs)
    return qs


async def begin_session(chat_id, user, test_id, title, questions, context):
    key = (chat_id, user.id)
    old = SESSIONS.pop(key, None)
    if old:
        _cancel_timer(old)
    SESSIONS[key] = {
        "test_id": test_id, "title": title, "questions": prepare_questions(questions),
        "index": 0, "score": 0, "started": datetime.now(),
        "chat_id": chat_id, "user_id": user.id, "username": user.username or "",
        "full_name": user.full_name,
        "timer_seconds": get_user_timer(user.id),
        "timer_task": None, "msg_id": None
    }
    await context.bot.send_message(
        chat_id,
        f"🚀 <b>{html.escape(title)}</b>\n"
        f"👤 Ishtirokchi: {html.escape(user.full_name)}\n"
        f"📌 Savollar: {len(questions)} ta\n🔀 Savol va variantlar aralashtirildi\n\nBoshladik!",
        parse_mode=ParseMode.HTML
    )
    await send_question(chat_id, user.id, context)


def _opt_label(opt):
    text, img = split_media(opt)
    return text if text else "🖼 (rasm)"


def _poll_plan(q, idx, total):
    """Savol/variantlar quiz-poll limitiga (300/100 belgi) sig'sa to'g'ridan-to'g'ri, aks holda bo'lib yuboriladi."""
    labels = [_opt_label(o) for o in q["options"]]
    has_opt_img = any(split_media(o)[1] for o in q["options"])
    title = f"{idx + 1}/{total}. {q['question']}"
    direct = (len(title) <= 300 and not has_opt_img
              and all(len(x) <= 100 for x in labels) and len(set(labels)) == len(labels))
    return direct, title, labels


async def _send_quiz_poll(context, session, chat_id, user_id, idx, q, lines, timer_seconds):
    """Telegram quiz-poll yuboradi. Imkonsiz bo'lsa None qaytaradi (tugmali ko'rinishga o'tiladi)."""
    total = len(session["questions"])
    if len(q["options"]) > 10:
        return None
    direct, title, labels = _poll_plan(q, idx, total)
    if direct:
        poll_q, poll_opts = title, labels
    else:
        await context.bot.send_message(
            chat_id,
            f"❓ <b>{idx + 1}/{total}. {html.escape(q['question'][:1200])}</b>\n\n" + "\n".join(lines),
            parse_mode=ParseMode.HTML)
        poll_q = f"{idx + 1}/{total}. Javobni tanlang"
        poll_opts = [chr(65 + i) for i in range(len(labels))]
    kwargs = {"type": "quiz", "correct_option_id": q["correct"], "is_anonymous": False}
    if timer_seconds:
        kwargs["open_period"] = max(5, min(600, timer_seconds))
    sent = await context.bot.send_poll(chat_id, poll_q, poll_opts, **kwargs)
    POLLS[sent.poll.id] = (chat_id, user_id, idx)
    return sent


async def poll_answer_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    pa = update.poll_answer
    info = POLLS.get(pa.poll_id)
    if not info or not pa.option_ids:
        return
    chat_id, user_id, idx = info
    if pa.user.id != user_id:
        return  # guruhda boshqa odam javob bersa, e'tiborsiz
    POLLS.pop(pa.poll_id, None)
    session = SESSIONS.get((chat_id, user_id))
    if not session or session["index"] != idx:
        return
    _cancel_timer(session)
    if pa.option_ids[0] == session["questions"][idx]["correct"]:
        session["score"] += 1
    session["index"] += 1
    await asyncio.sleep(1.5)  # Telegram natijani ko'rsatib ulgursin
    if SESSIONS.get((chat_id, user_id)) is session:
        await send_question(chat_id, user_id, context)


async def send_question(chat_id, user_id, context):
    session = SESSIONS.get((chat_id, user_id))
    if not session:
        return
    idx = session["index"]
    questions = session["questions"]
    if idx >= len(questions):
        await finish_session(chat_id, user_id, context)
        return
    q = questions[idx]

    if q.get("image"):
        await send_photo_ref(context.bot, chat_id, q["image"])
    option_imgs, lines = [], []
    for i, opt in enumerate(q["options"]):
        text, img = split_media(opt)
        letter = chr(65 + i)
        if img:
            option_imgs.append((letter, text, img))
        lines.append(f"<b>{letter})</b> {html.escape((text or '🖼 (rasm)')[:200])}")
    if option_imgs:
        await send_option_images(context.bot, chat_id, option_imgs)

    timer_seconds = session.get("timer_seconds", 0)
    sent = None
    try:
        sent = await _send_quiz_poll(context, session, chat_id, user_id, idx, q, lines, timer_seconds)
    except Exception as exc:
        log.warning("Quiz-poll yuborilmadi, tugmali ko'rinishga o'tildi: %s", exc)
    session["is_poll"] = sent is not None

    if sent is None:
        buttons = [InlineKeyboardButton(chr(65 + i), callback_data=f"ans:{chat_id}:{user_id}:{idx}:{i}")
                   for i in range(len(q["options"]))]
        keyboard = [buttons[i:i + 4] for i in range(0, len(buttons), 4)]
        timer_note = f"\n\n⏱ Javob berish vaqti: {timer_seconds} soniya" if timer_seconds else ""
        sent = await context.bot.send_message(
            chat_id,
            f"❓ <b>{idx + 1}/{len(questions)}. {html.escape(q['question'][:1200])}</b>\n\n"
            + "\n".join(lines) + timer_note,
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode=ParseMode.HTML
        )
    session["msg_id"] = sent.message_id

    if timer_seconds:
        async def timeout_question(sess=session, expected_idx=idx, msg_id=sent.message_id):
            await asyncio.sleep(timer_seconds + (1 if sess.get("is_poll") else 0))
            if SESSIONS.get((chat_id, user_id)) is not sess or sess["index"] != expected_idx:
                return
            sess["timer_task"] = None
            sess["index"] += 1
            if not sess.get("is_poll"):
                try:
                    await context.bot.edit_message_reply_markup(chat_id, msg_id, reply_markup=None)
                except Exception:
                    pass
            right = q["correct"]
            await context.bot.send_message(
                chat_id,
                f"⌛ Vaqt tugadi. To'g'ri javob: {chr(65 + right)}) {html.escape(_opt_label(q['options'][right])[:200])}",
                parse_mode=ParseMode.HTML)
            await send_question(chat_id, user_id, context)
        session["timer_task"] = asyncio.create_task(timeout_question())


async def answer_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    try:
        _, chat_s, user_s, idx_s, choice_s = query.data.split(":")
        chat_id, user_id, idx, choice = map(int, (chat_s, user_s, idx_s, choice_s))
    except Exception:
        await query.answer("Noto'g'ri tugma.", show_alert=True)
        return
    if query.from_user.id != user_id:
        await query.answer("Bu savol boshqa ishtirokchi uchun. O'z testingizni /play orqali boshlang.", show_alert=True)
        return
    session = SESSIONS.get((chat_id, user_id))
    if not session or session["index"] != idx:
        await query.answer("Bu savol muddati o'tgan.", show_alert=True)
        return
    q = session["questions"][idx]
    _cancel_timer(session)
    try:
        if choice == q["correct"]:
            session["score"] += 1
            await query.answer("✅ To'g'ri javob!")
        else:
            label = _opt_label(q["options"][q["correct"]])
            # Telegram alert matni 200 belgidan oshmasligi kerak
            await query.answer(f"❌ Noto'g'ri. To'g'ri javob: {chr(65 + q['correct'])}) {label}"[:195],
                               show_alert=True)
    except Exception as exc:
        log.warning("query.answer xatosi: %s", exc)
    try:
        await query.edit_message_reply_markup(reply_markup=None)
    except Exception:
        pass
    session["index"] += 1
    await send_question(chat_id, user_id, context)


async def finish_session(chat_id, user_id, context):
    session = SESSIONS.pop((chat_id, user_id), None)
    if not session:
        return
    _cancel_timer(session)
    total = len(session["questions"])
    score = session["score"]
    percent = round(score * 100 / total, 1) if total else 0
    with db() as con:
        con.execute(
            """INSERT INTO results(test_id,user_id,username,full_name,chat_id,score,total,percent,finished_at)
               VALUES(?,?,?,?,?,?,?,?,?)""",
            (session["test_id"], user_id, session["username"], session["full_name"],
             chat_id, score, total, percent, datetime.now().isoformat(timespec="seconds"))
        )
    if percent >= 90:
        medal = "🥇"
    elif percent >= 70:
        medal = "🥈"
    elif percent >= 50:
        medal = "🥉"
    else:
        medal = "📘"
    await context.bot.send_message(
        chat_id,
        f"🏁 <b>Test yakunlandi!</b>\n\n"
        f"{medal} {html.escape(session['full_name'])}\n"
        f"✅ To'g'ri javob: {score}/{total}\n"
        f"📊 Natija: {percent}%\n\n"
        f"Yana test ishlash: /mytests",
        parse_mode=ParseMode.HTML
    )


async def daily(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    with db() as con:
        rows = con.execute(
            """SELECT q.* FROM questions q JOIN tests t ON t.test_id=q.test_id
               WHERE t.owner_id=? OR t.test_id IN (SELECT test_id FROM results WHERE user_id=?)
               ORDER BY RANDOM() LIMIT 5""", (uid, uid)
        ).fetchall()
    if len(rows) < 5:
        await update.effective_message.reply_text(
            "Kun testini tayyorlash uchun sizning quizlaringizda kamida 5 ta savol bo'lishi kerak. Avval quiz yarating.")
        return
    qs = [{"question": r["question"], "options": json.loads(r["options_json"]),
           "correct": r["correct_index"], "image": r["image"] or ""} for r in rows]
    # Kun testi bazaga yozilmaydi (test_id=0), faqat natija saqlanadi.
    await begin_session(update.effective_chat.id, update.effective_user, 0,
                        f"Kun testi {date.today().isoformat()}", qs, context)


# ====================== NATIJALAR / REYTING ======================
async def show_top(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    with db() as con:
        me = con.execute(
            """SELECT COUNT(*) n, AVG(percent) a, MAX(percent) b, SUM(score) s, SUM(total) t
               FROM results WHERE user_id=?""", (uid,)).fetchone()
        rows = con.execute(
            """SELECT user_id, full_name, SUM(score) AS points, SUM(total) AS total,
                      COUNT(*) AS attempts
               FROM results GROUP BY user_id ORDER BY points DESC, attempts DESC LIMIT 10"""
        ).fetchall()
    if not rows:
        await update.effective_message.reply_text("Hali reyting shakllanmagan. Birinchi bo'lib test ishlang! 🏆")
        return
    lines = []
    if me["n"]:
        lines += ["📊 <b>Sizning statistikangiz</b>",
                  f"🔁 Ishlangan testlar: {me['n']}",
                  f"✅ To'g'ri javoblar: {me['s']}/{me['t']}",
                  f"📈 O'rtacha natija: {round(me['a'], 1)}%",
                  f"🏅 Eng yaxshi natija: {me['b']}%\n"]
    lines.append("🏆 <b>AVTO QUIZ — TOP 10</b>\n")
    for i, r in enumerate(rows, 1):
        lines.append(f"{i}. {html.escape(r['full_name'] or str(r['user_id']))} — <b>{r['points']}</b> ball")
    await update.effective_message.reply_text("\n".join(lines), parse_mode=ParseMode.HTML)


async def top_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await show_top(update, context)


async def stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        note = "" if ADMIN_ID else "\n(ADMIN_ID sozlanmagan.)"
        await update.effective_message.reply_text("Bu buyruq faqat administrator uchun." + note)
        return
    with db() as con:
        users = con.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        tests = con.execute("SELECT COUNT(*) FROM tests").fetchone()[0]
        questions = con.execute("SELECT COUNT(*) FROM questions").fetchone()[0]
        results = con.execute("SELECT COUNT(*) FROM results").fetchone()[0]
    await update.effective_message.reply_text(
        f"📊 BOT STATISTIKASI\n\nFoydalanuvchilar: {users}\nTestlar: {tests}\nSavollar: {questions}\nYakunlangan testlar: {results}"
    )


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    key = (update.effective_chat.id, update.effective_user.id)
    session = SESSIONS.pop(key, None)
    had_state = (context.user_data.pop("mk", None) or context.user_data.pop("await", None)
                 or context.user_data.pop("doc", None))
    if session:
        _cancel_timer(session)
        if session.get("is_poll") and session.get("msg_id"):
            try:
                await context.bot.stop_poll(session["chat_id"], session["msg_id"])
            except Exception:
                pass
        await update.effective_message.reply_text("Test bekor qilindi.")
    elif had_state:
        await update.effective_message.reply_text("Amal bekor qilindi.")
    else:
        await update.effective_message.reply_text("Faol testingiz yo'q.")


# ====================== MUHIM SANALAR ======================
DATE_RE = re.compile(r"^\s*(\d{1,2})[./\-](\d{1,2})(?:[./\-](\d{4}))?\s+(.+?)\s*$", re.S)


def parse_date_entry(text):
    """'25.12 Nom' yoki '14.03.1990 Nom' -> (oy, kun, yil|0, nom) yoki None."""
    m = DATE_RE.match(text)
    if not m:
        return None
    day, month = int(m.group(1)), int(m.group(2))
    year = int(m.group(3)) if m.group(3) else 0
    try:
        date(2024, month, day)  # kabisa yili — 29-fevralga ruxsat
    except ValueError:
        return None
    if year and not (1900 <= year <= datetime.now(TZ).year):
        return None
    return month, day, year, m.group(4).strip()


def _occurrence(month, day, year):
    try:
        return date(year, month, day)
    except ValueError:  # 29-fevral, kabisa bo'lmagan yil
        return date(year, 3, 1)


def _days_left(month, day, today):
    occ = _occurrence(month, day, today.year)
    if occ < today:
        occ = _occurrence(month, day, today.year + 1)
    return (occ - today).days


def build_dates_view(uid):
    with db() as con:
        rows = con.execute(
            "SELECT * FROM important_dates WHERE user_id=?", (uid,)).fetchall()
    today = datetime.now(TZ).date()
    items = []
    for r in rows:
        m, d = map(int, r["event_date"].split("-"))
        items.append((_days_left(m, d, today), m, d, r))
    items.sort(key=lambda x: x[0])
    if not items:
        text = ("📅 <b>Muhim sanalar</b>\n\nHali sana saqlanmagan. Tug'ilgan kun, nikoh yilligi va boshqa "
                "sanalarni qo'shing — bot ertaga va o'sha kuni eslatadi.")
    else:
        lines = ["📅 <b>Muhim sanalar</b>\n"]
        for left, m, d, r in items:
            when = "bugun" if left == 0 else f"{left} kun qoldi"
            year = f".{r['event_year']}" if r["event_year"] else ""
            lines.append(f"• {d:02d}.{m:02d}{year} — {html.escape(r['title'])} ({when})")
        text = "\n".join(lines)
    kb = [[_btn("➕ Sana qo'shish", "dt:add")]]
    for left, m, d, r in items[:20]:
        kb.append([_btn(f"🗑 {d:02d}.{m:02d} {r['title'][:30]}", f"dt:del:{r['event_id']}")])
    return text, InlineKeyboardMarkup(kb)


async def dates_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text, markup = build_dates_view(update.effective_user.id)
    await update.effective_message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=markup)


async def dates_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    parts = query.data.split(":")
    uid = query.from_user.id
    if parts[1] == "add":
        context.user_data.pop("mk", None)
        context.user_data["await"] = "date_add"
        await query.message.reply_text(
            "📅 Sana va nomini bitta xabarda yuboring:\n\n"
            "<code>25.12 Onamning tug'ilgan kuni</code>\n"
            "yoki yil bilan (necha yoshga to'lishi ko'rsatiladi):\n"
            "<code>14.03.1990 Do'stimning tug'ilgan kuni</code>",
            parse_mode=ParseMode.HTML)
    elif parts[1] == "del" and len(parts) > 2 and parts[2].isdigit():
        with db() as con:
            con.execute("DELETE FROM important_dates WHERE event_id=? AND user_id=?",
                        (int(parts[2]), uid))
        text, markup = build_dates_view(uid)
        await safe_edit(query, text, markup)


def _hhmm_to_min(value):
    try:
        h, m = value.strip().split(":")
        h, m = int(h), int(m)
        if 0 <= h < 24 and 0 <= m < 60:
            return h * 60 + m
    except Exception:
        pass
    return None


def in_quiet(now_min, enabled, start, end):
    if not enabled:
        return False
    a = _hhmm_to_min(start or "22:00")
    b = _hhmm_to_min(end or "07:00")
    if a is None or b is None or a == b:
        return False
    return (now_min >= a or now_min < b) if a > b else (a <= now_min < b)


async def quiet_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    s = get_user_settings(uid)
    if not context.args:
        state = f"{s['quiet_start']} – {s['quiet_end']}" if s["quiet_enabled"] else "o'chirilgan"
        await update.effective_message.reply_text(
            f"🌙 Tinch vaqt: {state}\nO'zgartirish: /quiet 22:00 07:00 yoki /quiet off")
        return
    with db() as con:
        if context.args[0].lower() in ("off", "0", "ochir", "o'chir"):
            con.execute("UPDATE user_settings SET quiet_enabled=0 WHERE user_id=?", (uid,))
            msg = "🌙 Tinch vaqt o'chirildi."
        elif len(context.args) >= 2 and _hhmm_to_min(context.args[0]) is not None \
                and _hhmm_to_min(context.args[1]) is not None:
            con.execute(
                "UPDATE user_settings SET quiet_start=?, quiet_end=?, quiet_enabled=1 WHERE user_id=?",
                (context.args[0], context.args[1], uid))
            msg = f"🌙 Tinch vaqt: {context.args[0]} – {context.args[1]}. Eslatmalar shu vaqtda yuborilmaydi."
        else:
            msg = "Foydalanish: /quiet 22:00 07:00 yoki /quiet off"
    await update.effective_message.reply_text(msg)


async def _send_reminder(app, row, text, column, year):
    ok = False
    try:
        await app.bot.send_message(row["user_id"], text, parse_mode=ParseMode.HTML)
        ok = True
    except Forbidden:
        ok = True  # foydalanuvchi botni bloklagan — qayta urinmaymiz
    except Exception as exc:
        log.warning("Eslatma yuborilmadi (%s): %s", row["user_id"], exc)
    if ok and column in ("last_sent_year", "last_pre_year"):
        with db() as con:
            con.execute(f"UPDATE important_dates SET {column}=? WHERE event_id=?",
                        (year, row["event_id"]))


async def check_reminders(app):
    now = datetime.now(TZ)
    if now.hour < REMIND_HOUR:
        return
    today = now.date()
    tomorrow = today + timedelta(days=1)
    now_min = now.hour * 60 + now.minute
    with db() as con:
        rows = con.execute(
            """SELECT e.*, COALESCE(s.quiet_start,'22:00') AS qs, COALESCE(s.quiet_end,'07:00') AS qe,
                      COALESCE(s.quiet_enabled,1) AS qen
               FROM important_dates e LEFT JOIN user_settings s ON s.user_id=e.user_id"""
        ).fetchall()
    for r in rows:
        try:
            month, day = map(int, r["event_date"].split("-"))
        except ValueError:
            continue
        if in_quiet(now_min, r["qen"], r["qs"], r["qe"]):
            continue
        title = html.escape(r["title"])
        if _occurrence(month, day, today.year) == today and r["last_sent_year"] != today.year:
            age = f" — {today.year - r['event_year']} yil" if r["event_year"] else ""
            await _send_reminder(app, r, f"🎉 Bugun: <b>{title}</b>{age}", "last_sent_year", today.year)
        elif _occurrence(month, day, tomorrow.year) == tomorrow and r["last_pre_year"] != tomorrow.year:
            await _send_reminder(app, r, f"⏰ Ertaga: <b>{title}</b>", "last_pre_year", tomorrow.year)


async def reminder_loop(app):
    while True:
        try:
            await check_reminders(app)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Eslatmalar tekshiruvida xato")
        await asyncio.sleep(60)


async def post_init(app):
    try:
        await app.bot.set_my_commands([
            BotCommand("start", "Menyu"),
            BotCommand("newquiz", "Qo'lda quiz tuzish"),
            BotCommand("mytests", "Mening quizlarim"),
            BotCommand("dates", "Muhim sanalar"),
            BotCommand("daily", "Kun testi"),
            BotCommand("top", "Natijalar va reyting"),
            BotCommand("timer", "Taymer"),
            BotCommand("quiet", "Tinch vaqt"),
            BotCommand("stop", "Testni to'xtatish"),
            BotCommand("ref", "Do'st taklif qilish"),
            BotCommand("help", "Yordam"),
        ])
    except Exception as exc:
        log.warning("Buyruqlar ro'yxati o'rnatilmadi: %s", exc)
    app.bot_data["reminder_task"] = asyncio.create_task(reminder_loop(app))


async def post_shutdown(app):
    task = app.bot_data.get("reminder_task")
    if task:
        task.cancel()


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE):
    log.exception("Kutilmagan xatolik:", exc_info=context.error)


# ====================== HAMYON / REFERAL / BUYURTMALAR ======================
KIND_INFO = {
    "referat": {"label": "Referat", "icon": "📚", "unit": "bet", "sizes": [5, 8, 10, 15, 20], "file": "docx"},
    "mustaqil": {"label": "Mustaqil ish", "icon": "📄", "unit": "bet", "sizes": [5, 8, 10, 15, 20], "file": "docx"},
    "slayd": {"label": "Slayd (taqdimot)", "icon": "🖼", "unit": "slayd", "sizes": [8, 10, 12, 15, 20], "file": "pptx"},
}
FILE_LABELS = {"referat": "Referat", "mustaqil": "Mustaqil ish", "slayd": "Taqdimot"}
LANGS = {
    "uz": ("🇺🇿 O'zbekcha", "o'zbek tilida (lotin yozuvida)"),
    "ru": ("🇷🇺 Русский", "русском языке"),
    "en": ("🇬🇧 English", "English"),
}
DOC_LABELS = {
    "uz": {"referat": "REFERAT", "mustaqil": "MUSTAQIL ISH", "topic": "Mavzu", "by": "Bajardi",
           "check": "Tekshirdi", "plan": "REJA", "intro": "Kirish", "concl": "Xulosa",
           "sources": "FOYDALANILGAN ADABIYOTLAR", "year": "yil", "thanks": "E'tiboringiz uchun rahmat!"},
    "ru": {"referat": "РЕФЕРАТ", "mustaqil": "САМОСТОЯТЕЛЬНАЯ РАБОТА", "topic": "Тема", "by": "Выполнил(а)",
           "check": "Проверил(а)", "plan": "ПЛАН", "intro": "Введение", "concl": "Заключение",
           "sources": "СПИСОК ЛИТЕРАТУРЫ", "year": "г.", "thanks": "Спасибо за внимание!"},
    "en": {"referat": "ESSAY", "mustaqil": "INDEPENDENT WORK", "topic": "Topic", "by": "Prepared by",
           "check": "Checked by", "plan": "CONTENTS", "intro": "Introduction", "concl": "Conclusion",
           "sources": "REFERENCES", "year": "", "thanks": "Thank you for your attention!"},
}
import sys
import akademik_v6 as akademik
import grafika_v6 as grafika
import shakllar

for _k, (_label, _icon, _, _) in akademik.TYPES.items():
    KIND_INFO.setdefault(_k, {"label": _label, "icon": _icon, "unit": "bet", "sizes": [3, 5, 8, 10, 15], "file": "docx"})
    FILE_LABELS.setdefault(_k, _label)
KIND_INFO["kurs"]["sizes"] = [20, 25, 30, 35, 40]
KIND_INFO["slayd"]["sizes"] = [10, 12, 15, 20, 24, 30]


def TYPE_TITLE(kind, lang):
    return DOC_LABELS[lang].get(kind) or akademik.TYPES[kind][0].upper()


OUT_DIR = Path("out")
ACTIVE_JOBS = set()
TASKS = set()
_GEN_SEM = None


def _gen_sem():
    global _GEN_SEM
    if _GEN_SEM is None:
        _GEN_SEM = asyncio.Semaphore(2)
    return _GEN_SEM


def spawn(coro):
    task = asyncio.create_task(coro)
    TASKS.add(task)
    task.add_done_callback(TASKS.discard)
    return task


def fmt_money(n):
    return f"{int(n):,}".replace(",", " ") + " so'm"


# ---------- hamyon ----------
def get_wallet(uid):
    with db() as con:
        con.execute("INSERT OR IGNORE INTO wallet(user_id,free_docs,free_tests) VALUES(?,?,?)",
                    (uid, START_FREE_DOCS, START_FREE_TESTS))
        return dict(con.execute("SELECT * FROM wallet WHERE user_id=?", (uid,)).fetchone())


def wallet_add(uid, column, n):
    if column not in ("free_docs", "free_tests"):
        raise ValueError(column)
    get_wallet(uid)
    with db() as con:
        con.execute(f"UPDATE wallet SET {column}=MAX(0,{column}+?) WHERE user_id=?", (n, uid))


async def test_quota_ok(update):
    uid = update.effective_user.id
    if is_admin(uid) or get_wallet(uid)["free_tests"] > 0:
        return True
    await update.effective_message.reply_text(
        f"🔒 Fayldan test yaratish uchun {START_FREE_TESTS} ta bepul imkoniyat berilgan edi, u tugadi.\n\n"
        f"Davom etish uchun adminga yozing (kelishuv asosida): {ADMIN_CONTACT}")
    return False


def consume_test_quota(uid):
    if not is_admin(uid):
        wallet_add(uid, "free_tests", -1)


def quota_note(uid):
    if is_admin(uid):
        return ""
    left = get_wallet(uid)["free_tests"]
    note = f"\n🎁 Bepul imkoniyat qoldi: {left} ta"
    if left == 0:
        note += f"\n🔒 Keyingi testlar uchun: {ADMIN_CONTACT}"
    return note


async def _grant(update, context, column):
    if not is_admin(update.effective_user.id):
        await update.effective_message.reply_text("Bu buyruq faqat administrator uchun.")
        return
    try:
        uid, n = int(context.args[0]), int(context.args[1])
    except (IndexError, ValueError):
        await update.effective_message.reply_text("Foydalanish: /addtest USER_ID SON  yoki  /adddoc USER_ID SON")
        return
    wallet_add(uid, column, n)
    w = get_wallet(uid)
    await update.effective_message.reply_text(
        f"✅ {uid}: bepul testlar {w['free_tests']}, bepul ishlar {w['free_docs']}")


async def addtest_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await _grant(update, context, "free_tests")


async def adddoc_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await _grant(update, context, "free_docs")


# ---------- referal ----------
def record_referral(invited_id, args):
    """Yangi foydalanuvchi /start ref_ID orqali kelsa yozib qo'yadi (tasdiq keyin, a'zo bo'lgach)."""
    if not args or not str(args[0]).startswith("ref_") or not str(args[0])[4:].isdigit():
        return
    referrer = int(args[0][4:])
    if referrer == invited_id:
        return
    with db() as con:
        if con.execute("SELECT 1 FROM users WHERE user_id=?", (invited_id,)).fetchone():
            return  # yangi emas
        if not con.execute("SELECT 1 FROM users WHERE user_id=?", (referrer,)).fetchone():
            return
        con.execute("INSERT OR IGNORE INTO referrals(invited_id,referrer_id,confirmed,created_at) VALUES(?,?,0,?)",
                    (invited_id, referrer, datetime.now().isoformat(timespec="seconds")))


async def confirm_referral(bot, invited_id):
    with db() as con:
        row = con.execute("SELECT * FROM referrals WHERE invited_id=? AND confirmed=0", (invited_id,)).fetchone()
        if not row:
            return
        con.execute("UPDATE referrals SET confirmed=1 WHERE invited_id=?", (invited_id,))
        referrer = row["referrer_id"]
        count = con.execute("SELECT COUNT(*) FROM referrals WHERE referrer_id=? AND confirmed=1",
                            (referrer,)).fetchone()[0]
    wallet = get_wallet(referrer)
    earned = count // REFERRALS_PER_REWARD
    new = earned - wallet["ref_rewarded"]
    if new > 0:
        with db() as con:
            con.execute("UPDATE wallet SET free_docs=free_docs+?, ref_rewarded=? WHERE user_id=?",
                        (new, earned, referrer))
    msg = f"👥 Do'stingiz botga qo'shildi! Takliflaringiz: {count} ta."
    if new > 0:
        msg += f"\n🎉 Sizga {new} ta bepul ish berildi! (📑 Slayt (taqdimot) bo'limida foydalaning)"
    else:
        msg += f" Bepul ish uchun yana {REFERRALS_PER_REWARD - count % REFERRALS_PER_REWARD} ta kerak."
    try:
        await bot.send_message(referrer, msg)
    except Exception:
        pass


async def ref_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    username = (await context.bot.get_me()).username
    with db() as con:
        confirmed = con.execute("SELECT COUNT(*) FROM referrals WHERE referrer_id=? AND confirmed=1",
                                (uid,)).fetchone()[0]
    w = get_wallet(uid)
    left = REFERRALS_PER_REWARD - confirmed % REFERRALS_PER_REWARD
    await update.effective_message.reply_text(
        f"👥 <b>Do'st taklif qilish</b>\n\n"
        f"Har {REFERRALS_PER_REWARD} ta taklif qilingan do'st uchun — <b>1 ta bepul</b> slayd/referat/mustaqil ish.\n\n"
        f"🔗 Sizning havolangiz:\nhttps://t.me/{username}?start=ref_{uid}\n\n"
        f"✅ Qo'shilgan do'stlar: {confirmed} ta (yana {left} ta kerak)\n"
        f"🎁 Bepul ishlaringiz: {w['free_docs']} ta\n\n"
        f"Do'stingiz havola orqali kirib, majburiy guruhga a'zo bo'lgach hisoblanadi.",
        parse_mode=ParseMode.HTML)


# ---------- buyurtmalar ----------
def create_order(uid, full_name, kind, topic, units, lang, amount, slide_style="blue", extra=""):
    with db() as con:
        cur = con.execute(
            """INSERT INTO orders(user_id,full_name,kind,topic,units,lang,amount,status,created_at,slide_style)
               VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (uid, full_name, kind, topic, units, lang, amount, "awaiting_receipt",
             datetime.now().isoformat(timespec="seconds"), slide_style))
        oid = cur.lastrowid
        if extra:
            con.execute("UPDATE orders SET extra=? WHERE order_id=?", (extra, oid))
        return oid


def get_order(order_id):
    with db() as con:
        row = con.execute("SELECT * FROM orders WHERE order_id=?", (order_id,)).fetchone()
        return dict(row) if row else None


def set_order(order_id, **fields):
    allowed = {"status", "receipt_file"}
    cols = [k for k in fields if k in allowed]
    if not cols:
        return
    with db() as con:
        con.execute(f"UPDATE orders SET {', '.join(c + '=?' for c in cols)} WHERE order_id=?",
                    [fields[c] for c in cols] + [order_id])


def payment_text(amount, order_id=None):
    head = f"💳 <b>To'lov ma'lumotlari</b>" + (f" (buyurtma #{order_id})" if order_id else "")
    return (f"{head}\n\n"
            f"💰 Summa: <b>{fmt_money(amount)}</b>\n"
            f"💳 Karta: <code>{CARD_NUMBER}</code>\n"
            f"👤 Karta egasi: {html.escape(CARD_HOLDER)}\n\n"
            f"To'lovni amalga oshirgach, <b>chek (skrinshot) rasmini shu chatga yuboring</b>. "
            f"Admin tekshirib tasdiqlagach, ishingiz tayyorlanadi.\n"
            f"Savol bo'lsa: {ADMIN_CONTACT}")


# ---------- Gemini (bepul API) ----------
def _gemini(prompt, json_mode=False, max_tokens=16000, parts=()):
    """Gemini asosiy modelini, xato bo'lsa zaxira modellarni sinaydi."""
    if not GEMINI_API_KEY:
        raise ValueError("GEMINI_API_KEY sozlanmagan.")
    import time
    import httpx

    models = []
    for name in [GEMINI_MODEL] + GEMINI_FALLBACK_MODELS:
        if name and name not in models:
            models.append(name)

    config = {"maxOutputTokens": max_tokens}
    if json_mode:
        config["responseMimeType"] = "application/json"
    timeout = httpx.Timeout(connect=30, read=300, write=60, pool=30)
    last_error = "noma'lum xato"

    for model in models:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        use_thinking_cfg = True
        for attempt in range(2):
            cfg = dict(config)
            if use_thinking_cfg:
                cfg["thinkingConfig"] = {"thinkingLevel": "low"}
            body = {"contents": [{"role": "user", "parts": [{"text": prompt}, *parts]}],
                    "generationConfig": cfg}
            try:
                r = httpx.post(url, json=body,
                               headers={"x-goog-api-key": GEMINI_API_KEY}, timeout=timeout)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_error = f"tarmoq: {type(exc).__name__}"
                log.warning("Gemini %s tarmoq xatosi: %s", model, exc)
                if attempt == 0:
                    time.sleep(5)
                    continue
                break

            if r.status_code == 400 and use_thinking_cfg and "thinking" in r.text.lower():
                use_thinking_cfg = False
                continue
            if r.status_code in (429, 500, 502, 503, 504):
                last_error = str(r.status_code)
                log.warning("Gemini %s band/xato (%s), zaxira model tekshiriladi", model, r.status_code)
                if attempt == 0:
                    time.sleep(8)
                    continue
                break
            if r.status_code in (404, 410):
                last_error = f"{model}: model mavjud emas yoki o'chirilgan"
                log.warning("Gemini zaxira modelga o'tmoqda: %s", last_error)
                break
            if r.status_code >= 400:
                raise ValueError(f"Gemini xatosi {r.status_code}: {r.text[:200]}")

            try:
                cands = r.json().get("candidates") or []
            except Exception:
                cands = []
            if not cands:
                last_error = f"{model}: bo'sh javob"
                break
            parts = (cands[0].get("content") or {}).get("parts") or []
            answer = "".join(part.get("text", "") for part in parts if not part.get("thought"))
            if answer.strip():
                log.info("AI javobi %s modeli orqali olindi", model)
                return answer
            last_error = f"{model}: bo'sh javob"
            break

    raise ValueError(
        f"AI modellari vaqtincha javob bermadi ({last_error}). "
        "Buyurtmangiz saqlanadi, birozdan keyin qayta urinib ko'ring."
    )


def _parse_json(text):
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.I)
    i, j = t.find("{"), t.rfind("}")
    return json.loads(t[i:j + 1])


def _clean_ai_text(text):
    out = []
    for line in text.replace("\r", "").split("\n"):
        line = re.sub(r"[*#`]+", "", line).strip()
        line = re.sub(r"^(?:[-•–—]\s+|\d+[.)]\s+)", "", line)
        out.append(line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


def gen_outline(kind, topic, lang_name, n_sections):
    label = KIND_INFO[kind]["label"]
    prompt = (
        f"Sen tajribali o'qituvchisan. Mavzu: \"{topic}\". Shu mavzuda {label} uchun reja tuz. Til: {lang_name}.\n"
        f"Asosiy bo'limlar soni: {n_sections} ta (Kirish va Xulosa bo'limlarini QO'SHMA, ular alohida yoziladi). "
        f"Bo'lim sarlavhalarida raqam yozma.\n"
        f"Shuningdek mavzuga mos 8 ta foydalanilgan adabiyot (bibliografik ko'rinishda, mashhur darslik va qonunlar) yoz.\n"
        f"Faqat JSON qaytar: {{\"title\": \"...\", \"sections\": [\"...\"], \"sources\": [\"...\"]}}")
    for _ in range(2):
        try:
            data = _parse_json(_gemini(prompt, json_mode=True))
            secs = [str(x).strip() for x in data.get("sections", []) if str(x).strip()]
            if len(secs) >= 2:
                return {"title": str(data.get("title") or topic).strip(),
                        "sections": secs[:n_sections + 2],
                        "sources": [str(x).strip() for x in data.get("sources", []) if str(x).strip()][:12]}
        except (json.JSONDecodeError, AttributeError, TypeError):
            continue
    raise ValueError("Reja tuzib bo'lmadi. Qaytadan urinib ko'ring.")


def gen_section(kind, topic, title, words, lang_name, done_titles):
    label = KIND_INFO[kind]["label"]
    prompt = (
        f"{label} mavzusi: \"{topic}\". Hozir yoziladigan bo'lim: \"{title}\". Til: {lang_name}.\n"
        f"Hajmi taxminan {words} so'z. Ilmiy-uslubiy, ravon va mazmunli matn yoz.\n"
        f"Faqat oddiy matn: markdown, sarlavha va ro'yxat belgilari (-, *, #) ishlatma, paragraflarni bo'sh qator bilan ajrat.\n"
        f"Uydirma statistika, soxta iqtibos yoki noaniq raqam keltirma. Oldingi bo'limlar: {', '.join(done_titles) or 'yo`q'} — ularni takrorlama.\n"
        f"Faqat bo'lim matnini yoz, sarlavhani yozma.")
    return _clean_ai_text(_gemini(prompt))


def gen_slides(topic, n_content, lang_name):
    prompt = (
        f"Taqdimot mavzusi: \"{topic}\". Til: {lang_name}.\n"
        f"Aniq {n_content} ta mazmunli slayd tayyorla (sarlavha va yakuniy slaydlarni qo'shma). "
        f"Har slaydda 3–5 ta qisqa band bo'lsin (har biri 15 so'zdan oshmasin), mantiqiy ketma-ketlikda: "
        f"kirish, asosiy qismlar, xulosa. Uydirma statistika keltirma. Har slayd uchun 1–2 gaplik 'notes' (nutq uchun izoh) yoz.\n"
        f"Faqat JSON qaytar: {{\"title\": \"...\", \"subtitle\": \"...\", "
        f"\"slides\": [{{\"title\": \"...\", \"bullets\": [\"...\"], \"notes\": \"...\"}}]}}")
    for _ in range(2):
        try:
            data = _parse_json(_gemini(prompt, json_mode=True))
            slides = [s for s in data.get("slides", []) if isinstance(s, dict) and s.get("title")]
            if slides:
                return {"title": str(data.get("title") or topic).strip(),
                        "subtitle": str(data.get("subtitle") or "").strip(), "slides": slides[:n_content + 2]}
        except (json.JSONDecodeError, AttributeError, TypeError):
            continue
    raise ValueError("Slaydlarni tuzib bo'lmadi. Qaytadan urinib ko'ring.")


# ---------- fayl yasash ----------
def build_docx(path, kind, topic, full_name, lang, title, sections, sources):
    from docx import Document
    from docx.shared import Pt, Cm
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
    from docx.oxml.ns import qn
    from docx.oxml import OxmlElement

    L = DOC_LABELS[lang]
    doc = Document()
    sec = doc.sections[0]
    sec.left_margin, sec.right_margin = Cm(3), Cm(1.5)
    sec.top_margin, sec.bottom_margin = Cm(2), Cm(2)
    sec.different_first_page_header_footer = True
    normal = doc.styles["Normal"]
    normal.font.name = "Times New Roman"
    normal.font.size = Pt(14)
    normal.element.rPr.rFonts.set(qn("w:eastAsia"), "Times New Roman")

    def para(text="", bold=False, align=WD_ALIGN_PARAGRAPH.JUSTIFY, indent=True, size=None,
             before=0, after=0, line=1.5):
        p = doc.add_paragraph()
        pf = p.paragraph_format
        pf.alignment = align
        pf.line_spacing = line
        pf.space_before, pf.space_after = Pt(before), Pt(after)
        if indent:
            pf.first_line_indent = Cm(1.25)
        if text:
            run = p.add_run(text)
            run.bold = bold
            if size:
                run.font.size = Pt(size)
        return p

    def page_break():
        doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)

    C = WD_ALIGN_PARAGRAPH.CENTER
    # Titul varag'i
    para(L[kind], True, C, False, 24, before=150, after=24)
    para(f"{L['topic']}: {topic}", True, C, False, 18, after=60)
    para(f"{L['by']}: {full_name}", False, WD_ALIGN_PARAGRAPH.RIGHT, False, before=60)
    para(f"{L['check']}: ____________________", False, WD_ALIGN_PARAGRAPH.RIGHT, False)
    para(f"{datetime.now().year} {L['year']}".strip(), False, C, False, before=140)
    page_break()

    # Reja
    para(L["plan"], True, C, False, after=12)
    items = [L["intro"]] + [re.sub(r"^\s*\d+[.)]\s*", "", s["title"]) for s in sections[1:-1]] + [L["concl"], L["sources"].capitalize()]
    for i, item in enumerate(items, 1):
        para(f"{i}. {item}", False, WD_ALIGN_PARAGRAPH.LEFT, False)
    page_break()

    for idx, s in enumerate(sections):
        name = L["intro"] if idx == 0 else (L["concl"] if idx == len(sections) - 1
                                            else re.sub(r"^\s*\d+[.)]\s*", "", s["title"]))
        para(name.upper(), True, C, False, before=6, after=6)
        for chunk in [c.strip() for c in re.split(r"\n+", s["text"]) if c.strip()]:
            para(chunk)
        if idx != len(sections) - 1:
            para("", indent=False)
    page_break()
    para(L["sources"], True, C, False, after=12)
    for i, src in enumerate(sources, 1):
        clean_src = re.sub(r"^\s*\d+[.)]\s*", "", src)
        para(f"{i}. {clean_src}", False, WD_ALIGN_PARAGRAPH.LEFT, False)

    footer_p = sec.footer.paragraphs[0]
    footer_p.alignment = C
    run = footer_p.add_run()
    for tag, text in (("begin", None), ("instr", "PAGE"), ("end", None)):
        if tag == "instr":
            el = OxmlElement("w:instrText")
            el.set(qn("xml:space"), "preserve")
            el.text = text
        else:
            el = OxmlElement("w:fldChar")
            el.set(qn("w:fldCharType"), tag)
        run._r.append(el)
    doc.save(str(path))


def build_pptx(path, data, full_name, lang):
    from pptx import Presentation
    from pptx.util import Inches, Pt
    from pptx.dml.color import RGBColor
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.enum.text import PP_ALIGN

    L = DOC_LABELS[lang]
    NAVY, ORANGE, LIGHT, GRAY = RGBColor(0x14, 0x21, 0x3D), RGBColor(0xFC, 0xA3, 0x11), RGBColor(0xF5, 0xF7, 0xFA), RGBColor(0x33, 0x3D, 0x4D)
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    blank = prs.slide_layouts[6]

    def background(slide, color):
        fill = slide.background.fill
        fill.solid()
        fill.fore_color.rgb = color

    def rect(slide, x, y, w, h, color):
        shp = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
        shp.fill.solid()
        shp.fill.fore_color.rgb = color
        shp.line.fill.background()
        return shp

    def text(slide, x, y, w, h, content, size, color, bold=False, align=PP_ALIGN.LEFT):
        box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
        tf = box.text_frame
        tf.word_wrap = True
        p = tf.paragraphs[0]
        p.alignment = align
        run = p.add_run()
        run.text = content
        run.font.size, run.font.bold, run.font.color.rgb = Pt(size), bold, color
        return tf

    def cover(title, subtitle):
        s = prs.slides.add_slide(blank)
        background(s, NAVY)
        rect(s, 0.9, 2.1, 0.12, 2.6, ORANGE)
        text(s, 1.3, 2.0, 11, 2.0, title, 44, RGBColor(255, 255, 255), True)
        if subtitle:
            text(s, 1.3, 4.1, 11, 0.8, subtitle, 22, RGBColor(0xB8, 0xC7, 0xE0))
        return s

    s = cover(data["title"], data.get("subtitle", ""))
    if full_name:
        text(s, 1.3, 5.6, 11, 0.6, f"{L['by']}: {full_name}", 18, RGBColor(0xB8, 0xC7, 0xE0))

    for n, item in enumerate(data["slides"], 2):
        s = prs.slides.add_slide(blank)
        background(s, LIGHT)
        rect(s, 0, 0, 0.3, 7.5, ORANGE)
        text(s, 0.9, 0.45, 11.6, 1.2, _clean_ai_text(str(item["title"])), 34, NAVY, True)
        rect(s, 0.95, 1.65, 2.0, 0.06, ORANGE)
        bullets = [_clean_ai_text(str(b)) for b in (item.get("bullets") or []) if str(b).strip()][:6]
        tf = text(s, 0.95, 2.0, 11.5, 4.7, "", 22, GRAY)
        for i, b in enumerate(bullets):
            p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
            p.space_after = Pt(14)
            run = p.add_run()
            run.text = "•  " + b
            run.font.size, run.font.color.rgb = Pt(22), GRAY
        text(s, 12.0, 6.9, 1.0, 0.4, str(n), 12, GRAY, False, PP_ALIGN.RIGHT)
        if item.get("notes"):
            s.notes_slide.notes_text_frame.text = _clean_ai_text(str(item["notes"]))

    cover(L["thanks"], "")
    prs.save(str(path))




# ================= PROFESSIONAL SLAYD DIZAYNLARI =================
# UstaBot_AI loyihasidan olingan: 6 dizayn + infografika/diagramma maketlari.
"""PowerPoint taqdimot: rangli dizaynlar, rasm, diagramma va chizmalar."""
import io
import math

from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Emu, Inches, Pt


# kod: nomi, fon, matn, asosiy ranglar, shrift, bezak turi
STYLES = {
    "blue": ("🔵 Klassik ko‘k", "FFFFFF", "1B2A41", ("1F4E79", "2E86C1", "5DADE2", "154360"), "Calibri", "bar"),
    "dark": ("🌙 Qorong‘i zamonaviy", "111827", "F3F4F6", ("22D3EE", "A78BFA", "F472B6", "34D399"), "Segoe UI", "corner"),
    "green": ("🌿 Tabiat", "F4F9F1", "1E3A29", ("2E7D32", "66A83D", "A1887F", "00796B"), "Georgia", "circles"),
    "sun": ("🌅 Issiq quyosh", "FFF8F0", "43281C", ("E8590C", "F59F00", "D6336C", "C92A2A"), "Trebuchet MS", "circles"),
    "violet": ("🟣 Binafsha", "F8F5FF", "2D1B4E", ("6D28D9", "9333EA", "DB2777", "4F46E5"), "Calibri", "corner"),
    "minimal": ("⚪ Minimal", "FFFFFF", "222222", ("222222", "E11D48", "6B7280", "9CA3AF"), "Arial", "line"),
}
W, H = Inches(13.333), Inches(7.5)


def prompt(topic: str, count: int) -> str:
    return (
        f"Mavzu bo'yicha {count - 2} ta mazmunli slayd tuz (titul va yakuniy rahmat slaydi alohida avtomatik yaratiladi; mazmunli slaydlarning oxirgisi xulosa). "
        "Mavzu tilida yoz. Slayd turlarini aralashtirib ishlat:\n"
        '- "bullets": points (3-5 qisqa band)\n'
        '- "cards": items [{"label":"..","text":".."}] (3-4 ta)\n'
        '- "process", "cycle", "timeline": items (3-5 ta; label juda qisqa)\n'
        '- "chart": chart {"kind":"bar|pie|line","labels":[..],"values":[sonlar]}, points (1-2 izoh)\n'
        '- "table": rows [[sarlavhalar],[qiymatlar]] (ko\'pi bilan 5 qator, 4 ustun)\n'
        "Rasm yaratish shart emas. Kartochka, jarayon, vaqt chizig'i yoki diagramma kabi infografikalardan foydalan. "
        "Aniq statistikani bilmasang chart qo'shma. "
        'Format: {"title":"..","subtitle":"..","slides":[{"type":"..","title":".."}]}\n'
        f"Mavzu: {topic}")


def rgb(code):
    return RGBColor.from_string(code)


class Deck:
    def __init__(self, style: str):
        _, self.bg, self.fg, self.colors, self.font, self.decor = STYLES[style]
        self.pres = Presentation()
        self.pres.slide_width, self.pres.slide_height = W, H

    def shape(self, slide, kind, x, y, w, h, color):
        s = slide.shapes.add_shape(kind, Emu(int(x)), Emu(int(y)), Emu(int(w)), Emu(int(h)))
        s.fill.solid()
        s.fill.fore_color.rgb = rgb(color)
        s.line.fill.background()
        s.shadow.inherit = False
        return s

    def write(self, frame, lines, size, color, bold=False, align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP):
        frame.clear()
        frame.word_wrap = True
        frame.vertical_anchor = anchor
        for i, line in enumerate(lines):
            p = frame.paragraphs[0] if i == 0 else frame.add_paragraph()
            p.alignment, p.space_after = align, Pt(size * 0.5)
            run = p.add_run()
            run.text = line
            f = run.font
            f.size, f.bold, f.name, f.color.rgb = Pt(size), bold, self.font, rgb(color)

    def text(self, slide, x, y, w, h, lines, size, color=None, **kw):
        box = slide.shapes.add_textbox(Emu(int(x)), Emu(int(y)), Emu(int(w)), Emu(int(h)))
        self.write(box.text_frame, lines, size, color or self.fg, **kw)

    def slide(self):
        s = self.pres.slides.add_slide(self.pres.slide_layouts[6])
        s.background.fill.solid()
        s.background.fill.fore_color.rgb = rgb(self.bg)
        a, b = self.colors[0], self.colors[1]
        if self.decor == "bar":
            self.shape(s, MSO_SHAPE.RECTANGLE, 0, 0, Inches(0.3), H, a)
        elif self.decor == "corner":
            self.shape(s, MSO_SHAPE.RECTANGLE, 0, 0, W, Inches(0.14), a)
            self.shape(s, MSO_SHAPE.RECTANGLE, W - Inches(3), H - Inches(0.14), Inches(3), Inches(0.14), b)
        elif self.decor == "circles":
            self.shape(s, MSO_SHAPE.OVAL, W - Inches(1.1), -Inches(0.9), Inches(2), Inches(2), b)
            self.shape(s, MSO_SHAPE.OVAL, -Inches(0.6), H - Inches(0.7), Inches(1.3), Inches(1.3), a)
        else:
            self.shape(s, MSO_SHAPE.RECTANGLE, Inches(0.8), Inches(1.45), Inches(1.4), Inches(0.07), b)
        return s

    def title(self, slide, text):
        self.text(slide, Inches(0.8), Inches(0.35), Inches(11.4), Inches(1.1), [text[:90]],
                  32 if len(text) <= 48 else 25, self.colors[0], bold=True, anchor=MSO_ANCHOR.MIDDLE)

    def bullets(self, slide, points, x, y, w, h):
        total = sum(map(len, points))
        self.text(slide, x, y, w, h, ["●  " + p for p in points], 24 if total < 260 else 20 if total < 500 else 16)

    def block(self, slide, kind, x, y, w, h, color, lines, size):
        s = self.shape(slide, kind, x, y, w, h, color)
        ink = "111827" if self._light(color) else "FFFFFF"
        self.write(s.text_frame, lines, size, ink, bold=True, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)

    @staticmethod
    def _light(code):
        r, g, b = (int(code[i:i + 2], 16) for i in (0, 2, 4))
        return 0.299 * r + 0.587 * g + 0.114 * b > 150

    def color(self, i):
        return self.colors[i % len(self.colors)]

    # ---------- chizmalar ----------
    def cards(self, slide, items):
        n = len(items)
        gap, left, width = Inches(0.3), Inches(0.8), Inches(11.7)
        w = (width - gap * (n - 1)) / n
        for i, (label, text) in enumerate(items):
            x = left + i * (w + gap)
            self.block(slide, MSO_SHAPE.ROUND_2_SAME_RECTANGLE, x, Inches(1.9), w, Inches(1.3), self.color(i), [label], 18)
            self.text(slide, x, Inches(3.4), w, Inches(3.2), [text], 18, align=PP_ALIGN.CENTER)

    def process(self, slide, items):
        n = len(items)
        w = Inches(11.7) / n
        for i, (label, text) in enumerate(items):
            x = Inches(0.8) + i * w
            self.block(slide, MSO_SHAPE.OVAL, x + w / 2 - Inches(0.5), Inches(2.0), Inches(1), Inches(1),
                       self.color(i), [str(i + 1)], 24)
            if i < n - 1:
                self.shape(slide, MSO_SHAPE.RIGHT_ARROW, x + w - Inches(0.35), Inches(2.33), Inches(0.7), Inches(0.33),
                           self.color(i))
            self.text(slide, x + Inches(0.1), Inches(3.3), w - Inches(0.2), Inches(3.3), [label], 18,
                      self.color(i), bold=True, align=PP_ALIGN.CENTER)
            if text:
                self.text(slide, x + Inches(0.1), Inches(4.3), w - Inches(0.2), Inches(2.4), [text], 16,
                          align=PP_ALIGN.CENTER)

    def timeline(self, slide, items):
        n = len(items)
        w = Inches(11.7) / n
        self.shape(slide, MSO_SHAPE.RECTANGLE, Inches(0.8), Inches(4.05), Inches(11.7), Inches(0.08), self.colors[0])
        for i, (label, text) in enumerate(items):
            x = Inches(0.8) + i * w
            up = i % 2 == 0
            self.shape(slide, MSO_SHAPE.OVAL, x + w / 2 - Inches(0.2), Inches(3.89), Inches(0.4), Inches(0.4), self.color(i))
            self.block(slide, MSO_SHAPE.ROUNDED_RECTANGLE, x + Inches(0.08), Inches(2.6 if up else 4.6),
                       w - Inches(0.16), Inches(1.0), self.color(i), [label], 15)
            self.text(slide, x + Inches(0.05), Inches(1.55 if up else 5.75), w - Inches(0.1), Inches(1.0), [text], 12,
                      align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.BOTTOM if up else MSO_ANCHOR.TOP)

    def cycle(self, slide, items):
        n = len(items)
        cx, cy = Inches(6.65), Inches(4.3)
        self.shape(slide, MSO_SHAPE.DONUT, cx - Inches(1.5), cy - Inches(1.5), Inches(3), Inches(3),
                   self.colors[2]).adjustments[0] = 0.08
        for i, (label, _) in enumerate(items):
            angle = -math.pi / 2 + 2 * math.pi * i / n
            x, y = cx + Inches(3.3) * math.cos(angle), cy + Inches(2.1) * math.sin(angle)
            self.block(slide, MSO_SHAPE.ROUNDED_RECTANGLE, x - Inches(1.35), y - Inches(0.5), Inches(2.7), Inches(1.0),
                       self.color(i), [label], 16)

    def chart(self, slide, spec, points):
        labels = [str(v)[:24] for v in spec["labels"]][:8]
        values = [float(v) for v in spec["values"]][:8]
        if len(labels) < 2 or len(labels) != len(values) or not all(map(math.isfinite, values)):
            raise ValueError
        pie = spec.get("kind") == "pie" and min(values) >= 0 and sum(values) > 0
        kind = XL_CHART_TYPE.PIE if pie else (
            XL_CHART_TYPE.LINE_MARKERS if spec.get("kind") == "line" else XL_CHART_TYPE.COLUMN_CLUSTERED)
        data = CategoryChartData()
        data.categories = labels
        data.add_series("Qiymat", values)
        chart = slide.shapes.add_chart(kind, Inches(0.8), Inches(1.7), Inches(8.2), Inches(5.2), data).chart
        chart.font.size, chart.font.color.rgb, chart.font.name = Pt(14), rgb(self.fg), self.font
        chart.has_title = False
        chart.has_legend = pie
        series = chart.plots[0].series[0]
        if pie:
            chart.legend.position, chart.legend.include_in_layout = XL_LEGEND_POSITION.BOTTOM, False
            for i in range(len(values)):
                fill = series.points[i].format.fill
                fill.solid()
                fill.fore_color.rgb = rgb((self.colors * 2)[i])
        elif kind == XL_CHART_TYPE.COLUMN_CLUSTERED:
            series.format.fill.solid()
            series.format.fill.fore_color.rgb = rgb(self.colors[0])
        else:
            series.format.line.color.rgb = rgb(self.colors[0])
        if points:
            self.bullets(slide, points[:2], Inches(9.3), Inches(2.2), Inches(3.4), Inches(3.8))

    def table(self, slide, rows):
        rows = [[str(c)[:80] for c in r][:4] for r in rows if isinstance(r, list) and r][:6]
        if len(rows) < 2:
            raise ValueError
        cols = max(map(len, rows))
        table = slide.shapes.add_table(len(rows), cols, Inches(0.8), Inches(1.8), Inches(11.7),
                                       Inches(0.7) * len(rows)).table
        for i, row in enumerate(rows):
            for j in range(cols):
                cell = table.cell(i, j)
                color = self.colors[0] if i == 0 else self.bg
                cell.fill.solid()
                cell.fill.fore_color.rgb = rgb(color)
                ink = ("111827" if self._light(color) else "FFFFFF") if i == 0 else self.fg
                self.write(cell.text_frame, [row[j] if j < len(row) else ""], 16, ink, bold=i == 0)


def _strings(value, limit=5, size=160):
    return [str(v)[:size] for v in value if str(v).strip()][:limit] if isinstance(value, list) else []


def _items(value):
    result = []
    for item in value if isinstance(value, list) else []:
        if isinstance(item, dict) and item.get("label"):
            result.append((str(item["label"])[:32], str(item.get("text", ""))[:110]))
        elif isinstance(item, str):
            result.append((item[:32], ""))
    return result[:5]


def normalize(spec, count: int):
    if not isinstance(spec, dict):
        raise ValueError("Taqdimot tuzib bo‘lmadi. Qayta urinib ko‘ring.")
    slides = [s for s in spec.get("slides", []) if isinstance(s, dict)][:count - 2]
    if not slides:
        raise ValueError("Taqdimot tuzib bo‘lmadi. Qayta urinib ko‘ring.")
    return {**spec, "slides": slides}


def make_pptx(spec: dict, style: str, author: str = "", lang: str = "uz") -> bytes:
    deck = Deck(style)
    title = str(spec.get("title", "Taqdimot"))[:100]
    first = deck.slide()
    width = Inches(11.4)
    deck.text(first, Inches(0.8), Inches(1.6), width, Inches(3), [title], 44 if len(title) < 40 else 32,
              deck.colors[0], bold=True, anchor=MSO_ANCHOR.BOTTOM)
    deck.text(first, Inches(0.8), Inches(4.8), width, Inches(1.4), [str(spec.get("subtitle", ""))[:160]], 20)
    if author:
        by_label = DOC_LABELS.get(lang, DOC_LABELS["uz"])["by"]
        deck.text(first, Inches(0.8), Inches(6.2), Inches(8.0), Inches(0.5),
                  [f"{by_label}: {author[:100]}"], 14, deck.fg)

    for index, item in enumerate(spec["slides"]):
        slide = deck.slide()
        deck.title(slide, str(item.get("title", "")))
        kind, points, items = item.get("type"), _strings(item.get("points")), _items(item.get("items"))
        try:
            if kind == "cards" and len(items) >= 2:
                deck.cards(slide, items[:4])
            elif kind in ("process", "timeline", "cycle") and len(items) >= 3:
                getattr(deck, kind)(slide, items)
            elif kind == "chart":
                deck.chart(slide, item["chart"], points)
            elif kind == "table":
                deck.table(slide, item["rows"])
            else:
                points = points or [f"{a}: {b}" if b else a for a, b in items]
                if points:
                    deck.bullets(slide, points, Inches(0.8), Inches(1.9), Inches(11.4), Inches(4.8))
            if item.get("notes"):
                slide.notes_slide.notes_text_frame.text = _clean_ai_text(str(item["notes"]))
        except (KeyError, TypeError, ValueError, OSError):
            fallback = points or [f"{a}: {b}" if b else a for a, b in items]
            if fallback:
                deck.bullets(slide, fallback, Inches(0.8), Inches(1.9), Inches(11.4), Inches(4.8))
            if item.get("notes"):
                slide.notes_slide.notes_text_frame.text = _clean_ai_text(str(item["notes"]))

    # Eski tizimdagi yakuniy "E'tiboringiz uchun rahmat" slaydi saqlanadi.
    closing = deck.slide()
    deck.text(closing, Inches(0.8), Inches(2.35), Inches(11.7), Inches(2.0),
              [DOC_LABELS.get(lang, DOC_LABELS["uz"])["thanks"]], 38,
              deck.colors[0], bold=True, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)
    buf = io.BytesIO()
    deck.pres.save(buf)
    return buf.getvalue()


def gen_professional_slides(topic, total_count, lang_name):
    """AI dan dizayn turiga mos tuzilgan slaydlar JSON rejasini oladi."""
    prompt_text = prompt(topic, total_count) + (
        f"\nTil: {lang_name}. Faqat {total_count - 2} ta mazmunli slayd qaytar. "
        "Titul alohida avtomatik yaratiladi. Yakuniy mazmunli slayd xulosa bo'lsin. "
        "Har bir slayd uchun type, title va kerakli points/items/chart/rows maydonlarini to'ldir. "
        "Diagramma faqat mavzuda aniq, ishonchli raqamlar mavjud bo'lsa ishlat; aks holda bullets yoki cards tanla. "
        "Raqamlarni o'ylab topma. JSON dan tashqari izoh yozma."
    )
    last_error = None
    for _ in range(2):
        try:
            data = _parse_json(_gemini(prompt_text, json_mode=True, max_tokens=16000))
            data = normalize(data, total_count)
            if len(data["slides"]) != total_count - 2:
                raise ValueError(f"AI {total_count - 2} ta mazmunli slayd o'rniga {len(data['slides'])} ta slayd qaytardi")
            # Noto'g'ri yoki qo'llanmaydigan slayd turlarini xavfsiz matnli slaydga aylantirish.
            allowed = {"bullets", "cards", "process", "timeline", "cycle", "chart", "table"}
            for item in data["slides"]:
                if item.get("type") not in allowed:
                    item["type"] = "bullets"
                if not isinstance(item.get("points"), list):
                    item["points"] = []
                if not isinstance(item.get("items"), list):
                    item["items"] = []
            return data
        except Exception as exc:
            last_error = exc
    raise ValueError(f"Professional slayd rejasi olinmadi: {str(last_error)[:180]}")

def build_professional_pptx(path, data, full_name, lang, style):
    shakllar.install(Deck)
    # Rasmlar generatsiyasi ataylab qo'shilmagan: so'rov faqat dizayn va infografika qismlarini ko'chirish edi.
    content = make_pptx(data, style, author=full_name, lang=lang)
    Path(path).write_bytes(content)
    try:
        grafika.decorate_slides(path, data["slides"], style)
    except Exception:
        log.exception("Slaydga rasm qo'shilmadi")


async def generate_work(kind, topic, units, lang, full_name, progress, slide_style="blue", req=""):
    lang_name = LANGS[lang][1]
    OUT_DIR.mkdir(exist_ok=True)
    # Topshiriqda "Bajardi: ..." qatori bo'lsa, profil nomi o'rniga shu ism yoziladi.
    m = re.search(r"^Bajardi\s*:\s*(.+)$", req or "", re.M | re.I)
    full_name = m.group(1).strip()[:100] if m else full_name
    ext = KIND_INFO[kind]["file"]
    path = OUT_DIR / f"{uuid.uuid4().hex}.{ext}"
    L = DOC_LABELS[lang]

    if kind == "slayd":
        await progress("⏳ Professional slayd rejasi tayyorlanmoqda...")
        data = await asyncio.to_thread(akademik.gen_slides, sys.modules[__name__], topic, units, lang_name, req)
        await progress("🎨 Tanlangan dizayn va infografikalar chizilmoqda...")
        if slide_style not in STYLES:
            slide_style = "blue"
        await asyncio.to_thread(build_professional_pptx, path, data, full_name, lang, slide_style)
        return path

    await progress("✍️ Hujjat yozilmoqda (bir necha daqiqa)...")
    await asyncio.to_thread(akademik.generate_doc, sys.modules[__name__], path, kind, topic,
                            units, lang, full_name, req, slide_style)
    return path

    body_pages = max(2, units - 3)
    n_sections = max(3, min(8, body_pages // 2 + 1))
    total_words = body_pages * 250
    intro_w, concl_w = max(120, int(total_words * 0.08)), max(100, int(total_words * 0.07))
    main_w = max(150, (total_words - intro_w - concl_w) // n_sections)

    await progress("⏳ Reja tuzilmoqda...")
    outline = await asyncio.to_thread(gen_outline, kind, topic, lang_name, n_sections)
    plan = ([(L["intro"], intro_w)] + [(t, main_w) for t in outline["sections"]] + [(L["concl"], concl_w)])
    sections, done = [], []
    for i, (title, words) in enumerate(plan, 1):
        await progress(f"✍️ Matn yozilmoqda... {i}/{len(plan)}")
        text = await asyncio.to_thread(gen_section, kind, topic, title, words, lang_name, done)
        sections.append({"title": title, "text": text})
        done.append(title)
    await progress("📄 Fayl yasalmoqda...")
    await asyncio.to_thread(build_docx, path, kind, topic, full_name, lang, outline["title"],
                            sections, outline["sources"])
    return path


async def run_job(bot, chat_id, user_id, full_name, kind, topic, units, lang, use_free, order_id=None, slide_style="blue", req=""):
    if user_id in ACTIVE_JOBS:
        await bot.send_message(chat_id, "⏳ Avvalgi ishingiz hali tayyorlanmoqda, kuting.")
        return False
    ACTIVE_JOBS.add(user_id)
    status = await bot.send_message(chat_id, "⏳ Tayyorlash boshlandi...")
    path = None

    async def progress(text):
        try:
            await bot.edit_message_text(text, chat_id, status.message_id)
        except Exception:
            pass

    try:
        async with _gen_sem():
            path = await generate_work(kind, topic, units, lang, full_name, progress, slide_style, req)
        safe = re.sub(r"[^\w\- ]+", "", topic, flags=re.U).strip()[:40] or "ish"
        info = KIND_INFO[kind]
        await bot.send_document(
            chat_id, path.read_bytes(), filename=f"{FILE_LABELS[kind]} {safe}.{info['file']}",
            caption=(f"✅ {info['label']} tayyor!\n📝 {topic[:100]}\n\n"
                     f"⚠️ Matn sun'iy intellekt yordamida yozilgan: faktlar va adabiyotlar ro'yxatini tekshirib, "
                     f"titul varag'idagi ma'lumotlarni (universitet, fan) o'zingiz to'ldiring."))
        if use_free and not is_admin(user_id):
            wallet_add(user_id, "free_docs", -1)
        with db() as con:
            con.execute("UPDATE wallet SET docs_made=docs_made+1 WHERE user_id=?", (user_id,))
        if order_id:
            set_order(order_id, status="done")
        try:
            await bot.delete_message(chat_id, status.message_id)
        except Exception:
            pass
        return True
    except Exception as exc:
        log.exception("Ish tayyorlashda xato")
        await bot.send_message(
            chat_id,
            f"❌ Tayyorlashda xatolik: {str(exc)[:250]}\n\n"
            f"Bepul imkoniyatingiz yoki to'lovingiz saqlanib qoldi. Birozdan keyin qayta urinib ko'ring "
            f"yoki {ADMIN_CONTACT} ga yozing.")
        if order_id and ADMIN_ID:
            try:
                await bot.send_message(
                    ADMIN_ID, f"⚠️ Buyurtma #{order_id} tayyorlanmadi: {str(exc)[:200]}",
                    reply_markup=InlineKeyboardMarkup([[_btn("🔄 Qayta urinish", f"ord:retry:{order_id}")]]))
            except Exception:
                pass
        return False
    finally:
        ACTIVE_JOBS.discard(user_id)
        if path and path.exists():
            try:
                path.unlink()
            except OSError:
                pass


# ---------- slayt / referat menyusi ----------
def docs_keyboard():
    return ReplyKeyboardMarkup(
        [[KeyboardButton("📄 Mustaqil ish"), KeyboardButton("📚 Referat")],
         [KeyboardButton("🖼 Slayd"), KeyboardButton("💳 To'lov")],
         [KeyboardButton("🎓 Boshqa ishlar")],
         [KeyboardButton("👥 Do'st taklif qilish"), KeyboardButton("⬅️ Bosh menyu")]],
        resize_keyboard=True)


async def open_test_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text(
        "📝 <b>Test tuzish bo'limi</b>\n\nKerakli amalni tanlang.\n"
        f"🎁 Fayldan test yaratish uchun {START_FREE_TESTS} ta bepul imkoniyat beriladi.",
        parse_mode=ParseMode.HTML, reply_markup=test_keyboard())


async def open_docs_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text(
        "📑 <b>Slayt, referat va mustaqil ish</b>\n\n"
        "Mavzuni yozasiz — bot tayyor fayl (Word yoki PowerPoint) tayyorlab beradi.\n\n"
        f"🎁 Birinchi ish <b>bepul</b> ({FREE_MAX_UNITS} bet/slaydgacha)\n"
        f"💰 Keyingilari: 1 bet yoki 1 slayd — <b>{fmt_money(PRICE_PER_UNIT)}</b>\n"
        f"👥 Yoki {REFERRALS_PER_REWARD} ta do'st taklif qiling — yana 1 ta bepul ish.",
        parse_mode=ParseMode.HTML, reply_markup=docs_keyboard())


async def back_main(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text("🏠 Bosh menyu", reply_markup=main_keyboard())


def _doc_cancel_markup():
    return InlineKeyboardMarkup([[_btn("❌ Bekor qilish", "dc:cancel")]])


async def doc_start(update: Update, context: ContextTypes.DEFAULT_TYPE, kind):
    if not GEMINI_API_KEY:
        await update.effective_message.reply_text(
            f"⚠️ Bu xizmat hozircha sozlanmagan. Admin bilan bog'laning: {ADMIN_CONTACT}")
        return
    context.user_data["doc"] = {"kind": kind, "step": "topic"}
    info = KIND_INFO[kind]
    await update.effective_message.reply_text(
        f"{info['icon']} <b>{info['label']}</b>\n\nMavzuni yozing yoki topshiriqni yuboring (rasm, PDF, DOCX):",
        parse_mode=ParseMode.HTML, reply_markup=_doc_cancel_markup())


async def referat_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await doc_start(update, context, "referat")


async def mustaqil_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await doc_start(update, context, "mustaqil")


async def slayd_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await doc_start(update, context, "slayd")


async def doc_text(update: Update, context: ContextTypes.DEFAULT_TYPE, msg):
    d = context.user_data.get("doc")
    if not d:
        return False
    if d["step"] == "topic":
        d["topic"] = msg[:200]
        d["step"] = "size"
        info = KIND_INFO[d["kind"]]
        kb = [[_btn(f"{n} {info['unit']}", f"dc:size:{n}") for n in info["sizes"]],
              [_btn("❌ Bekor qilish", "dc:cancel")]]
        await update.message.reply_text(
            f"📝 Mavzu: <b>{html.escape(d['topic'])}</b>\n\nHajmini tanlang:",
            parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(kb))
    elif d["step"] == "receipt":
        await update.message.reply_text("🧾 To'lov chekining rasmini (skrinshot) yuboring.")
    else:
        await update.message.reply_text("Pastdagi tugmalardan birini tanlang.")
    return True


def doc_summary(uid, d):
    info = KIND_INFO[d["kind"]]
    units = d["units"]
    amount = units * PRICE_PER_UNIT
    w = get_wallet(uid)
    can_free = is_admin(uid) or (w["free_docs"] > 0 and units <= FREE_MAX_UNITS)
    text = (f"{info['icon']} <b>{info['label']}</b>\n\n"
            f"📝 Mavzu: {html.escape(d['topic'])}\n"
            f"📄 Hajmi: {units} {info['unit']}\n"
            f"🌐 Til: {LANGS[d['lang']][0]}\n")
    if d["kind"]:
        style_code = d.get("slide_style", "blue")
        text += f"🎨 Dizayn: {STYLES.get(style_code, STYLES['blue'])[0]}\n"
    text += "\n"
    kb = []
    if can_free:
        text += f"🎁 Sizda bepul imkoniyat bor ({w['free_docs']} ta). Bu ish <b>bepul</b> tayyorlanadi!"
        kb.append([_btn("🎁 Bepul tayyorlash", "dc:free")])
    else:
        text += f"💰 Narxi: <b>{fmt_money(amount)}</b>\n"
        if w["free_docs"] > 0:
            text += f"(Bepul ish {FREE_MAX_UNITS} {info['unit']}gacha. Kichikroq hajm tanlasangiz bepul bo'ladi.)\n"
        text += (f"\n👥 Yoki {REFERRALS_PER_REWARD} ta do'st taklif qiling — 1 ta bepul ish: "
                 f"«👥 Do'st taklif qilish» tugmasi.")
        kb.append([_btn(f"💳 To'lov qilish ({fmt_money(amount)})", "dc:pay")])
    kb.append([_btn("❌ Bekor qilish", "dc:cancel")])
    return text, InlineKeyboardMarkup(kb)


async def doc_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    parts = query.data.split(":")
    action = parts[1]
    d = context.user_data.get("doc")
    uid = query.from_user.id
    if action == "cancel":
        await query.answer()
        context.user_data.pop("doc", None)
        await safe_edit(query, "❌ Bekor qilindi.")
        return
    if action == "kind" and parts[2] in akademik.TYPES:
        await query.answer()
        await doc_start(update, context, parts[2])
        return
    if not d:
        await query.answer("Sessiya tugagan. Bo'limni qaytadan tanlang.", show_alert=True)
        return
    if action == "size" and d.get("step") == "size":
        await query.answer()
        d["units"] = int(parts[2])
        d["step"] = "lang"
        kb = [[_btn(label, f"dc:lang:{code}") for code, (label, _) in LANGS.items()],
              [_btn("❌ Bekor qilish", "dc:cancel")]]
        await safe_edit(query, "🌐 Tilni tanlang:", InlineKeyboardMarkup(kb))
    elif action == "lang" and d.get("step") == "lang":
        await query.answer()
        d["lang"] = parts[2]
        if d.get("kind"):
            d["step"] = "style"
            style_rows = []
            style_items = list(STYLES.items())
            for i in range(0, len(style_items), 2):
                style_rows.append([_btn(style_items[j][1][0], f"dc:style:{style_items[j][0]}")
                                   for j in range(i, min(i + 2, len(style_items)))])
            style_rows.append([_btn("❌ Bekor qilish", "dc:cancel")])
            await safe_edit(query, "🎨 <b>Professional dizaynni tanlang:</b>", InlineKeyboardMarkup(style_rows))
        else:
            d["step"] = "confirm"
            text, markup = doc_summary(uid, d)
            await safe_edit(query, text, markup)
    elif action == "style" and d.get("step") == "style":
        style = parts[2]
        if style not in STYLES:
            await query.answer("Dizayn topilmadi.", show_alert=True)
            return
        await query.answer()
        d["slide_style"] = style
        d["step"] = "confirm"
        text, markup = doc_summary(uid, d)
        await safe_edit(query, text, markup)
    elif action == "free" and d.get("step") == "confirm":
        w = get_wallet(uid)
        if not (is_admin(uid) or (w["free_docs"] > 0 and d["units"] <= FREE_MAX_UNITS)):
            await query.answer("Bepul imkoniyat yo'q.", show_alert=True)
            return
        if uid in ACTIVE_JOBS:
            await query.answer("Avvalgi ishingiz tayyorlanmoqda.", show_alert=True)
            return
        await query.answer()
        context.user_data.pop("doc", None)
        await safe_edit(query, "✅ Qabul qilindi. Ish tayyorlanmoqda...")
        spawn(run_job(context.bot, query.message.chat_id, uid, query.from_user.full_name,
                      d["kind"], d["topic"], d["units"], d["lang"], True,
                      slide_style=d.get("slide_style", "blue"), req=d.get("req", "")))
    elif action == "pay" and d.get("step") == "confirm":
        if not ADMIN_ID:
            await query.answer(f"To'lov qabul qilish sozlanmagan. Admin: {ADMIN_CONTACT}", show_alert=True)
            return
        await query.answer()
        amount = d["units"] * PRICE_PER_UNIT
        order_id = create_order(uid, query.from_user.full_name, d["kind"], d["topic"],
                                d["units"], d["lang"], amount, d.get("slide_style", "blue"), d.get("req", ""))
        context.user_data["doc"] = {"step": "receipt", "order_id": order_id}
        await safe_edit(query, payment_text(amount, order_id))
    else:
        await query.answer()


async def submit_receipt(update: Update, context: ContextTypes.DEFAULT_TYPE, file_id, is_photo):
    d = context.user_data.get("doc") or {}
    order = get_order(d.get("order_id", 0))
    user = update.effective_user
    if not order or order["user_id"] != user.id or order["status"] != "awaiting_receipt":
        context.user_data.pop("doc", None)
        await update.message.reply_text("Bu buyurtma topilmadi yoki allaqachon yuborilgan.")
        return
    caption = (f"🧾 Yangi to'lov #{order['order_id']}\n"
               f"👤 {user.full_name} (ID {user.id}) @{user.username or '-'}\n"
               f"{KIND_INFO[order['kind']]['label']}: {order['topic']}\n"
               f"📄 {order['units']} {KIND_INFO[order['kind']]['unit']} · 💰 {fmt_money(order['amount'])}")
    markup = InlineKeyboardMarkup([[_btn("✅ Tasdiqlash", f"ord:ok:{order['order_id']}"),
                                    _btn("❌ Rad etish", f"ord:no:{order['order_id']}")]])
    try:
        if is_photo:
            await context.bot.send_photo(ADMIN_ID, file_id, caption=caption, reply_markup=markup)
        else:
            await context.bot.send_document(ADMIN_ID, file_id, caption=caption, reply_markup=markup)
    except Exception as exc:
        log.warning("Chek adminga yuborilmadi: %s", exc)
        await update.message.reply_text(
            f"⚠️ Chekni adminga yetkazib bo'lmadi. Iltimos, {ADMIN_CONTACT} ga yozib, "
            f"buyurtma raqamini ({order['order_id']}) va chekni yuboring.")
        return
    set_order(order["order_id"], status="pending", receipt_file=file_id)
    context.user_data.pop("doc", None)
    await update.message.reply_text(
        "✅ Chek adminga yuborildi. Tasdiqlangach ishingiz avtomatik tayyorlanadi va shu yerga yuboriladi.")


async def _mark_admin_message(query, note):
    try:
        await query.edit_message_caption(caption=(query.message.caption or "") + "\n\n" + note)
    except Exception:
        try:
            await query.edit_message_text((query.message.text or "") + "\n\n" + note)
        except Exception:
            pass


async def order_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    parts = query.data.split(":")
    action = parts[1]
    order_id = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 0
    uid = query.from_user.id
    order = get_order(order_id)
    if not order:
        await query.answer("Buyurtma topilmadi.", show_alert=True)
        return

    if action in ("rc", "cx"):  # foydalanuvchi amallari
        if order["user_id"] != uid:
            await query.answer("Bu buyurtma sizniki emas.", show_alert=True)
            return
        if order["status"] != "awaiting_receipt":
            await query.answer("Bu buyurtma bo'yicha amal mumkin emas.", show_alert=True)
            return
        await query.answer()
        if action == "cx":
            set_order(order_id, status="cancelled")
            await safe_edit(query, f"🗑 Buyurtma #{order_id} bekor qilindi.")
        else:
            context.user_data.pop("mk", None)
            context.user_data["doc"] = {"step": "receipt", "order_id": order_id}
            await query.message.reply_text(payment_text(order["amount"], order_id), parse_mode=ParseMode.HTML)
        return

    if not is_admin(uid):
        await query.answer("Bu amal faqat administrator uchun.", show_alert=True)
        return
    if action == "ok" and order["status"] == "pending":
        set_order(order_id, status="paid")
        await query.answer("✅ Tasdiqlandi")
        await _mark_admin_message(query, "✅ Tasdiqlandi")
        await context.bot.send_message(order["user_id"], "✅ To'lovingiz tasdiqlandi! Ishingiz tayyorlanmoqda...")
        spawn(run_job(context.bot, order["user_id"], order["user_id"], order["full_name"], order["kind"],
                      order["topic"], order["units"], order["lang"], False, order_id,
                      order.get("slide_style") or "blue", order.get("extra") or ""))
    elif action == "retry" and order["status"] == "paid":
        await query.answer("🔄 Qayta urinilmoqda")
        spawn(run_job(context.bot, order["user_id"], order["user_id"], order["full_name"], order["kind"],
                      order["topic"], order["units"], order["lang"], False, order_id,
                      order.get("slide_style") or "blue", order.get("extra") or ""))
    elif action == "no" and order["status"] == "pending":
        set_order(order_id, status="rejected")
        await query.answer("❌ Rad etildi")
        await _mark_admin_message(query, "❌ Rad etildi")
        await context.bot.send_message(
            order["user_id"],
            f"❌ To'lovingiz tasdiqlanmadi (buyurtma #{order_id}). Xato bo'lsa, {ADMIN_CONTACT} bilan bog'laning.")
    else:
        await query.answer("Bu buyurtma allaqachon ko'rib chiqilgan.", show_alert=True)


async def pay_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    w = get_wallet(uid)
    with db() as con:
        waiting = con.execute(
            "SELECT * FROM orders WHERE user_id=? AND status='awaiting_receipt' ORDER BY order_id DESC LIMIT 5",
            (uid,)).fetchall()
        confirmed = con.execute("SELECT COUNT(*) FROM referrals WHERE referrer_id=? AND confirmed=1",
                                (uid,)).fetchone()[0]
    text = (f"💳 <b>To'lov bo'limi</b>\n\n"
            f"💰 Narx: 1 bet yoki 1 slayd — <b>{fmt_money(PRICE_PER_UNIT)}</b>\n"
            f"🎁 Bepul ishlaringiz: {w['free_docs']} ta ({FREE_MAX_UNITS} bet/slaydgacha)\n"
            f"👥 Takliflar: {confirmed} ta ({REFERRALS_PER_REWARD} ta = 1 bepul ish)\n\n"
            f"💳 Karta: <code>{CARD_NUMBER}</code>\n👤 {html.escape(CARD_HOLDER)}\n\n"
            f"To'lov ish buyurtma qilganingizda so'raladi: avval 📄/📚/🖼 bo'limlardan birini tanlang.\n"
            f"Savollar uchun: {ADMIN_CONTACT}")
    kb = []
    for o in waiting:
        label = f"{KIND_INFO[o['kind']]['label']} {o['units']} {KIND_INFO[o['kind']]['unit']}"
        text += f"\n\n⏳ Chek kutilmoqda: #{o['order_id']} — {label} ({fmt_money(o['amount'])})"
        kb.append([_btn(f"🧾 Chek yuborish #{o['order_id']}", f"ord:rc:{o['order_id']}"),
                   _btn("🗑 Bekor", f"ord:cx:{o['order_id']}")])
    await update.effective_message.reply_text(
        text, parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(kb) if kb else None)


# ====================== MAJBURIY OBUNA ======================
async def missing_chats(bot, user_id):
    missing = []
    for chat in REQUIRED_CHATS:
        try:
            m = await bot.get_chat_member(chat, user_id)
            ok = m.status in ("member", "administrator", "creator") or (
                m.status == "restricted" and getattr(m, "is_member", False))
        except Exception as exc:
            log.warning("A'zolik tekshirilmadi (%s): %s — botni shu chatga admin qiling", chat, exc)
            ok = True  # bot admin emas yoki chat topilmadi — foydalanuvchini bloklamaymiz
        if not ok:
            missing.append(chat)
    return missing


def sub_markup(missing):
    rows = [[InlineKeyboardButton(f"📢 {c}", url=f"https://t.me/{c.lstrip('@')}")]
            for c in missing if c.startswith("@")]
    rows.append([InlineKeyboardButton("✅ Tekshirish", callback_data="sub:check")])
    return InlineKeyboardMarkup(rows)


async def subscription_gate(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not REQUIRED_CHATS:
        return
    user, chat = update.effective_user, update.effective_chat
    if (not user or user.is_bot or update.poll_answer
            or (chat and chat.type != "private") or is_admin(user.id)):
        return
    query = update.callback_query
    text_in = (update.message.text or "") if update.message else ""
    if text_in.startswith("/start"):
        record_referral(user.id, text_in.split()[1:])  # a'zo bo'lmasa ham eslab qolamiz
    missing = await missing_chats(context.bot, user.id)
    if query and query.data == "sub:check":
        if missing:
            await query.answer("Hali hammasiga a'zo bo'lmagansiz.", show_alert=True)
        else:
            await query.answer("✅ Rahmat!")
            await query.message.reply_text("✅ A'zolik tasdiqlandi. Botdan foydalanish uchun /start ni bosing.")
        raise ApplicationHandlerStop
    if missing:
        if query:
            await query.answer("Avval guruhga a'zo bo'ling.", show_alert=True)
        if update.effective_message:
            await update.effective_message.reply_text(
                "❗ Botdan foydalanish uchun quyidagi guruhga a'zo bo'ling, so'ng «✅ Tekshirish» ni bosing:",
                reply_markup=sub_markup(missing))
        raise ApplicationHandlerStop
    await confirm_referral(context.bot, user.id)



async def appcode_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    import secrets
    user = update.effective_user
    if not user:
        return

    save_user(user)
    code = f"{secrets.randbelow(1000000):06d}"
    expires = (datetime.utcnow() + timedelta(minutes=10)).isoformat()

    with db() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS app_login_codes (
            user_id INTEGER PRIMARY KEY,
            code TEXT NOT NULL,
            expires_at TEXT NOT NULL
        )""")
        con.execute("""INSERT INTO app_login_codes(user_id, code, expires_at)
            VALUES (?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
            code=excluded.code, expires_at=excluded.expires_at""",
            (user.id, code, expires))

    await update.effective_message.reply_text(
        f"Telegram ID: {user.id}\nAndroid ilovaga kirish kodingiz: {code}\n"
        "⏳ Kod 10 daqiqa amal qiladi. Uni hech kimga bermang."
    )

def main():
    if not BOT_TOKEN or BOT_TOKEN == "TOKENNI_BU_YERGA_QOYING":
        raise SystemExit(
            "BOT_TOKEN kiritilmagan. Fayl boshidagi BOT_TOKEN qiymatiga BotFather tokenini yozing."
        )
    init_db()
    ensure_extra_column()
    app = (Application.builder().token(BOT_TOKEN)
           .post_init(post_init).post_shutdown(post_shutdown).build())
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("appcode", appcode_cmd))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CommandHandler("play", play))
    app.add_handler(CommandHandler("mytests", mytests))
    app.add_handler(CommandHandler("newquiz", newquiz_cmd))
    app.add_handler(CommandHandler("daily", daily))
    app.add_handler(CommandHandler("top", top_cmd))
    app.add_handler(CommandHandler("stats", stats))
    app.add_handler(CommandHandler("cancel", cancel))
    app.add_handler(CommandHandler("stop", cancel))
    app.add_handler(CommandHandler("timer", set_timer_command))
    app.add_handler(CommandHandler("dates", dates_cmd))
    app.add_handler(CommandHandler("sanalar", dates_cmd))
    app.add_handler(CommandHandler("quiet", quiet_cmd))
    app.add_handler(CommandHandler("murojaat", contact))
    app.add_handler(CallbackQueryHandler(timer_callback, pattern=r"^timer:"))
    app.add_handler(CallbackQueryHandler(answer_callback, pattern=r"^ans:"))
    app.add_handler(CallbackQueryHandler(qz_callback, pattern=r"^qz:"))
    app.add_handler(CallbackQueryHandler(mk_callback, pattern=r"^mk:"))
    app.add_handler(CallbackQueryHandler(dates_callback, pattern=r"^dt:"))
    app.add_handler(CallbackQueryHandler(doc_callback, pattern=r"^dc:"))
    app.add_handler(CallbackQueryHandler(order_callback, pattern=r"^ord:"))
    app.add_handler(CommandHandler("ref", ref_cmd))
    app.add_handler(CommandHandler("addtest", addtest_cmd))
    app.add_handler(CommandHandler("adddoc", adddoc_cmd))
    app.add_handler(PollAnswerHandler(poll_answer_handler))
    private = filters.ChatType.PRIVATE
    app.add_handler(MessageHandler(filters.Document.ALL & private, handle_document))
    app.add_handler(MessageHandler(filters.PHOTO & private, handle_photo))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND & private, handle_text))
    app.add_handler(TypeHandler(Update, subscription_gate), group=-1)
    import android_bridge
    android_bridge.install(sys.modules[__name__], app)
    tolov.add_handlers(app)
    app.add_error_handler(error_handler)
    print("🤖 AVTO QUIZ ISHGA TUSHDI! [v6: eski tizim + 6 dizayn + infografika + quiz + slayt/referat + obuna]")
    print("Botni to'xtatish uchun CTRL+C bosing.")
    app.run_polling(drop_pending_updates=True)


import tolov
from telegram.ext import ApplicationHandlerStop
tolov.install(sys.modules[__name__])


if __name__ == "__main__":
    main()
