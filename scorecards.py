"""Final scores from ESPN scoreboard; no LLM score inference."""
from datetime import timedelta
from io import BytesIO
from pathlib import Path
import requests
from PIL import Image, ImageDraw, ImageOps
from graphics import fit_lines, font, _original_background

import json
from datetime import datetime, timezone

LEAGUES = {
    "arg.1": "Liga Argentina", "arg.copa": "Copa Argentina",
    "chi.1": "Liga Chilena", "conmebol.libertadores": "Copa Libertadores",
    "conmebol.sudamericana": "Copa Sudamericana", "uefa.champions": "Champions League",
    "eng.1": "Premier League", "esp.1": "La Liga", "ita.1": "Serie A",
    "ger.1": "Bundesliga", "fra.1": "Ligue 1", "bra.1": "Brasileirão",
}
MAJOR = ("boca", "river plate", "racing club", "independiente", "san lorenzo",
         "estudiantes", "colo colo", "universidad de chile", "universidad católica",
         "real madrid", "barcelona", "manchester united", "manchester city", "liverpool",
         "arsenal", "chelsea", "bayern", "paris saint", "juventus", "inter milan",
         "ac milan", "atlético madrid", "flamengo", "palmeiras", "santos", "corinthians")
FINALS = {"STATUS_FULL_TIME", "STATUS_FINAL", "STATUS_FINAL_PEN", "STATUS_FINAL_AET"}

def important(league, teams):
    return league in {"arg.1", "arg.copa", "chi.1", "conmebol.libertadores",
                      "conmebol.sudamericana", "uefa.champions"} or any(
        name in team["name"].casefold() for team in teams for name in MAJOR)

def snapshot(reference, session=requests, calendar_path=None):
    """Refresh upcoming matches and recent finals; isolate unavailable leagues."""
    if reference.tzinfo is None:
        reference = reference.replace(tzinfo=timezone.utc)
    # ESPN returns HTTP 400 for date ranges on soccer scoreboards.
    # Refresh today on each tick, yesterday at night and one rotating future day.
    dates = [reference.strftime("%Y%m%d")]
    if reference.hour < 10:
        dates.append((reference-timedelta(days=1)).strftime("%Y%m%d"))
    if calendar_path:
        offset = 1 + (int(reference.timestamp()) // 600) % 7
        dates.append((reference+timedelta(days=offset)).strftime("%Y%m%d"))
    cards, fixtures = [], []
    failures = []
    from concurrent.futures import ThreadPoolExecutor
    def daily_events(pair):
        league, day = pair
        try:
            response = session.get("https://site.api.espn.com/apis/site/v2/sports/soccer/"+league+"/scoreboard",
                                   params={"dates":day}, timeout=12)
            response.raise_for_status()
            events = response.json()["events"]
            return pair, events if isinstance(events,list) else None
        except (requests.RequestException, ValueError, KeyError, TypeError):
            return pair, None

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = dict(pool.map(daily_events, [(league,day) for day in dates for league in LEAGUES]))
    refreshed = set()
    for league, label in LEAGUES.items():
        try:
            events = {}
            for day in dates:
                daily = results[league,day]
                if daily is None:
                    if day == dates[0]:
                        failures.append(league)
                    continue
                for event in daily:
                    events[event["id"]] = event
                refreshed.add((label,day))
            for event in events.values():
                for comp in event.get("competitions", []):
                    teams = sorted(comp.get("competitors", []), key=lambda x:x.get("homeAway")!="home")
                    if len(teams)!=2:
                        continue
                    rows = [{"name":t["team"]["displayName"],"abbr":t["team"].get("abbreviation",""),"logo":t["team"].get("logo",""),"score":int(t["score"]) if str(t.get("score","")).isdigit() else None} for t in teams]
                    if not important(league, rows):
                        continue
                    kickoff = datetime.fromisoformat(str(comp.get("date") or event["date"]).replace("Z","+00:00"))
                    status = (comp.get("status") or event.get("status") or {}).get("type", {})
                    key = ("ucl-final-" if league=="uefa.champions" else "football-final-"+league+"-")+str(event["id"])
                    fixtures.append({"id":key,"league":label,"kickoff":kickoff.isoformat(),"state":status.get("name"),"teams":rows})
                    if status.get("name") not in FINALS or status.get("completed") is False or any(t["score"] is None for t in rows):
                        continue
                    if not timedelta(0) <= reference-kickoff <= timedelta(hours=8):
                        continue
                    a,b=rows
                    title=f"{a['name']} {a['score']}-{b['score']} {b['name']}"
                    caption=f"{title}. Final de partido en {label}."
                    if status.get("name")=="STATUS_FINAL_PEN":
                        caption+=" Se definió por penales."
                        question="¿A quién le habrías dado el primer penal?"
                    elif a["score"]==b["score"]:
                        question="¿A cuál de los dos le queda peor el empate?"
                    else:
                        winner,loser=(a,b) if a["score"]>b["score"] else (b,a)
                        margin=abs(a["score"]-b["score"])
                        if margin >= 3:
                            question=f"¿Qué falló en la defensa de {loser['name']}?"
                        elif margin == 1:
                            question=f"¿Qué le faltó a {loser['name']} para empatar?"
                        else:
                            question=f"¿Quién fue la figura de {winner['name']}?"
                    scorers=[]
                    for detail in comp.get("details") or []:
                        # Omit ambiguous scorer attribution and shootout attempts.
                        if not detail.get("scoringPlay") or detail.get("ownGoal") or status.get("name")=="STATUS_FINAL_PEN":
                            continue
                        players=detail.get("athletesInvolved") or []
                        if len(players)==1 and players[0].get("displayName"):
                            minute=(detail.get("clock") or {}).get("displayValue") or ""
                            scorers.append((players[0]["displayName"]+" "+minute).strip())
                    if 0 < len(scorers) == a["score"]+b["score"] <= 4:
                        caption+=" Goles: "+", ".join(scorers)+"."
                    caption+=" "+question
                    cards.append({"id":key,"title":title,"headline":title,"description":caption,"match_question":question,"caption":caption+" Datos: ESPN.","score":1000,"sport":"FUTBOL","category":"PARTIDOS","source":"ESPN","published_at":reference.isoformat(),"status":"draft","match_result":rows,"competition_label":label,"fixture_final":True,"kickoff":kickoff.isoformat()})
        except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
            failures.append(league)
    if calendar_path:
        path=Path(calendar_path)
        previous={}
        try:
            previous=json.loads(path.read_text(encoding="utf-8"))
        except (OSError,ValueError):
            pass
        # Stale calendar entries are for display only, never a publishing source.
        current = {x["id"] for x in fixtures}
        for old in previous.get("fixtures",[]):
            try:
                start = datetime.fromisoformat(old["kickoff"]).astimezone(reference.tzinfo)
                if (old["id"] not in current and reference-timedelta(days=1) <= start <= reference+timedelta(days=8)
                        and (old["league"],start.strftime("%Y%m%d")) not in refreshed):
                    fixtures.append(old)
            except (ValueError, KeyError, TypeError):
                continue
        data={"updated_at":reference.isoformat(),"unavailable_leagues":failures,"fixtures":sorted({x["id"]:x for x in fixtures}.values(),key=lambda x:x["kickoff"])}
        path.parent.mkdir(parents=True,exist_ok=True)
        tmp=path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data,ensure_ascii=False,separators=(",",":")),encoding="utf-8")
        tmp.replace(path)
    return cards

