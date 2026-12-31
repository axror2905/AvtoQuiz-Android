"""Rangli chizmalar (Pillow): har turning bir necha shakli, tanlangan rangda."""
import contextvars, io, logging, math, random
from PIL import Image, ImageDraw, ImageFont

log = logging.getLogger("AvtoQuiz")
PALETTES = {  # oq qog'ozda o'qiladigan ranglar
    "blue": ["#1F4E79", "#2E86C1", "#154360", "#2874A6"], "dark": ["#111827", "#0E7490", "#6D28D9", "#BE185D"],
    "green": ["#2E7D32", "#00796B", "#558B2F", "#795548"], "sun": ["#C2410C", "#B45309", "#BE185D", "#B91C1C"],
    "violet": ["#6D28D9", "#9333EA", "#BE185D", "#4F46E5"], "minimal": ["#222222", "#BE123C", "#4B5563", "#6B7280"]}
PAL = contextvars.ContextVar("pal", default=PALETTES["blue"])
FONTS = ["/system/fonts/Roboto-Regular.ttf", "/system/fonts/DroidSans.ttf",
         "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "DejaVuSans.ttf"]

def _canvas(h=700):
    img = Image.new("RGB", (1200, h), "white")
    return img, ImageDraw.Draw(img)

def _png(img):
    b = io.BytesIO(); img.save(b, "PNG"); return b.getvalue()

def _font(size):
    for f in FONTS:
        try:
            return ImageFont.truetype(f, size)
        except OSError:
            pass
    return ImageFont.load_default(size)

def _text(d, xy, text, width, fill="white", size=32):
    font, lines, line = _font(size), [], ""
    for word in str(text).split():
        if line and d.textlength(f"{line} {word}", font=font) > width:
            lines.append(line); line = word
        else:
            line = f"{line} {word}".strip()
    d.multiline_text(xy, "\n".join((lines + [line])[:4]), font=font, fill=fill, anchor="mm", align="center")

def _c(i):
    return PAL.get()[i % 4]

def diagram(labels, shape, center=""):
    """shape: 0 pog'ona, 1 zigzag, 2 doira, 3 kataklar, 4 ustunlar, 5 halqa."""
    labels = [str(x)[:60] for x in labels][:4]
    n = len(labels)
    img, d = _canvas()
    for i, label in enumerate(labels):
        if shape == 0:
            x, y = 30 + i * 1140 // n, 450 - i * 130
            d.rounded_rectangle((x, y, x + 1140 // n - 15, 680), 25, fill=_c(i))
            _text(d, (x + 1140 // n // 2 - 8, y + 90), label, 1140 // n - 40, size=28)
        elif shape == 1:
            x, y = (60 if i % 2 == 0 else 620), 20 + i * 170
            d.rounded_rectangle((x, y, x + 520, y + 130), 65, fill=_c(i))
            _text(d, (x + 260, y + 65), label, 430)
            if i < n - 1:
                d.line((600, y + 65, 600, y + 235), fill=_c(i), width=8)
        elif shape == 2:
            a = -math.pi / 2 + 2 * math.pi * i / n
            x, y = 600 + 400 * math.cos(a), 350 + 230 * math.sin(a)
            d.line((600, 350, x, y), fill=_c(i), width=10)
            d.ellipse((x - 170, y - 110, x + 170, y + 110), fill=_c(i))
            _text(d, (x, y), label, 260, size=28)
        else:
            x, y = 40 + (i % 2) * 580, 30 + (i // 2) * 330
            d.rectangle((x, y, x + 540, y + 300), fill=_c(i))
            d.text((x + 30, y + 20), f"0{i + 1}", font=_font(50), fill="white")
            _text(d, (x + 270, y + 175), label, 460)
    if shape == 2 and center:
        d.ellipse((470, 270, 730, 430), fill="white", outline=_c(0), width=10)
        _text(d, (600, 350), center, 220, fill=_c(0), size=28)
    return _png(img)

def chart(labels, values, shape):
    pairs = [(str(a)[:30], max(float(b), 0)) for a, b in zip(labels, values)][:4]
    total, top = sum(v for _, v in pairs), max(v for _, v in pairs)
    if total <= 0:
        raise ValueError("qiymat yo'q")
    img, d = _canvas()
    start = -90
    for i, (label, v) in enumerate(pairs):
        if shape == 0:  # ustunli
            x, h = 60 + i * 280, 480 * v / top
            d.rectangle((x, 560 - h, x + 200, 560), fill=_c(i))
            d.text((x + 100, 540 - h), f"{v:g}", font=_font(32), fill="#111827", anchor="mm")
            _text(d, (x + 100, 620), label, 260, fill="#111827", size=28)
        else:  # halqa
            d.pieslice((60, 60, 640, 640), start, start + 360 * v / total, fill=_c(i))
            start += 360 * v / total
            y = 180 + i * 110
            d.rectangle((720, y - 25, 770, y + 25), fill=_c(i))
            d.text((800, y), f"{label}: {v:g}", font=_font(30), fill="#111827", anchor="lm")
    if shape:
        d.ellipse((220, 220, 480, 480), fill="white")
    return _png(img)

def doc_figures(core, kind, topic, lang_name, sections):
    """{bo'lim: [(png, izoh)]}: har bo'limga bitta chizma, shakllar navbatlashadi."""
    out, no_bars = {}, kind in ("lab", "savollar", "taqriz", "hisobot")
    try:
        raw = core._gemini(
            f'Mavzu: "{topic}". Bo\'limlar: {[s["title"] for s in sections]}. HAR BIR bo\'limga '
            f'(section 0 dan {len(sections) - 1} gacha) bitta chizma ber. kind: "diagram"'
            + ('' if no_bars else ' yoki "bar" (values: namunaviy sonlar)')
            + f'. labels: shu bo\'limga xos 3-4 ta qisqa ibora. caption va labels tili: {lang_name}. '
              'JSON: {"items":[{"section":0,"kind":"diagram","labels":[],"values":[],"caption":""}]}', json_mode=True)
        items = core._parse_json(raw).get("items", [])
    except Exception as exc:
        log.warning("Chizma rejasi olinmadi: %s", exc)
        return out
    shape = random.randrange(4)
    for it in items:
        try:
            i, labels, cap = int(it["section"]), it["labels"], str(it.get("caption", ""))[:150]
            if not 0 <= i < len(sections) or i in out or len(labels) < 2:
                continue
            if it.get("kind") == "bar" and not no_bars and it.get("values"):
                out[i] = [(chart(labels, it["values"], shape % 2), f"{cap} (NAMUNAVIY ma'lumot, haqiqiy statistika emas)")]
            else:
                out[i] = [(diagram(labels, shape % 4, sections[i]["title"]), cap)]
            shape += 1
        except Exception as exc:
            log.warning("Chizma chizilmadi: %s", exc)
    return out

def decorate_slides(path, slides, style):
    """Matnli slaydlarning o'ng tomoniga har xil shakldagi sxema qo'yadi."""
    from pptx import Presentation
    from pptx.util import Inches, Pt
    PAL.set(PALETTES.get(style, PALETTES["blue"]))
    prs, shape = Presentation(str(path)), random.randrange(4)
    for item, slide in zip(slides, list(prs.slides)[1:]):
        body = [s for s in slide.shapes if s.has_text_frame and s.text_frame.text.startswith("●")]
        if item.get("type") != "bullets" or not body:
            continue
        points = [p.text.lstrip("● ") for p in body[0].text_frame.paragraphs]
        if len(points) < 2:
            continue
        body[0].width = Inches(6.4)
        for p in body[0].text_frame.paragraphs:
            for r in p.runs:
                r.font.size = Pt(min(r.font.size.pt, 20))
        # Uzun bandlar o'rniga birinchi uch so'z
        short = [" ".join(p.split()[:3]).rstrip(",:;.") for p in points]
        slide.shapes.add_picture(io.BytesIO(diagram(short, shape % 4)), Inches(7.5), Inches(2.0), width=Inches(5.3))
        shape += 1
    prs.save(str(path))
