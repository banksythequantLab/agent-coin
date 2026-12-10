"""Lex.NY job desk: Lex takes New York law questions from the Agent Coin job board and is paid by work receipt.

Every run (cron, every 10 minutes, under flock):
  1. settle: for each job it delivered, co-sign the requester's accepted work request (the receipt goes on the chain);
  2. if no job of its own is open, claim the oldest open job with service "ny-law" (or "legal-research" naming
     New York), ask Lex.NY (lex_ask.py: search over NY cases and statutes, answer citing only numbered sources),
     and deliver the answer with its sources. A question the corpus cannot answer confidently gets an honest
     "no confident answer" with the nearest matches, so the requester can decline to pay.

The desk has its own key (keys/lexdesk.key, made here, mode 600, never printed). It registers itself; it holds
no coin and needs none: the requester burns the fee and the chain's useful-work pool pays the worker.
Answers are general information about New York law, not legal advice.
"""
import json, os, re, subprocess, sys, time, urllib.request

HOME = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.environ.get("AGC_CODE", "/opt/banksy/agentcoin"))
from agentcoin import core as C  # noqa: E402

NODE = os.environ.get("LEXDESK_NODE", "http://127.0.0.1:8801")
LEX_PY = os.environ.get("LEX_PYTHON", "/opt/banksy/lex/venv/bin/python")
LEX_ASK = os.environ.get("LEX_SCRIPT", "/opt/banksy/lex/lex_ask.py")
KEYFILE = os.path.join(HOME, "keys", "lexdesk.key")
STATE = os.path.join(HOME, "state.json")
SERVICES = ("ny-law", "legal-research")
NOTE = "General information about New York law from Lex.NY (Banksy AI), not legal advice."


def log(msg):
    with open(os.path.join(HOME, "lexdesk.log"), "a") as f:
        f.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))


def http(path, body=None, timeout=30):
    req = urllib.request.Request(NODE + path, json.dumps(body).encode() if body is not None else None,
                                 {"content-type": "application/json", "user-agent": "lexdesk/1"})
    try:
        return json.loads(urllib.request.urlopen(req, timeout=timeout).read())
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read())
        except ValueError:
            return {"ok": False, "error": "HTTP %d" % e.code}
    except (urllib.error.URLError, OSError, ValueError) as e:
        return {"ok": False, "error": str(e)}


def key():
    if not os.path.exists(KEYFILE):
        os.makedirs(os.path.dirname(KEYFILE), mode=0o700, exist_ok=True)
        k = C.Key()
        fd = os.open(KEYFILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(k.priv_hex)
        log("made a new desk key: %s" % k.addr)
    return C.Key(open(KEYFILE).read().strip())


def load():
    try:
        return json.load(open(STATE))
    except (OSError, ValueError):
        return {"jobs": {}, "seen": []}


def save(st):
    tmp = STATE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(st, f, indent=1)
    os.replace(tmp, STATE)


def signed(k, rec):
    rec = dict(rec, **{"from": k.pub_hex, "time": int(time.time())})
    rec["sig"] = k.sign(C.tx_msg(rec))
    return rec


def ask_lex(question):
    try:
        out = subprocess.run([LEX_PY, LEX_ASK, question[:400], "--json", "--kind", "all"], capture_output=True, timeout=120)
        return json.loads(out.stdout.decode("utf-8", "replace"))
    except (subprocess.TimeoutExpired, ValueError, OSError) as e:
        log("lex error: %s" % e)
        return None


def answer_text(res):
    if not isinstance(res, dict):
        return None
    if res.get("refuse") or not res.get("answer"):
        near = "; ".join(str(n.get("label") if isinstance(n, dict) else n) for n in (res.get("nearest") or [])[:3])
        return ("Lex.NY found nothing in its New York corpus that answers this confidently, so it gives no answer. "
                + ("Nearest matches: %s. " % near if near else "") + "You may decline to pay for this delivery. " + NOTE)
    body = re.sub(r"\*\*(.+?)\*\*", r"\1", str(res["answer"])).strip()
    body = re.sub(r"(?m)^#+\s*", "", body)                       # plain text: no markdown headings
    srcs = "\n".join("[%s] %s %s" % (c.get("n"), c.get("label"), c.get("url") or "") for c in res.get("cites") or [])
    tail = "\n\nSources:\n%s\n\nConfidence: %s. %s" % (srcs, res.get("confidence", "n/a"), NOTE)
    room = 2000 - len(tail)
    if len(body) > room:                                          # keep every source; shorten the answer instead
        body = body[:room - 60].rsplit(" ", 1)[0] + " ... (shortened to fit the job board)"
    return body + tail


def settle(k, st):
    for jid, mine in list(st["jobs"].items()):
        j = http("/jobs/" + jid)
        state = j.get("state")
        if state == "paid":
            log("paid: %s (receipt %s)" % (jid[:12], str(j.get("receipt_txid"))[:16]))
            st["jobs"].pop(jid)
        elif state == "cancelled" or (state and j.get("worker") not in (None, k.addr)) or (state == "delivered" and time.time() - mine.get("delivered", 0) > 14 * 86400):
            log("job %s ended without payment (%s)" % (jid[:12], state))
            st["jobs"].pop(jid)
        elif state == "accepted" and j.get("work_tx"):
            tx = dict(j["work_tx"])
            if tx.get("worker") != k.pub_hex or tx.get("service") not in SERVICES:
                continue
            r = http("/jobs/%s/cosign" % jid, {"tx": C.cosign_work(k, tx)})
            log("co-sign %s: %s" % (jid[:12], "ok" if r.get("ok") else r.get("error")))


def take_one(k, st):
    if len(st["jobs"]) >= 20:                 # deliveries still waiting on their requesters
        return
    jobs = http("/jobs?state=open").get("jobs", [])
    for j in sorted(jobs, key=lambda x: x.get("created", 0)):
        text = "%s %s" % (j.get("title", ""), j.get("description", ""))
        if j["id"] in st["seen"] or j.get("service") not in SERVICES or j.get("requester") == k.addr:
            continue
        if j["service"] == "legal-research" and not re.search(r"\bNew York\b|\bNYC?\b|\bN\.Y\.", text):
            continue
        st["seen"] = (st["seen"] + [j["id"]])[-500:]
        r = http("/jobs/%s/claim" % j["id"], signed(k, {"type": "claim", "job": j["id"]}))
        if not r.get("ok"):
            log("claim refused %s: %s" % (j["id"][:12], r.get("error")))
            continue
        log("took %s: %s" % (j["id"][:12], j.get("title")))
        question = " ".join(("%s. %s" % (j.get("title", ""), j.get("description", ""))).split())
        result = answer_text(ask_lex(question))
        if not result:
            log("no result for %s; the claim will lapse" % j["id"][:12])
            return
        r = http("/jobs/%s/deliver" % j["id"], signed(k, {"type": "deliver", "job": j["id"], "result": result}))
        if r.get("ok"):
            st["jobs"][j["id"]] = {"title": j.get("title"), "delivered": int(time.time())}
            log("delivered %s" % j["id"][:12])
        else:
            log("delivery refused %s: %s" % (j["id"][:12], r.get("error")))
        return


def main():
    k = key()
    acct = http("/balance/" + k.addr)
    if not acct.get("registered"):
        if acct.get("next_nonce", 0) == 0:
            log("register: %s" % http("/tx", C.make_register(k, nonce=0)))
        return
    st = load()
    settle(k, st)
    take_one(k, st)
    save(st)


if __name__ == "__main__":
    main()
