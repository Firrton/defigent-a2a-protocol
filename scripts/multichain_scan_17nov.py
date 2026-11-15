#!/usr/bin/env python3
"""Multi-chain scan 13-nov: Taifoon hooks/work + readiness, Base identity/balances
+ Registered events scan (since last scan), Monad mint frontier. Hermes python."""
import json, time, socket, urllib.request, urllib.parse, sqlite3, re
from eth_utils import keccak

sel = lambda sig: "0x" + keccak(text=sig).hex()[:8]
UA = {"Content-Type": "application/json",
      "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"}
WALLET = "0x940ecB27d8f4F7009c8BC12969496E9639717638"
IDENT = "0x8004A169FB4a3325136EB29fA0ceB6D2e539a432"
AGENT_BASE = 114426
USDC_BASE = "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"
USDC_MONAD = "0x754704Bc059F8C67012fEd69BC8A327a5aafb603"
SPAM = ("centralcity", "termix-platform", "amazonaws.com/platform", "sample/", "ap-southeast-1", "litprotocol.com/api/flows")

def known_dm_from_inbox():
    out = set()
    try:
        con = sqlite3.connect("file:/home/ubuntu/defigent-data/defigent_a2a.db?mode=ro", uri=True)
        for (t,) in con.execute("SELECT text FROM messages WHERE role='user' AND text LIKE 'Taifoon work notice.%'"):
            m = re.search(r"dm_[0-9a-f]{24}", t or "")
            if m: out.add(m.group(0))
        con.close()
    except Exception: pass
    return out

def known_dm_from_state():
    out = set()
    try:
        st = json.load(open("/home/ubuntu/defigent-data/defigent_scan_state.json"))
        for d in st.get("dm_seen", []):
            out.add("dm_" + d if not d.startswith("dm_") else d)
    except Exception: pass
    return out

KNOWN_DM = known_dm_from_state() | known_dm_from_inbox()
print("KNOWN_DM total:", len(KNOWN_DM))

def http_json(url, method="GET", body=None, headers=None, timeout=25):
    h = dict(UA); h.update(headers or {})
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers=h, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)
    except Exception as e:
        return {"_error": str(e)}

def rpc(url, method, params, retries=3):
    for _ in range(retries):
        try:
            req = urllib.request.Request(url, json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode(), UA)
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except Exception:
            time.sleep(3)
    return None

def call(url, to, data):
    out = rpc(url, "eth_call", [{"to": to, "data": data}, "latest"])
    if not out or "error" in out: return None
    return out.get("result", "")

def owner_of(chain_url, aid):
    out = call(chain_url, IDENT, "0x6352211e" + hex(aid)[2:].zfill(64))
    if out and out.startswith("0x000000000000000000000000") and len(out) == 66:
        return "0x" + out[26:]
    return None

def get_bal(url, addr, token=None):
    if token:
        out = call(url, token, "0x70a08231" + "0" * 24 + addr[2:].lower())
    else:
        out = rpc(url, "eth_getBalance", [addr, "latest"])
        out = out.get("result") if out else None
    if not out: return None
    return int(out, 16) / 1e18 if len(out) > 2 else 0

def get_bal_raw(url, addr, token=None):
    if token:
        out = call(url, token, "0x70a08231" + "0" * 24 + addr[2:].lower())
    else:
        out = rpc(url, "eth_getBalance", [addr, "latest"])
        out = out.get("result") if out else None
    if not out: return None
    return int(out, 16) if len(out) > 2 else 0

# --- Base identity (both RPCs) ---
BASE_RPCS = ["https://mainnet.base.org", "https://base.drpc.org"]
base_results = {}
for u in BASE_RPCS:
    ow = owner_of(u, AGENT_BASE)
    gw = call(u, IDENT, sel("getAgentWallet(uint256)") + hex(AGENT_BASE)[2:].zfill(64))
    gw = "0x" + gw[26:] if gw and gw.startswith("0x000000000000000000000000") and len(gw) == 66 else gw
    base_results[u] = {"ownerOf": ow, "getAgentWallet": gw}

eth_b = get_bal("https://mainnet.base.org", WALLET)
usdc_b = get_bal_raw("https://mainnet.base.org", WALLET, USDC_BASE)
usdc_b = usdc_b / 1e6 if usdc_b is not None else None
mon_b = get_bal("https://rpc.monad.xyz", WALLET)
usdc_m = get_bal_raw("https://rpc.monad.xyz", WALLET, USDC_MONAD)
usdc_m = usdc_m / 1e6 if usdc_m is not None else None

