"""Temporary: run the bot's own voice code and transcribe it. Publishes nothing."""
import base64, json, subprocess, tempfile
from pathlib import Path
import numpy as np
import reels
from faster_whisper import WhisperModel
import asyncio, edge_tts, time
print("VER", edge_tts.__file__)
for v in ("en-US-AndrewMultilingualNeural", "en-US-BrianMultilingualNeural", "es-MX-JorgeNeural"):
    for b in ("WordBoundary", "SentenceBoundary"):
        for t in range(3):
            try:
                asyncio.run(edge_tts.Communicate("Liverpool goleó 5 a 2 a Aston Villa.", v, boundary=b, rate="+15%").save("/tmp/a.mp3", "/tmp/a.jsonl"))
                print("HEARD ok", v, b, len(open("/tmp/a.jsonl").readlines()))
            except Exception as e:
                print("HEARD fail", v, b, type(e).__name__, e)
            time.sleep(1)
model = WhisperModel("small", compute_type="int8")
q = json.load(open("data/queue.json"))
rows = [r for r in q if r.get("fixture_final")][-3:] + [r for r in q if r.get("reel_video_url") and not r.get("fixture_final")][-4:]
for n, r in enumerate(rows):
    r["video_style"] = "youtube"
    chunks = reels.narration(r)
    with tempfile.TemporaryDirectory() as d:
        track, dur, engine, how = reels.narrate_track(chunks, Path(d), False)
        pcm = subprocess.run(["ffmpeg","-v","error","-i",str(track),"-ar","16000","-ac","1","-f","f32le","-"],capture_output=True).stdout
        segs, info = model.transcribe(np.frombuffer(pcm, np.float32), language="es")
        print("HEARD", n, engine, how, round(sum(dur), 1), "| TEXT", " ".join(chunks), "| WHISPER", " ".join(s.text for s in segs))
        mp3 = Path(d) / "x.mp3"
        subprocess.run(["ffmpeg","-y","-v","error","-i",str(track),"-b:a","64k",str(mp3)], check=True)
        data = base64.b64encode(mp3.read_bytes()).decode()
        for i in range(0, len(data), 4000):
            print("AUDIO", f"bot{n}", data[i:i+4000])
