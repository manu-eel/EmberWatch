"""EmberWatch East Africa: wildfire + air quality intelligence.

Real data sources (no synthetic values anywhere):
  - NASA FIRMS VIIRS active fires  (satellite, needs free FIRMS_MAP_KEY)
  - Open-Meteo / Copernicus CAMS   (satellite-assimilated PM2.5, AQI, dust, AOD, 72h forecast)
  - Open-Meteo weather             (temperature, humidity, wind, 7-day rainfall)
  - OpenAQ v3 ground sensors       (optional, set OPENAQ_KEY)
"""
import csv, io, math, os, time
from concurrent.futures import ThreadPoolExecutor
import requests
from flask import Flask, jsonify, render_template, request

app = Flask(__name__)
FIRMS_KEY = os.getenv("FIRMS_MAP_KEY", "")
OPENAQ_KEY = os.getenv("OPENAQ_KEY", "")
BBOX = "22,-12,52,15"  # west,south,east,north
TTL = 1800  # seconds; keeps us polite to free APIs
_cache = {}

CITIES = [
    ("Nairobi", "KE", -1.286, 36.817), ("Mombasa", "KE", -4.043, 39.668),
    ("Kisumu", "KE", -0.092, 34.768), ("Nakuru", "KE", -0.303, 36.080),
    ("Eldoret", "KE", 0.514, 35.270), ("Kampala", "UG", 0.348, 32.582),
    ("Gulu", "UG", 2.774, 32.299), ("Dar es Salaam", "TZ", -6.792, 39.208),
    ("Dodoma", "TZ", -6.163, 35.754), ("Arusha", "TZ", -3.387, 36.683),
    ("Mwanza", "TZ", -2.517, 32.900), ("Kigali", "RW", -1.944, 30.062),
    ("Bujumbura", "BI", -3.383, 29.361), ("Addis Ababa", "ET", 9.030, 38.740),
    ("Juba", "SS", 4.859, 31.571), ("Mogadishu", "SO", 2.047, 45.318),
    ("Lubumbashi", "CD", -11.664, 27.479), ("Goma", "CD", -1.679, 29.222),
]


def cached(key, fn):
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < TTL:
        return hit[1]
    try:
        val = fn()
    except Exception:
        if hit:  # upstream failed: keep serving the last good data and retry in ~2 minutes
            _cache[key] = (time.time() - TTL + 120, hit[1])
            return {**hit[1], "stale": True}
        raise
    _cache[key] = (time.time(), val)
    return val


def get_json(url, params):
    """GET with backoff: free APIs sometimes answer 429/5xx on shared cloud IPs."""
    for wait in (0, 3, 8, 15):
        time.sleep(wait)
        r = requests.get(url, params=params, timeout=30)
        if r.status_code not in (429, 502, 503):
            break
    r.raise_for_status()
    return r.json()


def clamp(x, lo=0.0, hi=1.0):
    return max(lo, min(hi, x))


def haversine(a, b, c, d):
    p1, p2 = math.radians(a), math.radians(c)
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(d - b) / 2) ** 2
    return 12742 * math.asin(math.sqrt(h))


def bearing(a, b, c, d):
    p1, p2, dl = math.radians(a), math.radians(c), math.radians(d - b)
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(y, x)) + 360) % 360


def angle_diff(a, b):
    return abs((a - b + 180) % 360 - 180)


def fetch_air():
    return get_json("https://air-quality-api.open-meteo.com/v1/air-quality", {
        "latitude": ",".join(str(c[2]) for c in CITIES),
        "longitude": ",".join(str(c[3]) for c in CITIES),
        "current": "pm2_5,pm10,us_aqi,carbon_monoxide,dust,aerosol_optical_depth",
        "hourly": "pm2_5", "forecast_days": 3, "timezone": "Africa/Nairobi"})


def fetch_weather():
    return get_json("https://api.open-meteo.com/v1/forecast", {
        "latitude": ",".join(str(c[2]) for c in CITIES),
        "longitude": ",".join(str(c[3]) for c in CITIES),
        "current": "temperature_2m,relative_humidity_2m,wind_speed_10m,wind_direction_10m",
        "daily": "precipitation_sum", "past_days": 7, "forecast_days": 1,
        "timezone": "Africa/Nairobi"})


