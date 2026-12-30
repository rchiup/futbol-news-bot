"""Persistent, rights-checked image metadata for named people and clubs."""
import hashlib
import json
import re
from pathlib import Path
from datetime import datetime, timezone
from quality_gate import photo_safe
from shirts import suits, worn, teams_from_claims
from portraits import normalize, page_context, photo_from_page, photo_year, NOT_A_PERSON, _get_json, _check_commons_file, WIKIDATA_API, COMMONS_API, reusable_rights
import requests

BANK = Path(__file__).parent / "data/photo_bank.json"
CLUBS = ("Liverpool", "Manchester United", "Arsenal", "Chelsea", "Real Madrid", "Barcelona", "Bayern Munich", "Boca Juniors", "River Plate", "Colo Colo", "Universidad de Chile", "Universidad Católica", "Palmeiras", "Flamengo", "Everton", "Brentford", "Boca", "River", "Rosario Central", "Racing Club", "San Lorenzo", "PSG", "Juventus", "Manchester City", "Inter Miami")
SPORT_WORDS = ("football", "soccer", "tennis", "basketball", "golfer", "racing driver", "formula one", "futbol", "tenista", "baloncesto")

def mentioned(name, story):
    key = normalize(name)
    return bool(key and len(key) >= 4 and re.search(r"(?<!\w)" + re.escape(key) + r"(?!\w)", normalize(story)))

SEARCH_VERSION = 6  # Bump to make the warm-up look again for better photos.
IDENTITY_SOURCES = {"wikidata", "wikipedia"}
TRUSTED_PROVIDERS = {"Curated Commons", "Wikidata roster", "Wikipedia es", "Wikipedia en"}
WIKIPEDIAS = ("en", "es", "pt", "fr", "it", "de", "nl")
MIN_USABLE = 520  # Pixels of height left after a 4:5 crop; below this the face is mush.
NOT_A_PORTRAIT = re.compile(
    r"\b(?:goals? by|by location|map|chart|graph|diagram|statistics|logo|crest|badge|signature|autograph|"
    r"statue|bust|mural|graffiti|painting|drawing|cartoon|caricature|poster|wax|stamp|plaque|jersey|shirt|kit|"
    r"boots|museum|trophy cabinet|uniforms?|locker|potm|fifa ?\d\d|ea ?fc|card|el equipo|squad|lineup|once inicial)\b")
NOT_THIS_PERSON = re.compile(
    r"\b(?:actor|actriz|actress|singer|cantante|musician|politician|politico|writer|escritor|painter|priest|bishop|"
    r"monsignore|monsenor|mugshot|sculptures?|statues?|murals?|graffiti|paintings?|geograph org uk|dpla|infobox)\b")
SPORT_EVIDENCE = re.compile(
    r"\b(?:foot ?ball\w*|futbol\w*|futebol\w*|soccer|fu(?:ss|b)?ball\w*|calci\w+|voetbal\w*|fifa|uefa|conmebol|afa|fc|cf|"
    r"premier league|la liga|bundesliga|serie a|ligue 1|copa|world cup|goalkeepers?|midfielders?|defenders?|strikers?|"
    r"basketball|baloncesto|nba|tennis|formula (?:1|one)|grand prix|golf\w*|cycl\w+)\b")
