"""Slayd chizmalarining qo'shimcha shakllari: har chaqiruvda navbatlashadi."""
import random
from pptx.enum.shapes import MSO_SHAPE as S
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches as In

def rows(deck, slide, items):
    h = In(4.9) / len(items)
    for i, (label, text) in enumerate(items):
        y = In(1.8) + i * h
        deck.block(slide, S.PENTAGON, In(0.8), y, In(3.4), h - In(0.15), deck.color(i), [label], 17)
        deck.text(slide, In(4.5), y, In(8), h - In(0.15), [text], 17, anchor=MSO_ANCHOR.MIDDLE)

def grid(deck, slide, items):
    for i, (label, text) in enumerate(items[:6]):
        x, y = In(0.8) + (i % 2) * In(5.95), In(1.75) + (i // 2) * In(1.75)
        deck.block(slide, S.SNIP_2_DIAG_RECTANGLE, x, y, In(5.75), In(1.6), deck.color(i), [label, text][:2 if text else 1], 16)

def chevrons(deck, slide, items):
    w = In(11.8) / len(items)
    for i, (label, text) in enumerate(items):
        x = In(0.8) + i * w
        deck.block(slide, S.CHEVRON, x, In(2.2), w + In(0.15), In(1.5), deck.color(i), [str(i + 1)], 26)
        deck.text(slide, x, In(4.0), w - In(0.1), In(2.8), [label, text], 16, align=PP_ALIGN.CENTER)

def stairs(deck, slide, items):
    w, n = In(11.7) / len(items), len(items)
    for i, (label, text) in enumerate(items):
        x, y = In(0.8) + i * w, In(3.9) - i * In(2.0) / max(n - 1, 1)
        deck.block(slide, S.RECTANGLE, x, y, w - In(0.1), In(1.1), deck.color(i), [label], 16)
        deck.text(slide, x, y + In(1.2), w - In(0.1), In(1.6), [text], 13, align=PP_ALIGN.CENTER)

def install(Deck):
    """Deck metodlarini shakllari navbatlashadigan variantlarga almashtiradi."""
    if getattr(Deck, "_variants", False):
        return
    Deck._variants = True
    for name, others in (("cards", [rows, grid]), ("process", [chevrons, stairs, rows]),
                         ("timeline", [stairs, rows]), ("cycle", [grid, chevrons])):
        forms = [getattr(Deck, name), *others]
        def run(deck, slide, items, forms=forms):
            deck.turn = getattr(deck, "turn", random.randrange(12)) + 1
            forms[deck.turn % len(forms)](deck, slide, items)
        setattr(Deck, name, run)
