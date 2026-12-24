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
    return {k: v for k, v in weights.items() if type(v) is int and -1 <= v <= 1}


def lane(count):
    return ("core", "core", "variation", "core", "core",
            "experiment", "core", "variation", "core", "core")[count % 10]


def boost(row, platform, weights, mode):
    key = topic(row)
    if mode == "variation":
        return int(section(row) != "Actualidad")
    if mode == "experiment":
        return int(key not in weights and key != "otros")
    # Initial, modest YouTube tie-breaker based on December subscriber conversion.
    return weights.get(key, int(platform == "youtube" and key == "boca_river"))


def remember(data, platform, media_id, row, snap, now, age):
    views = snap.get("views")
    if not 48 <= age < 72 or type(views) is not int or views < 0:
        return
    video = platform == "youtube" or row.get("publish_format") == "reel"
    duration = (row.get("reel_quality") or {}).get("duration") if video else None
    posted = (now-timedelta(hours=age)).astimezone(CL)
    title = str(row.get("headline") or "")
    data.setdefault("observations", {}).setdefault(platform + ":" + str(media_id), {
        "platform": platform, "topic": topic(row), "section": section(row),
        "at": now.isoformat(), "age_h": age, "views": views,
        "hour": f"{posted.hour//3*3:02d}h",
        "opening": "pregunta" if "?" in title else ("cifra" if re.search(r"\d", title) else "declarativo"),
        "duration": f"{int(duration)//10*10}s" if type(duration) in (float, int) else None,
        "visual": "foto" if row.get("photo_used") else "gráfica",
        "subject": row.get("visual_subject"),
        "shares": snap.get("shares"), "follows": snap.get("follows"),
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


def weekly(data, now, external):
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
        weights, groups = {}, {}
        for key in TOPICS:
            groups[key] = summarize([r for r in pool if r["topic"] == key])
            other = summarize([r for r in pool if r["topic"] != key])
            signal = compare(groups[key], other)
            if signal is not None:
                weights[key] = signal
        prediction = candidate_model(pool)
        for key, effect in prediction.get("effects", {}).items():
            if weights.get(key) == 0 and abs(effect) >= .15:
                weights[key] = 1 if effect > 0 else -1
        model[platform] = {"prediction": prediction, "weights": weights, "groups": groups, "n": len(pool), "breakdown": breakdown(pool)}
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
    for name in ("section", "format", "hour", "duration", "opening", "visual", "subject"):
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