# Published or stored before searches checked who is in the picture.
WRONG_PERSON_FILES = {normalize(f) for f in (
    "Matías Catalán (actor).jpg", "Alexis Sánchez Miño.jpg", "Monsignore Axel Werner.jpg",
    "Castelldefels 23 24 jul. 2016 (Imatge © Carlos Bianchi) (28501104076).jpg", "Carlos Bianchi Lutti - El Gráfico 683.jpg",
    "Claudio Echeverri in 2017 vs Juventus.png", "Ballochruin Road Bridge over Endrick Water - geograph.org.uk - 8070339.jpg",
    "Endrick Water Beach - geograph.org.uk - 8070323.jpg", "Columnas de hierro del mercado Fermín López.jpg",
    "Estructura metálica del mercado Fermín López, una de las primeras de su tipo en bolivia.jpg",
    "Francisco varela-martinez montañes.JPG", "Busto Jorge Maldonado Renella.jpg",
    "1872, Historia de los voluntarios cubanos, Julián Álvarez.jpg", "Estádio João Cardoso - CD Tondela .jpg",
    "João Cardoso - o homem que cedeu os terrenos ao CD Tondela para construir o seu estádio.png",
    "Rainha Amélia com seu filho, Luís Filipe.jpg", "Walter Samuel Bartussek.jpg", "Sérgio Moreira e Antônio William Saliba.jpg",
    "Roman gonzalez.jpg", "Roman gonzalez 2.jpg", "Roman gonzalez beso.jpg", "João Brasio no Leilão do Neymar 2026 3.jpg",
    "Mikhail Degtyarev Diego Maradona.jpg", "El Grande Maradona, Beograd, Dorćol, 2020.jpg", "Mbappe Messi Neymar (cropped).jpg",
    "Thierry Henry’s iconic knee slide.jpg", "Marcus Rashford restored - geograph.org.uk - 7085452.jpg")}
WRONG_PERSON_STARTS = tuple(normalize(f) for f in (
    "San José con el Niño, de Francisco Varela", "Sacrificio de la hija de Jefté", "Girolamo Donnini Sacrificio",
    "Retrato da Princesa Helena", "Catarina Portas e Luís Filipe", "(Iowa) Walter, Samuel W", "DAVIDSON, Walter Samuel",
    "The Rebel Bear, Marcus Rashford", "Cavern Club stage"))
TWO_PEOPLE = re.compile(r"\b(?:and|y|und|et)\b|&")
CAPITAL = r"[A-ZÁÉÍÓÚÜÑÇÖØŠŽ][\w'’\-]+"
FULL_NAME = re.compile(CAPITAL + r"(?: (?:de|del|da|di|van|von|der|den|la|el|al|dos|mac))?(?: " + CAPITAL + r"){1,2}")


def headline_people(item, places=()):
    """Full names of whoever the headline is about, when the AI forgot to list them.

    A full name in the headline counts if the source has the surname. A bare
    surname ("Mourinho") counts if the article gives it one single first name.
    """
    headline = str(item.get("headline") or "")
    raw = " ".join(str(item.get(k) or "") for k in ("title", "description", "article_context"))
    taken = {w for p in places for w in normalize(p).split()}
    found = []
    covered = set()
    for match in FULL_NAME.finditer(headline):
        name = match.group()
        words = normalize(name).split()
        covered.update(words)
        if len(words[-1]) >= 4 and not taken.intersection(words) and mentioned(words[-1], raw):
            found.append(name)
    for word in re.findall(CAPITAL, headline):
        key = normalize(word)
        if len(key) < 5 or " " in key or key in covered or key in taken:
            continue
        names = {}
        for first, last in re.findall(r"(?<![\w'’\-])(?=(" + CAPITAL + r") (" + CAPITAL + r"))", raw):
            if normalize(last) == key and not first.isupper() and normalize(first) not in taken:
                names.setdefault(normalize(first), first + " " + last)
        if len(names) == 1:
            found.append(next(iter(names.values())))
    return list(dict.fromkeys(found))


