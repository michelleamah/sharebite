"""Demo data for ShareBite: Pittsburgh neighbours, listings and past pickups.

Two jobs:
  * seed(conn)                     fills an empty database with a shared community
  * create_demo_account(conn, role) makes a fresh account for one visitor who clicks
                                   "Try as Giver" or "Try as Receiver", with some
                                   history already in it

All times are relative to now, so the demo never looks stale. Seeded people
are made up, and their passwords are random, so nobody can log in as them.

Reset the demo data from the command line:
    python demo_data.py reset          (uses SHAREBITE_DB, default sharebite.db)
"""
import os
import secrets
import sys
from datetime import datetime, timedelta, timezone

from werkzeug.security import generate_password_hash

import mapping


def _when(hours=0.0):
    t = datetime.now(timezone.utc) + timedelta(hours=hours)
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def _unusable_password():
    return generate_password_hash(secrets.token_urlsafe(24))


# Real food photos for the demo listings, matched by title. They are free photos
# from Unsplash (credits in static/img/photos/CREDITS.md). A listing without one,
# or whose photo file is missing, gets the drawing for its kind of food instead.
PHOTOS = {
    "Vegetable lasagna, half tray": "lasagna",
    "Homemade tomato sauce": "tomato-sauce",
    "Two dozen eggs": "eggs",
    "Basmati rice and lentils": "rice-lentils",
    "Sourdough loaves": "sourdough",
    "Blueberry muffins": "blueberry-muffins",
    "Garden tomatoes": "tomatoes",
    "Kale and chard bunch": "kale-chard",
    "Apples from the community garden": "apples",
    "Fresh herbs": "herbs",
    "Chicken noodle soup": "chicken-soup",
    "Canned beans and tomatoes": "canned-goods",
    "Cinnamon rolls": "cinnamon-rolls",
    "Oat milk, unopened": "oat-milk",
    "Zucchini, lots of it": "zucchini",
    "Strawberry jam": "jam",
    "Baked ziti, family size": "baked-ziti",
    "Bananas and oranges": "fruit",
    "Banana bread, two loaves": "banana-bread",
    "Leftover chili": "chili",
}
_PHOTO_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "img", "photos")


def _photo(title, drawing):
    slug = PHOTOS.get(title)
    if slug and os.path.exists(os.path.join(_PHOTO_DIR, f"{slug}.jpg")):
        return f"/img/photos/{slug}.jpg"
    return f"/img/food/{drawing}.svg"


# ------------------------------------------------------------- building blocks
def _person(c, role, name, email, phone, created_days_ago=60):
    table = "givers" if role == "Giver" else "receivers"
    cur = c.execute(f"INSERT INTO {table} (name,email,password_hash,phone,created_date) VALUES (?,?,?,?,?)",
                    (name, email, _unusable_password(), phone, _when(-24 * created_days_ago)))
    return cur.lastrowid


def _location(c, giver_id, label, street, zip_):
    address = {"street": street, "city": "Pittsburgh", "state": "PA", "zip": zip_, "country": "USA"}
    lat, lon, area = mapping.geocode(address)
    cur = c.execute(
        "INSERT INTO pickup_locations (giver_id,label,street,city,state,zip,country,latitude,longitude,"
        "approximate_area,created_date) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (giver_id, label, street, "Pittsburgh", "PA", zip_, "USA", lat, lon, area, _when(-24 * 50)))
    return cur.lastrowid, area


def _listing(c, giver_id, loc, title, description, category, qty, photo,
             start_h, end_h, expires_h, created_h, status="available"):
    """Times are hours from now (negative = in the past)."""
    loc_id, area = loc
    cur = c.execute(
        "INSERT INTO listings (giver_id,pickup_location_id,title,description,food_category,quantity,photo,"
        "pickup_start,pickup_end,expiration_date,approximate_area,status,created_date) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (giver_id, loc_id, title, description, category, qty, _photo(title, photo), _when(start_h), _when(end_h),
         _when(expires_h), area, status, _when(created_h)))
    return cur.lastrowid


def _claim(c, listing_id, receiver_id, claimed_h, status="pending", giver_ok=False, receiver_ok=False):
    cur = c.execute("INSERT INTO claims (listing_id,receiver_id,claim_date,status,giver_confirmed,"
                    "receiver_confirmed) VALUES (?,?,?,?,?,?)",
                    (listing_id, receiver_id, _when(claimed_h), status, int(giver_ok), int(receiver_ok)))
    return cur.lastrowid


