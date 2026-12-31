"""Narxlar, paketlar, test to'lovi, referal bonusi, promo kod va admin panel.
B = asosiy bot moduli; install(B) eski funksiyalarni yangilari bilan almashtiradi."""
import asyncio, json, re
from datetime import datetime

B = None
# kalit: (boshlang'ich qiymat, admin paneldagi nomi)
CFG = {"price_unit": (1500, "1 bet/slayd narxi"), "pack_price": (50000, "Paket narxi"),
       "pack_docs": (3, "Paketdagi ishlar soni"), "pack_tests": (2, "Paketdagi test fayllari"),
       "test_price": (200, "1 ta test narxi"), "test_limit": (100, "Bepul fayldagi savol chegarasi"),
       "free_docs": (1, "Yangi userga bepul ish"), "free_tests": (1, "Yangi userga bepul test fayl"),
       "free_units": (10, "Bepul ish hajmi (bet)"), "refs": (3, "1 bepul ish uchun do'stlar"),
       "bonus": (5000, "Referal bonusi (so'm)")}
GLOBALS = {"price_unit": "PRICE_PER_UNIT", "free_docs": "START_FREE_DOCS", "free_tests": "START_FREE_TESTS",
           "free_units": "FREE_MAX_UNITS", "refs": "REFERRALS_PER_REWARD"}
HELP_GROUP = "https://t.me/test_tuzish_uchun"
PROMO_BTN, ADMIN_BTN = "🎟 Promo kod", "⚙️ Admin panel"

def cfg(key):
    with B.db() as con:
        row = con.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return int(row[0]) if row else CFG[key][0]

def load():
    for key, name in GLOBALS.items():
        setattr(B, name, cfg(key))

def init():
    with B.db() as con:
        con.execute("CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value INTEGER)")
        con.execute("CREATE TABLE IF NOT EXISTS credits(user_id INTEGER, kind TEXT, left INTEGER, PRIMARY KEY(user_id,kind))")
        con.execute("CREATE TABLE IF NOT EXISTS promo(code TEXT PRIMARY KEY, kind TEXT)")
        con.execute("CREATE TABLE IF NOT EXISTS promo_used(code TEXT, user_id INTEGER, PRIMARY KEY(code,user_id))")
        con.execute("CREATE TABLE IF NOT EXISTS pending_tests(order_id INTEGER PRIMARY KEY, title TEXT, name TEXT, questions TEXT)")
        con.execute("CREATE TABLE IF NOT EXISTS bonuses(order_id INTEGER PRIMARY KEY, referrer_id INTEGER, amount INTEGER, paid INTEGER DEFAULT 0)")
        B._ensure_column(con, "orders", "plan", "TEXT DEFAULT 'unit'")
    load()

def credit(uid, kind, add=0):
    with B.db() as con:
        con.execute("INSERT OR IGNORE INTO credits VALUES(?,?,0)", (uid, kind))
        con.execute("UPDATE credits SET left=MAX(0,left+?) WHERE user_id=? AND kind=?", (add, uid, kind))
        return con.execute("SELECT left FROM credits WHERE user_id=? AND kind=?", (uid, kind)).fetchone()[0]

def markup(rows):
    return B.InlineKeyboardMarkup(rows)

async def say(update, text, rows=None):
    await update.effective_message.reply_text(text, parse_mode=B.ParseMode.HTML,
                                              reply_markup=markup(rows) if rows else None,
                                              disable_web_page_preview=True)

def label(kind):
    return "Test fayli" if kind == "test" else B.KIND_INFO[kind]["label"]

def new_order(user, kind, topic, units, lang, amount, plan, style="blue", extra=""):
    oid = B.create_order(user.id, user.full_name, kind, topic, units, lang, amount, style, extra)
    with B.db() as con:
        con.execute("UPDATE orders SET plan=? WHERE order_id=?", (plan, oid))
    return oid