FIRE_SOURCES = ["VIIRS_NOAA20_NRT", "VIIRS_NOAA21_NRT", "VIIRS_SNPP_NRT"]
FIRE_STATUS = {}


def fetch_fire_source(src):
    url = f"https://firms.modaps.eosdis.nasa.gov/api/area/csv/{FIRMS_KEY}/{src}/{BBOX}/3"
    r = requests.get(url, timeout=60)
    r.raise_for_status()
    if not r.text.startswith("latitude"):
        raise ValueError(r.text[:60])  # e.g. invalid key or rate limit message
    rows = []
    for row in csv.DictReader(io.StringIO(r.text)):
        try:
            if row.get("confidence", "n") in ("l", "low"):
                continue
            rows.append({"lat": float(row["latitude"]), "lon": float(row["longitude"]),
                         "frp": float(row["frp"]), "date": row["acq_date"], "time": row["acq_time"]})
        except (KeyError, ValueError):
            continue
    return rows


def fetch_fires():
    """Merge several VIIRS satellites; one empty or failing feed does not break the rest."""
    if not FIRMS_KEY:
        return None
    seen, fires = set(), []
    for src in FIRE_SOURCES:
        try:
            rows = fetch_fire_source(src)
            FIRE_STATUS[src] = len(rows)
        except Exception as e:
            rows, FIRE_STATUS[src] = [], f"error: {str(e)[:60]}"
        for f in rows:
            k = (round(f["lat"], 2), round(f["lon"], 2), f["date"])  # same fire seen by two satellites
            if k not in seen:
                seen.add(k)
                fires.append(f)
    fires.sort(key=lambda f: -f["frp"])
    return fires[:1500]


