#!/usr/bin/env python3
"""rig_character.py — auto-rigging Tripo (squelette biped) d'un projet.
Usage: python3 rig_character.py <state.json> <project_id> <out_nom> <outdir>
Flux: params msgpack → upload (purpose=modification) → operation/modification modification_type=rigging"""
import json, os, sys, time, hmac, hashlib, datetime, requests, msgpack
from urllib.parse import quote

API = "https://api.tripo3d.ai"
STATE, PID, NOM, OUTDIR = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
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
    for i in range(attempts):
        try: return S.request(method, url, **kw)
        except Exception as e:
            print(f"  [net retry {i+1}] {type(e).__name__}", flush=True); time.sleep(2 + i * 2)
    return None

# 1) encoder les params rigging en msgpack et uploader
params = msgpack.packb({"rig_type": "biped"})
r = req("POST", f"{API}/v2/studio/storage/temporary_token",
        data=json.dumps({"client": "aws", "format": "msgpack", "purpose": "modification"}))
d = j(r)
print("token:", str(d)[:180], flush=True)
if d.get("code") != 0:
    print("TOKEN FAIL"); sys.exit(1)
t = d["data"]
ak, sk, tok = t["sts_ak"], t["sts_sk"], t["session_token"]
bucket, key = t["resource_bucket"], t["resource_uri"]

region = "us-west-2"
host = f"{bucket}.s3.us-west-2.amazonaws.com"
tt = datetime.datetime.now(datetime.timezone.utc)
amzdate = tt.strftime("%Y%m%dT%H%M%SZ"); datestamp = tt.strftime("%Y%m%d")
canonical_uri = "/" + quote(key, safe="/~")
payload_hash = hashlib.sha256(params).hexdigest()
ch = (f"host:{host}\n" f"x-amz-content-sha256:{payload_hash}\n"
      f"x-amz-date:{amzdate}\n" f"x-amz-security-token:{tok}\n")
sh = "host;x-amz-content-sha256;x-amz-date;x-amz-security-token"
creq = f"PUT\n{canonical_uri}\n\n{ch}\n{sh}\n{payload_hash}"
scope = f"{datestamp}/{region}/s3/aws4_request"
sts = f"AWS4-HMAC-SHA256\n{amzdate}\n{scope}\n{hashlib.sha256(creq.encode()).hexdigest()}"
def sign(k_, m): return hmac.new(k_, m.encode(), hashlib.sha256).digest()
kd = sign(("AWS4" + sk).encode(), datestamp)
kr = sign(kd, region); ks = sign(kr, "s3"); ksg = sign(ks, "aws4_request")
sig = hmac.new(ksg, sts.encode(), hashlib.sha256).hexdigest()
auth = f"AWS4-HMAC-SHA256 Credential={ak}/{scope}, SignedHeaders={sh}, Signature={sig}"
put = requests.put(f"https://{host}{canonical_uri}", data=params, headers={
    "Host": host, "x-amz-date": amzdate, "x-amz-content-sha256": payload_hash,
    "x-amz-security-token": tok, "Authorization": auth, "Content-Type": "application/octet-stream"}, timeout=120)
print("S3 PUT:", put.status_code, flush=True)
if put.status_code not in (200, 204): sys.exit(1)

# 2) lancer l'opération de rigging
body = {
    "model_version": "v3.0-20250812",
    "modification_type": "rigging",
    "modification_params": {"msgpack_binary_file": {"bucket": bucket, "key": key}},
    "project_id": PID,
    "scene": "workspace",
}
r = req("POST", f"{API}/v2/studio/operation/modification", data=json.dumps(body), timeout=30)
d = j(r)
print("RIG OP:", r.status_code if r is not None else None, str(d)[:250], flush=True)
if d.get("code") != 0:
    print("RIG FAIL"); sys.exit(1)
opid = (d.get("data") or {}).get("operator_id") or (d.get("data") or {}).get("operation_id")

# 3) poll operator puis download
for i in range(90):
    time.sleep(8)
    r = req("GET", f"{API}/v2/studio/project/detail/v3/{PID}", params={"operator_id": opid}, timeout=25)
    if r is None: continue
    d = j(r)
    data = d.get("data") or {}
    op = data.get("operator") or {}
    stt = op.get("status")
    if i % 4 == 0: print(f"  poll {i}: type={op.get('type')} status={stt}", flush=True)
    if stt == "success":
        url = op.get("model_url") or ""
        rb = requests.get(url, headers={"Referer": "https://studio.tripo3d.ai/"}, timeout=300)
        if rb.status_code == 200 and len(rb.content) > 50000:
            out = os.path.join(OUTDIR, NOM + "_rigged.glb")
            open(out, "wb").write(rb.content)
            import struct
            clen, _ = struct.unpack("<II", rb.content[12:20])
            gj = json.loads(rb.content[20:20 + clen])
            print(f"RIGGED GLB: {out} {len(rb.content)} skins={len(gj.get('skins', []))} joints={sum(len(s.get('joints', [])) for s in gj.get('skins', []))} animations={len(gj.get('animations', []))}", flush=True)
            sys.exit(0)
        print("dl fail", flush=True); sys.exit(1)
    if stt in ("failed", "error", "banned"):
        print("RIG FAILED:", json.dumps(op)[:300], flush=True); sys.exit(1)
print("TIMEOUT"); sys.exit(1)
