"""Mapping Gateway: turns an address into coordinates and an Approximate Area.

The design report puts the outside map provider behind this one gateway so it
can be swapped later. For the prototype there is no outside provider: a small
built-in table of Pittsburgh zip codes gives each address its neighbourhood
and a point near that neighbourhood's centre. It is free, needs no API key and
works offline.

Each street gets a small fixed offset from the neighbourhood centre (up to
about 600 m), so two pickup locations in the same neighbourhood are not at
exactly the same point, and the same address always gets the same point.
Receivers only ever see the neighbourhood name and a distance rounded to the
nearest 0.5 km, never these coordinates.
"""
import hashlib

# zip code -> (neighbourhood, latitude, longitude of its rough centre)
PITTSBURGH_AREAS = {
    "15201": ("Lawrenceville", 40.4710, -79.9590),
    "15203": ("South Side", 40.4270, -79.9770),
    "15206": ("East Liberty", 40.4650, -79.9230),
    "15207": ("Greenfield", 40.4180, -79.9400),
    "15208": ("Point Breeze", 40.4480, -79.9000),
    "15211": ("Mount Washington", 40.4310, -80.0100),
    "15212": ("North Side", 40.4560, -80.0130),
    "15213": ("Oakland", 40.4440, -79.9560),
    "15217": ("Squirrel Hill", 40.4318, -79.9230),
    "15218": ("Regent Square", 40.4290, -79.8940),
    "15219": ("Hill District", 40.4450, -79.9810),
    "15222": ("Downtown", 40.4420, -79.9980),
    "15224": ("Bloomfield", 40.4610, -79.9480),
    "15226": ("Brookline", 40.3940, -80.0170),
    "15232": ("Shadyside", 40.4520, -79.9330),
}

MAX_OFFSET_LAT = 0.005   # about 550 m
MAX_OFFSET_LON = 0.007   # about 600 m at Pittsburgh's latitude


def _offsets(text):
    """Two stable numbers between -1 and 1 worked out from the text."""
    h = hashlib.sha256(text.lower().encode()).digest()
    a = int.from_bytes(h[:4], "big") / 0xFFFFFFFF
    b = int.from_bytes(h[4:8], "big") / 0xFFFFFFFF
    return a * 2 - 1, b * 2 - 1


def geocode(address):
    """address: dict with street, city, state, zip, country.
    Returns (latitude, longitude, approximate_area)."""
    zip5 = address["zip"].strip()[:5]
    da, db = _offsets(address["street"] + "|" + zip5)
    if zip5 in PITTSBURGH_AREAS:
        area, lat, lon = PITTSBURGH_AREAS[zip5]
        return round(lat + da * MAX_OFFSET_LAT, 5), round(lon + db * MAX_OFFSET_LON, 5), area
    # Outside the table: a stable made-up point, and the city as the area.
    # (Swap this for a real geocoding provider to support other places.)
    key = "|".join(address[f] for f in ("street", "city", "state", "zip", "country"))
    da, db = _offsets(key)
    lat = 37 + da * 12     # 25 to 49
    lon = -95.5 + db * 28.5  # -124 to -67
    return round(lat, 4), round(lon, 4), f"{address['city']}, {address['state']}"


def areas():
    """Every neighbourhood the gateway knows, with its centre point, sorted by name.
    Used for the area filter and the 'your location' picker."""
    return sorted(({"name": n, "latitude": la, "longitude": lo}
                   for n, la, lo in PITTSBURGH_AREAS.values()), key=lambda a: a["name"])
