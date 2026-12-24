"""Source-checked archive and explainers. Facts are not generated from RSS."""
from pathlib import Path
import social_learning
import platform_strategy
from PIL import Image, ImageDraw
from graphics import font, fit_lines

# Editorial copy, source, story beats, and a question tailored to each match.
ARCHIVE = (
    ("chile-2015", "Chile 2015", "Chile ganó su primera Copa América por penales",
     "CONMEBOL", "https://cdn.conmebol.com/wp-content/uploads/documents/copaamericaweb-es.pdf#page=78",
     [("0-0", "Chile y Argentina empataron sin goles en la final de la Copa América de 2015."),
      ("4-1", "La Roja se impuso en la tanda de penales contra Argentina."),
      ("1ª", "Fue la primera Copa América de Chile.")],
     "¿Qué penal de esa final volverías a ver?"),
    ("river-2018", "Madrid 2018", "River y Boca cerraron una era de la Libertadores",
     "CONMEBOL", "https://cdn.conmebol.com/wp-content/uploads/2019/04/2018-Reinvirtiendo-en-el-Futbol-CONMEBOL.pdf#page=15",
     [("2018", "En 2018, River y Boca disputaron la última final de ida y vuelta de la Libertadores."),
      ("Madrid", "River levantó la Copa en el Santiago Bernabéu."),
      ("2019", "Desde la edición siguiente, el título se define a partido único.")],
     "¿Volverías a las finales de ida y vuelta?"),
    ("argentina-2022", "Qatar 2022", "Argentina fue campeona pese al triplete de Mbappé",
     "FIFA", "https://www.fifa.com/es/articles/argentina-le-gano-por-penales-a-francia-y-se-consagro-campeon-del-mundo",
     [("3 goles", "Mbappé marcó los tres goles de Francia en la final del Mundial de 2022."),
      ("3-3", "Argentina y Francia llegaron empatadas al final del alargue."),
      ("4-2", "Argentina se impuso en los penales y consiguió su tercera Copa del Mundo.")],
     "¿Quién jugó mejor esa final, Messi o Mbappé?"),
    ("liverpool-2005", "Estambul 2005", "Liverpool fue campeón tras ir tres goles abajo",
     "UEFA", "https://www.uefa.com/uefachampionsleague/news/0253-0d7b89fe7b7f-c91716d11bdf-1000--2004-05-liverpool-belief-defies-milan/",
     [("3-0", "El Milan le ganaba por tres goles al Liverpool al descanso de la final de Champions de 2005."),
      ("3-3", "Liverpool igualó y el empate se mantuvo hasta el final del alargue."),
      ("3-2", "Liverpool ganó la tanda de penales y consiguió su quinta Copa de Europa.")],
     "¿Qué otra remontada de Champions pondrías a ese nivel?"),
    ("chile-1962", "Chile 1962", "Chile se quedó con el tercer lugar del Mundial de 1962",
     "FIFA", "https://www.fifa.com/es/articles/los-estadios-con-mas-partidos-en-la-historia-de-la-copa-mundial",
     [("1962", "Chile llegó a las semifinales del Mundial de 1962 como anfitrión."),
      ("4-2", "Brasil venció a Chile en semifinales y luego levantó la Copa."),
      ("3º", "La Roja cerró el Mundial en el tercer puesto.")],
     "¿Qué selección chilena habría llegado más lejos jugando en casa?"),
)


def archive_story(index, local):
    key, era, title, source, url, panels, question = ARCHIVE[index]
    # Include the numbers explicitly in the copy, including for audio-only viewers.
    lines = [line for _, line in panels]
    if key == "chile-2015":
        lines[1] = "La Roja se impuso 4-1 en los penales."
    elif key == "argentina-2022":
        lines[1:] = ["El alargue terminó 3-3.", "Argentina ganó 4-2 en los penales y levantó su tercera Copa del Mundo."]
    elif key == "liverpool-2005":
        lines[1:] = ["El alargue terminó 3-3.", "Liverpool ganó 3-2 en los penales y levantó su quinta Copa de Europa."]
    elif key == "chile-1962":
        lines[1] = "Brasil venció 4-2 a Chile en semifinales y luego levantó la Copa."
    caption = " ".join(lines)
    headline = title if era[-4:] in title else era[-4:] + " · " + title
    return dict(id="archivo-"+key, archive_era=era, archive_question=question,
                stat_panels=panels, source=source, source_url=url, title=headline, headline=headline,
                description=caption, caption=caption, status="draft", score=90, category="PARTIDOS",
                sport="FUTBOL", llm_provider="verified_archive", published_at=local.isoformat(),
                editor_ready_at=local.isoformat(), queued_at=local.isoformat())


