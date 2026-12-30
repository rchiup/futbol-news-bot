"""Bounded, rotating SPARQL roster warmup plus recent newsroom entities."""
import json
import os
import time
from pathlib import Path
from urllib.parse import unquote, urlsplit
import requests
from portraits import THROTTLED
from photo_bank import entities, load_bank, save_bank, find_entity_photo, remember, wiki_portrait, SEARCH_VERSION, good_enough
from openverse_photos import find_openverse_photo
from portraits import normalize, _check_commons_file, download_portrait, USER_AGENT

# League IDs resolved by exact labels through Wikidata, not guessed identifiers.
LEAGUES = ("Argentine Primera División", "Primera División de Chile", "Premier League", "La Liga",
           "Serie A", "Bundesliga", "Ligue 1", "Campeonato Brasileiro Série A", "Major League Soccer",
           "Liga MX", "Eredivisie", "Primeira Liga", "Saudi Pro League", "Categoría Primera A",
           "Uruguayan Primera División", "Liga Profesional de Fútbol Paraguayo", "Liga 1 (Peru)",
           "EFL Championship", "Primera Nacional", "Primera B de Chile")
ROSTER_PAGE = 120
SPORTS = ("Formula One", "tennis")
CURSOR = Path("data/photo_bank_cursor.json")

def discover_roster(league, offset=0, session=requests):
    # League membership and active team statements. Exclude ended player spells.
    search=session.get("https://www.wikidata.org/w/api.php",params={"action":"wbsearchentities","search":league,"language":"en","format":"json","limit":8},headers={"User-Agent":USER_AGENT},timeout=15)
    search.raise_for_status()
    candidates=[r for r in search.json().get("search",[]) if normalize(r.get("label",""))==normalize(league) and any(w in r.get("description","").lower() for w in ("league","football division","basketball league","racing","sport"))]
    if len(candidates)==1:
        qid=candidates[0].get("id","")
    else:
        titles = {"Primera División de Chile":"Chilean Primera División",
                  "Serie A":"Serie A", "Argentine Primera División":"Argentine Primera División"}
        result=session.get("https://en.wikipedia.org/w/api.php",
                           params={"action":"query","prop":"pageprops","titles":titles.get(league,league),
                                   "redirects":1,"format":"json"},headers={"User-Agent":USER_AGENT},timeout=12)
        result.raise_for_status()
        pages=list(result.json().get("query",{}).get("pages",{}).values())
        if len(pages)!=1 or "disambiguation" in pages[0].get("pageprops",{}):
            return []
        qid=pages[0].get("pageprops",{}).get("wikibase_item","")
    import re
    if not re.fullmatch(r"Q\d+",qid):
        return []
    # Current squads only: open-ended memberships of players born after 1975.
    # The old query also walked every historical player without an end date,
    # which made the endpoint time out (HTTP 500/429) for big leagues.
    query="""SELECT DISTINCT ?person ?personLabel ?photo WHERE {
      { SELECT DISTINCT ?team WHERE { ?team wdt:P118 wd:%s. } }
      ?person p:P54 ?membership. ?membership ps:P54 ?team.
      FILTER NOT EXISTS { ?membership pq:P582 ?end. }
      ?person wdt:P18 ?photo; wdt:P31 wd:Q5; wdt:P569 ?born.
      FILTER(YEAR(?born) >= 1975)
      SERVICE wikibase:label { bd:serviceParam wikibase:language "es,en". }
    } LIMIT %d OFFSET %d""" % (qid,ROSTER_PAGE,offset)
    return sparql(query, session)


def sparql(query, session=requests, attempts=3):
    """Wikidata asks bots to back off on 429/5xx and honour Retry-After."""
    response=None
    for attempt in range(attempts):
        response=session.get("https://query.wikidata.org/sparql",params={"query":query,"format":"json"},
                             headers={"User-Agent":USER_AGENT,"Accept":"application/sparql-results+json"},timeout=65)
        if getattr(response,"status_code",200) in (429,500,502,503,504) and attempt < attempts-1:
            try:
                wait=int(response.headers.get("Retry-After") or 0)
            except (TypeError,ValueError):
                wait=0
            wait=min(60,wait or 10*(attempt+1))
            print(f"[BANK] SPARQL HTTP {response.status_code}, retrying in {wait}s")
            time.sleep(wait)
            continue
        break
    response.raise_for_status()
    return response.json().get("results",{}).get("bindings",[])

def warm_rosters(bank, budget_seconds=900):
    """Sweep every league each run (one page each) until the time budget ends."""
    deadline=time.monotonic()+budget_seconds
    for _ in range(len(LEAGUES)):
        if time.monotonic()>=deadline:
            break
        warm_one_league(bank, deadline)

def warm_one_league(bank, deadline):
    try:
        cursor=json.loads(CURSOR.read_text())
    except (OSError,ValueError):
        cursor={}
    league=LEAGUES[int(cursor.get("league",0))%len(LEAGUES)]
    offset=int(cursor.get(league,0))
    added=0
    try:
        rows=discover_roster(league,offset)
        for row in rows:
            if time.monotonic()>=deadline:
                break
            name=row["personLabel"]["value"]
            qid=row["person"]["value"].rsplit("/",1)[-1]
            filename=unquote(urlsplit(row["photo"]["value"]).path.rsplit("/",1)[-1])
            key="person:"+normalize(name)
            if not name or name==qid or len(bank.get(key,{}).get("alternatives",[])) >= 3:
                continue
            try:
                photo=_check_commons_file(name,qid,filename)
                if photo:
                    photo.update(entity_kind="person",entity_qid=qid,photo_provider="Wikidata roster")
                    if not remember(bank,photo):
                        continue
                    added+=1
                    if added%10==0:
                        save_bank(bank)
            except (requests.RequestException,ValueError,KeyError,TypeError):
                pass
            time.sleep(0.25)
        save_bank(bank)
        print(f"[BANK] {league} offset {offset}: {len(rows)} rows, +{added} photos, bank={len(bank)}")
        cursor[league]=offset+ROSTER_PAGE if len(rows)==ROSTER_PAGE else 0
    except (requests.RequestException,ValueError,KeyError,TypeError) as exc:
        status=getattr(getattr(exc,"response",None),"status_code","")
        print("[BANK] Roster discovery unavailable:",league,type(exc).__name__,status)
    cursor["league"]=(int(cursor.get("league",0))+1)%len(LEAGUES)
    CURSOR.parent.mkdir(parents=True,exist_ok=True)
    CURSOR.write_text(json.dumps(cursor,indent=2)+"\n")

