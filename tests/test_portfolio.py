"""Tests for what the portfolio prototype adds to the homework API.

Run:  python -m unittest tests/test_portfolio.py -v
Each test gets a fresh database and talks to the app in-process (no server needed).
"""
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DEMO_MODE"] = "0"          # tests start from an empty database

import mapping                          # noqa: E402
from app import create_app              # noqa: E402


def t(hours=0):
    return (datetime.now(timezone.utc) + timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")


def addr(street, zip_):
    return {"street": street, "city": "Pittsburgh", "state": "PA", "zip": zip_, "country": "USA"}


class ApiTestCase(unittest.TestCase):
    """Helpers shared by the test classes."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = create_app(os.path.join(self.tmp.name, "test.db"))
        self.client = self.app.test_client()

    def tearDown(self):
        self.tmp.cleanup()

    def call(self, method, path, token=None, body=None, expect=200):
        headers = {"Authorization": "Bearer " + token} if token else {}
        r = self.client.open("/api" + path, method=method, json=body, headers=headers)
        self.assertEqual(r.status_code, expect, f"{method} {path}: {r.get_data(as_text=True)}")
        return r.get_json()

    def user(self, role, name):
        email = name.lower() + "@example.com"
        uid = self.call("POST", "/givers" if role == "Giver" else "/receivers",
                        body={"name": name, "email": email, "password": "password123",
                              "phone": "412-555-0100"}, expect=201)["id"]
        tok = self.call("POST", "/sessions", body={"email": email, "password": "password123",
                                                   "role": role}, expect=201)["sessionToken"]
        return uid, tok

    def location(self, giver_id, token, street="5000 Forbes Ave", zip_="15213"):
        return self.call("POST", f"/givers/{giver_id}/pickuplocations", token,
                         {"label": "Home", "address": addr(street, zip_)}, expect=201)

    def listing(self, token, loc_id, title="Sourdough loaf", cat="Baked Goods"):
        return self.call("POST", "/listings", token, {
            "title": title, "description": "Baked this morning", "foodCategory": cat,
            "quantity": 1, "photo": "/img/food/bread.svg",
            "pickupWindow": {"start": t(1), "end": t(3)}, "expirationDate": t(5),
            "pickupLocationId": loc_id}, expect=201)


class MappingGatewayTests(ApiTestCase):
    def test_pittsburgh_zip_gives_neighbourhood_and_nearby_point(self):
        lat, lon, area = mapping.geocode(addr("5000 Forbes Ave", "15213"))
        self.assertEqual(area, "Oakland")
        self.assertAlmostEqual(lat, 40.444, delta=0.01)
        self.assertAlmostEqual(lon, -79.956, delta=0.01)

    def test_same_address_same_point_different_street_different_point(self):
        a = mapping.geocode(addr("10 Main St", "15217"))
        self.assertEqual(a, mapping.geocode(addr("10 Main St", "15217")))
        self.assertNotEqual(a[:2], mapping.geocode(addr("99 Other St", "15217"))[:2])

    def test_unknown_zip_falls_back_to_city(self):
        _, _, area = mapping.geocode({"street": "1 Elm St", "city": "Erie", "state": "PA",
                                      "zip": "16501", "country": "USA"})
        self.assertEqual(area, "Erie, PA")

    def test_pickup_location_and_listing_get_the_neighbourhood(self):
        gid, gtok = self.user("Giver", "Ann")
        loc = self.location(gid, gtok, "5800 Forbes Ave", "15217")
        self.assertEqual(loc["approximateArea"], "Squirrel Hill")
        self.assertEqual(self.listing(gtok, loc["id"])["approximateArea"], "Squirrel Hill")

    def test_areas_list_needs_login_and_lists_neighbourhoods(self):
        self.call("GET", "/areas", expect=401)
        _, rtok = self.user("Receiver", "Ben")
        names = [a["name"] for a in self.call("GET", "/areas", rtok)["data"]]
        self.assertIn("Lawrenceville", names)
        self.assertEqual(names, sorted(names))

    def test_distance_within_a_neighbourhood_is_small_and_rounded(self):
        gid, gtok = self.user("Giver", "Ann")
        lst = self.listing(gtok, self.location(gid, gtok)["id"])
        _, rtok = self.user("Receiver", "Ben")
        d = self.call("GET", f"/listings/{lst['id']}/distance?latitude=40.444&longitude=-79.956",
                      rtok)["distanceKm"]
        self.assertLessEqual(d, 1.0)
        self.assertEqual(d * 2, int(d * 2))      # a multiple of 0.5


if __name__ == "__main__":
    unittest.main()
