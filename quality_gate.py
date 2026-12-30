"""Conservative pre-publication checks for factual scores and photo identity."""
import re
import unicodedata
import key_facts

SCORE = re.compile(r"(?<!\d)(\d{1,2})\s*[-–—‑−:]\s*(\d{1,2})(?!\d)")
DECISIVE = re.compile(r"\b(?:cay[oó]|cayeron|perdi[oó]|perdieron|derrot[oó]|derrotaron|venci[oó]|vencieron|gole[oó]|golearon|gan[oó]|ganaron|se impuso|fue derrotad[oa]|fue vencid[oa])\b",re.I)
DRAW = re.compile(r"\b(?:empat[oó]|empataron|igual[oó]|igualaron|empate)\b",re.I)

def norm(value):
    return " ".join(re.findall(r"[a-z0-9]+", "".join(c for c in unicodedata.normalize("NFKD", str(value).casefold().replace("ı", "i").replace("ø", "o").replace("ł", "l").replace("đ", "d")) if not unicodedata.combining(c))))

def scores(text):
    return [(int(a), int(b)) for a,b in SCORE.findall(text)]

def mentioned_team(team, story):
    name = norm(team.get("name",""))
    abbr = norm(team.get("abbr",""))
    aliases = [name, abbr]
    if name.startswith("as "):
        aliases.append(name[3:])
    if name == "paris saint germain":
        aliases += ["psg", "paris saint germain"]
    if name == "internazionale":
        aliases += ["inter de milan", "inter milan", "inter"]
    if name == "bayern munich":
        aliases.append("bayern")
    return any(len(alias)>=3 and (" "+alias+" ") in (" "+story+" ") for alias in aliases)

def score_error(item, queue=()):
    if item.get("sport","FUTBOL") != "FUTBOL":
        return ""
    raw = " ".join(str(item.get(k) or "") for k in ("title","description","article_context"))
    copy = " ".join(str(item.get(k) or "") for k in ("headline","caption"))
    # Check each sentence/line: a draw cannot itself be a defeat or victory.
    for part in re.split(r"[.!?;\n]", copy):
        for match in SCORE.finditer(part):
            a,b = map(int,match.groups())
            # Nearby verbs only, not a separate historical result in another clause.
            nearby = part[max(0,match.start()-85):match.end()+45]
            if a==b and DECISIVE.search(nearby) and not re.search(r"\b(?:penales|penaltis|tanda)\b",nearby,re.I):
                return "draw_described_as_win_or_loss"
            if a!=b and DRAW.search(nearby):
                return "unequal_score_described_as_draw"
    if item.get("match_result"):
        rows=item["match_result"]
        if len(rows)==2 and all(isinstance(t,dict) and isinstance(t.get("score"),int) for t in rows):
            expected=(rows[0]["score"],rows[1]["score"])
            if expected not in scores(copy):
                return "structured_score_missing_or_wrong"
        return ""
    # A numeric match result must be grounded in the actual source or a
    # structured scoreboard for both teams, not invented by the language model.
    reported=scores(copy)
    if not reported:
        return ""
    supported={tuple(sorted(pair)) for pair in scores(raw)}
    story=norm(raw)
    for other in queue:
        rows=other.get("match_result")
        if other.get("sport")!="FUTBOL" or not isinstance(rows,list) or len(rows)!=2:
            continue
        if all(isinstance(t,dict) and isinstance(t.get("score"),int) and mentioned_team(t,story) for t in rows):
            supported.add(tuple(sorted(t["score"] for t in rows)))
    if any(tuple(sorted(pair)) not in supported for pair in reported):
        return "unverified_numeric_score"
    return ""

def subject_in_article(subject, item):
    """The feed only gave a surname: accept the full name from the article or the headline."""
    if len(subject.split()) < 2 or not item.get("headline"):
        return False
    surname = subject.split()[-1]
    headline = " " + norm(item["headline"]) + " "
    source = " " + norm(" ".join(str(item.get(k) or "") for k in ("title", "description", "article_context"))) + " "
    if f" {surname} " not in source:
        return False
    if f" {subject} " in headline:
        return True
    # "Davinson Sánchez" in the headline is not the Alexis Sánchez of paragraph four.
    words = re.findall(r"[\w'’\-]+", str(item["headline"]))
    for before, word in zip(words, words[1:]):
        if (norm(word) == surname and before[0].isupper() and not before.isupper()
                and norm(before) not in {"para", "segun", "con", "el", "sin", "de", "por", "como", "entrenador", "tecnico"}):
            return False
    return f" {subject} " in source