def upgrade_old_entries(bank, limit=80, budget_seconds=600):
    """People saved before the wider search keep one old photo: look again, a few per run."""
    deadline = time.monotonic() + budget_seconds
    pending = [k for k, v in bank.items() if k.startswith("person:") and v.get("search_version") != SEARCH_VERSION]
    # Whoever has the worst photo goes first.
    pending.sort(key=lambda k: good_enough(bank[k]))
    better = postponed = 0
    for key in pending[:limit]:
        if time.monotonic() >= deadline:
            break
        before = bank[key]["image_url"]
        try:
            photo = find_entity_photo(bank[key].get("subject", ""), "person",
                                      qid=bank[key].get("entity_qid") or bank[key].get("wikidata_id"))
            if photo:
                # Start over: the older files were matched by title alone.
                bank.pop(key)
                remember(bank, photo)
            elif not THROTTLED:
                bank[key]["unverified"] = True
                bank[key].pop("alternatives", None)
        except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
            print("[BANK] Upgrade postponed:", key, type(exc).__name__)
            postponed += 1
            if postponed >= 4 and not better:
                break
            time.sleep(5)
            continue
        bank[key]["search_version"] = SEARCH_VERSION
        better += bank[key]["image_url"] != before
        time.sleep(1)
    save_bank(bank)
    print(f"[BANK] Upgraded {better} photos, {max(0, len(pending) - limit)} people left")


def fill_cache(bank, limit=80, budget_seconds=300):
    """Download each photo once, slowly, so the news engine does not hit Commons limits."""
    root = os.getenv("PHOTO_CACHE", "").strip()
    if not root:
        return
    from portraits import photo_cache_path
    deadline = time.monotonic() + budget_seconds
    wanted = {}
    for entry in bank.values():
        for photo in (entry, *entry.get("alternatives", [])):
            if str(photo.get("image_url")).startswith("https://upload.wikimedia.org/wikipedia/commons/"):
                wanted[photo_cache_path(photo["image_url"])] = photo
    folder = Path(root).expanduser()
    for old in folder.glob("*.jpg"):
        if old not in wanted:
            old.unlink()
    done = failed = 0
    scratch = Path("output/portraits/cache-fill.jpg")
    for path, photo in wanted.items():
        if done + failed >= limit or time.monotonic() >= deadline:
            break
        if path.exists() or (photo.get("entity_kind") != "club" and not good_enough(photo)):
            continue
        try:
            download_portrait(photo, scratch)
            done += 1
        except (requests.RequestException, OSError, ValueError) as exc:
            failed += 1
            print("[CACHE]", photo.get("subject"), type(exc).__name__, str(exc)[:70])
            if failed >= 4 and not done:
                print("[CACHE] Commons is throttling this runner; the next run gets another IP")
                break
        time.sleep(1.5)
    scratch.unlink(missing_ok=True)
    if done and os.getenv("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
            output.write("new_photos=true\n")
    print(f"[CACHE] +{done} photos, {failed} failed, {len(list(folder.glob('*.jpg')))} stored")


def main():
    bank=load_bank()
    fill_cache(bank)  # First, before the lookups below spend this runner's allowance.
    try:
        warm(bank)
    finally:
        fill_cache(bank)


def warm(bank):
    warm_rosters(bank, budget_seconds=300)
    upgrade_old_entries(bank)
    queue=json.loads(Path("data/queue.json").read_text())
    from quality_gate import photo_safe
    for item in queue:
        info = item.get("portrait_info")
        if info and photo_safe(info, item):
            remember(bank, info)
    save_bank(bank)
    attempted=0
    seen=set()
    deadline = time.monotonic() + 240
    for item in reversed(queue):
        if item.get("sport","FUTBOL") != "FUTBOL":
            continue
        groups=entities(item,item.get("visual_entities") or item)
        for kind,names in (("person",groups["personas"]),("club",groups["clubes"])):
            for name in names:
                key=kind+":"+normalize(name)
                if key in seen or (key in bank and (kind=="club" or bank[key].get("search_version")==SEARCH_VERSION)):
                    continue
                if kind == "person" and len(normalize(name).split()) < 2:
                    continue
                if attempted>=24 or time.monotonic() >= deadline:
                    return
                seen.add(key)
                attempted+=1
                lookups = [lambda: find_entity_photo(name,kind)]
                if kind == "person":
                    lookups.append(lambda: wiki_portrait(name))
                    lookups.append(lambda: find_openverse_photo(name,kind=kind))
                for lookup in lookups:
                    try:
                        photo=lookup()
                        if photo and photo_safe(photo,item) and remember(bank,photo):
                            save_bank(bank)
                            break
                    except (requests.RequestException,ValueError,KeyError,TypeError):
                        continue
                time.sleep(1)

if __name__=="__main__":
    main()
