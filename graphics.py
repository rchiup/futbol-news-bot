"""Premium photo-first 4:5 sports news covers for Chao Felicevich.

Design principles: one strong subject image, one clear headline, one small
category label and quiet branding. No fake location cues, random stadium photo,
decorative football clipart, "LA NOTICIA" or "IMAGEN REFERENCIAL" watermarks.
The fallback drawn from scratch is an original image safe to auto-publish.
"""
from __future__ import annotations

from functools import lru_cache
import math
import os
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps, ImageFilter, ImageStat

WIDTH, HEIGHT = 1080, 1350
BASE = (8, 16, 27)
THEMES = {
    "FICHAJES": ("MERCADO", (180, 140, 255)),
    "PARTIDOS": ("PARTIDOS", (247, 206, 75)),
    "SELECCIONES": ("SELECCIONES", (53, 229, 166)),
    "LESIONES": ("LESIÓN", (255, 117, 105)),
    "ACTUALIDAD": ("ACTUALIDAD", (88, 212, 234)),
    "TENIS": ("TENIS", (187, 237, 100)),
    "GOLF": ("GOLF", (109, 208, 155)),
    "F1": ("FÓRMULA 1", (255, 100, 92)),
    "NBA": ("NBA", (255, 160, 100)),
}
ASSETS = Path(__file__).resolve().parent / "assets/fonts"
FONTS_BOLD = (
    str(ASSETS / "Anton-Regular.ttf"),
    "/usr/share/fonts/truetype/dejavu/DejaVuSansCondensed-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "DejaVuSans-Bold.ttf",
)
FONTS_NORMAL = (
    str(ASSETS / "Montserrat[wght].ttf"),
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "DejaVuSans.ttf",
)


@lru_cache(maxsize=96)
def font(size: int, bold: bool = True):
    for candidate in (FONTS_BOLD if bold else FONTS_NORMAL):
        try:
            face = ImageFont.truetype(candidate, size)
            if not bold and "[wght]" in candidate:
                face.set_variation_by_axes([600])
            return face
        except OSError:
            continue
    return ImageFont.load_default()


def _wrap(draw, words, chosen_font, limit):
    lines, current = [], ""
    for word in words:
        candidate = (current + " " + word).strip()
        if draw.textbbox((0, 0), candidate, font=chosen_font)[2] <= limit:
            current = candidate
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def fit_lines(draw, value: str, limit: int, top_size=92, max_lines=4):
    """Shrink text to a readable 3–4 lines without silently changing meaning."""
    words = re.sub(r"\s+", " ", value or "").strip().upper().split()
    if not words:
        return font(70), ["NOTICIA EN REVISIÓN"]
    for size in range(top_size, 42, -2):
        candidate = font(size)
        lines = _wrap(draw, words, candidate, limit)
        if len(lines) <= max_lines and all(
            draw.textbbox((0, 0), line, font=candidate)[2] <= limit
            for line in lines
        ):
            # Avoid leaving a single short word isolated on the last line.
            if len(lines) > 1 and len(lines[-1].split()) == 1 and len(lines[-2].split()) >= 3:
                prev, last = lines[-2].rsplit(" ", 1)
                if draw.textlength(last + " " + lines[-1], font=candidate) <= limit:
                    lines[-2:] = [prev, last + " " + lines[-1]]
            return candidate, lines
    # Preview-only fallback. Publishing checks headline length upstream.
    candidate = font(44)
    short = words[:]
    while short:
        lines = _wrap(draw, short + ["…"], candidate, limit)
        if len(lines) <= max_lines:
            return candidate, lines
        short.pop()
    return candidate, ["NOTICIA EN REVISIÓN"]


def _original_background(accent):
    """Original editorial pattern for previews AND automatic publication."""
    canvas = Image.new("RGBA", (WIDTH, HEIGHT), (*BASE, 255))
    overlay = Image.new("RGBA", canvas.size)
    layer = ImageDraw.Draw(overlay)
    # A restrained spotlight and diagonal facets — NOT a random fake photo.
    for r in range(470, 40, -12):
        k = 470 - r
        alpha = max(0, min(12, int(10 * k / 470)))
        layer.ellipse((580-r, 340-r, 580+r, 340+r), fill=(*accent, alpha))
    layer.polygon([(650, 0), (1080, 0), (1080, 980), (935, 750)],
                  fill=(*accent, 27))
    layer.line((750, 0, 1080, 330), fill=(*accent, 65), width=6)
    return Image.alpha_composite(canvas, overlay)


