"""Deterministic copy-editing for model drafts: fix what is safe, reject what is wrong.

Two jobs, no network and no LLM:
- tidy(): mechanical fixes that never change meaning (spacing, doubled words,
  inverted question marks, Spain-only vocabulary, known mistranslations).
- lint_error(): reasons to reject a draft (unnamed protagonist, broken
  punctuation, a headline cut mid-phrase, or polemic wording the source
  does not support).
"""
from __future__ import annotations

import re
import unicodedata


def _plain(text: str) -> str:
    text = unicodedata.normalize("NFKD", str(text or "").lower())
    return "".join(c for c in text if not unicodedata.combining(c))


_DETERMINERS = {"la": "el", "una": "un", "esta": "este", "esa": "ese", "aquella": "aquel", "nuestra": "nuestro",
                "toda la": "todo el", "las": "los", "unas": "unos", "estas": "estos", "esas": "esos"}


def _plantel(match):
    """plantilla is feminine, plantel masculine: move the article with it."""
    det = (match.group(1) or "")
    plural = match.group(0).lower().endswith("s") and not match.group(0).lower().endswith("plantilla")
    noun = "planteles" if plural else "plantel"
    if not det:
        return noun
    swapped = _DETERMINERS.get(det.lower(), det)
    if det[0].isupper():
        swapped = swapped[0].upper() + swapped[1:]
    return swapped + " " + noun


# Rioplatense football vocabulary. Proper nouns such as "Balón de Oro" are left alone.
VOCABULARY = (
    (r"\bporter(o|os|a|as)\b", lambda m: "arquer" + m.group(1)),
    (r"\bafici[oó]n\b", lambda m: "hinchada"),
    (r"\b(?:(la|una|esta|esa|aquella|nuestra|toda la|las|unas|estas|esas)\s+)?plantillas?\b", lambda m: _plantel(m)),
    (r"\bm[ií]ster\b", lambda m: "DT"),
    (r"\bequipaci[oó]n\b", lambda m: "camiseta"),
    (r"\bset pieces?\b", lambda m: "pelota parada"),
    (r"\bclean sheets\b", lambda m: "vallas invictas"),
    (r"\bclean sheet\b", lambda m: "valla invicta"),
    (r"\bel Big Six\b", lambda m: "los seis grandes de la Premier"),
)
# English leftovers that must never reach a Spanish post.
# Lowercase only: media names such as "The Athletic" are legitimate attributions.
ENGLISH = re.compile(r"\b(?:the|and|with|against|after|before|manager|head coach|striker|goalkeeper|sacked|"
                     r"transfer window|stoppage time|own goal|shoot-?out|booking|equaliser|equalizer)\b")
# Calques seen in real drafts that no fan would say. Headline only, kept short on purpose.
TRANSLATED = re.compile(r"\b(?:recibe(?:n)? respuesta|bajo presi[oó]n de .{2,40} por|infructuos[oa]s?|top (?:four|six)|error grosero|"
                        r"advierte (?:batacazo|bombazo|papel[oó]n))\b", re.I)
# Never right in Spanish, wherever they appear.
CALQUE = re.compile(r"\b(?:(?:hacer|cumplir|hace|hizo|con|en) los b[aá]sicos|burlear\w*|enterrar (?:oportunidades|ocasiones|chances)|"
                    r"romper el banco)\b", re.I)
UNNAMED = re.compile(
    r"^(?:el |la |un |una )?(?:ex(?:-| )?(?:xeneize|millonario|jugador|futbolista|delantero|arquero|dt|entrenador|crack|figura)"
    r"|exjugador|exfutbolista|un exjugador|el delantero|el arquero|el defensor|el volante|el dt|el entrenador|el t[eé]cnico|el crack|la figura)\b",
    re.I)
DANGLING = re.compile(r"\b(?:y|e|o|u|de|del|en|a|al|con|por|para|tras|que|ante|sin|su|sus|el|la|los|las|un|una)$", re.I)

