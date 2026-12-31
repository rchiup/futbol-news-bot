"""Conservative checks on explicit editorial promises, including shortened copy."""
import re
import unicodedata


def plain(text):
    return "".join(c for c in unicodedata.normalize("NFKD", text.lower())
                   if not unicodedata.combining(c))


def _bare(text):
    """Without accents, but with the capitals that mark a name."""
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


NUM = r"(?<!\w)(?:\d{1,3}(?:[., ]\d{3})+|\d+)(?:[.,]\d+)?(?!\w)"
COUNT = NUM + r"(?:\s+mil)?"
FANS = r"(?:hinchas?|fanaticos?|espectadores?|personas?|visitantes?|simpatizantes?|turistas?|aficionados?|asistentes?|fans?|supporters?)"
CROWD = r"(?<![\d.,])(?!(?:19|20)\d\d\s)" + COUNT + r"\s+(?:de\s+)?" + FANS + r"\b"
RATE = NUM + r"\s*(?:%|por ciento|percent\b)"
MONEY = r"(?:[$€£]\s*" + NUM + r"|" + NUM + r"\s*(?:millones?|millon|mil|euros?|pesos?|dolares?|libras?|million|billion)\b)"
BAN = (r"\b(?:\d+|un[ao]?|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez)\s+"
       r"(?:fechas?|jornadas?|partidos?|meses?|anos?|dias?|semanas?)\b|"
       r"\b(?:multa de|inhabilitacion perpetua|sin sancion|absuelt[oa]s?|sancion economica de)\b")
FIGURES = r"\b(?:cifras?|sus numeros|los numeros|en numeros|estadisticas|cuantos?|cuantas?|promedio|porcentaje|recaudacion|facturacion|monto|precio de)\b"
GENERIC = r"\b(?:esto legitima la expectativa|marcara la historia del futbol|los datos hablan por si solos|los numeros hablan por si solos|sufrio las consecuencias de las rojas|abre el debate sobre la necesidad)\b"


def measures(text):
    # A year, age, match score or date isn't evidence for a statistical claim.
    clean = re.sub(r"\b(?:19|20)\d\d\b|\b\d+\s*[-:–‑/]\s*\d+\b|\b\d+\s+anos\b", "", text)
    return re.findall(NUM, clean)


def figure(text):
    return re.sub(r"(?<=\d)[., ](?=\d{3}\b)", "", text).replace(",", ".")


def requirements(title):
    title = plain(title)
    if re.search(r"\b(?:confirmadas? las sanciones|sanciones para|fechas de suspension|cuantas fechas|castigo para|la sancion (?:para|que recibio))\b", title):
        return "sanction", BAN
    if re.search(FIGURES, title) or re.search(r"\b(?:asistencia de publico|multitud de hinchas|cantidad de hinchas|numero de hinchas|cantidad de espectadores|asistencia record|record de asistencia)\b", title):
        if (re.search(r"\b" + FANS + r"\b", title) or "asistencia" in title) and not re.search(r"precio|recaudacion|porcentaje", title):
            return "attendance", CROWD
        if "porcentaje" in title:
            return "percentage", RATE
        if re.search(r"\b(?:facturacion|precio|monto|recaudacion|cuanta plata|cuanto dinero|cuanto (?:cuesta|cobra|vale|pago|pagara|gana))\b", title):
            return "amount", MONEY
        return "number", None
    if re.search(r"\b(?:el record de|romp\w* (?:un|el) record|bat\w* (?:el|un) record|record (?:mundial|historico|de goles))\b", title):
        return "record", None
    return "", None


def evidence(text, kind, pattern):
    if pattern:
        return re.findall(pattern, text)
    if kind == "record":
        return re.findall(COUNT + r"\s+(?:goles|tantos|asistencias|triunfos|victorias|titulos|partidos|adelantamientos|minutos|puntos|finales|segundos|dias|anos y \d+ dias)\b", text)
    return measures(text)


