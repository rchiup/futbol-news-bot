"""Weekly editorial preferences from first observations at 48–72 hours."""
from datetime import datetime, timedelta
import json
from pathlib import Path
import re
from statistics import median
from zoneinfo import ZoneInfo
from growth import norm

DATA = Path(__file__).resolve().parent / "data"
CL = ZoneInfo("America/Santiago")
TOPICS = {
    "boca_river": r"boca|river|xeneize|millonarios?",
    "chile": r"colo[ -]colo|universidad de chile|universidad catolica|la roja|chile|alexis sanchez|arturo vidal",
    "messi": r"messi",
    "europa": r"real madrid|barcelona|liverpool|arsenal|chelsea|manchester|psg|bayern|champions|mbappe|yamal",
}
SECTIONS = {
    "Mercado de pases": r"fichaj\w*|traspas\w*|refuerzo\w*|negocia\w*|oferta\w*|renovaci\w*|mercado de pases",
    "El once": r"alineacion|once titular|formacion|probable once",
    "La polémica": r"var|arbitr\w*|expulsion|polemica",
    "Cara a cara": r"comparacion|supera|mas que|menos que|versus",
    "El dato": r"record\w*|racha\w*|estadistic\w*|primera vez|desde hace",
}


def classify(row, patterns, default):
    text = norm(row.get("headline") or row.get("title") or "")
    return next((key for key, pattern in patterns.items()
                 if re.search(r"\b(?:" + pattern + r")\b", text)), default)


def topic(row):
    return classify(row, TOPICS, "otros")


def section(row):
    return classify(row, SECTIONS, "Actualidad")


def week(now):
    local = now.astimezone(CL)
    return (local - timedelta(days=local.weekday())).date().isoformat()


