"""Territory & coverage map POC on GeoLibre (https://geolibre.app).

Plots clients, prospects and RM territories around one office, then flags the
coverage gap: mid-market manufacturers within RADIUS_MI of the office with no
assigned banker.

    pip install geolibre
    python geo/territory_poc.py      # writes geo/out/* and public/territory/{map.html,gaps.json} for the /territory page

Open the HTML in a browser (it embeds web.geolibre.app), or drag the
geo/out/*.geojson files into https://web.geolibre.app directly.
"""
import csv
import json
import math
import random
from pathlib import Path

# ponytail: mock data, same spirit as src/data/mockData.ts; swap gen_companies() for a CRM export.
OFFICE = (-87.6298, 41.8781)  # (lng, lat) Chicago
RADIUS_MI = 30
EARTH_MI = 3958.8
OUT = Path(__file__).parent / "out"
PUBLIC = Path(__file__).parent.parent / "public" / "territory"  # served by Vite / Cloudflare Pages

# RM territories as wedges (bearing from/to, degrees) out to 45 mi. 300-360 deg is deliberately uncovered.
RMS = [
    ("Sarah Chen", 0, 60, "#2563eb"),
    ("Marcus Webb", 60, 120, "#16a34a"),
    ("Priya Patel", 120, 180, "#9333ea"),
    ("David Okafor", 180, 240, "#ea580c"),
    ("Elena Rossi", 240, 300, "#0891b2"),
]
TERRITORY_MI = 45
INDUSTRIES = ["Manufacturing", "Healthcare", "Technology", "Consumer", "Industrials", "Financials"]


def dist_bearing(p):
    """Great-circle distance (mi) and initial bearing (deg) from OFFICE to p=(lng, lat)."""
    lon1, lat1, lon2, lat2 = map(math.radians, (*OFFICE, *p))
    dlon = lon2 - lon1
    a = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    d = 2 * EARTH_MI * math.asin(math.sqrt(a))
    y = math.sin(dlon) * math.cos(lat2)
    x = math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(dlon)
    return d, math.degrees(math.atan2(y, x)) % 360


def destination(d_mi, bearing):
    lon1, lat1 = map(math.radians, OFFICE)
    b, r = math.radians(bearing), d_mi / EARTH_MI
    lat2 = math.asin(math.sin(lat1) * math.cos(r) + math.cos(lat1) * math.sin(r) * math.cos(b))
    lon2 = lon1 + math.atan2(math.sin(b) * math.sin(r) * math.cos(lat1), math.cos(r) - math.sin(lat1) * math.sin(lat2))
    return [round(math.degrees(lon2), 5), round(math.degrees(lat2), 5)]


def rm_for(p):
    d, b = dist_bearing(p)
    if d > TERRITORY_MI:
        return None
    return next((name for name, lo, hi, _ in RMS if lo <= b < hi), None)


def segment(rev_mm):
    return "Large Corporate" if rev_mm >= 1000 else "Mid-Market" if rev_mm >= 50 else "Small Business"


def gen_companies(n=400, seed=7):
    rng = random.Random(seed)
    rows = []
    for i in range(n):
        p = destination(rng.uniform(1, 60), rng.uniform(0, 360))
        status = "Client" if rng.random() < 0.35 else "Prospect"
        territory_rm = rm_for(p)
        # Clients in a territory are always covered; prospects only sometimes.
        assigned = territory_rm if territory_rm and (status == "Client" or rng.random() < 0.4) else None
        rev = round(math.exp(rng.uniform(math.log(5), math.log(5000))), 1)
        d, _ = dist_bearing(p)
        rows.append({
            "id": f"C{i:04d}", "name": f"Company {i:04d}", "status": status,
            "industry": rng.choice(INDUSTRIES), "revenue_mm": rev, "segment": segment(rev),
            "territory_rm": territory_rm or "", "assigned_rm": assigned or "",
            "miles_from_office": round(d, 1), "lng": p[0], "lat": p[1],
        })
    return rows


def is_gap(c):
    return (c["industry"] == "Manufacturing" and c["segment"] == "Mid-Market"
            and c["miles_from_office"] <= RADIUS_MI and not c["assigned_rm"])


def fc(features):
    return {"type": "FeatureCollection", "features": features}


def point(c):
    props = {k: v for k, v in c.items() if k not in ("lng", "lat")}
    return {"type": "Feature", "properties": props, "geometry": {"type": "Point", "coordinates": [c["lng"], c["lat"]]}}


