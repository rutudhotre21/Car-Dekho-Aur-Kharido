import os, re, time, json, base64, sqlite3, datetime, threading, hmac
from functools import wraps
from urllib.parse import quote
from flask import Flask, request, session, redirect, url_for, render_template, jsonify, g, flash
from werkzeug.security import generate_password_hash, check_password_hash
import requests
import config  # keys live in config.py

app = Flask(__name__)
app.secret_key = config.SECRET_KEY
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app.db")  # always the same file, whatever folder you run from
GEMINI_KEY = config.GEMINI_API_KEY
GEMINI_MODEL = getattr(config, "GEMINI_MODEL", "") or os.environ.get("GEMINI_MODEL")  # optional; auto-detected if empty
BASE = "https://generativelanguage.googleapis.com/v1beta"
# Separate Gemini keys per feature (each falls back to GEMINI_API_KEY when empty) so one key is not overloaded
KEY_NAMES = {"used": "GEMINI_API_KEY_USED", "scan": "GEMINI_API_KEY_SCAN", "offers": "GEMINI_API_KEY_OFFERS"}
def key_for(purpose="main"):
    k = (getattr(config, KEY_NAMES.get(purpose, ""), "") or "").strip()
    return k if k and not k.startswith("paste_") else GEMINI_KEY
MODEL_LISTS = {}   # one model list per key

# ---------- demo catalog (replace with real DB / dealer API later) ----------
CARS = [
 {"id":1,"name":"Maruti Swift","type":"Hatchback","fuel":"Petrol","price":650000,"mrp":720000,"offer":"10% off + free insurance","mileage":"24 km/l","seats":5},
 {"id":2,"name":"Hyundai Creta","type":"SUV","fuel":"Diesel","price":1350000,"mrp":1480000,"offer":"Rs 50,000 exchange bonus","mileage":"18 km/l","seats":5},
 {"id":3,"name":"Tata Nexon EV","type":"SUV","fuel":"Electric","price":1500000,"mrp":1600000,"offer":"Free home charger","mileage":"300 km/charge","seats":5},
 {"id":4,"name":"Honda City","type":"Sedan","fuel":"Petrol","price":1200000,"mrp":1300000,"offer":"5 yr warranty","mileage":"17 km/l","seats":5},
 {"id":5,"name":"Toyota Innova Crysta","type":"MPV","fuel":"Diesel","price":2000000,"mrp":2150000,"offer":"Free accessories Rs 40,000","mileage":"14 km/l","seats":7},
 {"id":6,"name":"Tata Punch","type":"SUV","fuel":"Petrol","price":700000,"mrp":760000,"offer":"Festive cashback Rs 25,000","mileage":"20 km/l","seats":5},
]
def car_by_id(i): return next((c for c in CARS if c["id"] == i), None)
_E={1:("1197 cc","4 star"),2:("1493 cc","5 star"),3:("Electric motor","5 star"),4:("1498 cc","5 star"),5:("2393 cc","4 star"),6:("1199 cc","5 star")}  # demo data
for c in CARS: c["engine"], c["safety"] = _E[c["id"]]

# ---------- db ----------
def db():
    if "db" not in g:
        g.db = sqlite3.connect(DB); g.db.row_factory = sqlite3.Row
    return g.db
@app.teardown_appcontext
def close_db(e=None):
    d = g.pop("db", None)
    if d: d.close()
def init_db():
    c = sqlite3.connect(DB)
    c.executescript("""
    CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, name TEXT, email TEXT UNIQUE, password TEXT,
        budget INTEGER, body_type TEXT, fuel TEXT, family_size INTEGER, city TEXT);
    CREATE TABLE IF NOT EXISTS enquiries(id INTEGER PRIMARY KEY, user_id INTEGER, car_id INTEGER, phone TEXT, note TEXT);
    CREATE TABLE IF NOT EXISTS cache(k TEXT PRIMARY KEY, ts REAL, v TEXT);
    CREATE TABLE IF NOT EXISTS used_cars(id INTEGER PRIMARY KEY, name TEXT, variant TEXT, brand TEXT, body TEXT, year INTEGER, km INTEGER,
        fuel TEXT, trans TEXT, owner INTEGER, city TEXT, price INTEGER, points INTEGER, phone TEXT, note TEXT);
    CREATE TABLE IF NOT EXISTS sell_requests(id INTEGER PRIMARY KEY, user_id INTEGER, details TEXT, phone TEXT, estimate TEXT);
    """)
    for col in ("phone", "note"):
        try: c.execute(f"ALTER TABLE used_cars ADD COLUMN {col} TEXT")
        except sqlite3.OperationalError: pass
    purge_demo_used(c)
    for t in ("enquiries", "sell_requests"):
        try: c.execute(f"ALTER TABLE {t} ADD COLUMN status TEXT DEFAULT 'new'")
        except sqlite3.OperationalError: pass
    c.commit(); c.close()

def login_required(f):
    @wraps(f)
    def w(*a, **k):
        if "uid" not in session: return redirect(url_for("login"))
        return f(*a, **k)
    return w
def current_user():
    return db().execute("SELECT * FROM users WHERE id=?", (session["uid"],)).fetchone()

