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
    text=headline(item)+" "+clean(item.get("caption"))
    if SENSITIVE.search(text) or re.search(r"¿[^?]+\?",text):
        return ""
    if item.get("match_result"):
        return ""
    if re.search(r"\b(?:critica|cuestiona)\b.*\barbitraje\b", headline(item), re.I):
        return "¿Qué jugada le da la razón y cuál le discutirías?"
    if re.search(r"\b(?:por penales|en penales|tanda de penales|desde los doce pasos)\b", text, re.I):
        return ""
    if re.search(r"\b(?:VAR|árbitr\w*|penal\w*|expuls\w*|tarjeta roja)\b",text,re.I):
        return "¿Decisión justa o un error que condiciona el partido?"
    if re.search(r"\brenov(?:aci[oó]n|ó|ar)\b", text, re.I):
        return "¿Por cuántas temporadas le renovarías?"
    if re.search(r"\b(?:fichaje|traspaso)\b",text,re.I):
        return "¿Refuerzo de verdad o una apuesta que no vale la pena?"
    if re.search(r"\b(?:partido de despedida|despedida de|homenaje a)\b", text, re.I):
        return ""
    if re.search(r"\b(?:despid\w*|destit\w*|crisis|renuncia|despedido|despedidos|despedir|despedida del cargo)\b",headline(item),re.I):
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
    if item.get("archive_era"):
        return clean(item["caption"]) + " " + item["archive_question"]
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


def hot_hook(item):
    """Editorial opinion only. Never invent a score, culprit or outcome."""
    if item.get("archive_era"):
        return item.get("archive_question","")
    h = headline(item)
    text = h + " " + clean(item.get("caption"))
    if SENSITIVE.search(text) or re.search(
            r"\b(?:acus\w*|racis\w*|delito|violencia|menor|suicid\w*|suspensi[oó]n|sanci[oó]n|enferm\w*|salud|investig\w*|victima|víctima)\b", text, re.I):
        return ""
    teams = item.get("match_result")
    if teams:
        if not item.get("fixture_final") or len(teams) != 2 or not all(
                isinstance(t, dict) and isinstance(t.get("score"), int) for t in teams):
            return ""
        a, b = teams
        if "penales" in text.lower():
            return "¿Quién se banca esa presión?"
        margin = abs(a["score"] - b["score"])
        if margin >= 3:
            loser = (a if a["score"] < b["score"] else b).get("name")
            return f"¿Papelón histórico de {loser}?" if loser else "¿Baile o papelón?"
        if not margin:
            return "¿Quién regaló el partido?" if a["score"] >= 2 else "¿A quién le sirve esto?"
        return "¿Quién se lleva la culpa?" if margin == 1 else "¿Baile o puro resultado?"
    if re.search(r"\b(?:podría|sería|rumor\w*|habría|posible|interés|negocia\w*)\b", text, re.I):
        if re.search(r"vend\w+|venta", h, re.I):
            return "¿Bien vendido o error grosero?"
        return "¿Fichajazo o puro humo?" if re.search(r"fichaje|traspaso|refuerzo|negocia\w*|delantero|defensor|volante|arquero|lateral|central|extremo", h, re.I) else ""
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
    for pattern, question in (
        (r"(?:nuevo )?(?:sponsor|patrocinador|auspiciador)", "¿En qué debería invertir el club el dinero del acuerdo?"),
        (r"papel[oó]n", "¿Papelón o exageran?"),
        (r"batacazo", "¿Batacazo o el grande regaló?"),
        (r"esc[aá]ndalo", "¿Escándalo o exageración?"),
        (r"bombazo", "¿Bombazo o puro humo?"),
        (r"crisis", "¿Crisis real o se apuran?"),
        (r"bronca|furia|furioso|se calent[oó]|explot[oó]", "¿Tiene razón o armó un show?"),
        (r"apunt[oó] contra|apunta contra|le respondi[oó]|cruce|cruz[oó]", "¿De qué lado estás?"),
        (r"penal(?:ti)? (?:polémico|discutido|cuestionado)", "¿Penal o regalo del año?"),
        (r"arbitraje|árbitro|var polémico|polémica con el var", "¿Error arbitral o excusa barata?"),
        (r"remontada|remontó", "¿Hazaña o regalo monumental?"),
        (r"goleada|goleó|goleado", "¿Exhibición o papelón histórico?"),
        (r"eliminado|eliminación|queda fuera", "¿Fracaso total o exageramos?"),
        (r"enfurece|furioso|indignado", "¿Tiene razón o armó un show?"),
        (r"expulsado|expulsión|tarjeta roja", "¿Roja clarísima o puro teatro?"),
        (r"golazo|chilena espectacular", "¿Gol del año o exageramos?"),
        (r"clásico|superclásico", "¿Quién llega con más miedo?"),
        (r"fichaje|fichó|traspaso", "¿Bombazo o plata tirada?"),
        (r"vend\w+|venta", "¿Bien vendido o error grosero?"),
        (r"despide|destituye|destitución", "¿Era él o la dirigencia?"),
        (r"critica|cuestiona|arremete", "¿Dijo la verdad o se pasó de rosca?"),
        (r"derrota|perdió (?:ante|contra|en)|pierde (?:ante|contra|en)|cay[oó] (?:ante|contra|en)", "¿Quién pone la cara ahora?"),
        (r"se corona|sale campeón|gana el título", "¿Ya entra en la historia?"),
        (r"renov\w+", "¿Se ganó el contrato o vive del nombre?"),
        (r"capit[aá]n", "¿Merece la cinta o había otro?"),
        (r"titular|convocad\w*|lista", "¿Lo bancás o no va?"),
        (r"declar\w+|afirm\w+|asegur\w+|reconoci\w+|admiti\w+|confes\w+", "¿Le creés o es puro verso?"),
        (r"lleg\w+|refuerzo|incorpor\w+|negocia\w*|suma a", "¿Refuerzo de verdad o puro cartel?"),
        (r"se va|deja (?:el|la|a)|salida|parte de", "¿Pérdida grande o mejor así?"),
    ):
        if re.search(r"\b(?:" + pattern + r")\b", h, re.I):
            return question
    return debate_question(item)