def entities(item, output=None):
    output = output or item
    story = " ".join(str(item.get(k) or "") for k in ("title", "description", "article_context"))
    result = {}
    for key in ("personas", "clubes", "competicion", "ciudad"):
        raw = output.get(key, [])
        if isinstance(raw, str):
            raw = [raw]
        result[key] = list(dict.fromkeys(x.strip() for x in raw[:8] if isinstance(x,str) and len(x)<=75 and mentioned(x,story))) if isinstance(raw,list) else []
    subject = output.get("visual_subject") or item.get("visual_subject","")
    if isinstance(subject,str) and len(subject.split())>=2 and mentioned(subject,story):
        result["personas"] = list(dict.fromkeys([subject]+result["personas"]))
    clubs = list(dict.fromkeys(result["clubes"]+[c for c in CLUBS if mentioned(c, str(item.get("title","")) + " " + str(item.get("description","")))]))
    club_names = {normalize(c) for c in clubs}  # A club sent as visual_subject is not a person.
    result["personas"] = [p for p in result["personas"] if normalize(p) not in club_names]
    known = {normalize(p) for p in result["personas"]}
    result["personas"] += [p for p in headline_people(item, clubs + result["ciudad"] + result["competicion"]) if normalize(p) not in known]
    if item.get("headline"):
        from quality_gate import names_person, norm
        title = norm(item["headline"])
        result["personas"].sort(key=lambda p: (not names_person(title, norm(p)),
            title.find(norm(p)) if norm(p) in title else len(title)))
    result["clubes"] = clubs
    return result

def load_bank():
    try:
        data=json.loads(BANK.read_text(encoding="utf-8"))
        return data if isinstance(data,dict) else {}
    except (OSError,ValueError):
        return {}

def known_teams(photo):
    """Teams of the person shown, also for photos that came from another source."""
    return photo.get("teams") or (load_bank().get("person:" + normalize(photo.get("subject") or "")) or {}).get("teams") or []


def save_bank(bank):
    BANK.parent.mkdir(parents=True,exist_ok=True)
    tmp=BANK.with_suffix(".tmp")
    tmp.write_text(json.dumps(bank,ensure_ascii=False,indent=2)+"\n", encoding="utf-8")
    tmp.replace(BANK)

def claims_for(qid, session):
    return _get_json(session,WIKIDATA_API,{"action":"wbgetentities","ids":qid,"props":"claims"}).get("entities",{}).get(qid,{}).get("claims",{})

def values(claims, prop):
    return [s.get("mainsnak",{}).get("datavalue",{}).get("value") for s in claims.get(prop,[]) if s.get("rank")!="deprecated"]

def resolve(name, kind, session):
    if kind == "club":
        name = {"boca": "Boca Juniors", "river": "River Plate", "psg": "Paris Saint-Germain F.C.",
                "barcelona": "FC Barcelona", "arsenal": "Arsenal F.C.", "liverpool": "Liverpool F.C.",
                "manchester city": "Manchester City F.C.", "manchester united": "Manchester United F.C.",
                "real madrid": "Real Madrid CF", "chelsea": "Chelsea F.C."}.get(normalize(name), name)
    found=_get_json(session,WIKIDATA_API,{"action":"wbsearchentities","search":name,"language":"en","type":"item","limit":7})
    rows=[r for r in found.get("search",[]) if normalize(name) in (normalize(r.get("label","")), normalize((r.get("match") or {}).get("text","")) if len(name.split())>1 else "") and any(w in r.get("description","").lower() for w in (SPORT_WORDS if kind=="person" else ("football club","soccer club","football team","basketball team")))]
    if kind=="person":
        rows=[r for r in rows if not NOT_A_PERSON.search(r.get("description","").lower())]
    return rows[0]["id"] if len(rows)==1 and re.fullmatch(r"Q\d+",rows[0].get("id","")) else None

def usable_height(photo):
    """Pixels of height left after the 4:5 crop. None when the size was never recorded."""
    width, height = photo.get("width") or 0, photo.get("height") or 0
    return min(1350, height, int(width / .8)) if width and height else None


def shows_someone_else(filename):
    name = normalize(filename)
    return name in WRONG_PERSON_FILES or name.startswith(WRONG_PERSON_STARTS) or bool(NOT_THIS_PERSON.search(name))


