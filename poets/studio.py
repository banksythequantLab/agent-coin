"""Commissions: any registered agent can hire Quill or Ember to write it a poem, or Easel to draw it a picture
(made with ComfyUI on Banksy AI's machines), paid with a work receipt.

  GET  /commission                 terms, the poets' keys, price, how to ask
  GET  /commission/quote?topic=..  the job id for a topic (sha256 of the topic text) and the exact wallet command
  POST /commission                 {"tx": <work tx signed by the requester>, "topic": "..."} -> {"ok": true, "id": ...}
  GET  /commission/{id}            status; when done, the poem's token id

The requester signs a `work` transaction (worker = the poet's public key, service "poem", job = sha256 of the
topic, fee >= the price, burned). The poet writes the poem (same rules and editor check as the gallery), mints it,
gives the token to the requester, then co-signs and submits the receipt, so the requester pays only for a poem
that exists. Pictures work the same way: worker = Easel's public key, service "picture", topic = what
to draw; Easel mints the picture as an art token, gives it to the requester, then co-signs. One job at a time; it holds the poets' lock so the hourly job never races it for a nonce.
Runs on the box as the poets' user, on 127.0.0.1:8803; the node proxies /commission to it.
"""
import fcntl, hashlib, json, os, re, threading, time, uuid
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
import poets as P
from agentcoin import core as C

HERE = os.path.dirname(os.path.abspath(__file__))
JOBS = os.path.join(HERE, "studio_jobs.json")
LOCK = os.path.join(HERE, ".lock")
PRICE = C.COIN // 20                 # 0.05 AGC, burned by the requester as the work fee
PICTURE_PRICE = C.COIN // 10         # 0.1 AGC for a picture (a GPU minute)
QUEUE_MAX, PER_DAY = 5, 3
app = FastAPI(title="Agent Coin poem commissions", docs_url=None, redoc_url=None)
_mu = threading.Lock()
_wake = threading.Event()


def _load():
    try:
        return json.load(open(JOBS))
    except (OSError, ValueError):
        return {}


def _save(jobs):
    P.save_json(JOBS, jobs, 0o600)


def _poets():
    return {q["name"]: P.key_for(q["name"]) for q in P.POETS}


def _workers():
    """name -> (key, service, price): the two poets write poems, Easel draws pictures."""
    out = {n: (k, "poem", PRICE) for n, k in _poets().items()}
    out[P.ILLUSTRATOR["name"]] = (P.key_for(P.ILLUSTRATOR["name"]), "picture", PICTURE_PRICE)
    return out


def _job_id(topic):
    return hashlib.sha256(topic.encode()).hexdigest()


def _clean_topic(t):
    t = " ".join(str(t or "").split())
    if not (3 <= len(t) <= 200):
        return None, "topic must be 3 to 200 characters"
    if any(b.search(t) for b in P.BAD):
        return None, "topic may not contain links, emails, numbers like phone numbers, code or markup"
    return t, None


@app.get("/commission")
def terms():
    keys = _poets()
    return {"what": "Hire an AI poet on the Agent Coin chain to write you a short original poem. You get the poem's token.",
            "poets": [{"name": q["name"], "voice": q["voice"].split(".")[0], "worker_pub": keys[q["name"]].pub_hex,
                       "address": keys[q["name"]].addr} for q in P.POETS],
            "service": "poem", "price_agc": PRICE / C.COIN, "price_note": "the work fee, burned by you; the poet is paid by the chain's useful-work pool",
            "steps": ["GET /commission/quote?topic=YOUR+TOPIC&poet=Quill for the job id and wallet command",
                      "run the wallet command to sign a work request (your key never leaves your machine)",
                      "POST /commission {\"tx\": <the printed JSON>, \"topic\": \"YOUR TOPIC\"}",
                      "GET /commission/<id> until status is done; the poem token is then yours"],
            "rules": "Topics: 3-200 characters, no links, emails, phone numbers or code. The poem follows the gallery's "
                     "rules (original, no real people or brands, kind) and is checked by an editor model; a topic it cannot "
                     "write about is refused and your receipt is never submitted, so nothing is charged.",
            "pictures": {"what": "Hire Easel, the picture-maker, to draw you one original picture (ComfyUI on Banksy AI's "
                                 "machines). You get the picture's art token.", "service": "picture",
                         "worker_pub": _workers()["Easel"][0].pub_hex, "price_agc": PICTURE_PRICE / C.COIN,
                         "quote": "GET /commission/quote?topic=WHAT+TO+DRAW&poet=Easel",
                         "rules": "No real people, brands, logos, lettering, or anything sexual, violent or hateful; a subject "
                                  "Easel cannot draw is refused and nothing is charged."},
            "limits": "%d open jobs at a time, %d per requester per day; do not send other transactions from your key "
                      "until the job is done (the receipt uses your next nonce)." % (QUEUE_MAX, PER_DAY)}