# Polemic words must be earned by the source. (pattern in copy, evidence in source)
HYPE = (
    ("baile", r"\bbaile\b", None),
    ("goleada", r"\b(?:goleada|gole[oó]|golearon)\b", None),
    ("humillacion", r"\bhumill\w*", None),
    ("escandalo", r"\besc[aá]ndalo\w*", r"scandal|escandal|irregular|denunci|investig|polemic|controvers|fraud|amana"),
    ("furia", r"\b(?:furia|furios\w*|enfurec\w*|estall[oó]|explot[oó])\b",
     r"furious|fuming|angry|anger|rage|fury|blast|slam|lash|rant|furia|furios|bronca|enoj|enfurec|estall|explot|indign|durisim|harsh|scathing|tirade"),
    ("bronca", r"\b(?:bronca|se calent[oó])\b",
     r"furious|fuming|angry|anger|rage|fury|blast|slam|lash|rant|furia|furios|bronca|enoj|enfurec|estall|explot|calent|indign|criti|cuestion|apunt|quej|reclam|protest"),
    ("crisis", r"\bcrisis\b", r"crisis|winless|without a win|sin ganar|losing (?:run|streak)|racha negativa|derrotas? consecutiv|tercera derrota|cuarta derrota|consecutive (?:defeat|loss)|straight (?:defeat|loss)|bajo presion|under pressure|en duda|ultimatum|renunci|despid|sacked"),
    ("batacazo", r"\bbatacazo\b", r"upset|shock|stun|giant|sorpres|batacazo|historic|historica|historico|underdog|nadie esperaba"),
    # "Golpe durísimo de Arsenal: aprueba un fichaje" says nothing. Someone has to receive the blow.
    ("golpe", r"\bgolpe dur[ií]simo de\b", r"$^"),
    ("papelon", r"\bpapel[oó]n\b", r"defeat|lost|lose|beaten|thrash|humiliat|blunder|howler|error|derrota|perdi|cayo|cae |goleado|papelon|vergüenza|verguenza|ridicul|eliminad|eliminated|knocked out|fracaso"),
    ("renuncia", r"\brenunci\w*", r"resign|quit|step(?:s|ped)? down|renunci|dimit"),
    ("silbidos", r"\b(?:silb\w*|abuche\w*)", r"boo|jeer|whistl|silb|abuche|insult"),
)
# A batacazo is the small side beating the big one. "Shock transfer" in an English
# source is not one, so the sentence itself has to tell a result.
UPSET = re.compile(r"\b\d{1,2}\s*[-–]\s*\d{1,2}\b|\b(?:gan[oóa]|vencio|vence|derroto|derrota|elimin\w*|perdio|pierde|cayo|cae|"
                   r"empat\w*|igualo|bajo a|dejo afuera|busca|suena|va por|quiere)\b")
SCORE = re.compile(r"\b(\d{1,2})\s*[-–]\s*(\d{1,2})\b")


def tidy(text: str, source: str = "") -> str:
    """Safe, meaning-preserving fixes."""
    value = " ".join(str(text or "").split())
    value = re.sub(r"\s+([,.;:!?…])", r"\1", value)
    value = re.sub(r"([,;:])(?=[A-Za-zÁÉÍÓÚÑáéíóúñ¿¡])", r"\1 ", value)
    value = re.sub(r"(?<=\w)\.(?=(?:[A-ZÁÉÍÓÚÑ][a-záéíóúñ]|[¿¡]))", ". ", value)
    # "el el", "El el", "que que" — the repeat must be lowercase, so "Colo Colo" survives.
    value = re.sub(r"\b(\w{2,})\s+(\w{2,})\b",
                   lambda m: m.group(1) if m.group(2).islower() and m.group(1).lower() == m.group(2) else m.group(0), value)
    for pattern, repl in VOCABULARY:
        value = re.sub(pattern, repl, value, flags=re.I)
    if re.search(r"handball|handled|hand ball|\bmano\b", _plain(source)):
        value = re.sub(r"\bmanej[oó]\b", "hizo mano", value)
        value = re.sub(r"\bmaneja\b", "hace mano", value)
    # Add the opening ¿ / ¡ Spanish requires.
    parts = re.split(r"(?<=[.!?…])\s+", value)
    fixed = []
    for part in parts:
        if part.endswith("?") and "¿" not in part:
            start = max(part.rfind(": ") + 2 if ": " in part else 0, 0)
            part = part[:start] + "¿" + part[start:]
        if part.endswith("!") and "¡" not in part:
            part = "¡" + part
        if part and part[0].islower():
            part = part[0].upper() + part[1:]
        fixed.append(part)
    return " ".join(fixed).strip()


