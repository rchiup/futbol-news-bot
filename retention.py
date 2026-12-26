"""Video structure for retention. Reorders and trims validated copy, never adds facts.

YouTube Studio, 27/11 to 24/12/2026: 72% of viewers swiped away from the
Shorts, thumbnail CTR was 1.6% and the average view lasted about 5 seconds.
So every video now follows four rules:

1. The first sentence delivers what the title promises, naming the protagonist.
2. The debate question comes second, so there is something pending.
3. Sentences that carry no new information are cut from the voice track.
4. No goodbye line: it ends on the last fact and the replay starts clean.

The first frame doubles as the cover: at most three words, readable without the title.
"""
import re
import unicodedata
from difflib import SequenceMatcher

import copy_lint
import key_facts
from platform_strategy import _SOCIAL_TOPICS, SENSITIVE, facts, headline, hot_hook
from quality_gate import lead_person, names_person

# Stored with each story so growth reports can compare it with earlier videos.
SCRIPT_VERSION = "retention-1"

QUALIFIER = re.compile(r"\b(?:según|\w+[aei]rían?|podrían?|habrían?|rumor\w*|posibles?|"
                       r"negocia\w*|trascendi\w*|reportes?|versiones)\b", re.I)
SOBER = re.compile(r"\b(?:acus\w*|racis\w*|delito|violencia|menor|suicid\w*|sanci[oó]n|enferm\w*|salud|"
                   r"investig\w*|v[ií]ctima|deten\w*|detien\w*|robo|falleci\w*)\b", re.I)
_MOOD = r"(?:\w+\s+){0,3}(?:expectativas?|debates?|discusi[oó]n|pol[eé]mica|ilusi[oó]n|pasi[oó]n|tensi[oó]n|tensiones)"
_STIR = r"(?:aviv|aliment|reaviv|gener|despert|provoc)"
# Whole sentences about "the debate" or the outlet, with no fact of their own.
EMPTY = re.compile(
    r"^\([^)]{2,45}\)\.?$"
    r"|^la (?:informaci[oó]n|noticia) fue (?:difundida|publicada|revelada) por\b"
    r"|^(?:\S+\s+){1,4}" + _STIR + r"\w*\s+" + _MOOD + r"\b(?!.*\bporque\b)", re.I)
# ", avivando la expectativa de la hinchada." at the end of a useful sentence.
TAIL = re.compile(
    r",\s+(?:" + _STIR + r"ando\s+" + _MOOD
    + r"|(?:mostrando|demostrando|reflejando) su (?:pasi[oó]n|calidad|compromiso))\b[^,.;\d]*(?=\.$)", re.I)


def _names_and_figures(text):
    """Capitalised words (not the sentence opener) and numbers, without accents."""
    plain = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    found = set()
    for sentence in re.split(r"(?<=[.!?])\s+", plain):
        for i, word in enumerate(re.findall(r"[\w-]+", sentence)):
            if word[0].isdigit() or (i and word[0].isupper() and len(word) > 2):
                found.add(word.lower())
    return found


def trim(sentences):
    """Cut sentences and endings that say nothing new. The opening always stays."""
    kept = []
    for i, sentence in enumerate(sentences):
        shorter = TAIL.sub("", sentence)
        if not _names_and_figures(sentence) - _names_and_figures(shorter):
            sentence = shorter
        if i and EMPTY.search(sentence):
            credit = sentence.startswith("(") or "fue " in sentence[:35]
            rumor = QUALIFIER.search(" ".join(sentences))
            known = _names_and_figures(" ".join(kept))
            # An outlet credit goes, unless the story is a rumor that depends on it.
            if (credit and not rumor) or (not credit and not _names_and_figures(sentence) - known):
                continue
        kept.append(sentence)
    return kept


def opening(item, sentences):
    """Start on the title's promise without saying the same thing twice."""
    title, first = headline(item), sentences[0]
    if key_facts.social_dispute(item):
        return sentences
    if not 4 <= len(title.split()) <= 13 or re.search(r"[?…]|\.\.\.", title) or SENSITIVE.search(title + " " + first):
        return sentences
    if QUALIFIER.search(first) and not QUALIFIER.search(title):
        return sentences  # The title alone would sound more certain than the story.
    if SequenceMatcher(None, title.casefold(), first.casefold()).ratio() >= .65:
        return sentences
    lead = lead_person(item)
    unnamed = lead and names_person(title, lead) and not names_person(first, lead)
    ours, theirs = _names_and_figures("x " + title), _names_and_figures("x " + first)
    adds = ours != theirs or len(first.split()) > 18
    if first.casefold().startswith(title.rstrip(".!").casefold()) or not (unnamed or adds):
        return sentences
    return [title.rstrip(".!") + ".", *sentences]


