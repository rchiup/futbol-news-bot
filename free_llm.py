"""Free-only sports-news LLM router. Never uses paid OpenAI or paid models.

OpenRouter always routes to openrouter/free. Gemini and Cerebras additionally
require confirmation that their projects are on the unbilled FREE plan.
The local request caps protect free quotas; hitting one skips that provider.
"""
from __future__ import annotations
import json, os, re, time
from pathlib import Path
from datetime import datetime, timezone
import requests

ROOT = Path(__file__).resolve().parent
USAGE = ROOT / "data" / "llm_free_usage.json"
KEYS = {"groq": "GROQ_API_KEY", "gemini": "GEMINI_API_KEY",
        "cerebras": "CEREBRAS_API_KEY", "openrouter": "OPENROUTER_API_KEY",
        "cloudflare": "CF_API_TOKEN", "nvidia": "NVIDIA_API_KEY", "zai": "ZAI_API_KEY"}
CAPS = {"groq": 1000, "gemini": 20, "cerebras": 35, "openrouter": 40, "cloudflare": 20, "nvidia": 40, "zai": 40}
# Kept apart for fact_check.py. Cloudflare gives 10,000 free neurons a day: about 45 short checks and 20 long drafts.
# Checks nobody needed go back to the writers as the day passes, see daily_cap().
CHECK_CAPS = {"cloudflare": 45}
MODELS = {"groq": "openai/gpt-oss-120b",
          "gemini": "gemini-3.1-flash-lite",
          "cerebras": "gpt-oss-120b", "openrouter": "openrouter/free",
          "cloudflare": "@cf/meta/llama-3.3-70b-instruct-fp8-fast",
          "nvidia": "meta/llama-3.1-8b-instruct", "zai": "glm-4.5-flash"}
ENDPOINTS = {"groq": "https://api.groq.com/openai/v1/chat/completions",
             "cerebras": "https://api.cerebras.ai/v1/chat/completions",
             "openrouter": "https://openrouter.ai/api/v1/chat/completions",
             "nvidia": "https://integrate.api.nvidia.com/v1/chat/completions",
             "zai": "https://api.z.ai/api/paas/v4/chat/completions"}


def providers(env=None):
    env = os.environ if env is None else env
    wanted = env.get("FREE_LLM_ORDER", "groq,gemini,openrouter,cloudflare,cerebras,nvidia,zai").split(",")
    result = []
    for raw in wanted:
        name = raw.strip().lower()
        if name not in KEYS or name in result or not env.get(KEYS[name], "").strip():
            continue
        if name in ("gemini", "cerebras", "cloudflare", "nvidia", "zai") and env.get(
                name.upper() + "_FREE_TIER_CONFIRMED", "").lower() != "true":
            continue
        if name == "groq" and env.get("GROQ_FREE_TIER_CONFIRMED", "true").lower() != "true":
            continue
        if name == "cloudflare" and not re.fullmatch(r"[0-9a-fA-F]{32}", env.get("CF_ACCOUNT_ID", "")):
            continue
        result.append(name)
    return result


def state(path=USAGE):
    today = datetime.now(timezone.utc).date().isoformat()
    try:
        result = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        result = {}
    if not isinstance(result, dict):
        result = {}
    health = result.get("health") if isinstance(result.get("health"), dict) else {}
    cache = result.get("cache") if isinstance(result.get("cache"), dict) else {}
    if result.get("date_utc") != today:
        # Daily quota counters reset; circuit-breaker health and cache persist.
        return {"date_utc": today, "providers": {}, "last_success": None,
                "health": health, "cache": cache}
    result["health"] = health
    result.setdefault("cache", cache)
    # One-time migration: seed breaker history from today's counters so a
    # provider already failing 40/40 is demoted immediately.
    for name, values in result.get("providers", {}).items():
        if name not in health and isinstance(values, dict):
            ok = min(HEALTH_WINDOW, int(values.get("success", 0)))
            err = min(HEALTH_WINDOW - ok, int(values.get("failures", 0)))
            health[name] = {"recent": ["err"] * err + ["ok"] * ok,
                            "consecutive_errors": 0, "open_until_utc": 0}
    return result


def save(data, path=USAGE):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


class PartialRejection(ValueError):
    """One unusable answer and no second provider. Other stories may still work."""


class ContentRejected(ValueError):
    """The provider answered, but the copy failed editorial validation.

    This is a property of the story/output, not a provider outage, so it
    must not trip the provider circuit breaker.
    """


