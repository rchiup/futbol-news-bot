"""Platform-native packaging of already validated sports facts. No new factual claims."""
import hashlib
import social_learning
import key_facts
import re
from difflib import SequenceMatcher
from growth import norm, promotion
from quality_gate import lead_person, names_person

DEBATE = re.compile(r"\b(?:VAR|árbitr\w*|penal\w*|polémic\w*|expuls\w*|tarjeta roja|sanci[oó]n|fichaje|traspaso|renovaci[oó]n|derrota|empate|rivalidad)\b", re.I)
SENSITIVE = re.compile(r"\b(?:muerte|fallec\w*|lesi[oó]n\w*|lesionad\w*|dopaje|doping|denuncia\w*|accidente|tragedia|agresi[oó]n|hospital\w*|cirug[ií]a|abus\w*)\b",re.I)

def public_copy(text):
    """Keep attributed reporting and image rights, omit standalone outlet labels."""
    text = re.sub(r"(?im)^[ \t]*(?:fuentes?|source|datos)\s*[:·-][^\n]*", "", str(text or ""))
    return re.sub(r"(?i)\s+(?:Datos: ESPN\.?|Fuentes: Sofascore y TennisLive\.?)(?=\s|$)", "", text).strip()


def clean(text):
    return " ".join(re.sub(r"https?://\S+|[@#]\w+", "", public_copy(text)).split())

def headline(item):
    return clean(item.get("headline") or item.get("title"))

def facts(item):
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", clean(item.get("caption"))) if s.strip()]

def debate_question(item):
    """Fallback for refereeing rows. Reads the headline only: a word deep in the
    caption used to attach a question about something the cover did not say."""
    if key_facts.social_dispute(item) or item.get("match_result"):
        return ""
    h = headline(item)
    text = h + " " + clean(item.get("caption"))
    if SENSITIVE.search(text) or re.search(r"¿[^?]+\?", text):
        return ""
    if re.search(r"\bVAR\b", h):
        return "¿Bien cobrado o se equivocó el VAR?"
    if (re.search(r"\b(?:árbitr\w*|arbitraje|penal|expuls\w*|tarjeta roja)\b", h, re.I)
            and re.search(r"\b(?:pol[eé]mic\w*|discutid\w*|cuestion\w*|critic\w*|reclam\w*|anul\w*|insólit\w*)\b", h, re.I)):
        return "¿Bien cobrado o se equivocó el árbitro?"
    return ""

def variant(item):
    return "headline_hook" if int(hashlib.sha256(str(item.get("id","")).encode()).hexdigest()[:8],16)%2==0 else "fact_hook"

def video_script(item):
    # The hook is sourced from the validated headline or first factual sentence.
    if item.get("archive_era"):
        return clean(item["caption"]) + " " + item["archive_question"]
    h=headline(item)
    fs=facts(item)
    if item.get("fixture_final") and item.get("match_result"):
        # Keep the data credit in the description, outside the voice track.
        spoken = []
        for x in fs:
            if x.startswith("Final de partido en "):
                continue
            if x == headline(item) + ".":
                x = result_sentence(item)
            elif x.startswith("Goles: "):
                x = goals_sentence(x)
            if x != "Datos: ESPN.":
                spoken.append(x)
        return " ".join(spoken)
    if not fs:
        return h
    first=fs[0]
    use_headline=(variant(item)=="headline_hook" or bool(DEBATE.search(h)) or bool(item.get("fixture_final"))) and 4<=len(h.split())<=15 and not SENSITIVE.search(h+" "+first) and SequenceMatcher(None,h.casefold(),first.casefold()).ratio()<.65
    lead = lead_person(item)
    if lead and not names_person(first, lead) and names_person(h, lead):
        use_headline = True
    if SequenceMatcher(None,h.casefold(),first.casefold()).ratio() >= .80:
        use_headline = False
    # Avoid narrating the same opening twice when the lead expands the headline.
    if h and first.casefold().startswith(h.rstrip(".!?").casefold() + " "):
        use_headline = False
    return " ".join(([h.rstrip(".!?") + "."] if use_headline else []) + fs)


