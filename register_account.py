#!/usr/bin/env python3
"""register_account.py — crée une adresse guerrillamail + un compte Tripo (kratos) → state.json
Usage: python3 register_account.py <state_out.json>"""
import json, time, re, sys, random, urllib.request
from playwright.sync_api import sync_playwright

STATE_OUT = sys.argv[1]

def http_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read())

# 1) adresse guerrillamail (IP fake aléatoire)
ip = f"{random.randint(20,220)}.{random.randint(1,254)}.{random.randint(1,254)}.{random.randint(1,254)}"
d = http_json(f"https://api.guerrillamail.com/ajax.php?f=get_email_address&lang=en&ip={ip}")
EMAIL, SID = d["email_addr"], d["sid_token"]
# CHEAT CODE: Tripo bloque guerrillamailblock.com mais PAS sharklasers.com / grr.la / spam4.me
USER = EMAIL.split("@")[0]
for _dom in ["sharklasers.com", "grr.la", "spam4.me", "pokemail.net"]:
    try:
        r = http_json(f"https://api.guerrillamail.com/ajax.php?f=set_email_user&email_prefix={USER}&domain={_dom}&lang=en&ip={ip}&sid_token={SID}")
        if isinstance(r, dict) and r.get("email_addr"):
            EMAIL = r["email_addr"]; break
    except Exception: pass
print("EMAIL:", EMAIL, flush=True)

def newest_code(min_ts):
    lst = http_json(f"https://api.guerrillamail.com/ajax.php?f=get_email_list&sid_token={SID}&offset=0")
    best = None
    for row in lst.get("list", []):
        if "Tripo" in row.get("mail_subject", ""):
            ts = int(row.get("mail_timestamp") or 0)
            if ts >= min_ts and (best is None or ts > best[0]): best = (ts, row)
    if not best: return None, None
    ts, row = best
    full = http_json(f"https://api.guerrillamail.com/ajax.php?f=fetch_email&email_id={row['mail_id']}&sid_token={SID}")
    text = re.sub(r"<[^>]+>", " ", (full.get("mail_body") or "") + (full.get("mail_text") or ""))
    m = re.search(r"registration code is:\s*(\d{6})", text, re.I) or re.search(r"\b(\d{6})\b", text.replace("000000", ""))
    return (m.group(1) if m else None), ts

# 2) inscription Tripo (Playwright)
with sync_playwright() as p:
    b = p.chromium.launch(headless=True, args=["--disable-blink-features=AutomationControlled"])
    ctx = b.new_context(user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
                        viewport={"width": 1280, "height": 900}, locale="en-US")
    pg = ctx.new_page()
    got = False
    for attempt in range(4):
        try:
            pg.goto("https://developers.tripo3d.ai/en/auth/login?return_to=%2Fen%2Fkeys",
                    wait_until="domcontentloaded", timeout=60000)
            pg.wait_for_timeout(5000)
            try: pg.click("button:has-text('Accept')", timeout=2500)
            except Exception: pass
            if pg.query_selector("input[type=email]"):
                got = True; break
        except Exception as e:
            print("nav retry", attempt, str(e)[:60], flush=True)
    if not got:
        print("NO EMAIL INPUT"); b.close(); sys.exit(3)
    for send_try in range(3):
        send_ts = int(time.time()) - 5
        pg.fill("input[type=email]", EMAIL)
        try:
            pg.click("button:has-text('Send Code')", timeout=15000)
        except Exception as e:
            print("click retry", str(e)[:60], flush=True); pg.wait_for_timeout(3000); continue
        print("send:", EMAIL, "at", send_ts, flush=True)
        code = None; t0 = time.time()
        while time.time() - t0 < 150:
            time.sleep(4)
            try: code, ts = newest_code(send_ts)
            except Exception as e: print("gm", str(e)[:50], flush=True); code = None
            if code: print("code:", code, flush=True); break
        if not code:
            print("NO CODE retry", send_try, flush=True); continue
        try: pg.fill("input[placeholder*='code' i]", code)
        except Exception: pg.query_selector_all("input")[-1].fill(code)
        time.sleep(1)
        pg.click("button:has-text('Sign in')")
        ok = False
        for i in range(30):
            pg.wait_for_timeout(1000)
            if any(c["name"] == "ory_kratos_session" for c in ctx.cookies()): ok = True; break
            try: body = pg.inner_text("body")
            except Exception: body = ""
            if i > 5 and ("Invalid verification code" in body or "does not exist" in body): break
        print("kratos:", ok, flush=True)
        if ok:
            pg.wait_for_timeout(2000)
            try:
                pg.goto("https://developers.tripo3d.ai/en/keys", wait_until="domcontentloaded", timeout=45000)
                pg.wait_for_timeout(3500)
            except Exception: pass
            ctx.storage_state(path=STATE_OUT)
            st = json.load(open(STATE_OUT))
            has = any(c["name"] == "ory_kratos_session" for c in st.get("cookies", []))
            print("SAVED", STATE_OUT, "kratos:", has, flush=True)
            b.close(); sys.exit(0 if has else 1)
    b.close(); sys.exit(2)