def _balanced(text: str) -> bool:
    pairs = (("¿", "?"), ("¡", "!"), ("(", ")"), ("“", "”"), ("«", "»"))
    if any(text.count(a) != text.count(b) for a, b in pairs):
        return False
    return text.count('"') % 2 == 0


def _margin(source: str) -> int:
    best = 0
    for a, b in SCORE.findall(source):
        best = max(best, abs(int(a) - int(b)))
    return best


def hype_error(headline: str, caption: str, source: str) -> str:
    copy = _plain(headline + " " + caption)
    raw = _plain(source)
    for name, pattern, evidence in HYPE:
        if not re.search(pattern, copy):
            continue
        if re.search(pattern, raw):
            continue  # The source itself uses the word.
        if name == "batacazo" and not all(
                UPSET.search(part) for part in [_plain(headline), *re.split(r"(?<=[.!?])\s+", _plain(caption))]
                if "batacazo" in part):
            return "unsupported_batacazo"
        if name in {"baile", "goleada", "humillacion"}:
            if _margin(raw) >= 3 or re.search(r"thrash|hammer|\brout|demolish|golea|goleada|thump|humiliat", raw):
                continue
            return "unsupported_" + name
        if evidence and re.search(evidence, raw):
            continue
        if name == "papelon" and _margin(raw) >= 2:
            continue
        return "unsupported_" + name
    return ""


def translated(headline, caption) -> bool:
    return bool(TRANSLATED.search(str(headline or "")) or CALQUE.search(f"{headline or ''} {caption or ''}"))


def nickname_as_club(headline, caption, source) -> bool:
    """"El equipo del Vasco Arruabarrena" is Boca. Drafts kept sending players to "Vasco"."""
    copy, raw = _plain(f"{headline or ''}. {caption or ''}"), _plain(source)
    if not re.search(r"\bvasco\b", copy) or "da gama" in raw or not re.search(r"\bboca\b|arruabarrena", raw):
        return False
    return "arruabarrena" not in copy or bool(re.search(r"\b(?:tecnico|entrenador|dt) del vasco\b", copy))


def lint_error(headline: str, caption: str, source: str = "", people=()) -> str:
    """A reason to reject the draft, or an empty string."""
    if not _balanced(headline) or not _balanced(caption):
        return "unbalanced_punctuation"
    named = [p for p in people if p and _plain(str(p).split()[-1]) in _plain(headline)]
    if UNNAMED.search(headline.strip()) and not named:
        return "unnamed_protagonist"
    if DANGLING.search(headline.strip().rstrip(".!?…")) or headline.rstrip().endswith((",", ":", ";", "…", "...")):
        return "headline_cut_mid_phrase"
    if caption.rstrip().endswith(("...", "…", ",", ":")):
        return "caption_cut_mid_phrase"
    if len(ENGLISH.findall(headline)) >= 1 or len(ENGLISH.findall(caption)) >= 2:
        return "english_leftover"
    if translated(headline, caption):
        return "translated_phrase"
    if nickname_as_club(headline, caption, source):
        return "nickname_as_club"
    return hype_error(headline, caption, source)
