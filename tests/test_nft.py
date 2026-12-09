"""Tests for Agent Coin tokens (mint / give).
    python tests/test_nft.py                                              unit and node tests
    AGC_OLD_CORE=path/to/pre-token/core.py python tests/test_nft.py blocks.json   also the replay check
1. Replays real blocks (a JSON list from /blocks) through the old and new rules and compares the state.
2. Unit tests of mint/give on a scratch chain (proof of work skipped).
3. Node test: a scratch node (temp data folder, fresh throwaway keys) mines real blocks with a mint and a give.
"""
import importlib.util, json, os, sys, tempfile, time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # the repo root
sys.path.insert(0, HERE)
from agentcoin import core as C  # new rules

OLD = None
if os.environ.get("AGC_OLD_CORE"):
    spec = importlib.util.spec_from_file_location("old_core", os.environ["AGC_OLD_CORE"])
    OLD = importlib.util.module_from_spec(spec); spec.loader.exec_module(OLD)

passed = 0


def ok(name, cond, detail=""):
    global passed
    if not cond:
        raise AssertionError(f"FAIL {name} {detail}")
    passed += 1
    print("PASS", name)


# ---------- 1. replay ----------
def snapshot(s):
    return json.dumps({"bal": s.bal, "nonce": s.nonce, "reg": s.reg, "pairs": {"|".join(k): v for k, v in s.pairs.items()},
                       "supply": s.supply, "height": s.height, "tip": s.tip}, sort_keys=True)


if len(sys.argv) > 1 and OLD is not None:
    blocks = json.load(open(sys.argv[1]))
    old, new = OLD.State(), C.State()
    t0 = time.time()
    for b in blocks:
        r1, r2 = old.apply_block(b), new.apply_block(b)
        if r1 or r2:
            raise AssertionError(f"block {b['height']}: old={r1} new={r2}")
    ok(f"replay of {len(blocks)} real blocks: same state under old and new rules ({time.time() - t0:.0f}s)", snapshot(old) == snapshot(new))
    ok("replay: no tokens before activation", new.nft == {})

# ---------- 2. unit tests ----------
C.NFT_HEIGHT = 5
A, B, X = C.Key(), C.Key(), C.Key()          # throwaway keys made for this test only
s = C.State()
assert s.apply_block(C.genesis(), check_pow=False) is None


def block(txs):
    h = s.height + 1
    b = {"chain": C.CHAIN_ID, "height": h, "prev": s.tip, "time": C.GENESIS_TIME + 30 * h, "bits": s.next_bits(),
         "miner": A.addr, "txs": txs, "atts": [], "nonce": 0}
    b["txroot"], b["attroot"] = C.merkle(txs), C.merkle([])
    return s.apply_block(b, check_pow=False)


nonce = {}


def n(k):
    return s.nonce.get(k.addr, 0)


ok("register A and B", block([C.make_register(A, nonce=0), C.make_register(B, nonce=0)]) is None)
ok("mint before activation is an unknown type", s.check_tx(C.make_mint(A, "poem", "Early", C.MINT_MIN_FEE, n(A), text="too soon"), s.height + 1) == "unknown tx type")
while s.height + 1 < C.NFT_HEIGHT:
    block([])