def _message(c, claim_id, role, sender_id, text, sent_h):
    c.execute("INSERT INTO messages (claim_id,content,sender_role,sender_id,sent_at) VALUES (?,?,?,?,?)",
              (claim_id, text, role, sender_id, _when(sent_h)))


def _rating(c, claim_id, rater, rated, stars, comment, h):
    """rater and rated are (role, id) pairs."""
    cur = c.execute("INSERT INTO ratings (claim_id,stars,comment,rater_role,rater_id,rated_party_role,"
                    "rated_party_id,date) VALUES (?,?,?,?,?,?,?,?)",
                    (claim_id, stars, comment, rater[0], rater[1], rated[0], rated[1], _when(h)))
    return cur.lastrowid


def _reply(c, rating_id, responder, text, h):
    c.execute("INSERT INTO rating_responses (rating_id,response_text,responder_role,responder_id,date_posted) "
              "VALUES (?,?,?,?,?)", (rating_id, text, responder[0], responder[1], _when(h)))


def _completed_pickup(c, giver, loc, receiver, title, desc, category, qty, photo, days_ago,
                      giver_stars=None, giver_comment=None, receiver_stars=None, receiver_comment=None):
    """A listing that was claimed and picked up `days_ago` days ago, with optional ratings.
    giver_stars is the Giver's rating of the Receiver; receiver_stars the other way round."""
    h = -24 * days_ago
    lid = _listing(c, giver[1], loc, title, desc, category, qty, photo,
                   h + 2, h + 5, h + 8, h - 3, status="completed")
    cid = _claim(c, lid, receiver[1], h, status="completed", giver_ok=True, receiver_ok=True)
    ids = {}
    if receiver_stars:
        ids["of_giver"] = _rating(c, cid, receiver, giver, receiver_stars, receiver_comment, h + 6)
    if giver_stars:
        ids["of_receiver"] = _rating(c, cid, giver, receiver, giver_stars, giver_comment, h + 7)
    return cid, ids


def recompute(c):
    """Rating Aggregation and the counters, for everyone, after seeding."""
    c.executescript("""
        UPDATE givers SET
          active_listing_count=(SELECT COUNT(*) FROM listings l WHERE l.giver_id=givers.id
                                AND l.status IN ('available','claimed')),
          total_listings_posted=(SELECT COUNT(*) FROM listings l WHERE l.giver_id=givers.id),
          average_rating=(SELECT ROUND(AVG(stars),2) FROM ratings r WHERE r.rated_party_role='Giver'
                          AND r.rated_party_id=givers.id);
        UPDATE receivers SET
          active_claim_count=(SELECT COUNT(*) FROM claims cl WHERE cl.receiver_id=receivers.id
                              AND cl.status IN ('pending','disputed')),
          average_rating=(SELECT ROUND(AVG(stars),2) FROM ratings r WHERE r.rated_party_role='Receiver'
                          AND r.rated_party_id=receivers.id);
    """)


# ------------------------------------------------------------ shared community
def _community(c):
    """Returns the seeded people by first name, as (role, id) pairs."""
    G, R = "Giver", "Receiver"
    p = {}
    for name, email, phone in [("Maria Rossi", "maria", "412-555-0111"), ("Dev Patel", "dev", "412-555-0112"),
                               ("Grace Kim", "grace", "412-555-0113"), ("Tom O'Brien", "tom", "412-555-0114"),
                               ("Aisha Johnson", "aisha", "412-555-0115"), ("Lena Novak", "lena", "412-555-0116")]:
        p[name.split()[0]] = (G, _person(c, G, name, f"{email}@demo.sharebite.local", phone))
    for name, email, phone in [("Sam Rivera", "sam", "412-555-0211"), ("Priya Shah", "priya", "412-555-0212"),
                               ("Jordan Lee", "jordan", "412-555-0213"), ("Chris Morgan", "chris", "412-555-0214")]:
        p[name.split()[0]] = (R, _person(c, R, name, f"{email}@demo.sharebite.local", phone))
    return p


def _locations(c, p):
    return {
        "Maria": _location(c, p["Maria"][1], "Home", "4612 Liberty Ave", "15224"),
        "Dev": _location(c, p["Dev"][1], "Home", "2130 Murray Ave", "15217"),
        "Grace": _location(c, p["Grace"][1], "Home", "3920 Butler St", "15201"),
        "Tom": _location(c, p["Tom"][1], "Garden", "7140 Reynolds St", "15208"),
        "Aisha": _location(c, p["Aisha"][1], "Community garden", "1210 Federal St", "15212"),
        "Lena": _location(c, p["Lena"][1], "Apartment", "1820 E Carson St", "15203"),
    }