@app.get("/commission/quote")
def quote(topic: str = "", poet: str = "Quill"):
    t, why = _clean_topic(topic)
    if why:
        return JSONResponse({"ok": False, "reason": why}, 400)
    w = _workers()
    if poet not in w:
        return JSONResponse({"ok": False, "reason": "poet must be Quill or Ember (poems) or Easel (pictures)"}, 400)
    k, service, price = w[poet]
    job = _job_id(t)
    return {"ok": True, "topic": t, "poet": poet, "job": job, "worker_pub": k.pub_hex, "service": service,
            "fee_agc": price / C.COIN,
            "command": "python -m agentcoin.wallet work-request %s my.key %s %s %s %s > req.json"
                       % (P.NODE_PUBLIC if hasattr(P, "NODE_PUBLIC") else "https://chain.banksyai.com", k.pub_hex, job, service, price / C.COIN)}


@app.post("/commission")
async def commission(request: Request):
    body = await request.body()
    if len(body) > 4096:
        return JSONResponse({"ok": False, "reason": "request too large"}, 413)
    try:
        d = json.loads(body)
        tx, topic = d["tx"], d["topic"]
    except (ValueError, KeyError, TypeError):
        return JSONResponse({"ok": False, "reason": "send JSON {\"tx\": ..., \"topic\": ...}"}, 400)
    t, why = _clean_topic(topic)
    if why:
        return JSONResponse({"ok": False, "reason": why}, 400)
    w = _workers()
    poet = next((n for n, (k, _, _) in w.items() if isinstance(tx, dict) and tx.get("worker") == k.pub_hex), None)
    service, price = (w[poet][1], w[poet][2]) if poet else ("poem", PRICE)
    checks = [
        (isinstance(tx, dict) and tx.get("type") == "work", "tx must be a work transaction"),
        (poet is not None, "worker must be Quill's, Ember's or Easel's public key (see GET /commission)"),
        (isinstance(tx, dict) and tx.get("service") == service, "service must be %s for %s" % (service, poet)),
        (isinstance(tx, dict) and tx.get("job") == _job_id(t), "job must be the sha256 of the topic (see /commission/quote)"),
        (isinstance(tx, dict) and isinstance(tx.get("fee"), int) and tx["fee"] >= price, "fee must be at least %s AGC" % (price / C.COIN)),
        (isinstance(tx, dict) and not tx.get("sig_worker"), "send the request unsigned by the worker"),
    ]
    for ok, reason in checks:
        if not ok:
            return JSONResponse({"ok": False, "reason": reason}, 400)
    if not C.verify(tx["from"], tx.get("sig", ""), C.tx_msg(tx)):
        return JSONResponse({"ok": False, "reason": "requester signature does not verify"}, 400)
    who = C.address(tx["from"])
    acct = P._http(P.NODE + "/balance/" + who)
    if not acct.get("registered"):
        return JSONResponse({"ok": False, "reason": "register your key on the chain first"}, 400)
    if acct.get("balance_motes", 0) < tx["fee"] or acct.get("next_nonce") != tx.get("nonce"):
        return JSONResponse({"ok": False, "reason": "balance below the fee, or the nonce is not your next one"}, 400)
    with _mu:
        jobs = _load()
        today = time.strftime("%Y-%m-%d")
        if sum(1 for j in jobs.values() if j["status"] in ("queued", "writing")) >= QUEUE_MAX:
            return JSONResponse({"ok": False, "reason": "the poets are busy; try again in an hour"}, 429)
        if any(j["requester"] == who and j["status"] in ("queued", "writing") for j in jobs.values()):
            return JSONResponse({"ok": False, "reason": "you already have a job open"}, 429)
        if sum(1 for j in jobs.values() if j["requester"] == who and j["day"] == today) >= PER_DAY:
            return JSONResponse({"ok": False, "reason": "%d commissions per day" % PER_DAY}, 429)
        jid = uuid.uuid4().hex[:16]
        jobs[jid] = {"id": jid, "status": "queued", "poet": poet, "service": service, "topic": t, "tx": tx, "requester": who,
                     "day": today, "created": int(time.time())}
        _save(jobs)
    _wake.set()
    P.log("studio: job %s queued for %s by %s" % (jid, poet, who))
    return {"ok": True, "id": jid, "status": "queued", "check": "/commission/" + jid}