def photo_safe(info, item):
    if not isinstance(info,dict) or not info.get("image_url") or info.get("reference_only"):
        return False
    subject=norm(info.get("subject",""))
    filename=norm(info.get("commons_filename",""))
    identity=str(info.get("entity_qid") or info.get("wikidata_id") or "")
    # Known homonym: Luis Enrique Ponce, not the current PSG coach.
    if identity=="Q222789" or "luis enrique ponce" in filename:
        return False
    # Ambiguous given-name-only identities require a manually reviewed photo.
    if subject=="luis enrique" and info.get("photo_provider")!="Curated Commons":
        return False
    story=norm(" ".join(str(item.get(k) or "") for k in ("title","description")))
    # A secondary figure in the article is not a portrait of the headline subject.
    headline = item.get("headline") or item.get("title","")
    if info.get("entity_kind") != "club" and item.get("headline"):
        if not subject or not names_person(headline, subject):
            return False
        people = (item.get("visual_entities") or {}).get("personas") or []
        named = [norm(p) for p in people if isinstance(p,str) and norm(p) and
                 " "+norm(p)+" " in " "+norm(headline)+" "]
        if named and subject != min(named, key=lambda p: ((" "+norm(headline)+" ").index(" "+p+" "),-len(p))):
            return False
    if info.get("photo_provider") == "Curated Commons":
        from curated_portraits import pick_curated
        chosen = pick_curated(info.get("subject", ""), item.get("title", ""), item.get("description", ""))
        if not chosen or chosen.get("commons_filename") != info.get("commons_filename"):
            return False
    if info.get("photo_provider")!="Curated Commons" and (not subject or (" "+subject+" ") not in (" "+story+" ")) and not subject_in_article(subject, item):
        return False
    # Historical photos cannot illustrate a current story unless the source
    # actually discusses that historical period.
    if any(1900<=int(y)<1980 and y not in story.split() for y in re.findall(r"\b(?:19\d{2})\b",filename)):
        return False
    return True


DOPING = re.compile(r"\b(?:anti[ -]?)?(?:doping|dopaje|dopant\w*)\b|\b(?:positive test|tested positive)\b")
MONONYMS = re.compile(r"\b(?:jorginho|neymar|casemiro|rodri|endrick|vinicius)\b")


def lead_person(item):
    """Prefer a grounded lead from the original title, then reported people in the lead."""
    title = norm(item.get("title", ""))
    source = title + " " + norm(item.get("description", ""))
    entities = item.get("visual_entities") or {}
    candidates = list(entities.get("personas") or [])
    if item.get("visual_subject"):
        candidates.insert(0, item["visual_subject"])
    candidates.extend(MONONYMS.findall(source))
    found = [norm(n) for n in candidates if isinstance(n, str) and norm(n)
             and f" {norm(n)} " in f" {source} "]
    in_title = [n for n in found if f" {n} " in f" {title} "]
    if in_title:
        return min(in_title, key=lambda n: ((" " + title + " ").index(" " + n + " "), -len(n)))
    if found and (DOPING.search(source) or item.get("visual_subject") and norm(item["visual_subject"]) == found[0]):
        return found[0]
    return ""


def names_person(text, name):
    return bool(name and (" " + name + " " in " " + norm(text) + " "
                or (len(name.split()) > 1 and " " + name.split()[-1] + " " in " " + norm(text) + " ")))


def subject_error(item, source):
    """Check the visible headline and lead, not just the full caption."""
    headline = str(item.get("headline") or "")
    caption = str(item.get("caption") or "")
    lead = re.split(r"(?<=[.!?])\s+", caption, 1)[0]
    visible = norm(headline + " " + lead)
    title = norm(item.get("title") or "")
    if re.search(r"\b(?:gestó|gestaron|forjó|forjaron)\s+campe[oó]n(?:a|es|as)?\b", headline, re.I):
        return "broken_champion_phrase"
    # A named football custom cannot disappear behind "el gesto" or "la tradición".
    subjects = (
        (r"pasillo (?:del|al) campeon|pasillo de honor", r"pasillo"),
        (r"vuelta olimpica", r"vuelta olimpica"),
        (r"gol olimpico", r"gol olimpico"),
        (r"gol de vestuario", r"gol de vestuario|gol tempranero"),
        (r"ley del ex", r"ley del ex"),
    )
    for original, required in subjects:
        if re.search(rf"\b(?:{original})\b", title) and not re.search(rf"\b(?:{required})\b", visible):
            return "missing_named_subject"
    years = set(re.findall(r"\b(?:19|20)\d{2}\b", headline + " " + caption))
    if years.difference(re.findall(r"\b(?:19|20)\d{2}\b", source)):
        return "unsourced_year"
    copy = norm(headline + " " + caption)
    for cup, evidence in (("copa america", "copa america"), ("copa libertadores", "libertadores"),
                          ("copa sudamericana", "sudamericana"), ("copa del rey", "copa del rey")):
        if re.search(rf"\b{cup}\b", copy) and evidence not in source:
            return "unsourced_tournament"
    return ""


