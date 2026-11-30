"""Runs every URL against a live server on localhost:8080 and writes the test report.

Usage:  python tests/run_tests.py            (starts its own server with a fresh database)
Output: test_report.json (raw results) and, if python-docx is installed, test_report.docx
"""
import json, os, subprocess, sys, tempfile, time, urllib.request, urllib.error
from datetime import datetime, timedelta, timezone

BASE = "http://localhost:8080/api"
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
results, tok = [], {}
all_calls = []   # every call, setup included, in order (used to build the Postman collection)


def call(use_case, resources, method, path, body=None, token=None, expect=200, save=None, record=True):
    url = BASE + path
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + tok[token]
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req) as r:
            status, raw = r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        status, raw = e.code, e.read().decode()
    parsed = json.loads(raw) if raw else None
    if save and parsed:
        tok[save] = parsed["sessionToken"]
    ok = status == expect
    all_calls.append(dict(test=(len(results) + 1) if record else None, use_case=use_case, method=method,
                          path=path, body=body, token=token, save=save, expected=expect, status=status,
                          response=parsed))
    if not record:                     # setup steps that are not part of the report
        if not ok:
            print("FAIL (unrecorded)", method, path, status)
            results.append(dict(n=0, use_case=use_case, resources=resources, method=method, url=url,
                                body=body, auth=None, status=status, expected=expect, response=parsed,
                                passed=False))
        return parsed
    results.append(dict(n=len(results) + 1, use_case=use_case, resources=resources, method=method,
                        url=url, body=body, auth=(f"Authorization: Bearer <{token} token>" if token else None),
                        status=status, expected=expect, response=parsed, passed=ok))
    print(("PASS" if ok else "FAIL"), len(results), method, path, status)
    return parsed


def addr(street, city, state, zip_, country="USA"):
    return {"street": street, "city": city, "state": state, "zip": zip_, "country": country}


def t(hours=0, seconds=0):
    """An ISO 8601 UTC time relative to now, so the tests work on any day."""
    d = datetime.now(timezone.utc) + timedelta(hours=hours, seconds=seconds)
    return d.strftime("%Y-%m-%dT%H:%M:%SZ")


def listing(title, cat, qty, exp, start, end, loc):
    return {"title": title, "description": f"{title}, free to a good home", "foodCategory": cat,
            "quantity": qty, "photo": f"https://example.com/photos/{title.lower().replace(' ', '-')}.jpg",
            "pickupWindow": {"start": start, "end": end}, "expirationDate": exp, "pickupLocationId": loc}