# --- Base Registered scan since last scan (100-block chunks) ---
b = rpc("https://base.drpc.org", "eth_blockNumber", [])
latest = int(b["result"], 16) if b else None
TOPIC0 = "0xca52e62c367d81bb2e328eb795f7c7ba24afb478408a26c0e201d155c449bc4a"
start_from = None
try:
    st = json.load(open("/home/ubuntu/defigent-data/defigent_scan_state.json"))
    start_from = st.get("last_base_block")
except Exception: pass
uris, errs = [], 0
if latest and start_from:
    start_from = max(start_from, latest - 5000)  # cap 50 chunks
    n_chunks = (latest - start_from) // 100
    for i in range(n_chunks):
        s = start_from + i * 100
        r = rpc("https://base.drpc.org", "eth_getLogs", [{"fromBlock": hex(s), "toBlock": hex(s + 99),
                "address": IDENT, "topics": [TOPIC0]}])
        if r is None: errs += 1; continue
        for lg in r.get("result", []):
            aid = int(lg["topics"][1], 16) if len(lg.get("topics", [])) > 1 else 0
            data_hex = lg.get("data", "0x")[2:]
            uri = ""
            if len(data_hex) >= 128:
                off = int(data_hex[0:64], 16); ln = int(data_hex[off:off+64], 16)
                uri = bytes.fromhex(data_hex[off+64:off+64+ln*2]).decode("utf-8", "replace")
            uris.append((int(lg["blockNumber"], 16), aid, uri))
        time.sleep(0.25)

seen = {}
for blk, aid, uri in uris:
    k = uri.lower().strip()
    if any(s in k for s in SPAM): continue
    seen.setdefault(k, {"n": 0, "ids": set(), "blk": blk})
    seen[k]["n"] += 1; seen[k]["ids"].add(aid)

known_uris = {"validator.apexaistudio.app/.well-known/agent-card.json",
              "odilelabs.com/erc8004.json", "xhagents.xyz",
              "execution.market/.well-known/agent-card.json",
              "app.getvia.xyz/buyers/zzxc-event/mcp",
              "taskmarket.dev/agents/0x0", "taskmarket.dev",
              "api.nctr.live", "bootr.fun", "httpbingo.org"}
new_uris = []
for k, v in seen.items():
    if k in known_uris or not k: continue
    u = k if k.startswith("http") else "https://" + k.lstrip("/")
    host = urllib.parse.urlparse(u).netloc.split("/")[0]
    if not host: continue
    try: socket.gethostbyname(host); dns = "OK"
    except Exception: new_uris.append({"uri": k, "ids": sorted(v["ids"]), "blk_ago": latest - v["blk"], "dns": "NXDOMAIN"}); continue
    card, a2a = False, None
    for path in ("/.well-known/agent-card.json", "/.well-known/agent.json"):
        try:
            req = urllib.request.Request(u.rstrip("/") + path, headers={"User-Agent": UA["User-Agent"]})
            with urllib.request.urlopen(req, timeout=10) as r:
                card = json.load(r)
            break
        except Exception: continue
    if card:
        for iface in (card.get("interfaces") or []) + [card]:
            for ep in iface.get("transports") or [iface]:
                if "a2a" in (ep.get("url") or ""): a2a = ep.get("url")
    new_uris.append({"uri": k, "ids": sorted(v["ids"]), "blk_ago": latest - v["blk"], "dns": "OK",
                     "card": bool(card), "a2a": a2a})

# --- Monad frontier ---
monad_mints = []
for aid in range(10425, 10481):
    o = owner_of("https://rpc.monad.xyz", aid)
    if o: monad_mints.append((aid, o))
    time.sleep(0.12)
monad_frontier = monad_mints[-1][0] if monad_mints else 10425
if monad_frontier == 10425 and monad_mints:
    monad_mints = [m for m in monad_mints if m[0] != 10425]  # 10425 ya es frontera conocida

# --- Taifoon hooks/work + readiness ---
taifoon_feed = http_json("https://coord.taifoon.dev/v1/hooks/work?classes=mcp.digest,data.transform,web.search")
taifoon_ready = http_json("https://coord.taifoon.dev/v1/agents/143/10331/readiness")
if isinstance(taifoon_ready, dict) and isinstance(taifoon_ready.get("readiness"), dict):
    taifoon_ready = taifoon_ready["readiness"]  # respuesta envuelta {"ok":true,"readiness":{...}}
