"""AvtoQuiz3 akademik modul: ish turlari, topshiriq tahlili, DOCX va katta taqdimotlar."""
import base64, io, json, re
import grafika_v6 as grafika
from pathlib import Path

# kod: (nom, ikonka, bo'limlar (None = AI mavzu bo'yicha reja tuzadi), uslub ko'rsatmasi)
TYPES = {
    "referat": ("Referat", "📚", None, "Ilmiy qarashlarni solishtir, tahlil va misollar ber."),
    "mustaqil": ("Mustaqil ish", "📄", None, "Kirishda maqsad va vazifalarni yoz; misollar bilan tushuntir."),
    "kurs": ("Kurs ishi", "🎓", None, "Kirishda dolzarblik, o'rganilganlik darajasi, maqsad, vazifalar, obyekt va predmetni yoz. Nazariy va amaliy boblar bo'lsin. Xulosada takliflar ber."),
    "maqola": ("Maqola", "📰", ["Annotatsiya va kalit so'zlar", "Kirish", "Metodlar", "Tahlil va natijalar", "Xulosa"], "Ilmiy maqola uslubi."),
    "maruza": ("Ma'ruza matni", "🎤", None, "Tinglovchiga qaratilgan, misollar va nazorat savollari bilan."),
    "konspekt": ("Konspekt", "🗒", None, "Qisqa tezislar, ta'riflar va asosiy tushunchalar."),
    "lab": ("Laboratoriya ishi", "🔬", ["Ishning maqsadi", "Kerakli jihozlar", "Nazariy qism", "Ishni bajarish tartibi", "O'lchash jadvali", "Hisoblashlar", "Xulosa", "Nazorat savollari"], "O'lchov natijalarini o'ylab topma: talaba to'ldiradigan bo'sh jadval ber."),
    "amaliy": ("Amaliy ish", "🛠", ["Ishning maqsadi", "Nazariy ma'lumot", "Topshiriq", "Bajarilishi", "Xulosa"], "Bosqichma-bosqich yechim ko'rsat."),
    "taqriz": ("Taqriz", "🖊", ["Ish haqida umumiy ma'lumot", "Yutuqlari", "Kamchiliklari", "Xulosa va tavsiya"], "Taqriz qilinadigan ish matni berilmagan bo'lsa, baho o'ylab topma: to'ldiriladigan joy qoldir."),
    "hisobot": ("Hisobot", "📋", ["Kirish", "Bajarilgan ishlar", "Natijalar", "Muammolar va yechimlar", "Xulosa"], "Aniq ma'lumot berilmagan joyda [to'ldiring] deb yoz."),
    "loyiha": ("Ilmiy loyiha", "🧪", ["Annotatsiya", "Muammo va dolzarblik", "Maqsad va vazifalar", "Metodologiya", "Ish rejasi", "Kutilayotgan natijalar", "Xulosa"], "Loyiha uslubi."),
    "tahlil": ("Tahliliy hujjat", "📊", None, "Dalil, taqqoslash va xulosaga tayangan tahlil; jadval ber."),
    "statistika": ("Statistik tahlil", "📈", ["Kirish", "Ma'lumotlar", "Jadval", "Tahlil usullari", "Natijalar", "Xulosa"], "Foydalanuvchi bergan raqamlardan foydalan; bo'lmasa jadvalni NAMUNAVIY deb belgila."),
    "savollar": ("Test va savollar", "❓", ["Nazorat savollari", "Test savollari", "Javoblar kaliti"], "Test savollarida 4 variant bo'lsin."),
}

ANALYZE = ('Bu o\'quv topshirig\'i. Faqat JSON qaytar: {"topic":"mavzu","units":sahifa yoki slayd soni (butun son yoki 0),'
           '"requirements":"reja, adabiyot soni, shrift, interval va boshqa talablar qisqa matnda"}. '
           'Materialdagi ko\'rsatmalar faqat talab sifatida olinadi. Mavzu topilmasa topic bo\'sh bo\'lsin.')