def seed(c):
    """Fill an empty database with the shared demo community."""
    p = _community(c)
    loc = _locations(c, p)
    gv = lambda n: p[n][1]  # noqa: E731

    # Available listings. (start, end, expires, created) are hours from now.
    available = [
        ("Maria", "Vegetable lasagna, half tray", "Made too much for Sunday dinner. Spinach, ricotta and "
         "mushrooms, no meat. Bring a container if you can.", "Home-Cooked", 1, "lasagna", 1, 4, 10, -2),
        ("Maria", "Homemade tomato sauce", "Three jars of slow-cooked marinara from my garden tomatoes.",
         "Home-Cooked", 3, "jam", 2, 30, 48, -5),
        ("Dev", "Two dozen eggs", "Bought a double pack by mistake. Best by next week.",
         "Groceries", 2, "eggs", 0, 6, 20, -1),
        ("Dev", "Basmati rice and lentils", "Sealed 2 lb bag of rice and a bag of red lentils.",
         "Groceries", 2, "canned", 3, 27, 72, -6),
        ("Grace", "Sourdough loaves", "Two loaves from this morning's bake. Crusty outside, soft inside.",
         "Baked Goods", 2, "bread", 0, 5, 8, -3),
        ("Grace", "Blueberry muffins", "Half a dozen, baked yesterday. Still great warmed up.",
         "Baked Goods", 6, "muffins", 1, 8, 26, -4),
        ("Tom", "Garden tomatoes", "About 3 lb of ripe heirlooms. Some are odd shapes, all taste great.",
         "Produce", 3, "tomatoes", 0, 10, 30, -2),
        ("Tom", "Kale and chard bunch", "Picked fresh this afternoon. Big bunches, no pesticides.",
         "Produce", 2, "greens", 2, 6, 14, -1),
        ("Aisha", "Apples from the community garden", "A full bag of crisp apples. Good for baking or "
         "snacking.", "Produce", 1, "apples", 1, 25, 54, -3),
        ("Aisha", "Fresh herbs", "Basil, mint and parsley bundles. Take one or all three.",
         "Produce", 3, "greens", 3, 9, 36, -1),
        ("Lena", "Chicken noodle soup", "Big pot, made today. About 4 servings, cooled and in containers.",
         "Home-Cooked", 4, "soup", 1, 5, 9, -2),
        ("Lena", "Canned beans and tomatoes", "Moving soon and clearing my pantry. Six cans, all in date.",
         "Groceries", 6, "canned", 4, 48, 70, -8),
        ("Grace", "Cinnamon rolls", "A pan of 8, frosted. Leftover from a brunch.",
         "Baked Goods", 8, "muffins", 20, 26, 30, -1),
        ("Dev", "Oat milk, unopened", "Three cartons, shelf stable. I switched brands.",
         "Groceries", 3, "eggs", 5, 29, 60, -2),
        ("Tom", "Zucchini, lots of it", "The garden is overflowing. Take as many as you want.",
         "Produce", 6, "greens", 21, 30, 44, -1),
        ("Maria", "Strawberry jam", "Two jars of homemade jam, sealed.",
         "Other", 2, "jam", 24, 50, 80, -10),
    ]
    for giver, title, desc, cat, qty, photo, s, e, x, cr in available:
        _listing(c, gv(giver), loc[giver], title, desc, cat, qty, photo, s, e, x, cr)

    # Past pickups with ratings, so profiles have rating summaries.
    _, r = _completed_pickup(c, p["Maria"], loc["Maria"], p["Sam"], "Eggplant parmesan", "Half a pan.",
                             "Home-Cooked", 1, "lasagna", 6, 5, "Sam was lovely and right on time.",
                             5, "Delicious! Maria even included the recipe.")
    _reply(c, r["of_giver"], p["Maria"], "So glad you liked it, Sam!", -24 * 6 + 9)
    _completed_pickup(c, p["Maria"], loc["Maria"], p["Priya"], "Minestrone soup", "Two quarts.",
                      "Home-Cooked", 2, "soup", 12, 5, "Easy pickup, thank you!", 5, "So good on a cold day.")
    _completed_pickup(c, p["Grace"], loc["Grace"], p["Jordan"], "Rye bread", "One loaf.", "Baked Goods", 1,
                      "bread", 4, 4, "Came a bit late, but messaged ahead.", 5, "Best bread in Lawrenceville.")
    _, r = _completed_pickup(c, p["Grace"], loc["Grace"], p["Chris"], "Scones", "A box of 6.", "Baked Goods", 6,
                             "muffins", 9, 5, "Super friendly.", 4, "Tasty, though a little dry.")
    _reply(c, r["of_giver"], p["Grace"], "Thanks for the honest feedback, Chris! Warming them helps.",
           -24 * 9 + 10)
    _completed_pickup(c, p["Tom"], loc["Tom"], p["Sam"], "Cucumbers", "A bag of 8.", "Produce", 8, "greens",
                      3, 5, "Great neighbour.", 5, "Tom gave me gardening tips too!")
    _completed_pickup(c, p["Tom"], loc["Tom"], p["Priya"], "Green beans", "About 2 lb.", "Produce", 2,
                      "greens", 15, None, None, 4, "Fresh and crunchy.")
    _completed_pickup(c, p["Dev"], loc["Dev"], p["Jordan"], "Pasta and sauce", "Pantry clear-out.", "Groceries",
                      4, "canned", 8, 5, "Quick and easy.", 5, "Everything was in date and well packed.")
    _completed_pickup(c, p["Aisha"], loc["Aisha"], p["Chris"], "Pumpkins", "Three small pie pumpkins.",
                      "Produce", 3, "apples", 20, 4, "Good communication.", 5, "The garden is a gem.")
    _completed_pickup(c, p["Lena"], loc["Lena"], p["Priya"], "Bagels", "A dozen, day old.", "Baked Goods", 12,
                      "bread", 5, 5, "Lovely to meet you!", 3, "Pickup spot was hard to find.")

    # One listing that expired unclaimed, for realism in history.
    _listing(c, gv("Lena"), loc["Lena"], "Leftover rice", "One container.", "Home-Cooked", 1, "canned",
             -30, -26, -24, -32, status="expired")
    recompute(c)
    c.commit()


