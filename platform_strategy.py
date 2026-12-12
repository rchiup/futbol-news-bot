"""Platform-native packaging of already validated sports facts. No new factual claims."""
import hashlib
import re
from difflib import SequenceMatcher
from growth import promotion
from quality_gate import lead_person, names_person

DEBATE = re.compile(r"\b(?:VAR|árbitr\w*|penal\w*|polémic\w*|expuls\w*|tarjeta roja|sanci[oó]n|fichaje|traspaso|renovaci[oó]n|derrota|empate|rivalidad)\b", re.I)
SENSITIVE = re.compile(r"\b(?:muerte|fallec\w*|lesi[oó]n\w*|lesionad\w*|dopaje|doping|denuncia\w*|accidente|tragedia|agresi[oó]n|hospital\w*|cirug[ií]a|abus\w*)\b",re.I)

def clean(text):
    return " ".join(re.sub(r"https?://\S+|[@#]\w+", "", str(text or "")).split())

def headline(item):
    return clean(item.get("headline") or item.get("title"))

def facts(item):
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", clean(item.get("caption"))) if s.strip()]

def debate_question(item):
    text=headline(item)+" "+clean(item.get("caption"))
    if SENSITIVE.search(text) or re.search(r"¿[^?]+\?",text):
        return ""
    if item.get("match_result"):
        return ""
    if re.search(r"\b(?:critica|cuestiona)\b.*\barbitraje\b", headline(item), re.I):
        return "¿Qué jugada le da la razón y cuál le discutirías?"
    if re.search(r"\b(?:VAR|árbitr\w*|penal\w*|expuls\w*|tarjeta roja)\b",text,re.I):
        return "¿Decisión justa o un error que condiciona el partido?"
    if re.search(r"\brenov(?:aci[oó]n|ó|ar)\b", text, re.I):
        return "¿Por cuántas temporadas le renovarías?"
    if re.search(r"\b(?:fichaje|traspaso)\b",text,re.I):
        return "¿Refuerzo de verdad o una apuesta que no vale la pena?"
    if re.search(r"\b(?:despid\w*|destit\w*|crisis|renuncia|desped\w*)\b",headline(item),re.I):
        return "¿La responsabilidad es del entrenador o de la dirigencia?"
    if re.search(r"\b(?:derrota|empate|cae|pierde|igual[oó]|golead\w*|elimin\w*)\b",headline(item),re.I):
        return "¿Mérito del rival o fracaso propio?"
    if re.search(r"\b(?:critica\w*|cuestiona\w*|rechaza\w*|polem\w*|polém\w*)\b",headline(item),re.I):
        return "¿Tiene razón o se equivoca en su postura?"
    return ""

def variant(item):
    return "headline_hook" if int(hashlib.sha256(str(item.get("id","")).encode()).hexdigest()[:8],16)%2==0 else "fact_hook"

def video_script(item):
    # The hook is sourced from the validated headline or first factual sentence.
    h=headline(item)
    fs=facts(item)
    if item.get("fixture_final") and item.get("match_result"):
        # Keep the data credit in the description, outside the voice track.
        return " ".join(x for x in fs if x != "Datos: ESPN.")
    if not fs:
        return h
    first=fs[0]
    use_headline=(variant(item)=="headline_hook" or bool(DEBATE.search(h)) or bool(item.get("fixture_final"))) and 4<=len(h.split())<=15 and not SENSITIVE.search(h+" "+first) and SequenceMatcher(None,h.casefold(),first.casefold()).ratio()<.65
    lead = lead_person(item)
    if lead and not names_person(first, lead) and names_person(h, lead):
        use_headline = True
    if SequenceMatcher(None,h.casefold(),first.casefold()).ratio() >= .80:
        use_headline = False
    return " ".join(([h.rstrip(".!?") + "."] if use_headline else []) + fs)


def instagram_caption(item, caption):
    # Add discussion only when the underlying story supports a real decision.
    question=debate_question(item)
    if question and question not in caption:
        return caption.rstrip()+"\n\n"+question
    return caption

def crosspost_caption(item, caption, platform):
    if platform!="tiktok" or not item.get("headline"):
        return caption
    h=headline(item)
    # Search-friendly entities rather than generic #FYP. Preserve attribution.
    tags=" ".join("#"+t for t in promotion(item)["hashtags"][:3] if "#"+t not in caption)
    first = clean(caption).split(". ", 1)[0]
    overlap = SequenceMatcher(None, h.casefold(), first.casefold()).ratio()
    prefix=h.rstrip(".!?")+".\n\n" if not item.get("match_result") and overlap < .60 and len(caption.split()) < 45 and h.casefold() not in caption[:len(h)+8].casefold() else ""
    question=debate_question(item)
    return prefix+caption.rstrip()+("\n\n"+question if question and question not in caption else "")+("\n\n"+tags if tags else "")

def carousel_detail(item):
    if item.get("match_result") or SENSITIVE.search(headline(item)+" "+clean(item.get("caption"))):
        return ""
    fs=facts(item)
    if len(fs)<2 or not DEBATE.search(headline(item)+" "+clean(item.get("caption"))):
        return ""
    detail=" ".join(fs[1:])
    return detail if 30<=len(detail)<=115 and detail[-1] in ".!?" else ""


def youtube_title(item):
    title = headline(item) or "Noticias deportivas"
    league = clean(item.get("competition_label"))
    if item.get("fixture_final") and league and len(title + league) <= 97:
        title += " | " + league
    if len(title) > 100:
        title = title[:99].rsplit(" ", 1)[0] + "…"
    return title
