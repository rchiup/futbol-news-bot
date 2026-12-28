"""Keep names the source never mentions out of a post.

A feed that only says "el entrenador del City" invites the model to fill in the
name from memory, and its memory is out of date. A person can be named only when
the title, summary or article names them.
"""
import re
from urllib.parse import unquote, urlsplit

from quality_gate import norm

# Famous names models recall on their own. The people the model itself lists are added by the caller.
FAMOUS = (
    "Pep Guardiola", "Jürgen Klopp", "Enzo Maresca", "Andoni Iraola", "Arne Slot", "Mikel Arteta", "Carlo Ancelotti",
    "Xabi Alonso", "Hansi Flick", "Luis Enrique", "José Mourinho", "Diego Simeone", "Zinedine Zidane", "Rúben Amorim",
    "Erik ten Hag", "Thomas Tuchel", "Mauricio Pochettino", "Antonio Conte", "Massimiliano Allegri", "Vincent Kompany",
    "Unai Emery", "Roberto De Zerbi", "Didier Deschamps", "Julian Nagelsmann", "Lionel Scaloni", "Marcelo Gallardo",
    "Marcelo Bielsa", "Ricardo Gareca", "Gustavo Alfaro", "Sebastián Beccacece", "Fernando Gago",
    "Miguel Ángel Russo", "Claudio Úbeda", "Rodolfo Arruabarrena", "Eduardo Coudet", "Martín Demichelis",
    "Gustavo Costas", "Jorge Almirón", "Gustavo Quinteros", "Ronald Koeman",
    "Lionel Messi", "Cristiano Ronaldo", "Kylian Mbappé", "Erling Haaland", "Juan Román Riquelme",
)
NICKNAMES = {"pep": "guardiola", "mou": "mourinho", "cr7": "ronaldo", "cristiano": "ronaldo", "poch": "pochettino", "lio": "messi", "leo": "messi", "cholo": "simeone",
             "muneco": "gallardo", "roman": "riquelme", "vasco": "arruabarrena", "carletto": "ancelotti",
             "tata": "martino", "chacho": "coudet", "dibu": "martinez", "kun": "aguero", "apache": "tevez"}
# Copy that uses these alone clearly means the person; the rest are also ordinary words.
UNAMBIGUOUS = {"pep", "mou", "cr7", "carletto"}
WORD = re.compile(r"[^\W\d_][\w'’-]*")


def surnames(people):
    found = set()
    for person in people:
        parts = norm(person).split() if isinstance(person, str) else []
        if len(parts) >= 2 and len(parts[-1]) >= 4:
            found.add(parts[-1])
    return found


def invented_person(headline, caption, source, people=()):
    """The first person named in the copy but nowhere in the source, or an empty string."""
    given = set(norm(source).split())
    given.update(NICKNAMES[w] for w in list(given) if w in NICKNAMES)
    known = surnames([*FAMOUS, *people])
    for text in (headline, caption):
        for sentence in re.split(r"(?<=[.!?:;,])\s+", str(text or "")):
            words = [(m.group(), norm(m.group())) for m in WORD.finditer(sentence)]
            for i, (raw, word) in enumerate(words):
                if not raw[0].isupper() or word in given:
                    continue
                if word in UNAMBIGUOUS:
                    if NICKNAMES[word] not in given:
                        return raw
                    continue
                if word not in known:
                    continue
                # "Odegaard" in the source supports "Martin Odegaard" in the copy, and "LeBron" supports "LeBron James".
                beside = [words[j] for j in (i - 1, i + 1) if 0 <= j < len(words)]
                if any(r[0].isupper() and w in given for r, w in beside):
                    continue
                return raw
    return ""


def link_words(item):
    """Words of the publisher's own link. Olé hides the player in the title but
    writes it there: botafogo-estudiantes-gaston-benedetti-refuerzo-..."""
    slug = unquote(urlsplit(str(item.get("source_url") or "")).path).rstrip("/").rsplit("/", 1)[-1]
    return " ".join(w for w in re.split(r"[-_.]", slug) if len(w) > 1 and w.isalpha() and w.islower() and w != "html")


