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


class WebsiteTests(ApiTestCase):
    def test_website_files_are_public_but_the_api_still_needs_a_token(self):
        for path in ("/", "/css/styles.css", "/js/app.js", "/img/food/bread.svg"):
            self.assertEqual(self.client.get(path).status_code, 200, path)
        self.assertIn(b"ShareBite", self.client.get("/").data)
        self.call("GET", "/listings", expect=401)


class ScreenDataTests(ApiTestCase):
    """The extra details the screens need, and that private ones stay private."""

    def setUp(self):
        super().setUp()
        self.gid, self.gtok = self.user("Giver", "Ann")
        self.loc = self.location(self.gid, self.gtok)
        self.lst = self.listing(self.gtok, self.loc["id"])
        self.rid, self.rtok = self.user("Receiver", "Ben")

    def claim(self):
        return self.call("POST", f"/listings/{self.lst['id']}/claims", self.rtok, expect=201)

    def test_no_address_or_contact_before_a_claim(self):
        out = self.call("GET", f"/listings/{self.lst['id']}", self.rtok)
        self.assertEqual(out["approximateArea"], "Oakland")
        self.assertNotIn("contactInfo", out)
        self.assertNotIn("claim", out)
        self.assertNotIn("Forbes", str(out))

    def test_claim_reveals_address_and_gives_claim_details(self):
        cl = self.claim()
        self.assertEqual(cl["listing"]["title"], "Sourdough loaf")
        self.assertEqual((cl["giverName"], cl["receiverName"]), ("Ann", "Ben"))
        self.assertEqual(cl["giverId"], self.gid)
        self.assertNotIn("Forbes", str(cl))          # the claim list never holds the address
        out = self.call("GET", f"/listings/{self.lst['id']}", self.rtok)
        self.assertEqual(out["contactInfo"]["address"]["street"], "5000 Forbes Ave")
        self.assertEqual(out["claim"]["id"], cl["id"])
        mine = self.call("GET", f"/listings/{self.lst['id']}", self.gtok)
        self.assertEqual(mine["claim"]["id"], cl["id"])
        self.assertEqual(mine["claimedBy"]["receiverId"], self.rid)

    def test_claim_lists_show_the_listing_for_both_sides(self):
        self.claim()
        for tok in (self.rtok, self.gtok):
            data = self.call("GET", "/claims", tok)["data"]
            self.assertEqual([c["listing"]["title"] for c in data], ["Sourdough loaf"])

    def test_favourites_include_the_listing_and_vanish_after_a_claim(self):
        fav = self.call("POST", f"/receivers/{self.rid}/favourites", self.rtok,
                        {"listingId": self.lst["id"]}, expect=201)
        self.assertEqual(fav["listing"]["approximateArea"], "Oakland")
        self.assertNotIn("Forbes", str(fav))
        _, dtok = self.user("Receiver", "Dee")
        self.call("POST", f"/listings/{self.lst['id']}/claims", dtok, expect=201)
        self.assertEqual(self.call("GET", f"/receivers/{self.rid}/favourites", self.rtok)["count"], 0)

    def test_rated_by_me_and_rater_names(self):
        cl = self.claim()
        self.call("PATCH", f"/claims/{cl['id']}", self.gtok, {"giverConfirmed": True})
        self.call("PATCH", f"/claims/{cl['id']}", self.rtok, {"receiverConfirmed": True})
        self.assertFalse(self.call("GET", f"/claims/{cl['id']}", self.rtok)["ratedByMe"])
        rating = self.call("POST", "/ratings", self.rtok, {"claimId": cl["id"], "stars": 5}, expect=201)
        self.assertEqual((rating["rater"]["name"], rating["ratedParty"]["name"]), ("Ben", "Ann"))
        self.assertTrue(self.call("GET", f"/claims/{cl['id']}", self.rtok)["ratedByMe"])
        self.assertFalse(self.call("GET", f"/claims/{cl['id']}", self.gtok)["ratedByMe"])

    def test_search_matches_words_in_title_or_description(self):
        self.listing(self.gtok, self.loc["id"], title="Garden tomatoes", cat="Produce")
        titles = lambda q: [x["title"] for x in self.call("GET", f"/listings?search={q}", self.rtok)["data"]]  # noqa
        self.assertEqual(titles("TOMATO"), ["Garden tomatoes"])
        self.assertEqual(titles("loaf%20morning"), ["Sourdough loaf"])      # both words, either field
        self.assertEqual(titles("100%25"), [])                             # % is matched literally
        self.assertEqual(len(titles("")), 2)

    def test_photo_must_be_an_image(self):
        self.call("PATCH", f"/listings/{self.lst['id']}", self.gtok,
                  {"photo": "data:image/jpeg;base64,/9j/4AAQ"})
        self.call("PATCH", f"/listings/{self.lst['id']}", self.gtok,
                  {"photo": "javascript:alert(1)"}, expect=400)

    def test_very_large_requests_are_refused(self):
        big = "data:image/jpeg;base64," + "A" * (4 * 1024 * 1024)
        out = self.call("PATCH", f"/listings/{self.lst['id']}", self.gtok, {"photo": big}, expect=413)
        self.assertEqual(out["httpStatusCode"], 413)