HEALTH_WINDOW = 40
DEAD_AFTER = 12          # recent provider errors with zero successes -> demoted
BREAKER_THRESHOLD = 3    # consecutive provider errors before the circuit opens
MAX_COOLDOWN = 6 * 3600
CACHE_TTL = 24 * 3600
CACHE_MAX = 200
MAX_REJECTIONS_PER_STORY = 2


def _health(stats, name):
    h = stats.setdefault("health", {}).setdefault(name, {})
    h.setdefault("recent", [])
    h.setdefault("consecutive_errors", 0)
    h.setdefault("open_until_utc", 0)
    return h


def record_outcome(stats, name, outcome, now=None, code=None, retry_after=None):
    """outcome: ok | err | rej. Opens the breaker with exponential backoff."""
    now = time.time() if now is None else now
    h = _health(stats, name)
    h["recent"] = (h["recent"] + [outcome])[-HEALTH_WINDOW:]
    if outcome == "ok":
        h["consecutive_errors"] = 0
        h["open_until_utc"] = 0
        return h
    if outcome == "rej":
        return h
    h["consecutive_errors"] += 1
    n = h["consecutive_errors"]
    cooldown = 0
    if code in (401, 403, 410):
        cooldown = 86400
    elif code == 429:
        hinted = int(retry_after) if str(retry_after or "").strip().isdigit() else 0
        cooldown = max(hinted, 120 * 2 ** (n - 1))
    elif n >= BREAKER_THRESHOLD:
        cooldown = 300 * 2 ** (n - BREAKER_THRESHOLD)
    if cooldown:
        delay = min(MAX_COOLDOWN, cooldown)
        if code == 429:
            delay = max(delay, hinted)
        h["open_until_utc"] = int(now + delay)
    return h


def health_score(stats, name):
    """Laplace-smoothed availability; content rejections are neutral."""
    recent = _health(stats, name)["recent"]
    ok = recent.count("ok")
    err = recent.count("err")
    return (ok + 1) / (ok + err + 2)


def is_dead(stats, name):
    recent = _health(stats, name)["recent"]
    tail = recent[-DEAD_AFTER:]
    return len(tail) >= DEAD_AFTER and "ok" not in tail and tail.count("err") >= DEAD_AFTER - 2


def daily_cap(name, stats, env, now=None):
    """Drafts a provider may write today. The part kept for checks shrinks with the hours left in the UTC day."""
    now = time.time() if now is None else now
    cap = CAPS[name]
    if name in CHECK_CAPS:
        checks = stats.get("providers", {}).get(name, {}).get("checks", 0)
        cap += max(0, int(CHECK_CAPS[name] * (now % 86400) / 86400) - checks)
    try:
        return min(cap, max(0, int(env.get(name.upper() + "_DAILY_CAP", cap))))
    except ValueError:
        return cap


def ranked(options, stats, now=None):
    """Healthy providers first (by availability), dead ones last, open breakers out."""
    now = time.time() if now is None else now
    usable = [n for n in options if _health(stats, n)["open_until_utc"] <= now]
    live = [n for n in usable if not is_dead(stats, n)]
    dead = [n for n in usable if is_dead(stats, n)]
    order = {n: i for i, n in enumerate(options)}
    # Prefer healthy providers with larger remaining budgets. Protect scarce
    # daily quotas from being drained during the first hours of the day.
    def priority(n):
        used = stats.get("providers", {}).get(n, {}).get("attempts", 0)
        cap = max(1, daily_cap(n, stats, {}, now))
        remaining = max(0, cap - used) / cap
        # Small pools stay available as fallback even when ahead of daily pace.
        ahead = cap <= 60 and used > 1 + cap * ((now % 86400) / 86400)
        return (ahead, -round(health_score(stats, n), 1), remaining < 0.25, order[n])
    live.sort(key=priority)
    return live + dead