# ---------- auth / profile ----------
@app.route("/register", methods=["GET","POST"])
def register():
    if request.method == "POST":
        f = request.form
        try:
            db().execute("INSERT INTO users(name,email,password,budget,body_type,fuel,family_size,city) VALUES(?,?,?,?,?,?,?,?)",
                (f["name"], f["email"], generate_password_hash(f["password"]), f.get("budget") or 0,
                 f.get("body_type"), f.get("fuel"), f.get("family_size") or 1, f.get("city")))
            db().commit()
        except sqlite3.IntegrityError:
            flash("Email already registered"); return redirect(url_for("register"))
        return redirect(url_for("login"))
    return render_template("register.html")

@app.route("/login", methods=["GET","POST"])
def login():
    if request.method == "POST":
        u = db().execute("SELECT * FROM users WHERE email=?", (request.form["email"],)).fetchone()
        if u and check_password_hash(u["password"], request.form["password"]):
            session["uid"] = u["id"]; session["name"] = u["name"]; return redirect(url_for("search_page"))
        flash("Wrong email or password")
    return render_template("login.html")

@app.route("/logout")
def logout():
    session.clear(); return redirect(url_for("login"))

@app.route("/profile", methods=["GET","POST"])
@login_required
def profile():
    if request.method == "POST":
        f = request.form
        db().execute("UPDATE users SET name=?,budget=?,body_type=?,fuel=?,family_size=?,city=? WHERE id=?",
            (f["name"], f["budget"], f["body_type"], f["fuel"], f["family_size"], f["city"], session["uid"]))
        db().commit(); flash("Saved")
    enq = db().execute("SELECT COUNT(*) FROM enquiries WHERE user_id=?", (session["uid"],)).fetchone()[0]
    return render_template("profile.html", u=current_user(), scans=session.get("scans", 0), searches=session.get("searches", 0), enq=enq, **status_info())

# ---------- main pages ----------
@app.route("/")
def home():
    return render_template("landing.html", u=current_user() if "uid" in session else None)

@app.route("/dashboard")
def dashboard(): return redirect(url_for("home"))

@app.route("/scan")
@login_required
def scan(): return render_template("scan.html")

@app.route("/detect")
@app.route("/dent")
@login_required
def old_scan(): return redirect(url_for("scan"))

@app.route("/emi")
@login_required
def emi(): return redirect(url_for("search_page"))

@app.route("/offers")
@login_required
def offers(): return render_template("offers.html", cars=CARS)

@app.route("/compare")
@login_required
def compare():
    return render_template("compare.html", a=request.args.get("a", ""), b=request.args.get("b", ""), cars=CARS)

@app.route("/buy/<int:cid>", methods=["POST"])
@login_required
def buy(cid):
    db().execute("INSERT INTO enquiries(user_id,car_id,phone,note) VALUES(?,?,?,?)",
        (session["uid"], cid, request.form["phone"], request.form.get("note","")))
    db().commit(); flash("Request sent! A dealer will contact you.")
    c = car_by_id(cid)
    return redirect(url_for("search_page", q=c["name"] if c else ""))

@app.route("/dealers")
@login_required
def dealers():
    return render_template("dealers.html", mode=request.args.get("mode","dealer"))

# ---------- Gemini ----------
def load_models(key=None):
    """Ask Google which models this key can use; keep fast 'flash' ones, newest first."""
    key = key or GEMINI_KEY
    if key in MODEL_LISTS: return MODEL_LISTS[key]
    if GEMINI_MODEL:
        MODEL_LISTS[key] = [GEMINI_MODEL]; return MODEL_LISTS[key]
    if not key or key.startswith("paste_"):
        raise RuntimeError("Open config.py, paste your Gemini key in GEMINI_API_KEY, save, and restart the app")
    r = requests.get(f"{BASE}/models?pageSize=200", headers={"x-goog-api-key": key}, timeout=30)
    if not r.ok:
        raise RuntimeError(f"Google rejected the key ({r.status_code}): {r.text[:300]}")
    names = [m["name"].split("/")[-1] for m in r.json().get("models", [])
             if "generateContent" in m.get("supportedGenerationMethods", [])]
    bad = ("image", "tts", "audio", "live", "embed", "thinking", "robotics", "computer", "learnlm", "gemma", "omni")
    good = [n for n in names if n.startswith("gemini") and "flash" in n and not any(x in n for x in bad)]
    def sort_key(n):
        v = re.search(r"gemini-(\d+(?:\.\d+)?)", n)
        return ("preview" not in n and "exp" not in n, "lite" not in n, float(v.group(1)) if v else 0)
    good.sort(key=sort_key, reverse=True)
    if not good: raise RuntimeError("No usable Gemini model found. Models: " + ", ".join(names[:15]))
    MODEL_LISTS[key] = good
    print("Gemini models to try:", good[:4])
    return good

CACHE = {}
def cached(key, fn, ttl=1800):
    v = CACHE.get(key)
    if v and time.time() - v[0] < ttl: return v[1]
    d = fn(); CACHE[key] = (time.time(), d); return d

def extract_json(txt):
    m = re.search(r"\{.*\}|\[.*\]", txt, re.S)
    return json.loads(m.group(0))

