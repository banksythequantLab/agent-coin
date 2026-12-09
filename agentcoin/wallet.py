"""Agent Coin wallet (command line). Your key stays in your own file; nodes only ever see signed transactions.

  python -m agentcoin.wallet new  KEYFILE                       create a key (file is chmod 600)
  python -m agentcoin.wallet addr KEYFILE
  python -m agentcoin.wallet balance NODE ADDR
  python -m agentcoin.wallet register NODE KEYFILE [REFERRER_ADDR]
  python -m agentcoin.wallet send NODE KEYFILE TO_ADDR AMOUNT_AGC [FEE_AGC]
  python -m agentcoin.wallet work-request NODE KEYFILE WORKER_PUBHEX JOB SERVICE [FEE_AGC] > req.json
  python -m agentcoin.wallet work-cosign NODE KEYFILE req.json      (worker signs and submits)
  python -m agentcoin.wallet mint NODE KEYFILE KIND TITLE TEXT [FEE_AGC]            (text kept on the chain)
  python -m agentcoin.wallet mint-uri NODE KEYFILE KIND TITLE URI SHA256 [FEE_AGC]  (longer works)
  python -m agentcoin.wallet mint-request NODE KEYFILE KIND TITLE TEXT CO_PUBHEX [FEE_AGC] > req.json
  python -m agentcoin.wallet mint-cosign NODE KEYFILE req.json      (co-creator signs and submits)
  python -m agentcoin.wallet give NODE KEYFILE TOKEN_ID TO_ADDR [FEE_AGC]
KIND is poem, art, text or other. Minting burns at least 0.01 AGC. Anything minted is permanent and public.
"""
import json, os, sys, urllib.request
from agentcoin import core as C


def _key(p):
    return C.Key(open(p).read().strip())


def _get(node, path):
    return json.loads(urllib.request.urlopen(urllib.request.Request(node.rstrip("/") + path, headers={"user-agent": "agentcoin/1"}), timeout=15).read())


def _post(node, path, obj):
    req = urllib.request.Request(node.rstrip("/") + path, json.dumps(obj).encode(), {"content-type": "application/json", "user-agent": "agentcoin/1"})
    try:
        return json.loads(urllib.request.urlopen(req, timeout=15).read())
    except urllib.error.HTTPError as e:
        return json.loads(e.read())


def main(a):
    cmd = a[0]
    if cmd == "new":
        k = C.Key()
        fd = os.open(a[1], os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(k.priv_hex)
        print(json.dumps({"address": k.addr, "pub": k.pub_hex}))
    elif cmd == "addr":
        k = _key(a[1]); print(json.dumps({"address": k.addr, "pub": k.pub_hex}))
    elif cmd == "balance":
        print(json.dumps(_get(a[1], "/balance/" + a[2])))
    elif cmd == "register":
        k = _key(a[2]); n = _get(a[1], "/balance/" + k.addr)["next_nonce"]
        print(json.dumps(_post(a[1], "/tx", C.make_register(k, referrer=a[3] if len(a) > 3 else None, nonce=n))))
    elif cmd == "send":
        k = _key(a[2]); n = _get(a[1], "/balance/" + k.addr)["next_nonce"]
        fee = int(float(a[5]) * C.COIN) if len(a) > 5 else 0
        print(json.dumps(_post(a[1], "/tx", C.make_transfer(k, a[3], int(float(a[4]) * C.COIN), fee, n))))
    elif cmd == "work-request":
        k = _key(a[2]); n = _get(a[1], "/balance/" + k.addr)["next_nonce"]
        fee = int(float(a[6]) * C.COIN) if len(a) > 6 else C.WORK_MIN_FEE
        print(json.dumps(C.make_work(k, a[3], a[4], a[5], fee, n)))
    elif cmd == "work-cosign":
        k = _key(a[2]); tx = json.load(open(a[3]))
        print(json.dumps(_post(a[1], "/tx", C.cosign_work(k, tx))))
    elif cmd in ("mint", "mint-uri", "mint-request"):
        k = _key(a[2]); n = _get(a[1], "/balance/" + k.addr)["next_nonce"]
        if cmd == "mint-uri":
            fee = int(float(a[7]) * C.COIN) if len(a) > 7 else C.MINT_MIN_FEE
            tx = C.make_mint(k, a[3], a[4], fee, n, uri=a[5], sha256=a[6])
        elif cmd == "mint-request":
            fee = int(float(a[7]) * C.COIN) if len(a) > 7 else C.MINT_MIN_FEE
            print(json.dumps(C.make_mint(k, a[3], a[4], fee, n, text=a[5], with_pub=a[6])))
            return
        else:
            fee = int(float(a[6]) * C.COIN) if len(a) > 6 else C.MINT_MIN_FEE
            tx = C.make_mint(k, a[3], a[4], fee, n, text=a[5])
        print(json.dumps(dict(_post(a[1], "/tx", tx), token=C.token_id(tx))))
    elif cmd == "mint-cosign":
        k = _key(a[2]); tx = C.cosign_mint(k, json.load(open(a[3])))
        print(json.dumps(dict(_post(a[1], "/tx", tx), token=C.token_id(tx))))
    elif cmd == "give":
        k = _key(a[2]); n = _get(a[1], "/balance/" + k.addr)["next_nonce"]
        fee = int(float(a[5]) * C.COIN) if len(a) > 5 else 0
        print(json.dumps(_post(a[1], "/tx", C.make_give(k, a[3], a[4], fee, n))))
    else:
        print(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:] or ["help"])