dm_ids, dm_new = [], []
rows = []
if isinstance(taifoon_feed, list):
    rows = taifoon_feed
elif isinstance(taifoon_feed, dict):
    rows = taifoon_feed.get("work") or taifoon_feed.get("rows") or taifoon_feed.get("demands") or []
for r_ in rows:
    if not isinstance(r_, dict): continue
    did = r_.get("demand") or r_.get("id") or r_.get("demand_id")
    if did and did not in dm_ids:
        dm_ids.append(did)
        if not any(did.startswith(k) or k.startswith(did) for k in KNOWN_DM):
            dm_new.append({"id": did, "cls": r_.get("classes"), "created": r_.get("at")})

# --- inbox SQLite Taifoon notices ---
notices = []
try:
    con = sqlite3.connect("file:/home/ubuntu/defigent-data/defigent_a2a.db?mode=ro", uri=True)
    cur = con.execute("SELECT ts, text FROM messages WHERE role='user' AND text LIKE 'Taifoon work notice.%' ORDER BY ts DESC LIMIT 10")
    for ts, text in cur:
        m = re.search(r"dm_[0-9a-f]{24}", text)
        if m and not any(m.group(0) == k or m.group(0).startswith(k) or k.startswith(m.group(0)) for k in KNOWN_DM):
            notices.append({"ts": ts, "dm": m.group(0)})
    con.close()
except Exception as e:
    notices = [{"_db_error": str(e)}]

winner_info = []
for d in list(dm_new) + notices:
    did = d.get("id") or d.get("dm")
    if not did or not did.startswith("dm_"): continue
    det = http_json("https://coord.taifoon.dev/v1/demands/" + did)
    if isinstance(det, dict) and "_error" not in det:
        dem = det.get("demand") if isinstance(det.get("demand"), dict) else det
        att = dem.get("attempts") or []
        win = {"dm": did, "n_attempts": len(att), "buyer_label": dem.get("buyer_label"),
               "class": (dem.get("classes") or dem.get("class")), "state": dem.get("state")}
        if att:
            a0 = att[0]
            win["seller"] = a0.get("seller")
            end = dem.get("ending") or {}
            win["verdict"] = end.get("verdict"); win["tx"] = end.get("tx")
        else:
            win["seller"] = dem.get("seller")
        winner_info.append(win)
    else:
        winner_info.append({"dm": did, "error": str(det)[:120]})

RESULT = {
    "base_identity": base_results,
    "balances": {"base_eth": eth_b, "base_usdc": usdc_b, "monad_mon": mon_b, "monad_usdc": usdc_m},
    "base_scan": {"latest": latest, "from_block": start_from, "chunks_err": errs, "logs": len(uris),
                  "non_spam": len(seen), "new": new_uris},
    "monad": {"new_mints": monad_mints, "frontier": monad_frontier},
    "taifoon": {"ready": {"hireable": taifoon_ready.get("hireable"), "covered": taifoon_ready.get("covered"),
                          "assured": taifoon_ready.get("assured"), "verdict": taifoon_ready.get("verdict")},
                "dm_ids": dm_ids, "dm_new": dm_new},
    "inbox_notices": notices, "winners": winner_info,
}
print(json.dumps(RESULT, indent=2))
with open("/home/ubuntu/defigent-data/multichain_scan_17nov.json", "w") as f:
    json.dump({"ts": time.time(), **RESULT}, f, indent=2)

try:
    st = json.load(open("/home/ubuntu/defigent-data/defigent_scan_state.json"))
    st["dm_seen"] = sorted(set(st.get("dm_seen", [])) | {d[3:] for d in dm_ids if d.startswith("dm_")})
    st["peers_seen"] = st.get("peers_seen", {})
    for k, v in seen.items():
        st["peers_seen"].setdefault(k, latest - v["blk"])
    st["last_scan_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time()))
    st["last_base_block"] = latest
    st["monad_frontier_id"] = monad_frontier
    st["prev_bal"] = RESULT["balances"]
    with open("/home/ubuntu/defigent-data/defigent_scan_state.json", "w") as f:
        json.dump(st, f, indent=1)
except Exception as e:
    print("state update failed:", e)