def fetch_openaq(lat, lon):
    """Median PM2.5 of ground stations within 30 km. Distance is checked here too,
    so a provider ignoring the location filter can never leak other cities' readings."""
    try:
        r = requests.get("https://api.openaq.org/v3/parameters/2/latest", timeout=20,
                         headers={"X-API-Key": OPENAQ_KEY},
                         params={"coordinates": f"{lat},{lon}", "radius": 25000, "limit": 1000})
        r.raise_for_status()
        vals = []
        for x in r.json().get("results", []):
            c = x.get("coordinates") or {}
            if "latitude" not in c or "longitude" not in c:
                continue
            if haversine(lat, lon, c["latitude"], c["longitude"]) > 30:
                continue
            if 0 <= x.get("value", -1) < 500:
                vals.append(x["value"])
        if not vals:
            return None
        vals.sort()
        return {"pm25": round(vals[len(vals) // 2], 1), "stations": len(vals)}
    except Exception:
        return None


def risk_label(s):
    return "Extreme" if s >= 75 else "High" if s >= 55 else "Moderate" if s >= 35 else "Low"


def safe_fires():
    try:
        return cached("fires", fetch_fires)
    except Exception:
        return None


def build(air=None, wx=None):
    """Fuse feeds. air/wx may be supplied by the visitor's browser (avoids shared-IP rate limits)."""
    with ThreadPoolExecutor(4) as ex:
        ff = ex.submit(safe_fires)
        if air is None:
            air = fetch_air()  # server fallback, one at a time: gentler on the free API
            time.sleep(1)
            wx = fetch_weather()
        fires = ff.result()
        aq = {i: ex.submit(fetch_openaq, c[2], c[3]) for i, c in enumerate(CITIES)} if OPENAQ_KEY else {}
    air, wx = (air if isinstance(air, list) else [air]), (wx if isinstance(wx, list) else [wx])
    fires = fires or []

    cities = []
    for i, (name, cc, lat, lon) in enumerate(CITIES):
        a, w = air[i], wx[i]
        cur, wc = a["current"], w["current"]
        rain7 = sum(x or 0 for x in w["daily"]["precipitation_sum"][:7])
        wd, ws = wc["wind_direction_10m"], wc["wind_speed_10m"]

        # Fire danger: heat + dryness + wind + 7-day rain deficit (transparent FWI-style proxy)
        base = 100 * (0.25 * clamp((wc["temperature_2m"] - 15) / 20) + 0.30 * clamp((60 - wc["relative_humidity_2m"]) / 50)
                      + 0.20 * clamp(ws / 40) + 0.25 * (1 - clamp(rain7 / 30)))
        near = sum(1 for f in fires if haversine(lat, lon, f["lat"], f["lon"]) < 100)

        # Smoke threat: satellite fires upwind of the city, weighted by FRP and distance
        downwind, load, top = (wd + 180) % 360, 0.0, None
        for f in fires:
            d = haversine(lat, lon, f["lat"], f["lon"])
            if d < 400 and angle_diff(bearing(f["lat"], f["lon"], lat, lon), downwind) < 50:
                share = f["frp"] / (1 + d / 50) ** 2
                load += share
                if not top or share > top[0]:
                    top = (share, f, d)
        smoke = round(100 * (1 - math.exp(-load / 60)))

        city = {"name": name, "cc": cc, "lat": lat, "lon": lon,
                "pm25": cur["pm2_5"], "pm10": cur["pm10"], "aqi": cur["us_aqi"], "co": cur["carbon_monoxide"],
                "dust": cur["dust"], "aod": cur["aerosol_optical_depth"],
                "temp": wc["temperature_2m"], "rh": wc["relative_humidity_2m"], "wind": ws, "wd": wd,
                "rain7": round(rain7, 1), "fires_100km": near, "smoke_threat": smoke,
                "fire_danger": round(min(100, base + min(25, near * 2.5))),
                "forecast": a["hourly"]["pm2_5"][:72], "forecast_start": a["hourly"]["time"][0]}
        city["danger_label"] = risk_label(city["fire_danger"])
        fc = city["forecast"]
        city["peak_pm25"], city["peak_hour"] = max(fc), fc.index(max(fc))
        if top:  # hours for smoke to drift from the dominant upwind fire (wind floor 5 km/h)
            city["source"] = {"lat": top[1]["lat"], "lon": top[1]["lon"], "km": round(top[2]),
                              "eta_h": round(top[2] / max(ws, 5), 1)}
        if i in aq:
            city["ground"] = aq[i].result()
        cities.append(city)

    for f in fires:  # give each fire the wind of its nearest city (drives spread cones)
        c = min(cities, key=lambda c: haversine(f["lat"], f["lon"], c["lat"], c["lon"]))
        f["wd"], f["ws"] = c["wd"], c["wind"]
    return {"updated": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "cities": cities,
            "fires": fires, "fires_enabled": bool(FIRMS_KEY), "ground_enabled": bool(OPENAQ_KEY)}


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/cities")
def cities_list():
    return jsonify(CITIES)


@app.route("/api/analyze", methods=["POST"])
def analyze():
    p = request.get_json(silent=True) or {}
    try:
        res = build(p["air"], p["wx"])
    except Exception as e:
        return jsonify({"error": f"bad payload: {e}"}), 400
    _cache["all"] = (time.time(), res)
    return jsonify(res)


@app.route("/api/data")
def data():
    try:
        return jsonify(cached("all", build))
    except Exception as e:  # surface upstream failures honestly
        return jsonify({"error": str(e)}), 502


@app.route("/api/fires.geojson")
def fires_geojson():
    d = cached("all", build)
    feats = [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [f["lon"], f["lat"]]},
              "properties": {k: f[k] for k in ("frp", "date", "time")}} for f in d["fires"]]
    return jsonify({"type": "FeatureCollection", "features": feats})


@app.route("/api/cities.csv")
def cities_csv():
    d = cached("all", build)
    cols = ["name", "cc", "lat", "lon", "pm25", "pm10", "aqi", "fire_danger", "smoke_threat", "fires_100km", "peak_pm25", "peak_hour"]
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(cols)
    for c in d["cities"]:
        w.writerow([c[k] for k in cols])
    return out.getvalue(), 200, {"Content-Type": "text/csv"}


@app.route("/api/status")
def status():
    fires = safe_fires()
    return jsonify({"firms_key_set": bool(FIRMS_KEY), "openaq_key_set": bool(OPENAQ_KEY),
                    "fires_total": None if fires is None else len(fires), "sources": FIRE_STATUS})


@app.route("/healthz")
def health():
    return "ok"


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", 5000)), debug=True)