def instagram_caption(item, caption):
    caption = public_copy(caption)
    hook = hot_hook(item)
    if hook and item.get("match_question") and item["match_question"] in caption:
        caption = caption.replace(item["match_question"], "").strip()
    if item.get("archive_era") and hook and "?" not in caption:
        return caption + "\n\n" + hook
    if hook and "?" not in caption:
        return caption.rstrip() + "\n\n" + hook
    question=debate_question(item)
    if question and question not in caption:
        return caption.rstrip()+"\n\n"+question
    return caption

def crosspost_caption(item, caption, platform):
    caption = public_copy(caption)
    if platform == "youtube" and item.get("headline"):
        return searchable_caption(item,caption,platform,4900)
    if platform!="tiktok" or not item.get("headline"):
        return caption
    h=headline(item)
    # Search-friendly entities rather than generic #FYP. Preserve attribution.
    tags=" ".join("#"+t for t in search_tags(item,"tiktok") if "#"+t not in caption)
    # Keep the searchable fact and all photo credits, without repeating the headline.
    first = clean(caption).split(". ", 1)[0]
    overlap = SequenceMatcher(None, h.casefold(), first.casefold()).ratio()
    prefix=h.rstrip(".!?")+".\n\n" if not item.get("match_result") and overlap < .60 and len(caption.split()) < 45 and h.casefold() not in caption[:len(h)+8].casefold() else ""
    hook = hot_hook(item)
    if hook and item.get("match_question") and item["match_question"] in caption:
        caption = caption.replace(item["match_question"], "").strip()
    if item.get("archive_era"):
        return caption.rstrip() + "\n\n" + hook + ("\n\n" + tags if tags else "")
    if hook and "?" not in caption:
        if item.get("fixture_final"):
            return hook + "\n\n" + caption.rstrip() + ("\n\n" + tags if tags else "")
        return caption.rstrip() + "\n\n" + hook + ("\n\n" + tags if tags else "")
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
    # Keep the searchable name and result visible before mobile truncation.
    if len(title) > 100:
        title = title[:99].rsplit(" ", 1)[0] + "…"
    return title


