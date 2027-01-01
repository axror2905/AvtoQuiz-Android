# Botdagi savol ajratish kodi (o'zgarishsiz)
import html
import json
import re


QUESTION_LIMIT = 500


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
