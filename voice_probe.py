"""Temporary: compare free voices reading the same script. Publishes nothing."""
import asyncio, base64, json, os, subprocess, wave
from pathlib import Path
import requests

TEXT = ("Liverpool goleó 5 a 2 a Aston Villa en la Premier League. ¿Qué falló en la defensa de Aston Villa? "
        "Los de Iraola perdían 2 a 0 y lo dieron vuelta tras la expulsión de Tyrone Mings.")
STYLE = ("Relator de fútbol joven, de Santiago de Chile, contándole la noticia a un amigo: "
         "natural, con energía, ritmo ágil, sin sonar a locutor de comercial.")
OUT = Path("output/voices"); OUT.mkdir(parents=True, exist_ok=True)
KEY = os.environ["GEMINI_API_KEY"]


def finish(name, src):
    mp3 = OUT / f"{name}.mp3"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(src), "-af", "loudnorm=I=-14:TP=-1.5", "-ar", "44100", "-ac", "1", "-b:a", "64k", str(mp3)], check=True)


def edge(name, voice, rate):
    import edge_tts
    raw = OUT / f"{name}.raw"
    asyncio.run(edge_tts.Communicate(TEXT, voice, rate=rate).save(str(raw)))
    finish(name, raw)


def gemini(name, voice, model):
    r = requests.post("https://generativelanguage.googleapis.com/v1beta/interactions",
                      headers={"x-goog-api-key": KEY}, timeout=90, json={
        "model": model,
        "input": [{"type": "user_input", "content": [{"type": "text", "text": TEXT,
                   "annotations": [{"type": "speech_metadata", "style": STYLE}]}]}],
        "response_format": {"type": "audio"},
        "generation_config": {"speech_config": [{"voice": voice}]}})
    if not r.ok:
        raise RuntimeError(f"{r.status_code} {r.text[:600]}")
    blocks = [c for s in r.json()["steps"] for c in s.get("content", []) if c.get("type") == "audio"]
    data, raw = base64.b64decode(blocks[-1]["data"]), OUT / f"{name}.raw"
    print("MIME", name, data[:4], {k: v for k, v in blocks[-1].items() if k != "data"})
    raw.write_bytes(data)
    finish(name, raw)


jobs = [("g-puck", gemini, "Puck", "gemini-3.8-flash-tts"), ("g-charon", gemini, "Charon", "gemini-3.8-flash-tts"),
        ("g-lite", gemini, "Puck", "gemini-3.8-flash-lite-tts"),
        ("andrew", edge, "en-US-AndrewMultilingualNeural", "+18%")]
for name, fn, *args in jobs:
    try:
        fn(name, *args)
    except Exception as exc:
        print("FAIL", name, type(exc).__name__, str(exc)[:400].replace(KEY, "***"))
for mp3 in sorted(OUT.glob("*.mp3")):
    data = base64.b64encode(mp3.read_bytes()).decode()
    for i in range(0, len(data), 4000):
        print("AUDIO", mp3.stem, data[i:i + 4000])
import numpy as np
from faster_whisper import WhisperModel
model = WhisperModel("small", compute_type="int8")
for mp3 in sorted(OUT.glob("*.mp3")):
    segs, info = model.transcribe(np.frombuffer(subprocess.run(["ffmpeg","-v","error","-i",str(mp3),"-ar","16000","-ac","1","-f","f32le","-"],capture_output=True).stdout, np.float32), language="es", word_timestamps=True)
    print("HEARD", mp3.stem, round(info.duration, 1), " ".join(s.text for s in segs))