# Questions a fan would ask out loud, tried in order against the headline only.
# Each trigger describes the event itself, never a loose keyword: "deja a Chelsea
# 3-1" is not a departure and "analiza la derrota" is not a defeat.
# Two short sides joined by "o" become the vote panel (graphics.debate_options).
_CLUB_OR_NAME = r"(?-i:[A-ZÁÉÍÓÚÑ])\w*"
MARKET_QUESTIONS = (
    (r"(?:descarta|rechaza|se niega a|no (?:quiere|piensa|va a)|no)\b.{0,25}\b(?:vend\w* a|ceder a|ofertas? (?:de|por))", "¿Hacen bien o lo venderías?"),
    (r"pide \S+ (?:millones|M)\b", "¿Lo vale o están locos?"),
    (r"(?:vendi[oó]|vende) a(?:l)? (?:su |" + _CLUB_OR_NAME + r")", "¿Buen negocio o lo regalaron?"),
    (r"(?:vender|vender[aá]|vender[ií]a) a(?:l)? (?:su |" + _CLUB_OR_NAME + r")|escucha(?:r[aá]|r[ií]a)? ofertas", "¿Lo venderías o se queda?"),
    (r"(?:descarta|desiste|no fichar[aá]|se baja)\b.{0,45}\b(?:fichaj\w*|fichar\w*|traspaso|refuerzo)|no fichar[aá]|descarta a .{3,40}\bfichaje", "¿Hacen bien o se van a arrepentir?"),
    (r"no (?:se )?(?:va a )?renovar\w*|decide no renovar", ""),
    (r"renueva|renov[oó]", "¿Se lo ganó o era hora de cambiar?"),
    (r"(?<!se )(?:fich[oó]|incorpor[aó]|contrató) a|cierra (?:el fichaje|un refuerzo|refuerzo)|presenta .{0,20}refuerzo|nuevo refuerzo|fichaje r[eé]cord|fichaje millonario", "¿Refuerzazo o plata tirada?"),
    (r"(?:busca|quiere|negocia|apunta|acelera|prioriza|insiste|insistirá|prepara|avanza|trabaja|sondea|pregunta|ofrece|podr[ií]a|puede|ficharía)\b.{0,30}\b(?:fichar\w*|fichaje de|pr[eé]stamo|cesi[oó]n|oferta\w*|millones)"
     r"|(?:busca|quiere|apunta|sondea|negocia) (?:a|por) " + _CLUB_OR_NAME + r"|fichar[ií]a a", "¿Lo traerías o ni regalado?"),
    (r"se va de|se marcha de|abandona " + _CLUB_OR_NAME + r"|anuncia (?:su )?salida|(?:su|busca) salida(?! en\b)|quiere (?:irse|salir)|deja(?:r[aá]|r[ií]a)? " + _CLUB_OR_NAME
     + r"|dejar " + _CLUB_OR_NAME, "¿Duele o ya era hora?"),
)
STORY_QUESTIONS = (
    (r"(?:nuevo )?(?:sponsor|patrocinador|auspiciador)", "¿En qué debería invertir el club el dinero del acuerdo?"),
    (r"papel[oó]n", "¿Papelón o exageran?"),
    (r"batacazo", "¿Lo ganó el chico o lo perdió el grande?"),
    (r"esc[aá]ndalo", "¿Escándalo o están exagerando?"),
    (r"crisis econ[oó]mica", ""),
    (r"crisis", "¿Crisis en serio o exageran?"),
    (r"(?:critica|cuestiona|apunta contra|apunt[oó] contra|se queja|reclama|estall[oó] contra)\b.{0,20}\b(?:arbitraje|[aá]rbitro)", "¿Error arbitral o excusa barata?"),
    (r"(?:bronca|furia) de|furios[oa]|se calent[oó]|explot[oó] contra|estall[oó]|enfurece|indignad[oa]", "¿Tiene razón o armó un show?"),
    (r"apunt[oó] contra|apunta contra|le respondi[oó]|se cruz[oó]|cruce entre", "¿De qué lado estás?"),
    (r"penal(?:ti)? (?:polémico|discutido|cuestionado)", "¿Era penal o lo regalaron?"),
    (r"critic(?:a|ó)|cuestion(?:a|ó)|arremet(?:e|ió)|culp(?:a|ó) a", "¿Tiene razón o se pasó?"),
    (r"(?:asegur|afirm|promet)(?:a|e|ó|ió) que", "¿Le creés o es puro verso?"),
    (r"remontada|remont[oó]", "¿La ganaron ellos o la regaló el rival?"),
    (r"gole[oó]|aplast[oó]|humill[aó]", "¿Fue un baile o el rival no existió?"),
    (r"(?<!se )qued(?:a|ó) (?:eliminad[oa]|a?fuera de)", "¿Es un fracaso o exageramos?"),
    (r"(?:es|fue) expulsad[oa]", "¿Era roja o exageró el árbitro?"),
    (r"golazo|chilena espectacular", "¿Gol del año o exageramos?"),
    (r"despid(?:e|ió) a(?:l)?|destituy(?:e|ó)|ech(?:a|ó) a(?:l)?", "¿Era culpa del DT o de los dirigentes?"),
    (r"(?:se coron(?:a|ó)|sal(?:e|ió)) campe[oó]n|gan(?:a|ó) el t[ií]tulo", "¿Título merecido o con suerte?"),
    (r"nuevo capit[aá]n|ser[aá] (?:el )?capit[aá]n|cinta de capit[aá]n", "¿Merece la cinta o había otro?"),
    (r"ser[aá] titular", "¿Lo pondrías o va al banco?"),
    (r"(?:empat|igual)(?:a|ó) (?:\d+-\d+|ante|con)", "¿Punto ganado o dos perdidos?"),
)
DEFEAT = re.compile(r"\b(?:perdi[oó]|pierde|cay[oó]|cae) (?:\d+-\d+ )?(?:ante|contra|con|en (?:semis|semifinal\w*|la final|cuartos|octavos|casa|su cancha))\b", re.I)