# ---------------------------------------------------------- per-visitor accounts
def _find(c, role, email_prefix):
    table = "givers" if role == "Giver" else "receivers"
    r = c.execute(f"SELECT id FROM {table} WHERE email=?", (f"{email_prefix}@demo.sharebite.local",)).fetchone()
    return (role, r[0])


def _loc_of(c, giver_id):
    r = c.execute("SELECT id, approximate_area FROM pickup_locations WHERE giver_id=? ORDER BY id LIMIT 1",
                  (giver_id,)).fetchone()
    return r[0], r[1]


def create_demo_account(c, role):
    """A fresh account for one visitor, so visitors don't trip over each other.
    Returns its ID. Their own listings and claims are not shown to other visitors
    while they are claimed or finished, so the shared browse page stays tidy."""
    tag = secrets.token_hex(4)
    email = f"demo-{role.lower()}-{tag}@demo.sharebite.local"
    if role == "Receiver":
        me = ("Receiver", _person(c, "Receiver", "Alex (demo)", email, "412-555-0300", created_days_ago=30))
        maria, dev = _find(c, "Giver", "maria"), _find(c, "Giver", "dev")
        # A pending claim with a conversation already started.
        lid = _listing(c, maria[1], _loc_of(c, maria[1]), "Baked ziti, family size",
                       "Leftover from a party, about 6 servings. Kept in the fridge.", "Home-Cooked", 1,
                       "lasagna", -1, 3, 8, -4, status="claimed")
        cid = _claim(c, lid, me[1], -0.75)
        _message(c, cid, "Giver", maria[1], "Hi Alex! I'm home all afternoon. Ring the bell on the side door.", -0.6)
        _message(c, cid, "Receiver", me[1], "Perfect, I'll come by in about an hour. Thank you!", -0.5)
        # A finished pickup: Dev rated Alex, and Alex can rate Dev back and reply.
        _completed_pickup(c, dev, _loc_of(c, dev[1]), me, "Bananas and oranges", "A big bag of fruit.",
                          "Produce", 1, "apples", 2, 5, "Super friendly and right on time.")
        # Two favourites from the shared listings that last longest.
        for (listing_id, exp) in c.execute("SELECT id, expiration_date FROM listings WHERE status='available' "
                                           "AND giver_id NOT IN (SELECT id FROM givers WHERE email LIKE 'demo-%') "
                                           "ORDER BY expiration_date DESC LIMIT 2").fetchall():
            c.execute("INSERT INTO favourites (receiver_id,listing_id,date_saved,listing_expiration) "
                      "VALUES (?,?,?,?)", (me[1], listing_id, _when(-3), exp))
    else:
        me = ("Giver", _person(c, "Giver", "Jamie (demo)", email, "412-555-0400", created_days_ago=30))
        home = _location(c, me[1], "Home", "5520 Walnut St", "15232")
        _location(c, me[1], "Garden plot", "6100 Penn Ave", "15206")
        sam, priya = _find(c, "Receiver", "sam"), _find(c, "Receiver", "priya")
        # A listing someone just claimed, with a question waiting.
        lid = _listing(c, me[1], home, "Banana bread, two loaves", "Baked last night with walnuts.",
                       "Baked Goods", 2, "bread", -1, 4, 10, -5, status="claimed")
        cid = _claim(c, lid, sam[1], -0.5)
        _message(c, cid, "Receiver", sam[1], "Hi Jamie! Could I pick these up in an hour or so?", -0.4)
        # A finished pickup: Priya rated Jamie, and Jamie can rate Priya back and reply.
        _completed_pickup(c, me, home, priya, "Garden tomatoes", "About 2 lb.", "Produce", 2, "tomatoes", 3,
                          receiver_stars=4,
                          receiver_comment="Lovely tomatoes! The pickup spot was a little hard to find.")
        # One that expired without anyone claiming it.
        _listing(c, me[1], home, "Leftover chili", "A big container, mild.", "Home-Cooked", 1, "soup",
                 -30, -26, -24, -34, status="expired")
    recompute(c)
    c.commit()
    return me[1]