def enqueue(queue, local):
    if not 11 <= local.hour < 20:
        return
    previous = [r for r in queue if r.get("archive_era")]
    if any(r.get("queued_at","")[:10] == local.date().isoformat() for r in previous):
        return
    used = {r["id"] for r in previous}
    for i, record in enumerate(ARCHIVE):
        if "archivo-"+record[0] not in used:
            queue.append(archive_story(i, local))
            return


def panels(row):
    if row.get("stat_panels"):
        return [*row["stat_panels"], ("Debate", row["archive_question"])]
    if not row.get("match_result") and social_learning.section(row) != "Actualidad":
        sentences = platform_strategy.facts(row)
        if (2 <= len(sentences) <= 4 and not platform_strategy.SENSITIVE.search(" ".join(sentences))
                and all(24 <= len(line) <= 112 and line.endswith((".", "!"))
                        and not line.endswith("...") and not line.count('"') % 2
                        and line.count("“") == line.count("”") for line in sentences)):
            return [(label, line) for label, line in zip(("La noticia", "La clave", "Contexto", "Detalle"), sentences)]
    teams = row.get("match_result")
    if not (row.get("fixture_final") and teams and len(teams)==2
            and all(isinstance(t.get("score"),int) for t in teams)):
        return []
    a,b = teams
    total = a["score"]+b["score"]
    if total == 0:
        return []
    return [(str(t["score"]), "Goles de " + t["name"]) for t in teams] + [
        (str(total), "Goles entre ambos equipos, sin contar la tanda de penales.")] + (
        [("Debate",row["match_question"])] if row.get("match_question") else [])


def slides(row, directory, brand):
    pages = panels(row) + row.get("market_digest", [])
    paths = []
    for n,(value,body) in enumerate(pages,2):
        image = Image.new("RGB",(1080,1350),"#08131f")
        d = ImageDraw.Draw(image)
        accent = "#caff52" if value!="Debate" else "#ffae63"
        d.text((70,72),brand,font=font(43),fill="white")
        d.text((1008,72),f"{n:02} / {len(pages)+1:02}",anchor="ra",font=font(42),fill=accent)
        d.line((70,165,1010,165),fill="#465261",width=3)
        label = row.get("archive_era") or row.get("competition_label") or ("FINAL" if row.get("match_result") else social_learning.section(row))
        if (value,body) in row.get("market_digest", []):
            label = "Más del mercado hoy"
        d.text((70,243),label.upper(),font=font(52),fill=accent)
        big,lines = fit_lines(d,value,930,300,1)
        d.text((68,430),lines[0],font=big,fill=accent,anchor="lt")
        face,lines = fit_lines(d,body,926,78,5)
        d.multiline_text((70,765),"\n".join(lines),font=face,fill="white",spacing=9,anchor="la")
        d.rectangle((70,1300,1010,1307),fill="#283947")
        d.rectangle((70,1300,70+int(940*n/(len(pages)+1)),1307),fill=accent)
        dest = Path(directory)/(row["id"]+"-"+str(n)+".jpg")
        dest.parent.mkdir(parents=True,exist_ok=True)
        image.save(dest,quality=94)
        paths.append(dest)
    return paths


def market_roundup(row, queue, local):
    """Add two other published updates to one evening market carousel."""
    if local.hour < 19 or social_learning.section(row) != "Mercado de pases" or not panels(row):
        return []
    from datetime import datetime, timedelta
    from news_novelty import shared_protagonist
    updates = []
    seen = [row]
    for previous in reversed(queue):
        if not previous.get("instagram_media_id"):
            continue
        try:
            posted = datetime.fromisoformat(previous["posted_at"]).astimezone(local.tzinfo)
            published = datetime.fromisoformat(previous["published_at"]).astimezone(local.tzinfo)
        except (TypeError, KeyError, ValueError):
            continue
        if posted.date() != local.date() or posted > local:
            continue
        if previous.get("market_digest"):
            return []
        if (len(updates) >= 2 or published.date() != local.date()
                or not timedelta() <= local-published <= timedelta(hours=8)
                or previous.get("quality_hold") or previous.get("archive_era")
                or social_learning.section(previous) != "Mercado de pases"
                or any(shared_protagonist(previous, other) for other in seen)):
            continue
        line = platform_strategy.headline(previous)
        if 24 <= len(line) <= 85 and not line.endswith(("?", "...")) and not platform_strategy.SENSITIVE.search(line):
            updates.append((posted.strftime("%H:%M"), line))
            seen.append(previous)
    return updates if len(updates) == 2 else []