def social_dispute(row):
    raw = plain(" ".join(str(row.get(k) or "") for k in ("title", "description", "headline")))
    return bool(re.search(r"\b(?:posteos?|publicacion(?:es)?|fotos?|instagram|tuit|tweet|redes sociales)\b", raw)
                and re.search(r"\b(?:polemica|criticas|criticaron|repudio|cuestionaron|indignacion)\b", raw))


def reaction_error(row, source, presented):
    """A reaction needs a concrete reason and, if promised, a named response."""
    if not social_dispute(row):
        return ""
    if re.search(r"\b(?:musulman\w*|islam\w*|religio\w*|haram)\b", presented) and not re.search(
            r"\b(?:musulman\w*|islam\w*|religio\w*|haram|muslim\w*)\b", source):
        return "unsupported_religious_context"
    if not row.get("article_context") and not row.get("supporting_source"):
        return "missing_reaction_source"
    # Don't accept 'por la foto' or 'por su publicación' as an explanation.
    reason = re.sub(r"\bpor (?:subir|compartir|publicar|mostrar|postear) (?:una? |la |el |su )?(?:foto|posteo|imagen|publicacion)\b", "", presented)
    if not re.search(r"\b(?:por (?:\w+(?:ar|er|ir)|ser|haber)|porque|por que|le reprocharon que|le cuestionaron que|al considerar que)\b", reason):
        return "missing_criticism_reason"
    if re.search(r"\b(?:musulman\w*|islam\w*|religio\w*|haram|muslim\w*)\b", source) and not re.search(
            r"\b(?:musulman\w*|islam\w*|religio\w*|haram)\b", presented):
        return "missing_criticism_reason"
    if re.search(r"\b(?:la banca de|defendio|respaldo|respaldarlo|salio a bancar|defensa de)\b", source):
        copy = str(row.get("caption") or "") + " " + str(row.get("headline") or "")
        names = re.findall(r"\b[A-ZÁÉÍÓÚÑ][a-záéíóúñü]{2,}(?: [A-ZÁÉÍÓÚÑ][a-záéíóúñü]{2,})?", copy)
        # The speaker must occur in the reporting and in the actual cut.
        if not any(plain(n) in source and plain(n) in presented and re.search(
                r"\b" + re.escape(plain(n)) + r"\b(?:, [^,.]{2,60},)? (?:le |lo |la |tambien |se )*(?:respondio|comento|escribio|defendio|banco|respaldo|dejo|publico|dijo|contesto|reacciono)\b", presented)
                for n in names):
            return "missing_named_response"
        if not re.search(r"\b(?:respondio|comento|escribio|dejo|dijo|contesto|reacciono)\b[^.!?]{4,}|[«“\"][^»”\"]{3,}", presented):
            return "missing_response_detail"
    return ""


# "Bayern responde", "Paratici rompe el silencio": the reader comes for what they said or did.
PROMISE = (r"\b(?:respond(?:e|en|io|ieron)|contest(?:a|an|o|aron)|reaccion(?:a|an|o|aron)|(?:rompe|rompen|rompio|rompieron) el silencio|"
           r"se pronuncian?|se pronuncio|se refier(?:e|en) a|se refirio a|habl(?:a|o) (?:de|del|sobre)|"
           r"(?:manda|mando|envia|envio|deja|dejo) (?:un |una |su )?(?:\w+ )?(?:mensaje|recado|dardo|indirecta)|aclar(?:a|o))\b(?!.{0,40} con (?:un |dos |tres )?(?:gol|goles|doblete|triplete|triunfo|victoria)\b)")
_SAID = (r"(?:dij|dic|explic|afirm|asegur|sostuv|sostien|sosten|señal|senal|remarc|coment|respond|contest|aclar|admit|reconoc|confes|cont|revel|"
         r"declar|manifest|consider|advirt|adviert|insist|destac|escrib|public|recalc|cree|opin|agreg|sum)\w*")