def _ask(table, text):
    for pattern, question in table:
        if re.search(r"\b(?:" + pattern + r")(?!\w)", text, re.I):
            return question
    return None


def hot_hook(item):
    """Editorial opinion only. Never invent a score, culprit or outcome."""
    if item.get("archive_era"):
        return item.get("archive_question","")
    h = headline(item)
    if key_facts.social_dispute(item):
        return ""
    text = h + " " + clean(item.get("caption"))
    if SENSITIVE.search(text) or re.search(
            r"\b(?:acus\w*|racis\w*|delito|violencia|menor|suicid\w*|suspensi[oó]n|sanci[oó]n|enferm\w*|salud|investig\w*|victima|víctima|por ser mujer|discrimin\w*|machis\w*|desigualdad)\b", text, re.I):
        return ""
    if re.search(r"\b(?:mansi[oó]n|casa|propiedad|departamento|residencia)\b", h, re.I):
        return ""  # Selling a house is not a transfer.
    if re.search(r"\bhace \d+ años\b", h, re.I):
        return ""  # An anniversary is not today's news.
    teams = item.get("match_result")
    if teams:
        if not item.get("fixture_final") or len(teams) != 2 or not all(
                isinstance(t, dict) and isinstance(t.get("score"), int) for t in teams):
            return ""
        a, b = teams
        if "penales" in text.lower():
            return "¿Los penales son mérito o lotería?"
        margin = abs(a["score"] - b["score"])
        if not margin:
            return "¿Partidazo o desastre de las defensas?" if a["score"] >= 2 else "¿A quién le sirve más el empate?"
        winner, loser = ((a, b) if a["score"] > b["score"] else (b, a))
        winner, loser = winner.get("name"), loser.get("name")
        if not winner or not loser:
            return ""
        if margin >= 3:
            return f"¿Papelón de {loser} o baile de {winner}?"
        return f"¿Ganó bien {winner} o la sacó barata?" if margin == 1 else f"¿Fue superior {winner} o engaña el resultado?"
    market = _ask(MARKET_QUESTIONS, h)
    if market is not None:
        if re.search(r"\b(?:femenin\w*|jugadora|futbolista inglesa|NWSL|WSL)\b", text, re.I):
            market = market.replace("¿Lo ", "¿La ").replace(" lo ", " la ").replace("regalado", "regalada")
        return market
    if re.search(r"\b(?:podría|sería|rumor\w*|habría|posible|interés|negocia\w*)\b", text, re.I):
        return ""  # Nothing happened yet, so there is no outcome to judge.
    if re.search(r"\b(?:suplente|al banco)\b", h, re.I):
        return "¿Castigo justo o error del DT?"
    if re.search(r"\bracha de (?:\w+ )?victorias\b", h, re.I):
        return "¿Qué pesa más en esta racha, el técnico o los jugadores?"
    if re.search(r"\b(?:leyendas|ídolos)\b", h, re.I):
        club = re.search(r"\b(?:River|Boca|Colo Colo|Universidad de Chile)\b", h, re.I)
        if club:
            return f"¿Qué ídolo de {club.group()} te habría gustado ver en cancha?"
    if re.search(r"día (?:mundial )?del hincha de boca", text, re.I):
        return "¿Qué partido te hizo hincha de Boca?"
    if re.search(r"hinchas de River", text, re.I) and re.search(r"equipo ideal|once ideal|11 más votado", text, re.I):
        return "¿A quién pondrías sí o sí de titular en River?"
    question = _ask(STORY_QUESTIONS, h)
    if question is not None:
        return question
    if DEFEAT.search(h) and str(item.get("sport") or "FUTBOL").upper() == "FUTBOL":
        return "¿Culpa del DT o de los jugadores?"
    return debate_question(item)