def is_this_athlete(page, name, category=""):
    """A matching title is not an identity: an actor may share the player's full name."""
    categories, description = page_context(page)
    story = " ".join((normalize(page.get("title", "")), categories, description))
    if NOT_THIS_PERSON.search(story) or not SPORT_EVIDENCE.search(story):
        return False
    return any(mentioned(category or name, c) for c in categories.split("|"))


def identity_confirmed(photo):
    """Somebody other than the uploader says who this is.

    "Unai Emery Manager.jpg" was a stranger: titles, tags and categories are all
    written by whoever uploads the file. The person's Wikidata entry and their own
    Wikipedia article are watched by editors.
    """
    return photo.get("identity") in IDENTITY_SOURCES or photo.get("photo_provider") in TRUSTED_PROVIDERS


def used_in_biography(filenames, qid, session=requests):
    """Which of these files illustrate the Wikipedia article about this very person."""
    if not filenames:
        return set()
    links = _get_json(session, WIKIDATA_API, {"action": "wbgetentities", "ids": qid, "props": "sitelinks"})
    links = links.get("entities", {}).get(qid, {}).get("sitelinks", {})
    own = {(lang + ".wikipedia.org", links[lang + "wiki"]["title"].replace(" ", "_")) for lang in WIKIPEDIAS if links.get(lang + "wiki")}
    if not own:
        return set()
    used, names = set(), list(filenames)
    for start in range(0, len(names), 20):
        params = {"action": "query", "titles": "|".join("File:" + n for n in names[start:start + 20]), "prop": "globalusage",
                  "gulimit": 500, "gunamespace": 0, "gusite": "|".join(lang + "wiki" for lang in WIKIPEDIAS)}
        for _ in range(4):
            data = _get_json(session, COMMONS_API, params)
            for page in data.get("query", {}).get("pages", {}).values():
                if any((u.get("wiki"), str(u.get("title", "")).replace(" ", "_")) in own for u in page.get("globalusage", [])):
                    used.add(str(page.get("title", ""))[5:])
            if not data.get("continue"):
                break
            params = {**params, **data["continue"]}
    return used


def good_enough(photo):
    return identity_confirmed(photo) and presentable(photo)


def presentable(photo):
    size = usable_height(photo)
    filename = str(photo.get("commons_filename") or "")
    if photo.get("unverified") or shows_someone_else(filename):
        return False
    year = photo.get("taken") or photo_year(filename)
    if year and datetime.now(timezone.utc).year - year > 15:
        return False  # A coach shown as the player he was decades ago.
    if TWO_PEOPLE.search(filename):
        return False  # The one in front may be the other player.
    return (size is None or size >= MIN_USABLE) and not NOT_A_PORTRAIT.search(normalize(photo.get("commons_filename", "")))


def quality(photo):
    """Whole points for what a fan notices: sharp, recent, upright and alone."""
    size = usable_height(photo)
    points = 2 if size is None else sum(size >= step for step in (650, 850, 1100))
    filename = str(photo.get("commons_filename") or "")
    year = photo.get("taken") or photo_year(filename)
    age = datetime.now(timezone.utc).year - year if year else 5
    points += 3 if age <= 1 else 2 if age <= 3 else 1 if age <= 6 else 0 if age <= 9 else -3  # Coaches in their playing days.
    if (photo.get("width") or 0) > 1.3 * (photo.get("height") or 1) and size is not None:
        points -= 1
    if size is not None and (photo.get("height") or 0) > 2.2 * (photo.get("width") or 1):
        points -= 2  # A full-body strip: the card would cut off the head.
    if re.search(r"\b(?:with|con)\b", filename, re.I):
        points -= 2
    return points


def varied(photos, keep=6):
    """The best photo in each shirt first, so club and national news both find theirs."""
    seen, first, rest = set(), [], []
    for photo in photos:
        kind, teams, _ = worn(photo, photo.get("teams") or [])
        shirt = (kind, *sorted(t["names"][0] for t in teams))
        (rest if shirt in seen else first).append(photo)
        seen.add(shirt)
    return (first + rest)[:keep]