STATEMENT = (rf"\b{_SAID}(?: [\w,]+){{0,4}} que(?: \w+){{3,}}|"
             r"\b(?:pidio|pide|nego|niega|descarto|descarta|admitio|confirmo|confirma|propuso|reclamo|exigio|exige|cuestiono|cuestiona|"
             r"critico|critica|rechazo|rechaza|agradecio|agradece|felicito|defendio|defiende|acuso|acusa|prometio|promete|desmintio|desmiente|"
             r"publico|subio|compartio|posteo|escribio)(?: \w+){3,}|"
             r'["“«][^"”»]{8,}["”»]')


def unkept_promise(headline, caption):
    """The cover announces an answer and the text never gives it."""
    return bool(re.search(PROMISE, plain(headline)) and not re.search(STATEMENT, plain(caption)))


# Years of the football World Cups. Any other one (clubs, under-20, volleyball, basketball) has to be
# written with that same year in the source.
WORLD_CUPS = {1930, 1934, 1938, *range(1950, 2100, 4)}
WOMEN_CUPS = set(range(1991, 2100, 4))
_CUP = r"\b(?:mundial|copa del mundo|world cup)(?: (?:femenin[oa]|masculin[oa]|juvenil|sub ?-?\d\d|(?:de |del |de la |de los )(?!(?:19|20)\d\d)\w+)){0,2}"


def invented_world_cup(copy, source):
    """"Messi predijo su Mundial 2011": 2011 was the interview."""
    copy, source = plain(copy), plain(source)
    written = {int(y) for pair in re.findall(_CUP + r",? (?:de |del |in )?((?:19|20)\d\d)\b|\b((?:19|20)\d\d) (?:[\w'’.-]+ ){0,3}?(?:world cup|mundial)\b", source)
               for y in pair if y}
    cited = {int(y) for y in re.findall(_CUP + r" (?:de |del )?((?:19|20)\d\d)\b", copy)}
    known = {int(y) for y in re.findall(r"\b(?:19|20)\d\d\b", source)}
    women = re.search(r"\b(?:femenin\w*|women\w*|uswnt|lionesses|jugadoras|futbolista argentina|nwsl)\b", copy + " " + source)
    return any(y not in written and not (y in WORLD_CUPS and y in known) and not (women and y in WOMEN_CUPS) for y in cited)


_NAME = r"[A-ZÁÉÍÓÚÑ][\w'’-]{2,}"
_PARENT = re.compile(rf"\b(?:hij[oa]s?|hijastr[oa]s?) (?:de |del )(?:(?!del? )[a-záéíóúñ]+ ){{0,4}}({_NAME}(?: {_NAME}){{0,2}})"
                     rf"|\b(?:son|daughter|child) of ({_NAME}(?: {_NAME}){{0,2}})|({_NAME}(?: {_NAME}){{0,2}})['’]s (?:\w+ )?(?:son|daughter)\b")


def _parents(text, full=False):
    """With full, only name and surname count: "son of Celtic's shareholder" names nobody."""
    return {w for groups in _PARENT.findall(text) for name in groups if len(name.split()) > full
            for w in plain(name).split() if len(w) > 2}


def wrong_parent(headline, caption, source):
    """Only judged when the source names the father or mother in so many words."""
    real = _parents(source, full=True)
    if not real:
        return False
    if any(not _parents(m.group()) & real for text in (headline, caption) for m in _PARENT.finditer(text)):
        return True
    # "mientras su hijo escapaba" makes the child belong to whoever the headline names.
    loose = re.search(r"\b(?:su|el|la|sus|los|las) hij[oa]s?\b(?! (?:de|del)\b)", plain(headline))
    return bool(loose and not real & set(re.findall(r"\w+", plain(headline))))


