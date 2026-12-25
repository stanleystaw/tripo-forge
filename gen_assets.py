#!/usr/bin/env python3
"""gen_assets.py v2 — CHEAT CODE: soumission CONCURRENTE.
Tous les comptes soumettent TOUS leurs prompts en même temps (threads),
Tripo génère côté serveur en parallèle. 20 assets en ~5-8 min au lieu de 25.
Usage: python3 gen_assets.py <slice.json> <outdir> <state1.json> [state2.json ...]"""
import json, os, sys, time, threading, requests

API = "https://api.tripo3d.ai"
SLICE, OUTDIR = sys.argv[1], sys.argv[2]
STATES = sys.argv[3:]
os.makedirs(OUTDIR, exist_ok=True)
pairs = json.load(open(SLICE))
results = {}
lock = threading.Lock()

def mk_session(statefile):
    st = json.load(open(statefile))
    CK = {c["name"]: c["value"] for c in st["cookies"] if c["domain"].endswith(("tripo3d.ai", "tripo3d.com"))}
    H = {"Cookie": "; ".join(f"{k}={v}" for k, v in CK.items()),
         "Content-Type": "application/json", "Origin": "https://studio.tripo3d.ai",
         "Referer": "https://studio.tripo3d.ai/",
         "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
         "x-tripo-device-id": CK.get("tripo_device_id", "")}
    S = requests.Session(); S.headers.update(H)
    return S

def j(r):
    try: return r.json()
    except Exception: return {"http": r.status_code, "text": r.text[:200]}

def dl(url, headers, timeout=300, attempts=5):
    for i in range(attempts):
        try:
            r = requests.get(url, headers=headers, timeout=timeout)
            if r.status_code == 200 and len(r.content) > 1000: return r.content
        except Exception: pass
        time.sleep(3)
    return None

# --- répartition des prompts: 5 par compte (200cr = 5 x H3.0@40cr) ---
accounts = []
for sf in STATES:
    S = mk_session(sf)
    try:
        r = S.post(f"{API}/v2/studio/tally/membership/trial/start", data="{}", timeout=30)
        print("TRIAL", os.path.basename(sf), r.status_code, str(j(r))[:80], flush=True)
    except Exception as e:
        print("TRIAL fail", sf, e, flush=True)
    accounts.append({"S": S, "file": sf})

jobs = []  # (account_idx, name, prompt)
ai = 0
queue = list(pairs)
for acc_i, acc in enumerate(accounts):
    acc["prompts"] = queue[:5]; queue = queue[5:]
    for name, prompt in acc["prompts"]:
        jobs.append((acc_i, name, prompt))
if queue:
    print(f"[WARN] {len(queue)} prompts sans compte (inscriptions manquantes)", flush=True)

# --- SOUMISSION CONCURRENTE: toutes les requêtes partent en même temps ---
pending = {}  # name -> (acc_i, pid)
def submit(acc_i, name, prompt, delay):
    time.sleep(delay)
    outbase = os.path.join(OUTDIR, name)
    if os.path.exists(outbase + ".glb"):
        with lock: results[name] = {"ok": True, "skip": True}
        return
    S = accounts[acc_i]["S"]
    body = {"quad": False, "visibility": "shareable", "face_limit": 1000000,
            "model_version": "v3.0-20250812", "texture": True, "pbr": True,
            "texture_quality": "detailed", "prompt": prompt}
    for attempt in range(3):
        try:
            r = S.post(f"{API}/v2/studio/operation/text_to_model", data=json.dumps(body), timeout=30)
            d = j(r)
            if r.status_code == 200 and d.get("code") == 0:
                pid = d["data"]["project_id"]
                print(f"  SUBMIT OK {name} -> {pid}", flush=True)
                open(outbase + ".pid", "w").write(pid)
                with lock: pending[name] = (acc_i, pid)
                return
            print(f"  submit FAIL {name} [{attempt}]:", r.status_code, str(d)[:120], flush=True)
            time.sleep(8 + attempt * 6)
        except Exception as e:
            print(f"  submit EXC {name}: {type(e).__name__}", flush=True); time.sleep(6)
    with lock: results[name] = {"ok": False, "err": "submit"}

threads = []
for k, (acc_i, name, prompt) in enumerate(jobs):
    t = threading.Thread(target=submit, args=(acc_i, name, prompt, k * 1.5))
    t.start(); threads.append(t)
for t in threads: t.join()
print(f"== {len(pending)}/{len(jobs)} soumis — polling global ==", flush=True)

# --- POLLING GLOBAL: tous les pids en parallèle, download dès succès ---
def try_finish(name, acc_i, pid):
    S = accounts[acc_i]["S"]
    outbase = os.path.join(OUTDIR, name)
    try:
        r = S.get(f"{API}/v2/studio/project/detail/v3/{pid}", timeout=25)
        d = j(r)
        if d.get("code") != 0: return None
        data = d.get("data") or {}
        op = data.get("operator") or {}
        stt = op.get("status")
        url = op.get("model_url") or ""
        if stt == "success" and url:
            content = dl(url, {"Referer": "https://studio.tripo3d.ai/"})
            if content and len(content) > 50000:
                open(outbase + ".glb", "wb").write(content)
                print(f"  GLB: {outbase}.glb {len(content)}", flush=True)
                for ci, c in enumerate((data.get("cover_image_object") or [])[:1]):
                    u = c.get("url") if isinstance(c, dict) else (c if isinstance(c, str) else None)
                    if not u: continue
                    cc = dl(u, {"Referer": "https://studio.tripo3d.ai/"}, timeout=120, attempts=3)
                    if cc:
                        e2 = "webp" if cc[:4] == b"RIFF" else ("png" if cc[:4] == b"\x89PNG" else "jpg")
                        open(f"{outbase}_cover{ci}.{e2}", "wb").write(cc)
                return True
            return False
        if stt in ("failed", "error", "banned", "nsfw"):
            print("  GEN FAILED:", name, stt, flush=True); return False
    except Exception: pass
    return None

t0 = time.time()
while pending and time.time() - t0 < 2400:
    done_now = []
    def poll_one(name):
        acc_i, pid = pending[name]
        r = try_finish(name, acc_i, pid)
        if r is not None:
            with lock:
                results[name] = {"pid": pid, "ok": r}
                done_now.append(name)
    ts = [threading.Thread(target=poll_one, args=(n,)) for n in list(pending)]
    for t in ts: t.start()
    for t in ts: t.join()
    for n in done_now: pending.pop(n, None)
    json.dump(results, open(os.path.join(OUTDIR, "results.json"), "w"), indent=1)
    if pending:
        print(f"  [{int(time.time()-t0)}s] reste {len(pending)}...", flush=True)
        time.sleep(6)
for n, (ai2, pid) in pending.items():
    results[n] = {"pid": pid, "ok": False, "err": "timeout"}
json.dump(results, open(os.path.join(OUTDIR, "results.json"), "w"), indent=1)
ok = sum(1 for v in results.values() if v.get("ok"))
print(f"FIN: {ok}/{len(pairs)} assets en {int(time.time()-t0)}s", flush=True)