def script(item, raw):
    """Voice track for one network. Falls back to the original copy when in doubt."""
    if not raw or item.get("archive_era"):
        return raw
    hook = hot_hook(item)
    body = raw.removeprefix(hook).strip().removesuffix(hook).strip() if hook else raw
    sentences = facts({"caption": body})
    if not sentences:
        return raw
    if not item.get("match_result"):
        sentences = trim(sentences)
        # video_script may already open with the headline.
        if len(sentences) > 1 and sentences[0].rstrip(".") == headline(item).rstrip(".!?"):
            sentences = sentences[1:]
        sentences = opening(item, sentences)
    # Instagram shows the question as a vote on its last scene instead.
    ask = (hook.endswith("?") and len(hook.split()) <= 11 and "?" not in body
           and item.get("video_style") != "instagram"
           and not SENSITIVE.search(headline(item) + " " + body) and not SOBER.search(headline(item) + " " + body))
    if ask:
        sentences.insert(1, hook)
    result = " ".join(sentences)
    if key_facts.error(item, result) and not key_facts.error(item, raw):
        return raw
    return result


# ---------------------------------------------------------------- cover ----

def _plain(text):
    return "".join(c for c in unicodedata.normalize("NFKD", str(text or "").casefold()) if not unicodedata.combining(c))


def cover_error(cover, title, caption):
    """The model may propose the cover; it must be short and use words from the approved copy."""
    words = re.findall(r"[\w-]+", _plain(cover))
    copy = set(re.findall(r"[\w-]+", _plain(title + " " + caption)))
    if not 1 <= len(words) <= 3 or len(cover) > 26 or re.search(r"[?¿!¡#@\"“”]|https?:", cover):
        return "length"
    if any(w not in copy for w in words):
        return "not_in_copy"
    if "polemica" in words:
        return "too_vague"
    if len(words) == 1 and not words[0].isdigit() and len(words[0]) < 4:
        return "too_vague"
    # Three words cannot carry "podría" or "según", so rumors and sober stories use the name.
    if QUALIFIER.search(title + " " + caption) or SENSITIVE.search(title + " " + caption) or SOBER.search(title + " " + caption):
        return "needs_context"
    return "cut" if copy_lint.DANGLING.search(cover.strip()) else ""


FIGURE = re.compile(r"\b\d{1,2}[-–]\d{1,2}\b|\b(?:USD |£|€|\$)?\d[\d.,]*\s+(?:millones|años|goles|puntos|partidos|fechas|títulos|meses)\b", re.I)


def cover(item):
    """At most three words for the first frame, or nothing."""
    if item.get("match_result") or item.get("archive_era"):
        return ""
    title, caption = headline(item), str(item.get("caption") or "")
    proposed = str(item.get("cover_text") or "").strip(" .")
    # Checked again here because the owner can edit the copy after drafting.
    if proposed and not cover_error(proposed, title, caption):
        return proposed
    figure = FIGURE.search(title)
    if figure and len(figure.group().split()) <= 3:
        return figure.group()
    entities = item.get("visual_entities") or {}
    names = [(0, item.get("visual_subject")), *((1, n) for n in entities.get("personas") or []),
             *((2, n) for n in entities.get("clubes") or [])]
    # Protagonist, then people, then clubs, by full name or by the part the title uses ("Moyes").
    found = []
    for rank, name in names:
        if not isinstance(name, str) or not name.strip():
            continue
        words = name.split()
        for option in ([name] if len(words) <= 3 else []) + [words[-1], words[0]]:
            match = re.search(r"\b" + re.escape(_plain(option)) + r"\b", _plain(title))
            if match and len(option) > 3:
                found.append((rank, match.start(), option))
                break
    if found:
        return min(found)[2]
    # Drafts often come without entities: use the club or star the title names first.
    hits = [m for pattern in _SOCIAL_TOPICS.values()
            for m in [re.search(r"\b(?:" + pattern + r")\b", _plain(title))] if m]
    if hits and len(_plain(title)) == len(title):
        first = min(hits, key=lambda m: m.start())
        return title[first.start():first.end()]
    return ""