# "Maguire no debió cobrar penal": players win or concede penalties and see cards. Only referees,
# VAR and the bodies that run the game give them.
_RULING = (r"(?:(?:no )?(?:debio|debe|pudo|quiso|tuvo que) )?(?:cobr(?:a|o|ar)|pit(?:a|o|ar)|sancion(?:a|o|ar)|anul(?:a|o|ar)|expuls(?:a|o|ar)|amonest(?:a|o|ar))\b")
_CALL = (r"(?:cobr|pit|sancion)\w+ (?:un |el |ese |aquel |mal (?:un |el )?)?(?:penal(?:ti|ty)?|offside|tiro libre)\b|"
         r"anul\w+ (?:un |el |ese |su )?(?:gol|penal(?:ti|ty)?)\b|(?:expuls|amonest)\w+ a\b")
_AUTHORITY = (r"\b(?:arbitr\w*|juez\w*|jueces|linea|var|avar|fifa|uefa|conmebol|afa|fa|sfa|anfp|pro ref|pgmol|liga|premier|laliga|federacion|"
              r"tribunal|comite|panel|tas|cas|comision|reglas?|reglamento|offside)\b")
_REF_WORD = r"(?:[Rr]eferees?|[Áá]rbitr[oa]s?|[Aa]rbitro|[Jj]uez(?: de línea)?|VAR|[Oo]fficials?|[Uu]mpire|[Ll]inesman)"


def _referees(source):
    """Words of every name the source presents as a referee: "referee Jarred Gillett", "Paul Howard, the VAR"."""
    person = rf"{_NAME}(?: {_NAME}){{0,2}}"
    found = re.findall(rf"\b{_REF_WORD}(?:,| [a-záéíóúñ]+){{0,2}} ({person})|({person}),? (?:the |el |la |fue el |was the )?(?:\w+ )?{_REF_WORD}\b", source)
    # "Gonzalo Pereira había sancionado una infracción": the verb tells who he is.
    found += re.findall(rf"({person}) (?:había |ha |had )?(?:sancion(?:ó|ado)|cobr(?:ó|ado)|pit(?:ó|ado)|expuls(?:ó|ado)|amonest(?:ó|ado)|pointed to the|showed) ()", source)
    return {w for pair in found for name in pair for w in re.findall(r"\w{3,}", plain(name))}


def wrong_ruling(headline, caption, source):
    """A penalty, a card or a disallowed goal credited to a player or a club instead of the referee."""
    referees = _referees(source)
    red_card = re.search(r"\b(?:red cards?|sent off|sending off|sees? red|saw red|dismiss\w*|(?:second )?yellow|roja|amarilla|expuls\w*)\b", plain(source))
    lines = [(headline, r".{0,60}?")] + [(line, r"(?: \w+){0,3}? ") for line in re.split(r"(?<=[.!?])\s+", caption)]
    for line, gap in lines:
        # The name opens the sentence and is the one doing it.
        match = re.match(rf"({_NAME}(?: {_NAME}){{0,2}}){gap}(?<!\w)(?={_RULING})", _bare(line))
        if not match:
            continue
        subject, before = plain(match[1]), plain(match[0])
        call = re.match(rf"(?:(?:no )?(?:debio|debe|pudo|quiso|tuvo que) )?(?:{_CALL})", plain(line)[len(before):])
        if not call or re.search(_AUTHORITY, plain(line)) or set(re.findall(r"\w+", subject)) & referees:
            continue
        if call[0].startswith(("expuls", "amonest")) and not red_card:
            continue  # A club may throw out a member or a fan.
        # "Arteta pide anular el gol", "a Maguire le cobró": somebody else rules.
        if re.search(r"\b(?:pid\w+|exig\w+|reclam\w+|critic\w+|cuestion\w+|quier\w+|denunci\w+|defiend\w+|que|por|le|les|se|al?) (?:\w+ ){0,2}$", before):
            continue
        return True
    return False


def missing_source(row):
    kind, pattern = requirements(str(row.get("title") or ""))
    raw = plain(" ".join(str(row.get(k) or "") for k in ("title","description","article_context")))
    return (social_dispute(row) and not row.get("article_context") and not row.get("supporting_source")) or bool(kind and not evidence(raw, kind, pattern))