# ---------- ishlar uchun to'lov ----------
def doc_summary(uid, d):
    info, kind, units = B.KIND_INFO[d["kind"]], d["kind"], d["units"]
    w, packs, amount = B.get_wallet(uid), credit(uid, kind), units * cfg("price_unit")
    text = (f"{info['icon']} <b>{info['label']}</b>\n\n📝 Mavzu: {B.html.escape(d['topic'])}\n"
            f"📄 Hajmi: {units} {info['unit']}\n🌐 Til: {B.LANGS[d['lang']][0]}\n"
            f"🎨 Dizayn: {B.STYLES.get(d.get('slide_style'), B.STYLES['blue'])[0]}\n\n")
    kb = []
    if B.is_admin(uid) or (w["free_docs"] > 0 and units <= cfg("free_units")):
        text += "🎁 Bu ish <b>bepul</b> tayyorlanadi!"
        kb.append([B._btn("🎁 Bepul tayyorlash", "dc:free")])
    elif packs > 0:
        text += f"📦 Paketingizda {packs} ta ish bor."
        kb.append([B._btn("📦 Paketdan tayyorlash", "dc:use")])
    else:
        text += (f"💰 Shu ish: <b>{B.fmt_money(amount)}</b> ({B.fmt_money(cfg('price_unit'))} × {units})\n"
                 f"📦 Paket: {cfg('pack_docs')} ta {info['label']} — <b>{B.fmt_money(cfg('pack_price'))}</b>")
        kb.append([B._btn(f"💳 Shu ishga to'lash ({B.fmt_money(amount)})", "dc:pay")])
        kb.append([B._btn(f"📦 {cfg('pack_docs')} ta — {B.fmt_money(cfg('pack_price'))}", "dc:paypack")])
    kb.append([B._btn("❌ Bekor qilish", "dc:cancel")])
    return text, markup(kb)

async def doc_callback(update, context):
    q = update.callback_query
    action = q.data.split(":")[1]
    d, user = context.user_data.get("doc") or {}, q.from_user
    if action not in ("pay", "paypack", "use") or d.get("step") != "confirm":
        return await B.orig_doc_callback(update, context)
    if action == "use":
        if credit(user.id, d["kind"]) < 1 or user.id in B.ACTIVE_JOBS:
            return await q.answer("Hozircha paketdan foydalanib bo'lmaydi.", show_alert=True)
        await q.answer()
        context.user_data.pop("doc", None)
        await B.safe_edit(q, "✅ Qabul qilindi. Ish tayyorlanmoqda...")
        B.spawn(B.run_job(context.bot, q.message.chat_id, user.id, user.full_name, d["kind"], d["topic"],
                          d["units"], d["lang"], "pack", slide_style=d.get("slide_style", "blue"), req=d.get("req", "")))
        return
    if not B.ADMIN_ID:
        return await q.answer(f"Admin: {B.ADMIN_CONTACT}", show_alert=True)
    await q.answer()
    plan = "pack" if action == "paypack" else "unit"
    amount = cfg("pack_price") if plan == "pack" else d["units"] * cfg("price_unit")
    oid = new_order(user, d["kind"], d["topic"], d["units"], d["lang"], amount, plan,
                    d.get("slide_style", "blue"), d.get("req", ""))
    context.user_data["doc"] = {"step": "receipt", "order_id": oid}
    await B.safe_edit(q, B.payment_text(amount, oid))

async def run_job(bot, chat_id, user_id, full_name, kind, topic, units, lang, use_free, order_id=None,
                  slide_style="blue", req=""):
    pack = use_free == "pack"
    ok = await B.orig_run_job(bot, chat_id, user_id, full_name, kind, topic, units, lang,
                              False if pack else use_free, order_id, slide_style, req)
    if ok and pack:
        credit(user_id, kind, -1)
    return ok

# ---------- test fayllari ----------
async def test_quota_ok(update):
    return True  # tekshiruv savollar soni ma'lum bo'lgach qilinadi