def cache_key(messages):
    import hashlib
    return hashlib.sha256(json.dumps(messages, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:24]


def cache_get(stats, key, now=None):
    now = time.time() if now is None else now
    hit = stats.get("cache", {}).get(key)
    if isinstance(hit, dict) and hit.get("model") == MODELS.get(hit.get("provider")) and now - hit.get("at", 0) < CACHE_TTL and isinstance(hit.get("data"), dict):
        return hit["provider"], hit["data"]
    return None


def cache_put(stats, key, provider, data, now=None):
    now = time.time() if now is None else now
    cache = stats.setdefault("cache", {})
    cache[key] = {"at": int(now), "provider": provider, "model": MODELS[provider], "data": data}
    for old in sorted(cache, key=lambda k: cache[k].get("at", 0))[:-CACHE_MAX]:
        cache.pop(old, None)


def unfence(raw):
    if not isinstance(raw, str):
        raise ValueError("Non-text LLM response")
    raw = raw.strip()
    if raw.startswith(chr(96)*3):
        raw = re.sub(r"^" + chr(96)*3 + r"(?:json)?\s*", "", raw, flags=re.I)
        raw = re.sub(chr(96)*3 + r"\s*$", "", raw)
    data = json.loads(raw.strip())
    if not isinstance(data, dict):
        raise ValueError("Not an LLM JSON object")
    return data


def score_text(data):
    """Readability heuristic only, not independent fact checking."""
    h = str(data.get("headline", ""))
    c = str(data.get("caption", ""))
    score = 100
    if not 25 <= len(h) <= 75: score -= 15
    if not 45 <= len(c) <= 360: score -= 15
    if len(h.split()) > 13: score -= 10
    if any(s in h.lower() for s in ("sin rebote", "da que hablar", "medita su futuro")):
        score -= 20
    if "http" in c.lower() or "fuente:" in c.lower(): score -= 20
    return max(0, score)


def safe_error(e):
    if isinstance(e, requests.HTTPError):
        code = getattr(getattr(e, "response", None), "status_code", None)
        return "http_" + str(code) if isinstance(code, int) else "http_error"
    if isinstance(e, requests.Timeout): return "timeout"
    if isinstance(e, requests.ConnectionError): return "connection"
    return "invalid_output"


def ask_one(name, messages, session=requests, env=None):
    env = os.environ if env is None else env
    key = env[KEYS[name]].strip()
    model = MODELS[name]  # Fixed free-only model selection.
    if name == "gemini":
        endpoint = ("https://generativelanguage.googleapis.com/v1beta/models/"
                    + model + ":generateContent")
        headers = {"x-goog-api-key": key}
        payload = {
            "systemInstruction": {"parts": [{"text": messages[0]["content"]}]},
            "contents": [{"role": "user", "parts": [{"text": messages[1]["content"]}]}],
            "generationConfig": {"temperature": 0.35, "maxOutputTokens": 1600,
                                 "responseMimeType": "application/json"},
        }
    else:
        endpoint = ("https://api.cloudflare.com/client/v4/accounts/" + env["CF_ACCOUNT_ID"] + "/ai/v1/chat/completions" if name == "cloudflare" else ENDPOINTS[name])
        headers = {"Authorization": "Bearer " + key}
        payload = {"model": model, "temperature": 0.35, "messages": messages}
        if name in ("cloudflare", "nvidia", "zai"):
            payload["max_tokens"] = 1200
        if name == "groq":
            payload["response_format"] = {"type": "json_object"}
        if name == "cerebras":
            payload["max_completion_tokens"] = 800
    response = session.post(endpoint, headers=headers, json=payload, timeout=38)
    response.raise_for_status()
    data = response.json()
    if name == "gemini":
        raw = "".join(p.get("text", "")
                      for candidate in data.get("candidates", [])
                      for p in candidate.get("content", {}).get("parts", []))
    else:
        raw = data["choices"][0]["message"]["content"]
    return unfence(raw)


def one(name, messages, session=requests, env=None, validator=None,
        usage_path=None, check=False):
    env = os.environ if env is None else env
    if name not in providers(env):
        raise ValueError("Free-tier provider is not configured")
    path = Path(usage_path) if usage_path else USAGE
    stats = state(path)
    values = stats["providers"].setdefault(
        name, {"attempts": 0, "success": 0, "failures": 0,
               "latencies_ms": [], "quality": []})
    values.setdefault("rejections", 0)
    cap = daily_cap(name, stats, env)
    counter = "checks" if check and name in CHECK_CAPS else "attempts"
    if counter == "checks":  # Both kinds share one real quota.
        cap = min(CHECK_CAPS[name], CAPS[name] + CHECK_CAPS[name] - values.get("attempts", 0))
    if values.get(counter, 0) >= cap:
        raise ValueError("Local free-tier daily limit")
    if max(values.get("blocked_until_utc", 0), _health(stats, name)["open_until_utc"]) > time.time():
        raise ValueError("Provider temporarily unavailable; respecting retry cooldown")
    values[counter] = values.get(counter, 0) + 1
    save(stats, path)  # Failed requests also consume a provider quota.
    start = time.monotonic()
    try:
        data = ask_one(name, messages, session=session, env=env)
    except (requests.RequestException, ValueError, KeyError, IndexError, TypeError) as exc:
        values["failures"] += 1
        values["last_error"] = safe_error(exc)  # Never leak prompts/tokens.
        response = getattr(exc, "response", None)
        code = getattr(response, "status_code", None)
        retry = (getattr(response, "headers", None) or {}).get("Retry-After", "")
        h = record_outcome(stats, name, "err", code=code, retry_after=retry)
        values["blocked_until_utc"] = h["open_until_utc"]
        save(stats, path)
        raise
    latency = int((time.monotonic() - start) * 1000)
    raw = data
    if validator:
        try:
            data = validator(data)
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            # The provider worked; the copy did not pass editorial checks.
            values["rejections"] += 1
            values["last_error"] = "content_rejected"
            record_outcome(stats, name, "rej")
            save(stats, path)
            raise ContentRejected(str(exc)[:120]) from exc
    values["success"] += 1
    values["latencies_ms"] = (values["latencies_ms"] + [latency])[-30:]
    values["quality"] = (values["quality"] + [score_text(data)])[-30:]
    stats["last_success"] = name
    record_outcome(stats, name, "ok")
    cache_put(stats, cache_key(messages), name, raw)
    save(stats, path)
    return data


def generate(messages, session=requests, env=None, validator=None,
             usage_path=None):
    options = providers(env)
    if not options:
        return None
    path = Path(usage_path) if usage_path else USAGE
    stats = state(path)
    hit = cache_get(stats, cache_key(messages))
    if hit and hit[0] in options:
        provider, raw = hit
        try:
            # Reuse a paid-for (quota) answer after an interrupted run.
            return (validator(dict(raw)) if validator else dict(raw)), provider
        except (ValueError, KeyError, IndexError, TypeError):
            pass
    errors = []
    rejections = 0
    settings = os.environ if env is None else env
    for name in ranked(options, stats):
        cap = daily_cap(name, stats, settings)
        if stats.get("providers", {}).get(name, {}).get("attempts", 0) >= cap:
            errors.append(name + ":daily_cap")
            continue
        try:
            return one(name, messages, session=session, env=env,
                       validator=validator, usage_path=usage_path), name
        except ContentRejected as exc:
            errors.append(name + ":content_rejected")
            rejections += 1
            # Give the next provider a specific repair task, never rejected copy.
            repair = {
                "unsourced_year": "Elimina los años no documentados.",
                "unsourced_person": "Nombraste a alguien que la fuente no nombra. Quita ese nombre. Si es un DT, usa el club o el cargo; si es el jugador de la noticia, usa el que figure en la fuente o en link_words, y si no hay ninguno devuelve headline y caption vacíos.",
                "hidden_protagonist": "No dices quién es. Pon nombre y apellido en el titular y en la primera frase, sacados del resumen, el contexto o link_words. Si no aparecen ahí, devuelve headline y caption vacíos.",
                "sale_against_source": "La fuente dice que quieren que se quede. No digas que lo venden.",
                "missing_named_subject": "Identifica en portada la jugada o costumbre por su nombre original.",
                "unsourced_tournament": "Elimina torneos que la fuente no menciona.",
                "missing_key_fact": "Pon la cifra y su unidad o la sanción exacta en la primera frase. Si no consta, descarta.",
                "unsupported_key_fact": "Usa solo cifras del texto referidas al mismo concepto y unidad.",
                "missing_comparison": "Incluye ambas cifras documentadas o elimina la comparación.",
                "missing_answer": "El titular anuncia una respuesta o un mensaje y el texto no lo cuenta. Di en la primera o segunda frase qué dijo, publicó o hizo, según la fuente. Si la fuente no lo trae, titula con el hecho que sí trae y no uses 'responde', 'habla de' ni 'rompe el silencio'.",
                "unsupported_exclusion": "Nadie lo excluyó. Di lo que pasó con palabras simples: se fue sin premios, no jugó, no ganó.",
                "wrong_decider": "Cambiaste quién tomó la decisión. Si el club no aceptó vender, el que rechazó la oferta es el club, no el jugador.",
                "invented_world_cup": "Ese Mundial no figura en la fuente. No juntes 'Mundial' con el año de otra cosa, como una entrevista o un gol. Si la fuente no dice qué Mundial, escribe solo 'el Mundial'.",
                "wrong_parent": "Cambiaste o dejaste en duda de quién es el hijo. Escribe 'el hijo de' y el nombre que da la fuente, o no lo menciones en el titular.",
                "wrong_ruling": "Le diste a un jugador o a un club la decisión del árbitro. El árbitro cobra el penal, anula el gol o expulsa; al jugador se lo cobran o lo expulsan. Ejemplo: 'El penal a Maguire ante Arsenal estuvo mal cobrado'.",
                "missing_statement": "Cuenta la postura específica del protagonista, no que habló del tema.",
                "missing_reason": "Explica la causa concreta documentada, no repitas la pregunta.",
                "missing_context": "Explica el motivo o la declaración con dos datos concretos de la fuente.",
                "repeated_detail": "Sustituye la repetición por un antecedente o consecuencia documentada.",
                "empty_conclusion": "Reemplaza el elogio genérico por el último dato verificable.",
                "unsupported_batacazo": "Quita 'batacazo': solo sirve cuando un equipo chico le gana a uno grande. Cuenta el hecho con palabras simples.",
                "translated_phrase": "El titular suena traducido. Cuéntalo como se lo dirías a otro hincha: quién hizo qué, con un verbo común.",
                "nickname_as_club": "'El Vasco' es el apodo del DT Arruabarrena, no un club. Di Boca o Vasco Arruabarrena, según diga la fuente.",
                "unsupported_golpe": "Quita 'golpe durísimo de' y cuenta el hecho con palabras simples.",
                "unsupported_papelon": "Quita 'papelón' y cuenta el resultado con palabras simples.",
                "unsupported_crisis": "Quita 'crisis' y cuenta el hecho que la fuente sí documenta.",
                "Headline overstates or misdates source facts": "El titular afirma más que la fuente. Si algo es posible o tiene una condición, escribe 'podría', 'escucharía ofertas' o 'está dispuesto a'. Tampoco digas que un club no vende si aceptaría una buena oferta.",
                "unsupported_amount": "Omite cifras que no aparezcan literalmente en el material.",
            }.get(str(exc))
            if repair:
                messages = [dict(m, content=m["content"] + " " + repair)
                            if m.get("role") == "system" else m for m in messages]
            if rejections >= MAX_REJECTIONS_PER_STORY:
                # Two independent models failed the same editorial checks:
                # the story is the problem, stop burning free quota.
                raise ContentRejected("Story rejected by editorial validation: " + ", ".join(errors)) from exc
        except (requests.RequestException, ValueError, KeyError, IndexError, TypeError) as exc:
            errors.append(name + ":" + safe_error(exc))
    skipped = [n for n in options if n not in ranked(options, state(path))]
    if skipped:
        errors.append("cooling_down:" + "+".join(skipped))
    if rejections:
        raise PartialRejection("One editorial rejection: " + ", ".join(errors))
    # Never use a paid service as rescue.
    raise ValueError("Free LLMs unavailable: " + ", ".join(errors))


def summary(usage_path=None):
    data = state(Path(usage_path) if usage_path else USAGE)
    out = {"date_utc": data["date_utc"], "last_success": data.get("last_success"),
           "providers": {}}
    for name, values in data["providers"].items():
        times = values.get("latencies_ms", [])
        qualities = values.get("quality", [])
        out["providers"][name] = {
            "attempts": values.get("attempts", 0),
            "success": values.get("success", 0),
            "failures": values.get("failures", 0),
            "avg_latency_ms": round(sum(times)/len(times)) if times else None,
            "avg_readability": round(sum(qualities)/len(qualities), 1) if qualities else None,
            "rejections": values.get("rejections", 0),
            "last_error": values.get("last_error"),
        }
    now = time.time()
    for name, h in data.get("health", {}).items():
        entry = out["providers"].setdefault(name, {"attempts": 0, "success": 0, "failures": 0})
        recent = h.get("recent", [])
        entry["recent_availability"] = round(health_score(data, name), 2) if recent else None
        entry["circuit_open"] = h.get("open_until_utc", 0) > now
        entry["demoted"] = is_dead(data, name)
    return out