LEAGUE_SPOKEN = {"Premier League": "la Premier League", "La Liga": "La Liga", "Serie A": "la Serie A",
                 "Ligue 1": "la Ligue 1", "Brasileirão": "el Brasileirão"}


def result_sentence(item):
    """Say who won. "Aston Villa 2 a 5 Liverpool" read aloud sounds like a Villa win."""
    a, b = item["match_result"]
    league = clean(item.get("competition_label"))
    league = LEAGUE_SPOKEN.get(league) or (f"la {league}" if league else "")
    where = f" en {league}" if league else ""
    if a["score"] == b["score"]:
        joint = "e" if re.match(r"h?i(?![aeou])", norm(b["name"])) else "y"
        return f"{a['name']} {joint} {b['name']} empataron {a['score']}-{b['score']}{where}."
    winner, loser = (a, b) if a["score"] > b["score"] else (b, a)
    verb = "goleó" if winner["score"] - loser["score"] >= 3 else "le ganó"
    return f"{winner['name']} {verb} {winner['score']}-{loser['score']} a {loser['name']}{where}."


def goals_sentence(text):
    """"Raphinha 1', Raphinha 5'" becomes "Goles: Raphinha al 1 y al 5."."""
    scorers = {}
    for goal in text.removeprefix("Goles: ").rstrip(".").split(", "):
        match = re.fullmatch(r"(.+?) (\d+)'(?:\+(\d+)'?)?", goal)
        if not match:
            return text
        name, minute, extra = match.groups()
        scorers.setdefault(name, []).append("en el descuento" if extra else f"al {minute}")
    lines = []
    for name, times in scorers.items():
        lines.append(name + " " + (", ".join(times[:-1]) + " y " if times[1:] else "") + times[-1])
    return "Goles: " + "; ".join(lines) + "."


def tiktok_script(item):
    """Use complete sentences. Keep qualifications, avoid cut-off quotes."""
    hook = hot_hook(item)
    if item.get("archive_era"):
        return clean(item["caption"])
    if not hook and SENSITIVE.search(headline(item)+" "+clean(item.get("caption"))):
        return ""
    if item.get("fixture_final"):
        fact = result_sentence(item)
        if "Se definió por penales" in clean(item.get("caption")):
            fact += " Se definió por penales."
    else:
        sentences = facts(item)
        if not sentences:
            return ""
        fact = sentences[0]
        # Preserve the name in the first seconds when the body opens with a nickname.
        title = headline(item)
        protagonist = lead_person(item)
        if (protagonist and names_person(title, protagonist) and not names_person(fact, protagonist)
                and 4 <= len(title.split()) <= 13 and not title.endswith(("?", "..."))
                and len((title + " " + fact).split()) <= 38
                and not re.search(r"\b(según|habría|podría|sería|rumor|estaría)\b", fact, re.I)):
            fact = title.rstrip(".!") + ". " + fact
        for sentence in sentences[1:]:
            if len((fact + " " + sentence).split()) > 55:
                break
            fact += " " + sentence
        if len(fact.split()) > 65 or fact.endswith("..."):
            return ""
        qualifier = r"\b(?:podría|sería|rumor\w*|habría|posible|según|negocia\w*)\b"
        if re.search(qualifier, headline(item)+" "+sentences[0], re.I) and not re.search(qualifier, fact, re.I):
            return ""
    if key_facts.error(item, fact):
        return ""
    script = fact
    if social_learning.section(item) in ("Mercado de pases", "El dato", "Cara a cara", "El once"):
        hook = ""
    if hook and "?" not in fact and len((fact+" "+hook).split()) <= 48:
        script = fact + " " + hook if item.get("fixture_final") or ". " in fact else hook + " " + fact
    return script if script.count('"') % 2 == 0 and script.count("“") == script.count("”") else ""


