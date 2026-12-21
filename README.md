# EmberWatch: East Africa fire and air quality

Live map fusing NASA FIRMS satellite fires, Copernicus CAMS air quality (72h forecast),
weather and optional OpenAQ ground sensors. Computes city fire danger, wind-driven smoke threat
and fire spread cones. No synthetic data.

## Deploy on Render
1. Push this folder to GitHub.
2. Render > New > Blueprint, pick the repo (render.yaml is detected).
3. Set `FIRMS_MAP_KEY` (free: https://firms.modaps.eosdis.nasa.gov/api/map_key/).
4. Optional: `OPENAQ_KEY` (free: https://explore.openaq.org) for ground sensors.

## Run locally
    pip install -r requirements.txt
    FIRMS_MAP_KEY=xxx python app.py

## Extras
- English / Kiswahili toggle, smoke arrival ETA, WhatsApp sharing, browser alerts for a watched city
- `/api/cities.csv` and `/api/fires.geojson` for researchers and journalists
- Print the city briefing with the browser's print dialog (map and controls are hidden)
