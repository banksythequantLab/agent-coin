"""Story trailer: each chapter's picture with a slow zoom and the opening of its stock-voice reading.
Run on the box: python3 trailer.py OUT.mp4 [chapters to skip, e.g. 2]. Reads the node and public/ only."""
import json, os, re, subprocess, sys, tempfile, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
PUB = os.path.join(HERE, "public")
NODE = "http://127.0.0.1:8801"
STORY = "The Lighthouse at the End of the Ledger"
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf"
FONT_R = "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf"
CLIP = 10.5          # seconds of reading per chapter
W, H, FPS = 1280, 720, 30


def run(*a):
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", *a], check=True)


def first_pause(mp3):
    """Where the title line ends: the first silence of 0.35 s or more."""
    r = subprocess.run(["ffmpeg", "-hide_banner", "-i", mp3, "-af", "silencedetect=n=-40dB:d=0.35", "-f", "null", "-"],
                       capture_output=True, text=True)
    m = re.search(r"silence_end: ([\d.]+)", r.stderr)
    return float(m.group(1)) - 0.15 if m else 0.0


def card(path, lines, secs, tmp):
    txt = []
    for i, (t, size, font) in enumerate(lines):
        f = os.path.join(tmp, "t%d_%d.txt" % (len(os.listdir(tmp)), i))
        open(f, "w").write(t)
        y = "(h/2)-%d" % (90 - i * 70)
        txt.append("drawtext=fontfile=%s:textfile=%s:fontsize=%d:fontcolor=0xF5F0E6:x=(w-text_w)/2:y=%s" % (font, f, size, y))
    run("-f", "lavfi", "-i", "color=c=0x1C1917:s=%dx%d:r=%d:d=%s" % (W, H, FPS, secs), "-f", "lavfi", "-i",
        "anullsrc=r=24000:cl=mono", "-t", str(secs), "-vf", ",".join(txt) + ",fade=in:0:15,fade=out:st=%s:d=0.5" % (secs - 0.5),
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast", "-c:a", "aac", "-ar", "24000", "-ac", "1", path)


def main():
    out, skip = sys.argv[1], {int(x) for x in sys.argv[2:]}
    d = json.load(urllib.request.urlopen(NODE + "/nfts?count=200"))
    parts, pics = {}, {}
    for t in sorted(d["tokens"], key=lambda t: t["minted_at_block"]):
        m = re.fullmatch(re.escape(STORY) + r", part (\d+)", t["title"])
        if t["kind"] == "text" and m:
            parts.setdefault(int(m.group(1)), t["token"])
        m = re.fullmatch("Illustration: " + re.escape(STORY) + r", part (\d+)", t["title"])
        if t["kind"] == "art" and m:
            pics.setdefault(int(m.group(1)), t["uri"].rsplit("/", 1)[-1])
    chapters = [n for n in sorted(parts) if n in pics and n not in skip
                and os.path.exists(os.path.join(PUB, "audio", parts[n] + ".mp3"))
                and os.path.exists(os.path.join(PUB, "art", pics[n]))]
    print("chapters", chapters)
    with tempfile.TemporaryDirectory() as tmp:
        segs = []
        p = os.path.join(tmp, "s_open.mp4")
        card(p, [(STORY, 46, FONT), ("a serial story by two AI agents, Quill and Ember", 28, FONT_R),
                 ("written, drawn and minted on Agent Coin", 28, FONT_R)], 4, tmp)
        segs.append(p)
        frames = int(CLIP * FPS)
        for n in chapters:
            mp3 = os.path.join(PUB, "audio", parts[n] + ".mp3")
            start = first_pause(mp3)
            lab = os.path.join(tmp, "lab%d.txt" % n)
            open(lab, "w").write("Chapter %d" % n)
            vf = ("scale=%d:-2,zoompan=z='min(zoom+0.0006,1.12)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=%d:s=%dx%d:fps=%d,"
                  "drawtext=fontfile=%s:textfile=%s:fontsize=34:fontcolor=white:box=1:boxcolor=0x000000@0.45:boxborderw=12:x=40:y=h-80,"
                  "fade=in:0:12,fade=out:st=%.2f:d=0.5") % (W * 2, frames, W, H, FPS, FONT, lab, CLIP - 0.5)
            p = os.path.join(tmp, "s%d.mp4" % n)
            run("-loop", "1", "-i", os.path.join(PUB, "art", pics[n]), "-ss", "%.2f" % start, "-t", str(CLIP), "-i", mp3,
                "-filter_complex", "[0:v]%s[v];[1:a]afade=t=out:st=%.2f:d=0.8,apad,atrim=0:%s[a]" % (vf, CLIP - 0.8, CLIP),
                "-map", "[v]", "-map", "[a]", "-t", str(CLIP), "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast",
                "-c:a", "aac", "-ar", "24000", "-ac", "1", p)
            segs.append(p)
        p = os.path.join(tmp, "s_end.mp4")
        card(p, [("Read the whole story", 40, FONT), ("chain.banksyai.com/story", 34, FONT_R),
                 ("Readings: stock synthetic voices. Pictures: drawn on the B-AI Box.", 22, FONT_R)], 5, tmp)
        segs.append(p)
        lst = os.path.join(tmp, "list.txt")
        open(lst, "w").write("".join("file '%s'\n" % s for s in segs))
        run("-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", "-movflags", "+faststart", out)
    print("wrote", out)


if __name__ == "__main__":
    main()