async def test_needs_payment(update, context, status, title, name, questions):
    user, n = update.effective_user, len(questions)
    if B.is_admin(user.id):
        return False
    if n <= cfg("test_limit") and B.get_wallet(user.id)["free_tests"] > 0:
        B.wallet_add(user.id, "free_tests", -1)
        return False
    if credit(user.id, "test") > 0:
        credit(user.id, "test", -1)
        return False
    unit_sum = n * cfg("test_price")
    ids = []
    for plan, amount in (("unit", unit_sum), ("pack", cfg("pack_price"))):
        oid = new_order(user, "test", title[:100], n, "uz", amount, plan)
        with B.db() as con:
            con.execute("INSERT INTO pending_tests VALUES(?,?,?,?)",
                        (oid, title, name, json.dumps(questions, ensure_ascii=False)))
        ids.append(oid)
    await status.edit_text(
        f"❓ Faylda {n} ta savol topildi. Bepul imkoniyat {cfg('test_limit')} tagacha savolli faylga beriladi.\n\n"
        f"Tanlang yoki admin bilan bog'laning: {B.ADMIN_CONTACT}",
        reply_markup=markup([[B._btn(f"💳 Shu fayl: {B.fmt_money(unit_sum)}", f"ord:rc:{ids[0]}")],
                             [B._btn(f"📦 {cfg('pack_tests')} ta fayl (cheksiz savol): {B.fmt_money(cfg('pack_price'))}",
                                     f"ord:rc:{ids[1]}")]]))
    return True

def consume_test_quota(uid):
    pass  # hisob test_needs_payment ichida

def quota_note(uid):
    if B.is_admin(uid):
        return ""
    return f"\n🎁 Bepul: {B.get_wallet(uid)['free_tests']} ta, paketda: {credit(uid, 'test')} ta"

# ---------- tasdiqlash va referal bonusi ----------
async def pay_bonus(bot, order):
    if order["amount"] < cfg("pack_price"):
        return
    with B.db() as con:
        ref = con.execute("SELECT referrer_id FROM referrals WHERE invited_id=? AND confirmed=1",
                          (order["user_id"],)).fetchone()
        if not ref:
            return
        ref = ref[0]
        cur = con.execute("INSERT OR IGNORE INTO bonuses(order_id,referrer_id,amount) VALUES(?,?,?)",
                          (order["order_id"], ref, cfg("bonus")))
        if not cur.rowcount:
            return
    try:
        await bot.send_message(ref, f"🎉 Siz chaqirgan odam xarid qildi! Sizga {B.fmt_money(cfg('bonus'))} bonus. "
                                    f"Admin o'tkazib beradi: {B.ADMIN_CONTACT}")
        await bot.send_message(B.ADMIN_ID, f"💸 Referal bonusi: ID {ref} ga {B.fmt_money(cfg('bonus'))} o'tkazing.",
                               reply_markup=markup([[B._btn("✅ O'tkazdim", f"adm:paid:{order['order_id']}")]]))
    except Exception as exc:
        B.log.warning("Bonus xabari yuborilmadi: %s", exc)

async def order_callback(update, context):
    q = update.callback_query
    parts = q.data.split(":")
    order = B.get_order(int(parts[2])) if parts[2].isdigit() else None
    action = parts[1]
    if not order or not B.is_admin(q.from_user.id) or action not in ("ok", "retry") \
            or order["status"] != ("pending" if action == "ok" else "paid"):
        return await B.orig_order_callback(update, context)
    B.set_order(order["order_id"], status="paid")
    await q.answer("✅")
    uid, kind, plan = order["user_id"], order["kind"], order.get("plan") or "unit"
    if action == "ok":
        await B._mark_admin_message(q, "✅ Tasdiqlandi")
        if plan == "pack":
            credit(uid, kind, cfg("pack_tests" if kind == "test" else "pack_docs"))
        await pay_bonus(context.bot, order)
        await context.bot.send_message(uid, "✅ To'lovingiz tasdiqlandi!")
    if kind != "test":
        B.spawn(B.run_job(context.bot, uid, uid, order["full_name"], kind, order["topic"], order["units"],
                          order["lang"], "pack" if plan == "pack" else False, order["order_id"],
                          order.get("slide_style") or "blue", order.get("extra") or ""))
        return
    with B.db() as con:
        row = con.execute("SELECT * FROM pending_tests WHERE order_id=?", (order["order_id"],)).fetchone()
    if not row:
        return
    test_id = B.save_test(uid, row["title"], row["name"], json.loads(row["questions"]))
    if plan == "pack":
        credit(uid, "test", -1)
    B.set_order(order["order_id"], status="done")
    await context.bot.send_message(uid, f"✅ Test tayyor! Boshlash: /play {test_id}",
                                   reply_markup=B.created_markup(test_id))