# Canonicalize aliases before ranking so e.g. Messi and Lionel Messi share a slot.
_SOCIAL_TOPICS = {
    "LamineYamal": "lamine yamal|yamal", "Messi": "lionel messi|leo messi|messi",
    "CristianoRonaldo": "cristiano ronaldo|cr7", "Mbappe": "kylian mbappe|mbappe",
    "Vinicius": "vinicius junior|vinicius jr|vinicius", "Haaland": "erling haaland|haaland",
    "ColoColo": "colo[ -]colo", "UdeChile": "universidad de chile|u de chile",
    "Cruzados": "universidad catolica de chile", "LaRoja": "la roja|seleccion chilena",
    "BocaJuniors": "boca juniors|boca", "RiverPlate": "river plate|river",
    "RealMadrid": "real madrid", "FCBarcelona": "fc barcelona|barcelona|barca",
    "ManUnited": "manchester united|man united", "ManCity": "manchester city|man city",
    "Liverpool": "liverpool", "Arsenal": "arsenal", "Chelsea": "chelsea",
    "PSG": "paris saint-germain|psg", "InterMiami": "inter miami",
    "CopaAmerica": "copa america", "CopaChile": "copa chile",
    "Libertadores": "copa libertadores|libertadores", "Sudamericana": "copa sudamericana",
    "ChampionsLeague": "champions league|uefa champions league",
    "PremierLeague": "premier league", "LaLiga": "laliga", "MLS": "mls",
}


def social_labels(item, title, body):
    tags = promotion(dict(item, title=title, description=body), registry={})["hashtags"]
    topics = dict(_SOCIAL_TOPICS)
    if re.search(r"\b(?:copa america|mundial)\b", norm(title)) and "copa chile" not in norm(title):
        topics["Chile"] = "chile"
    aliases = {alias.replace(" ", "").replace("-", ""): tag
               for tag, pattern in topics.items() for alias in pattern.split("|") if "[" not in alias}
    ranked = []
    for text in (title, body):
        story = norm(text)
        hits = []
        for tag, pattern in topics.items():
            match = re.search(r"\b(?:" + pattern + r")\b", story)
            if match:
                hits.append((match.start(), tag))
        ranked.extend(tag for _, tag in sorted(hits))
    for tag in tags[1:]:
        canonical = aliases.get(tag.lower(), tag)
        if canonical.lower() not in {t.lower() for t in ranked}:
            ranked.append(canonical)
    return list(dict.fromkeys(ranked)) or tags[:1]


def social_text(item, twitter=False):
    """Prefer complete, attributed sentences from the approved copy."""
    title = headline(item)
    source = " ".join(str(item.get("source") or "").split())
    body = clean(item.get("caption"))
    if not title or re.search(r"@|https?://", source) or (not twitter and not body):
        return ""
    if item.get("fixture_final"):
        title = "FINAL · " + title
        if item.get("competition_label"):
            title += " | " + clean(item["competition_label"])
        if "Se definió por penales" in body:
            title += " (penales)"
    if item.get("match_question"):
        body = body.replace(item["match_question"], "").strip()
    question = hot_hook(item)
    labels = search_tags(item, "twitter" if twitter else "threads")
    if twitter:
        options = [title]
        if not item.get("fixture_final"):
            parts = facts(item)
            for size in (1, 2):
                detail = " ".join(parts[:size])
                if (detail.endswith((".", "!")) and not detail.endswith("...")
                        and not detail.count('"') % 2 and detail.count("“") == detail.count("”")
                        and not re.search(r"Fuente:|Datos:|[¿?]", detail)
                        and SequenceMatcher(None, title.casefold(), detail.casefold()).ratio() < .78):
                    options.insert(0, title + "\n\n" + detail)
                    # The lead can stand alone when it already contains the title.
                    if detail.casefold().startswith(title.rstrip(".!?").casefold() + " "):
                        options[0] = detail
    else:
        options = [body]
        if (not item.get("fixture_final") and title.casefold() not in body.casefold()
                and SequenceMatcher(None, title.casefold(), facts(item)[0].casefold()).ratio() < .65):
            options.insert(0, title + "\n\n" + body)
        if len(body) > 415 and not item.get("fixture_final"):
            # Keep the complete lead and as much context as fits before tags.
            parts = facts(item)
            for n in range(len(parts)-1, 0, -1):
                excerpt = " ".join(parts[:n])
                if excerpt.endswith((".", "!")) and not excerpt.endswith("...") and not excerpt.count('"') % 2 and excerpt.count("“")==excerpt.count("”"):
                    options.append(excerpt)
    # Preserve a complete explanation before considering a question.
    for text in options:
        if key_facts.error(item, text):
            continue
        for with_question in (True, False):
            if twitter and with_question and question and len(options) > 1 and text == title:
                continue
            hook = question if with_question and "?" not in text else ""
            for count in range(min(len(labels), 2 if twitter else 1), 0, -1):
                suffix = " ".join("#" + tag for tag in labels[:count])
                result = "\n\n".join(filter(None, (text, hook, suffix)))
                size = sum(1 if ord(c) <= 0x10ff else 2 for c in result) if twitter else len(result)
                if size <= (280 if twitter else 500):
                    return result
    return ""