def ring(points):
    return {"type": "Polygon", "coordinates": [points + [points[0]]]}


def territory(name, lo, hi, color):
    arc = [destination(TERRITORY_MI, b) for b in range(lo, hi + 1, 3)]
    return {"type": "Feature", "properties": {"rm": name, "bearing": f"{lo}-{hi}"},
            "geometry": ring([[round(OFFICE[0], 5), round(OFFICE[1], 5)]] + arc)}


def build():
    companies = gen_companies()
    gaps = [c for c in companies if is_gap(c)]
    layers = {
        "territories": fc([territory(*rm) for rm in RMS]),
        "radius_30mi": fc([{"type": "Feature", "properties": {"miles": RADIUS_MI},
                            "geometry": ring([destination(RADIUS_MI, b) for b in range(0, 360, 3)])}]),
        "clients": fc([point(c) for c in companies if c["status"] == "Client"]),
        "prospects": fc([point(c) for c in companies if c["status"] == "Prospect"]),
        "gaps_midmarket_mfg_unassigned": fc([point(c) for c in gaps]),
        "office": fc([{"type": "Feature", "properties": {"name": "Chicago office"},
                       "geometry": {"type": "Point", "coordinates": list(OFFICE)}}]),
    }
    return companies, gaps, layers


def check():
    companies, gaps, _ = build()
    assert gaps, "mock data should produce at least one gap"
    assert all(is_gap(g) and not g["assigned_rm"] for g in gaps)
    assert all(c["assigned_rm"] for c in companies if c["status"] == "Client" and c["territory_rm"])
    assert rm_for(destination(10, 30)) == "Sarah Chen"
    assert rm_for(destination(10, 330)) is None  # uncovered wedge
    assert abs(dist_bearing(destination(30, 90))[0] - 30) < 0.01


def main():
    check()
    companies, gaps, layers = build()
    OUT.mkdir(exist_ok=True)
    for name, data in layers.items():
        (OUT / f"{name}.geojson").write_text(json.dumps(data))
    with open(OUT / "gaps.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=companies[0].keys())
        w.writeheader()
        w.writerows(sorted(gaps, key=lambda c: c["miles_from_office"]))

    from geolibre import Map  # imported late so check() runs without it

    m = Map(center=OFFICE, zoom=8.3, basemap="positron")
    for name, lo, hi, color in RMS:  # ponytail: one layer per RM for colour; GeoLibre's categorical style can replace this
        m.add_geojson(fc([territory(name, lo, hi, color)]), name=f"Territory - {name}",
                      fillColor=color, fillOpacity=0.12, strokeColor=color, strokeWidth=1.5)
    m.add_geojson(layers["radius_30mi"], name=f"{RADIUS_MI} mi radius", fillOpacity=0,
                  strokeColor="#111827", strokeWidth=2, strokeDash=[4, 3])
    m.add_geojson(layers["prospects"], name="Prospects", fillColor="#9ca3af", strokeColor="#ffffff",
                  strokeWidth=1, circleRadius=4, fillOpacity=0.8)
    m.add_geojson(layers["clients"], name="Clients", fillColor="#1d4ed8", strokeColor="#ffffff",
                  strokeWidth=1, circleRadius=5, fillOpacity=0.9)
    m.add_geojson(layers["gaps_midmarket_mfg_unassigned"],
                  name=f"GAP: mid-market mfg <= {RADIUS_MI} mi, no banker",
                  fillColor="#dc2626", strokeColor="#7f1d1d", strokeWidth=2, circleRadius=8, fillOpacity=1)
    m.add_geojson(layers["office"], name="Office", fillColor="#111827", strokeColor="#fbbf24",
                  strokeWidth=3, circleRadius=9, fillOpacity=1)
    m.save_project(str(OUT / "territory_map.geolibre.json"))
    PUBLIC.mkdir(parents=True, exist_ok=True)
    m.to_html(str(PUBLIC / "map.html"), title="Pandora - Territory & Coverage", height="100vh")
    (PUBLIC / "gaps.json").write_text(json.dumps(sorted(gaps, key=lambda c: c["miles_from_office"]), indent=1))

    print(f"{len(companies)} companies, {len(gaps)} gaps -> {OUT}")
    for g in sorted(gaps, key=lambda c: c["miles_from_office"]):
        print(f"  {g['name']}  ${g['revenue_mm']}M  {g['miles_from_office']} mi  territory={g['territory_rm'] or 'NONE'}")


if __name__ == "__main__":
    main()