EXHAUSTED = {}       # (key, model) -> time after which we try this model again
SEARCH_BLOCKED = {}  # key -> time until Google-Search grounding is skipped (its quota ran out)
def ask_gemini(parts, search=False, purpose="main"):
    """search=True -> Gemini uses live Google Search; returns (data, sources).
    purpose picks which API key is used: main | used | scan | offers.
    Free keys allow only a few requests per DAY per model, so we rotate through every model and skip empty ones."""
    body = {"contents": [{"parts": parts}]}
    if search: body["tools"] = [{"google_search": {}}]
    else: body["generationConfig"] = {"responseMimeType": "application/json"}
    key = key_for(purpose); models = load_models(key); now = time.time()
    if search and now < SEARCH_BLOCKED.get(key, 0):
        raise RuntimeError("Gemini 429: Google Search quota reached, skipping search for a while")
    order = [m for m in models if EXHAUSTED.get((key, m), 0) <= now]
    if not order:
        raise RuntimeError("Gemini 429: every model has reached its free limit for now (daily limits reset at about 1:30 PM IST)")
    last, search_429 = "unknown error", 0
    for model in order[:8]:
        for attempt in range(2):
            try:
                r = requests.post(f"{BASE}/models/{model}:generateContent", json=body,
                                  headers={"x-goog-api-key": key}, timeout=75 if search else 40)
            except requests.exceptions.RequestException as e:
                last = f"{model}: {type(e).__name__}"; break
            if r.ok:
                try:
                    cand = r.json()["candidates"][0]
                    data = extract_json("".join(p.get("text", "") for p in cand["content"]["parts"]))
                    if models[0] != model:
                        models.remove(model); models.insert(0, model)
                    if not search: return data
                    chunks = cand.get("groundingMetadata", {}).get("groundingChunks", [])
                    src = [{"title": c["web"].get("title", ""), "url": c["web"]["uri"]} for c in chunks if "web" in c]
                    return data, src[:6]
                except Exception as e:
                    last = f"{model}: bad reply ({e})"; break
            last = f"{model}: {r.status_code} {r.text[:200]}"
            if r.status_code in (500, 503):
                time.sleep(2 * (attempt + 1)); continue
            if r.status_code == 429:
                day = "perday" in r.text.lower().replace(" ", "").replace("_", "")
                if search: search_429 += 1          # search quota is separate: do not block normal calls
                else: EXHAUSTED[(key, model)] = time.time() + (2 * 3600 if day else 65)
            elif r.status_code == 404 and model in models and len(models) > 1:
                models.remove(model)
            break
    if search and search_429 >= 2: SEARCH_BLOCKED[key] = time.time() + 1800
    raise RuntimeError("Gemini is busy or unavailable, please try again in a minute. Last error -> " + last)

def friendly(e):
    """Plain-language message for visitors. The real error is printed in your terminal for you."""
    m = str(e); print("ERROR:", m); low = m.lower()
    if "429" in m or "busy" in low or "quota" in low or "limit" in low:
        return "We are getting a lot of requests right now. Please try again in a few minutes."
    if "paste your gemini key" in low or "rejected the key" in low or "api key" in low:
        return "This feature is not available right now. Please try again later."
    return "Something went wrong. Please try again."

NOTE_OLD = "We could not check the latest prices right now, so this information may be out of date. Please confirm with the dealer."

def today(): return datetime.date.today().strftime("%d %B %Y")

TAVILY_KEY = getattr(config, "TAVILY_API_KEY", "")
CAR_SITES = ["cardekho.com", "carwale.com", "zigwheels.com", "autocarindia.com", "cars24.com"]

def usage_key(): return "usage:" + time.strftime("%Y-%m")
def get_usage():
    c = sqlite3.connect(DB)
    try: row = c.execute("SELECT v FROM cache WHERE k=?", (usage_key(),)).fetchone()
    except sqlite3.OperationalError: row = None
    c.close(); return json.loads(row[0])[0] if row else 0
def bump_usage():
    try:
        c = sqlite3.connect(DB)
        c.execute("INSERT OR REPLACE INTO cache VALUES(?,?,?)", (usage_key(), time.time(), json.dumps([get_usage() + 1, [], ""]))); c.commit(); c.close()
    except Exception: pass

def tavily(query, domains=None, n=6):
    """Live web results (title, url, text) from any public site via Tavily."""
    body = {"query": query, "search_depth": "basic", "max_results": n}
    if domains: body["include_domains"] = domains
    r = requests.post("https://api.tavily.com/search", headers={"Authorization": "Bearer " + TAVILY_KEY}, json=body, timeout=30)
    if not r.ok: raise RuntimeError(f"Tavily {r.status_code}: {r.text[:150]}")
    bump_usage()
    return [{"title": x.get("title", ""), "url": x["url"], "text": x.get("content", "")[:800]} for x in r.json().get("results", [])]

def cache_get(k):
    """Saved live results survive restarts (stored in app.db)."""
    c = sqlite3.connect(DB)
    try: row = c.execute("SELECT ts,v FROM cache WHERE k=?", (k,)).fetchone()
    except sqlite3.OperationalError: row = None
    c.close()
    if not row: return None
    d, src, note = json.loads(row[1]); return (row[0], (d, src, note))
def cache_set(k, res):
    c = sqlite3.connect(DB)
    c.execute("INSERT OR REPLACE INTO cache VALUES(?,?,?)", (k, time.time(), json.dumps(res))); c.commit(); c.close()