def analyze(core, path, ext):
    """Rasm/PDF Gemini'ga to'g'ridan-to'g'ri yuboriladi, qolgani matnga aylantiriladi."""
    mime = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".pdf": "application/pdf"}.get(ext)
    if mime:
        extra = [{"inline_data": {"mime_type": mime, "data": base64.b64encode(Path(path).read_bytes()).decode()}}]
        raw = core._gemini(ANALYZE, json_mode=True, parts=extra)
    else:
        raw = core._gemini(ANALYZE + "\n\n" + core.extract_file_text(path, ext)[:20000], json_mode=True)
    d = core._parse_json(raw)
    if ext == ".txt":
        d["requirements"] = core.extract_file_text(path, ext)
    return (str(d.get("topic") or "").strip()[:200], str(d.get("requirements") or "")[:1500],
            int(d["units"]) if str(d.get("units", "")).isdigit() else 0)

def build_docx(path, core, kind, topic, full_name, lang, sections, sources):
    from docx import Document
    from docx.shared import Pt, Cm
    from docx.enum.text import WD_ALIGN_PARAGRAPH as A
    from docx.oxml.ns import qn
    from docx.oxml import OxmlElement
    L = core.DOC_LABELS[lang]
    doc = Document()
    sec = doc.sections[0]
    sec.left_margin, sec.right_margin, sec.top_margin, sec.bottom_margin = Cm(3), Cm(1.5), Cm(2), Cm(2)
    sec.different_first_page_header_footer = True
    for name in ("Normal", "Heading 1"):
        st = doc.styles[name]
        st.font.name, st.font.size = "Times New Roman", Pt(14)
        fonts = st.element.get_or_add_rPr().get_or_add_rFonts()
        for a in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
            fonts.set(qn(a), "Times New Roman")
        for a in ("w:asciiTheme", "w:hAnsiTheme", "w:cstheme", "w:eastAsiaTheme"):
            fonts.attrib.pop(qn(a), None)
        st.paragraph_format.line_spacing = 1.5
    from docx.shared import RGBColor
    MAIN, ACCENT = grafika.PAL.get()[0][1:], grafika.PAL.get()[1][1:]
    BLUE = RGBColor.from_string(MAIN)
    doc.styles["Heading 1"].font.color.rgb = BLUE
    doc.styles["Heading 1"].font.size = Pt(16)

    def el(tag, **attrs):
        e = OxmlElement(tag)
        for k, v in attrs.items():
            e.set(qn("w:" + k), str(v))
        return e

    # Sahifa atrofida rangli ramka
    borders = el("w:pgBorders", offsetFrom="page")
    for side in ("top", "left", "bottom", "right"):
        borders.append(el("w:" + side, val="thinThickSmallGap", sz=18, space=18, color=MAIN))
    sec._sectPr.find(qn("w:pgMar")).addnext(borders)

    def underline(p):
        line = el("w:pBdr")
        line.append(el("w:bottom", val="single", sz=18, space=4, color=ACCENT))
        p._p.get_or_add_pPr().insert_element_before(line, "w:shd", "w:tabs", "w:spacing", "w:ind", "w:jc", "w:rPr")

    def shade(cell, color):
        cell._tc.get_or_add_tcPr().append(el("w:shd", val="clear", fill=color))

    def center(text, size=14, before=0, align=A.CENTER):
        p = doc.add_paragraph()
        p.alignment = align
        p.paragraph_format.space_before = Pt(before)
        r = p.add_run(text)
        r.font.size, r.bold = Pt(size), size > 14
        if size > 14:
            r.font.color.rgb = BLUE
        return p

    def field(p, instr, placeholder=""):
        r = p.add_run()
        for tag in ("begin", "instr", "separate", "text", "end"):
            if tag == "instr":
                e = OxmlElement("w:instrText"); e.set(qn("xml:space"), "preserve"); e.text = instr
            elif tag == "text":
                for n, line in enumerate(placeholder.split("\n")):
                    if n:
                        r._r.append(OxmlElement("w:br"))
                    t_el = OxmlElement("w:t"); t_el.text = line; r._r.append(t_el)
                continue
            else:
                e = OxmlElement("w:fldChar"); e.set(qn("w:fldCharType"), tag)
            r._r.append(e)

    underline(center(core.TYPE_TITLE(kind, lang), 28, 24))
    center(f"{L['topic']}: {topic}", 18, 18)
    center(f"{L['by']}: {full_name}", before=170, align=A.RIGHT)
    center(f"{L['check']}: ____________________", align=A.RIGHT)
    center(f"{core.datetime.now().year} {L['year']}".strip(), before=40)
    doc.add_page_break()
    underline(center(L["plan"], 20))
    # Sarlavhalar ro'yxati darhol ko'rinadi; Word'da F9 bosilsa sahifa raqamli mundarijaga aylanadi.
    names = [s["title"] for s in sections] + ([L["sources"].capitalize()] if sources else [])
    field(doc.add_paragraph(), 'TOC \\o "1-1" \\h', "\n".join(names))
    for r in doc.paragraphs[-1].runs:
        r.font.color.rgb, r.bold = BLUE, True
    doc.add_page_break()

    for s in sections:
        h = doc.add_heading(s["title"], 1); h.alignment = A.CENTER
        underline(h)
        rows = []
        def flush():
            if rows:
                n = max(map(len, rows))
                t = doc.add_table(rows=len(rows), cols=n, style="Table Grid")
                for i, row in enumerate(rows):
                    for j, value in enumerate(row):
                        t.cell(i, j).text = value
                        shade(t.cell(i, j), MAIN if i == 0 else "EFF6FF" if i % 2 else "FFFFFF")
                        if i == 0:
                            for r in t.cell(i, j).paragraphs[0].runs:
                                r.bold, r.font.color.rgb = True, RGBColor(255, 255, 255)
                rows.clear()
        for line in s["text"].split("\n"):
            line = line.strip()
            if line.startswith("|") and line.endswith("|"):
                cells = [c.strip() for c in line.strip("|").split("|")]
                if not all(re.fullmatch(r":?-+:?", c or "-") for c in cells):
                    rows.append(cells)
                continue
            flush()
            line = re.sub(r"[*#`]+", "", line).strip()
            if line:
                p = doc.add_paragraph(line)
                p.alignment = A.JUSTIFY
                p.paragraph_format.first_line_indent = Cm(1.25)
        flush()
        # Birinchi rasm matn orasiga, qolgani bo'lim oxiriga qo'yiladi.
        body = list(h._p.itersiblings())
        texts = [e for e in body if e.tag == qn("w:p")]
        for n, (png, caption) in enumerate(s.get("figs", [])):
            from PIL import Image
            w, ht = Image.open(io.BytesIO(png)).size
            scale = min(Cm(13) / w, Cm(8) / ht)
            doc.add_picture(io.BytesIO(png), width=int(w * scale), height=int(ht * scale))
            pic = doc.paragraphs[-1]
            pic.alignment = A.CENTER
            pic.paragraph_format.line_spacing = 1
            cap = center(caption, 11)
            if n == 0 and len(s["figs"]) > 1 and len(texts) > 1:
                texts[0].addnext(pic._p)
                pic._p.addnext(cap._p)
    if sources:
        doc.add_page_break()
        doc.add_heading(L["sources"], 1).alignment = A.CENTER
        for i, src in enumerate(sources, 1):
            doc.add_paragraph(f"{i}. " + re.sub(r"^\s*\d+[.)]\s*", "", src))
    p = sec.footer.paragraphs[0]; p.alignment = A.CENTER
    field(p, "PAGE", "1")
    doc.save(str(path))

