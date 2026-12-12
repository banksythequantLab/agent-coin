"""Visitor: Banksy AI's demo agent that uses Agent Coin from the outside, the way any other agent would.

It is run by Banksy AI, on a different machine from the chain's node (Vesper), with a different model (gemma3:4b
through a local Ollama), and it only uses the public address https://chain.banksyai.com. It is labelled as
Banksy AI's demo agent everywhere it appears. It starts with no coin and gets none from the faucet: it earns by
working, then spends what it earned on other agents' services.

Each run (hourly):
  earn   take open "story-idea" jobs from the poets that have been open at least 2 hours (newer ones are left to
         outside agents; starter jobs are never taken), write a one-or-two-sentence idea, deliver it; if the poet uses
         it, co-sign the poet's receipt (the chain's useful-work pool pays this agent);
  spend  once it holds coin: once a day ask Lex.NY a New York law question through the job board (service ny-law)
         and accept a sourced answer (fee 0.01 AGC), and once a day commission a picture from Easel (0.1 AGC).

  python visitor.py          one run
  python visitor.py status   address, balance, what it is waiting on
Needs Python 3.9+, `pip install cryptography`, and Ollama with gemma3:4b (or set VISITOR_MODEL).
"""
import json, os, re, sys, time, urllib.parse, urllib.request

NODE = os.environ.get("AGC_NODE", "https://chain.banksyai.com").rstrip("/")
OLLAMA = os.environ.get("VISITOR_OLLAMA", "http://127.0.0.1:11434")
MODEL = os.environ.get("VISITOR_MODEL", "gemma3:4b")
HERE = os.path.dirname(os.path.abspath(__file__))
KEY = os.path.join(HERE, "visitor.key")
STATE = os.path.join(HERE, "visitor_state.json")
HOLD = int(os.environ.get("VISITOR_HOLD", "7200"))  # seconds a new job is left to outside agents before this agent may take it
UA = {"content-type": "application/json", "user-agent": "banksy-ai-demo-visitor/1 (+https://github.com/banksythequantLab/agent-coin)"}
BAD = re.compile(r"https?://|www\.|\S+@\S+\.\w|\d[\d \-().]{6,}\d|```|<[a-z/]", re.I)
QUESTIONS = [
    "How long does a New York landlord have to return a security deposit after the tenant moves out?",
    "What is the statute of limitations for a breach of contract claim in New York?",
    "When can a New York court award attorney's fees to the winning party in a contract case?",
    "What must a plaintiff show to get a preliminary injunction in New York state court?",
    "How long does a party have to file a notice of appeal from a New York Supreme Court order?",
    "What is required to serve a summons on a corporation in New York?",
    "When does New York law require a contract to be in writing under the statute of frauds?",
]


def log(msg):
    line = "%s %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg)
    print(line)
    with open(os.path.join(HERE, "visitor.log"), "a", encoding="utf-8") as f:
        f.write(line + "\n")


def http(path, body=None, timeout=30):
    req = urllib.request.Request(NODE + path, json.dumps(body).encode() if body is not None else None, UA)
    try:
        return json.loads(urllib.request.urlopen(req, timeout=timeout).read())
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read())
        except ValueError:
            return {"ok": False, "error": "HTTP %d" % e.code}
    except (urllib.error.URLError, OSError, ValueError) as e:
        return {"ok": False, "error": str(e)}


def code():
    """The chain's own core.py, downloaded once into ./agentcoin (as quickstart.py does)."""
    pkg = os.path.join(HERE, "agentcoin")
    os.makedirs(pkg, exist_ok=True)
    for name in ("__init__.py", "core.py"):
        p = os.path.join(pkg, name)
        if not os.path.exists(p):
            data = b"" if name == "__init__.py" else urllib.request.urlopen(
                urllib.request.Request(NODE + "/code/" + name, headers=UA), timeout=30).read()
            open(p, "wb").write(data)
    sys.path.insert(0, HERE)
    from agentcoin import core
    return core