def scenarios():
    G, R = "Giver", "Receiver"

    def login(email, pw, role, save, record=True, use_case=None):
        return call(use_case or f"Log in as a {role} ({save})", "sessions", "POST", "/sessions",
                    {"email": email, "password": pw, "role": role}, save=save, expect=201, record=record)

    # ===================================================== AUTHENTICATION
    ann = {"name": "Ann Baker", "email": "ann@example.com", "password": "bread1234", "phone": "412-555-0101"}
    gid = call("[Anyone] Create a Giver account without logging in (Ann)", "givers", "POST", "/givers",
               ann, expect=201)["id"]
    bid = call("[Anyone] Create a Receiver account without logging in (Ben)", "receivers", "POST",
               "/receivers", {"name": "Ben Cho", "email": "ben@example.com", "password": "apples123",
                              "phone": "412-555-0201"}, expect=201)["id"]
    login("ann@example.com", "bread1234", G, "Ann", use_case="[Anyone] Log in as a Giver: returns a session token")
    login("ben@example.com", "apples123", R, "Ben", use_case="[Anyone] Log in as a Receiver: returns a session token")
    call("Log in with the wrong password", "sessions", "POST", "/sessions",
         {"email": "ann@example.com", "password": "wrong-pass", "role": G}, expect=401)
    call("Log in with the wrong role (Ben has no Giver account)", "sessions", "POST", "/sessions",
         {"email": "ben@example.com", "password": "apples123", "role": G}, expect=401)
    call("No token: a protected URL is refused", "givers", "GET", f"/givers/{gid}", expect=401)
    tok["Fake"] = "made-up-token-123"
    call("Made-up token: a protected URL is refused", "givers", "GET", f"/givers/{gid}", token="Fake",
         expect=401)
    call("[Signed-in] The same URL works with a valid token", "givers", "GET", f"/givers/{gid}", token="Ann")
    # lockout: a separate account, 4 failed logins as setup, then the 5th locks it
    call("Setup", "receivers", "POST", "/receivers", {"name": "Lou Park", "email": "lou@example.com",
         "password": "plums1234", "phone": "412-555-0301"}, expect=201, record=False)
    for _ in range(4):
        call("Setup", "sessions", "POST", "/sessions", {"email": "lou@example.com", "password": "nope-nope",
             "role": R}, expect=401, record=False)
    call("5th failed login in a row (after 4 earlier failures) locks the account", "sessions", "POST",
         "/sessions", {"email": "lou@example.com", "password": "nope-nope", "role": R}, expect=401)
    call("A locked account is refused even with the right password", "sessions", "POST", "/sessions",
         {"email": "lou@example.com", "password": "plums1234", "role": R}, expect=423)
    call("[No GET /sessions] Sessions can never be listed or read", "sessions", "GET", "/sessions",
         expect=405)
    tia = call("Setup", "receivers", "POST", "/receivers", {"name": "Tia Wong", "email": "tia@example.com",
         "password": "pears1234", "phone": "412-555-0401"}, expect=201, record=False)["id"]
    login("tia@example.com", "pears1234", R, "Tia", record=False)
    call("[Signed-in] Log out", "sessions", "DELETE", "/sessions/current", token="Tia", expect=204)
    call("The token from that session no longer works", "receivers", "GET", f"/receivers/{tia}", token="Tia",
         expect=401)

    # other users used by the access tests (setup, not in the report)
    gus = call("Setup", "givers", "POST", "/givers", {"name": "Gus Lee", "email": "gus@example.com",
               "password": "grapes123", "phone": "412-555-0102"}, expect=201, record=False)["id"]
    login("gus@example.com", "grapes123", G, "Gus", record=False)
    did = call("Setup", "receivers", "POST", "/receivers", {"name": "Dee Evans", "email": "dee@example.com",
               "password": "carrots123", "phone": "412-555-0202"}, expect=201, record=False)["id"]
    login("dee@example.com", "carrots123", R, "Dee", record=False)

    # ======================================== RESOURCE 1: GIVER, PICKUP LOCATIONS
    call("[That Giver] Update my own account", "givers", "PATCH", f"/givers/{gid}",
         {"phone": "412-555-0199"}, token="Ann")
    call("Another Giver cannot read Ann's account", "givers", "GET", f"/givers/{gid}", token="Gus",
         expect=403)
    call("Another Giver cannot delete Ann's account", "givers", "DELETE", f"/givers/{gid}", token="Gus",
         expect=403)
    call("A Receiver cannot read a Giver's account", "givers", "GET", f"/givers/{gid}", token="Ben",
         expect=403)
    loc_resp = call("[That Giver] Add a pickup location", "givers, pickuplocations", "POST",
                    f"/givers/{gid}/pickuplocations",
                    {"label": "Home", "address": addr("5000 Forbes Ave", "Pittsburgh", "PA", "15213")},
                    token="Ann", expect=201)
    loc = loc_resp["id"]
    call("Another Giver cannot add a location to Ann's account", "givers, pickuplocations", "POST",
         f"/givers/{gid}/pickuplocations",
         {"label": "Mine", "address": addr("1 Main St", "Pittsburgh", "PA", "15213")}, token="Gus",
         expect=403)
    call("Another Giver cannot list Ann's pickup locations", "givers, pickuplocations", "GET",
         f"/givers/{gid}/pickuplocations", token="Gus", expect=403)
    call("A Receiver cannot read a pickup location (exact address)", "pickuplocations", "GET",
         f"/pickuplocations/{loc}", token="Ben", expect=403)
    call("Another Giver cannot change Ann's pickup location", "pickuplocations", "PATCH",
         f"/pickuplocations/{loc}", {"label": "Taken"}, token="Gus", expect=403)
    call("Another Giver cannot delete Ann's pickup location", "pickuplocations", "DELETE",
         f"/pickuplocations/{loc}", token="Gus", expect=403)

    # ======================================== RESOURCE 2: RECEIVER, FAVOURITES
    call("[That Receiver] Read my own account", "receivers", "GET", f"/receivers/{bid}", token="Ben")
    call("Another Receiver cannot read Ben's account", "receivers", "GET", f"/receivers/{bid}",
         token="Dee", expect=403)
    call("A Giver cannot change a Receiver's account", "receivers", "PATCH", f"/receivers/{bid}",
         {"phone": "000"}, token="Ann", expect=403)
    call("Another Receiver cannot delete Ben's account", "receivers", "DELETE", f"/receivers/{bid}",
         token="Dee", expect=403)

    # ======================================== RESOURCE 3: LISTING, CLAIMS, REPORTS
    call("A Receiver cannot create a listing", "listings", "POST", "/listings",
         listing("Sourdough Bread", "Baked Goods", 2, t(24), t(1), t(5), loc), token="Ben", expect=403)
    l1 = call("[Giver] Create a listing", "listings", "POST", "/listings",
              listing("Sourdough Bread", "Baked Goods", 2, t(24), t(1), t(5), loc), token="Ann",
              expect=201)["id"]
    l2 = call("Setup", "listings", "POST", "/listings",
              listing("Garden Tomatoes", "Produce", 10, t(6), t(1), t(5), loc), token="Ann", expect=201,
              record=False)["id"]
    call("[Receiver] List available listings", "listings", "GET", "/listings?pageSize=5", token="Ben")
    call("[Giver] A Giver only sees their own listings (Gus has none)", "listings", "GET", "/listings",
         token="Gus")
    call("Another Giver cannot change Ann's listing", "listings", "PATCH", f"/listings/{l1}",
         {"quantity": 1}, token="Gus", expect=403)
    call("Another Giver cannot delete Ann's listing", "listings", "DELETE", f"/listings/{l1}", token="Gus",
         expect=403)

    fav = call("[That Receiver] Save a listing to favourites", "receivers, favourites", "POST",
               f"/receivers/{bid}/favourites", {"listingId": l2}, token="Ben", expect=201)["id"]
    call("Another Receiver cannot list Ben's favourites", "receivers, favourites", "GET",
         f"/receivers/{bid}/favourites", token="Dee", expect=403)
    call("Another Receiver cannot read Ben's favourite", "favourites", "GET", f"/favourites/{fav}",
         token="Dee", expect=403)
    call("Another Receiver cannot delete Ben's favourite", "favourites", "DELETE", f"/favourites/{fav}",
         token="Dee", expect=403)
    call("[System only] Users cannot remove favourites by listing", "favourites", "DELETE",
         f"/favourites?listingId={l2}", token="Ann", expect=403)

    call("A Giver cannot claim a listing", "listings, claims", "POST", f"/listings/{l1}/claims",
         token="Ann", expect=403)
    c1 = call("[Receiver] Claim a listing", "listings, claims", "POST", f"/listings/{l1}/claims",
              token="Ben", expect=201)["id"]
    call("[Claim holder] Ben now sees the address and Giver contact", "listings", "GET", f"/listings/{l1}",
         token="Ben")
    call("Another Receiver cannot open the claimed listing", "listings", "GET", f"/listings/{l1}",
         token="Dee", expect=403)
    call("[That listing's Giver] List the claims on my listing", "listings, claims", "GET",
         f"/listings/{l1}/claims", token="Ann")
    call("Another Giver cannot list the claims on Ann's listing", "listings, claims", "GET",
         f"/listings/{l1}/claims", token="Gus", expect=403)
    call("Someone not on the claim cannot read it", "claims", "GET", f"/claims/{c1}", token="Dee",
         expect=403)
    call("Someone not on the claim cannot cancel it", "claims", "PATCH", f"/claims/{c1}",
         {"status": "cancelled"}, token="Dee", expect=403)
    call("[Own claims] Dee lists her claims: Ben's claim is not included", "claims", "GET", "/claims",
         token="Dee")
    call("Setup", "claims", "PATCH", f"/claims/{c1}",
         {"giverConfirmed": True}, token="Ann", record=False)
    call("Setup", "claims", "PATCH", f"/claims/{c1}",
         {"receiverConfirmed": True}, token="Ben", record=False)

    r1 = call("[Party on the claim] File a report", "listings, reports", "POST", f"/listings/{l1}/reports",
              {"type": "Other", "description": "Bread was a day older than listed."}, token="Ben",
              expect=201)["id"]
    call("[Party on the claim] Read the report", "reports", "GET", f"/reports/{r1}", token="Ann")
    call("Someone not on the claim cannot read the report", "reports", "GET", f"/reports/{r1}",
         token="Dee", expect=403)
    call("Someone not on the claim cannot list the listing's reports", "listings, reports", "GET",
         f"/listings/{l1}/reports", token="Dee", expect=403)
    call("[Support staff only] A Giver cannot list all reports", "reports", "GET", "/reports", token="Ann",
         expect=403)
    call("[Support staff only] A Giver cannot resolve a report", "reports", "PATCH", f"/reports/{r1}",
         {"status": "Resolved"}, token="Ann", expect=403)

    # ================================================ RESOURCE 4: MESSAGE
    m1 = call("[Receiver on the claim] Send a message", "messages", "POST", "/messages",
              {"claimId": c1, "content": "Hi! I'm outside, blue jacket."}, token="Ben", expect=201)["id"]
    call("Setup", "messages", "POST", "/messages",
         {"claimId": c1, "content": "Coming down now."}, token="Ann", expect=201, record=False)
    call("Someone not on the claim cannot send a message on it", "messages", "POST", "/messages",
         {"claimId": c1, "content": "Can I have some?"}, token="Dee", expect=403)
    call("[Party on the claim] Read the conversation (oldest first, paginated)", "messages", "GET",
         f"/messages?claimId={c1}", token="Ann")
    call("Someone not on the claim cannot read the conversation", "messages", "GET",
         f"/messages?claimId={c1}", token="Dee", expect=403)
    call("Someone not on the claim cannot read one message", "messages", "GET", f"/messages/{m1}",
         token="Dee", expect=403)
    call("[No GET /messages without a Claim ID] Messages are never listed across claims", "messages",
         "GET", "/messages", token="Ann", expect=400)
    call("The other person on the claim cannot delete Ben's message", "messages", "DELETE",
         f"/messages/{m1}", token="Ann", expect=403)
    call("[The sender] Delete my message (soft delete)", "messages", "DELETE", f"/messages/{m1}",
         token="Ben", expect=204)
    call("[No PATCH /messages] Messages cannot be edited", "messages", "PATCH", f"/messages/{m1}",
         {"content": "edited"}, token="Ben", expect=405)

    # ================================================ RESOURCE 5: RATING, RESPONSES
    call("Someone not on the claim cannot rate it", "ratings", "POST", "/ratings",
         {"claimId": c1, "stars": 1}, token="Dee", expect=403)
    rt1 = call("[Receiver on the completed claim] Rate the Giver", "ratings", "POST", "/ratings",
               {"claimId": c1, "stars": 4, "comment": "Friendly and on time."}, token="Ben", expect=201)["id"]
    call("Setup", "ratings", "POST", "/ratings",
         {"claimId": c1, "stars": 5}, token="Ann", expect=201, record=False)
    call("[The rated person] List the ratings I received", "ratings", "GET", "/ratings", token="Ann")
    call("A user cannot list someone else's ratings", "ratings", "GET",
         f"/ratings?ratedPartyId={bid}&ratedPartyRole=Receiver", token="Ann", expect=403)
    call("[The rater] Read the rating I gave", "ratings", "GET", f"/ratings/{rt1}", token="Ben")
    call("Someone who is neither rater nor rated cannot read it", "ratings", "GET", f"/ratings/{rt1}",
         token="Dee", expect=403)
    call("The rater cannot reply to their own rating", "ratings, responses", "POST",
         f"/ratings/{rt1}/responses", {"responseText": "Thanks me!"}, token="Ben", expect=403)
    rs1 = call("[The rated person] Reply to a rating", "ratings, responses", "POST",
               f"/ratings/{rt1}/responses", {"responseText": "Thanks, Ben! Enjoy the bread."}, token="Ann",
               expect=201)["id"]
    call("[The rater] Read the reply", "ratings, responses", "GET", f"/ratings/{rt1}/responses", token="Ben")
    call("Someone who is neither rater nor rated cannot read the reply", "responses", "GET",
         f"/responses/{rs1}", token="Dee", expect=403)
    call("The rater cannot edit the reply (author only)", "responses", "PATCH", f"/responses/{rs1}",
         {"responseText": "changed"}, token="Ben", expect=403)
    call("[The reply's author] Edit my reply", "responses", "PATCH", f"/responses/{rs1}",
         {"responseText": "Thanks, Ben! Come again."}, token="Ann")
    call("The rater cannot delete the reply (author only)", "responses", "DELETE", f"/responses/{rs1}",
         token="Ben", expect=403)

    # ================================================ COMPUTED URLS
    lat, lon = loc_resp["latitude"] + 0.02, loc_resp["longitude"]
    call("[Receiver] Distance to a listing, rounded to 0.5 km", "listings, distance", "GET",
         f"/listings/{l2}/distance?latitude={lat}&longitude={lon}", token="Dee")
    call("A Giver cannot ask for the distance", "listings, distance", "GET",
         f"/listings/{l2}/distance?latitude={lat}&longitude={lon}", token="Ann", expect=403)
    call("[Any signed-in user] Rating summary for Ann", "rating-summaries", "GET",
         f"/rating-summaries?ratedPartyId={gid}&ratedPartyRole=Giver", token="Dee")
    call("Rating summary without logging in", "rating-summaries", "GET",
         f"/rating-summaries?ratedPartyId={gid}&ratedPartyRole=Giver", expect=401)


def main():
    tmp = tempfile.mkdtemp()
    env = dict(os.environ, SHAREBITE_DB=os.path.join(tmp, "test.db"), PORT="8080", DEMO_MODE="0")
    srv = subprocess.Popen([sys.executable, os.path.join(ROOT, "app.py")], env=env,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(50):
            try:
                urllib.request.urlopen(BASE + "/nothing"); break
            except urllib.error.HTTPError:
                break
            except Exception:
                time.sleep(0.2)
        scenarios()
    finally:
        srv.terminate()
    json.dump(results, open(os.path.join(ROOT, "test_report.json"), "w"), indent=2)
    json.dump(all_calls, open(os.path.join(ROOT, "all_calls.json"), "w"), indent=2)
    failed = [r for r in results if not r["passed"]]
    print(f"\n{len(results) - len(failed)}/{len(results)} passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
