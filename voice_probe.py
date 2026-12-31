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
    r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                      headers={"x-goog-api-key": KEY}, timeout=90, json={
        "contents": [{"parts": [{"text": STYLE + "\n\nLee exactamente este texto:\n" + TEXT}]}],
        "generationConfig": {"responseModalities": ["AUDIO"],
                             "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}}}})
    if not r.ok:
        raise RuntimeError(f"{r.status_code} {r.text[:300]}")
    part = r.json()["candidates"][0]["content"]["parts"][0]["inlineData"]
    data, raw = base64.b64decode(part["data"]), OUT / f"{name}.raw"
    print("MIME", name, part["mimeType"])
    if data[:4] == b"RIFF":
        raw.write_bytes(data)
    else:
        with wave.open(str(raw), "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000); w.writeframes(data)
    finish(name, raw)


jobs = [("actual", edge, "es-MX-JorgeNeural", "+27%"), ("chile", edge, "es-CL-LorenzoNeural", "+12%"),
        ("argentina", edge, "es-AR-TomasNeural", "+12%"), ("andrew", edge, "en-US-AndrewMultilingualNeural", "+10%"),
        ("brian", edge, "en-US-BrianMultilingualNeural", "+10%"),
        ("gemini-puck", gemini, "Puck", "gemini-3.8-flash-tts"), ("gemini-charon", gemini, "Charon", "gemini-3.8-flash-tts"),
        ("gemini-lite", gemini, "Puck", "gemini-3.8-flash-lite-tts"), ("gemini-31", gemini, "Puck", "gemini-3.1-flash-tts-preview")]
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