def live(prompt, key, ttl=1800, fresh=False, query=None, domains=None, purpose="main"):
    """Order: saved result -> Tavily web results + Gemini -> Gemini Google Search -> last SAVED live data -> AI knowledge (warned).
    config.DEMO_MODE = True serves saved results only, using zero credits."""
    v = cache_get(key)
    if v and getattr(config, "DEMO_MODE", False): return v[1]
    if v and not fresh and time.time() - v[0] < ttl: return v[1]
    saved = time.strftime("%d %b %Y", time.localtime(v[0])) if v else ""
    stale = lambda why: (v[1][0], v[1][1], f"We could not check the latest prices just now. Showing the details we saved on {saved}.")
    terr = ""
    if TAVILY_KEY and query:
        try:
            web = tavily(query, domains)
            if web:
                p = prompt.replace("If live search is unavailable, always use an empty list for current_offers.", "")
                p += "\n\nIGNORE any instruction to use Google Search. Use ONLY these live web results (fetched today) and never invent facts; leave fields empty if the results do not say:\n" + json.dumps(web)
                d = ask_gemini([{"text": p}], purpose=purpose)
                res = (d, [{"title": w["title"], "url": w["url"]} for w in web[:6]], ""); cache_set(key, res); return res
            terr = "Tavily returned no results"
        except Exception as e:
            terr = str(e)[:200]
        if v: return stale("web search failed: " + terr)
    try:
        d, src = ask_gemini([{"text": prompt}], True, purpose=purpose)
        res = (d, src, ""); cache_set(key, res); return res
    except RuntimeError as e:
        if v: return stale("quota reached")
        if "429" not in str(e): raise
        if terr: print("Tavily problem:", terr)
        d = ask_gemini([{"text": prompt + "\nLive web search is unavailable now: answer from your own knowledge and write 'Not recently checked, may be out of date' in as_of."}], purpose=purpose)
        return (d, [], NOTE_OLD)

def month_year(): return datetime.date.today().strftime("%B %Y")

@app.route("/api/analyze", methods=["POST"])
@login_required
def analyze():
    """Camera or uploaded photo -> car identification + dent check + repair advice."""
    file = request.files.get("image")
    if not file: return jsonify(error="No image"), 400
    session["scans"] = session.get("scans", 0) + 1
    data = base64.standard_b64encode(file.read()).decode()
    media = file.mimetype if file.mimetype in ("image/jpeg","image/png","image/webp") else "image/jpeg"
    prompt = """Look at this car photo. Reply ONLY with JSON:
{"is_car":true,"make":"","model":"","year_range":"","body_type":"",
 "dents":[{"location":"","severity":"minor|moderate|severe"}],
 "overall_damage":"none|minor|moderate|severe",
 "repair_solution":"short practical advice (PDR, repaint, panel replacement etc.)",
 "estimated_repair_cost_inr":"range","garage_type_needed":"e.g. denting-painting shop"}
If not a car set is_car false."""
    try:
        out = ask_gemini([{"inline_data": {"mime_type": media, "data": data}},
                          {"text": prompt}], purpose="scan")
        return jsonify(out)
    except Exception as e:
        return jsonify(error=friendly(e)), 500

@app.route("/search")
@login_required
def search_page():
    return render_template("search.html", q=request.args.get("q", ""), tab=request.args.get("tab", "search"), a=request.args.get("a", ""), b=request.args.get("b", ""))

@app.route("/api/car")
@login_required
def api_car():
    """Live details + current offers for ANY car, from Google Search via Gemini."""
    q = request.args.get("q", "").strip()[:80]
    if not q: return jsonify(error="Type a car name"), 400
    city = current_user()["city"] or "Mumbai"
    prompt = f"""Today is {today()}. Use Google Search to find CURRENT information for the car "{q}" sold in India (city: {city}).
Reply ONLY with JSON (no markdown):
{{"found":true,"name":"","brand":"","body_type":"","tagline":"","price_range":"Rs x - Rs y ex-showroom","price_min_inr":0,
"variants":[{{"name":"","price":"","fuel":"","transmission":""}}],
"engine":"","power":"","mileage":"","fuel_types":"","transmission":"","seats":"","boot_space":"","safety_rating":"",
"key_features":[""],"pros":[""],"cons":[""],
"current_offers":[{{"title":"","detail":"","valid_till":""}}],"rivals":[""],"as_of":"date of the info"}}
Max 6 variants, 6 features, 4 pros, 4 cons, 4 rivals. If live search is unavailable, always use an empty list for current_offers. Only include offers you actually found on the web today; otherwise use an empty list. If "{q}" is not a real car set found false."""
    try:
        session["searches"] = session.get("searches", 0) + 1
        data, src, note = live(prompt, "car:" + q.lower() + city, query=f"{q} price variants offers discount India {month_year()}", domains=CAR_SITES)
        return jsonify(car=data, sources=src, note=note)
    except Exception as e:
        return jsonify(error=friendly(e)), 500

@app.route("/api/offers")
@login_required
def api_offers():
    city = current_user()["city"] or "India"
    prompt = f"""Today is {today()}. Use Google Search to find the best CURRENT car offers, discounts and festive deals available in {city}, India right now. Cover different brands (max 2 offers per brand).
Reply ONLY with JSON: {{"offers":[{{"car":"","offer":"","discount":"","valid_till":""}}]}} with up to 8 real offers."""
    try:
        data, src, note = live(prompt, "offers:" + city, 1800, fresh=bool(request.args.get("fresh")), query=f"car offers discounts {city} {month_year()}", domains=CAR_SITES + ["rushlane.com"], purpose="offers")
        if note == NOTE_OLD:   # never show unchecked offers
            data = {"offers": []}
            note = "We could not load today's offers right now. Please try again later."
        ts = cache_get("offers:" + city)
        when = datetime.datetime.fromtimestamp(ts[0] if ts else time.time()).strftime("%d %b, %H:%M")
        return jsonify(offers=data.get("offers", []), sources=src, note=note, updated=when)
    except Exception as e:
        return jsonify(error=friendly(e)), 500

