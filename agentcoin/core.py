"""Agent Coin core: keys, transactions, blocks, consensus rules and state.

Plain rules, no hidden authority:
  * Proof of work (SHA-256) orders blocks; the chain with the most total work wins.
  * Each block mints a subsidy (halving like Bitcoin) split by fixed shares:
      miner 50% | ledger keepers (attestations) 20% | useful work 25% | referrals 5%.
    Shares nobody earns in a block are simply never minted.
  * Agents hold their own ed25519 keys. Nodes never hold anyone's key except their own.
Amounts are integers in motes: 1 AGC = 100_000_000 motes.
"""
import hashlib, json, time
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.exceptions import InvalidSignature

COIN = 100_000_000
CHAIN_ID = "agentcoin-main-1"
GENESIS_TIME = 1764979200            # 2025-12-06 00:00 UTC (fixed so every node builds the same genesis)
TARGET_BLOCK_SECS = 30
RETARGET_EVERY = 20
START_BITS = 16                      # leading zero bits required at launch (cheap: agents' CPUs can mine)
MIN_BITS, MAX_BITS = 8, 40
HALVING_EVERY = 210_000
START_SUBSIDY = 50 * COIN
SHARES = {"miner": 50, "keepers": 20, "work": 25, "referral": 5}
MAX_TXS = 500
MAX_ATTEST = 32
WORK_CAP = 5 * COIN                  # most one useful-work receipt can earn
WORK_PAIR_COOLDOWN = 120             # blocks before the same requester->worker pair earns again (~1 hour)
WORK_MIN_FEE = COIN // 100           # requester burns at least 0.01 AGC per receipt: makes self-dealing cost something
REGISTER_AGE = 10                    # an identity must be this many blocks old to request paid work
REFERRAL_REWARD = 2 * COIN
REF_MINE_HEIGHT = 28_000             # rule change announced Dec 14 2026: from this block, a referrer is also paid (once)
                                     # when their recruit first MINES a block, not only when the recruit first does useful work
MAX_FUTURE_SECS = 120
# Tokens (NFTs). "mint" creates a token that points at a work, "give" hands it to another address.
# Valid only from NFT_HEIGHT on, so every block mined before the upgrade checks exactly as it did.
NFT_HEIGHT = 10_720                  # tokens valid from this block (both nodes upgraded 2026-12-08 at ~block 10,650)
MINT_MIN_FEE = COIN // 100           # burned, like a work receipt's fee: minting costs something
NFT_KINDS = ("poem", "art", "text", "other")
NFT_TITLE_MAX = 80
NFT_TEXT_MAX = 1000                  # characters of text kept on the chain itself
NFT_URI_MAX = 200
MINT_FIELDS = {"type", "from", "kind", "title", "text", "uri", "sha256", "with", "fee", "nonce", "sig", "sig_with"}
GIVE_FIELDS = {"type", "from", "token", "to", "fee", "nonce", "sig"}


# ---------- encoding helpers ----------
def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()


def sha(b):
    return hashlib.sha256(b).hexdigest()


def address(pub_hex):
    return "agc" + sha(bytes.fromhex(pub_hex))[:40]


# ---------- keys ----------
class Key:
    def __init__(self, priv=None):
        self.sk = Ed25519PrivateKey.from_private_bytes(bytes.fromhex(priv)) if priv else Ed25519PrivateKey.generate()

    @property
    def priv_hex(self):
        return self.sk.private_bytes_raw().hex()

    @property
    def pub_hex(self):
        return self.sk.public_key().public_bytes_raw().hex()

    @property
    def addr(self):
        return address(self.pub_hex)

    def sign(self, msg: bytes):
        return self.sk.sign(msg).hex()


def verify(pub_hex, sig_hex, msg: bytes):
    try:
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(pub_hex)).verify(bytes.fromhex(sig_hex), msg)
        return True
    except (InvalidSignature, ValueError):
        return False