def discussion_text(item, caption=None):
    if caption is None:
        return social_text(item)
    body = public_copy(caption)
    if body:
        body = searchable_caption(item,body,"facebook",1900)
    if not body:
        return ""
    question = hot_hook(item)
    if item.get("match_question") and question:
        body = body.replace(item["match_question"], "").strip()
    # Facebook shows the story first. Keep attribution as the final paragraph.
    if question and "?" not in body:
        parts = re.split(r"\s+(?=Foto:|Foto de archivo|Crédito:|Fuente:|Datos:)|\n\n", body, maxsplit=1)
        return "\n\n".join([parts[0], question, *parts[1:]])
    return body


def search_tags(row, network):
    """Only tags grounded in the public title or body, never in the ad plan."""
    h, body = headline(row), clean(row.get("caption"))
    labels = social_labels(row,h,body)
    limit = {"instagram":5,"facebook":2,"youtube":3,"twitter":2,"threads":1,"tiktok":3}[network]
    if network in ("instagram","tiktok"):
        labels = labels[:limit-1] + promotion(row,registry={})["hashtags"][:1]
    return list(dict.fromkeys(labels))[:limit]


def search_plan(queue, weekly):
    """Organic search candidates for review. No ad account or write endpoint."""
    from collections import Counter
    plan = {}
    for network in social_learning.NETWORKS:
        counts = Counter()
        weights = weekly.get(network,{}).get("social_model",{}).get("coefficients",{})
        published = [r for r in queue if (r.get("instagram_media_id") if network=="instagram"
                     else any(r.get(p+"_"+network+"_status") in ("published","sent") for p in ("buffer","direct","zernio")))
                     and not r.get("quality_hold") and r.get("headline")]
        published.sort(key=lambda r:str(r.get("posted_at" if network=="instagram" else network+"_attempt_at") or ""))
        for row in published[-60:]:
            if SENSITIVE.search(headline(row)):
                continue
            for tag in search_tags(row,network):
                if tag in ("Futbol","Deportes","F1","NBA","Golf","Tenis"):
                    continue
                term=re.sub(r"(?<=[a-z])(?=[A-Z])"," ",tag)
                counts[term+" "+social_learning.section(row).lower()] += 1+social_learning.prediction(row,weights)
        plan[network]=[dict(query=k,score=round(v,2)) for k,v in counts.most_common(12)]
    return dict(budget_clp=0, enabled=False, mode="research_only", candidates=plan)


def searchable_caption(row, body, network, limit):
    tags = [t for t in search_tags(row,network) if t not in ("Futbol","Deportes","Tenis","Golf")
            and "#"+t.lower() not in body.lower()]
    if not tags:
        return body
    parts = re.split(r"\s+(?=Foto:|Foto de archivo|Crédito:|📷|Datos:)",body,maxsplit=1)
    result="\n\n".join([parts[0]," ".join("#"+t for t in tags),*parts[1:]])
    return result if len(result)<=limit else body