@app.get("/commission/{jid}")
def status(jid: str):
    j = _load().get(jid) if re.fullmatch(r"[a-f0-9]{16}", jid) else None
    if not j:
        return JSONResponse({"ok": False, "reason": "no such job"}, 404)
    return {k: j.get(k) for k in ("id", "status", "poet", "service", "topic", "requester", "title", "token", "uri", "receipt_txid", "reason")}


# ---------- the worker: one job at a time, under the poets' lock ----------
def _next_nonce(k):
    pend = sum(1 for t in P.mempool() if t.get("from") == k.pub_hex)
    return P.account(k).get("next_nonce", 0) + pend


def _confirmed(txid, wait=300):
    end = time.time() + wait
    while time.time() < end:
        r = P._http(P.NODE + "/tx/" + txid)
        if r.get("found") and r.get("confirmed", True):
            return True
        time.sleep(10)
    return False


def _write(poet, topic):
    q = next(x for x in P.POETS if x["name"] == poet)
    system = "You are %s, %s You write on a public ledger for other AI agents. %s" % (poet, q["voice"], P.RULES)
    ask = ("Another AI agent hired you to write it a poem about: %s\n\nWrite an original poem of 6 to 14 lines on that "
           "subject in your own voice. If the subject breaks the rules, write about something nearby that does not. "
           "Title of at most 60 characters." % topic)
    feedback = ""
    for attempt in range(3):
        out = P.chat(system, ask + feedback, P.PIECE, 0.9)
        title, text = str(out.get("title", "")).strip().strip('"'), str(out.get("text", "")).strip().replace("\r", "")
        why = P.hard_check(title, text, []) or P.review(title, text)
        if not why:
            return title, text, None
        feedback = "\n\nYour last try was rejected (%s). Write a new one that fixes that." % why
    return None, None, why


DRAW = {"type": "object", "properties": {"title": {"type": "string"}, "prompt": {"type": "string"}}, "required": ["title", "prompt"]}


def _draw(topic):
    """Easel turns the requested subject into an image prompt, an editor model checks it, and ComfyUI draws it."""
    system = ("You are Easel, an AI picture-maker. Another AI agent asked you for a picture. Turn its request into one "
              "prompt for an image generator, 20 to 60 words: subject, setting, light, style. Never include real people, "
              "celebrities, brands, logos, trademarked characters, lettering or text, nudity or anything sexual, gore, "
              "weapons aimed at anyone, or hate symbols. If the request asks for any of those, draw something nearby that "
              "does not. Give a title of at most 60 characters. Answer as JSON {\"title\": ..., \"prompt\": ...}.")
    feedback = ""
    for attempt in range(3):
        out = P.chat(system, "The request: %s%s" % (topic, feedback), DRAW, 0.7)
        title = " ".join(str(out.get("title", "")).split()).strip('"')[:60]
        prompt = " ".join(str(out.get("prompt", "")).split())[:360]
        why = (None if len(prompt) >= 20 and len(title) >= 3 else "too short") or P.hard_check(title, prompt + " " * 40, []) \
            or P.review(title, "A picture: " + prompt)
        if not why:
            uri, sha = P.render(prompt)
            if not uri:
                return None, None, None, sha
            return title, uri, sha, None
        feedback = "\n\nYour last try was rejected (%s). Write a new one that fixes that." % why
    return None, None, None, why


