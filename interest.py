"""Skip stories the Chilean and Argentine football audience does not follow.

Two questions, answered from the source and the headline: is it football, and
does the headline name a club or a figure this audience knows? An owner's
approval or a manual request skips both.
"""
import re

from quality_gate import norm

OTHER_SPORTS = re.compile(
    r"\b(?:dardos?|darts|pdc|billar|snooker|poker(?! de)|ajedrez|chess|esports?|"
    r"basquet(?:bol)?|basketball|baloncesto|nba|wnba|liga nacional de basquet|"
    r"rugby|pumas 7s|six nations|voley(?:bol)?|volleyball|aclav|handball|balonmano|hockey|las leonas|"
    r"beisbol|baseball|mlb|nfl|super bowl|futbol americano|nhl|cricket|"
    r"tenis|tennis|atp|wta|copa davis|roland garros|wimbledon|padel|golf|pga|"
    r"formula (?:1|one|uno)|f1|motogp|nascar|rally|dakar|turismo carretera|automovilismo|"
    r"boxeo|boxeador\w*|ufc|mma|lucha libre|wwe|natacion|nadador\w*|atletismo|maraton|ciclismo|ciclista|"
    r"tour de francia|gimnasia (?:artistica|ritmica)|patinaje|esqui|surf|skate|turf|hipodromo|polo)\b")

# Recognised without following a foreign league every week.
FIGURES = re.compile(
    r"\b(?:messi|cristiano|ronaldo|mbappe|haaland|yamal|neymar|vinicius|vini|bellingham|salah|modric|lewandowski|"
    r"kane|rodrygo|raphinha|pedri|gavi|de bruyne|courtois|donnarumma|dembele|griezmann|luis suarez|luisito suarez|"
    r"james rodriguez|luis diaz|falcao|casemiro|rashford|van dijk|ter stegen|hakimi|endrick|cole palmer|saka|odegaard|"
    r"foden|rodri|valverde|araujo|darwin nunez|bruno fernandes|benzema|pogba|sergio ramos|keylor navas|son heung|musiala|wirtz|kimmich|havertz|isak|konate|gyokeres|"
    r"guardiola|pep|ancelotti|mourinho|klopp|zidane|luis enrique|kompany|hansi flick|flick|xabi alonso|arteta|amorim|"
    r"evra|ronaldinho|beckham|henry|ibrahimovic|zlatan|buffon|iniesta|xavi|maradona|pele|cafu|roberto carlos|"
    r"tevez|riquelme|palermo|gallardo|scaloni|scaloneta|bielsa|simeone|pochettino|barros schelotto|guillermo|demichelis|"
    r"di maria|julian alvarez|lautaro martinez|dibu|emiliano martinez|enzo fernandez|mac allister|de paul|paredes|"
    r"otamendi|cuti romero|lisandro martinez|garnacho|nico paz|mastantuono|echeverri|almada|tagliafico|dybala|icardi|"
    r"cavani|borja|driussi|armani|merentiel|martinez quarta|prestianni|ezequiel barco|marcos rojo|ander herrera|aguero|higuain|mascherano|batistuta|crespo|"
    r"alexis|vidal|gary medel|claudio bravo|pellegrini|felicevich|dario osorio|pulgar|marcelino nunez|brereton|"
    r"eduardo vargas|valdivia|zamorano|marcelo salas|jorge almiron|gustavo alvarez|holan|chiqui tapia|infantino)\b")

LOCAL_CLUBS = re.compile(
    r"\b(?:boca|xeneize\w*|river|millonario\w*|racing(?! de| santander)|independiente(?! rivadavia| del valle)|san lorenzo|"
    r"huracan|velez|estudiantes|rosario central|newells|newell s|superclasico|afa|seleccion argentina|argentina|albiceleste|"
    r"colo colo|universidad de chile|la u|universidad catolica|la roja|seleccion chilena|chile|cobreloa|palestino|"
    r"huachipato|coquimbo|ohiggins|o higgins|libertadores|sudamericana|copa america)\b")

GIANTS = re.compile(
    r"\b(?:real madrid|barcelona|barca|atletico de madrid|atletico madrid|manchester united|man united|man utd|"
    r"manchester city|man city|liverpool|arsenal|chelsea|tottenham|bayern|dortmund|psg|juventus|inter|milan|"
    r"napoli|flamengo|palmeiras|corinthians|santos)\b")

EVENTS = re.compile(r"\b(?:fifa|world cup|copa del mundo|final del mundial|mundial 20\d\d|mundial de clubes|balon de oro)\b")

# A giant alone carries the story only when the club itself makes the news.
CLUB_EVENT = re.compile(
    r"\b(?:\d+ ?[-a] ?\d+|gan\w+|vence\w*|derrot\w*|gole\w+|empat\w+|pierde\w*|cae|cayo|remont\w+|aplast\w+|humill\w+|"
    r"elimin\w+|descens\w+|corona|campeon\w*|titulo|final|clasic\w+|semifinal|papelon|arbitraje|arbitro|var|penal|expuls\w+|lider\w*|"
    r"record|crisis|despid\w+|echa|escandalo|"
    r"wins?|won|beats?|los[et]s?|draws?|title|relegat\w+|sack\w*|champions league)\b")  # Original English titles.

FOOTBALL = re.compile(
    r"\b(?:futbol|football|soccer|gol|goles|goals?|penal\w*|delantero|arquero|volante|defensor|lateral|striker|midfielder|"
    r"premier league|laliga|champions|libertadores|liga profesional|boca juniors|river plate)\b")

YOUTH = re.compile(r"\b(?:sub ?\d\d|under ?\d\d|u\d\d|futures|infantil\w*|juvenil\w*|inferiores|reserva)\b")


def error(item):
    """Why this story does not interest the audience, or an empty string."""
    if item.get("manual_requested") or item.get("archive_era") or item.get("match_result") or item.get("fixture_final"):
        return ""
    title = norm(str(item.get("title") or ""))
    summary = norm(str(item.get("description") or ""))
    section = norm(str(item.get("source_url") or "").replace("-", " ").replace("/", " "))
    # Before the rewrite, the summary may name whoever the original title hides.
    headline = norm(str(item.get("headline") or "")) or title + " " + summary
    known = bool(FIGURES.search(headline))
    other = str(item.get("sport") or "FUTBOL").upper() not in {"FUTBOL", "FOOTBALL", "SOCCER"}
    # A football summary can mention tennis in passing, so it only decides when
    # nothing in it, the title or the address says football.
    if not known and (other or OTHER_SPORTS.search(title + " " + section)
                      or OTHER_SPORTS.search(summary) and not FOOTBALL.search(" ".join((title, summary, section)))):
        return "not_football"
    if YOUTH.search(title) and not (known or LOCAL_CLUBS.search(headline)):
        return "youth_football"
    if known or LOCAL_CLUBS.search(headline) or EVENTS.search(headline):
        return ""
    if GIANTS.search(headline) and (CLUB_EVENT.search(headline) or len(set(GIANTS.findall(headline))) > 1):
        return ""
    return "unknown_protagonist"