class DemoModeTests(ApiTestCase):
    """Seed data and the one-click demo accounts."""

    def setUp(self):
        os.environ["DEMO_MODE"] = "1"
        try:
            super().setUp()
        finally:
            os.environ["DEMO_MODE"] = "0"

    def demo(self, role):
        out = self.call("POST", "/demo-sessions", body={"role": role}, expect=201)
        self.assertTrue(out["demo"])
        return out["userId"], out["sessionToken"]

    def browse(self, tok):
        return self.call("GET", "/listings?pageSize=100", tok)["data"]

    def test_seed_gives_available_listings_across_pittsburgh(self):
        _, tok = self.demo("Receiver")
        listings = self.browse(tok)
        self.assertGreaterEqual(len(listings), 12)
        self.assertGreaterEqual(len({x["approximateArea"] for x in listings}), 5)
        self.assertEqual({x["status"] for x in listings}, {"available"})
        exps = [x["expirationDate"] for x in listings]
        self.assertEqual(exps, sorted(exps))          # soonest expiration first

    def test_seeded_givers_have_rating_summaries(self):
        _, tok = self.demo("Receiver")
        maria = next(x for x in self.browse(tok) if x["title"].startswith("Vegetable lasagna"))["giverId"]
        s = self.call("GET", f"/rating-summaries?ratedPartyId={maria}&ratedPartyRole=Giver", tok)
        self.assertEqual(s["totalRatings"], 2)
        self.assertEqual(s["countByStars"]["5"], 2)

    def test_demo_receiver_has_history_to_explore(self):
        rid, tok = self.demo("Receiver")
        claims = {c["status"]: c for c in self.call("GET", "/claims", tok)["data"]}
        self.assertEqual(set(claims), {"pending", "completed"})
        pending = claims["pending"]
        self.assertEqual(self.call("GET", f"/messages?claimId={pending['id']}", tok)["count"], 2)
        detail = self.call("GET", f"/listings/{pending['listingId']}", tok)
        self.assertIn("address", detail["contactInfo"])
        self.assertFalse(claims["completed"]["ratedByMe"])
        self.call("POST", "/ratings", tok, {"claimId": claims["completed"]["id"], "stars": 5}, expect=201)
        received = self.call("GET", "/ratings", tok)["data"]
        self.assertEqual(len(received), 1)
        self.call("POST", f"/ratings/{received[0]['id']}/responses", tok, {"responseText": "Thanks!"},
                  expect=201)
        self.assertEqual(self.call("GET", f"/receivers/{rid}/favourites", tok)["count"], 2)

    def test_demo_giver_has_history_to_explore(self):
        gid, tok = self.demo("Giver")
        statuses = sorted(x["status"] for x in self.call("GET", "/listings", tok)["data"])
        self.assertEqual(statuses, ["claimed", "completed", "expired"])
        self.assertEqual(self.call("GET", f"/givers/{gid}/pickuplocations", tok)["count"], 2)
        claims = {c["status"]: c for c in self.call("GET", "/claims", tok)["data"]}
        self.assertEqual(claims["pending"]["receiverName"], "Sam Rivera")
        self.call("PATCH", f"/claims/{claims['pending']['id']}", tok, {"giverConfirmed": True})
        self.call("POST", "/ratings", tok, {"claimId": claims["completed"]["id"], "stars": 5}, expect=201)

    def test_each_visitor_gets_their_own_account_and_browse_stays_tidy(self):
        _, tok1 = self.demo("Receiver")
        before = len(self.browse(tok1))
        id2, _ = self.demo("Receiver")
        self.demo("Giver")
        id3, tok3 = self.demo("Receiver")
        self.assertNotEqual(id2, id3)
        self.assertEqual(len(self.browse(tok3)), before)

    def test_demo_neighbour_replies_and_confirms_so_the_flow_can_finish(self):
        _, tok = self.demo("Receiver")
        cl = next(c for c in self.call("GET", "/claims", tok)["data"] if c["status"] == "pending")
        self.call("POST", "/messages", tok, {"claimId": cl["id"], "content": "See you at 5:30!"}, expect=201)
        thread = self.call("GET", f"/messages?claimId={cl['id']}", tok)["data"]
        self.assertEqual([m["senderRole"] for m in thread[-2:]], ["Receiver", "Giver"])
        done = self.call("PATCH", f"/claims/{cl['id']}", tok, {"receiverConfirmed": True})
        self.assertEqual(done["status"], "completed")
        self.call("POST", "/ratings", tok, {"claimId": cl["id"], "stars": 4, "comment": "Yum"}, expect=201)
        mine = self.call("GET", f"/claims/{cl['id']}", tok)
        self.assertEqual((mine["myRating"]["stars"], mine["myRating"]["comment"]), (4, "Yum"))

    def test_two_visitors_get_no_automatic_replies(self):
        gid, gtok = self.demo("Giver")
        loc = self.call("GET", f"/givers/{gid}/pickuplocations", gtok)["data"][0]
        lst = self.listing(gtok, loc["id"])
        _, rtok = self.demo("Receiver")
        cl = self.call("POST", f"/listings/{lst['id']}/claims", rtok, expect=201)
        self.call("POST", "/messages", rtok, {"claimId": cl["id"], "content": "Hi!"}, expect=201)
        self.assertEqual(self.call("GET", f"/messages?claimId={cl['id']}", rtok)["count"], 1)
        self.assertEqual(self.call("PATCH", f"/claims/{cl['id']}", rtok, {"receiverConfirmed": True})["status"],
                         "pending")

    def test_demo_logins_are_off_without_demo_mode(self):
        self.app.config["DEMO_MODE"] = False
        self.call("POST", "/demo-sessions", body={"role": "Giver"}, expect=404)

    def test_demo_session_rejects_bad_roles(self):
        self.call("POST", "/demo-sessions", body={"role": "Admin"}, expect=400)

    def test_reset_rebuilds_the_database(self):
        import demo_data
        path = os.path.join(self.tmp.name, "reset.db")
        demo_data.reset(path)
        os.environ["DEMO_MODE"] = "0"
        client = create_app(path).test_client()
        r = client.post("/api/givers", json={"name": "X", "email": "x@example.com",
                                             "password": "password123", "phone": "1"})
        self.assertEqual(r.status_code, 201)
        self.assertGreater(r.get_json()["id"], 6)     # the 6 seeded Givers came first


if __name__ == "__main__":
    unittest.main()