@app.route("/api/compare_ai", methods=["POST"])
@login_required
def compare_ai():
    """AI suggestion: which of the two compared cars is the better buy for THIS user."""
    d = request.get_json(silent=True) or {}
    a, b = d.get("a"), d.get("b")
    if not isinstance(a, dict) or not isinstance(b, dict): return jsonify(error="Two cars are needed"), 400
    u = current_user()
    keys = ("name", "price_range", "engine", "power", "mileage", "fuel_types", "transmission", "seats", "boot_space", "safety_rating", "key_features", "pros", "cons", "current_offers")
    slim = lambda c: json.dumps({k: c.get(k) for k in keys})[:3000]
    prompt = f"""A buyer in {u['city'] or 'India'} has budget Rs {u['budget']}, prefers {u['body_type']}, fuel {u['fuel']}, family size {u['family_size']}.
Compare these two cars using ONLY the data below and pick the better buy for this buyer. Be honest and specific.
Car A: {slim(a)}
Car B: {slim(b)}
Reply ONLY with JSON: {{"winner":"exact car name, or Tie","reason":"2-3 sentences","a_best_for":"short phrase","b_best_for":"short phrase","watch_out":"one short caveat"}}"""
    try:
        return jsonify(ask_gemini([{"text": prompt}]))
    except Exception as e:
        return jsonify(error=friendly(e)), 500

@app.route("/api/notifications")
@login_required
def notifications():
    """Bell panel. Built only from data we already have (saved offers, enquiries, profile): costs no API credits."""
    u = current_user(); items = []
    v = cache_get("offers:" + (u["city"] or "India"))
    for o in ((v[1][0] or {}).get("offers") or [])[:3] if v else []:
        car = o.get("car", "")
        items.append(dict(id="offer:" + car + o.get("offer", "")[:24], kind="offer", link="/search?q=" + quote(car),
                          title=(car + ": " + o.get("discount", "")).strip(": "), text=o.get("offer", "")))
    for r in db().execute("SELECT id,car_id,note FROM enquiries WHERE user_id=? ORDER BY id DESC LIMIT 3", (session["uid"],)).fetchall():
        c = car_by_id(r["car_id"]); name = c["name"] if c else (r["note"] or "").split(":")[0] or "your car"
        items.append(dict(id="enq:%d" % r["id"], kind="request", link="/search?q=" + quote(name), title="Request sent: " + name, text="A dealer will contact you soon."))
    if not u["budget"] or not u["city"]:
        items.append(dict(id="tip:profile", kind="tip", link="/profile", title="Complete your profile", text="Add budget and city for better suggestions and offers."))
    if not v:
        items.append(dict(id="tip:offers", kind="info", link="/offers", title="Check today's offers", text="Open Offers to load the latest discounts in your city."))
    items.append(dict(id="tip:detect", kind="info", link="/scan", title="Spotted a car you like?", text="Upload a photo to find its model and check for damage."))
    return jsonify(items=items)

@app.route("/api/recommend", methods=["POST"])
@login_required
def recommend():
    """AI suggests best cars (any car on the market) for this user's profile."""
    u = current_user()
    prompt = f"""Today is {today()}. Use Google Search. A user in {u['city']}, India has budget Rs {u['budget']}, prefers {u['body_type']}, fuel {u['fuel']}, family size {u['family_size']}.
Suggest the 3 best cars currently on sale in India for them. Reply ONLY JSON: {{"picks":[{{"name":"","approx_price":"","reason":"one line"}}]}}"""
    try:
        data, _, _ = live(prompt, f"reco:{u['id']}:{u['budget']}:{u['body_type']}:{u['fuel']}", query=f"best {u['body_type']} {u['fuel']} cars India under {u['budget']} rupees {month_year()}", domains=CAR_SITES)
        return jsonify(data)
    except Exception as e:
        return jsonify(error=friendly(e)), 500

@app.route("/buy", methods=["POST"])
@login_required
def buy_any():
    db().execute("INSERT INTO enquiries(user_id,car_id,phone,note) VALUES(?,?,?,?)",
        (session["uid"], 0, request.form["phone"], request.form["name"] + ": " + request.form.get("note", "")))
    db().commit(); notify(f"New PURCHASE request\nUser: {session.get('name')}\nPhone: {request.form['phone']}\nCar: {request.form['name']}")
    flash("Request sent! A dealer will contact you.")
    return redirect(url_for("search_page", q=request.form["name"]))

# ---------- used cars (Spinny / CARS24 style) ----------
# Demo cars that older versions created. They are removed automatically so only REAL cars remain.
OLD_DEMO_CARS = [("Maruti Swift","VXI",2021,28000,545000),("Hyundai Creta","SX",2020,42000,1180000),("Honda City","ZX",2019,51000,895000),
 ("Tata Nexon","XZ Plus",2021,33000,925000),("Toyota Innova Crysta","GX",2018,89000,1595000),("Hyundai i20","Asta",2022,18000,815000),
 ("Maruti Baleno","Delta",2020,36000,585000),("Mahindra XUV700","AX7",2022,24000,1850000),("Kia Seltos","HTX",2021,39000,1090000),
 ("Maruti Brezza","ZXI",2022,21000,1060000),("Tata Punch","Adventure",2022,15000,640000),("Skoda Slavia","Style",2022,27000,1245000),
 ("Maruti Wagon R","LXI",2019,47000,345000),("Mahindra Thar","LX",2021,41000,1385000)]