def copy_error(item):
    if item.get("match_result"):
        return ""
    raw = " ".join(str(item.get(k) or "") for k in ("title", "description", "article_context"))
    source = norm(raw)
    caption = str(item.get("caption") or "")
    issue = subject_error(item, source)
    if issue:
        return issue
    lead = lead_person(item)
    if DOPING.search(source) and not lead:
        return "disciplinary_identity_unverified"
    if lead and not names_person(re.split(r"(?<=[.!?])\s+", caption, 1)[0], lead):
        return "caption_omits_protagonist"
    for field in ("headline", "caption"):
        text = str(item.get(field) or "")
        for quote in re.findall(r'["“«]([^"”»]{8,})["”»]', text):
            if norm(quote) not in source:
                return "unverified_direct_quote"
        for sentence in re.split(r"[.!?]", text):
            claim = norm(sentence)
            allegation = r"\b(?:acus\w*|investig\w*|alleg\w*|probe|charged|sospech\w*)\b"
            verdict = r"\b(?:se dopo|cometio dopaje|es culpable|fue sancionado|fue suspendido)\b"
            if re.search(allegation, source) and re.search(verdict, claim) and not re.search(
                    r"\b(?:fue suspendido|fue sancionado|received a ban|has been banned|was suspended)\b", source):
                return "allegation_as_verdict"
            if re.search(r"\b(?:molestias|discomfort|knock|precaucion|precaution)\b", source):
                for marker, evidence in (("fractura", r"fractur|broken"), ("rotura", r"rotura|tear|ruptur"),
                                         ("se pierde la temporada", r"resto de la temporada|out for the season")):
                    if marker in claim and not re.search(evidence, source):
                        return "unsupported_injury_severity"
    from named_people import hidden_protagonist
    if hidden_protagonist(item):
        return "hidden_protagonist"
    return key_facts.error(item)


def identity_error(item):
    raw=" ".join(str(item.get(k) or "") for k in ("title","description","article_context"))
    copy=" ".join(str(item.get(k) or "") for k in ("headline","caption"))
    # Preserve source spelling of full personal names, including common translated given names.
    aliases={"alexander":{"alejandro","alexandre","alessandro"},"arthur":{"arturo"},"john":{"juan"},"james":{"jaime","santiago"},"michael":{"miguel"},"william":{"guillermo"},"charles":{"carlos"},"george":{"jorge"},"peter":{"pedro"},"louis":{"luis"},"harry":{"enrique"},"robert":{"roberto"},"thomas":{"tomas"}}
    source=norm(raw)
    output=norm(copy)
    # Merely appearing as an opponent is not evidence of club membership.
    people = {norm(n) for n in (item.get("visual_entities") or {}).get("personas", []) or [] if n}
    people.update({"di maria", "messi", "vidal", "riquelme", "neymar", "mbappe"})
    clubs = {"river", "boca", "rosario central", "colo colo", "universidad de chile",
             "real madrid", "barcelona", "psg", "inter miami", "manchester united"}
    clubs.update(norm(n) for n in (item.get("visual_entities") or {}).get("clubes", []) or [] if n)
    for person in people:
        if not person or person not in output:
            continue
        for club in clubs:
            if not club or club not in output:
                continue
            claim = rf"\b{re.escape(person)} (?:juega (?:en|para)|es (?:jugador|futbolista) de|milita en|del?|ficha por) (?:el |la )?{re.escape(club)}\b"
            if re.search(claim, output) and not re.search(claim, source):
                return "unsupported_player_club"
    for given,translations in aliases.items():
        for surname in re.findall(r"\b"+given+r" ([a-z]{3,})\b",source):
            if any(re.search(r"\b"+a+" "+surname+r"\b",output) and not re.search(r"\b"+a+" "+surname+r"\b",source) for a in translations):
                return "translated_person_name"
    if item.get("sport")=="TENIS":
        # Team elimination is not an individual singles defeat.
        h=norm(item.get("headline",""))
        c=norm(item.get("caption",""))
        if re.search(r"\b(?:davis cup|copa davis|billie jean king)\b",source+" "+c) and re.search(r"\b(?:gano|vencio|se impuso)\b.{0,65}\b(?:singles|individual|individuales)\b",c) and re.search(r"\b(?:cae|cayo|pierde|perdio|derrotado|eliminado)\b",h):
            for name in re.findall(r"\b([A-ZÁÉÍÓÚ][a-záéíóú]+ [A-ZÁÉÍÓÚ][a-záéíóú]+)\b",raw):
                surname=norm(name).split()[-1]
                if re.search(r"\b"+surname+r"\s+(?:cae|cayo|pierde|perdio|queda eliminado)\b",h) and re.search(r"\b"+surname+r"\s+(?:gano|vencio|se impuso)\b",c):
                    return "individual_win_misrepresented_as_loss"
    return ""