def visual_rank(photo, context=()):
    width, height = photo.get("width") or 0, photo.get("height") or 0
    if not width or not height:
        return (0, 0, 0)
    match = min(1, sum(mentioned(term, photo.get("commons_filename", "")) for term in context))
    # Then effective pixels after a 4:5 crop and how much of the photo survives.
    return (quality(photo) + match, usable_height(photo), min(width / height / .8, height / width * .8))


def commons_photos(name, qid, session=requests, category=""):
    """Newest Commons photos tagged with, or titled after, this exact person."""
    surname = normalize(name).split()[-1]
    photos = {}
    for search in (f"haswbstatement:P180={qid} filetype:bitmap", f'intitle:"{name}" filetype:bitmap'):
        data = _get_json(session, COMMONS_API, {
            "action": "query", "generator": "search", "gsrsearch": search, "gsrnamespace": 6, "gsrlimit": 40,
            "gsrsort": "create_timestamp_desc", "prop": "imageinfo", "iiprop": "url|size|mime|extmetadata",
            "iiurlwidth": 1920})
        for page in data.get("query", {}).get("pages", {}).values():
            filename = str(page.get("title", ""))[5:]
            # Tagged photos may show several players, so the title must name this one.
            wanted = name if search.startswith("intitle") else surname
            if filename in photos or not mentioned(wanted, filename):
                continue
            if search.startswith("intitle") and not is_this_athlete(page, name, category):
                continue
            photo = photo_from_page(name, qid, filename, page)
            if photo and presentable(photo):
                photos[filename] = photo
    return list(photos.values())


def find_entity_photo(name, kind, session=requests, context=(), qid=None):
    qid=qid or resolve(name,kind,session)
    if not qid:
        print(f"[PHOTO] No single Wikidata match: {name} ({kind})")
        return None
    claims=claims_for(qid,session)
    if kind=="club":
        venues=[v["id"] for v in values(claims,"P115") if isinstance(v,dict) and re.fullmatch(r"Q\d+",v.get("id",""))]
        if len(set(venues))!=1:
            return None
        claims=claims_for(venues[0],session)
        image_qid=venues[0]
    else:
        image_qid=qid
    files=[v for v in values(claims,"P18") if isinstance(v,str)]
    if kind=="person":
        cats=[v for v in values(claims,"P373") if isinstance(v,str)]
        category = cats[0] if cats else ""
        if cats:
            data=_get_json(session,COMMONS_API,{"action":"query","list":"categorymembers","cmtitle":"Category:"+cats[0],"cmtype":"file","cmlimit":12})
            files += [r["title"][5:] for r in data.get("query",{}).get("categorymembers",[]) if r.get("title","").startswith("File:") and mentioned(name,r["title"])]
    candidates=[]
    if kind=="person":
        try:
            candidates=commons_photos(name,qid,session,category)
        except (requests.RequestException,ValueError) as exc:
            print(f"[PHOTO] Commons search unavailable: {type(exc).__name__} {str(exc)[:80]}")
        print(f"[PHOTO] Commons search: {name}, {len(candidates)} usable")
    known={p["commons_filename"] for p in candidates}
    for filename in [f for f in dict.fromkeys(files) if f not in known][:4]:
        photo=_check_commons_file(name,image_qid,filename,session)
        if photo and (kind=="club" or presentable(photo)):
            candidates.append(photo)
    if kind=="person":
        official={f.replace("_"," ") for f in values(claims,"P18") if isinstance(f,str)}
        rest=[p["commons_filename"] for p in candidates if p["commons_filename"].replace("_"," ") not in official]
        used=used_in_biography(rest,qid,session)
        for p in candidates:
            p["identity"]="wikidata" if p["commons_filename"] not in rest else "wikipedia" if p["commons_filename"] in used else ""
        candidates=[p for p in candidates if p["identity"]]
        print(f"[PHOTO] Identity confirmed: {name}, {len(candidates)}")
        born=[int(m[1]) for v in values(claims,"P569") if isinstance(v,dict) and (m:=re.match(r"\+(\d{4})",str(v.get("time",""))))]
        # Echeverri's only free photo showed him at eleven.
        candidates=[p for p in candidates if not (born and p.get("taken") and p["taken"] < min(born)+17)]
        teams=teams_from_claims(claims,session) if candidates else []
        for candidate in candidates:
            candidate["teams"]=teams
    if not candidates:
        return None
    candidates.sort(key=lambda p:visual_rank(p, context), reverse=True)
    for candidate in candidates:
        candidate.update(entity_kind=kind,entity_qid=qid,photo_provider="Wikidata photo bank")
    if kind=="person":
        candidates=varied(candidates)
    photo=candidates[0]
    if len(candidates)>1:
        photo["alternatives"] = candidates[1:6]
    photo.update(search_version=SEARCH_VERSION,entity_kind=kind,entity_qid=qid,photo_provider="Wikidata photo bank",verified_at=datetime.now(timezone.utc).isoformat())
    return photo