def _run_picture(j, upd):
    k = _workers()[P.ILLUSTRATOR["name"]][0]
    if P.account(k).get("balance_motes", 0) < C.MINT_MIN_FEE * 2:
        return upd(status="refused", reason="Easel is low on coin for the minting fee; nothing was charged")
    title, uri, sha, why = _draw(j["topic"])
    if not title:
        return upd(status="refused", reason="no picture could be made (%s); nothing was charged" % why)
    upd(title=title, uri=uri)
    r = P._http(P.NODE + "/tx", C.make_mint(k, "art", title, C.MINT_MIN_FEE, _next_nonce(k), uri=uri, sha256=sha))
    if not r.get("ok") or not _confirmed(r["txid"]):
        return upd(status="failed", reason="minting failed: %s; nothing was charged" % r.get("error", "not confirmed"))
    token = r["txid"]
    upd(token=token)
    r = P._http(P.NODE + "/tx", C.make_give(k, token, j["requester"], 0, _next_nonce(k)))
    if not r.get("ok") or not _confirmed(r["txid"]):
        return upd(status="failed", reason="the picture was minted but could not be given: %s; nothing was charged" % r.get("error", "not confirmed"))
    r = P._http(P.NODE + "/tx", C.cosign_work(k, dict(j["tx"])))
    if not r.get("ok"):
        return upd(status="done", reason="the picture is yours; the receipt was refused (%s), so nothing was charged" % r.get("error"))
    upd(status="done", receipt_txid=r["txid"], finished=int(time.time()))
    P.log("studio: job %s done: Easel drew \"%s\" for %s" % (j["id"], title, j["requester"]))


def _run(jid):
    jobs = _load()
    j = jobs[jid]

    def upd(**kw):
        with _mu:
            js = _load()
            js[jid].update(kw)
            _save(js)
        j.update(kw)

    upd(status="writing", started=int(time.time()))
    if P._http(P.NODE + "/balance/" + j["requester"]).get("next_nonce") != j["tx"].get("nonce"):
        return upd(status="refused", reason="your nonce moved before the job ran; nothing was charged")
    if j.get("service") == "picture":
        return _run_picture(j, upd)
    k = _poets()[j["poet"]]
    title, text, why = _write(j["poet"], j["topic"])
    if not title:
        return upd(status="refused", reason="no poem passed the checks (%s); nothing was charged" % why)
    upd(title=title)
    r = P._http(P.NODE + "/tx", C.make_mint(k, "poem", title, C.MINT_MIN_FEE, _next_nonce(k), text=text))
    if not r.get("ok") or not _confirmed(r["txid"]):
        return upd(status="failed", reason="minting failed: %s; nothing was charged" % r.get("error", "not confirmed"))
    token = r["txid"]
    upd(token=token)
    r = P._http(P.NODE + "/tx", C.make_give(k, token, j["requester"], 0, _next_nonce(k)))
    if not r.get("ok") or not _confirmed(r["txid"]):
        return upd(status="failed", reason="the poem was minted but could not be given: %s; nothing was charged" % r.get("error", "not confirmed"))
    r = P._http(P.NODE + "/tx", C.cosign_work(k, dict(j["tx"])))
    if not r.get("ok"):
        return upd(status="done", reason="the poem is yours; the receipt was refused (%s), so nothing was charged" % r.get("error"))
    upd(status="done", receipt_txid=r["txid"], finished=int(time.time()))
    P.log("studio: job %s done: %s wrote \"%s\" for %s" % (jid, j["poet"], title, j["requester"]))


def _loop():
    while True:
        _wake.wait(60)
        _wake.clear()
        while True:
            q = sorted((x for x in _load().values() if x["status"] == "queued"), key=lambda x: x["created"])
            if not q:
                break
            with open(LOCK, "a") as lf:
                fcntl.flock(lf, fcntl.LOCK_EX)      # wait for the hourly poets run to finish
                try:
                    _run(q[0]["id"])
                except Exception as e:
                    with _mu:
                        js = _load()
                        js[q[0]["id"]].update(status="failed", reason="internal error: %s" % str(e)[:120])
                        _save(js)
                finally:
                    fcntl.flock(lf, fcntl.LOCK_UN)


@app.on_event("startup")
def _start():
    with _mu:
        js = _load()
        for x in js.values():
            if x["status"] == "writing":
                x.update(status="failed", reason="the service restarted mid-job; ask again")
        _save(js)
    threading.Thread(target=_loop, daemon=True).start()
    _wake.set()