# Two capitalised words that start like this are a club, a cup or a place.
NOT_A_PERSON = set("""la el los las san santa santos copa serie liga real atletico athletic manchester river boca racing
independiente estudiantes argentinos defensa inter internacional borussia bayern paris premier champions europa mundial
estadio recopa supercopa torneo clausura apertura primera segunda formula gran grand union deportivo universidad colo
newcastle tottenham west crystal aston nottingham sporting club nueva buenos rosario velez newell gimnasia central
seleccion fifa uefa conmebol monumental bombonera ciudad estados costa arabia corea hull leeds sky red globe
rb ac as juegos eliminatorias libertadores sudamericana argentina brasil chile ole juniors plate united city
madrid munich academia balon oro nations league cup""".split())
PAIR = re.compile(r"\b([A-ZÁÉÍÓÚÑ][\w'’-]+)((?: (?:de(?= (?:Paul|Jong|Ligt|Bruyne|Arrascaeta|Gea))|di|van|der|da|dos))?(?: [A-ZÁÉÍÓÚÑ][\w'’-]+)+)")


def full_names(text, clubs=()):
    """Names and surnames written in a text, leaving out clubs, cups and places."""
    skip = NOT_A_PERSON | {w for c in clubs or () if isinstance(c, str) for w in norm(c).split()}
    return [m.group() for m in PAIR.finditer(str(text or "")) if not skip & set(norm(m.group()).split())]


_ROLE = (r"(?:ex ?)?(?:jugador|futbolista|finalista|campeon(?! de(?!l mundo))|delantero|defensor|zaguero|lateral|arquero|portero|"
         r"mediocampista|volante|extremo|goleador|refuerzo|fichaje|figura|estrella|juvenil|piloto|tenista)")
_ADJ = r"(?:(?:nuev[oa]|primer|segund[oa]|gran|joven|otr[oa]|ex|flamante) )*"
_ANONYMOUS = re.compile(
    rf"^(?:un |una )?{_ADJ}{_ROLE}\b(?! (?:menos|mas|cada)\b)"
    rf"|\b(?:un|una|otro|otra|a|al|su|primer|nuevo) {_ADJ}{_ROLE}\b(?! (?:menos|mas|cada)\b)"
    rf"|\b(?:incorpor\w+|fich\w+|cierra|cerro|sum[ao]|present\w+|confirm\w+|anunci\w+|contrat\w+|asegur\w+) {_ADJ}{_ROLE}\b")
# A coach may stay as "el DT del City" (his name is the one models get wrong). "River busca un delantero" has nobody to name yet.
_WANTED = re.compile(rf"\b(?:defin\w+|busca\w*|necesita\w*|precisa\w*|quiere\w*|falta\w*|sin|por)(?: (?:sumar|fichar|traer|incorporar|contratar))?(?: a)?(?: un| una| otro)? {_ADJ}{_ROLE}\b")


def hidden_protagonist(item):
    """True when the cover speaks of "un refuerzo" or "un exfinalista" and nobody says who it is."""
    if (item.get("match_result") or item.get("archive_era") or item.get("manual_requested") or item.get("text_before_owner_edit")
            or item.get("llm_provider") in {"manual_verified", "verified_archive"}):
        return False
    headline = str(item.get("headline") or "")
    if not _ANONYMOUS.search(_WANTED.sub(" ", norm(headline))):
        return False
    visible = headline + ". " + re.split(r"(?<=[.!?])\s+", str(item.get("caption") or ""), maxsplit=1)[0]
    named = item.get("visual_entities") or {}
    words = set(norm(visible).split())
    if any(norm(p).split() and norm(p).split()[-1] in words for p in named.get("personas") or [] if isinstance(p, str)):
        return False
    return not full_names(visible, named.get("clubes"))


def error(item):
    """The same check for a finished story. Text written or reviewed by the owner is trusted."""
    if (item.get("match_result") or item.get("text_before_owner_edit") or item.get("manual_requested")
            or item.get("llm_provider") in {"manual_verified", "verified_archive"} or not item.get("ai_generated_at")):
        return ""
    source = " ".join(str(item.get(k) or "") for k in ("title", "description", "article_context")) + " " + link_words(item)
    return "unsourced_person" if invented_person(item.get("headline"), item.get("caption"), source) else ""