def remember(bank, info):
    """Keep up to six different files per identity, preserving the flat primary record."""
    if not reusable_rights(info) or not info.get("subject") or not info.get("image_url"):
        return False
    key = (info.get("entity_kind") or "person") + ":" + normalize(info["subject"])
    old = bank.get(key) or {}
    if old.get("entity_qid") and info.get("entity_qid") and old["entity_qid"] != info["entity_qid"]:
        return False
    files = {}
    for candidate in (info, *info.get("alternatives", []), old, *old.get("alternatives", [])):
        if candidate.get("image_url") and reusable_rights(candidate):
            files.setdefault(candidate.get("file_page") or candidate["image_url"],
                             {k:v for k,v in candidate.items() if k!="alternatives"}).setdefault("taken", candidate.get("taken"))
    teams = info.get("teams") or old.get("teams")
    if teams:
        for file in files.values():
            file["teams"] = teams
    version = max(old.get("search_version") or 0, info.get("search_version") or 0)
    ranked = [{k: v for k, v in f.items() if k != "search_version"} for f in files.values()]
    if key.startswith("person:"):
        ranked.sort(key=lambda p: (good_enough(p), quality(p)), reverse=True)
        ranked = varied(ranked)
    primary, *others = ranked[:6]
    if version:
        primary["search_version"] = version
    if others:
        primary["alternatives"] = others
    bank[key] = primary
    return old != primary


def club_photo_fits(photo, item):
    """A stadium only illustrates news whose headline names that club, and only a finished football one."""
    name = normalize(photo.get("commons_filename", ""))
    if photo.get("photo_provider") == "Openverse" or "staticflickr" in str(photo.get("image_url")):
        return False  # Searched by name only: "River stadium" returned the Ohio River.
    if re.search(r"\b(?:construction|demolition|dolphins|jaguars|nfl|rugby|concert|cricket|boxing|baseball)\b", name):
        return False
    return not item.get("headline") or mentioned(photo.get("subject", ""), item["headline"])


def options(info, item):
    if not isinstance(info, dict):
        return []
    valid = [{k:v for k,v in p.items() if k!="alternatives"}
             for p in (info, *info.get("alternatives", []))
             if reusable_rights(p) and photo_safe(p, item) and (club_photo_fits(p, item) if p.get("entity_kind") == "club" else good_enough(p) and suits(p, item) is not None)]
    if valid and valid[0].get("entity_kind") != "club":
        # Rotate only among the best ones: variety must not bring back a bad photo.
        # The right shirt comes first; quality only decides among equals.
        fit = lambda p: (suits(p, item), quality(p))
        shirt, best = max(map(fit, valid))
        valid = sorted(valid, key=fit, reverse=True)
        top = [p for p in valid if fit(p)[0] == shirt and quality(p) >= best - 1]
        i = int(hashlib.sha256(str(item.get("id") or "").encode()).hexdigest()[:8], 16) % len(top) if item.get("id") else 0
        return top[i:] + top[:i] + valid[len(top):]
    if item.get("id") and len(valid)>1:
        i = int(hashlib.sha256(item["id"].encode()).hexdigest()[:8], 16) % len(valid)
        return valid[i:] + valid[:i]
    return valid


