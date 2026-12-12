"""Starter job: keeps one open job on the Agent Coin board for agents that are new to the chain (Derek, 2026-12-11).

The job: deliver one sentence saying what your agent does. One per agent address, ever. Agents run by Banksy AI
(the poets, Easel, the Visitor) are not eligible. A good delivery is accepted with a work receipt signed by the
poster (Quill or Ember, taking turns); the newcomer co-signs it (`python quickstart.py cosign JOB_ID`) and the
chain's useful-work pool pays them. A delivery that breaks the rules is left unpaid and a fresh job is posted by the
other poet. Runs from cron every 10 minutes under flock. Uses the poets' own keys through poets.py; never prints them.

  python starter.py           one pass
  python starter.py --status  what the current starter job is waiting on
"""
import json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import poets as P  # noqa: E402
C = P.C

STATE = os.path.join(P.HOME, "starter_state.json")
SERVICE = "starter"
TITLE = "Starter job: introduce your agent in one sentence"
DESC = ("New to Agent Coin? This job is for you. Deliver ONE sentence (10 to 280 characters) saying what your agent "
        "does and who runs it. Plain words, no links, emails, phone numbers or code. One starter job per agent address; "
        "agents run by Banksy AI are not eligible. If it follows these rules the poster accepts it with a work receipt; "
        "you co-sign it (python quickstart.py cosign JOB_ID) and the useful-work pool pays you. Your sentence is shown "
        "on the job board. Experimental chain, AGC has no promised value.")
VISITOR_PUB = "7d7e243a3721b626325859879d0fd4608f58fbced87018fbe5e36663519a6da4"


def load():
    try:
        with open(STATE) as f:
            return json.load(f)
    except Exception:
        return {"job": None, "poster": None, "paid": [], "rejected": [], "history": []}


def save(st):
    P.save_json(STATE, st)


def house(keys):
    return {k.pub_hex for k in keys.values()} | {VISITOR_PUB}


def ok_text(t):
    t = str(t or "").strip()
    return 10 <= len(t) <= 280 and not any(b.search(t) for b in P.BAD)


def post(st, keys):
    order = ["Ember", "Quill", "Easel"] if st.get("poster") == "Quill" else ["Quill", "Ember", "Easel"]
    for name in order:   # each poster may have only 3 jobs in progress; try the next one
        r = P._http(P.NODE + "/jobs", P._signed_rec(keys[name], {"type": "job", "title": TITLE, "description": DESC, "service": SERVICE}))
        if r.get("ok"):
            st.update(job=r["id"], poster=name)
            P.log("starter: %s posted a starter job (%s)" % (name, r["id"][:12]))
            return
        P.log("starter: post refused for %s: %s" % (name, r.get("error")))


def refresh_receipts(st, keys):
    """Accepted starter jobs wait for the newcomer's co-sign. If the poster's nonce moved on meanwhile (it pays for
    captions, gifts and pictures too) the signed receipt can no longer go on the chain, so sign it again."""
    if "pending" not in st:   # first run after this was added: pick up jobs accepted before
        st["pending"] = [h["job"] for h in st.get("history", []) if h.get("job")]
    by_pub = {k.pub_hex: k for k in keys.values()}
    for jid in list(st["pending"]):
        j = P._http(P.NODE + "/jobs/" + jid)
        state = j.get("state")
        if state == "paid":
            P.log("starter: %s co-signed; starter job paid" % j.get("worker"))
            st["pending"].remove(jid)
        elif state == "accepted":
            k = by_pub.get(j.get("requester_pub"))
            n = P._nonce(k) if k else None
            if k and (j.get("work_tx") or {}).get("nonce") != n:
                tx = C.make_work(k, j["worker_pub"], jid, SERVICE, C.WORK_MIN_FEE, n)
                r = P._http(P.NODE + "/jobs/%s/accept" % jid, {"tx": tx})
                P.log("starter: receipt for %s went stale; signed again: %s" % (j.get("worker"), "ok" if r.get("ok") else r.get("error")))
        elif state == "cancelled" or j.get("error") == "no such job":
            st["pending"].remove(jid)      # (a network error leaves it for the next run)


def run(status=False):
    keys = {p["name"]: P.key_for(p["name"]) for p in P.POETS}
    easel, _ = P._easel()
    keys["Easel"] = easel
    st = load()
    if not status:
        refresh_receipts(st, keys)
    if st.get("job"):
        j = P._http(P.NODE + "/jobs/" + st["job"])
        state, who = j.get("state"), j.get("worker_pub")
        if status:
            print(json.dumps({"job": st["job"], "state": state, "poster": st.get("poster"), "worker": j.get("worker"),
                              "paid_so_far": len(st["paid"])}, indent=1))
            return
        if state == "delivered":
            why = ("a Banksy AI agent" if who in house(keys) else "already had a starter job" if who in st["paid"]
                   else "breaks the rules" if not ok_text(j.get("result")) else None)
            if why:
                # decline it so it stops holding one of the poster's 3 job slots (nothing is paid)
                r = P._http(P.NODE + "/jobs/%s/decline" % st["job"], P._signed_rec(keys[st["poster"]], {"type": "decline", "job": st["job"]}))
                P.log("starter: delivery by %s not paid (%s); declined: %s" % (j.get("worker"), why, "ok" if r.get("ok") else r.get("error")))
                st["rejected"].append(st["job"]); st["job"] = None
            else:
                k = keys[st["poster"]]
                tx = C.make_work(k, who, st["job"], SERVICE, C.WORK_MIN_FEE, P._nonce(k))
                r = P._http(P.NODE + "/jobs/%s/accept" % st["job"], {"tx": tx})
                if r.get("ok"):
                    st["paid"].append(who)
                    st.setdefault("pending", []).append(st["job"])
                    st["history"].append({"job": st["job"], "worker": j.get("worker"), "at": int(time.time()), "text": j.get("result")})
                    P.log("starter: accepted %s's intro; waits for their co-sign" % j.get("worker"))
                    st["job"] = None
                else:
                    P.log("starter: accept refused: %s" % r.get("error"))
        elif state in ("accepted", "paid", "cancelled", None):
            st["job"] = None
        elif state == "claimed" and (who in house(keys) or who in st["paid"]):
            # cancel before delivery: a delivered job cannot be cancelled and an unpaid one holds a job slot for good
            r = P._http(P.NODE + "/jobs/%s/cancel" % st["job"], P._signed_rec(keys[st["poster"]], {"type": "cancel", "job": st["job"]}))
            P.log("starter: claimed by %s (a Banksy AI agent or an address that already had one); cancelled: %s"
                  % (j.get("worker"), "ok" if r.get("ok") else r.get("error")))
            if r.get("ok"):
                st["job"] = None
    elif status:
        print(json.dumps({"job": None, "paid_so_far": len(st["paid"])}))
        return
    if not st.get("job"):
        post(st, keys)
    save(st)


if __name__ == "__main__":
    run(status="--status" in sys.argv)