def read(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return default


def preferences(platform, now):
    data = read(DATA / "growth_report.json", {})
    model = data.get("weekly", {}) if isinstance(data, dict) else {}
    if not isinstance(model, dict) or model.get("week") != week(now):
        return {}
    network = model.get(platform)
    weights = network.get("weights") if isinstance(network, dict) else None
    if not isinstance(weights, dict):
        return {}
    result = {k: v for k, v in weights.items() if type(v) is int and -1 <= v <= 1}
    learned = network.get("social_model") or {}
    if learned.get("active"):
        result["_model"] = learned.get("coefficients", {})
    return result


def lane(count):
    return ("core", "core", "variation", "core", "core",
            "experiment", "core", "variation", "core", "core")[count % 10]


def concrete_request(row):
    """A named speaker making a concrete request or offer, as in the Evra Short."""
    title = str(row.get("headline") or row.get("title") or "").strip()
    if not title or len(title) > 100 or "?" in title or row.get("fixture_final") or row.get("archive_era"):
        return False
    text = norm(title)
    return bool(re.match(r"^[A-ZÁÉÍÓÚÑÜ][\w'-]+(?:\s+[A-ZÁÉÍÓÚÑÜ][\w'-]+){0,2}\s+", title)
                and re.match(r"^(?:[\w'-]+\s+){1,3}(?:le |se )?(?:pide|pidio|ofrece|ofrecio|propone|propuso|exige|exigio)\b", text)
                and re.search(r"\b(?:\d+|un|una|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez|doce)\s+(?:dias?|mes(?:es)?|anos?|temporadas?|partidos?|millon(?:es)?)\b", text))


def boost(row, platform, weights, mode):
    key = topic(row)
    if mode == "variation":
        return int(section(row) != "Actualidad")
    if mode == "experiment":
        return int(key not in weights and key != "otros")
    # Initial, modest YouTube tie-breaker based on December subscriber conversion.
    prior = weights.get(key, int(platform == "youtube" and key == "boca_river"))
    # Small YouTube-only prior until comparable observations replace it.
    if platform == "youtube" and key == "boca_river" and prior >= 0 and concrete_request(row):
        prior += .25 * weights.get("concrete_request", 1)
    return prior + prediction(row,weights.get("_model"))


def remember(data, platform, media_id, row, snap, now, age):
    views = snap.get("views")
    if not 48 <= age < 72 or type(views) is not int or views < 0:
        return
    video = platform == "youtube" or row.get("publish_format") == "reel"
    duration = (row.get("reel_quality") or {}).get("duration") if video else None
    audio = row.get("ig_audio") if platform == "instagram" and video else None
    watch = snap.get("ig_reels_avg_watch_time")
    length = row.get("ig_duration")
    fraction = watch / (1000 * length) if audio and length and isinstance(watch, (int, float)) else None
    posted = (now-timedelta(hours=age)).astimezone(CL)
    title = str(row.get("headline") or "")
    data.setdefault("observations", {}).setdefault(platform + ":" + str(media_id), {
        **trial_labels(row, platform),
        **({"concrete_request": concrete_request(row)} if platform == "youtube" else {}),
        "ig_audio": audio, "watch_fraction": fraction,
        "platform": platform, "topic": topic(row), "section": section(row),
        "at": now.isoformat(), "age_h": age, "views": views,
        "hour": f"{posted.hour//3*3:02d}h",
        "script": (row.get("script_version") or "anterior") if video else None,
        "opening": "pregunta" if "?" in title else ("cifra" if re.search(r"\d", title) else "declarativo"),
        "duration": f"{int(duration)//10*10}s" if type(duration) in (float, int) else None,
        "visual": "foto" if row.get("photo_used") else "gráfica",
        "subject": row.get("visual_subject"),
        "comments": snap.get("comments"), "shares": snap.get("shares"), "follows": snap.get("follows"),
        "format": (row.get("publish_format") or "image") if platform == "instagram" else "short",
    })


def valid(row, now):
    try:
        return (isinstance(row, dict) and isinstance(row.get("topic"), str)
                and row["topic"] in (*TOPICS, "otros") and type(row["views"]) is int
                and row["views"] >= 0 and 48 <= row["age_h"] < 72
                and timedelta() <= now - datetime.fromisoformat(row["at"]) < timedelta(days=35))
    except (TypeError, ValueError, KeyError):
        return False


def summarize(rows):
    result = {"n": len(rows), "views": median(r["views"] for r in rows) if rows else None}
    for metric in ("follows", "shares", "completion"):
        subset = [r for r in rows if type(r.get(metric)) in (float, int)
                  and 0 <= r[metric] <= (1 if metric == "completion" else r["views"]) and r["views"]]
        if len(subset) < 12:
            continue
        if metric == "completion":
            result[metric] = median(r[metric] for r in subset)
        elif sum(r["views"] for r in subset) >= 1000:
            result[metric] = 1000 * sum(r[metric] for r in subset) / sum(r["views"] for r in subset)
    return result


def compare(a, b):
    if min(a["n"], b["n"]) < 12:
        return None
    for key, floor in (("completion", .05), ("follows", 1), ("shares", 1), ("views", 5)):
        if key in a and key in b and abs(a[key]-b[key]) >= max(floor, .2*max(a[key], b[key])):
            return 1 if a[key] > b[key] else -1
    return 0


def weekly(data, now, external, history=None):
    local = data.get("observations", {})
    data["observations"] = {k:r for k,r in local.items() if valid(r, now)}
    rows = list(data["observations"].values())
    if isinstance(external, dict):
        rows.extend(r for r in external.values() if valid(r, now)
                    and r.get("platform") in ("facebook", "threads", "tiktok", "twitter"))
    if data.get("weekly", {}).get("week") == week(now):
        return data["weekly"]
    model = {"week": week(now)}
    for platform in ("instagram", "youtube", "tiktok", "facebook", "threads", "twitter"):
        pool = [r for r in rows if r["platform"] == platform]
        if platform == "youtube":
            import youtube_clock
            pool = youtube_clock.adjusted(list(youtube_clock.observations(data, now, history or {}).values()))
        weights, groups = {}, {}
        for key in TOPICS:
            groups[key] = summarize([r for r in pool if r["topic"] == key])
            other = summarize([r for r in pool if r["topic"] != key])
            signal = compare(groups[key], other)
            if signal is not None:
                weights[key] = signal
        if platform == "youtube":
            peers = [r for r in pool if r["topic"] == "boca_river"]
            arms = [summarize([r for r in peers if r.get("concrete_request") is flag])
                    for flag in (True, False)]
            groups["concrete_request"], groups["other_boca_river"] = arms
            signal = compare(*arms)
            if signal is not None:
                weights["concrete_request"] = signal
        prediction = candidate_model(pool)
        for key, effect in prediction.get("effects", {}).items():
            if weights.get(key) == 0 and abs(effect) >= .15:
                weights[key] = 1 if effect > 0 else -1
        model[platform] = {"social_model": fit_network(pool,platform), "prediction": prediction, "weights": weights, "groups": groups, "n": len(pool), "breakdown": breakdown(pool)}
        if platform == "instagram":
            arms = [summarize([r for r in pool if r.get("format") == f]) for f in ("reel", "image")]
            if min(a["n"] for a in arms) >= 20:
                model[platform]["reel_cap"] = 8 + compare(*arms)
    data["weekly"] = model
    return model


def reel_cap(now):
    report = read(DATA / "growth_report.json", {})
    weekly_data = report.get("weekly", {}) if isinstance(report, dict) else {}
    if isinstance(weekly_data, dict) and weekly_data.get("week") == week(now):
        cap = weekly_data.get("instagram", {}).get("reel_cap")
        if cap in (7, 8, 9):
            return cap
    return 8


def brief(row):
    focus = {
        "Mercado de pases": "Abre con jugador, club y etapa exacta. Separa sondeo, oferta, acuerdo y firma. Explica qué falta solo si consta.",
        "El once": "Identifica cambios y reemplazantes. Distingue alineación probable de confirmada. No completes puestos por intuición.",
        "La polémica": "Abre con la decisión y la jugada concreta. Distingue los hechos de las versiones y atribuye las críticas.",
        "Cara a cara": "Contrasta ambos protagonistas con cifras del mismo período y competencia. Evita comparar muestras incompatibles.",
        "El dato": "Abre con la cifra y su protagonista. Explica el período y la referencia que da sentido al dato.",
        "Actualidad": "Abre con la acción y su protagonista. Explica la consecuencia deportiva documentada.",
    }[section(row)]
    return " Enfoque para esta nota, sin imprimir etiquetas. " + focus + " Primera frase de hasta 16 palabras si permite mantener nombres y atribuciones. No inventes detalles."


def breakdown(pool):
    """Operational diagnostics. Do not treat correlations as publishing rules."""
    result = {}
    for name in ("section", "script", "format", "hour", "duration", "opening", "visual", "subject", "narrative", "trial"):
        groups = {}
        for row in pool:
            key = row.get(name)
            if isinstance(key, str) and 0 < len(key) <= 64:
                groups.setdefault(key, []).append(row)
        result[name] = {key: summarize(group) for key, group in groups.items() if len(group) >= 3}
    return result


def candidate_model(pool):
    """Regularized log-view estimates. Test on the newest fifth before activation."""
    import math
    rows = sorted(pool, key=lambda r:datetime.fromisoformat(r["at"]))
    if len(rows) < 100:
        return {"active":False, "n":len(rows)}
    def fit(sample):
        values = [math.log1p(r["views"]) for r in sample]
        base = sum(values)/len(values)
        delta = {}
        for key in TOPICS:
            subset = [v-base for r,v in zip(sample,values) if r["topic"] == key]
            if len(subset) >= 12:
                delta[key] = sum(subset)/(len(subset)+20)
        return base, delta
    split = len(rows)*4//5
    base, weights = fit(rows[:split])
    test = rows[split:]
    def loss(w):
        return sum((math.log1p(r["views"])-base-w.get(r["topic"],0))**2 for r in test)/len(test)
    baseline, error = loss({}), loss(weights)
    active = baseline > 0 and error < baseline*.95
    return dict(active=active, n=len(rows), test_n=len(test), baseline=baseline,
                error=error, effects=fit(rows)[1] if active else {})


NETWORKS = ("instagram", "facebook", "threads", "twitter", "youtube", "tiktok")


def features(row):
    title = str(row.get("headline") or "")
    return dict(topic=topic(row), section=section(row), subject=row.get("visual_subject"),
                opening="pregunta" if "?" in title else ("cifra" if re.search(r"\d", title) else "declarativo"))


def terms(sample):
    return [key+"="+norm(sample[key]).strip() for key in ("topic","section","opening","subject","narrative")
            if isinstance(sample.get(key),str) and 0 < len(sample[key]) <= 64]


def score_target(sample, platform):
    from math import log1p
    views = sample["views"]
    def metric(key, limit):
        x = sample.get(key)
        return x if type(x) in (int,float) and 0 <= x <= limit else 0
    # Only include metrics measured consistently throughout this cohort.
    return (log1p(views) + 2*metric("completion",1) * views/(views+50)
            + log1p(10*metric("follows",views) + 3*metric("shares",views)
                    + 2*metric("comments",views)))


def fit_network(pool, platform):
    """Ridge regression on categorical features with time-ordered holdout."""
    from collections import Counter
    rows = sorted(pool,key=lambda r:datetime.fromisoformat(r["at"]))
    if len(rows)<100:
        return dict(active=False,n=len(rows))
    wanted = {"tiktok":["completion","shares"],"instagram":["follows","shares"],
              "youtube":["comments"],"threads":["comments","shares"],
              "facebook":["shares","comments"],"twitter":["shares","comments"]}[platform]
    metrics = [k for k in wanted if all(type(r.get(k)) in (float,int) for r in rows if r["views"])]
    pairs = [(terms(r),score_target({k:r[k] for k in ["views",*metrics] if k in r}, platform)) for r in rows]
    cut=len(rows)*4//5
    while cut and rows[cut]["at"]==rows[cut-1]["at"]:
        cut-=1
    if cut<60:
        return dict(active=False,n=len(rows))
    base,w=ridge_fit(pairs[:cut])
    avg=sum(y for _,y in pairs[:cut])/cut
    def loss(b,weights):
        return sum((b+sum(weights.get(k,0) for k in x)-y)**2 for x,y in pairs[cut:])/(len(rows)-cut)
    error,baseline=loss(base,w),loss(avg,{})
    active=baseline>0 and error<.95*baseline
    return dict(n=len(rows),active=active,metrics=["views",*metrics],test_n=len(rows)-cut,
                baseline=baseline,error=error,coefficients=ridge_fit(pairs)[1] if active else {})


def prediction(row, weights):
    if not weights:
        return 0
    value=sum(weights.get(k,0) for k in terms(features(row)))
    return max(-1., min(1., value))


def ridge_fit(data):
    from collections import Counter
    counts = Counter(k for xs,_ in data for k in xs)
    w = {k:0. for k,n in counts.items() if n>=10}
    base = sum(y for _,y in data)/len(data)
    for _ in range(60):
        grad = {k:12*v for k,v in w.items()}
        offset = 0
        for xs,y in data:
            err = base+sum(w.get(k,0) for k in xs)-y
            offset += err
            for k in xs:
                if k in grad:
                    grad[k] += err
        step = .16/len(data)
        base -= step*offset
        for k in w:
            w[k] -= step*grad[k]
    return base,w


def audio_trial(data, now):
    """Compare median fraction watched per Reel at the same observation age."""
    arms = {"music": [], "voice": []}
    for row in data.get("observations", {}).values():
        arm = row.get("ig_audio")
        if row.get("platform") != "instagram" or arm not in arms or (row.get("views") or 0) < 10:
            continue
        if not 48 <= row["age_h"] < 72 or now - datetime.fromisoformat(row["at"]) > timedelta(days=42):
            continue
        ratio = row.get("watch_fraction")
        if isinstance(ratio, (float, int)) and ratio >= 0:
            arms[arm].append(min(2, ratio))
    medians = {k: median(v) if v else None for k, v in arms.items()}
    share = 50
    if min(map(len, arms.values())) >= 20:
        gap = medians["voice"] - medians["music"]
        if abs(gap) >= .10:
            share = 80 if gap > 0 else 20
    return {"counts": {k: len(v) for k, v in arms.items()}, "median_fraction": medians,
            "voice_percent": share}


def assign_audio(item, now):
    import hashlib
    if item.get("ig_audio") in ("voice", "music"):
        return
    trial = audio_trial(read(DATA / "metrics.json", {}), now)
    bucket = int(hashlib.sha256(("ig-audio-v1:" + item["id"]).encode()).hexdigest()[:8], 16) % 100
    item["ig_audio"] = "voice" if bucket < trial["voice_percent"] else "music"
    item["ig_voice_percent"] = trial["voice_percent"]


def trial_labels(row, platform):
    rec = (row.get("narrative") or {}).get(platform)
    if not rec or platform not in ("youtube","facebook","tiktok"):
        return {}
    return {"trial":rec["arm"],"narrative":rec["kind"]}


def label_external(queue, samples):
    """Only attribute TikTok/FB observations by exact public media ID."""
    from urllib.parse import urlsplit, parse_qs
    from delivery_state import public_url
    if not isinstance(samples,dict):
        return
    for row in queue:
        for platform in ("tiktok","facebook"):
            labels = trial_labels(row,platform)
            if not labels or (platform=="facebook" and row.get("facebook_format")!="reel"):
                continue
            try:
                u = urlsplit(public_url(row,platform) or "")
                media = (parse_qs(u.query).get("v") or [u.path.rstrip("/").split("/")[-1]])[0]
            except ValueError:
                continue
            if not re.fullmatch(r"[0-9]{8,25}",media):
                continue
            sample = samples.get(platform+":"+media)
            if isinstance(sample,dict) and sample.get("platform")==platform:
                sample.update(labels)