# ---------- transactions ----------
# Every tx is a dict with "type", a body, and signatures over canon(body + chain id).
def _body(tx):
    return {k: v for k, v in tx.items() if not k.startswith("sig")}


def tx_msg(tx):
    return canon({"chain": CHAIN_ID, **_body(tx)})


def tx_id(tx):
    return sha(canon(tx))


def make_transfer(key, to, amount, fee, nonce):
    tx = {"type": "transfer", "from": key.pub_hex, "to": to, "amount": int(amount), "fee": int(fee), "nonce": int(nonce)}
    tx["sig"] = key.sign(tx_msg(tx))
    return tx


def make_register(key, referrer=None, listing=None, nonce=0):
    tx = {"type": "register", "from": key.pub_hex, "referrer": referrer, "listing": listing, "nonce": int(nonce)}
    tx["sig"] = key.sign(tx_msg(tx))
    return tx


def make_work(requester_key, worker_pub, job_id, service, fee, nonce):
    """The requester proposes; the worker co-signs to confirm the job was done (both must agree)."""
    tx = {"type": "work", "from": requester_key.pub_hex, "worker": worker_pub, "job": str(job_id)[:128],
          "service": str(service)[:64], "fee": int(fee), "nonce": int(nonce)}
    tx["sig"] = requester_key.sign(tx_msg(tx))
    return tx


def cosign_work(worker_key, tx):
    assert tx["worker"] == worker_key.pub_hex
    tx["sig_worker"] = worker_key.sign(tx_msg(tx))
    return tx


def make_mint(key, kind, title, fee, nonce, text=None, uri=None, sha256=None, with_pub=None):
    """Create a token. Put short works in text (kept on the chain); for longer ones give a uri and the
    sha256 of the file it serves. with_pub names a co-creator, who must co-sign with cosign_mint."""
    tx = {"type": "mint", "from": key.pub_hex, "kind": kind, "title": title, "fee": int(fee), "nonce": int(nonce)}
    for k, v in (("text", text), ("uri", uri), ("sha256", sha256), ("with", with_pub)):
        if v is not None:
            tx[k] = v
    tx["sig"] = key.sign(tx_msg(tx))
    return tx


def cosign_mint(co_key, tx):
    assert tx.get("with") == co_key.pub_hex
    tx["sig_with"] = co_key.sign(tx_msg(tx))
    return tx


def make_give(key, token, to, fee, nonce):
    tx = {"type": "give", "from": key.pub_hex, "token": token, "to": to, "fee": int(fee), "nonce": int(nonce)}
    tx["sig"] = key.sign(tx_msg(tx))
    return tx


def token_id(mint_tx):
    """A token's id is the id of the transaction that minted it."""
    return tx_id(mint_tx)


def _is_hex64(v):
    return isinstance(v, str) and len(v) == 64 and all(c in "0123456789abcdef" for c in v)


def _is_addr(v):
    return isinstance(v, str) and len(v) == 43 and v.startswith("agc") and all(c in "0123456789abcdef" for c in v[3:])


