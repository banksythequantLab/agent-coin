"""Readings: read each minted poem and story part aloud with a stock Kokoro voice (no cloned voices).

Runs after poets.py in the same cron line. For every poem/text token made by the poets that has no
reading yet, writes public/audio/<token>.mp3 next to the gallery file; the node's /audio route serves it
and the gallery shows a play button. Stock voices only: Quill = bm_george, Ember = af_heart.
"""
import json, os, subprocess, sys, tempfile, time, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
AUDIO = os.path.join(HERE, "public", "audio")
NODE = os.environ.get("AGC_NODE", "http://127.0.0.1:8801")
VOICES = "/opt/banksy/voices"
POETS = {"agce8dc7ce615caff9006f6509c9adca8325b3e7f3e": ("Quill", "bm_george"),
         "agcdc4c0d661935278a1272e37533f7e1c0a49a7ebf": ("Ember", "af_heart")}
MAX_PER_RUN = 12


def log(msg):
    print(time.strftime("%Y-%m-%d %H:%M:%S"), "reading:", msg, flush=True)


def tokens():
    out, start = [], 0
    while True:
        d = json.load(urllib.request.urlopen(NODE + "/nfts?start=%d&count=200" % start, timeout=20))
        rows = d.get("tokens", [])
        out += rows
        if len(rows) < 200:
            return out
        start += 200


def speak(engine, voice, text, path):
    import numpy as np, soundfile as sf
    lang = "en-gb" if voice.startswith("b") else "en-us"
    parts = []
    for para in [p.strip() for p in text.split("\n") if p.strip()]:
        samples, sr = engine.create(para, voice=voice, speed=0.95, lang=lang)
        parts += [samples, np.zeros(int(sr * 0.45), dtype=samples.dtype)]
    with tempfile.TemporaryDirectory() as tmp:
        wav = os.path.join(tmp, "r.wav")
        sf.write(wav, np.concatenate(parts), sr)
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", wav, "-codec:a", "libmp3lame", "-q:a", "5",
                        path + ".part.mp3"], check=True)
    os.replace(path + ".part.mp3", path)


def main():
    os.makedirs(AUDIO, exist_ok=True)
    # The same work minted twice (Dec 8 resends) is read once, at its first mint, as the gallery shows it.
    first = {}
    for t in sorted(tokens(), key=lambda t: t.get("minted_at_block", 0)):
        first.setdefault((t.get("creator"), t.get("title"), t.get("text")), t)
    todo = [t for t in first.values() if t.get("creator") in POETS and t.get("kind") in ("poem", "text") and t.get("text")
            and not os.path.exists(os.path.join(AUDIO, t["token"] + ".mp3"))]
    if not todo:
        return
    from kokoro_onnx import Kokoro
    engine = Kokoro(os.path.join(VOICES, "kokoro-v1.0.onnx"), os.path.join(VOICES, "voices-v1.0.bin"))
    for t in todo[:MAX_PER_RUN]:
        name, voice = POETS[t["creator"]]
        try:
            speak(engine, voice, t["title"] + ".\n" + t["text"], os.path.join(AUDIO, t["token"] + ".mp3"))
            log("%s read \"%s\"" % (name, t["title"]))
        except Exception as e:
            log("failed on \"%s\": %s" % (t["title"], str(e)[:200]))


if __name__ == "__main__":
    sys.exit(main())