def tiktok_script(item):
    """Use complete sentences. Keep qualifications, avoid cut-off quotes."""
    hook = hot_hook(item)
    if item.get("archive_era"):
        return clean(item["caption"])
    if not hook and SENSITIVE.search(headline(item)+" "+clean(item.get("caption"))):
        return ""
    if item.get("fixture_final"):
        fact = headline(item) + ". Resultado final en " + clean(item.get("competition_label")) + "."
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
    context = title + " " + body
    question = hot_hook(item)
    if not item.get("archive_era") and not SENSITIVE.search(context) and not re.search(
            r"acus|sanción|racismo|delito|violencia|menor|salud|investig|víctima|suicid|suspensi", context, re.I):
        for pattern, prompt in (
            (r"fallido fichaje|fichaje frustrado", "¿Error histórico o se salvaron de pagar de más?"),
            (r"critica a |cuestiona a ", "¿Crítica justa o se equivocó de culpable?"),
            (r"renovación|renovó", "¿Se ganó el contrato o vive del nombre?"),
            (r"suplente|al banco", "¿Decisión futbolística o castigo injusto?"),
            (r"récord", "¿Qué otro récord te parece más difícil de romper?"),
            (r"refuerzo|fichaje|traspaso", "¿Lo traes de titular o es puro cartel?"),
            (r"empate|empató", "¿Punto ganado o dos regalados?"),
        ):
            if re.search(pattern, title, re.I):
                question = prompt
                break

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


def loop_script(item, script):
    """Move the debate to the opening. Keep the validated body and its qualifiers."""
    if not script or item.get("archive_era"):
        return script
    context = headline(item) + " " + script
    if SENSITIVE.search(context) or re.search(
            r"\b(?:acus\w*|racis\w*|delito|violencia|menor|suicid\w*|sanci[oó]n|enferm\w*|salud|investig\w*|víctima|detenid\w*|robo|falleci\w*)\b", context, re.I):
        return script
    hook = hot_hook(item)
    if not hook:
        # Open on a short, complete fact already in the sourced narration.
        first, sep, rest = script.partition(". ")
        if (sep and 4 <= len(first.split()) <= 14 and len(rest.split()) >= 4
                and not re.search(r'[¿?"“”]|\.\.\.', script) and len(script.split()) <= 52):
            return script.rstrip(".") + ". Y el dato clave es que…"
        return script
    if not hook.endswith("?") or len(hook.split()) > 11:
        return script
    body = script.removeprefix(hook).strip().removesuffix(hook).strip()
    if not body or "?" in body or body.endswith(("...", "…")):
        return script
    if item.get("video_style") == "tiktok" and len(body.split()) + len(hook.split()) > 58:
        return script
    bridge = ("Y por eso te pregunto", "Y ahora dime", "Y con eso en mente, dime")
    index = int(hashlib.sha256(str(item.get("id")).encode()).hexdigest()[:4], 16)
    if not body.endswith((".", "!")):
        body += "."
    return f"{hook} {body} {bridge[index % len(bridge)]}…"