# ---------- foydalanuvchi bo'limlari ----------
async def pay_cmd(update, context):
    uid = update.effective_user.id
    with B.db() as con:
        waiting = con.execute("SELECT * FROM orders WHERE user_id=? AND status='awaiting_receipt' "
                              "ORDER BY order_id DESC LIMIT 5", (uid,)).fetchall()
        mine = con.execute("SELECT kind,left FROM credits WHERE user_id=? AND left>0", (uid,)).fetchall()
    text = (f"💳 <b>To'lov bo'limi</b>\n\n📄 1 bet yoki slayd: <b>{B.fmt_money(cfg('price_unit'))}</b>\n"
            f"📦 Har bir ish turidan {cfg('pack_docs')} tasi: <b>{B.fmt_money(cfg('pack_price'))}</b>\n"
            f"❓ Test: {cfg('pack_tests')} ta fayl — {B.fmt_money(cfg('pack_price'))} yoki 1 savol — "
            f"{B.fmt_money(cfg('test_price'))}\n\n🎁 Bepul ishlar: {B.get_wallet(uid)['free_docs']} ta\n"
            + "".join(f"📦 {label(r['kind'])}: {r['left']} ta qoldi\n" for r in mine)
            + f"\nTo'lov buyurtma vaqtida so'raladi. Savollar: {B.ADMIN_CONTACT}")
    kb = [[B._btn(f"🧾 Chek #{o['order_id']} ({B.fmt_money(o['amount'])})", f"ord:rc:{o['order_id']}"),
           B._btn("🗑 Bekor", f"ord:cx:{o['order_id']}")] for o in waiting]
    await say(update, text, kb)

async def ref_cmd(update, context):
    uid = update.effective_user.id
    name = (await context.bot.get_me()).username
    with B.db() as con:
        n = con.execute("SELECT COUNT(*) FROM referrals WHERE referrer_id=? AND confirmed=1", (uid,)).fetchone()[0]
        total = con.execute("SELECT COALESCE(SUM(amount),0) FROM bonuses WHERE referrer_id=?", (uid,)).fetchone()[0]
    await say(update, f"👥 <b>Do'st taklif qilish</b>\n\nHar {cfg('refs')} ta do'st — 1 ta bepul ish.\n"
                      f"Siz chaqirgan odam {B.fmt_money(cfg('pack_price'))} lik xarid qilsa, sizga "
                      f"<b>{B.fmt_money(cfg('bonus'))}</b> bonus o'tkaziladi.\n\n"
                      f"🔗 https://t.me/{name}?start=ref_{uid}\n\n✅ Qo'shilganlar: {n} ta\n💰 Bonuslar: {B.fmt_money(total)}")

async def contact(update, context):
    await say(update, f"📩 Murojaat uchun admin: https://t.me/{B.ADMIN_CONTACT.lstrip('@')}")

def redeem(uid, code):
    with B.db() as con:
        row = con.execute("SELECT kind FROM promo WHERE code=?", (code.strip().lower(),)).fetchone()
        if not row:
            return "❌ Bunday promo kod yo'q."
        cur = con.execute("INSERT OR IGNORE INTO promo_used VALUES(?,?)", (code.strip().lower(), uid))
        if not cur.rowcount:
            return "Bu koddan allaqachon foydalangansiz."
    kind = row[0]
    if kind == "any":
        B.wallet_add(uid, "free_docs", 1)
        return "🎉 Sizga 1 ta bepul ish berildi!"
    if kind == "test":
        B.wallet_add(uid, "free_tests", 1)
    else:
        credit(uid, kind, 1)
    return f"🎉 Sizga 1 ta bepul imkoniyat berildi: {label(kind)}"

async def promo_start(update, context):
    context.user_data["promo"] = True
    await say(update, "🎟 Promo kodni yozing:")

async def handle_text(update, context):
    msg = update.message.text.strip()
    if context.user_data.pop("promo", False) and msg not in B._menu_actions():
        B.save_user(update.effective_user)
        return await say(update, redeem(update.effective_user.id, msg))
    if msg == ADMIN_BTN:
        return await admin_cmd(update, context)
    return await B.orig_handle_text(update, context)