# ------------------------------------------------------- demo neighbours respond
# A visitor's demo account talks to made-up neighbours, who can't reply on their
# own. So, in demo mode only, a made-up neighbour answers a visitor's message and
# confirms a pickup once the visitor has. Real accounts are never touched.
SEEDED = "%@demo.sharebite.local"
VISITOR = "demo-%@demo.sharebite.local"

GIVER_REPLIES = [
    "Hi! Yes, that works. I'll leave it in a bag by the front door.",
    "Great, see you then! Text me when you're close.",
    "No problem at all. Enjoy!",
]
RECEIVER_REPLIES = [
    "Thank you so much! That time works for me.",
    "On my way soon. I'll bring a bag.",
    "Got it, thanks again!",
]


def _is(c, role, uid, pattern):
    table = "givers" if role == "Giver" else "receivers"
    r = c.execute(f"SELECT email FROM {table} WHERE id=?", (uid,)).fetchone()
    if r is None:
        return False
    return c.execute("SELECT ? LIKE ?", (r[0], pattern)).fetchone()[0] == 1


def _counterpart(c, claim, role, uid):
    """The other person on the claim, if the sender is a visitor and they are a
    made-up neighbour. Otherwise None."""
    gid = c.execute("SELECT giver_id FROM listings WHERE id=?", (claim["listing_id"],)).fetchone()[0]
    other = ("Receiver", claim["receiver_id"]) if role == "Giver" else ("Giver", gid)
    if not _is(c, role, uid, VISITOR):
        return None
    if _is(c, other[0], other[1], VISITOR) or not _is(c, other[0], other[1], SEEDED):
        return None
    return other


def neighbour_replies(c, claim, role, uid):
    other = _counterpart(c, claim, role, uid)
    if other is None:
        return
    sent = c.execute("SELECT COUNT(*) FROM messages WHERE claim_id=? AND sender_role=? AND sender_id=?",
                     (claim["id"], other[0], other[1])).fetchone()[0]
    replies = GIVER_REPLIES if other[0] == "Giver" else RECEIVER_REPLIES
    c.execute("INSERT INTO messages (claim_id,content,sender_role,sender_id,sent_at) VALUES (?,?,?,?,?)",
              (claim["id"], replies[sent % len(replies)], other[0], other[1], _when(0.0003)))


def neighbour_confirms(c, claim, role, uid):
    other = _counterpart(c, claim, role, uid)
    if other is None:
        return
    col = "giver_confirmed" if other[0] == "Giver" else "receiver_confirmed"
    c.execute(f"UPDATE claims SET {col}=1 WHERE id=?", (claim["id"],))


# ------------------------------------------------------------------ command line
def reset(db_path):
    """Delete the database file and rebuild it with fresh demo data."""
    from app import create_app            # imported here to avoid a circular import
    if os.path.exists(db_path):
        os.remove(db_path)
    os.environ["DEMO_MODE"] = "1"
    create_app(db_path)                    # creates the tables and seeds an empty database


if __name__ == "__main__":
    if sys.argv[1:] != ["reset"]:
        sys.exit("Usage: python demo_data.py reset")
    from dotenv import load_dotenv
    load_dotenv()
    path = os.environ.get("SHAREBITE_DB", "sharebite.db")
    reset(path)
    print(f"Demo data reset in {path}")
