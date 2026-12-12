"""Premium photo-first 4:5 sports news covers for Chao Felicevich.

Design principles: one strong subject image, one clear headline, one small
category label and quiet branding. No fake location cues, random stadium photo,
decorative football clipart, "LA NOTICIA" or "IMAGEN REFERENCIAL" watermarks.
The fallback drawn from scratch is an original image safe to auto-publish.
"""
from __future__ import annotations

from functools import lru_cache
import os
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps, ImageFilter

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
        cut = cut.crop(bounds)
        cut.thumbnail((1010, 1100), Image.Resampling.LANCZOS)
        canvas = _original_background(accent)
        x = (WIDTH - cut.width) // 2
        y = max(140, 1120 - cut.height)
        canvas.alpha_composite(cut, (x, y))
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
            opacity = int(135 * (1-y/210) + 33)
        elif y < 510:
            opacity = 37
        else:
            t = (y - 510) / (HEIGHT - 510)
            opacity = int(40 + 213 * (t**1.4))
        overlay.line((0, y, WIDTH, y), fill=(4, 11, 21, min(252, opacity)), width=1)
    return Image.alpha_composite(canvas, mask)


def _brand(draw, brand, accent):
    # A quiet, premium publisher stamp, not a big banner.
    draw.rounded_rectangle((62, 65, 130, 133), radius=16, fill=(*accent, 255))
    draw.text((75, 80), "CF", font=font(30), fill=(4, 16, 23, 255))
    draw.text((151, 78), brand.upper()[:25], font=font(31),
              fill=(250, 253, 255, 255))
    draw.ellipse((970, 94, 985, 109), fill=(*accent, 255))


def render_card(item: dict, brand="CHAO FELICEVICH", destination: Path | None = None,
                portrait_path: Path | None = None, ai_art: bool = False,
                reference_photo: bool = False) -> Path:
    """Produce a factual, clean 1080x1350 editorial card.

    Generic reference photos are rejected: a stadium in another country must
    never visually masquerade as the venue of a specific news event.
    """
    if reference_photo:
        raise ValueError("Generic reference photography is not a valid news cover")
    category = str(item.get("category", "ACTUALIDAD")).upper()
    ribbon, accent = THEMES.get(category, THEMES["ACTUALIDAD"])
    story = str(item.get("headline") or item.get("title") or "").casefold()
    for pattern, label, color in (
            (r"\b(?:última hora|breaking news)\b", "ÚLTIMA HORA", (255, 102, 92)),
            (r"\b(?:eliminad\w*|eliminación|queda fuera)\b", "ELIMINACIÓN", (255, 146, 93)),
            (r"\b(?:cuestiona|critica|polémica|denuncia)\b", "POLÉMICA", (255, 164, 82)),
            (r"\b(?:declara|afirma|explica)\b", "DECLARACIONES", (140, 207, 255)),
            (r"\b(?:récord|estadísticas|ranking)\b", "EN CIFRAS", (183, 227, 115))):
        if re.search(pattern, story):
            ribbon, accent = label, color
            break
    from platform_strategy import hot_hook
    hook = hot_hook(item).upper()
    if hook and font(32).getlength(hook) <= 930:
        ribbon = hook
    key = str(item.get("id") or "preview")[:36]
    output = Path(destination or Path("output/previews") / f"{key}.jpg")
    output.parent.mkdir(parents=True, exist_ok=True)

    if not portrait_path:
        # Purpose-built typographic news cover, not an empty photo template.
        canvas = Image.new("RGB", (WIDTH, HEIGHT), BASE)
        d = ImageDraw.Draw(canvas)
        for y in range(HEIGHT):
            t = y / HEIGHT
            d.line((0,y,WIDTH,y), fill=(int(8+12*t),int(16+17*t),int(27+23*t)))
        d.polygon([(820,0),(1080,0),(1080,460)], fill=(30,43,57))
        for i in range(5):
            x = 810 + i*45
            d.line((x,0,1080,270-i*45), fill=(48,65,78), width=2)
        d.rectangle((64,196,1016,199), fill=accent)
        _brand(d, brand, accent)
        d.text((64,242), ribbon, font=font(32), fill=accent)
        headline = str(item.get("headline") or item.get("title") or "").strip()
        face, lines = fit_lines(d, headline, 920, top_size=112, max_lines=5)
        y = 335
        for n, line in enumerate(lines):
            d.text((64,y),line,font=face,fill=accent if n == len(lines)-1 else (249,250,252))
            y += getattr(face,"size",70)+13
        d.rectangle((64,y+32,180,y+40),fill=accent)
        d.line((64,1190,1016,1190),fill=(65,83,98),width=2)
        if item.get("source"):
            d.text((64,1223), str(item["source"])[:58], font=font(26,False),fill=(200,211,220))
        d.text((1016,1223),"CF",font=font(30),fill=accent,anchor="ra")
        canvas.save(output,"JPEG",quality=94,optimize=True)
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

    headline = str(item.get("headline") or item.get("title") or "").strip()
    title_font, lines = fit_lines(draw, headline, 940, top_size=88, max_lines=4)
    line_h = getattr(title_font, "size", 60) + 15
    height = len(lines) * line_h
    title_bottom = 1182
    title_top = max(738, title_bottom-height)

    # Sports tag is small, above—not competing with—the actual news.
    tag_face = font(25)
    tag_label = ribbon
    tag_width = min(945, draw.textbbox((0, 0), tag_label, font=tag_face)[2] + 45)
    tag_y = max(617, title_top - 88)
    draw.rounded_rectangle((66, tag_y, 66+tag_width, tag_y+54),
                           radius=8, fill=(*accent, 245))
    draw.text((87, tag_y+12), tag_label, font=tag_face, fill=(3, 18, 27, 255))

    y = title_top
    for line in lines:
        draw.text((64, y), line, font=title_font,
                  fill=(255, 255, 255, 255),
                  stroke_width=1, stroke_fill=(2, 6, 11, 135))
        y += line_h

    if item.get("source"):
        source = str(item["source"]).strip()
        face = font(26, False)
        if draw.textlength(source, font=face) <= 790:
            draw.text((198,1259),source,font=face,anchor="lm",fill=(220,229,236,255))
    draw.rounded_rectangle((64, 1256, 175, 1263), radius=3, fill=(*accent, 245))
    # AI-origin disclosure is handled in the caption, not burned into the image.

    canvas.convert("RGB").save(output, "JPEG", quality=91, optimize=True)
    return output