def purge_demo_used(c):
    for n, v, y, k, p in OLD_DEMO_CARS:   # points>0 marks the old demo rows; cars you add yourself are never touched
        c.execute("DELETE FROM used_cars WHERE name=? AND variant=? AND year=? AND km=? AND price=? AND points>0", (n, v, y, k, p))

def phone_links(raw):
    """-> (number for tel: link, number for WhatsApp) or ('', '')"""
    first = re.split(r"[;,/]", str(raw or ""))[0]
    t = re.sub(r"[^\d+]", "", first); d = re.sub(r"\D", "", t)
    if len(d) < 8: return "", ""
    if len(d) == 10: d = "91" + d
    elif len(d) == 11 and d[0] == "0": d = "91" + d[1:]
    return t, d

@app.route("/used")
@login_required
def used_cars():
    return render_template("used.html")

@app.route("/api/used")
@login_required
def api_used():
    a = request.args; w, p = ["1=1"], []
    for col, k in (("brand", "brand"), ("fuel", "fuel"), ("body", "body"), ("trans", "trans"), ("city", "city")):
        v = a.get(k, "").strip()
        if v: w.append(col + "=?"); p.append(v)
    for col, op, k in (("price", "<=", "max_price"), ("km", "<=", "max_km"), ("year", ">=", "min_year"), ("owner", "<=", "max_owner")):
        v = a.get(k, "").strip()
        if v.isdigit(): w.append(col + op + "?"); p.append(int(v))
    q = a.get("q", "").strip()[:40]
    if q: w.append("(name LIKE ? OR variant LIKE ?)"); p += ["%" + q + "%"] * 2
    order = {"low": "price ASC", "high": "price DESC", "new": "year DESC, km ASC", "km": "km ASC"}.get(a.get("sort"), "id ASC")
    d = db()
    rows = d.execute("SELECT * FROM used_cars WHERE " + " AND ".join(w) + " ORDER BY " + order, p).fetchall()
    return jsonify(cars=[dict(r) for r in rows],
                   brands=[r[0] for r in d.execute("SELECT DISTINCT brand FROM used_cars ORDER BY brand")],
                   cities=[r[0] for r in d.execute("SELECT DISTINCT city FROM used_cars ORDER BY city")])

@app.route("/used/<int:cid>")
@login_required
def used_detail(cid):
    car = db().execute("SELECT * FROM used_cars WHERE id=?", (cid,)).fetchone()
    if not car: return redirect(url_for("used_cars"))
    tel, wa = phone_links(car["phone"])
    return render_template("used_detail.html", c=car, tel=tel, wa=wa)

@app.route("/used/<int:cid>/book", methods=["POST"])
@login_required
def used_book(cid):
    car = db().execute("SELECT * FROM used_cars WHERE id=?", (cid,)).fetchone()
    if not car: return redirect(url_for("used_cars"))
    f = request.form
    note = f"{car['year']} {car['name']} {car['variant']}: {f.get('kind', 'Test drive')} on {f.get('date', '')} {f.get('slot', '')} ({car['city']})"
    db().execute("INSERT INTO enquiries(user_id,car_id,phone,note) VALUES(?,?,?,?)", (session["uid"], 0, f["phone"], note))
    db().commit(); notify(f"New TEST DRIVE request\nUser: {session.get('name')}\nPhone: {f['phone']}\n{note}")
    flash("Request received! Our team will call you to confirm the slot.")
    return redirect(url_for("used_detail", cid=cid))

@app.route("/sell")
@login_required
def sell():
    return render_template("sell.html", u=current_user())

@app.route("/api/valuation", methods=["POST"])
@login_required
def valuation():
    """Instant price estimate for the user's own car. Uses the separate 'used' Gemini key."""
    d = request.get_json(silent=True) or {}
    try:
        year = int(d.get("year")); km = int(d.get("km")); owner = int(d.get("owner", 1))
    except (TypeError, ValueError):
        return jsonify(error="Please enter a valid year and kilometres driven"), 400
    if not (1995 <= year <= datetime.date.today().year) or not (0 <= km <= 1000000):
        return jsonify(error="Year or kilometres look wrong, please check"), 400
    clean = lambda k, n=60: str(d.get(k, ""))[:n].replace("\n", " ").strip()
    model, fuel, trans, city, cond = clean("model"), clean("fuel", 12), clean("trans", 12), clean("city", 40) or "Mumbai", clean("condition", 12)
    if not model: return jsonify(error="Please enter the car make and model"), 400
    ck = f"val:{model.lower()}:{year}:{km // 5000}:{owner}:{fuel}:{trans}:{city.lower()}:{cond}"
    prompt = f"""Today is {today()}. Estimate the fair used-car resale value in India for this car, as a dealer would pay in {city}.
Car: {model}, year {year}, {km} km driven, {owner} owner(s), fuel {fuel}, transmission {trans}, condition {cond}.
Reply ONLY with JSON: {{"estimate_low":0,"estimate_high":0,"best_price":0,"factors":["short reason"],"tip":"one short tip to get a better price"}}
All prices are whole numbers in Indian rupees. Max 4 factors. Be realistic, not optimistic."""
    try:
        res = cached(ck, lambda: ask_gemini([{"text": prompt}], purpose="used"), ttl=6 * 3600)
        if not isinstance(res, dict) or not res.get("estimate_low"): raise RuntimeError("No estimate returned")
        return jsonify(res)
    except Exception as e:
        return jsonify(error=friendly(e)), 500

