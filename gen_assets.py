#!/usr/bin/env python3
"""gen_assets.py — avec un state Tripo : trial + text_to_model + poll + download GLB/couvertures.
Usage: python3 gen_assets.py <state.json> <prompts_slice.json> <outdir>
       prompts_slice.json = [[nom, prompt], ...]"""
import json, os, sys, time, requests

API = "https://api.tripo3d.ai"
STATE, SLICE, OUTDIR = sys.argv[1], sys.argv[2], sys.argv[3]
os.makedirs(OUTDIR, exist_ok=True)
st = json.load(open(STATE))
CK = {c["name"]: c["value"] for c in st["cookies"] if c["domain"].endswith(("tripo3d.ai", "tripo3d.com"))}
H = {
    "Cookie": "; ".join(f"{k}={v}" for k, v in CK.items()),
    "Content-Type": "application/json",
    "Origin": "https://studio.tripo3d.ai",
    "Referer": "https://studio.tripo3d.ai/",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
    "x-tripo-device-id": CK.get("tripo_device_id", ""),
}
S = requests.Session(); S.headers.update(H)

def j(r):
    try: return r.json()
    except Exception: return {"http": r.status_code, "text": r.text[:200]}

def req(method, url, attempts=8, **kw):
    kw.setdefault("timeout", 30)
    last = None
    for i in range(attempts):
        try: return S.request(method, url, **kw)
        except Exception as e:
            last = e; print(f"  [net retry {i+1}] {type(e).__name__}", flush=True); time.sleep(2 + i * 2)
    print(f"  [net FAIL] {type(last).__name__}", flush=True); return None

def dl(url, headers, timeout=300, attempts=5):
    for i in range(attempts):
        try:
            r = requests.get(url, headers=headers, timeout=timeout)
            if r.status_code == 200 and len(r.content) > 1000: return r.content
        except Exception as e: print(f"  [dl retry] {type(e).__name__}", flush=True)
        time.sleep(3)
    return None

# trial
r = req("POST", f"{API}/v2/studio/tally/membership/trial/start", data="{}")
print("TRIAL:", r.status_code if r is not None else None, str(j(r))[:110] if r is not None else "", flush=True)

def poll_download(pid, outbase, tries=90):
    for i in range(tries):
        time.sleep(8)
        r = req("GET", f"{API}/v2/studio/project/detail/v3/{pid}", timeout=25)
        if r is None: continue
        d = j(r)
        if d.get("code") != 0: continue
        data = d.get("data") or {}
        op = data.get("operator") or {}
        stt = op.get("status")
        url = op.get("model_url") or ""
        if stt == "success" and url:
            content = dl(url, {"Referer": "https://studio.tripo3d.ai/"})
            if content and len(content) > 50000:
                open(outbase + ".glb", "wb").write(content)
                print(f"  GLB: {outbase}.glb {len(content)}", flush=True)
                for ci, c in enumerate((data.get("cover_image_object") or [])[:2]):
                    u = c.get("url") if isinstance(c, dict) else (c if isinstance(c, str) else None)
                    if not u: continue
                    cc = dl(u, {"Referer": "https://studio.tripo3d.ai/"}, timeout=120, attempts=3)
                    if cc:
                        e2 = "webp" if cc[:4] == b"RIFF" else ("png" if cc[:4] == b"\x89PNG" else "jpg")
                        open(f"{outbase}_cover{ci}.{e2}", "wb").write(cc)
                return True
            print("  dl fail", flush=True); return False
        if stt in ("failed", "error", "banned", "nsfw"):
            print("  GEN FAILED:", stt, flush=True); return False
        if i % 5 == 0: print(f"  poll {i}: {stt}", flush=True)
    print("  TIMEOUT", flush=True); return False

pairs = json.load(open(SLICE))
results = {}
for name, prompt in pairs:
    outbase = os.path.join(OUTDIR, name)
    print(f"=== {name} ===", flush=True)
    if os.path.exists(outbase + ".glb"):
        print("  skip (déjà fait)", flush=True); results[name] = {"ok": True, "skip": True}; continue
    body = {"quad": False, "visibility": "shareable", "face_limit": 1000000,
            "model_version": "v3.0-20250812", "texture": True, "pbr": True,
            "texture_quality": "detailed", "prompt": prompt}
    r = req("POST", f"{API}/v2/studio/operation/text_to_model", data=json.dumps(body), timeout=30)
    if r is None:
        results[name] = {"ok": False, "err": "net"}; continue
    d = j(r)
    if r.status_code != 200 or d.get("code") != 0:
        print("  gen FAIL:", r.status_code, str(d)[:180], flush=True)
        results[name] = {"ok": False, "err": str(d)[:150]}; continue
    pid = d["data"]["project_id"]
    print("  project:", pid, flush=True)
    open(outbase + ".pid", "w").write(pid)
    ok = poll_download(pid, outbase)
    results[name] = {"pid": pid, "ok": ok}
    json.dump(results, open(os.path.join(OUTDIR, "results.json"), "w"), indent=1)
print("DONE", json.dumps(results)[:400], flush=True)
