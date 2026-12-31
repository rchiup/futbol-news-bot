"""Vertical sports Reels with a single continuous voice track.

- Caption boundaries follow speech. Scene changes never edit the audio.
- Background and text are separate layers. Only the photo/background moves
  (zoom in/out, pans, varied per scene), captions stay rock-steady and
  pop in, so the video never looks like a static slide or a zoomed screenshot.
- Scene 1 is the hook and the cover: up to three words in a solid block that
  make sense without the title (see retention.py), no logo intro.
- Key words (names, numbers, scores) are highlighted in the accent colour.
- Everything sits inside the safe zone shared by Reels, TikTok and Shorts
  (top 220 px, bottom 420 px, right 150 px are covered by platform UI).
- The source outlet name is never printed on the video (public-facing rule).
- TTS chain is free/local-first: Edge neural (multilingual) -> Kokoro (offline,
  es-419 phonemes) -> Piper (offline). Order via REEL_TTS_ORDER.
- FFmpeg only; Remotion/Motion Canvas would add Node + headless Chrome to
  every run for effects FFmpeg already covers at this cadence.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from graphics import font as fallback_font
import narrative
from platform_strategy import debate_question, hot_hook, video_script
import retention

W, H = 1080, 1920
FPS = 30
SAFE_LEFT, SAFE_RIGHT, SAFE_TOP, SAFE_BOTTOM = 72, W - 150, 220, H - 420
ACCENT = (205, 255, 75)
INK = (8, 13, 22)
ASSETS = Path(__file__).resolve().parent / "assets" / "fonts"
HANDLE = os.getenv("BRAND_HANDLE", "@chaofelicevich")
QUALITY_VERSION = 7


# ---------------------------------------------------------------- text ----

def display_font(size: int):
    try:
        return ImageFont.truetype(str(ASSETS / "Anton-Regular.ttf"), size)
    except OSError:
        return fallback_font(size)


def ui_font(size: int, weight: str = "ExtraBold"):
    try:
        f = ImageFont.truetype(str(ASSETS / "Montserrat[wght].ttf"), size)
        try:
            f.set_variation_by_name(weight)
        except (OSError, ValueError, AttributeError):
            pass
        return f
    except OSError:
        return fallback_font(size)


WEAK_END = {"el", "la", "los", "las", "de", "del", "al", "a", "y", "e", "o", "que", "en", "con", "por",
            "para", "tras", "su", "sus", "un", "una", "ya", "aunque", "pero", "ante", "sin", "se", "lo", "le", "mientras"}


def split_beats(sentence: str, max_words: int = 7) -> list[str]:
    """Caption beats of <=7 words that end on a natural phrase boundary."""
    tokens = sentence.split()
    beats = []
    while len(tokens) > max_words:
        cut = None
        # 1) a comma/semicolon inside the window, 2) a non-weak last word.
        for i in range(min(max_words, len(tokens) - 2), 2, -1):
            if tokens[i - 1].endswith((",", ";", ":")):
                cut = i
                break
        if cut is None:
            for i in range(min(max_words, len(tokens) - 2), 2, -1):
                # Never split "Vinícius / Júnior" across two scenes.
                name = tokens[i - 1][0].isupper() and tokens[i - 1][-1].isalpha() and tokens[i][0].isupper()
                if tokens[i - 1].lower().strip(",.;:") not in WEAK_END and not name:
                    cut = i
                    break
        cut = cut or max_words
        beats.append(" ".join(tokens[:cut]))
        tokens = tokens[cut:]
    if tokens:
        if beats and len(tokens) <= 2 and len(beats[-1].split()) + len(tokens) <= max_words + 2:
            beats[-1] += " " + " ".join(tokens)  # no orphan "su postura." beat
        else:
            beats.append(" ".join(tokens))
    return beats


def narration(item):
    """Spoken/caption beats from already validated copy only (no new facts).

    Published cuts follow the retention structure: promise, question, facts.
    """
    raw = item.get("short_script") or (video_script(item) if item.get("caption") else str(item.get("headline") or ""))
    chosen = narrative.selected(item)
    if chosen:
        raw = chosen  # A cut picked by the narrative trial wins over the default structure.
    elif item.get("video_style") in ("youtube", "instagram") or (item.get("video_style") == "tiktok" and item.get("short_script")):
        raw = retention.script(item, raw)
    text = re.sub(r"https?://\S+|[@#]\w+", "", raw)
    text = re.sub(r"\s+", " ", text).strip()
    chunks = []
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        if sentence.strip():
            chunks.extend(split_beats(sentence, 5 if item.get("short_script") else 7))
    return [c for c in chunks if c]


def eligible(item):
    # A verified photo is preferred, but a no-photo story still gets a
    # native vertical typographic Reel instead of being forced to static.
    return not item.get("match_result") and len(narration(item)) >= 2


KEY_WORD = re.compile(r"^(?:\d[\d.,:-]*|[A-ZÁÉÍÓÚÑ][\wÁÉÍÓÚÑáéíóúñü'-]{2,})[.,;:!?]?$")


def highlights(chunk: str) -> list[bool]:
    """Highlight numbers/scores and proper names (not the sentence opener)."""
    words = chunk.split()
    marks = []
    for i, word in enumerate(words):
        is_key = bool(KEY_WORD.match(word))
        if i == 0 and not word[0].isdigit():
            is_key = is_key and len(words) > 1 and bool(KEY_WORD.match(words[1]))
        marks.append(is_key)
    return marks


def layout_words(draw, words, fnt, limit):
    lines, current = [], []
    for word in words:
        trial = " ".join(w for w, _ in current + [(word, False)])
        if current and draw.textlength(trial, font=fnt) > limit:
            lines.append(current)
            current = []
        current.append((word, False))
    if current:
        lines.append(current)
    return lines


def tag_for(item) -> str:
    text = " ".join(str(item.get(k) or "") for k in ("headline", "title", "caption")).lower()
    if item.get("fixture_final"):
        return "RESULTADO FINAL"
    for pattern, label in ((r"\b(?:var\b|penal\b|arbitraje|árbitr)", "ARBITRAJE"),
                           (r"\bexpuls", "EXPULSIÓN"),
                           (r"\b(?:fichaje|traspaso|ficha|renueva|contrato)", "MERCADO"),
                           (r"\b(?:lesi[oó]n|lesionad)", "LESIÓN"),
                           (r"\b(?:campe[oó]n\b|t[ií]tulo\b|corona\b)", "TÍTULO"),
                           (r"\b(?:la roja|chilen|colo[- ]colo|universidad de chile|alexis|vidal)", "CHILE")):
        if re.search(pattern, text):
            return label
    return "FÚTBOL" if item.get("sport","FUTBOL") == "FUTBOL" else "DEPORTES"


# -------------------------------------------------------------- layers ----

def background(cover, item) -> Image.Image:
    """Full-bleed photo (oversized for camera moves) or original typographic art."""
    bw, bh = int(W * 1.25), int(H * 1.25)
    if item.get("photo_used") and not item.get("match_result") and cover and Path(cover).exists():
        with Image.open(cover) as src:
            im = ImageOps.fit(ImageOps.exif_transpose(src).convert("RGB"), (bw, bh), centering=(.5, .3))
    else:
        # Tinted with the club colour: a near-black first frame gets swiped away.
        accent = accent_for(item)
        def tone(base, amount):
            return tuple(int(b + (a - b) * amount) for a, b in zip(accent, base))
        im = Image.new("RGB", (bw, bh), tone((10, 18, 30), .30))
        d = ImageDraw.Draw(im)
        seed = int(hashlib.sha256(str(item.get("id", "")).encode()).hexdigest()[:6], 16)
        for x in range(-bh, bw + bh, 120):
            d.polygon([(x, 0), (x + 46, 0), (x + 46 + bh * .55, bh), (x + bh * .55, bh)], fill=tone((14, 26, 40), .36))
        sport = str(item.get("sport") or "DEPORTES").upper()
        big = display_font(420)
        for row in range(4):
            d.text((-60 - (seed % 200) + row * 90, 260 + row * 520), sport, font=big, fill=tone((18, 32, 48), .44))
    shade = Image.new("RGBA", (bw, bh))
    sd = ImageDraw.Draw(shade)
    for y in range(bh):
        top = 200 * max(0.0, 1 - y / (bh * .22))
        bottom = 250 * max(0.0, (y - bh * .38) / (bh * .5))
        sd.line((0, y, bw, y), fill=(5, 9, 16, int(min(245, max(top, bottom)))))
    return Image.alpha_composite(im.convert("RGBA"), shade).convert("RGB")


def accent_for(item):
    """Same club colours as the feed cards, so the account reads as one brand."""
    from graphics import club_palette, highlight_colour
    story = " ".join(str(item.get(k) or "") for k in ("headline", "title"))
    return tuple(highlight_colour(club_palette(story, ACCENT)[0]))


def closing_question(item):
    chosen = narrative.selected(item)
    if chosen:
        raw = chosen
    elif item.get("video_style") == "youtube" or item.get("short_script") or item.get("archive_era") or item.get("match_result"):
        return ""
    return hot_hook(item) or debate_question(item)


def debate_panel(d, question, bottom, accent):
    """Last scene: a vote, because comments and replays decide distribution."""
    from graphics import debate_options, _pill, _text_on
    width = SAFE_RIGHT - SAFE_LEFT
    text = question.upper()
    for size in range(64, 34, -2):
        face = display_font(size)
        lines = layout_words(d, text.split(), face, width - 56)
        if len(lines) <= 2:
            break
    options = debate_options(question)
    line_h = int(size * 1.15)
    height = 64 + len(lines) * line_h + (96 if options else 0) + 30
    top = bottom - height
    d.rounded_rectangle((SAFE_LEFT, top, SAFE_RIGHT, bottom), radius=26, fill=(248, 249, 251, 245))
    d.text((SAFE_LEFT + 28, top + 22), "COMENTÁ TU VOTO", font=ui_font(24, "Bold"), fill=(90, 100, 112))
    y = top + 58
    for line in lines:
        d.text((SAFE_LEFT + 28, y), " ".join(w for w, _ in line), font=face, fill=INK)
        y += line_h
    if options:
        mid = SAFE_LEFT + width // 2
        _pill(d, (SAFE_LEFT + 28, y + 12, mid - 6, y + 84), options[0], accent, _text_on(accent), 36)
        _pill(d, (mid + 6, y + 12, SAFE_RIGHT - 28, y + 84), options[1], INK, (255, 255, 255), 36)
    return top


def cover_block(d, text, bottom, accent):
    """The words a viewer reads before deciding to swipe, on a solid club-colour block."""
    from graphics import _text_on
    limit = SAFE_RIGHT - SAFE_LEFT - 64
    for size in range(230, 60, -6):
        face = display_font(size)
        lines = [" ".join(w for w, _ in line) for line in layout_words(d, text.upper().split(), face, limit)]
        line_h = int(size * 1.16)
        if len(lines) <= 2 and all(d.textlength(line, font=face) <= limit for line in lines) and line_h * len(lines) <= 400:
            break
    top = bottom - line_h * len(lines) - 44
    width = max(d.textlength(line, font=face) for line in lines)
    d.rounded_rectangle((SAFE_LEFT, top, SAFE_LEFT + width + 64, bottom), radius=18, fill=accent)
    for i, line in enumerate(lines):
        d.text((SAFE_LEFT + 32, top + 22 + line_h * i + line_h // 2), line, font=face, fill=_text_on(accent), anchor="lm")


def text_layer(chunk, item, index, count, brand, credit="") -> Image.Image:
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    hook = index == 0
    ACCENT = accent_for(item)  # noqa: N806 - per-story accent shadows the default
    # Brand bug: small, top-left, never an intro card.
    d.rounded_rectangle((SAFE_LEFT, SAFE_TOP, SAFE_LEFT + 58, SAFE_TOP + 58), radius=12, fill=ACCENT)
    d.text((SAFE_LEFT + 29, SAFE_TOP + 30), "CF", font=ui_font(28), fill=INK, anchor="mm")
    d.text((SAFE_LEFT + 76, SAFE_TOP + 6), brand, font=ui_font(30), fill="white")
    d.text((SAFE_LEFT + 76, SAFE_TOP + 40), str(item.get("sport") or "DEPORTES").upper(), font=ui_font(22, "Bold"), fill=ACCENT)

    if credit:
        from graphics import _photo_credit
        _photo_credit(d, credit, SAFE_LEFT, SAFE_TOP + 88, SAFE_RIGHT - SAFE_LEFT)

    teams = item.get("match_result")
    if item.get("fixture_final") and teams and len(teams) == 2:
        # Stay clear of the caption area; keep the score visible across cuts.
        left, right = teams
        score = f"{left['score']}  –  {right['score']}"
        d.rounded_rectangle((SAFE_LEFT, 364, SAFE_RIGHT, 657), 28, fill=(5, 12, 23, 234))
        d.text((501, 508), score, anchor="mm", font=display_font(116), fill=ACCENT)
        for x, team in ((212, left), (790, right)):
            name = str(team.get("abbr") or team["name"]).upper()
            size = 74
            while size > 12 and d.textlength(name, font=display_font(size)) > 240:
                size -= 2
            d.text((x, 508), name, anchor="mm", font=display_font(size), fill="white")

    shown = re.sub(r"[,;:]$", "", chunk.strip())  # a dangling comma reads like a typo on screen
    words = shown.upper().split()
    marks = highlights(shown)
    limit = SAFE_RIGHT - SAFE_LEFT
    size = 150 if hook else 118
    while size > 28:
        fnt = display_font(size)
        lines = layout_words(d, words, fnt, limit)
        if len(lines) <= 3 and all(d.textlength(" ".join(w for w, _ in line), font=fnt) <= limit - 8 for line in lines):
            break
        size -= 4
    fnt = display_font(size)
    lines = layout_words(d, words, fnt, limit)
    line_h = max(int(size * 1.12), fnt.getbbox("ÁÉÍÓÚÑjg")[3] + 6)
    block_h = line_h * len(lines)
    y = int((SAFE_BOTTOM + 760) / 2 - block_h / 2) if not hook else 820
    y = min(y, SAFE_BOTTOM - 142 - block_h)
    question = closing_question(item) if index == count - 1 and count > 1 else ""
    panel_top = None
    if question:
        panel_top = debate_panel(d, question, SAFE_BOTTOM - 48, ACCENT)
        y = max(SAFE_TOP + 110, min(y, panel_top - 36 - block_h))
    if hook:
        tag = tag_for(item)
        opinion = hot_hook(item).upper() if not item.get("short_script") and item.get("video_style") != "youtube" else ""
        if item.get("archive_era"):
            opinion = "ARCHIVO  /  " + item["archive_era"].upper()
        if opinion and d.textlength(opinion, font=ui_font(34)) <= limit - 48:
            tag = opinion
        tw = d.textlength(tag, font=ui_font(34))
        big = retention.cover(item)
        if big:
            cover_block(d, big, y - 40, ACCENT)
        else:
            d.rounded_rectangle((SAFE_LEFT, y - 92, SAFE_LEFT + tw + 44, y - 30), radius=8, fill=ACCENT)
            d.text((SAFE_LEFT + 22, y - 61), tag, font=ui_font(34), fill=INK, anchor="lm")
    k = 0
    for line in lines:
        x = SAFE_LEFT
        for word, _ in line:
            colour = ACCENT if marks[k] else "white"
            d.text((x, y), word, font=fnt, fill=colour, stroke_width=4, stroke_fill=INK)
            x += d.textlength(word + " ", font=fnt)
            k += 1
        y += line_h
    # Progress bar instead of a countdown: rewards watching to the end.
    bar_y = SAFE_BOTTOM - 20
    d.rounded_rectangle((SAFE_LEFT, bar_y, SAFE_RIGHT, bar_y + 8), radius=4, fill=(255, 255, 255, 70))
    d.rounded_rectangle((SAFE_LEFT, bar_y, SAFE_LEFT + (SAFE_RIGHT - SAFE_LEFT) * (index + 1) / count, bar_y + 8), radius=4, fill=ACCENT)
    return layer


def frame(cover, chunk, item, index, count, destination, brand):
    """Composite still of one scene (used for previews and tests)."""
    bg = background(cover, item)
    off = ((bg.width - W) // 2, (bg.height - H) // 2)
    still = bg.crop((off[0], off[1], off[0] + W, off[1] + H)).convert("RGBA")
    still.alpha_composite(text_layer(chunk, item, index, count, brand))
    still.convert("RGB").save(destination)


MOTIONS = ("zoom_in", "pan_right", "zoom_out", "pan_left", "push_up")


def motion_filter(mode: str, frames: int) -> str:
    """zoompan expression on the 1.25x background; ends inside bounds."""
    n = max(1, frames)
    if mode == "zoom_in":
        z, x, y = f"1+0.12*on/{n}", "iw/2-iw/zoom/2", "ih/2-ih/zoom/2"
    elif mode == "zoom_out":
        z, x, y = f"1.12-0.12*on/{n}", "iw/2-iw/zoom/2", "ih/2-ih/zoom/2"
    elif mode == "pan_right":
        z, x, y = "1.06", f"(iw-iw/zoom)*on/{n}", "ih/2-ih/zoom/2"
    elif mode == "pan_left":
        z, x, y = "1.06", f"(iw-iw/zoom)*(1-on/{n})", "ih/2-ih/zoom/2"
    else:
        z, x, y = "1.08", "iw/2-iw/zoom/2", f"(ih-ih/zoom)*(1-on/{n})"
    return f"zoompan=z='{z}':x='{x}':y='{y}':d={n}:s={W}x{H}:fps={FPS}"


# ----------------------------------------------------------------- tts ----

def command(args, timeout=90, input_text=None):
    return subprocess.run(args, input=input_text, text=True, check=True, capture_output=True, timeout=timeout).stdout


def spoken_text(text):
    """Latin American pronunciation overrides; never modify displayed captions."""
    text = re.sub(r"(?<![\w-])(\d{1,2})-(\d{1,2})(?![\w-])", r"\1 a \2", text)
    names = {"PSV": "pe ese ve", "VAR": "var", "FIFA": "fifa", "UEFA": "uefa", "FC": "efe ce"}
    return re.sub(r"\b(?:PSV|VAR|FIFA|UEFA|FC)\b", lambda m: names[m.group(0)], text)


def _edge(text, destination):
    import edge_tts

    async def run():
        mp3 = destination.with_suffix(".mp3")
        settings = dict(rate=os.getenv("REEL_VOICE_RATE", "+15%"))
        # Multilingual: says "Aston Villa" and "Premier League" clearly inside Spanish text.
        speaker = os.getenv("REEL_VOICE", "en-US-AndrewMultilingualNeural")
        try:
            stream = edge_tts.Communicate(text, speaker, boundary="WordBoundary", **settings)
        except TypeError:  # Earlier edge-tts releases defaulted to word timing.
            stream = edge_tts.Communicate(text, speaker, **settings)
        await stream.save(str(mp3), str(destination.with_suffix(".jsonl")))
        return mp3
    for attempt in range(3):
        try:
            mp3 = asyncio.run(asyncio.wait_for(run(), timeout=45))
            break
        except Exception:  # noqa: BLE001 - the service sometimes drops a connection
            if attempt == 2:
                raise  # The offline voices take over.
            time.sleep(2)
    command(["ffmpeg", "-y", "-v", "error", "-i", str(mp3), "-ar", "44100", "-ac", "1", str(destination)])


def _kokoro(text, destination):
    from kokoro_onnx import Kokoro
    import soundfile
    model_dir = Path(os.getenv("KOKORO_DIR", str(Path.home() / ".cache" / "chao-kokoro")))
    engine = getattr(_kokoro, "engine", None)
    if engine is None:
        engine = Kokoro(str(model_dir / "kokoro-v1.0.int8.onnx"), str(model_dir / "voices-v1.0.bin"))
        _kokoro.engine = engine
    samples, rate = engine.create(text, voice=os.getenv("KOKORO_VOICE", "em_alex"),
                                  speed=float(os.getenv("KOKORO_SPEED", "1.20")), lang="es-419")
    soundfile.write(str(destination), samples, rate)


def _piper(text, destination):
    model = os.getenv("PIPER_MODEL", "")
    if not model or not Path(model).is_file() or not shutil.which("piper"):
        raise RuntimeError("Local Spanish voice unavailable")
    command(["piper", "--model", model, "--output_file", str(destination)], input_text=text)
    fast = destination.with_name(destination.stem + "-fast.wav")
    command(["ffmpeg", "-y", "-v", "error", "-i", str(destination), "-af", "atempo=1.23", str(fast)])
    fast.replace(destination)


ENGINES = {"edge": _edge, "kokoro": _kokoro, "piper": _piper}


def tts_order():
    return [e for e in os.getenv("REEL_TTS_ORDER", "edge,kokoro,piper").split(",") if e.strip() in ENGINES]


def tighten(src: Path, dst: Path):
    """Trim only the outer edges of the complete narration."""
    command(["ffmpeg", "-y", "-v", "error", "-i", str(src), "-af",
             "silenceremove=start_periods=1:start_threshold=-42dB:start_silence=0.02,"
             "areverse,silenceremove=start_periods=1:start_threshold=-42dB:start_silence=0.025,areverse,"
             "aresample=44100", "-ac", "1", str(dst)])


def duration_of(path: Path) -> float:
    return float(command(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "default=noprint_wrappers=1:nokey=1", str(path)]).strip())


def voice(text, destination):
    """Retry the entire narration if an engine fails."""
    errors = []
    preferred = getattr(voice, "engine", None)
    for name in ([preferred] if preferred else []) + [n for n in tts_order() if n != preferred]:
        try:
            ENGINES[name](spoken_text(text), Path(destination))
            voice.engine = name
            return name
        except Exception as exc:  # noqa: BLE001 - any engine failure falls through
            errors.append(f"{name}:{type(exc).__name__}")
    raise RuntimeError("No TTS engine available: " + ", ".join(errors))


def word_cuts(chunks, metadata):
    """Map speech offsets to caption starts despite punctuation and score expansion."""
    def letters(value):
        return "".join(c for c in value.casefold() if c.isalnum())

    try:
        words = [json.loads(line) for line in metadata.read_text(encoding="utf-8").splitlines() if line]
        starts, tokens, size = {}, [], 0
        for word in words:
            if word["type"] != "WordBoundary":
                continue
            token = letters(word["text"])
            if token:
                starts[size] = int(word["offset"]) / 10_000_000
                tokens.append(token)
                size += len(token)
        expected = [letters(spoken_text(chunk)) for chunk in chunks]
        if not tokens or "".join(tokens) != "".join(expected):
            return []
        # The outer silence trim retains 20 ms before the first word.
        offset = starts[0] - .02
        cuts, pos = [], 0
        for part in expected[:-1]:
            pos += len(part)
            cuts.append(starts[pos] - offset)
        return cuts
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        return []


def caption_durations(chunks, seconds, cuts):
    bounds = [0., *cuts, seconds]
    if len(cuts) == len(chunks)-1 and all(b-a >= .10 for a,b in zip(bounds, bounds[1:])):
        return [b-a for a,b in zip(bounds, bounds[1:])], "words"
    # Offline voices lack timestamps. Estimate reading cost without breaking speech.
    weights = []
    for chunk in chunks:
        words = spoken_text(chunk).split()
        cost = sum(2 + len(w.strip(".,;:!?¿¡")) for w in words)
        weights.append(cost + (5 if chunk.endswith((".", "?", "!")) else 0))
    return [seconds * w / sum(weights) for w in weights], "estimated"


def narrate_track(chunks, root, short):
    raw, track = root / "raw.wav", root / "voice.wav"
    voice.engine = None
    engine = voice(" ".join(chunks), raw)
    tighten(raw, track)
    total = duration_of(track)
    cuts = word_cuts(chunks, raw.with_suffix(".jsonl")) if engine == "edge" else []
    if short:
        tempo = max(.80, min(1.22, total / max(7.2, min(27.8, total))))
        if abs(tempo - 1) > .001:
            paced = root / "paced.wav"
            command(["ffmpeg", "-y", "-v", "error", "-i", str(track),
                     "-af", f"atempo={tempo}", str(paced)])
            actual = duration_of(paced)
            cuts = [t * actual / total for t in cuts]
            total, track = actual, paced
        if not 7 <= total <= 28:
            raise ValueError("Short outside target length")
    durations, alignment = caption_durations(chunks, total, cuts)
    return track, durations, engine, alignment


# -------------------------------------------------------------- render ----

def scene_photos(item, root, count):
    """Use only additional verified photos of the same subject. Keep credits with the asset."""
    from photo_bank import cached_options, load_bank
    from portraits import photo_attribution, photo_credit_on_image, download_portrait, normalize
    import requests
    primary = item.get("portrait_info") or {}
    subject = normalize(primary.get("subject", ""))
    if not item.get("photo_used") or not subject or count < 2:
        return []
    seen = {primary.get("image_url")}
    selected = []
    for info in cached_options(item, load_bank()):
        url = info.get("image_url")
        if normalize(info.get("subject","")) != subject or not url or url in seen:
            continue
        if not url.startswith("https://upload.wikimedia.org/wikipedia/commons/"):
            continue
        seen.add(url)
        try:
            credit = photo_attribution(info)
            if len(credit) + sum(len(c) for _,c,_ in selected) > 680:
                continue
            path = download_portrait(info, root / f"alternate-{len(seen)}.jpg")
            selected.append((path, credit, photo_credit_on_image(info)))
        except (requests.RequestException, OSError, ValueError):
            pass
        if len(selected) >= min(3,count-1) or len(seen) >= 5:
            break
    return selected


def instagram_mix(track, root, total, arm):
    music = ASSETS.parent / "pulse.mp3"
    out = root / "mix.wav"
    args = ["ffmpeg", "-y", "-v", "error", "-stream_loop", "-1", "-i", str(music)]
    if arm == "voice":
        args += ["-i", str(track), "-filter_complex",
                 "[0:a]volume=-10dB[bed];[1:a]loudnorm=I=-16:TP=-2:LRA=9[vox];"
                 "[vox][bed]amix=inputs=2:duration=first:normalize=0"]
    command(args + ["-t", str(total), "-ar", "44100", "-ac", "2", str(out)])
    return out


def render(item, cover, destination, brand):
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        raise RuntimeError("FFmpeg unavailable")
    chunks = narration(item)
    if len(chunks) < 2:
        raise ValueError("Insufficient narration")
    destination = Path(destination).resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    seed = int(hashlib.sha256(str(item.get("id", "")).encode()).hexdigest()[:4], 16)
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        track, durations, engine, alignment = narrate_track(chunks, root, bool(item.get("short_script")))
        total = sum(durations)
        if not 3 <= total <= 90:
            raise ValueError("Unexpected voice duration")
        arm = item.get("ig_audio") if item.get("video_style") == "instagram" else None
        if arm:
            track = instagram_mix(track, root, total, arm)
        bg_path = root / "bg.png"
        background(cover, item).save(bg_path)
        backgrounds = [bg_path]
        extras = scene_photos(item, root, len(chunks))
        for idx, (photo, _, _) in enumerate(extras):
            path = root / f"bg-{idx}.png"
            background(photo, item).save(path)
            backgrounds.append(path)
        from portraits import photo_credit_on_image
        # Each scene names the author of the photo it shows.
        credits = [photo_credit_on_image(item.get("portrait_info")) if item.get("photo_used") else "",
                   *(line for _, _, line in extras)]
        clips = []
        elapsed = 0.0
        rendered_frames = 0
        for i, (chunk, seconds) in enumerate(zip(chunks, durations)):
            fg = root / f"fg{i}.png"
            text_layer(chunk, item, i, len(chunks), brand, credits[i % len(credits)]).save(fg)
            elapsed += seconds
            frames = max(1, round(elapsed * FPS) - rendered_frames)
            rendered_frames += frames
            mode = MOTIONS[(seed + i) % len(MOTIONS)] if i else "zoom_in"
            mp4 = root / f"s{i}.mp4"
            transition = "" if i == 0 or item.get("short_script") else ",fade=in:st=0:d=0.06:alpha=1"
            offset = "0" if i == 0 else "max(0,20-t*300)"
            graph = (f"[0:v]{motion_filter(mode, frames)},setsar=1[bg];"
                     f"[1:v]format=rgba{transition}[fg];"
                     f"[bg][fg]overlay=x=0:y='{offset}':format=auto,format=yuv420p[v]")
            command(["ffmpeg", "-y", "-v", "error", "-i", str(backgrounds[i % len(backgrounds)]), "-loop", "1", "-i", str(fg),
                     "-filter_complex", graph, "-map", "[v]", "-frames:v", str(frames), "-r", str(FPS),
                     "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-threads", "2", str(mp4)],
                    timeout=180)
            clips.append(mp4)
        (root / "clips.txt").write_text("".join(f"file '{p.name}'\n" for p in clips))
        command(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(root / "clips.txt"),
                 "-i", str(track), "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy",
                 "-af", ("loudnorm=I=-16:TP=-3:LRA=9,aresample=44100,alimiter=limit=0.65:level=0:latency=1" if arm else "loudnorm=I=-14:TP=-1.5:LRA=9"), "-c:a", "aac", "-ar", "44100", "-ac", "2", "-b:a", "160k",
                 "-shortest", "-movflags", "+faststart", str(destination)], timeout=180)
    duration = duration_of(destination)
    if not 3 <= duration <= 90 or destination.stat().st_size > 95_000_000:
        destination.unlink(missing_ok=True)
        raise ValueError("Video outside publishing constraints")
    quality = validate_video(destination)
    quality.update({"tts_engine": engine, "caption_timing": alignment, "continuous_voice": arm != "music", "audio_mode": arm or "narration", "cover": retention.cover(item), "scenes": len(chunks),
                    "caption_bounds_s": [round(sum(durations[:i]), 2) for i in range(len(durations) + 1)]})
    quality["background_count"] = len(backgrounds)
    quality["extra_credits"] = [credit for _,credit,_ in extras if credit]
    item["reel_quality"] = quality
    return destination


# ------------------------------------------------------------------ QA ----

PLATFORM_RULES = {
    # Conservative common denominators of the official upload specs.
    "instagram": {"max_s": 90, "min_s": 3},
    "tiktok": {"max_s": 600, "min_s": 3},
    "youtube_shorts": {"max_s": 60, "min_s": 3},
}


def probe(path):
    return json.loads(command(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)]))


def audio_levels(path):
    result = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(path), "-vn", "-af",
                             "volumedetect,silencedetect=n=-42dB:d=0.15", "-f", "null", "-"],
                            capture_output=True, text=True, check=True, timeout=90)
    mean = re.search(r"mean_volume:\s*(-?\d+(?:\.\d+)?) dB", result.stderr)
    peak = re.search(r"max_volume:\s*(-?\d+(?:\.\d+)?) dB", result.stderr)
    silences = [float(x) for x in re.findall(r"silence_duration:\s*(\d+(?:\.\d+)?)", result.stderr)]
    return (float(mean.group(1)) if mean else None, float(peak.group(1)) if peak else None, silences)


def platform_compatibility(info: dict) -> dict:
    video = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), {})
    audio = next((s for s in info.get("streams", []) if s.get("codec_type") == "audio"), {})
    duration = float(info.get("format", {}).get("duration") or 0)
    base = (video.get("codec_name") == "h264" and video.get("pix_fmt") == "yuv420p"
            and (video.get("width"), video.get("height")) == (W, H)
            and audio.get("codec_name") == "aac")
    return {name: bool(base and rule["min_s"] <= duration <= rule["max_s"])
            for name, rule in PLATFORM_RULES.items()}


def validate_video(path):
    """Reject wrong geometry, missing/silent/clipped/gappy audio and static video."""
    info = probe(path)
    streams = info.get("streams", [])
    video = next((x for x in streams if x.get("codec_type") == "video"), {})
    audio = next((x for x in streams if x.get("codec_type") == "audio"), {})
    duration = float(info["format"]["duration"])
    if (video.get("width"), video.get("height")) != (W, H) or audio.get("codec_name") != "aac":
        raise ValueError("Reel missing vertical video or AAC narration")
    if video.get("codec_name") != "h264" or video.get("pix_fmt") != "yuv420p":
        raise ValueError("Reel must be H.264 yuv420p")
    if float(audio.get("duration") or 0) < duration - 0.6 or not 3 <= duration <= 90:
        raise ValueError("Reel audio is truncated")
    mean, peak, silences = audio_levels(path)
    if mean is None or mean < -40:
        raise ValueError("Reel narration is silent")
    if peak is not None and peak > -0.1:
        raise ValueError("Reel audio clips")
    if silences and max(silences) > 1.2:
        raise ValueError("Reel has a long pause in narration")
    # The picture must visibly change across the video (captions + motion).
    with tempfile.TemporaryDirectory() as tmp:
        for i, t in enumerate((duration * 0.15, duration * 0.55, duration * 0.85)):
            command(["ffmpeg", "-y", "-v", "error", "-ss", str(t), "-i", str(path), "-frames:v", "1",
                     "-vf", "scale=270:480", str(Path(tmp) / f"{i}.png")])
        from PIL import ImageChops, ImageStat
        with Image.open(Path(tmp) / "0.png") as a, Image.open(Path(tmp) / "1.png") as b, Image.open(Path(tmp) / "2.png") as c:
            if max(sum(ImageStat.Stat(ImageChops.difference(a.convert("RGB"), x.convert("RGB"))).mean) / 3 for x in (b, c)) < 2:
                raise ValueError("Reel scenes do not change")
    compat = platform_compatibility(info)
    if not compat["instagram"]:
        raise ValueError("Reel fails Instagram upload spec")
    return {"version": QUALITY_VERSION, "duration": round(duration, 2), "mean_db": mean, "peak_db": peak,
            "longest_pause_s": round(max(silences), 2) if silences else 0.0,
            "in_target_12_25s": 12 <= duration <= 25, "platforms": compat}