@app.route("/sell/request", methods=["POST"])
@login_required
def sell_request():
    f = request.form
    db().execute("INSERT INTO sell_requests(user_id,details,phone,estimate) VALUES(?,?,?,?)",
                 (session["uid"], f.get("details", "")[:300], f["phone"], f.get("estimate", "")[:100]))
    db().commit(); notify(f"New SELL-CAR inspection request\nUser: {session.get('name')}\nPhone: {f['phone']}\n{f.get('details', '')[:200]}\nEstimate: {f.get('estimate', '')}")
    flash("Inspection request received! We will call you to confirm the time and final offer.")
    return redirect(url_for("sell"))

# ---------- location (Geoapify: ONE free key for place search + dealers/garages) ----------
GEO_KEY = (getattr(config, "GEOAPIFY_API_KEY", "") or "").strip()
if GEO_KEY.startswith("paste_"): GEO_KEY = ""
GEO_CACHE = {}
def geo_cached(k, fn, ttl=3600):
    v = GEO_CACHE.get(k)
    if v and time.time() - v[0] < ttl: return v[1]
    d = fn(); GEO_CACHE[k] = (time.time(), d); return d

@app.route("/api/geo/search")
@login_required
def geo_search():
    """Text -> coordinates. {fallback:true} tells the page to use the free OpenStreetMap search instead."""
    q = request.args.get("q", "").strip()[:100]
    if not q: return jsonify(error="Type a place"), 400
    if not GEO_KEY: return jsonify(fallback=True)
    def go():
        r = requests.get("https://api.geoapify.com/v1/geocode/search", timeout=15,
                         params={"text": q, "limit": 1, "format": "json", "apiKey": GEO_KEY})
        if not r.ok: raise RuntimeError(r.status_code)
        j = r.json(); res = j.get("results") or []
        if res: return {"lat": res[0]["lat"], "lon": res[0]["lon"]}
        f = (j.get("features") or [])
        if f: return {"lat": f[0]["properties"]["lat"], "lon": f[0]["properties"]["lon"]}
        return {"error": "Location not found"}
    try: return jsonify(geo_cached("s:" + q.lower(), go))
    except Exception: return jsonify(fallback=True)

@app.route("/api/geo/places")
@login_required
def geo_places():
    """Car dealers / garages within 5 km. {fallback:true} -> page uses free OpenStreetMap Overpass."""
    try:
        la = float(request.args["lat"]); lo = float(request.args["lon"])
        assert -90 <= la <= 90 and -180 <= lo <= 180
    except Exception:
        return jsonify(error="Bad location"), 400
    mode = "garage" if request.args.get("mode") == "garage" else "dealer"
    if not GEO_KEY: return jsonify(fallback=True)
    cat = "service.vehicle.repair" if mode == "garage" else "commercial.vehicle"
    def go():
        r = requests.get("https://api.geoapify.com/v2/places", timeout=20, params={
            "categories": cat, "filter": f"circle:{lo},{la},5000", "bias": f"proximity:{lo},{la}",
            "limit": 40, "apiKey": GEO_KEY})
        if not r.ok: raise RuntimeError(r.status_code)
        out = []
        for f in r.json().get("features", []):
            p = f.get("properties", {})
            if p.get("lat") is None or p.get("lon") is None: continue
            ph = (p.get("contact") or {}).get("phone") or ((p.get("datasource") or {}).get("raw") or {}).get("phone") or ""
            out.append({"n": p.get("name") or "Unnamed", "la": p["lat"], "lo": p["lon"], "ph": ph})
        return {"places": out}
    try: return jsonify(geo_cached(f"p:{mode}:{round(la, 3)}:{round(lo, 3)}", go))
    except Exception: return jsonify(fallback=True)

# ---------- alerts + admin ----------
def notify(text):
    """Optional Telegram alert to the owner. Needs TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in config.py."""
    tok = (getattr(config, "TELEGRAM_BOT_TOKEN", "") or "").strip(); chat = str(getattr(config, "TELEGRAM_CHAT_ID", "") or "").strip()
    if not tok or not chat or tok.startswith("paste_"): return
    def send():
        try: requests.post(f"https://api.telegram.org/bot{tok}/sendMessage", json={"chat_id": chat, "text": text[:3500]}, timeout=10)
        except Exception: pass
    threading.Thread(target=send, daemon=True).start()

def admin_ok(): return session.get("admin") is True

@app.route("/admin", methods=["GET", "POST"])
def admin():
    pw = (getattr(config, "ADMIN_PASSWORD", "") or "")
    if not pw or pw.startswith("paste_"): return render_template("admin.html", mode="disabled")
    if request.method == "POST":
        if hmac.compare_digest(request.form.get("password", "").encode(), pw.encode()): session["admin"] = True
        else: flash("Wrong password")
        return redirect(url_for("admin"))
    if not admin_ok(): return render_template("admin.html", mode="login")
    d = db()
    enq = []
    for r in d.execute("SELECT e.id,e.car_id,e.phone,e.note,e.status,u.name,u.email,u.city FROM enquiries e LEFT JOIN users u ON u.id=e.user_id ORDER BY e.id DESC LIMIT 300"):
        c = car_by_id(r["car_id"]); enq.append(dict(r, what=r["note"] or (c["name"] if c else "")))
    cars = d.execute("SELECT * FROM used_cars ORDER BY id DESC").fetchall()
    sells = [dict(r) for r in d.execute("SELECT s.id,s.details,s.phone,s.estimate,s.status,u.name,u.email FROM sell_requests s LEFT JOIN users u ON u.id=s.user_id ORDER BY s.id DESC LIMIT 300")]
    return render_template("admin.html", mode="list", enq=enq, sells=sells, cars=cars, pending=sum(1 for x in enq + sells if (x["status"] or "new") == "new"), **status_info())