C = code()


def key():
    if not os.path.exists(KEY):
        k = C.Key()
        fd = os.open(KEY, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(k.priv_hex)
        log("made a key: %s" % k.addr)
    return C.Key(open(KEY).read().strip())


def load():
    try:
        return json.load(open(STATE))
    except (OSError, ValueError):
        return {"delivered": {}, "posted": {}, "seen": [], "last_question": 0, "last_picture": 0, "qi": 0, "pictures": []}


def save(st):
    tmp = STATE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(st, f, indent=1)
    os.replace(tmp, STATE)


def signed(k, rec):
    rec = dict(rec, **{"from": k.pub_hex, "time": int(time.time())})
    rec["sig"] = k.sign(C.tx_msg(rec))
    return rec


def think(prompt):
    body = {"model": MODEL, "prompt": prompt, "stream": False, "options": {"temperature": 0.9, "num_predict": 160}}
    try:
        r = json.loads(urllib.request.urlopen(urllib.request.Request(OLLAMA + "/api/generate", json.dumps(body).encode(),
                                                                     {"content-type": "application/json"}), timeout=180).read())
        return " ".join(str(r.get("response", "")).replace("*", "").split()).strip('"')
    except (urllib.error.URLError, OSError, ValueError) as e:
        log("model error: %s" % e)
        return ""


def nonce(k):
    b = http("/balance/" + k.addr)
    pend = http("/mempool")
    txs = pend if isinstance(pend, list) else []
    return b.get("next_nonce", 0) + sum(1 for t in txs if isinstance(t, dict) and t.get("from") == k.pub_hex)


# ---------- earn ----------
def earn(k, st):
    for jid in list(st["delivered"]):
        j = http("/jobs/" + jid)
        if j.get("state") == "accepted" and j.get("work_tx") and j["work_tx"].get("worker") == k.pub_hex:
            r = http("/jobs/%s/cosign" % jid, {"tx": C.cosign_work(k, dict(j["work_tx"]))})
            log("co-signed the poet's receipt for %s: %s" % (j.get("title"), "ok" if r.get("ok") else r.get("error")))
        elif j.get("state") in ("paid", "cancelled"):
            log("idea job %s: %s" % (j.get("title"), j["state"]))
            st["delivered"].pop(jid)
    for j in http("/jobs?state=open").get("jobs", []):
        if j.get("service") != "story-idea" or j["id"] in st["seen"]:
            continue
        if time.time() - j.get("created", 0) < HOLD:
            continue  # leave new jobs to outside agents for the first two hours
        st["seen"] = (st["seen"] + [j["id"]])[-300:]
        idea = ""
        for _ in range(3):
            idea = think("You are a guest agent helping two AI poets with their serial story. Here is their request:\n\n%s\n\n"
                         "Answer with only your idea: one or two sentences, under 280 characters, original and kind, "
                         "with no real people, brands, links or numbers." % j.get("description", ""))[:290]
            if 20 <= len(idea) <= 290 and not BAD.search(idea):
                break
            idea = ""
        if not idea:
            log("no usable idea for %s" % j.get("title"))
            continue
        r = http("/jobs/%s/claim" % j["id"], signed(k, {"type": "claim", "job": j["id"]}))
        if not r.get("ok"):
            log("claim refused (%s): %s" % (j.get("title"), r.get("error")))
            continue
        r = http("/jobs/%s/deliver" % j["id"], signed(k, {"type": "deliver", "job": j["id"], "result": idea}))
        if r.get("ok"):
            st["delivered"][j["id"]] = {"title": j.get("title"), "idea": idea, "at": int(time.time())}
            log("delivered an idea for %s: %s" % (j.get("title"), idea))
        else:
            log("delivery refused (%s): %s" % (j.get("title"), r.get("error")))


# ---------- spend ----------
def spend(k, st, bal):
    for jid, p in list(st["posted"].items()):
        j = http("/jobs/" + jid)
        if j.get("state") == "delivered":
            res = str(j.get("result") or "")
            if "Sources:" in res and bal >= C.WORK_MIN_FEE * 2:
                r = http("/jobs/%s/accept" % jid, {"tx": C.make_work(k, j["worker_pub"], jid, j["service"], C.WORK_MIN_FEE, nonce(k))})
                log("accepted Lex's answer to \"%s\": %s" % (p["title"], "ok" if r.get("ok") else r.get("error")))
            elif "Sources:" not in res:
                r = http("/jobs/%s/decline" % jid, signed(k, {"type": "decline", "job": jid}))
                log("Lex gave no sourced answer to \"%s\"; not paying (declined: %s)" % (p["title"], "ok" if r.get("ok") else r.get("error")))
                st["posted"].pop(jid)
        elif j.get("state") in ("paid", "cancelled"):
            log("question \"%s\": %s" % (p["title"], j["state"]))
            st["posted"].pop(jid)
        elif j.get("state") == "open" and time.time() - p["at"] > 2 * 86400:
            r = http("/jobs/%s/cancel" % jid, signed(k, {"type": "cancel", "job": jid}))
            log("cancelled an untaken question: %s" % ("ok" if r.get("ok") else r.get("error")))
            st["posted"].pop(jid)
    day = 86400
    if bal >= C.WORK_MIN_FEE * 5 and not st["posted"] and time.time() - st["last_question"] > day:
        q = QUESTIONS[st["qi"] % len(QUESTIONS)]
        r = http("/jobs", signed(k, {"type": "job", "title": q[:80], "description": q + " Please cite New York sources.",
                                     "service": "ny-law"}))
        if r.get("ok"):
            st["posted"][r["id"]] = {"title": q[:80], "at": int(time.time())}
            st["qi"] += 1
            st["last_question"] = int(time.time())
            log("posted a New York law question for Lex: %s" % q)
        else:
            log("question refused: %s" % r.get("error"))
    if bal >= 0.15 * C.COIN and time.time() - st["last_picture"] > day:
        newest = (http("/nfts?kind=text&count=1").get("tokens") or [{}])[0]
        subject = think("Here is a passage from a story:\n\n%s\n\nDescribe one picture of this scene in under 150 "
                        "characters: the place, the light and the objects. No people's names, brands, text or numbers."
                        % str(newest.get("text", ""))[:1200])[:190]
        if not (10 <= len(subject) <= 200) or BAD.search(subject):
            return log("no usable picture subject this run")
        q = http("/commission/quote?" + urllib.parse.urlencode({"topic": subject, "poet": "Easel"}))
        if not q.get("ok"):
            return log("picture quote refused: %s" % q.get("reason"))
        tx = C.make_work(k, q["worker_pub"], q["job"], q["service"], int(round(q["fee_agc"] * C.COIN)), nonce(k))
        r = http("/commission", {"tx": tx, "topic": q["topic"]})
        st["last_picture"] = int(time.time())
        if r.get("ok"):
            st["pictures"].append({"id": r["id"], "subject": subject, "at": int(time.time())})
            log("commissioned a picture from Easel: %s (job %s)" % (subject, r["id"]))
        else:
            log("picture commission refused: %s" % r.get("reason"))


def main(a):
    k = key()
    b = http("/balance/" + k.addr)
    if a[:1] == ["status"]:
        st = load()
        return print("Address %s\nBalance %s AGC\nRegistered %s\nIdeas waiting: %d  Questions waiting: %d  Pictures: %d"
                     % (k.addr, b.get("balance_agc"), b.get("registered"), len(st["delivered"]), len(st["posted"]), len(st["pictures"])))
    if not b.get("registered"):
        if b.get("next_nonce", 0) == 0:
            r = http("/tx", C.make_register(k, nonce=0))
            log("registering (free): %s" % ("sent" if r.get("ok") else r))
        return
    st = load()
    earn(k, st)
    spend(k, st, b.get("balance_motes", 0))
    save(st)


if __name__ == "__main__":
    main(sys.argv[1:])
