# Car Dekho Aur Kharido

1. `pip install -r requirements.txt`
2. Copy `config.example.py` to `config.py` and paste your keys (or keep your existing config.py).
3. `python app.py` then open http://127.0.0.1:5000

Flow: Welcome (Get Started) -> Login -> Find Car + EMI -> Car Model/Damage -> Compare (AI pick) -> Dealers & Garages -> Offers -> Profile.

Optional: `python warm_cache.py` before a demo, then set `DEMO_MODE = True` in config.py.

Used cars: /used (live listings + dealers near me), /sell (instant price estimate). Scan: /scan (live camera or upload).
Location key (optional, free): put GEOAPIFY_API_KEY in config.py for the Dealers & Garages page. Check it with: python check_location.py

Admin: open /admin (needs ADMIN_PASSWORD in config.py) to see and call people who sent test-drive / sell requests. Optional Telegram alerts: TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID.
Used cars page tabs: Live listings (web, best with Tavily key), Call dealers near me (needs GEOAPIFY_API_KEY).
