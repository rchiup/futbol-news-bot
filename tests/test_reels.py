import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
import reels
import publisher
from test_publisher import FakeMeta

class ReelTests(unittest.TestCase):
    def test_narration_is_grounded_and_chunks_match(self):
        item={"headline":"Resultado confirmado","caption":"El equipo ganó el partido por dos goles a uno. El delantero marcó el gol decisivo en la segunda parte.","photo_used":True}
        self.assertTrue(reels.eligible(item))
        self.assertEqual(" ".join(reels.narration(item)),item["caption"])
        self.assertFalse(reels.eligible({**item,"match_result":[1,2]}))
        with tempfile.TemporaryDirectory() as tmp:
            cover=Path(tmp)/"cover.jpg"
            Image.new("RGB",(1080,1350),"navy").save(cover)
            frame=Path(tmp)/"frame.png"
            reels.frame(cover,reels.narration(item)[0],item,0,2,frame,"CHAO FELICEVICH")
            with Image.open(frame) as im:
                self.assertEqual(im.size,(1080,1920))

    def test_reel_meta_flow(self):
        client=FakeMeta()
        with patch.dict(os.environ,{"IG_USER_ID":"1234567","IG_ACCESS_TOKEN":"fake-token","EXPECTED_IG_USERNAME":"chaofelicevich"}):
            with patch.object(publisher,"upload_public_video",return_value="https://res.cloudinary.com/demo/video/upload/test.mp4"):
                result=publisher.publish_reel(Path("test.mp4"),"Noticia","test",session=client)
        self.assertEqual(result,"instagram-post-123")
        data=client.posts[0][1]["data"]
        self.assertEqual(data["media_type"],"REELS")
        self.assertEqual(data["share_to_feed"],"true")
        self.assertTrue(data["video_url"].endswith(".mp4"))
        self.assertEqual(len(client.posts),2)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),"FFmpeg not installed")
    def test_real_mp4_encoding(self):
        import wave, math, struct
        item={"id":"t1","headline":"Resultado confirmado","caption":"El equipo ganó el partido por dos goles a uno. El delantero marcó el gol decisivo en la segunda parte.","photo_used":True,"source":"Medio Secreto"}
        spoken=[]
        def fake_tts(text,path):
            spoken.append(text)
            seconds=0.4*len(text.split())
            with wave.open(str(path),"wb") as w:
                w.setnchannels(1); w.setsampwidth(2); w.setframerate(22050)
                w.writeframes(b"".join(struct.pack("<h",int(9000*math.sin(2*math.pi*440*i/22050))) for i in range(int(22050*seconds))))
        with tempfile.TemporaryDirectory() as tmp:
            cover=Path(tmp)/"cover.jpg"
            Image.new("RGB",(1080,1350),"navy").save(cover)
            with patch.dict(reels.ENGINES,{"fake":fake_tts}), patch.dict(os.environ,{"REEL_TTS_ORDER":"fake"}):
                output=reels.render(item,cover,Path(tmp)/"reel.mp4","CHAO FELICEVICH")
            self.assertGreater(output.stat().st_size,1000)
        q=item["reel_quality"]
        self.assertEqual(q["version"],reels.QUALITY_VERSION)
        self.assertGreater(q["mean_db"],-40)
        self.assertEqual(spoken, [" ".join(reels.narration(item))])
        self.assertTrue(q["continuous_voice"])
        self.assertEqual(q["longest_pause_s"], 0)
        self.assertEqual(q["caption_timing"], "estimated")
        self.assertEqual(len(q["caption_bounds_s"]),len(reels.narration(item))+1)
        self.assertAlmostEqual(q["caption_bounds_s"][-1],q["duration"],delta=0.25)  # captions end with the voice
        self.assertTrue(all(q["platforms"].values()))

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),"FFmpeg not installed")
    def test_long_pause_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)/"gap.mp4"
            reels.command(["ffmpeg","-y","-v","error","-f","lavfi","-i","testsrc2=s=1080x1920:r=30:d=6",
                           "-f","lavfi","-i","sine=f=300:d=2","-f","lavfi","-i","anullsrc=r=44100:cl=mono:d=2.5",
                           "-f","lavfi","-i","sine=f=300:d=1.5","-filter_complex","[1][2][3]concat=n=3:v=0:a=1[a]",
                           "-map","0:v","-map","[a]","-c:v","libx264","-pix_fmt","yuv420p","-c:a","aac","-shortest",str(out)])
            with self.assertRaisesRegex(ValueError,"long pause"):
                reels.validate_video(out)

    def test_wrong_geometry_is_not_platform_compatible(self):
        info={"streams":[{"codec_type":"video","codec_name":"h264","pix_fmt":"yuv420p","width":1080,"height":1350},
                         {"codec_type":"audio","codec_name":"aac"}],"format":{"duration":"15"}}
        self.assertFalse(any(reels.platform_compatibility(info).values()))
        info["streams"][0]["height"]=1920
        self.assertTrue(all(reels.platform_compatibility(info).values()))
        info["format"]["duration"]="75"
        self.assertFalse(reels.platform_compatibility(info)["youtube_shorts"])

    def test_offsets_follow_spoken_score_and_names(self):
        import json
        chunks = ["River ganó 2-1", "con el VAR."]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"times.jsonl"
            path.write_text("\n".join(json.dumps(dict(type="WordBoundary", text=w, offset=t))
                            for w,t in zip("River ganó 2 a 1 con el var".split(),
                            (3000000,6200000,9000000,11000000,12500000,20000000,24000000,26000000))))
            cuts = reels.word_cuts(chunks,path)
            self.assertAlmostEqual(cuts[0],1.72)
            self.assertEqual(reels.caption_durations(chunks,3,cuts)[1],"words")
            self.assertEqual(reels.word_cuts(["Mala alineación", "otro texto"],path),[])
            self.assertEqual(reels.caption_durations(chunks,3,[4])[1],"estimated")

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),"FFmpeg not installed")
    def test_short_paces_one_track(self):
        chunks = ["¿Era penal?", "El VAR revisó la jugada", "durante dos minutos."]
        def fake(text, path):
            reels.command(["ffmpeg","-v","error","-f","lavfi","-i","sine=frequency=500:duration=6.5",str(path)])
        with tempfile.TemporaryDirectory() as tmp, patch.dict(reels.ENGINES,{"fake":fake}), patch.dict(os.environ,{"REEL_TTS_ORDER":"fake"}):
            track, durations, engine, alignment = reels.narrate_track(chunks,Path(tmp),True)
            self.assertEqual(len(durations),3)
            self.assertAlmostEqual(sum(durations),7.2,delta=.1)
            self.assertAlmostEqual(reels.duration_of(track),sum(durations))

    def test_keywords_highlighted(self):
        self.assertEqual(reels.highlights("El Barcelona ganó 3-1 al Madrid"),[False,True,False,True,False,True])
        self.assertTrue(reels.highlights("Alexis Sánchez vuelve")[0])

    def test_source_name_never_drawn(self):
        item={"id":"x","headline":"Un titular","caption":"Una frase. Otra frase.","source":"Medio Secreto"}
        import inspect
        self.assertNotIn('item.get("source"',inspect.getsource(reels.text_layer))
        layer=reels.text_layer("Una frase.",item,1,2,"CHAO FELICEVICH")
        self.assertEqual(layer.size,(1080,1920))

    def test_text_stays_inside_platform_safe_zone(self):
        item={"id":"x","headline":"h","caption":"c"}
        for i,chunk in enumerate(["Polémica en el Monumental por un penal","Arturo Vidal respondió con dureza a las críticas recibidas"]):
            layer=reels.text_layer(chunk,item,i,2,"CHAO FELICEVICH")
            box=layer.getchannel("A").getbbox()
            self.assertGreaterEqual(box[1],reels.SAFE_TOP-2)
            self.assertLessEqual(box[2],reels.SAFE_RIGHT+8)
            self.assertLessEqual(box[3],1920-260)

if __name__ == "__main__":
    unittest.main()
