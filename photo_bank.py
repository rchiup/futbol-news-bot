"""Persistent, rights-checked image metadata for named people and clubs."""
import hashlib
import json
import re
from pathlib import Path
from datetime import datetime, timezone
from quality_gate import photo_safe
from portraits import normalize, _get_json, _check_commons_file, WIKIDATA_API, COMMONS_API, reusable_rights
import requests

BANK = Path(__file__).parent / "data/photo_bank.json"
CLUBS = ("Liverpool", "Manchester United", "Arsenal", "Chelsea", "Real Madrid", "Barcelona", "Bayern Munich", "Boca Juniors", "River Plate", "Colo Colo", "Universidad de Chile", "Universidad Católica", "Palmeiras", "Flamengo", "Everton", "Brentford", "Boca", "River", "Rosario Central", "Racing Club", "San Lorenzo", "PSG", "Juventus", "Manchester City", "Inter Miami")
SPORT_WORDS = ("football", "soccer", "tennis", "basketball", "golfer", "racing driver", "formula one", "futbol", "tenista", "baloncesto")

def mentioned(name, story):
    key = normalize(name)
    return bool(key and len(key) >= 4 and re.search(r"(?<!\w)" + re.escape(key) + r"(?!\w)", normalize(story)))

def entities(item, output=None):
    output = output or item
    story = str(item.get("title","")) + " " + str(item.get("description",""))
    result = {}
    for key in ("personas", "clubes", "competicion", "ciudad"):
        raw = output.get(key, [])
        if isinstance(raw, str):
            raw = [raw]
        result[key] = list(dict.fromkeys(x.strip() for x in raw[:8] if isinstance(x,str) and len(x)<=75 and mentioned(x,story))) if isinstance(raw,list) else []
    subject = output.get("visual_subject") or item.get("visual_subject","")
    if isinstance(subject,str) and len(subject.split())>=2 and mentioned(subject,story):
        result["personas"] = list(dict.fromkeys([subject]+result["personas"]))
    if item.get("headline"):
        from quality_gate import names_person, norm
        title = norm(item["headline"])
        result["personas"].sort(key=lambda p: (not names_person(title, norm(p)),
            title.find(norm(p)) if norm(p) in title else len(title)))
    result["clubes"] = list(dict.fromkeys(result["clubes"]+[c for c in CLUBS if mentioned(c,story)]))
    return result

def load_bank():
    try:
        data=json.loads(BANK.read_text(encoding="utf-8"))
        return data if isinstance(data,dict) else {}
    except (OSError,ValueError):
        return {}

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
    rows=[r for r in found.get("search",[]) if normalize(r.get("label",""))==normalize(name) and any(w in r.get("description","").lower() for w in (SPORT_WORDS if kind=="person" else ("football club","soccer club","football team","basketball team")))]
    return rows[0]["id"] if len(rows)==1 and re.fullmatch(r"Q\d+",rows[0].get("id","")) else None

def visual_rank(photo, context=()):
    width, height = photo.get("width", 0), photo.get("height", 0)
    if not width or not height:
        return (0, 0, 0)
    filename = photo.get("commons_filename", "")
    match = sum(mentioned(term, filename) for term in context)
    # Effective usable pixels after a 4:5 crop, then how much of the photo survives.
    return (match, min(1350, height, int(width / .8)), min(width / height / .8, height / width * .8))


def find_entity_photo(name, kind, session=requests, context=()):
    qid=resolve(name,kind,session)
    if not qid:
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
        if cats:
            data=_get_json(session,COMMONS_API,{"action":"query","list":"categorymembers","cmtitle":"Category:"+cats[0],"cmtype":"file","cmlimit":12})
            files += [r["title"][5:] for r in data.get("query",{}).get("categorymembers",[]) if r.get("title","").startswith("File:") and mentioned(name,r["title"])]
    candidates=[]
    for filename in list(dict.fromkeys(files))[:4]:
        photo=_check_commons_file(name,image_qid,filename,session)
        if photo:
            candidates.append(photo)
    if not candidates:
        return None
    candidates.sort(key=lambda p:visual_rank(p, context), reverse=True)
    for candidate in candidates:
        candidate.update(entity_kind=kind,entity_qid=qid,photo_provider="Wikidata photo bank")
    photo=candidates[0]
    if len(candidates)>1:
        photo["alternatives"] = candidates[1:]
    photo.update(entity_kind=kind,entity_qid=qid,photo_provider="Wikidata photo bank",verified_at=datetime.now(timezone.utc).isoformat())
    return photo

def remember(bank, info):
    """Keep up to four different files per identity, preserving the flat primary record."""
    if not reusable_rights(info) or not info.get("subject") or not info.get("image_url"):
        return False
    key = (info.get("entity_kind") or "person") + ":" + normalize(info["subject"])
    old = bank.get(key) or {}
    if old.get("entity_qid") and info.get("entity_qid") and old["entity_qid"] != info["entity_qid"]:
        return False
    files = {}
    for candidate in (old, *old.get("alternatives", []), info, *info.get("alternatives", [])):
        if candidate.get("image_url") and reusable_rights(candidate):
            files.setdefault(candidate.get("file_page") or candidate["image_url"],
                             {k:v for k,v in candidate.items() if k!="alternatives"})
    primary, *others = list(files.values())[:4]
    if others:
        primary["alternatives"] = others
    bank[key] = primary
    return old != primary


def options(info, item):
    if not isinstance(info, dict):
        return []
    valid = [{k:v for k,v in p.items() if k!="alternatives"}
             for p in (info, *info.get("alternatives", []))
             if reusable_rights(p) and photo_safe(p, item)]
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
    if cached and (not network or cached.get("entity_kind") != "club" or not groups["personas"]):
        return cached
    if network:
        for kind,names in (("person",groups["personas"]),("club",groups["clubes"])):
            if kind == "club" and cached:
                return cached
            for name in names[:2]:
                try:
                    photo=find_entity_photo(name,kind,session,groups["clubes"] + groups["competicion"])
                    choices = options(photo, item)
                    if choices:
                        if remember(bank, photo):
                            save_bank(bank)
                        return choices[0]
                except (requests.RequestException,ValueError,KeyError,TypeError):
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
                photo.update(entity_kind="person",entity_qid=qid,photo_provider="Wikipedia "+lang)
                return photo
    return None