# ---------- admin panel ----------
PANEL = [("💰 Narx va sonlar", "adm:prices"), ("📢 Reklama yuborish", "adm:ads"),
         ("🎟 Promo kod yaratish", "adm:promo"), ("🗑 Promo kodlar", "adm:list"), ("📊 Statistika", "adm:stats")]

async def admin_cmd(update, context):
    if not B.is_admin(update.effective_user.id):
        return
    context.user_data.pop("adm", None)
    await say(update, "⚙️ <b>Admin panel</b>", [[B._btn(t, d)] for t, d in PANEL])

async def admin_callback(update, context):
    q = update.callback_query
    if not B.is_admin(q.from_user.id):
        return await q.answer("Faqat admin uchun.", show_alert=True)
    await q.answer()
    _, action, *arg = q.data.split(":")
    if action == "prices":
        await q.message.reply_text("O'zgartiriladiganini tanlang:", reply_markup=markup(
            [[B._btn(f"{name}: {cfg(k)}", f"adm:set:{k}")] for k, (_, name) in CFG.items()]))
    elif action == "set" and arg[0] in CFG:
        context.user_data["adm"] = ("set", arg[0])
        await q.message.reply_text(f"{CFG[arg[0]][1]}: yangi sonni yozing (bekor: /admin)")
    elif action == "ads":
        context.user_data["adm"] = ("ads",)
        await q.message.reply_text("Reklama xabarini yuboring (matn, rasm yoki video). Bekor: /admin")
    elif action == "send" and context.user_data.get("ad"):
        B.spawn(broadcast(context.bot, *context.user_data.pop("ad")))
        await q.message.reply_text("📤 Yuborilmoqda...")
    elif action == "promo":
        context.user_data["adm"] = ("code",)
        await q.message.reply_text("Kod so'zini yozing (masalan: yangiyil2027):")
    elif action == "kind" and context.user_data.get("code"):
        code = context.user_data.pop("code")
        with B.db() as con:
            con.execute("DELETE FROM promo_used WHERE code=?", (code,))
            con.execute("INSERT OR REPLACE INTO promo VALUES(?,?)", (code, arg[0]))
        await q.message.reply_text(f"✅ Kod tayyor: {code}. Har bir foydalanuvchi 1 marta ishlata oladi.")
    elif action == "list":
        with B.db() as con:
            rows = con.execute("SELECT p.code, COUNT(u.user_id) n FROM promo p LEFT JOIN promo_used u "
                               "ON u.code=p.code GROUP BY p.code").fetchall()
        await q.message.reply_text("O'chirish uchun bosing:" if rows else "Promo kod yo'q.", reply_markup=markup(
            [[B._btn(f"🗑 {r['code']} ({r['n']} marta)", f"adm:del:{r['code']}")] for r in rows]))
    elif action == "del":
        with B.db() as con:
            con.execute("DELETE FROM promo WHERE code=?", (arg[0],))
        await q.message.reply_text("🗑 O'chirildi.")
    elif action == "paid":
        with B.db() as con:
            con.execute("UPDATE bonuses SET paid=1 WHERE order_id=?", (int(arg[0]),))
        await B._mark_admin_message(q, "✅ O'tkazildi")
    elif action == "stats":
        with B.db() as con:
            users = con.execute("SELECT COUNT(*) FROM users").fetchone()[0]
            money = con.execute("SELECT COALESCE(SUM(amount),0) FROM orders WHERE status IN ('paid','done')").fetchone()[0]
            debt = con.execute("SELECT COALESCE(SUM(amount),0) FROM bonuses WHERE paid=0").fetchone()[0]
        await q.message.reply_text(f"👥 Foydalanuvchilar: {users}\n💰 Tushum: {B.fmt_money(money)}\n"
                                   f"💸 To'lanmagan bonus: {B.fmt_money(debt)}")