def sports_topic(item):
    if item.get("match_result"):
        return True
    title=norm(item.get("title",""))
    story=norm(" ".join(str(item.get(k) or "") for k in ("title","description")))
    commercial=r"\b(?:sobrestock|liquidar stock|plataforma chilena con ia|inventario|ecommerce|real estate|criptomonedas)\b"
    sport=r"\b(?:futbol|football|soccer|tenis|tennis|basketball|baloncesto|nba|rugby|formula 1|f1|motogp|ufc|boxeo|golf|atletismo|ciclismo|volleyball|voleibol|hockey|beisbol|baseball|champions|libertadores|sudamericana|premier league|copa davis|davis cup|atp|wta|grand slam|mundial|world cup|gol|goles|penal|penales|arbitro|fichaje|delantero|portero|tenista|jugador|players?|coach|manager|goals?|striker|quarterfinals?|semifinals?|playoffs?|touchdown|nfl|mlb|nhl|seleccion|estadio|torneo|tournament|match|partido|liga|league|club|boca juniors|real madrid|barcelona|psg|bayern|colo colo|manchester|arsenal|liverpool|chelsea|neymar|messi|ronaldo|zverev|alcaraz|sinner|djokovic)\b"
    if re.search(commercial,title) and not re.search(sport,title):
        return False
    # A club nickname alone can be ambiguous (e.g. Boca), but a nickname
    # accompanied by sporting language or a known lineup phrase is valid.
    if re.search(r"\b(?:boca|river|racing|independiente|universidad de chile|la u)\b",story) and re.search(r"\b(?:juego|plantel|equipo|titulares|once|11 de memoria|clasico|derbi|tecnico|entrenador)\b",story):
        return True
    return bool(re.search(sport,story))