def error(row, excerpt=None):
    if row.get("match_result") or row.get("archive_era"):
        return ""
    title, headline, caption, description, context = (
        str(row.get(k) or "") for k in ("title","headline","caption","description","article_context"))
    source = plain(" ".join((title,description,context)))
    presented = plain(excerpt if excerpt is not None else headline + ". " + caption)
    problem = reaction_error(row, source, presented)
    if problem:
        return problem
    first = re.split(r"(?<=[.!?])\s+", caption.strip(), 1)[0]
    lead = plain(excerpt if excerpt is not None else headline + ". " + first)
    promises = [title, headline]
    if re.search(r"\b(?:cifras oficiales|promedio historico|porcentaje de|facturacion record)\b", presented):
        promises.append(presented)
    for promise in promises:
        kind, pattern = requirements(promise)
        if not kind:
            continue
        hits = evidence(lead, kind, pattern)
        if not hits:
            return "missing_key_fact"
        if description or context:
            if kind == "attendance":
                def counts(text):
                    return {figure(re.search(NUM, hit)[0]) + ("000" if " mil " in hit else "")
                            for hit in evidence(text, kind, pattern)}
                if not counts(presented) <= counts(source):
                    return "unsupported_key_fact"
                continue
            supplied = {figure(n) for match in evidence(source, kind, pattern)
                        for n in re.findall(NUM, match)}
            for match in evidence(presented, kind, pattern):
                if any(figure(n) not in supplied for n in re.findall(NUM, match)):
                    return "unsupported_key_fact"
                if kind == "sanction" and not re.search(NUM, match) and match not in source:
                    return "unsupported_key_fact"
    if re.search(r"\b(?:facturacion|ingresos) record\b", plain(title)+" "+presented) and re.search(r"\b(?:deficit|perdidas)\b", plain(title)+" "+presented):
        if len(re.findall(MONEY, presented)) < 2:
            return "missing_key_fact"
    if re.search(GENERIC, presented):
        return "empty_conclusion"
    if re.search(r"\b(?:super\w*|por encima del?|mayor que|por debajo del?)\b.{0,40}\bpromedio historico\b", presented):
        numbers = {figure(n) for n in measures(presented)}
        if ("promedio historico" not in source or len(numbers) < 2
                or not numbers <= {figure(n) for n in measures(source)}):
            return "missing_comparison"
    if excerpt is None and invented_world_cup(headline + ". " + caption, " ".join((title, description, context))):
        return "invented_world_cup"
    if excerpt is None and wrong_parent(headline, caption, " ".join((title, description, context))):
        return "wrong_parent"
    if excerpt is None and wrong_ruling(headline, caption, " ".join((title, description, context))):
        return "wrong_ruling"
    if excerpt is None and unkept_promise(headline, caption):
        return "missing_answer"
    # An award that went to someone else is not an "exclusión".
    if re.search(r"\bexclu(?:sion|id[oa]s?|ye|yen|yo|yeron)\b", plain(headline)) and not re.search(
            r"\b(?:exclu\w*|left out|omit\w*|omission|dropped|axed|snub\w*|overlooked|not (?:included|selected|nominated)|"
            r"fuera de|afuera de|marginad\w*|bajas?|no (?:fue |esta )?(?:convocad|citad|incluid|nominad)\w*|desafect\w*)\b", source):
        return "unsupported_exclusion"
    if re.search(r"\b(?:que dijo|que respondio|las declaraciones de)\b", plain(title+" "+headline)):
        if not re.search(r'["“«]|\b(?:dijo que|explico que|afirmo que|aseguro que|sostuvo que|pidio|nego|descarto|admitio|confirmo|propuso|reclamo|exigio|anuncio|defendio|cuestiono|critico|rechazo)\b', presented):
            return "missing_statement"
    if re.search(r"\b(?:por que|el motivo (?:por el que|de)|la razon (?:por la que|de))\b", plain(title+" "+headline)):
        if not re.search(r"\b(?:porque|por (?!que|el motivo)|para|tras|debido|ante|ya que|a raiz|busca|deseo|quiere)\b", plain(excerpt or caption)):
            return "missing_reason"
    return ""