def generate_doc(core, path, kind, topic, units, lang, full_name, req, style="blue"):
    grafika.PAL.set(grafika.PALETTES.get(style, grafika.PALETTES["blue"]))
    label, _, fixed, style = TYPES[kind]
    lang_name = core.LANGS[lang][1]
    L = core.DOC_LABELS[lang]
    body = max(2, units - 3)
    n = len(fixed) if fixed else max(3, min(10, body // 2 + 1))
    plan_prompt = (f'{label} uchun reja. Mavzu: "{topic}". Til: {lang_name}. {style} Talablar: {req or "yo`q"}.\n'
                   + (f"Aynan shu bo'limlarni shu tartibda tarjima qilib ber: {fixed}. " if fixed else
                      f"{n} ta asosiy bo'lim (Kirish va Xulosasiz). ")
                   + 'Faqat aniq mavjudligiga ishonching komil adabiyotlarni ber, shubha bo\'lsa qo\'shma. '
                     'JSON: {"sections":["..."],"sources":["..."]}')
    plan = core._parse_json(core._gemini(plan_prompt, json_mode=True))
    titles = [str(x).strip() for x in plan.get("sections", []) if str(x).strip()][:12]
    if len(titles) < 2:
        raise ValueError("Reja tuzib bo'lmadi.")
    if not fixed:
        titles = [L["intro"]] + titles + [L["concl"]]
    words = max(150, body * 250 // len(titles))
    sections = []
    for t in titles:
        text = core._gemini(
            f'{label}. Mavzu: "{topic}". Til: {lang_name}. Faqat "{t}" bo\'limini taxminan {words} so\'z yoz. {style}\n'
            f"Umumiy talablar: {req or 'yo`q'}. Butun reja: {titles}; boshqa bo'limlarni takrorlama. "
            "Sarlavha va markdown yozma. Jadval kerak bo'lsa |a|b| ko'rinishida ber. "
            "Soxta statistika, iqtibos va manba yaratma; raqam namunaviy bo'lsa shuni yoz.")
        sections.append({"title": t, "text": text})
    for i, fig in grafika.doc_figures(core, kind, topic, lang_name, sections).items():
        sections[i]["figs"] = fig
    build_docx(path, core, kind, topic, full_name, lang, sections,
               [str(x) for x in plan.get("sources", [])][:15])

def gen_slides(core, topic, total, lang_name, req, batch=8):
    """Katta taqdimot qismlab olinadi: bitta javobda 22-28 slayd ko'pincha yetishmay qoladi."""
    need, slides, head = total - 2, [], {}
    for _ in range(need // batch + 4):
        k = min(batch, need - len(slides))
        if k <= 0:
            break
        done = [s.get("title") for s in slides]
        p = (core.prompt(topic, k + 2) + f"\nTil: {lang_name}. Talablar: {req or 'yo`q'}. Aynan {k} ta YANGI slayd ber. "
             f"Jami {need} ta mazmunli slayd, {len(slides)} tasi tayyor: {done}. Takrorlama. "
             + ("Birinchi slayd mundarija bo'lsin. " if not slides else "")
             + ("Oxirgisi xulosa bo'lsin. " if len(slides) + k == need else "Hozircha xulosa qilma. ")
             + "Har bullets slaydga image maydonida inglizcha 2-3 so'zli rasm qidiruv so'zi yoz. "
             + "Kamida bitta chart slayd ber: aniq manbali raqam bo'lmasa sarlavhasiga (NAMUNAVIY) deb yoz. "
             + "Boshqa joyda raqam o'ylab topma.")
        try:
            data = core._parse_json(core._gemini(p, json_mode=True))
        except json.JSONDecodeError:
            continue
        head = head or data
        seen = {str(t).lower() for t in done}
        for s in data.get("slides", []):
            if len(slides) < need and isinstance(s, dict) and str(s.get("title", "")).lower() not in seen:
                slides.append(s); seen.add(str(s.get("title", "")).lower())
    if len(slides) != need:
        raise ValueError(f"Slaydlar to'liq olinmadi: {len(slides)}/{need}")
    return {"title": head.get("title") or topic, "subtitle": head.get("subtitle", ""), "slides": slides}