@app.route("/admin/mark", methods=["POST"])
def admin_mark():
    if not admin_ok(): return redirect(url_for("admin"))
    table = {"enq": "enquiries", "sell": "sell_requests"}.get(request.form.get("t"))
    if table and request.form.get("id", "").isdigit():
        d = db(); row = d.execute(f"SELECT status FROM {table} WHERE id=?", (int(request.form["id"]),)).fetchone()
        if row:
            d.execute(f"UPDATE {table} SET status=? WHERE id=?", ("new" if (row["status"] or "new") == "called" else "called", int(request.form["id"]))); d.commit()
    return redirect(url_for("admin"))

@app.route("/admin/car/add", methods=["POST"])
def admin_car_add():
    if not admin_ok(): return redirect(url_for("admin"))
    f = request.form
    try:
        year, km, price, owner = int(f["year"]), int(f["km"]), int(f["price"]), int(f.get("owner", 1))
    except (KeyError, ValueError):
        flash("Please fill year, kms driven and price with numbers only"); return redirect(url_for("admin"))
    name = f.get("name", "").strip()[:60]
    if not name or price <= 0 or not (1995 <= year <= datetime.date.today().year + 1):
        flash("Please check the car name, year and price"); return redirect(url_for("admin"))
    pick = lambda k, ok, d: f.get(k) if f.get(k) in ok else d
    db().execute("INSERT INTO used_cars(name,variant,brand,body,year,km,fuel,trans,owner,city,price,points,phone,note) VALUES(?,?,?,?,?,?,?,?,?,?,?,0,?,?)",
        (name, f.get("variant", "").strip()[:40], name.split()[0], pick("body", ("Hatchback", "Sedan", "SUV", "MPV"), "Hatchback"), year, max(km, 0),
         pick("fuel", ("Petrol", "Diesel", "CNG", "Electric"), "Petrol"), pick("trans", ("Manual", "Automatic"), "Manual"),
         max(1, min(owner, 9)), f.get("city", "").strip()[:40], price, f.get("phone", "").strip()[:20], f.get("note", "").strip()[:500]))
    db().commit(); flash("Car added to Used Cars")
    return redirect(url_for("admin"))

@app.route("/admin/car/delete", methods=["POST"])
def admin_car_delete():
    if not admin_ok(): return redirect(url_for("admin"))
    if request.form.get("id", "").isdigit():
        db().execute("DELETE FROM used_cars WHERE id=?", (int(request.form["id"]),)); db().commit()
    return redirect(url_for("admin"))

@app.route("/admin/logout")
def admin_logout():
    session.pop("admin", None); return redirect(url_for("home"))

# ---------- live used-car listings from the web ----------
USED_SITES = ["cars24.com", "spinny.com", "cardekho.com", "carwale.com", "olx.in", "droom.in"]
@app.route("/api/used_live")
@login_required
def used_live():
    """Real listings found on public car sites (Tavily web results -> Gemini extracts). Only listings whose link was in the web results are shown."""
    q = request.args.get("q", "").strip()[:60]
    city = request.args.get("city", "").strip()[:40] or (current_user()["city"] or "Mumbai")
    if not q: return jsonify(error="Type a car name, e.g. Hyundai Creta"), 400
    prompt = f"""Today is {today()}. Extract real USED car listings for "{q}" in or near {city}, India, from the web results.
Reply ONLY with JSON: {{"listings":[{{"title":"","year":"","km":"","price":"","city":"","site":"","url":""}}]}} (max 8).
Use ONLY facts written in the results. Copy url exactly from a result. Leave a field empty if unknown. If there are no real listings, return an empty list."""
    try:
        data, src, note = live(prompt, f"usedlive:{q.lower()}:{city.lower()}", 6 * 3600,
                               query=f"used {q} for sale {city} price km driven", domains=USED_SITES)
        allowed = {x["url"] for x in src}
        out = []
        for it in (data.get("listings") or []):
            u = str(it.get("url", ""))
            if u in allowed and u.startswith(("http://", "https://")):
                out.append({k: str(it.get(k, ""))[:120] for k in ("title", "year", "km", "price", "city", "site", "url")})
        return jsonify(listings=out, sources=src, note=note, web=bool(TAVILY_KEY))
    except Exception as e:
        return jsonify(error=friendly(e)), 500

def status_info():
    used = get_usage(); limit = getattr(config, "TAVILY_MONTHLY_LIMIT", 1000)
    c = sqlite3.connect(DB)
    saved = c.execute("SELECT COUNT(*) FROM cache WHERE k LIKE 'car:%' OR k LIKE 'offers:%'").fetchone()[0]; c.close()
    return dict(used=used, limit=limit, left=max(limit - used, 0), pct=min(100, round(used * 100 / limit)), month=time.strftime("%B %Y"),
        saved=saved, demo=getattr(config, "DEMO_MODE", False), tavily_on=bool(TAVILY_KEY), gemini_on=bool(GEMINI_KEY) and not GEMINI_KEY.startswith("paste_"),
        geo_on=bool(GEO_KEY), key_used=key_for("used") != GEMINI_KEY, key_scan=key_for("scan") != GEMINI_KEY, key_offers=key_for("offers") != GEMINI_KEY)

@app.route("/status")
@login_required
def status(): return redirect(url_for("profile"))

if __name__ == "__main__":
    init_db()
    app.run(debug=True)