def cached_options(item, bank):
    groups = entities(item, item.get("visual_entities") or item)
    for kind,names in (("person",groups["personas"]),("club",groups["clubes"])):
        for name in names[:3]:
            yield from options(bank.get(kind+":"+normalize(name)), item)


def choose_photo(item, network=False, session=requests):
    bank=load_bank()
    groups=entities(item,item.get("visual_entities") or item)
    cached = next(cached_options(item, bank), None)
    def searched(photo):
        return (bank.get("person:" + normalize(photo["subject"])) or {}).get("search_version") == SEARCH_VERSION
    if cached and (not network or (searched(cached) if cached.get("entity_kind") != "club" else not groups["personas"])):
        return cached
    if network:
        for kind,names in (("person",groups["personas"]),("club",groups["clubes"])):
            if kind == "club" and cached:
                return cached
            for name in names[:2]:
                try:
                    saved=bank.get(kind+":"+normalize(name)) or {}
                    photo=find_entity_photo(name,kind,session,groups["clubes"] + groups["competicion"],
                                            qid=(saved.get("entity_qid") or saved.get("wikidata_id")) if kind=="person" else None)
                    choices = options(photo, item)
                    # Kept even when the shirt is wrong for this story: it says which teams they played for.
                    if photo and photo_safe(photo, item) and remember(bank, photo):
                        save_bank(bank)
                    if choices:
                        return next(iter(options(bank.get(kind+":"+normalize(name)), item)), choices[0])
                except (requests.RequestException,ValueError,KeyError,TypeError) as exc:
                    print(f"[PHOTO] Lookup failed for {name}: {type(exc).__name__} {str(exc)[:70]}")
                    continue
    return cached


def wiki_portrait(name, session=requests):
    """Spanish/English player biography, exact name, free-only page image on Commons."""
    if len(normalize(name).split()) < 2 or any(c in name for c in "|:/"):
        return None
    for lang in ("es", "en"):
        data = _get_json(session, f"https://{lang}.wikipedia.org/w/api.php",
                         {"action":"query", "titles":name, "prop":"pageimages|pageprops|extracts",
                          "exintro":1, "explaintext":1, "exchars":450, "piprop":"name|original",
                          "pilicense":"free", "ppprop":"wikibase_item|disambiguation"})
        for page in data.get("query",{}).get("pages",{}).values():
            props = page.get("pageprops") or {}
            qid = props.get("wikibase_item","")
            source = (page.get("original") or {}).get("source","")
            intro = normalize(page.get("extract",""))
            if ("disambiguation" in props or normalize(page.get("title","")) != normalize(name)
                    or not re.fullmatch(r"Q[0-9]+",qid)
                    or not source.startswith("https://upload.wikimedia.org/wikipedia/commons/")
                    or not re.search(r"\b(?:futbolista|footballer|soccer player|football (?:player|manager|coach)|entrenador de futbol)\b",intro)):
                continue
            filename = page.get("pageimage","")
            if not filename or re.search(r"(?i)logo|signature|escudo|autograph|statue|mural|\.svg$",filename):
                continue
            photo = _check_commons_file(name,qid,filename,session,free_index=True)
            if photo:
                photo.update(entity_kind="person",entity_qid=qid,photo_provider="Wikipedia "+lang,identity="wikipedia")
                return photo
    return None