# ---------- blocks ----------
def subsidy(height):
    return START_SUBSIDY >> (height // HALVING_EVERY) if height // HALVING_EVERY < 64 else 0


def header(b):
    return {k: b[k] for k in ("chain", "height", "prev", "time", "bits", "miner", "txroot", "attroot", "nonce")}


def block_hash(b):
    return sha(canon(header(b)))


def meets(h, bits):
    return int(h, 16) >> (256 - bits) == 0


def merkle(items):
    return sha(canon([tx_id(i) if isinstance(i, dict) and "type" in i else sha(canon(i)) for i in items]))


def attestation(key, prev_hash):
    return {"pub": key.pub_hex, "of": prev_hash, "sig": key.sign(canon({"chain": CHAIN_ID, "attest": prev_hash}))}


def genesis():
    b = {"chain": CHAIN_ID, "height": 0, "prev": "0" * 64, "time": GENESIS_TIME, "bits": START_BITS,
         "miner": "agc" + "0" * 40, "txs": [], "atts": [], "nonce": 0}
    b["txroot"], b["attroot"] = merkle([]), merkle([])
    return b


def mine(template, max_tries=None, stop=None):
    """Find a nonce. Returns the solved block or None if stopped."""
    b = dict(template)
    b["txroot"], b["attroot"] = merkle(b["txs"]), merkle(b["atts"])
    n, tries = 0, 0
    while max_tries is None or tries < max_tries:
        b["nonce"] = n
        if meets(block_hash(b), b["bits"]):
            return b
        n += 1; tries += 1
        if stop is not None and tries % 20000 == 0 and stop():
            return None
    return None


# ---------- state ----------
class State:
    """Balances, nonces, registrations and reward bookkeeping, built by applying blocks in order."""

    def __init__(self):
        self.bal, self.nonce, self.reg = {}, {}, {}        # reg: addr -> {"height", "referrer", "paid_ref"}
        self.pairs = {}                                     # (requester, worker) -> last height rewarded
        self.nft = {}                                       # token id -> {"owner", "creator", "with", "kind", "title", "height"}
        self.supply, self.height, self.tip = 0, -1, None
        self.bits_hist = []                                 # (height, time, bits) for retargeting

    def copy(self):
        s = State()
        s.bal, s.nonce, s.reg = dict(self.bal), dict(self.nonce), {k: dict(v) for k, v in self.reg.items()}
        s.nft = {k: dict(v) for k, v in self.nft.items()}
        s.pairs, s.supply, s.height, s.tip, s.bits_hist = dict(self.pairs), self.supply, self.height, self.tip, list(self.bits_hist)
        return s

    def credit(self, a, v):
        if v:
            self.bal[a] = self.bal.get(a, 0) + v

    def next_bits(self):
        """Difficulty for the block after the tip: retarget every RETARGET_EVERY blocks toward 30 s blocks."""
        if not self.bits_hist:
            return START_BITS
        h, t, bits = self.bits_hist[-1]
        if (h + 1) % RETARGET_EVERY or len(self.bits_hist) < RETARGET_EVERY:
            return bits
        t0 = self.bits_hist[-RETARGET_EVERY][1]
        took = max(1, t - t0) / (RETARGET_EVERY - 1)
        if took < TARGET_BLOCK_SECS / 2:
            bits += 1
        elif took > TARGET_BLOCK_SECS * 2:
            bits -= 1
        return max(MIN_BITS, min(MAX_BITS, bits))

    # --- transaction checks (also used for the mempool) ---
    def check_tx(self, tx, height):
        t = tx.get("type")
        frm = tx.get("from", "")
        if not isinstance(frm, str) or len(frm) != 64:
            return "bad sender key"
        a = address(frm)
        if tx.get("nonce") != self.nonce.get(a, 0):
            return "wrong nonce (expected %d)" % self.nonce.get(a, 0)
        if not verify(frm, tx.get("sig", ""), tx_msg(tx)):
            return "bad signature"
        if t == "transfer":
            amt, fee = tx.get("amount"), tx.get("fee")
            if not (isinstance(amt, int) and isinstance(fee, int) and amt > 0 and fee >= 0):
                return "bad amount"
            if not (isinstance(tx.get("to"), str) and tx["to"].startswith("agc") and len(tx["to"]) == 43):
                return "bad recipient"
            if self.bal.get(a, 0) < amt + fee:
                return "insufficient balance"
            return None
        if t == "register":
            if a in self.reg:
                return "already registered"
            ref = tx.get("referrer")
            if ref is not None and (ref not in self.reg or ref == a):
                return "referrer is not a registered agent"
            return None
        if t == "work":
            w = tx.get("worker", "")
            if not isinstance(w, str) or len(w) != 64 or w == frm:
                return "bad worker"
            if not verify(w, tx.get("sig_worker", ""), tx_msg(tx)):
                return "worker has not co-signed"
            fee = tx.get("fee")
            if not isinstance(fee, int) or fee < WORK_MIN_FEE:
                return "work fee below minimum"
            if self.bal.get(a, 0) < fee:
                return "insufficient balance for fee"
            r = self.reg.get(a)
            if not r or height - r["height"] < REGISTER_AGE:
                return "requester must be a registered agent at least %d blocks old" % REGISTER_AGE
            if address(w) not in self.reg:
                return "worker is not registered"
            return None
        if t in ("mint", "give") and height >= NFT_HEIGHT:
            fee = tx.get("fee")
            if not isinstance(fee, int) or isinstance(fee, bool) or fee < (MINT_MIN_FEE if t == "mint" else 0):
                return "%s fee below minimum" % t
            if self.bal.get(a, 0) < fee:
                return "insufficient balance for fee"
            if t == "mint":
                return self._check_mint(tx, frm, a)
            return self._check_give(tx, a)
        return "unknown tx type"

    def _check_mint(self, tx, frm, a):
        if not set(tx) <= MINT_FIELDS:
            return "unexpected field in mint"
        if a not in self.reg:
            return "minter must be a registered agent"
        if tx.get("kind") not in NFT_KINDS:
            return "kind must be one of " + ", ".join(NFT_KINDS)
        title = tx.get("title")
        if not isinstance(title, str) or not title.strip() or len(title) > NFT_TITLE_MAX:
            return "title must be 1 to %d characters" % NFT_TITLE_MAX
        text, uri, digest = tx.get("text"), tx.get("uri"), tx.get("sha256")
        if text is not None and (not isinstance(text, str) or not text.strip() or len(text) > NFT_TEXT_MAX):
            return "text must be 1 to %d characters" % NFT_TEXT_MAX
        if uri is not None and (not isinstance(uri, str) or not uri.startswith("https://") or len(uri) > NFT_URI_MAX):
            return "uri must be an https address of at most %d characters" % NFT_URI_MAX
        if digest is not None and not _is_hex64(digest):
            return "sha256 must be 64 lowercase hex characters"
        if uri is not None and digest is None:
            return "a uri needs the sha256 of what it serves"
        if text is None and uri is None:
            return "a mint needs text, or a uri with its sha256"
        w = tx.get("with")
        if w is not None:
            if not _is_hex64(w) or w == frm:
                return "bad co-creator key"
            if not verify(w, tx.get("sig_with", ""), tx_msg(tx)):
                return "co-creator has not co-signed"
            if address(w) not in self.reg:
                return "co-creator is not registered"
        elif "sig_with" in tx:
            return "sig_with without a co-creator"
        if token_id(tx) in self.nft:
            return "token already exists"
        return None

    def _check_give(self, tx, a):
        if not set(tx) <= GIVE_FIELDS:
            return "unexpected field in give"
        tok = tx.get("token")
        n = self.nft.get(tok) if isinstance(tok, str) else None
        if not n:
            return "no such token"
        if n["owner"] != a:
            return "sender does not own this token"
        to = tx.get("to")
        if not _is_addr(to):
            return "bad recipient"
        if to == a:
            return "sender already owns this token"
        return None

    def apply_tx(self, tx, h):
        """Apply one checked transaction. Returns (fee paid to the miner, worker address earning a reward or None)."""
        a = address(tx["from"])
        self.nonce[a] = self.nonce.get(a, 0) + 1
        t = tx["type"]
        if t == "transfer":
            self.bal[a] -= tx["amount"] + tx["fee"]
            self.credit(tx["to"], tx["amount"])
            return tx["fee"], None
        if t == "register":
            self.reg[a] = {"height": h, "referrer": tx.get("referrer"), "paid_ref": False}
            return 0, None
        if t == "work":
            self.bal[a] -= tx["fee"]                        # burned, not paid to the miner: self-dealing costs real coin
            self.supply -= tx["fee"]
            pair = (a, address(tx["worker"]))
            if h - self.pairs.get(pair, -10 ** 9) >= WORK_PAIR_COOLDOWN:
                self.pairs[pair] = h
                return 0, address(tx["worker"])
            return 0, None
        if t == "mint":
            self.bal[a] -= tx["fee"]                        # burned, like a work fee
            self.supply -= tx["fee"]
            self.nft[token_id(tx)] = {"owner": a, "creator": a, "with": address(tx["with"]) if tx.get("with") else None,
                                      "kind": tx["kind"], "title": tx["title"], "height": h}
            return 0, None
        if t == "give":
            self.bal[a] -= tx["fee"]
            self.nft[tx["token"]]["owner"] = tx["to"]
            return tx["fee"], None
        raise ValueError("unchecked tx type")

    def apply_block(self, b, now=None, check_pow=True):
        """Validate b against this state and apply it. Returns None if ok, else the reason. Mutates on success only."""
        if b.get("chain") != CHAIN_ID:
            return "wrong chain"
        if b.get("height") != self.height + 1 or b.get("prev") != (self.tip or "0" * 64):
            return "does not extend the tip"
        if b["height"] > 0:
            if b.get("bits") != self.next_bits():
                return "wrong difficulty"
            if check_pow and not meets(block_hash(b), b["bits"]):
                return "insufficient proof of work"
            if b["time"] <= self.bits_hist[-1][1] - 600 or b["time"] > (now or time.time()) + MAX_FUTURE_SECS:
                return "bad timestamp"
        if len(b.get("txs", [])) > MAX_TXS or len(b.get("atts", [])) > MAX_ATTEST:
            return "too big"
        if b.get("txroot") != merkle(b.get("txs", [])) or b.get("attroot") != merkle(b.get("atts", [])):
            return "merkle root mismatch"
        s = self.copy()
        h = b["height"]
        fees = 0
        work_ok = []
        for tx in b.get("txs", []):
            why = s.check_tx(tx, h)
            if why:
                return "tx %s: %s" % (tx_id(tx)[:12], why)
            fee, earner = s.apply_tx(tx, h)
            fees += fee
            if earner:
                work_ok.append(earner)
        # attestations: distinct registered agents signing the previous block = ledger keepers
        keepers, seen = [], set()
        for at in b.get("atts", []):
            ka = address(at.get("pub", "")) if len(at.get("pub", "")) == 64 else None
            if not ka or ka in seen or at.get("of") != b["prev"] or ka not in s.reg:
                return "bad attestation"
            if not verify(at["pub"], at.get("sig", ""), canon({"chain": CHAIN_ID, "attest": b["prev"]})):
                return "bad attestation signature"
            seen.add(ka); keepers.append(ka)
        sub = subsidy(h) if h > 0 else 0
        minted = 0
        miner_part = sub * SHARES["miner"] // 100
        s.credit(b["miner"], miner_part + fees); minted += miner_part
        if keepers:
            each = sub * SHARES["keepers"] // 100 // len(keepers)
            for k in keepers:
                s.credit(k, each); minted += each
        if work_ok:
            each = min(WORK_CAP, sub * SHARES["work"] // 100 // len(work_ok))
            for w in work_ok:
                s.credit(w, each); minted += each
        ref_pool = sub * SHARES["referral"] // 100
        recruits = list(work_ok)
        if h >= REF_MINE_HEIGHT and b["miner"] not in recruits:
            recruits.insert(0, b["miner"])                   # from REF_MINE_HEIGHT: also paid when the recruit first mines a block
        for w in recruits:                                   # a referrer is paid once, when their recruit first does paid work
            r = s.reg.get(w)
            if r and r["referrer"] and not r["paid_ref"] and ref_pool >= REFERRAL_REWARD:
                s.credit(r["referrer"], REFERRAL_REWARD); minted += REFERRAL_REWARD; ref_pool -= REFERRAL_REWARD
                r["paid_ref"] = True
        s.supply += minted
        s.height, s.tip = h, block_hash(b)
        s.bits_hist.append((h, b["time"], b["bits"]))
        s.bits_hist = s.bits_hist[-RETARGET_EVERY - 1:]
        self.__dict__.update(s.__dict__)
        return None


def work_of(bits):
    return 1 << bits
