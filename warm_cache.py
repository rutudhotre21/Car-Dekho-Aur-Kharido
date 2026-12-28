# Run BEFORE your presentation:  python warm_cache.py
# Fetches live data for popular cars + offers and saves it in app.db, so your demo works
# instantly (and even offline / after credits run out). Uses about 1 search per car.
import time, app as A
CARS = ["Maruti Swift", "Maruti Brezza", "Hyundai Creta", "Hyundai Venue", "Tata Nexon", "Tata Punch", "Tata Harrier",
        "Mahindra Thar", "Mahindra XUV700", "Kia Seltos", "Toyota Innova Crysta", "Honda City", "Volkswagen Taigun", "Skoda Slavia"]
A.init_db(); c = A.app.test_client()
c.post("/register", data={"name": "Demo", "email": "demo@demo.com", "password": "demo123", "budget": "1500000", "body_type": "SUV", "fuel": "Petrol", "family_size": "4", "city": "Mumbai"})
c.post("/login", data={"email": "demo@demo.com", "password": "demo123"})
r = c.get("/api/offers?fresh=1").get_json(); print("offers:", len(r.get("offers", [])), r.get("note") or r.get("error") or "live OK")
for n in CARS:
    r = c.get("/api/car?q=" + n.replace(" ", "+")).get_json()
    print(f"{n}: ", r.get("error") or r.get("note") or "live OK"); time.sleep(1)
print("\nDone. Set DEMO_MODE = True in config.py for the presentation.")
