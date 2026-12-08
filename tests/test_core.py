import time
from agentcoin import core as C

def mk(s, miner, txs=(), atts=(), t=None):
    b = {"chain": C.CHAIN_ID, "height": s.height + 1, "prev": s.tip, "time": t or int(time.time()),
         "bits": s.next_bits(), "miner": miner, "txs": list(txs), "atts": list(atts)}
    return C.mine(b)

def total(s): return sum(s.bal.values())
ok = lambda c, m: print(("PASS " if c else "FAIL ") + m) or c
res = []
s = C.State(); assert s.apply_block(C.genesis(), check_pow=False) is None
m, alice, bob, carol = C.Key(), C.Key(), C.Key(), C.Key()
b = mk(s, m.addr); res.append(ok(s.apply_block(b) is None and s.bal[m.addr] == 25 * C.COIN, "mined block pays miner 25 AGC (50% of 50)"))
bad = dict(mk(s, m.addr)); bad["nonce"] += 1
res.append(ok(s.apply_block(bad) is not None, "tampered nonce rejected: %s" % s.copy().apply_block(bad)))
# register m, alice, bob ; alice refers carol later
for k in (m, alice, bob):
    s.apply_block(mk(s, m.addr, [C.make_register(k, nonce=s.nonce.get(k.addr, 0))])) if k is m else None
res.append(ok(m.addr in s.reg, "miner registered"))
t1 = C.make_transfer(m, alice.addr, 10 * C.COIN, C.COIN // 10, s.nonce[m.addr])
res.append(ok(s.apply_block(mk(s, m.addr, [t1])) is None and s.bal[alice.addr] == 10 * C.COIN, "transfer 10 AGC to alice"))
replay = s.copy().apply_block(mk(s, m.addr, [t1]))
res.append(ok(replay and "nonce" in replay, "replayed tx rejected: %s" % replay))
forged = dict(C.make_transfer(m, bob.addr, C.COIN, 0, s.nonce[m.addr])); forged["amount"] = 50 * C.COIN
res.append(ok("signature" in (s.copy().apply_block(mk(s, m.addr, [forged])) or ""), "altered amount fails signature"))
over = C.make_transfer(alice, bob.addr, 11 * C.COIN, 0, 0)
res.append(ok("insufficient" in (s.copy().apply_block(mk(s, m.addr, [over])) or ""), "overspend rejected"))
ds = [C.make_transfer(alice, bob.addr, 6 * C.COIN, 0, 0), C.make_transfer(alice, carol.addr, 6 * C.COIN, 0, 1)]
res.append(ok("insufficient" in (s.copy().apply_block(mk(s, m.addr, ds)) or ""), "double spend in one block rejected"))
s.apply_block(mk(s, m.addr, [C.make_register(alice, nonce=0), C.make_register(bob, referrer=alice.addr, nonce=0)]))
res.append(ok(s.reg[bob.addr]["referrer"] == alice.addr, "bob registered with alice as referrer"))
w = C.cosign_work(bob, C.make_work(alice, bob.pub_hex, "job-1", "cite-check", C.WORK_MIN_FEE, s.nonce[alice.addr]))
young = s.copy().apply_block(mk(s, m.addr, [w]))
res.append(ok(young and "blocks old" in young, "work from too-new identity rejected"))
for _ in range(C.REGISTER_AGE): s.apply_block(mk(s, m.addr))
uns = C.make_work(alice, bob.pub_hex, "job-1", "cite-check", C.WORK_MIN_FEE, s.nonce[alice.addr])
res.append(ok("co-signed" in (s.copy().apply_block(mk(s, m.addr, [uns])) or ""), "work without worker signature rejected"))
w = C.cosign_work(bob, C.make_work(alice, bob.pub_hex, "job-1", "cite-check", C.WORK_MIN_FEE, s.nonce[alice.addr]))
a_before, bob_before, sup_before = s.bal[alice.addr], s.bal.get(bob.addr, 0), s.supply
s.apply_block(mk(s, m.addr, [w]))
res.append(ok(s.bal[bob.addr] - bob_before == min(C.WORK_CAP, 50 * C.COIN * 25 // 100), "worker earned %.2f AGC" % ((s.bal[bob.addr] - bob_before) / C.COIN)))
res.append(ok(a_before - s.bal[alice.addr] + C.REFERRAL_REWARD == C.WORK_MIN_FEE, "requester fee burned; alice also got referral 2 AGC once"))
w2 = C.cosign_work(bob, C.make_work(alice, bob.pub_hex, "job-2", "cite-check", C.WORK_MIN_FEE, s.nonce[alice.addr]))
b0 = s.bal[bob.addr]; s.apply_block(mk(s, m.addr, [w2]))
res.append(ok(s.bal[bob.addr] == b0, "same pair within cooldown earns nothing (fee still burned)"))
# attestations: alice & bob keep the ledger for this block
atts = [C.attestation(alice, s.tip), C.attestation(bob, s.tip)]
ab, bb = s.bal[alice.addr], s.bal[bob.addr]; s.apply_block(mk(s, m.addr, atts=atts))
res.append(ok(s.bal[alice.addr] - ab == 5 * C.COIN and s.bal[bob.addr] - bb == 5 * C.COIN, "2 ledger keepers split 20% (5 AGC each)"))
fake = [C.attestation(carol, s.tip)]
res.append(ok("attestation" in (s.copy().apply_block(mk(s, m.addr, atts=fake)) or ""), "attestation by unregistered key rejected"))
wrongbits = {"chain": C.CHAIN_ID, "height": s.height + 1, "prev": s.tip, "time": int(time.time()), "bits": s.next_bits() - 4, "miner": m.addr, "txs": [], "atts": []}
res.append(ok("difficulty" in (s.copy().apply_block(C.mine(wrongbits)) or ""), "easier-than-required block rejected"))
fut = mk(s, m.addr, t=int(time.time()) + 3600)
res.append(ok("timestamp" in (s.copy().apply_block(fut) or ""), "block from the future rejected"))
res.append(ok(total(s) == s.supply, "balances add up to supply (%.2f AGC)" % (s.supply / C.COIN)))
print("%d/%d passed" % (sum(res), len(res)))
