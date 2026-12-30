"""Which shirt a photo shows, and whether it suits the story.

Club news wants the player's current club, national-team news the national side.
Teams come from Wikidata with their dates and the club from the story itself,
never from a model's memory.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

from portraits import normalize, WIKIDATA_API, _get_json

NATIONAL = re.compile(
    r"\b(?:national (?:football |soccer )?team|seleccion(?:es)?|selecao|fifa world cup|world cup (?:qualif\w*|20\d\d)|20\d\d world cup|"
    r"copa america|uefa euro|euro 20\d\d|eurocopa|nations league|gold cup|confederations? cup|usmnt|uswnt|"
    r"international friendl\w*|mundial|eliminatorias|albiceleste|scaloneta)\b")
CLUB_WORLD_CUP = re.compile(r"\b(?:fifa )?(?:club world cup|mundial de clubes|world cup of clubs)\b")
COUNTRIES = ("argentina|brazil|brasil|chile|uruguay|paraguay|peru|bolivia|colombia|ecuador|venezuela|mexico|usa|canada|"
             "england|inglaterra|scotland|wales|ireland|france|francia|spain|espana|germany|alemania|italy|italia|portugal|"
             "netherlands|belgium|belgica|croatia|serbia|switzerland|austria|poland|sweden|suecia|norway|noruega|denmark|greece|"
             "turkey|ukraine|russia|czech republic|hungary|romania|romaina|slovakia|slovenia|albania|morocco|senegal|cote d ivoire|"
             "ivory coast|ghana|nigeria|cameroon|egypt|tunisia|algeria|south africa|japan|south korea|australia|iran|"
             "saudi arabia|qatar|panama|costa rica|jamaica|honduras|haiti|new zealand")
COUNTRY_MATCH = re.compile(rf"\b(?:{COUNTRIES})\b(?: \w+)?(?: v| vs| versus| x)?(?: \d+)?(?: \d+)? (?:{COUNTRIES})\b")
SHORT_NAMES = {"manchester united": ("man utd", "man united"), "manchester city": ("man city",), "river plate": ("river",),
               "boca juniors": ("boca",), "paris saint germain": ("psg",), "inter milan": ("inter",),
               "bayern munich": ("bayern",), "tottenham hotspur": ("tottenham", "spurs"), "borussia dortmund": ("dortmund",),
               "newcastle united": ("newcastle",), "west ham united": ("west ham",)}
FILLER = re.compile(r"\b(?:fc|f c|afc|a f c|cf|c f|cd|sc|ac|club|football|futbol|de futbol)\b")
VAGUE = {"united", "city", "real", "club", "atletico", "athletic", "manchester", "racing", "sporting", "deportivo", "independiente"}


def _has(words, text):
    return bool(words) and bool(re.search(rf"(?<!\w){re.escape(words)}(?!\w)", text))


def _month(snak, last=False):
    try:
        year, month = re.match(r"\+(\d{4})-(\d\d)", snak[0]["datavalue"]["value"]["time"]).groups()
    except (KeyError, IndexError, TypeError, AttributeError):
        return ""
    return f"{year}-{month if month != '00' else ('12' if last else '01')}"


def teams_from_claims(claims, session):
    """Clubs and national sides of a player or coach, with the months they started and left."""
    found = []
    for prop, role in (("P54", "player"), ("P6087", "coach")):
        for claim in claims.get(prop, []):
            qid = (((claim.get("mainsnak") or {}).get("datavalue") or {}).get("value") or {}).get("id")
            if not qid or claim.get("rank") == "deprecated":
                continue
            dates = claim.get("qualifiers") or {}
            row = {"qid": qid, "role": role, "from": _month(dates.get("P580")), "to": _month(dates.get("P582"), last=True)}
            if row["from"] or row["to"]:
                found.append(row)
    found = [t for t in sorted(found, key=lambda t: t["from"] or t["to"], reverse=True) if not t["to"] or t["to"] >= "2008"][:12]
    if not found:
        return []
    names = _get_json(session, WIKIDATA_API, {"action": "wbgetentities", "ids": "|".join(dict.fromkeys(t["qid"] for t in found)),
                                              "props": "labels", "languages": "en|es"}).get("entities", {})
    teams = []
    for team in found:
        labels = [normalize(v.get("value", "")) for v in ((names.get(team.pop("qid")) or {}).get("labels") or {}).values()]
        short = list(dict.fromkeys(" ".join(FILLER.sub(" ", label).split()) or label for label in labels))
        if short:
            national = any(re.search(r"\b(?:national|seleccion)\b", label) for label in labels)
            teams.append({**team, "names": short, "national": national})
    return teams


def _named(team, text, clubs=()):
    for name in team["names"]:
        if any(_has(n, text) for n in (name, *SHORT_NAMES.get(name, ()))):
            return True
        # The story says "Talleres", Wikidata "Talleres de Córdoba".
        if any(len(c) >= 4 and c not in VAGUE and _has(c, name) for c in clubs):
            return True
    return False


def _is_national(text):
    text = CLUB_WORLD_CUP.sub(" ", text)
    return bool(NATIONAL.search(text) or COUNTRY_MATCH.search(text))


def worn(photo, teams):
    """("national", []), ("club", possible teams), or ("unknown", []); and whether the file itself names the club."""
    text = normalize(str(photo.get("commons_filename") or "").rsplit(".", 1)[0]) + " " + str(photo.get("scene") or "")
    if _is_national(text):
        return "national", [], True
    clubs = [t for t in teams if not t["national"]]
    named = [t for t in clubs if _named(t, text)]
    taken = str(photo.get("taken_on") or "")
    if taken:
        then = [t for t in clubs if (not t["from"] or t["from"] <= taken) and (not t["to"] or taken <= t["to"])]
        both = [t for t in then if t in named]
        if both or then:
            return "club", both or then, bool(both)
    elif photo.get("taken"):
        year = str(photo["taken"])
        then = [t for t in clubs if (t["from"] or "0") <= year + "-12" and (t["to"] or "9") >= year + "-01"]
        if len({t["names"][0] for t in then}) == 1:
            return "club", then, then[0] in named
    return ("club", named, True) if named else ("unknown", [], False)


def suits(photo, item, teams=None):
    """How well the shirt fits the story: 3 right one, 1 no known shirt, 0 last resort (national side in club news, a past club).
    None when it shows a club the story is not about."""
    if item.get("sport", "FUTBOL") != "FUTBOL" or photo.get("entity_kind") == "club":
        return 1
    teams = teams if teams is not None else photo.get("teams") or []
    headline = normalize(" ".join(str(item.get(k) or "") for k in ("title", "headline")))
    story = headline + " " + normalize(str(item.get("description") or ""))
    entities = item.get("visual_entities") or {}
    mentioned = [normalize(c) for c in (entities.get("clubes") or []) if isinstance(c, str)]
    clubs = [t for t in teams if not t["national"]]
    now = datetime.now(timezone.utc).strftime("%Y-%m")
    current = {t["names"][0] for t in clubs if (not t["to"] or t["to"] > now) and (t["from"] or "0") <= now}
    in_story = {t["names"][0] for t in clubs if _named(t, story, mentioned)}
    transfer = item.get("category") == "FICHAJES"
    kind, possible, certain = worn(photo, teams)
    shirt = {t["names"][0] for t in possible}
    if kind == "unknown":
        return 1
    if item.get("category") == "SELECCIONES" or (_is_national(headline) and not in_story):
        return 3 if kind == "national" else 0 if shirt & current else None
    if kind == "national":
        return 0
    if shirt & current and (transfer or shirt & in_story or not (in_story or mentioned)):
        return 3
    if shirt & in_story and not current & in_story:
        return 3 if not transfer else 0
    if transfer and shirt & in_story:
        return 0  # Just signed: often the only free photo is from the club they leave.
    if not certain and all(t["role"] == "coach" for t in possible):
        return 0  # Only the date says so, and coaches wear plain clothes.
    return None