def _photo_background(path: Path):
    with Image.open(path) as original:
        oriented = ImageOps.exif_transpose(original).convert("RGB")
        if min(oriented.size) < 400:
            raise ValueError("Photography has insufficient resolution")
        # Full-bleed editorial image: subject's upper body dominates top two thirds.
        canvas = ImageOps.fit(
            oriented, (WIDTH, HEIGHT),
            method=Image.Resampling.LANCZOS,
            centering=(0.5, 0.29),
        ).convert("RGBA")
    return canvas


_SEGMENT_SESSION = None

def _bright(colour):
    """Club colour light enough to glow behind a person on a dark card."""
    lift = max(0.0, (150 - max(colour)) / 255)
    return tuple(min(255, int(c + (255 - c) * lift)) for c in colour)


def _stage(accent):
    """Club-coloured backdrop: a black one swallowed hair, suits and dark shirts."""
    strong = _bright(accent)
    column = Image.new("RGB", (1, HEIGHT))
    for y in range(HEIGHT):
        mix = max(0.0, 1 - y / 1050) * .62 + .10
        column.putpixel((0, y), tuple(int(b + (a - b) * mix) for a, b in zip(strong, BASE)))
    canvas = column.resize((WIDTH, HEIGHT)).convert("RGBA")
    rays = Image.new("RGBA", canvas.size)
    layer = ImageDraw.Draw(rays)
    for x in range(-300, WIDTH, 270):
        layer.polygon([(x, HEIGHT), (x + 110, HEIGHT), (x + 610, 0), (x + 500, 0)], fill=(255, 255, 255, 13))
    return Image.alpha_composite(canvas, rays)


def _lift_shadows(cut):
    """Brighten underexposed people with one gamma. Colours and features stay as shot."""
    mask = cut.getchannel("A").point(lambda v: 255 if v > 110 else 0)
    mean = ImageStat.Stat(cut.convert("L"), mask).mean[0]
    if mean >= 105:
        return cut
    gamma = max(.62, math.log(110 / 255) / math.log(max(mean, 20) / 255))
    table = [round(255 * (v / 255) ** gamma) for v in range(256)]
    return cut.point(table * 3 + list(range(256)))


def _frame_person(cut):
    """Head and torso fill the space above the headline, whatever the original framing."""
    if cut.height > 1.35 * cut.width:
        cut = cut.crop((0, 0, cut.width, int(1.35 * cut.width)))
        cut = cut.crop(cut.getchannel("A").point(lambda v: 255 if v > 110 else 0).getbbox())
    scale = min(2.2, 1000 / cut.height, 1180 / cut.width)
    cut = cut.resize((max(1, int(cut.width * scale)), max(1, int(cut.height * scale))), Image.Resampling.LANCZOS)
    if cut.width > WIDTH:
        left = (cut.width - WIDTH) // 2
        cut = cut.crop((left, 0, left + WIDTH, cut.height))
    return cut