def results(reference, session=requests, calendar_path=None):
    return snapshot(reference, session=session, calendar_path=calendar_path)

def render(item, destination, brand):
    im = _original_background((88,212,234)).convert("RGB")
    d = ImageDraw.Draw(im)
    d.text((60,65),brand,font=font(40),fill="white")
    d.text((540,245),str(item.get("competition_label","CHAMPIONS LEAGUE")).upper(),font=font(48),fill="white",anchor="mm")
    d.text((540,325),"RESULTADO FINAL",font=font(32),fill=(88,212,234),anchor="mm")
    for x,t in zip((255,825),item["match_result"]):
        logo=t["logo"]
        try:
            if not logo.startswith("https://a.espncdn.com/"): raise ValueError("unknown crest host")
            r=requests.get(logo,timeout=8,allow_redirects=False)
            r.raise_for_status()
            pic=ImageOps.contain(Image.open(BytesIO(r.content)).convert("RGBA"),(230,230))
            im.paste(pic,(x-pic.width//2,490-pic.height//2),pic)
        except (requests.RequestException,ValueError,OSError):
            d.text((x,490),t["abbr"],font=font(70),fill="white",anchor="mm")
        face, lines = fit_lines(d, t["name"], 445, top_size=46, max_lines=2)
        for j, line in enumerate(lines):
            d.text((x,795+j*56),line,font=face,fill="white",anchor="mm")
    a,b=item["match_result"]
    d.text((540,665),f"{a['score']} - {b['score']}",font=font(150),fill="white",anchor="mm")
    if item.get("match_question"):
        face, lines = fit_lines(d, item["match_question"], 940, top_size=50, max_lines=2)
        for j, line in enumerate(lines):
            d.text((540,962+j*66),line,font=face,fill=(88,212,234),anchor="mm")
    d.line((60,1120,1020,1120),fill=(88,212,234),width=3)
    d.text((60,1170),"INFORMACIÓN DEPORTIVA  /  ESPN",font=font(26),fill="white")
    destination=Path(destination)
    destination.parent.mkdir(parents=True,exist_ok=True)
    im.save(destination,quality=94)
    return destination
