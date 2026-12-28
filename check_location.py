# Run:  python check_location.py     (from the same folder as config.py)
import requests, config
KEY = (getattr(config, "GEOAPIFY_API_KEY", "") or "").strip()
if not KEY or KEY.startswith("paste_"): raise SystemExit("No GEOAPIFY_API_KEY in config.py yet (the app will use free OpenStreetMap instead).")
r = requests.get("https://api.geoapify.com/v1/geocode/search", params={"text": "Panvel, Maharashtra", "limit": 1, "format": "json", "apiKey": KEY}, timeout=20)
print("Place search:", r.status_code, "OK" if r.ok else r.text[:150])
if r.ok:
    x = r.json()["results"][0]
    r2 = requests.get("https://api.geoapify.com/v2/places", params={"categories": "commercial.vehicle", "filter": f"circle:{x['lon']},{x['lat']},5000", "limit": 5, "apiKey": KEY}, timeout=20)
    print("Dealers search:", r2.status_code, f"{len(r2.json().get('features', []))} found" if r2.ok else r2.text[:150])
    print("\nSUCCESS: location key works" if r2.ok else "\nKey problem, see message above")
