"""Keep names the source never mentions out of a post.

A feed that only says "el entrenador del City" invites the model to fill in the
name from memory, and its memory is out of date. A person can be named only when
the title, summary or article names them.
"""
import re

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


def error(item):
    """The same check for a finished story. Text written or reviewed by the owner is trusted."""
    if (item.get("match_result") or item.get("text_before_owner_edit") or item.get("manual_requested")
            or item.get("llm_provider") in {"manual_verified", "verified_archive"} or not item.get("ai_generated_at")):
        return ""
    source = " ".join(str(item.get(k) or "") for k in ("title", "description", "article_context"))
    return "unsourced_person" if invented_person(item.get("headline"), item.get("caption"), source) else ""
