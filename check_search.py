# Run: python check_search.py   - shows exactly WHY live search is blocked
import requests, config
H = {"x-goog-api-key": config.GEMINI_API_KEY}
B = "https://generativelanguage.googleapis.com/v1beta"
m = requests.get(f"{B}/models?pageSize=200", headers=H, timeout=30).json().get("models", [])
names = [x["name"].split("/")[-1] for x in m if "generateContent" in x.get("supportedGenerationMethods", [])]
bad = ("image", "tts", "audio", "live", "embed", "gemma", "robotics", "computer", "omni")
models = [n for n in names if n.startswith("gemini") and ("flash" in n) and not any(b in n for b in bad)][:6]
print("Models:", models, "\n")

def why(r):
    if r.status_code == "TIMEOUT": return r.text
    try:
        e = r.json()["error"]; out = []
        for d in e.get("details", []):
            for v in d.get("violations", []):
                out.append(f"{v.get('quotaMetric','').split('/')[-1]} | {v.get('quotaId','')} | limit={v.get('quotaValue','?')}")
        return "; ".join(out) or e.get("message", "")[:150]
    except Exception:
        return r.text[:150]

def call(model, search):
    body = {"contents": [{"parts": [{"text": "Reply with one word: ok"}]}]}
    if search: body["tools"] = [{"google_search": {}}]
    try:
        return requests.post(f"{B}/models/{model}:generateContent", headers=H, json=body, timeout=30)
    except requests.exceptions.RequestException as e:
        class T: ok = False; status_code = "TIMEOUT"; text = "no answer in 30s (model busy or slow network)"
        return T()

for n in models:
    p, s = call(n, False), call(n, True)
    print(n)
    print("   normal request :", "OK" if p.ok else f"{p.status_code} {why(p)}")
    print("   live search    :", "OK" if s.ok else f"{s.status_code} {why(s)}")