def _cutout_background(path, accent):
    """Local CPU background removal. Safe fallback on bad masks or missing model."""
    global _SEGMENT_SESSION
    if os.getenv("ENABLE_REMBG", "false").lower() != "true":
        return None
    try:
        from rembg import new_session, remove
        if _SEGMENT_SESSION is None:
            _SEGMENT_SESSION = new_session("u2netp", providers=["CPUExecutionProvider"])
        with Image.open(path) as src:
            image = ImageOps.exif_transpose(src).convert("RGB")
            image.thumbnail((1200, 1200))
            cut = remove(image, session=_SEGMENT_SESSION).convert("RGBA")
        alpha = cut.getchannel("A")
        bounds = alpha.point(lambda v: 255 if v > 110 else 0).getbbox()
        if not bounds:
            return None
        coverage = sum(alpha.histogram()[110:]) / (cut.width * cut.height)
        if not 0.12 <= coverage <= 0.88:
            return None
        cut = _frame_person(_lift_shadows(cut.crop(bounds)))
        canvas = _stage(accent)
        x, y = (WIDTH - cut.width) // 2, max(120, 1120 - cut.height)
        glow = Image.new("RGBA", canvas.size)
        glow.paste((*_bright(accent), 150), (x, y), cut.getchannel("A"))
        canvas.alpha_composite(glow.resize((WIDTH // 4, HEIGHT // 4)).filter(ImageFilter.GaussianBlur(9)).resize(canvas.size))
        canvas.paste(cut, (x, y), cut)
        return canvas
    except Exception as exc:
        print(f"[DESIGN] Cutout fallback: {type(exc).__name__}")
        return None


def _cinematic_shade(canvas):
    """Smooth, full-width shade: readable type without visible dark rectangles."""
    mask = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    overlay = ImageDraw.Draw(mask, "RGBA")
    for y in range(HEIGHT):
        if y < 210:
            opacity = int(135 * (1-y/210))
        elif y < 540:
            opacity = 0
        else:
            t = (y - 540) / (HEIGHT - 540)
            opacity = int(250 * min(1, 1.55 * t) ** 1.1)
        overlay.line((0, y, WIDTH, y), fill=(4, 11, 21, min(252, opacity)), width=1)
    return Image.alpha_composite(canvas, mask)


HANDLE = os.getenv("BRAND_HANDLE", "@chaofelicevich")

# Club and team colours (primary, secondary). Only colours, never crests or logos.
CLUB_COLORS = (
    (r"\bboca\b|xeneize|bostero", ((0, 61, 165), (255, 209, 0))),
    (r"\briver\b|millonari", ((227, 24, 40), (255, 255, 255))),
    (r"\bracing\b", ((110, 180, 226), (255, 255, 255))),
    (r"\bindependiente\b", ((212, 22, 38), (255, 255, 255))),
    (r"\bsan lorenzo\b|\bcuervo", ((24, 60, 140), (220, 30, 45))),
    (r"\bhurac[aá]n\b", ((228, 36, 48), (255, 255, 255))),
    (r"\bv[eé]lez\b", ((22, 96, 190), (255, 255, 255))),
    (r"\bestudiantes\b|\bpincha", ((214, 30, 40), (255, 255, 255))),
    (r"\bgimnasia\b", ((30, 70, 160), (255, 255, 255))),
    (r"\brosario central\b|\bcanalla", ((24, 96, 196), (255, 209, 0))),
    (r"\bnewell", ((214, 30, 40), (255, 255, 255))),
    (r"\btalleres\b", ((30, 70, 160), (255, 255, 255))),
    (r"\bbelgrano\b", ((96, 192, 236), (255, 255, 255))),
    (r"\blan[uú]s\b", ((150, 20, 40), (255, 255, 255))),
    (r"selecci[oó]n argentina|albiceleste|scaloni|\bmessi\b|\bargentina\b", ((117, 178, 230), (255, 255, 255))),
    (r"\bcolo[ -]colo\b", ((235, 235, 235), (20, 20, 20))),
    (r"universidad de chile|\bla u\b", ((30, 70, 160), (220, 30, 45))),
    (r"universidad cat[oó]lica|cruzados", ((24, 96, 196), (255, 255, 255))),
    (r"\bla roja\b|selecci[oó]n chilena", ((220, 44, 36), (255, 255, 255))),
    (r"real madrid", ((250, 190, 20), (255, 255, 255))),
    (r"\bbarcelona\b|\bbar[cç]a\b", ((200, 30, 80), (30, 90, 170))),
    (r"manchester united", ((222, 40, 30), (255, 229, 0))),
    (r"manchester city", ((110, 176, 226), (255, 255, 255))),
    (r"\bliverpool\b", ((206, 22, 46), (255, 255, 255))),
    (r"\barsenal\b", ((239, 20, 20), (255, 255, 255))),
    (r"\bchelsea\b", ((40, 100, 200), (255, 255, 255))),
)
HOT = (255, 210, 63)
KICKERS = (
    (r"\bpapel[oó]n\b", "PAPELÓN"), (r"\bbatacazo\b", "BATACAZO"), (r"\bbaile\b|\bgole[aó]\w*|goleada", "GOLEADA"),
    (r"\besc[aá]ndalo\b", "ESCÁNDALO"), (r"\bbombazo\b", "BOMBAZO"), (r"\bcrisis\b", "CRISIS"),
    (r"\b(?:bronca|furia|furioso|se calent[oó]|explot[oó]|estall[oó])\b", "BRONCA"),
    (r"\b(?:apunt[oó] contra|apunta contra|cuestion\w*|critic\w*|pol[eé]mic\w*|denunci\w*|reclam\w*)\b", "POLÉMICA"),
    (r"\b(?:var|penal\w*|[aá]rbitr\w*|arbitraje|expuls\w*|roja)\b", "POLÉMICA ARBITRAL"),
    (r"\b(?:elimin\w*|queda fuera|descend\w*|descenso)\b", "GOLPE DURO"),
    (r"\b(?:campe[oó]n|se coron\w*|t[ií]tulo)\b", "CAMPEÓN"),
    (r"\b(?:r[eé]cord|hist[oó]ric\w*|racha)\b", "HISTÓRICO"),
    (r"\b(?:[uú]ltima hora|breaking)\b", "ÚLTIMO MOMENTO"),
)
STRONG_WORDS = {"PAPELÓN", "BATACAZO", "BAILE", "GOLEADA", "ESCÁNDALO", "BOMBAZO", "CRISIS", "BRONCA", "FURIA",
                "POLÉMICA", "PENAL", "VAR", "ROJA", "HISTÓRICO", "HISTÓRICA", "CAMPEÓN", "RÉCORD", "FRACASO", "GOLPE"}
COMMON_START = {"El", "La", "Los", "Las", "Un", "Una", "Tras", "Con", "Sin", "Por", "Para", "Ante", "En", "Del", "Al",
                "Así", "Qué", "Por qué", "Otra", "Otro", "Nuevo", "Nueva", "Final", "Polémica", "Papelón", "Escándalo",
                "Batacazo", "Bombazo", "Crisis", "Bronca", "Golpe", "Fuerte", "Duro", "Dura", "Histórico", "Histórica"}


def _luminance(color):
    """WCAG relative luminance."""
    def channel(c):
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (channel(c) for c in color[:3])
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(a, b):
    la, lb = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def club_palette(text: str, fallback):
    """Accent from the first club or team named in the story; category colour otherwise."""
    story = str(text or "").casefold()
    hits = [(m.start(), colors) for pattern, colors in CLUB_COLORS if (m := re.search(pattern, story))]
    if not hits:
        return fallback, HOT
    primary, secondary = min(hits, key=lambda x: x[0])[1]
    # Dark club blues vanish on the navy base: use the club's second colour
    # (Boca gold) or lift the lightness while keeping the saturation.
    if _contrast(primary, BASE) < 4.0:
        if secondary != (255, 255, 255) and _contrast(secondary, BASE) >= 4.5:
            primary, secondary = secondary, primary
        else:
            import colorsys
            h, l, s_ = colorsys.rgb_to_hls(*(c / 255 for c in primary))
            while _contrast(primary, BASE) < 4.0 and l < 0.9:
                l += 0.04
                primary = tuple(int(c * 255) for c in colorsys.hls_to_rgb(h, l, s_))
    return primary, secondary


def highlight_colour(accent):
    # White clubs (Colo-Colo) need a visible emphasis colour.
    return HOT if _luminance(accent) > 0.7 else accent


def kicker_for(item):
    headline = str(item.get("headline") or item.get("title") or "")
    for pattern, label in KICKERS:
        if re.search(pattern, headline, re.I):
            return label
    category = str(item.get("category", "ACTUALIDAD")).upper()
    return THEMES.get(category, THEMES["ACTUALIDAD"])[0]


def debate_options(question: str):
    """'¿Penal o regalo del año?' -> ('PENAL', 'REGALO DEL AÑO'). Only clean two-way questions."""
    core = re.sub(r"^[¿\s]+|[?\s]+$", "", question or "")
    parts = re.split(r"\s+o\s+", core, flags=re.I)
    if len(parts) != 2 or not all(1 <= len(p.split()) <= 4 for p in parts):
        return ()
    return tuple(p.strip().upper() for p in parts)


def highlight_words(item):
    """Proper names, scores and strong editorial words get the accent colour."""
    headline = str(item.get("headline") or item.get("title") or "")
    strong, scores, names = [], [], []
    tokens = re.findall(r"[\wÁÉÍÓÚÜÑáéíóúüñ'’\-]+", headline)
    entities = item.get("visual_entities") or {}
    people = {w.upper() for key in ("personas", "clubes") for n in (entities.get(key) or [])[:4]
              for w in str(n).replace("-", " ").split() if len(w) > 2}
    for index, token in enumerate(tokens):
        clean = token.strip("'’-")
        if not clean:
            continue
        if clean.upper() in STRONG_WORDS:
            strong.append(clean.upper())
        elif re.fullmatch(r"\d+(?:-\d+)?", clean):
            scores.append(clean.upper())
        elif clean.upper() in people or any(p in clean.upper() for p in people if len(p) > 3):
            names.insert(0, clean.upper())
        elif clean[0].isupper() and not clean.isupper() and (index > 0 or clean not in COMMON_START):
            names.append(clean.upper())
    # Few accents read as emphasis; colouring every noun reads as noise.
    picked = list(dict.fromkeys(strong[:1] + scores[:1] + names))[:4]
    return set(picked)


def _rich_line(draw, xy, line, face, base, accent, marks, stroke=0):
    x, y = xy
    words = line.split(" ")
    for n, word in enumerate(words):
        key = word.strip(".,:;!¡?¿\"“”()«»").upper()
        colour = accent if key in marks or key.rstrip("S") in marks else base
        draw.text((x, y), word, font=face, fill=colour, stroke_width=stroke, stroke_fill=(2, 6, 11, 160))
        x += draw.textlength(word + (" " if n < len(words) - 1 else ""), font=face)


def _text_on(color):
    return (10, 14, 20) if _contrast(color, (10, 14, 20)) >= _contrast(color, (255, 255, 255)) else (255, 255, 255)


def _brand(draw, brand, accent):
    draw.rounded_rectangle((62, 62, 132, 132), radius=16, fill=(*accent, 255))
    draw.text((97, 98), "CF", font=font(32), fill=(*_text_on(accent), 255), anchor="mm")
    draw.text((152, 64), brand.upper()[:25], font=font(33), fill=(250, 253, 255, 255))
    draw.text((153, 106), HANDLE, font=font(22, False), fill=(205, 214, 224, 255))


def _pill(draw, box, label, fill, ink, max_size=40):
    x0, y0, x1, y1 = box
    draw.rounded_rectangle(box, radius=(y1 - y0) // 2, fill=fill)
    size = max_size
    while size > 22 and draw.textlength(label, font=font(size)) > (x1 - x0) - 40:
        size -= 2
    draw.text(((x0 + x1) / 2, (y0 + y1) / 2), label, font=font(size), fill=ink, anchor="mm")


def _debate_layout(draw, question):
    face, lines = fit_lines(draw, question, 900, top_size=70, max_lines=2)
    options = debate_options(question)
    height = 74 + len(lines) * (getattr(face, "size", 60) + 8) + (22 + 86 if options else 0) + 34
    return face, lines, options, height


def _debate_panel(draw, question, top, accent, bottom=None):
    """Large comment prompt: the question is the call to action, options invite a vote."""
    face, lines, options, height = _debate_layout(draw, question)
    bottom = top + height if bottom is None else bottom
    draw.rounded_rectangle((52, top, 1028, bottom), radius=28, fill=(248, 249, 251, 255))
    draw.text((88, top + 30), "DEBATE · COMENTÁ TU VOTO", font=font(26, False), fill=(90, 100, 112, 255))
    y = top + 74
    for line in lines:
        draw.text((88, y), line, font=face, fill=(12, 16, 22, 255))
        y += getattr(face, "size", 60) + 8
    if options:
        pill_top = y + 22
        fill = highlight_colour(accent)
        _pill(draw, (88, pill_top, 534, pill_top + 86), options[0], (*fill, 255), (*_text_on(fill), 255))
        _pill(draw, (546, pill_top, 992, pill_top + 86), options[1], (14, 20, 28, 255), (255, 255, 255, 255))


def _fact_panel(draw, text, top, accent, bottom=1190, headline=""):
    from difflib import SequenceMatcher
    sentence = re.split(r"(?<=[.!?])\s+", str(text or "").strip())[0]
    if not 40 <= len(sentence) <= 220 or SequenceMatcher(None, sentence.casefold(), headline.casefold()).ratio() > 0.72:
        return
    face = font(36, False)
    words, lines, current = sentence.split(), [], ""
    for word in words:
        candidate = (current + " " + word).strip()
        if draw.textlength(candidate, font=face) <= 880:
            current = candidate
        else:
            lines.append(current)
            current = word
    lines.append(current)
    if len(lines) > max(0, (bottom - top) // 50):
        return  # Never print a truncated sentence.
    draw.rectangle((64, top, 72, top + len(lines) * 50 - 8), fill=(*accent, 255))
    for n, line in enumerate(lines):
        draw.text((96, top + n * 50), line, font=face, fill=(226, 232, 240, 255))


def _footer(draw, item, accent, y=1262):
    draw.text((1016, y), HANDLE, font=font(30), anchor="rm", fill=(*accent, 255))


def _photo_credit(draw, text, x, y, width):
    """One quiet line. Shrinks before it ever drops the author or the licence."""
    size = 18
    while size > 12 and draw.textlength(text, font=font(size)) > width:
        size -= 1
    draw.text((x, y), text, font=font(size), anchor="lm", fill=(255, 255, 255, 150),
              stroke_width=1, stroke_fill=(2, 6, 11, 140))


def _watermark(canvas, word, accent):
    """Huge, faint protagonist name: texture from the story itself, no stock art."""
    if not word:
        return canvas
    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    size = 430
    while size > 200 and draw.textlength(word, font=font(size)) > 1180:
        size -= 20
    draw.text((1100, 1235), word, font=font(size), anchor="rs", fill=(*accent, 20))
    return Image.alpha_composite(canvas, layer)


def render_card(item: dict, brand="CHAO FELICEVICH", destination: Path | None = None,
                portrait_path: Path | None = None, ai_art: bool = False,
                reference_photo: bool = False) -> Path:
    """Produce a factual, punchy 1080x1350 editorial card.

    Generic reference photos are rejected: a stadium in another country must
    never visually masquerade as the venue of a specific news event.
    """
    if reference_photo:
        raise ValueError("Generic reference photography is not a valid news cover")
    category = str(item.get("category", "ACTUALIDAD")).upper()
    _, category_accent = THEMES.get(category, THEMES["ACTUALIDAD"])
    headline = str(item.get("headline") or item.get("title") or "").strip()
    accent, _secondary = club_palette(headline + " " + str(item.get("caption") or "")[:160], category_accent)
    kicker = kicker_for(item)
    from platform_strategy import hot_hook
    question = hot_hook(item)
    marks = highlight_words(item)
    key = str(item.get("id") or "preview")[:36]
    output = Path(destination or Path("output/previews") / f"{key}.jpg")
    output.parent.mkdir(parents=True, exist_ok=True)

    if not portrait_path:
        # Typographic cover: headline + debate panel, built to be read and answered.
        canvas = Image.new("RGBA", (WIDTH, HEIGHT), (*BASE, 255))
        d = ImageDraw.Draw(canvas)
        for y in range(HEIGHT):
            t = y / HEIGHT
            d.line((0, y, WIDTH, y), fill=(int(9 + 10 * t), int(13 + 12 * t), int(20 + 16 * t), 255))
        band = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
        b = ImageDraw.Draw(band)
        b.polygon([(780, 0), (1080, 0), (1080, 300)], fill=(*accent, 210))
        b.polygon([(700, 0), (760, 0), (1080, 320), (1080, 380)], fill=(*accent, 90))
        canvas = Image.alpha_composite(canvas, band)
        name = next((w for w in re.findall(r"[A-ZÁÉÍÓÚÑ][\wáéíóúñ]+", headline) if w.upper() in marks and w not in COMMON_START), "")
        canvas = _watermark(canvas, name.upper()[:12], accent)
        d = ImageDraw.Draw(canvas, "RGBA")
        _brand(d, brand, accent)
        kick_face = font(30)
        kick_w = d.textlength(kicker, font=kick_face) + 44
        d.rounded_rectangle((64, 186, 64 + kick_w, 238), radius=10, fill=(*HOT, 255))
        d.text((86, 212), kicker, font=kick_face, fill=(12, 14, 18, 255), anchor="lm")
        panel = bool(question)
        room = 1188 - 272 - (_debate_layout(d, question.upper())[3] + 40 if panel else 160)
        top_size = 150 if not panel else 136
        while True:
            face, lines = fit_lines(d, headline, 952, top_size=top_size, max_lines=5)
            line_h = getattr(face, "size", 70) + 12
            if len(lines) * line_h <= room or top_size <= 60:
                break
            top_size = getattr(face, "size", top_size) - 4
        y = 272
        for line in lines:
            _rich_line(d, (64, y), line, face, (250, 251, 253, 255), (*highlight_colour(accent), 255), marks)
            y += line_h
        if panel:
            *_, height = _debate_layout(d, question.upper())
            top = max(y + 40, 1188 - height)
            if top - y >= 170:
                # Spare room between headline and debate: the key fact, not empty navy.
                _fact_panel(d, item.get("caption"), y + 44, accent, bottom=top - 30, headline=headline)
            _debate_panel(d, question.upper(), top, accent)
        else:
            _fact_panel(d, item.get("caption"), max(y + 50, 880), accent, headline=headline)
        d.line((64, 1222, 1016, 1222), fill=(52, 66, 80, 255), width=2)
        _footer(d, item, accent)
        canvas.convert("RGB").save(output, "JPEG", quality=93, optimize=True)
        return output

    canvas = None
    if portrait_path and not ai_art and (item.get("portrait_info") or {}).get("entity_kind") != "club":
        canvas = _cutout_background(Path(portrait_path), accent)
    if canvas is None:
        canvas = _photo_background(Path(portrait_path)) if portrait_path else _original_background(accent)
        if portrait_path and (item.get("portrait_info") or {}).get("entity_kind") == "club":
            canvas = canvas.filter(ImageFilter.GaussianBlur(2))
            canvas = Image.alpha_composite(canvas, Image.new("RGBA", canvas.size, (*BASE, 35)))
    canvas = _cinematic_shade(canvas)
    draw = ImageDraw.Draw(canvas, "RGBA")
    _brand(draw, brand, accent)

    title_font, lines = fit_lines(draw, headline, 950, top_size=92, max_lines=4)
    line_h = getattr(title_font, "size", 60) + 14
    height = len(lines) * line_h
    title_bottom = 1196
    title_top = max(744, title_bottom - height)

    # The debate question sits above the headline as a speech bubble; the kicker otherwise.
    label = question.upper() if question and font(34).getlength(question.upper()) <= 900 else kicker
    face = font(34)
    tag_width = min(952, draw.textlength(label, font=face) + 52)
    tag_y = max(600, title_top - 100)
    fill = HOT if label == kicker else accent
    draw.rounded_rectangle((64, tag_y, 64 + tag_width, tag_y + 64), radius=14, fill=(*fill, 250))
    draw.polygon([(96, tag_y + 63), (132, tag_y + 63), (100, tag_y + 88)], fill=(*fill, 250))
    draw.text((90, tag_y + 32), label, font=face, fill=(*_text_on(fill), 255), anchor="lm")

    y = title_top
    for line in lines:
        _rich_line(draw, (64, y), line, title_font, (255, 255, 255, 255), (*highlight_colour(accent), 255), marks, stroke=2)
        y += line_h
    _footer(draw, item, accent, y=1272)
    if portrait_path and not ai_art:
        from portraits import photo_credit_on_image
        credit = photo_credit_on_image(item.get("portrait_info"))
        if credit:
            _photo_credit(draw, credit, 64, 1276, 700)
    # AI-origin disclosure is handled in the caption, not burned into the image.
    canvas.convert("RGB").save(output, "JPEG", quality=91, optimize=True)
    return output
