# Run:  python check_key.py     (from the same folder as config.py)
import requests, config

import sys
# Usage:  python check_key.py            -> checks the main key
#         python check_key.py used       -> checks GEMINI_API_KEY_USED   (also: scan, offers)
_names = {"main": "GEMINI_API_KEY", "used": "GEMINI_API_KEY_USED", "scan": "GEMINI_API_KEY_SCAN", "offers": "GEMINI_API_KEY_OFFERS"}
_which = sys.argv[1] if len(sys.argv) > 1 else "main"
KEY = getattr(config, _names.get(_which, "GEMINI_API_KEY"), "") or ""
print("Checking:", _names.get(_which, "GEMINI_API_KEY"))
BASE = "https://generativelanguage.googleapis.com/v1beta"
H = {"x-goog-api-key": KEY}

print("Key length:", len(KEY), "| starts with:", KEY[:4] + "...")
if not KEY or KEY.startswith("paste_"):
    raise SystemExit("FAIL: paste your key into config.py first")

print("\n[1/3] Checking internet to Google...")
try:
    r = requests.get(f"{BASE}/models?pageSize=200", headers=H, timeout=30)
except Exception as e:
    raise SystemExit(f"FAIL: cannot reach Google ({type(e).__name__}). Check internet/VPN/firewall.")

print("[2/3] Checking key... status", r.status_code)
if r.status_code in (400, 401, 403):
    raise SystemExit("FAIL: key rejected -> " + r.text[:300] + "\nCreate a new key at aistudio.google.com/apikey")
if not r.ok:
    raise SystemExit(f"FAIL: {r.status_code} {r.text[:300]}")

names = [m["name"].split("/")[-1] for m in r.json().get("models", [])
         if "generateContent" in m.get("supportedGenerationMethods", [])]
flash = [n for n in names if n.startswith("gemini") and "flash" in n
         and not any(x in n for x in ("lite", "image", "tts", "audio", "live", "embed"))]
print("Key is VALID. Models available:", len(names))
if not flash: raise SystemExit("No flash model found. Models: " + ", ".join(names[:10]))

print("\n[3/3] Sending a test message...")
for model in flash[:5]:
    try:
        r = requests.post(f"{BASE}/models/{model}:generateContent", headers=H, timeout=40,
                          json={"contents": [{"parts": [{"text": "Reply with only the word: working"}]}]})
    except Exception as e:
        print(" ", model, "->", type(e).__name__); continue
    if r.ok:
        print(" ", model, "-> reply:", r.json()["candidates"][0]["content"]["parts"][0]["text"].strip())
        print("\nSUCCESS: API key works with", model)
        break
    print(" ", model, "->", r.status_code, r.text[:120].replace("\n", " "))
else:
    print("\nKey is valid but no model answered (busy/quota). Try again in a minute.")