async def admin_input(update, context):
    """group=-2: admin javob kutilayotgan bo'lsa, xabarni shu yerda ushlaydi."""
    state = context.user_data.get("adm")
    msg = update.effective_message
    text = (msg.text or "").strip()
    if not state or not B.is_admin(update.effective_user.id):
        return
    if text.startswith("/") or text in B._menu_actions() or text == ADMIN_BTN:
        context.user_data.pop("adm", None)
        return
    context.user_data.pop("adm", None)
    if state[0] == "set":
        value = text.replace(" ", "")
        if value.isdigit() and int(value) <= 10_000_000 and (int(value) > 0 or state[1].startswith("free")):
            with B.db() as con:
                con.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", (state[1], int(value)))
            load()
            await msg.reply_text(f"✅ {CFG[state[1]][1]}: {value}")
        else:
            await msg.reply_text("❌ Musbat butun son yozing. Qaytadan /admin")
    elif state[0] == "ads":
        context.user_data["ad"] = (msg.chat_id, msg.message_id)
        await msg.reply_text("Shu xabar hammaga yuborilsinmi?",
                             reply_markup=markup([[B._btn("✅ Ha, yuborish", "adm:send")]]))
    elif state[0] == "code":
        code = text.lower()
        if not re.fullmatch(r"[\w\-]{3,30}", code):
            await msg.reply_text("❌ Kod 3-30 ta harf/raqam bo'lsin. Qaytadan /admin")
        else:
            context.user_data["code"] = code
            kinds = [("any", "Istalgan ish"), ("test", "Test fayli")] + [(k, v["label"]) for k, v in B.KIND_INFO.items() if k != "test"]
            await msg.reply_text("Qaysi xizmatga bepul?", reply_markup=markup(
                [[B._btn(t, f"adm:kind:{k}") for k, t in kinds[i:i + 2]] for i in range(0, len(kinds), 2)]))
    raise B.ApplicationHandlerStop

async def broadcast(bot, chat_id, message_id):
    with B.db() as con:
        ids = [r[0] for r in con.execute("SELECT user_id FROM users").fetchall()]
    sent = 0
    for uid in ids:
        for _ in range(2):
            try:
                await bot.copy_message(uid, chat_id, message_id)
                sent += 1
                break
            except Exception as exc:  # flood cheklovi bo'lsa kutib qayta uriniladi
                wait = getattr(exc, "retry_after", 0)
                if not wait:
                    break
                await asyncio.sleep(wait.total_seconds() if hasattr(wait, "total_seconds") else float(wait))
        await asyncio.sleep(0.05)
    await bot.send_message(chat_id, f"📢 Yuborildi: {sent}/{len(ids)}")

# ---------- ulash ----------
def install(bot_module):
    global B
    B = bot_module
    B.KIND_INFO["test"] = {"label": "Test", "icon": "❓", "unit": "savol", "sizes": [], "file": ""}
    for name in ("doc_callback", "run_job", "order_callback", "handle_text", "init_db", "main_keyboard", "_menu_actions"):
        setattr(B, "orig_" + name, getattr(B, name))
    for fn in (doc_summary, doc_callback, run_job, test_quota_ok, consume_test_quota, quota_note,
               order_callback, pay_cmd, ref_cmd, contact, handle_text):
        setattr(B, fn.__name__, fn)

    def init_db():
        B.orig_init_db()
        init()

    def main_keyboard():
        return B.ReplyKeyboardMarkup(
            [["📝 Test tuzish", "📑 Slayt (taqdimot)"], [PROMO_BTN, "💳 To'lov"], ["ℹ️ Yordam", "📩 Murojaat"]],
            resize_keyboard=True)

    B.init_db, B.main_keyboard = init_db, main_keyboard
    B._menu_actions = lambda: {**B.orig__menu_actions(), PROMO_BTN: promo_start}
    B.HELP_TEXT = B.HELP_TEXT.split("📩")[0].replace("5 do'st", "3 do'st") + \
        f"👥 Yordam guruhi: {HELP_GROUP}\n📩 Murojaat: /murojaat"

def add_handlers(app):
    app.add_handler(B.MessageHandler(B.filters.ALL & B.filters.ChatType.PRIVATE, admin_input), group=-2)
    app.add_handler(B.CommandHandler("admin", admin_cmd))
    app.add_handler(B.CallbackQueryHandler(admin_callback, pattern=r"^adm:"))
