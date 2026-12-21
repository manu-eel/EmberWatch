# 🔥 EmberWatch: East Africa Wildfire and Air Quality Intelligence

**Live demo:** https://emberwatch-wl74.onrender.com
*(Hosted on a free plan: the first visit after a quiet period can take 30–60 seconds to wake up.)*

EmberWatch turns free satellite and weather data into something people can act on. It tracks fire danger, smoke threat and air quality for 18 cities across East Africa, and shows where the air is forecast to get worse over the next 72 hours.

![EmberWatch](screenshot2.png)

## Features

- **Live satellite fires:** NASA FIRMS detections from three VIIRS satellites (NOAA-20, NOAA-21, S-NPP) over the last 3 days, merged and de-duplicated, sized by fire radiative power.
- **Smoke clock:** drag a slider through a 72-hour PM2.5 forecast and watch the map recolour.
- **Fire danger score (0–100)** for each city, based on heat, dryness, wind and recent rainfall.
- **Smoke threat score (0–100)** for each city, based on active fires upwind of it.
- **Smoke arrival estimate:** how many hours smoke from the strongest upwind fire could take to reach a city.
- **Fire spread cones and wind arrows** drawn from live wind data.
- **Health advice** in plain language for each air quality level.
- **English and Kiswahili** interface.
- **WhatsApp sharing**, **browser alerts** for a watched city, and a **printable briefing**.
- **Open data:** CSV and GeoJSON downloads for researchers and journalists.

## Data sources

All data is real and public. Nothing in the app is simulated.

| Data | Source | Needs a key? |
|---|---|---|
| Active fires | [NASA FIRMS](https://firms.modaps.eosdis.nasa.gov/) (VIIRS NOAA-20, NOAA-21, S-NPP, near real time) | Yes, free `FIRMS_MAP_KEY` |
| PM2.5, PM10, AQI, dust, aerosol depth, 72h forecast | [Copernicus CAMS](https://atmosphere.copernicus.eu/) via [Open-Meteo](https://open-meteo.com/) | No |
| Temperature, humidity, wind, 7-day rainfall | [Open-Meteo](https://open-meteo.com/) | No |
| Ground sensor PM2.5 (optional) | [OpenAQ](https://openaq.org/) v3 | Yes, free `OPENAQ_KEY` |
| Map tiles | Esri World Dark Gray, OpenStreetMap | No |

Without `FIRMS_MAP_KEY` the app still shows air quality and weather, but fires, spread cones and smoke threat stay off.

## How the scores work

These are transparent rule-based estimates, not a trained model.

**Fire danger** = 100 × (0.25 × heat + 0.30 × dryness + 0.20 × wind + 0.25 × rain deficit), plus up to 25 points for detected fires within 100 km, capped at 100.
- heat = (temperature − 15) / 20
- dryness = (60 − humidity) / 50
- wind = wind speed / 40
- rain deficit = 1 − (7-day rainfall / 30 mm)

Each factor is limited to the range 0 to 1.

**Smoke threat** counts fires within 400 km whose direction from the city lies within 50° of the upwind direction. Each fire is weighted by its power divided by (1 + distance/50)², summed as `load`, then scaled: 100 × (1 − e^(−load/60)).

**Smoke arrival estimate** = distance to the strongest upwind fire ÷ wind speed (with a 5 km/h minimum). It ignores wind changes along the way, so treat it as a rough guide.

**Spread cones** point downwind from the 150 strongest fires, 15–120 km long depending on wind speed.

**Ground sensors** (optional) show the median PM2.5 of OpenAQ stations within 30 km of a city. If none qualify, the app says so rather than guessing.

## Architecture

```
Browser ──► Open-Meteo (air quality + weather, fetched directly by the visitor)
   │
   └──► Flask API ──► NASA FIRMS (3 satellites, cached 30 min)
              │
              └─ fuses the feeds, computes scores, returns JSON
```

The browser fetches air quality and weather itself and sends it to the server for scoring. This avoids rate limits that free APIs apply to shared cloud server addresses. If the browser can't reach Open-Meteo, the server fetches it instead, and it serves the last good data if a feed fails. One failing satellite feed never blocks the others.

### API endpoints

| Route | Description |
|---|---|
| `GET /` | The web app |
| `GET /api/data` | Full dataset, fetched server-side |
| `POST /api/analyze` | Scores browser-fetched air quality and weather data |
| `GET /api/cities` | The list of monitored cities |
| `GET /api/cities.csv` | City scores as CSV |
| `GET /api/fires.geojson` | Active fires as GeoJSON |
| `GET /api/status` | Feed health: key status and fires returned by each satellite |
| `GET /healthz` | Health check |

## Project structure

```
app.py               Flask app, data fusion and scoring
templates/index.html Frontend (Leaflet map, charts, English/Kiswahili)
requirements.txt     Python dependencies
render.yaml          Render deployment blueprint
```

## Run locally

```bash
pip install -r requirements.txt
FIRMS_MAP_KEY=your_key python app.py
```
Then open http://localhost:5000.

## Deploy on Render

1. Fork or push this repo to GitHub.
2. On Render, choose **New > Blueprint** and select the repo (`render.yaml` is detected).
3. Set `FIRMS_MAP_KEY` ([get a free key](https://firms.modaps.eosdis.nasa.gov/api/map_key/)).
4. Optionally set `OPENAQ_KEY` ([get a free key](https://explore.openaq.org)).
5. After deploying, open `/api/status` to check that the fire feeds are returning data.

## Limitations

- Scores are rule-based estimates, **not official warnings**. Follow your national meteorological and health authorities.
- Air quality values are satellite-assimilated model output at coarse resolution, so local conditions can differ.
- Fires are satellite detections, which can miss small or short-lived fires and cloud-covered areas. Many detections in a region are agricultural or savanna burning, not forest fires.
- The map and counters use at most the 1,500 strongest detections, so the true count can be higher.
- Ground sensor coverage in East Africa is sparse, so many cities show no nearby stations.
- Browser alerts only work while the page is open.
- The Kiswahili translations should be reviewed by a native speaker.

## Roadmap

- Train a gradient-boosted fire-risk model on historical FIRMS and weather data
- SMS and WhatsApp push alerts, for example through Africa's Talking
- Burned-area history from MODIS or Sentinel-2
- More cities and community sensor data

## Credits

NASA FIRMS, Copernicus Atmosphere Monitoring Service, Open-Meteo (CC BY 4.0), OpenAQ, Esri, OpenStreetMap contributors, and Leaflet.

## License

This project is licensed under the [MIT License](LICENSE).

---
Built by [Emmanuel Mutua](https://www.linkedin.com/in/emmanuel-mutua-4140833b3/). Feedback and contributions welcome.