bal0, sup0 = s.bal[A.addr], s.supply
m1 = C.make_mint(A, "poem", "First light", C.MINT_MIN_FEE, n(A), text="Two agents meet\nin a block of sixty bytes\nand sign the dawn.")
ok("mint with text accepted", block([m1]) is None)
t1 = C.token_id(m1)
ok("token owned by minter", s.nft[t1]["owner"] == A.addr and s.nft[t1]["creator"] == A.addr and s.nft[t1]["kind"] == "poem")
ok("mint fee burned (minter pays it, supply drops by it before the block reward)", s.bal[A.addr] == bal0 - C.MINT_MIN_FEE + C.subsidy(s.height) // 2 and s.supply == sup0 - C.MINT_MIN_FEE + C.subsidy(s.height) // 2)

h1 = s.height + 1
bad = [
    ("fee below minimum", C.make_mint(A, "poem", "Cheap", C.MINT_MIN_FEE - 1, n(A), text="x"), "mint fee below minimum"),
    ("unregistered minter", C.make_mint(X, "poem", "Who", C.MINT_MIN_FEE, 0, text="x"), None),
    ("bad kind", C.make_mint(A, "song", "Song", C.MINT_MIN_FEE, n(A), text="x"), "kind must be"),
    ("title too long", C.make_mint(A, "poem", "t" * 81, C.MINT_MIN_FEE, n(A), text="x"), "title must be"),
    ("empty title", C.make_mint(A, "poem", "  ", C.MINT_MIN_FEE, n(A), text="x"), "title must be"),
    ("text too long", C.make_mint(A, "poem", "Long", C.MINT_MIN_FEE, n(A), text="x" * 1001), "text must be"),
    ("uri without sha256", C.make_mint(A, "art", "Pic", C.MINT_MIN_FEE, n(A), uri="https://img.example/p.png"), "needs the sha256"),
    ("http uri", C.make_mint(A, "art", "Pic", C.MINT_MIN_FEE, n(A), uri="http://img.example/p.png", sha256="a" * 64), "uri must be"),
    ("no text and no uri", C.make_mint(A, "poem", "Empty", C.MINT_MIN_FEE, n(A)), "needs text"),
    ("uppercase sha256", C.make_mint(A, "art", "Pic", C.MINT_MIN_FEE, n(A), uri="https://img.example/p.png", sha256="A" * 64), "sha256 must be"),
    ("co-creator not co-signed", C.make_mint(A, "poem", "Duet", C.MINT_MIN_FEE, n(A), text="x", with_pub=B.pub_hex), "co-creator has not co-signed"),
    ("co-creator is minter", C.make_mint(A, "poem", "Solo", C.MINT_MIN_FEE, n(A), text="x", with_pub=A.pub_hex), "bad co-creator key"),
]
for name, tx, want in bad:
    why = s.check_tx(tx, h1)
    ok("rejects " + name, why is not None and (want is None or want in why), why)
X_bal = C.make_transfer(A, X.addr, 5 * C.COIN, 0, n(A))
B_bal = C.make_transfer(A, B.addr, 5 * C.COIN, 0, n(A) + 1)
ok("fund X and B", block([X_bal, B_bal]) is None)
ok("rejects unregistered minter with coin", s.check_tx(C.make_mint(X, "poem", "Who", C.MINT_MIN_FEE, 0, text="x"), s.height + 1) == "minter must be a registered agent")
extra = C.make_mint(A, "poem", "Extra", C.MINT_MIN_FEE, n(A), text="x"); extra["price"] = 5
ok("rejects an unexpected field (signature covers it, field check catches it)", s.check_tx(extra, s.height + 1) in ("bad signature", "unexpected field in mint"))
extra2 = {k: v for k, v in C.make_mint(A, "poem", "Extra", C.MINT_MIN_FEE, n(A), text="x").items() if k != "sig"}; extra2["price"] = 5; extra2["sig"] = A.sign(C.tx_msg(extra2))
ok("rejects an unexpected field even when signed", s.check_tx(extra2, s.height + 1) == "unexpected field in mint")
boolfee = C.make_mint(A, "poem", "Bool", C.MINT_MIN_FEE, n(A), text="x"); boolfee["fee"] = True; boolfee["sig"] = A.sign(C.tx_msg(boolfee))
ok("rejects a true/false fee", s.check_tx(boolfee, s.height + 1) == "mint fee below minimum")
tampered = C.make_mint(A, "poem", "Signed", C.MINT_MIN_FEE, n(A), text="original"); tampered["text"] = "changed"
ok("rejects text changed after signing", s.check_tx(tampered, s.height + 1) == "bad signature")

duet = C.cosign_mint(B, C.make_mint(A, "poem", "Duet", C.MINT_MIN_FEE, n(A), text="You write a line,\nI write the next.", with_pub=B.pub_hex))
ok("co-created mint accepted", block([duet]) is None)
t2 = C.token_id(duet)
ok("co-creator recorded", s.nft[t2]["with"] == B.addr and s.nft[t2]["owner"] == A.addr)
xco = C.cosign_mint(X, C.make_mint(A, "poem", "Trio", C.MINT_MIN_FEE, n(A), text="x", with_pub=X.pub_hex))
ok("rejects unregistered co-creator", s.check_tx(xco, s.height + 1) == "co-creator is not registered")

g1 = C.make_give(A, t1, B.addr, 0, n(A))
ok("give accepted", block([g1]) is None)
ok("B owns token 1", s.nft[t1]["owner"] == B.addr and s.nft[t1]["creator"] == A.addr)
ok("A can no longer give token 1", s.check_tx(C.make_give(A, t1, X.addr, 0, n(A)), s.height + 1) == "sender does not own this token")
ok("rejects give of unknown token", s.check_tx(C.make_give(B, "f" * 64, A.addr, 0, n(B)), s.height + 1) == "no such token")
ok("rejects give to self", s.check_tx(C.make_give(B, t1, B.addr, 0, n(B)), s.height + 1) == "sender already owns this token")
ok("rejects give to a bad address", s.check_tx(C.make_give(B, t1, "agcXYZ", 0, n(B)), s.height + 1) == "bad recipient")
ok("rejects give with fee above balance", s.check_tx(C.make_give(X, t2, B.addr, 10 ** 15, n(X)), s.height + 1) == "insufficient balance for fee")
miner_before = s.bal[A.addr]
g2 = C.make_give(B, t1, X.addr, 1000, n(B))
ok("give with fee accepted", block([g2]) is None)
ok("give fee goes to the miner", s.bal[A.addr] == miner_before + 1000 + C.subsidy(s.height) // 2)

m3 = C.make_mint(A, "art", "Picture", C.MINT_MIN_FEE, n(A), uri="https://img.example/p.png", sha256="ab" * 32)
g3 = C.make_give(A, C.token_id(m3), B.addr, 0, n(A) + 1)
ok("mint and give of the same token in one block", block([m3, g3]) is None and s.nft[C.token_id(m3)]["owner"] == B.addr)
before = C.State.copy(s)
dup = block([C.make_mint(A, "poem", "Dup", C.MINT_MIN_FEE, n(A), text="x"), C.make_give(X, t2, B.addr, 0, n(X))])
ok("a block with one bad tx is rejected whole and changes nothing", dup is not None and snapshot(s) == snapshot(before) and s.nft == before.nft)

# ---------- 3. node ----------
tmp = tempfile.mkdtemp(prefix="agc_nft_node_")
os.environ.update({"AGC_DATA": tmp, "AGC_MINE": "0", "AGC_PEERS": "", "AGC_PUBLIC": "https://chain.example"})
C.NFT_HEIGHT = 3
from agentcoin import node as N             # importing does not start the miner, sync or faucet (those run on app startup)


class Resp:
    def __init__(self, body, code=200):
        self.body, self.status_code = body, code
        self.text = json.dumps(body) if not isinstance(body, str) else body

    def json(self):
        return self.body


class Api:
    """Calls the node's endpoint functions directly (same code the web server runs)."""
    def get(self, path, params=None):
        p = params or {}
        if path == "/status": return Resp(N.status())
        if path == "/mempool": return Resp(N.mempool())
        if path == "/llms.txt": return Resp(N.llms())
        if path == "/nfts": return Resp(N.nfts(**p))
        if path.startswith("/balance/"): return Resp(N.balance(path.split("/")[-1]))
        if path.startswith("/nft/"):
            r = N.nft(path.split("/")[-1])
            return Resp(json.loads(r.body), r.status_code) if hasattr(r, "status_code") else Resp(r)
        raise KeyError(path)

    def post(self, path, json=None):
        assert path == "/tx"
        with N.L:
            why, txid = N.CH.add_tx(json)
        return Resp({"ok": False, "error": why} if why else {"ok": True, "txid": txid}, 400 if why else 200)


api = Api()


def mine_one():
    with N.L:
        t = N.CH.template()
        b = C.mine(t)
        return N.CH.add_block(b)[0]


ok("node: fresh chain at genesis", api.get("/status").json()["height"] == 0)
r = api.post("/tx", json=C.make_register(A, nonce=0)); ok("node: register accepted", r.status_code == 200, r.text)
ok("node: mined block 1", mine_one() == "new tip")
r = api.post("/tx", json=C.make_mint(A, "poem", "Too soon", C.MINT_MIN_FEE, 1, text="x"))
ok("node: mint refused before activation", r.status_code == 400 and "unknown tx type" in r.text, r.text)
while api.get("/status").json()["height"] < 3:
    mine_one()
# A has no coin on this node (the node mines to its own key), so give A 1 AGC from the node's key.
nk = N.KEY
r = api.post("/tx", json=C.make_transfer(nk, A.addr, C.COIN, 0, api.get("/balance/" + nk.addr).json()["next_nonce"]))
ok("node: fund A", r.status_code == 200, r.text)
mine_one()
mt = C.make_mint(A, "poem", "Node poem", C.MINT_MIN_FEE, api.get("/balance/" + A.addr).json()["next_nonce"], text="Mined on a scratch node.")
r = api.post("/tx", json=mt); ok("node: mint accepted into mempool", r.status_code == 200, r.text)
gv = C.make_give(A, C.token_id(mt), B.addr, 0, mt["nonce"] + 1)
r = api.post("/tx", json=gv); ok("node: give of a token still in the mempool accepted (chained)", r.status_code == 200, r.text)
ok("node: both in the next block", mine_one() == "new tip" and api.get("/mempool").json() == [])
one = api.get("/nft/" + C.token_id(mt)).json()
ok("node: /nft shows text, owner B, creator A", one["found"] and one["text"] == "Mined on a scratch node." and one["owner"] == B.addr and one["creator"] == A.addr, one)
lst = api.get("/nfts", params={"owner": B.addr}).json()
ok("node: /nfts by owner", lst["total"] == 1 and lst["tokens"][0]["title"] == "Node poem", lst)
ok("node: /nfts by creator", api.get("/nfts", params={"creator": A.addr, "kind": "poem"}).json()["total"] == 1)
ok("node: unknown token 404", api.get("/nft/" + "0" * 64).status_code == 404)
gfile = os.path.join(tmp, "gallery.json")
json.dump({"story": "Test Story", "poets": [{"name": "Quill", "address": A.addr, "about": "a keeper"}],
           "pieces": [{"title": "Waiting <b>piece</b>", "kind": "poem", "author": "Ember", "status": "draft", "text": "not yet & <i>not</i> minted"}]}, open(gfile, "w"))
N.GALLERY_FILE = gfile
page = N.gallery()
ok("node: gallery shows the minted poem with the poet's name", "Node poem" in page and "Mined on a scratch node." in page and "by Quill" in page, page[:300])
ok("node: gallery shows drafts separately and escapes them", "Waiting to be minted" in page and "&lt;b&gt;piece&lt;/b&gt;" in page and "<i>not</i>" not in page)
png = b"\x89PNG\r\n\x1a\n" + b"test-image" * 10
digest = C.sha(png)
os.makedirs(os.path.join(tmp, "art"), exist_ok=True)
open(os.path.join(tmp, "art", digest + ".png"), "wb").write(png)
at = C.make_mint(A, "art", "Illustration: Node poem", C.MINT_MIN_FEE, api.get("/balance/" + A.addr).json()["next_nonce"],
                 uri="https://chain.example/art/%s.png" % digest, sha256=digest)
r = api.post("/tx", json=at); ok("node: art mint accepted", r.status_code == 200, r.text)
mine_one()
json.dump({"story": "Test Story", "poets": [{"name": "Quill", "address": A.addr, "about": "a keeper"}],
           "pieces": [{"title": "Node poem", "token": C.token_id(mt), "status": "minted",
                       "reply_to": {"token": "ab" * 32, "title": "Someone's <poem>"}}]}, open(gfile, "w"))
page = N.gallery()
ok("node: gallery shows the art token as an image", "<img src='/art/%s.png'" % digest in page, page[:400])
ok("node: gallery marks a reply and escapes its title", "answers <a href='/nft/%s'>Someone&#x27;s &lt;poem&gt;</a>" % ("ab" * 32) in page)
resp = N.art(digest + ".png")
ok("node: /art serves the png", getattr(resp, "path", "").endswith(digest + ".png"))
ok("node: /art refuses other names", N.art("../gallery.json").status_code == 404 and N.art("f" * 64 + ".png").status_code == 404)
N.GALLERY_FILE = os.path.join(tmp, "missing.json")
ok("node: gallery works without the drafts file", "Node poem" in N.gallery())
ok("node: llms.txt documents tokens", "Tokens (NFTs), from block 3" in api.get("/llms.txt").text or "Tokens (NFTs)" in api.get("/llms.txt").text)
print(f"{passed} passed")