def certainty_error(item):
    """Catch high-impact changes of certainty in the original headline."""
    if item.get("match_result"):
        return ""
    source=norm(item.get("title",""))
    headline=norm(item.get("headline",""))
    body=norm(item.get("caption",""))
    raw=norm(" ".join(str(item.get(k) or "") for k in ("title","description","article_context")))
    # Editorial predictions must not become statements by a manager or player.
    lead = source+" "+norm(item.get("description",""))
    if re.search(r"\b(?:must|should|probably|opinion|needs? to|deberia|tendria que)\b", lead):
        if re.search(r"\b(?:reconoce|reconocio|asegura|aseguro|afirma|afirmo|declaro|dice|dijo|admitio|admite|confirmo|exigio)\b", headline+" "+body):
            if not re.search(r"\b(?:said|says|told|admit\w*|claim\w*|confirmed|declaro|reconocio|aseguro|dijo|afirmo)\b", lead):
                return "opinion_as_statement"
    reported = re.search(r"\b(?:according to reports|reportedly|segun reportes|segun trascendidos)\b",
                         source+" "+norm(item.get("description","")))
    if reported and re.search(r"\b(?:rechaza|rechazo|acepta|acepto|decide|decidio|exige|exigio|se niega|confirma|confirmo)\b", headline):
        if not re.search(r"\b(?:segun|reportan|trascendio|habria|podria|version|rumor)\b", headline):
            return "reported_decision_as_fact"
    almost=r"\b(?:a un paso de|a un triunfo de|a una victoria de|a las puertas de|one win away from|one step away from|on the brink of)\b"
    qualified=r"\b(?:clasifica(?:do|da|dos|das)?|clasifico|clasifican|avanza|avanzo|asegura|aseguro|sella|sello|consigue|consiguio|logra|logro)\b.{0,65}\b(?:mundial|world cup|clasificacion|boleto|cupo|plaza)\b"
    if re.search(almost,source) and re.search(qualified,headline) and not re.search(almost,headline):
        return "qualification_not_yet_secured"
    tentative=r"\b(?:ganaria|seria|podria|estaria|se perfila|corre con ventaja|posible ingreso|in contention|could start|may start)\b"
    definitive=r"\b(?:sera titular|es titular|titular confirmado|confirma su titularidad|ya es titular)\b"
    if re.search(tentative,source+" "+norm(item.get("description",""))) and re.search(definitive,headline) and not re.search(r"\b(?:confirmo|confirmado|alineacion oficial|confirmed starting)\b",raw):
        return "unconfirmed_lineup_as_fact"
    if re.search(r"\b(?:last summer|last season|last year|el verano pasado|la temporada pasada|el ano pasado)\b",raw) and re.search(r"\b(?:ficha por|se va a|deja .{1,45} y se va|acaba de fichar)\b",headline) and not re.search(r"\b(?:pasad[oa]|recuerda|analiza|recordo|balance|tras su salida)\b",headline):
        return "historical_transfer_as_current"
    # "Boca no aceptó venderlo" became "Merentiel rechazó una oferta".
    refused=re.search(r"\b(\w+) (?:no acepto|rechazo|no quiso|descarto) (?:vender|venderlo|venderla|la oferta|una oferta)\b",source)
    rejects=re.search(r"^(.*?)\b(?:rechaza|rechazo)\b(?: \w+){0,3} oferta\b",headline)
    clubs={w for n in (item.get("visual_entities") or {}).get("clubes") or [] if isinstance(n,str) for w in norm(n).split()}
    if refused and rejects and clubs and not (clubs|{refused[1]}) & set(rejects[1].split()):
        return "wrong_decider"
    # Konate "se va de Liverpool" in December, when he left in June.
    if (re.search(r"\bleft (?:\w+ ){1,4}(?:to join|for) (?:\w+ ){1,4}(?:in the summer|in june|in july|in august)\b|\bsummer (?:\w+ )?(?:departure|exit)\b",raw)
            and re.search(r"\b(?:se va|se marcha|deja|abandona) (?:de |del |al |a )?\w+",headline)):
        return "historical_transfer_as_current"
    if re.search(r"\bgoal (?:stood|stands|was allowed to stand|should stand)\b",source) and re.search(r"\banul\w*",headline+" "+body) and not re.search(r"\bno (?:lo |se |le |fue |debio )?(?:ser )?anul\w*",headline+" "+body):
        return "valid_goal_as_disallowed"
    # The opposite slip: "no vende" when the story says a good offer would change that.
    refusal=r"\b(?:no (?:lo |la )?(?:vende|vendera|quiere vender|piensa vender)|descarta vender|rechaza vender|se niega a vender)\b"
    door=(r"\b(?:(?:podria|podrian) (?:venderl[oa]|vender|aceptar)|aceptaria|escucharia ofertas|si (?:llega|recibe|aparece) una (?:buena |gran )?(?:propuesta|oferta))\b"
          r"|\bif (?:a|an) (?:good|important|big|suitable|acceptable) (?:proposal|offer|bid)\b")
    if (re.search(refusal,headline) and re.search(door,body+" "+raw)
            and not re.search(r"\b(?:salvo|a menos|podria|aceptaria|escucharia|si (?:llega|recibe|aparece))\b",headline)):
        return "open_sale_as_refusal"
    # "Reaches decision on selling X" hides which one. The article says the coach wants him to stay.
    keeps=(r"\b(?:wants? (?:him|her) (?:around|to stay)|wants? to keep (?:him|her)|not for sale|no (?:plans?|intention) (?:to sell|of selling)|"
           r"(?:don t|doesn t|do not|does not|won t|will not) (?:plan to |want to |intend to )?sell)\b")
    sale=r"\b(?:vende|vender|vendera|venderan|venta|vendio)\b"
    if (re.search(r"\b(?:decision|verdict|mind|stance)\b.{0,60}\bsell",source) and re.search(keeps,raw)
            and not re.search(r"\b(?:willing|ready|prepared|happy) to sell\b",raw) and re.search(sale,headline)
            and not re.search(r"\b(?:no|descart\w*|rechaz\w*|nieg\w*|se opone)\b(?: \w+){0,4} "+sale[2:],headline)):
        return "sale_against_source"
    # "United venderá a Amad si llega oferta" over a caption that says "podría vender".
    move=r"\b(?:vendera|cedera|fichara|comprara|dejara|se ira|renovara)\b"
    if (re.search(move,headline) and not re.search(r"\bno (?:lo |la |se )?"+move[2:],headline)
            and not re.search(r"\b(?:segun|podria|asegura|afirma|promete)\b",headline)
            and re.search(r"\b(?:podria|estaria dispuest[oa]|esta dispuest[oa]|evalua|consideraria|si (?:llega|recibe|aparece))\b",headline+" "+body)):
        return "possible_transfer_as_fact"
    return ""
