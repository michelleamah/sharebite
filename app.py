"""ShareBite API.

A Flask + SQLite REST API for ShareBite. Every URL checks the session token
(standing in for the API Gateway) and then its own access rule from the
design report. Resources:
  * Sessions (log in / log out)
  * Giver, with Pickup Locations
  * Receiver, with Favourites
  * Listing, with Claims and Reports
  * Message
  * Rating, with Rating Responses
  * Computed: Distance Calculation and Rating Summary

Settings come from environment variables (see .env.example).
Base URL: http://localhost:8080/api
"""
import os
import re
import secrets
import hashlib
import math
import sqlite3
from datetime import datetime, timedelta, timezone

from dotenv import load_dotenv
from flask import Flask, g, jsonify, request
from werkzeug.security import check_password_hash, generate_password_hash

import demo_data
import mapping

# Read settings from a local .env file if there is one. Real environment
# variables (for example on the hosting site, or set by the tests) win.
load_dotenv()

MAX_FAILED_LOGINS = 5
LOCK_MINUTES = 15
SESSION_HOURS = 1
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
ADDRESS_FIELDS = ("street", "city", "state", "zip", "country")
FOOD_CATEGORIES = ("Produce", "Groceries", "Home-Cooked", "Baked Goods", "Other")
REPORT_TYPES = ("No-Show", "Dispute", "Other")
LISTING_STATUSES = ("available", "claimed", "completed", "expired", "deleted")
CLAIM_STATUSES = ("pending", "disputed", "completed", "cancelled")

SCHEMA = """
CREATE TABLE IF NOT EXISTS givers (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  email TEXT NOT NULL UNIQUE,
  password_hash TEXT NOT NULL,
  phone TEXT NOT NULL,
  created_date TEXT NOT NULL,
  average_rating REAL,
  total_listings_posted INTEGER NOT NULL DEFAULT 0,
  active_listing_count INTEGER NOT NULL DEFAULT 0,
  account_status TEXT NOT NULL DEFAULT 'active',
  failed_login_attempts INTEGER NOT NULL DEFAULT 0,
  locked_until TEXT
);
CREATE TABLE IF NOT EXISTS pickup_locations (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  giver_id INTEGER NOT NULL REFERENCES givers(id),
  label TEXT NOT NULL,
  street TEXT NOT NULL, city TEXT NOT NULL, state TEXT NOT NULL,
  zip TEXT NOT NULL, country TEXT NOT NULL,
  latitude REAL NOT NULL, longitude REAL NOT NULL,
  approximate_area TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'active',
  created_date TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS receivers (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  email TEXT NOT NULL UNIQUE,
  password_hash TEXT NOT NULL,
  phone TEXT NOT NULL,
  created_date TEXT NOT NULL,
  average_rating REAL,
  active_claim_count INTEGER NOT NULL DEFAULT 0,
  no_show_count INTEGER NOT NULL DEFAULT 0,
  account_status TEXT NOT NULL DEFAULT 'active',
  failed_login_attempts INTEGER NOT NULL DEFAULT 0,
  locked_until TEXT
);
CREATE TABLE IF NOT EXISTS listings (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  giver_id INTEGER NOT NULL REFERENCES givers(id),
  pickup_location_id INTEGER NOT NULL REFERENCES pickup_locations(id),
  title TEXT NOT NULL,
  description TEXT NOT NULL,
  food_category TEXT NOT NULL,
  quantity INTEGER NOT NULL,
  photo TEXT NOT NULL,
  pickup_start TEXT NOT NULL,
  pickup_end TEXT NOT NULL,
  expiration_date TEXT NOT NULL,
  approximate_area TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'available',
  created_date TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS favourites (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  receiver_id INTEGER NOT NULL REFERENCES receivers(id),
  listing_id INTEGER NOT NULL REFERENCES listings(id),
  date_saved TEXT NOT NULL,
  listing_expiration TEXT NOT NULL,
  UNIQUE (receiver_id, listing_id)
);
CREATE TABLE IF NOT EXISTS claims (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  listing_id INTEGER NOT NULL REFERENCES listings(id),
  receiver_id INTEGER NOT NULL REFERENCES receivers(id),
  claim_date TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending',
  giver_confirmed INTEGER NOT NULL DEFAULT 0,
  receiver_confirmed INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS reports (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  listing_id INTEGER NOT NULL REFERENCES listings(id),
  claim_id INTEGER NOT NULL REFERENCES claims(id),
  type TEXT NOT NULL,
  description TEXT NOT NULL,
  filed_by_role TEXT NOT NULL,
  filed_by_id INTEGER NOT NULL,
  filed_against_role TEXT NOT NULL,
  filed_against_id INTEGER NOT NULL,
  filed_date TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'Open'
);
CREATE TABLE IF NOT EXISTS messages (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  claim_id INTEGER NOT NULL REFERENCES claims(id),
  content TEXT NOT NULL,
  sender_role TEXT NOT NULL,
  sender_id INTEGER NOT NULL,
  sent_at TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'visible'
);
CREATE TABLE IF NOT EXISTS ratings (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  claim_id INTEGER NOT NULL REFERENCES claims(id),
  stars INTEGER NOT NULL,
  comment TEXT,
  rater_role TEXT NOT NULL,
  rater_id INTEGER NOT NULL,
  rated_party_role TEXT NOT NULL,
  rated_party_id INTEGER NOT NULL,
  date TEXT NOT NULL,
  UNIQUE (claim_id, rater_role)
);
CREATE TABLE IF NOT EXISTS rating_responses (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  rating_id INTEGER NOT NULL REFERENCES ratings(id),
  response_text TEXT NOT NULL,
  responder_role TEXT NOT NULL,
  responder_id INTEGER NOT NULL,
  date_posted TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'visible'
);
CREATE TABLE IF NOT EXISTS sessions (
  token_hash TEXT PRIMARY KEY,
  role TEXT NOT NULL,
  user_id INTEGER NOT NULL,
  created_time TEXT NOT NULL,
  expiration_time TEXT NOT NULL
);
"""


def now():
    return datetime.now(timezone.utc)


def iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


class ApiError(Exception):
    def __init__(self, status, code, message):
        self.status, self.code, self.message = status, code, message


STATUS_TEXT = {
    400: "Bad Request", 401: "Unauthorized", 403: "Forbidden", 404: "Not Found",
    405: "Method Not Allowed", 409: "Conflict", 413: "Payload Too Large", 423: "Locked",
}


def error_response(status, code, message):
    body = {
        "errorCode": code,
        "errorMessage": message,
        "httpStatusCode": status,
        "httpStatusMessage": STATUS_TEXT.get(status, "Error"),
    }
    return jsonify(body), status


def create_app(db_path=None):
    # The website (plain HTML, CSS and JavaScript in static/) is served from the
    # site root, next to the API under /api.
    app = Flask(__name__, static_folder="static", static_url_path="")
    app.config["DB_PATH"] = db_path or os.environ.get("SHAREBITE_DB", "sharebite.db")
    # Photos are sent inside the listing as small data URLs, so allow bodies up to 3 MB.
    app.config["MAX_CONTENT_LENGTH"] = 3 * 1024 * 1024

    def db():
        if "db" not in g:
            g.db = sqlite3.connect(app.config["DB_PATH"])
            g.db.row_factory = sqlite3.Row
        return g.db

    # Demo mode (DEMO_MODE=1) fills an empty database with sample data and turns on
    # the one-click "Try as Giver / Receiver" logins.
    app.config["DEMO_MODE"] = os.environ.get("DEMO_MODE", "0") == "1"

    with sqlite3.connect(app.config["DB_PATH"]) as c:
        c.executescript(SCHEMA)
        if app.config["DEMO_MODE"] and c.execute("SELECT COUNT(*) FROM givers").fetchone()[0] == 0:
            demo_data.seed(c)

    @app.teardown_appcontext
    def close_db(_):
        conn = g.pop("db", None)
        if conn is not None:
            conn.close()

    @app.errorhandler(ApiError)
    def handle_api_error(e):
        return error_response(e.status, e.code, e.message)

    @app.errorhandler(404)
    def not_found(_):
        return error_response(404, 1404, "URL not found")

    @app.errorhandler(405)
    def method_not_allowed(_):
        return error_response(405, 1405, "Method not allowed for this URL")

    @app.errorhandler(413)
    def too_large(_):
        return error_response(413, 1430, "The request is too large. Use a smaller photo (under 2 MB)")

    # ------------------------------------------------ authentication (gateway)
    # Stand-in for the API Gateway: every request must carry a valid session
    # token, except the URLs the report marks [Access: Anyone]. URLs that are
    # excluded on purpose ("No GET /sessions" and so on) answer 405 to anyone.
    PUBLIC = {("POST", "create_session"), ("POST", "create_giver"), ("POST", "create_receiver"),
              ("POST", "create_demo_session")}

    @app.before_request
    def gateway_auth_check():
        if not request.path.startswith("/api/"):
            return None          # website files are public; only the API needs a token
        ep = request.endpoint
        if ep is None or request.url_rule is None:
            return None          # unknown URL or method: 404/405 handlers answer
        if (request.method, ep) in PUBLIC or ep.endswith(("_not_allowed", "_not_editable", "_not_deletable")):
            return None
        g.session = current_session()   # raises 401 if missing, invalid or expired
        return None

    # ---------------------------------------------------------------- helpers
    def json_body():
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            raise ApiError(400, 1001, "Request body must be a JSON object")
        return data

    def require_text(data, field):
        v = data.get(field)
        if not isinstance(v, str) or not v.strip():
            raise ApiError(400, 1002, f"'{field}' is required and must be a non-empty string")
        return v.strip()

    def check_email(email):
        if not EMAIL_RE.match(email):
            raise ApiError(400, 1003, "'email' is not a valid email address")

    def check_password(pw):
        if not isinstance(pw, str) or len(pw) < 8:
            raise ApiError(400, 1004, "'password' must be a string of at least 8 characters")

    def reject_unknown(data, allowed):
        extra = sorted(set(data) - set(allowed))
        if extra:
            raise ApiError(400, 1005, f"These fields are not allowed here: {', '.join(extra)}")

    def parse_address(a, partial=False):
        if not isinstance(a, dict):
            raise ApiError(400, 1006, "'address' must be an object")
        reject_unknown(a, ADDRESS_FIELDS)
        out = {}
        for f in ADDRESS_FIELDS:
            if f in a or not partial:
                out[f] = require_text(a, f)
        return out


    def giver_json(r):
        return {
            "id": r["id"], "name": r["name"], "email": r["email"], "phone": r["phone"],
            "createdDate": r["created_date"], "averageRating": r["average_rating"],
            "totalListingsPosted": r["total_listings_posted"],
            "activeListingCount": r["active_listing_count"],
            "accountStatus": r["account_status"],
        }

    def location_json(r):
        return {
            "id": r["id"], "giverId": r["giver_id"], "label": r["label"],
            "address": {"street": r["street"], "city": r["city"], "state": r["state"],
                        "zip": r["zip"], "country": r["country"]},
            "latitude": r["latitude"], "longitude": r["longitude"],
            "approximateArea": r["approximate_area"], "status": r["status"],
            "createdDate": r["created_date"],
        }

    def current_session():
        h = request.headers.get("Authorization", "")
        if not h.startswith("Bearer ") or len(h) < 8:
            raise ApiError(401, 1401, "Missing or malformed Authorization header")
        th = hashlib.sha256(h[7:].encode()).hexdigest()
        s = db().execute("SELECT * FROM sessions WHERE token_hash=?", (th,)).fetchone()
        if s is None or s["expiration_time"] <= iso(now()):
            raise ApiError(401, 1402, "Session token is invalid or expired")
        return s

    def require_giver(giver_id):
        """Access: that Giver only."""
        s = current_session()
        if s["role"] != "Giver" or s["user_id"] != giver_id:
            raise ApiError(403, 1403, "You may only access your own account")
        return s

    def get_active_giver(giver_id):
        r = db().execute("SELECT * FROM givers WHERE id=? AND account_status='active'",
                         (giver_id,)).fetchone()
        if r is None:
            raise ApiError(404, 1404, "Giver not found")
        return r

    def get_active_location(loc_id):
        r = db().execute("SELECT * FROM pickup_locations WHERE id=? AND status='active'",
                         (loc_id,)).fetchone()
        if r is None:
            raise ApiError(404, 1404, "Pickup location not found")
        return r

    # --------------------------------------------------------------- sessions
    @app.post("/api/sessions")
    def create_session():
        """Log in. Access: anyone."""
        d = json_body()
        reject_unknown(d, ("email", "password", "role"))
        email = require_text(d, "email").lower()
        password = d.get("password")
        role = require_text(d, "role")
        if not isinstance(password, str) or not password:
            raise ApiError(400, 1002, "'password' is required")
        if role not in ("Giver", "Receiver"):
            raise ApiError(400, 1007, "'role' must be Giver or Receiver")
        table = "givers" if role == "Giver" else "receivers"
        c = db()
        u = c.execute(f"SELECT * FROM {table} WHERE email=? AND account_status='active'",
                      (email,)).fetchone()
        if u is None:
            raise ApiError(401, 1409, "Email or password is incorrect")
        if u["locked_until"] and u["locked_until"] > iso(now()):
            raise ApiError(423, 1423, "Account is locked after too many failed logins. Try again later")
        if not check_password_hash(u["password_hash"], password):
            attempts = u["failed_login_attempts"] + 1
            locked = None
            if attempts >= MAX_FAILED_LOGINS:
                locked, attempts = iso(now() + timedelta(minutes=LOCK_MINUTES)), 0
            c.execute(f"UPDATE {table} SET failed_login_attempts=?, locked_until=? WHERE id=?",
                      (attempts, locked, u["id"]))
            c.commit()
            raise ApiError(401, 1409, "Email or password is incorrect")
        c.execute(f"UPDATE {table} SET failed_login_attempts=0, locked_until=NULL WHERE id=?",
                  (u["id"],))
        return jsonify(start_session(c, role, u["id"])), 201

    def start_session(c, role, user_id):
        """Creates a session and returns it. Only a hash of the token is stored."""
        token = secrets.token_urlsafe(32)
        created, expires = now(), now() + timedelta(hours=SESSION_HOURS)
        c.execute("INSERT INTO sessions VALUES (?,?,?,?,?)",
                  (hashlib.sha256(token.encode()).hexdigest(), role, user_id, iso(created), iso(expires)))
        c.commit()
        return {"sessionToken": token, "role": role, "userId": user_id,
                "createdTime": iso(created), "expirationTime": iso(expires)}

    @app.post("/api/demo-sessions")
    def create_demo_session():
        """Demo mode only: makes a fresh demo account with some history and logs it in,
        so visitors can explore without signing up. Access: anyone."""
        if not app.config["DEMO_MODE"]:
            raise ApiError(404, 1404, "Demo mode is turned off")
        d = json_body()
        reject_unknown(d, ("role",))
        role = d.get("role")
        if role not in ("Giver", "Receiver"):
            raise ApiError(400, 1007, "'role' must be Giver or Receiver")
        c = db()
        uid = demo_data.create_demo_account(c, role)
        return jsonify({**start_session(c, role, uid), "demo": True}), 201

    @app.delete("/api/sessions/current")
    def delete_session():
        """Log out. Access: any signed-in user. Permanent delete of the session."""
        s = current_session()
        db().execute("DELETE FROM sessions WHERE token_hash=?", (s["token_hash"],))
        db().commit()
        return "", 204

    @app.route("/api/sessions", methods=["GET", "PATCH"])
    def sessions_not_allowed():
        raise ApiError(405, 1405, "Sessions can never be listed, read or edited")

    # ----------------------------------------------------------------- givers
    @app.post("/api/givers")
    def create_giver():
        """Create a Giver account. Access: anyone."""
        d = json_body()
        reject_unknown(d, ("name", "email", "password", "phone"))
        name, email = require_text(d, "name"), require_text(d, "email").lower()
        phone = require_text(d, "phone")
        check_email(email)
        check_password(d.get("password"))
        c = db()
        if c.execute("SELECT 1 FROM givers WHERE email=?", (email,)).fetchone():
            raise ApiError(409, 1409, "A Giver with this email already exists")
        cur = c.execute(
            "INSERT INTO givers (name,email,password_hash,phone,created_date) VALUES (?,?,?,?,?)",
            (name, email, generate_password_hash(d["password"]), phone, iso(now())))
        c.commit()
        r = c.execute("SELECT * FROM givers WHERE id=?", (cur.lastrowid,)).fetchone()
        return jsonify(giver_json(r)), 201

    @app.get("/api/givers/<int:giver_id>")
    def get_giver(giver_id):
        """Access: that Giver."""
        require_giver(giver_id)
        get_active_giver(giver_id)
        refresh_giver_counts(giver_id)
        return jsonify(giver_json(get_active_giver(giver_id)))

    @app.patch("/api/givers/<int:giver_id>")
    def update_giver(giver_id):
        """Update name, phone or password. Access: that Giver."""
        require_giver(giver_id)
        get_active_giver(giver_id)
        d = json_body()
        reject_unknown(d, ("name", "phone", "password"))
        if not d:
            raise ApiError(400, 1010, "Send at least one of name, phone, password")
        sets, vals = [], []
        if "name" in d:
            sets.append("name=?"); vals.append(require_text(d, "name"))
        if "phone" in d:
            sets.append("phone=?"); vals.append(require_text(d, "phone"))
        if "password" in d:
            check_password(d["password"])
            sets.append("password_hash=?"); vals.append(generate_password_hash(d["password"]))
        c = db()
        c.execute(f"UPDATE givers SET {', '.join(sets)} WHERE id=?", (*vals, giver_id))
        c.commit()
        return jsonify(giver_json(get_active_giver(giver_id)))

    @app.delete("/api/givers/<int:giver_id>")
    def delete_giver(giver_id):
        """Soft delete. Allowed only if Active Listing Count is zero. Access: that Giver."""
        require_giver(giver_id)
        refresh_giver_counts(giver_id)
        r = get_active_giver(giver_id)
        if r["active_listing_count"] > 0:
            raise ApiError(409, 1411, "Giver still has active listings")
        c = db()
        c.execute("UPDATE givers SET account_status='deactivated' WHERE id=?", (giver_id,))
        c.execute("DELETE FROM sessions WHERE role='Giver' AND user_id=?", (giver_id,))
        c.commit()
        return "", 204

    @app.route("/api/givers", methods=["GET", "PATCH", "PUT", "DELETE"])
    def givers_collection_not_allowed():
        raise ApiError(405, 1405, "Giver emails and phone numbers are private, so the list is never exposed")

    # -------------------------------------------------------- pickup locations
    @app.post("/api/givers/<int:giver_id>/pickuplocations")
    def create_location(giver_id):
        """Access: that Giver."""
        require_giver(giver_id)
        get_active_giver(giver_id)
        d = json_body()
        reject_unknown(d, ("label", "address"))
        label = require_text(d, "label")
        addr = parse_address(d.get("address"))
        lat, lon, area = mapping.geocode(addr)
        c = db()
        cur = c.execute(
            "INSERT INTO pickup_locations (giver_id,label,street,city,state,zip,country,"
            "latitude,longitude,approximate_area,created_date) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (giver_id, label, addr["street"], addr["city"], addr["state"], addr["zip"],
             addr["country"], lat, lon, area, iso(now())))
        c.commit()
        r = c.execute("SELECT * FROM pickup_locations WHERE id=?", (cur.lastrowid,)).fetchone()
        return jsonify(location_json(r)), 201

    @app.get("/api/givers/<int:giver_id>/pickuplocations")
    def list_locations(giver_id):
        """Pagination, sort by label (default) or createdDate, filter by status. Access: that Giver."""
        require_giver(giver_id)
        get_active_giver(giver_id)
        q = request.args
        reject = sorted(set(q) - {"page", "pageSize", "sortBy", "order", "status"})
        if reject:
            raise ApiError(400, 1020, f"Unknown query parameters: {', '.join(reject)}")
        try:
            page, size = int(q.get("page", 1)), int(q.get("pageSize", 20))
        except ValueError:
            raise ApiError(400, 1021, "'page' and 'pageSize' must be integers")
        if page < 1 or not 1 <= size <= 100:
            raise ApiError(400, 1021, "'page' must be >= 1 and 'pageSize' between 1 and 100")
        sort_by = q.get("sortBy", "label")
        order = q.get("order", "asc").lower()
        status = q.get("status", "active")
        if sort_by not in ("label", "createdDate"):
            raise ApiError(400, 1022, "'sortBy' must be label or createdDate")
        if order not in ("asc", "desc"):
            raise ApiError(400, 1022, "'order' must be asc or desc")
        if status not in ("active", "deleted"):
            raise ApiError(400, 1023, "'status' must be active or deleted")
        col = {"label": "label COLLATE NOCASE", "createdDate": "created_date"}[sort_by]
        c = db()
        total = c.execute("SELECT COUNT(*) FROM pickup_locations WHERE giver_id=? AND status=?",
                          (giver_id, status)).fetchone()[0]
        rows = c.execute(
            f"SELECT * FROM pickup_locations WHERE giver_id=? AND status=? "
            f"ORDER BY {col} {order.upper()}, id {order.upper()} LIMIT ? OFFSET ?",
            (giver_id, status, size, (page - 1) * size)).fetchall()
        return jsonify({"data": [location_json(r) for r in rows], "count": total,
                        "page": page, "pageSize": size, "success": True, "httpStatusCode": 200})

    @app.get("/api/pickuplocations/<int:loc_id>")
    def get_location(loc_id):
        """Access: that Giver (the system-only readers are not built in this homework)."""
        s = current_session()
        r = get_active_location(loc_id)
        if s["role"] != "Giver" or s["user_id"] != r["giver_id"]:
            raise ApiError(403, 1403, "You may only access your own pickup locations")
        return jsonify(location_json(r))

    @app.patch("/api/pickuplocations/<int:loc_id>")
    def update_location(loc_id):
        """Update label and/or address. Access: that Giver."""
        s = current_session()
        r = get_active_location(loc_id)
        if s["role"] != "Giver" or s["user_id"] != r["giver_id"]:
            raise ApiError(403, 1403, "You may only change your own pickup locations")
        d = json_body()
        reject_unknown(d, ("label", "address"))
        if not d:
            raise ApiError(400, 1010, "Send at least one of label, address")
        label = require_text(d, "label") if "label" in d else r["label"]
        addr = {f: r[f] for f in ADDRESS_FIELDS}
        if "address" in d:
            addr.update(parse_address(d["address"], partial=True))
        lat, lon, area = mapping.geocode(addr)
        c = db()
        c.execute("UPDATE pickup_locations SET label=?,street=?,city=?,state=?,zip=?,country=?,"
                  "latitude=?,longitude=?,approximate_area=? WHERE id=?",
                  (label, addr["street"], addr["city"], addr["state"], addr["zip"], addr["country"],
                   lat, lon, area, loc_id))
        c.commit()
        return jsonify(location_json(get_active_location(loc_id)))

    @app.delete("/api/pickuplocations/<int:loc_id>")
    def delete_location(loc_id):
        """Soft delete. Access: that Giver.

        Refused while an available or claimed listing still uses this location
        (the check the Listing Lifecycle Workflow runs in the full system).
        """
        s = current_session()
        r = get_active_location(loc_id)
        if s["role"] != "Giver" or s["user_id"] != r["giver_id"]:
            raise ApiError(403, 1403, "You may only delete your own pickup locations")
        expire_listings()
        c = db()
        if c.execute("SELECT 1 FROM listings WHERE pickup_location_id=? AND status IN "
                     "('available','claimed')", (loc_id,)).fetchone():
            raise ApiError(409, 1412, "An available or claimed listing still uses this pickup location")
        c.execute("UPDATE pickup_locations SET status='deleted' WHERE id=?", (loc_id,))
        c.commit()
        return "", 204

    @app.route("/api/pickuplocations", methods=["GET", "POST", "PATCH", "DELETE"])
    def locations_collection_not_allowed():
        raise ApiError(405, 1405, "Pickup locations are only created and listed through their Giver")

    # ======================================================= 6B shared helpers
    def parse_time(data, field):
        """ISO 8601 date-time with a time zone, returned as UTC 'YYYY-MM-DDTHH:MM:SSZ'."""
        v = data.get(field)
        if not isinstance(v, str):
            raise ApiError(400, 1030, f"'{field}' is required and must be an ISO 8601 date-time")
        try:
            dt = datetime.fromisoformat(v.replace("Z", "+00:00"))
        except ValueError:
            raise ApiError(400, 1030, f"'{field}' is not a valid ISO 8601 date-time")
        if dt.tzinfo is None:
            raise ApiError(400, 1030, f"'{field}' must include a time zone, for example 2026-11-21T18:00:00Z")
        return iso(dt.astimezone(timezone.utc))

    def paging(q, allowed, sort_cols, default_sort, default_orders):
        """Validates query parameters and returns (page, size, ORDER BY clause).

        default_orders gives each sort field's natural order, for example
        expiration soonest first (asc) and dates saved newest first (desc).
        """
        extra = sorted(set(q) - set(allowed) - {"page", "pageSize", "sortBy", "order"})
        if extra:
            raise ApiError(400, 1020, f"Unknown query parameters: {', '.join(extra)}")
        try:
            page, size = int(q.get("page", 1)), int(q.get("pageSize", 20))
        except ValueError:
            raise ApiError(400, 1021, "'page' and 'pageSize' must be integers")
        if page < 1 or not 1 <= size <= 100:
            raise ApiError(400, 1021, "'page' must be >= 1 and 'pageSize' between 1 and 100")
        sort_by = q.get("sortBy", default_sort)
        if sort_by not in sort_cols:
            raise ApiError(400, 1022, f"'sortBy' must be one of: {', '.join(sort_cols)}")
        order = q.get("order", default_orders[sort_by]).lower()
        if order not in ("asc", "desc"):
            raise ApiError(400, 1022, "'order' must be asc or desc")
        o = order.upper()
        return page, size, f"ORDER BY {sort_cols[sort_by]} {o}, id {o}"

    def page_response(rows, total, page, size, to_json):
        return jsonify({"data": [to_json(r) for r in rows], "count": total, "page": page,
                        "pageSize": size, "success": True, "httpStatusCode": 200})

    def run_page(where, params, order_by, page, size, table):
        c = db()
        total = c.execute(f"SELECT COUNT(*) FROM {table} WHERE {where}", params).fetchone()[0]
        rows = c.execute(f"SELECT * FROM {table} WHERE {where} {order_by} LIMIT ? OFFSET ?",
                         (*params, size, (page - 1) * size)).fetchall()
        return rows, total

    def remove_favourites_for(listing_id):
        """What DELETE /favourites?listingId= does in the full system."""
        db().execute("DELETE FROM favourites WHERE listing_id=?", (listing_id,))

    def expire_listings():
        """Stand-in for the Listing Expiration scheduler: available listings past
        their expiration time become expired, and their favourites are removed."""
        c = db()
        ids = [r[0] for r in c.execute(
            "SELECT id FROM listings WHERE status='available' AND expiration_date<=?",
            (iso(now()),)).fetchall()]
        for lid in ids:
            c.execute("UPDATE listings SET status='expired' WHERE id=?", (lid,))
            remove_favourites_for(lid)
        if ids:
            c.commit()

    def refresh_giver_counts(giver_id):
        c = db()
        c.execute(
            "UPDATE givers SET active_listing_count=(SELECT COUNT(*) FROM listings WHERE giver_id=? "
            "AND status IN ('available','claimed')), total_listings_posted=(SELECT COUNT(*) FROM "
            "listings WHERE giver_id=?) WHERE id=?", (giver_id, giver_id, giver_id))
        c.commit()

    def refresh_receiver_counts(receiver_id):
        c = db()
        c.execute(
            "UPDATE receivers SET active_claim_count=(SELECT COUNT(*) FROM claims WHERE receiver_id=? "
            "AND status IN ('pending','disputed')) WHERE id=?", (receiver_id, receiver_id))
        c.commit()

    # ============================================================== receivers
    def receiver_json(r):
        return {
            "id": r["id"], "name": r["name"], "email": r["email"], "phone": r["phone"],
            "createdDate": r["created_date"], "averageRating": r["average_rating"],
            "activeClaimCount": r["active_claim_count"], "noShowCount": r["no_show_count"],
            "accountStatus": r["account_status"],
        }

    def require_receiver(receiver_id):
        """Access: that Receiver only."""
        s = current_session()
        if s["role"] != "Receiver" or s["user_id"] != receiver_id:
            raise ApiError(403, 1403, "You may only access your own account")
        return s

    def get_active_receiver(receiver_id):
        r = db().execute("SELECT * FROM receivers WHERE id=? AND account_status='active'",
                         (receiver_id,)).fetchone()
        if r is None:
            raise ApiError(404, 1404, "Receiver not found")
        return r

    @app.post("/api/receivers")
    def create_receiver():
        """Create a Receiver account. Access: anyone."""
        d = json_body()
        reject_unknown(d, ("name", "email", "password", "phone"))
        name, email = require_text(d, "name"), require_text(d, "email").lower()
        phone = require_text(d, "phone")
        check_email(email)
        check_password(d.get("password"))
        c = db()
        if c.execute("SELECT 1 FROM receivers WHERE email=?", (email,)).fetchone():
            raise ApiError(409, 1409, "A Receiver with this email already exists")
        cur = c.execute(
            "INSERT INTO receivers (name,email,password_hash,phone,created_date) VALUES (?,?,?,?,?)",
            (name, email, generate_password_hash(d["password"]), phone, iso(now())))
        c.commit()
        r = c.execute("SELECT * FROM receivers WHERE id=?", (cur.lastrowid,)).fetchone()
        return jsonify(receiver_json(r)), 201

    @app.get("/api/receivers/<int:receiver_id>")
    def get_receiver(receiver_id):
        """Access: that Receiver."""
        require_receiver(receiver_id)
        get_active_receiver(receiver_id)
        refresh_receiver_counts(receiver_id)
        return jsonify(receiver_json(get_active_receiver(receiver_id)))

    @app.patch("/api/receivers/<int:receiver_id>")
    def update_receiver(receiver_id):
        """Update name, phone or password. Access: that Receiver."""
        require_receiver(receiver_id)
        get_active_receiver(receiver_id)
        d = json_body()
        reject_unknown(d, ("name", "phone", "password"))
        if not d:
            raise ApiError(400, 1010, "Send at least one of name, phone, password")
        sets, vals = [], []
        if "name" in d:
            sets.append("name=?"); vals.append(require_text(d, "name"))
        if "phone" in d:
            sets.append("phone=?"); vals.append(require_text(d, "phone"))
        if "password" in d:
            check_password(d["password"])
            sets.append("password_hash=?"); vals.append(generate_password_hash(d["password"]))
        c = db()
        c.execute(f"UPDATE receivers SET {', '.join(sets)} WHERE id=?", (*vals, receiver_id))
        c.commit()
        return jsonify(receiver_json(get_active_receiver(receiver_id)))

    @app.delete("/api/receivers/<int:receiver_id>")
    def delete_receiver(receiver_id):
        """Soft delete. Allowed only if Active Claim Count is zero. Access: that Receiver."""
        require_receiver(receiver_id)
        get_active_receiver(receiver_id)
        refresh_receiver_counts(receiver_id)
        if get_active_receiver(receiver_id)["active_claim_count"] > 0:
            raise ApiError(409, 1413, "Receiver still has active claims")
        c = db()
        c.execute("UPDATE receivers SET account_status='deactivated' WHERE id=?", (receiver_id,))
        c.execute("DELETE FROM favourites WHERE receiver_id=?", (receiver_id,))
        c.execute("DELETE FROM sessions WHERE role='Receiver' AND user_id=?", (receiver_id,))
        c.commit()
        return "", 204

    @app.route("/api/receivers", methods=["GET", "PATCH", "PUT", "DELETE"])
    def receivers_collection_not_allowed():
        raise ApiError(405, 1405, "Receiver emails and phone numbers are private, so the list is never exposed")

    # ------------------------------------------------------------- favourites
    def favourite_json(r):
        exp = datetime.strptime(r["listing_expiration"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        left = int((exp - now()).total_seconds() // 60)
        return {"id": r["id"], "receiverId": r["receiver_id"], "listingId": r["listing_id"],
                "dateSaved": r["date_saved"], "listingExpiration": r["listing_expiration"],
                "minutesRemaining": max(left, 0), "listing": listing_summary(r["listing_id"])}

    def get_own_favourite(fav_id):
        s = current_session()
        r = db().execute("SELECT * FROM favourites WHERE id=?", (fav_id,)).fetchone()
        if r is None:
            raise ApiError(404, 1404, "Favourite not found")
        if s["role"] != "Receiver" or s["user_id"] != r["receiver_id"]:
            raise ApiError(403, 1403, "You may only access your own favourites")
        return r

    @app.post("/api/receivers/<int:receiver_id>/favourites")
    def create_favourite(receiver_id):
        """Save an available listing. Access: that Receiver (Listing Search checks the listing)."""
        require_receiver(receiver_id)
        get_active_receiver(receiver_id)
        d = json_body()
        reject_unknown(d, ("listingId",))
        lid = d.get("listingId")
        if not isinstance(lid, int) or isinstance(lid, bool):
            raise ApiError(400, 1031, "'listingId' is required and must be an integer")
        expire_listings()
        c = db()
        lst = c.execute("SELECT * FROM listings WHERE id=? AND status!='deleted'", (lid,)).fetchone()
        if lst is None:
            raise ApiError(404, 1404, "Listing not found")
        if lst["status"] != "available":
            raise ApiError(409, 1414, f"Only available listings can be saved (this one is {lst['status']})")
        if c.execute("SELECT 1 FROM favourites WHERE receiver_id=? AND listing_id=?",
                     (receiver_id, lid)).fetchone():
            raise ApiError(409, 1415, "This listing is already in your favourites")
        cur = c.execute("INSERT INTO favourites (receiver_id,listing_id,date_saved,listing_expiration) "
                        "VALUES (?,?,?,?)", (receiver_id, lid, iso(now()), lst["expiration_date"]))
        c.commit()
        r = c.execute("SELECT * FROM favourites WHERE id=?", (cur.lastrowid,)).fetchone()
        return jsonify(favourite_json(r)), 201

    @app.get("/api/receivers/<int:receiver_id>/favourites")
    def list_favourites(receiver_id):
        """Pagination; sort by listingExpiration (default, soonest first) or dateSaved
        (newest first). Access: that Receiver."""
        require_receiver(receiver_id)
        get_active_receiver(receiver_id)
        expire_listings()
        page, size, order_by = paging(
            request.args, (), {"listingExpiration": "listing_expiration", "dateSaved": "date_saved"},
            "listingExpiration", {"listingExpiration": "asc", "dateSaved": "desc"})
        rows, total = run_page("receiver_id=?", (receiver_id,), order_by, page, size, "favourites")
        return page_response(rows, total, page, size, favourite_json)

    @app.get("/api/favourites/<int:fav_id>")
    def get_favourite(fav_id):
        """Access: that Receiver."""
        return jsonify(favourite_json(get_own_favourite(fav_id)))

    @app.delete("/api/favourites/<int:fav_id>")
    def delete_favourite(fav_id):
        """Permanent delete: nothing else depends on a favourite. Access: that Receiver."""
        get_own_favourite(fav_id)
        c = db()
        c.execute("DELETE FROM favourites WHERE id=?", (fav_id,))
        c.commit()
        return "", 204

    @app.delete("/api/favourites")
    def delete_favourites_by_listing():
        """System only. In this build the system does this itself when a listing is
        claimed, deleted or expires, so users who call it are refused."""
        current_session()
        raise ApiError(403, 1403, "Only system services can remove favourites by listing")

    @app.route("/api/favourites", methods=["GET", "POST", "PATCH"])
    def favourites_collection_not_allowed():
        raise ApiError(405, 1405, "Favourites are only created and listed through their Receiver")

    @app.route("/api/favourites/<int:fav_id>", methods=["PATCH", "PUT"])
    def favourite_not_editable(fav_id):
        raise ApiError(405, 1405, "A favourite has nothing to edit; remove it and save the listing again")

    # =============================================================== listings
    LISTING_FIELDS = ("title", "description", "foodCategory", "quantity", "photo",
                      "pickupWindow", "expirationDate", "pickupLocationId")

    def listing_json(r):
        return {
            "id": r["id"], "giverId": r["giver_id"], "pickupLocationId": r["pickup_location_id"],
            "title": r["title"], "description": r["description"], "foodCategory": r["food_category"],
            "quantity": r["quantity"], "photo": r["photo"],
            "pickupWindow": {"start": r["pickup_start"], "end": r["pickup_end"]},
            "expirationDate": r["expiration_date"], "approximateArea": r["approximate_area"],
            "status": r["status"], "createdDate": r["created_date"],
        }

    def listing_summary(listing_id):
        """The public card details of a listing, shown with a claim or favourite so the
        screens can list them without one extra call each (Activity Dashboard).
        Never includes the address or contact details."""
        r = db().execute("SELECT * FROM listings WHERE id=?", (listing_id,)).fetchone()
        return {"id": r["id"], "title": r["title"], "foodCategory": r["food_category"],
                "quantity": r["quantity"], "photo": r["photo"],
                "approximateArea": r["approximate_area"],
                "pickupWindow": {"start": r["pickup_start"], "end": r["pickup_end"]},
                "expirationDate": r["expiration_date"], "status": r["status"]}

    def party_name(role, uid):
        """A Giver's or Receiver's name. Only shown to the people on a shared claim."""
        table = "givers" if role == "Giver" else "receivers"
        r = db().execute(f"SELECT name FROM {table} WHERE id=?", (uid,)).fetchone()
        return r["name"] if r else None

    def claim_brief(cl):
        return {"id": cl["id"], "status": cl["status"],
                "giverConfirmed": bool(cl["giver_confirmed"]),
                "receiverConfirmed": bool(cl["receiver_confirmed"])}

    def active_claim(listing_id):
        return db().execute("SELECT * FROM claims WHERE listing_id=? AND status!='cancelled' "
                            "ORDER BY id DESC LIMIT 1", (listing_id,)).fetchone()

    def get_listing(listing_id):
        expire_listings()
        r = db().execute("SELECT * FROM listings WHERE id=? AND status!='deleted'",
                         (listing_id,)).fetchone()
        if r is None:
            raise ApiError(404, 1404, "Listing not found")
        return r

    def read_listing_fields(d, giver_id, current=None):
        """Validates a full (create) or partial (update) listing body."""
        out = {}
        partial = current is not None
        for f in ("title", "description", "photo"):
            if f in d or not partial:
                out[f] = require_text(d, f)
        if "photo" in out and not out["photo"].startswith(("https://", "http://", "/", "data:image/")):
            raise ApiError(400, 1048, "'photo' must be an image URL or an uploaded image")
        if "foodCategory" in d or not partial:
            fc = d.get("foodCategory")
            if fc not in FOOD_CATEGORIES:
                raise ApiError(400, 1032, f"'foodCategory' must be one of: {', '.join(FOOD_CATEGORIES)}")
            out["food_category"] = fc
        if "quantity" in d or not partial:
            q = d.get("quantity")
            if not isinstance(q, int) or isinstance(q, bool) or q < 1:
                raise ApiError(400, 1033, "'quantity' must be a whole number of at least 1")
            out["quantity"] = q
        if "pickupWindow" in d or not partial:
            w = d.get("pickupWindow")
            if not isinstance(w, dict):
                raise ApiError(400, 1034, "'pickupWindow' must be an object with start and end")
            reject_unknown(w, ("start", "end"))
            out["pickup_start"], out["pickup_end"] = parse_time(w, "start"), parse_time(w, "end")
            if out["pickup_end"] <= out["pickup_start"]:
                raise ApiError(400, 1034, "The pickup window must end after it starts")
        if "expirationDate" in d or not partial:
            out["expiration_date"] = parse_time(d, "expirationDate")
            if out["expiration_date"] <= iso(now()):
                raise ApiError(400, 1035, "'expirationDate' must be in the future")
        if "pickupLocationId" in d or not partial:
            pid = d.get("pickupLocationId")
            if not isinstance(pid, int) or isinstance(pid, bool):
                raise ApiError(400, 1036, "'pickupLocationId' is required and must be an integer")
            loc = db().execute("SELECT * FROM pickup_locations WHERE id=? AND status='active'",
                               (pid,)).fetchone()
            if loc is None or loc["giver_id"] != giver_id:
                raise ApiError(400, 1036, "'pickupLocationId' must be one of your own active pickup locations")
            out["pickup_location_id"] = pid
            out["approximate_area"] = loc["approximate_area"]
        return out

    @app.post("/api/listings")
    def create_listing():
        """Access: Giver. The Approximate Area is copied from the pickup location."""
        s = current_session()
        if s["role"] != "Giver":
            raise ApiError(403, 1403, "Only Givers can create listings")
        get_active_giver(s["user_id"])
        d = json_body()
        reject_unknown(d, LISTING_FIELDS)
        f = read_listing_fields(d, s["user_id"])
        c = db()
        cur = c.execute(
            "INSERT INTO listings (giver_id,pickup_location_id,title,description,food_category,quantity,"
            "photo,pickup_start,pickup_end,expiration_date,approximate_area,created_date) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (s["user_id"], f["pickup_location_id"], f["title"], f["description"], f["food_category"],
             f["quantity"], f["photo"], f["pickup_start"], f["pickup_end"], f["expiration_date"],
             f["approximate_area"], iso(now())))
        c.commit()
        refresh_giver_counts(s["user_id"])
        r = c.execute("SELECT * FROM listings WHERE id=?", (cur.lastrowid,)).fetchone()
        return jsonify(listing_json(r)), 201

    @app.get("/api/listings")
    def list_listings():
        """Pagination; sort by expirationDate (default, soonest first) or createdDate (newest
        first); filter by foodCategory, approximateArea, pickupTime, search (words in the
        title or description, for the search bar in the Browse mockup) and (Givers only) status.
        Access: Receiver (available listings only); Giver (own listings, every status)."""
        s = current_session()
        expire_listings()
        q = request.args
        page, size, order_by = paging(
            q, ("foodCategory", "approximateArea", "pickupTime", "status", "search"),
            {"expirationDate": "expiration_date", "createdDate": "created_date"},
            "expirationDate", {"expirationDate": "asc", "createdDate": "desc"})
        where, params = [], []
        if s["role"] == "Receiver":
            if "status" in q:
                raise ApiError(400, 1023, "Receivers only see available listings, so 'status' cannot be used")
            where.append("status='available'")
        else:
            where.append("giver_id=?"); params.append(s["user_id"])
            st = q.get("status")
            if st is None:
                where.append("status!='deleted'")
            elif st in LISTING_STATUSES:
                where.append("status=?"); params.append(st)
            else:
                raise ApiError(400, 1023, f"'status' must be one of: {', '.join(LISTING_STATUSES)}")
        if "foodCategory" in q:
            if q["foodCategory"] not in FOOD_CATEGORIES:
                raise ApiError(400, 1032, f"'foodCategory' must be one of: {', '.join(FOOD_CATEGORIES)}")
            where.append("food_category=?"); params.append(q["foodCategory"])
        if "approximateArea" in q:
            where.append("approximate_area=? COLLATE NOCASE"); params.append(q["approximateArea"])
        if "pickupTime" in q:
            t = parse_time({"pickupTime": q["pickupTime"]}, "pickupTime")
            where.append("pickup_start<=? AND pickup_end>=?"); params += [t, t]
        for word in q.get("search", "").split()[:5]:
            # Every word must appear in the title or description (any case).
            like = "%" + word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            where.append("(title LIKE ? ESCAPE '\\' OR description LIKE ? ESCAPE '\\')")
            params += [like, like]
        rows, total = run_page(" AND ".join(where), tuple(params), order_by, page, size, "listings")
        return page_response(rows, total, page, size, listing_json)

    @app.get("/api/listings/<int:listing_id>")
    def get_one_listing(listing_id):
        """Access: Receiver (available, or one they hold the claim on); that listing's Giver.
        Contact Info Reveal: the claim holder also gets the full address and Giver contact,
        and the Giver gets the Receiver's name and rating."""
        s = current_session()
        r = get_listing(listing_id)
        out = listing_json(r)
        cl = active_claim(listing_id)
        c = db()
        if s["role"] == "Giver":
            if s["user_id"] != r["giver_id"]:
                raise ApiError(403, 1403, "You may only view your own listings")
            if cl is not None:
                rc = c.execute("SELECT name, average_rating FROM receivers WHERE id=?",
                               (cl["receiver_id"],)).fetchone()
                out["claimedBy"] = {"receiverId": cl["receiver_id"], "receiverName": rc["name"],
                                    "averageRating": rc["average_rating"]}
                out["claim"] = claim_brief(cl)
            return jsonify(out)
        holds = cl is not None and cl["receiver_id"] == s["user_id"]
        if r["status"] != "available" and not holds:
            raise ApiError(403, 1403, "This listing is no longer available")
        if holds:
            loc = c.execute("SELECT * FROM pickup_locations WHERE id=?", (r["pickup_location_id"],)).fetchone()
            gv = c.execute("SELECT name, phone, average_rating FROM givers WHERE id=?",
                           (r["giver_id"],)).fetchone()
            out["contactInfo"] = {
                "address": {f: loc[f] for f in ADDRESS_FIELDS},
                "giverName": gv["name"], "giverPhone": gv["phone"], "giverAverageRating": gv["average_rating"]}
            out["claim"] = claim_brief(cl)
        return jsonify(out)

    @app.patch("/api/listings/<int:listing_id>")
    def update_listing(listing_id):
        """Only while unclaimed (available). Status is set only by the system. Access: that Giver."""
        s = current_session()
        r = get_listing(listing_id)
        if s["role"] != "Giver" or s["user_id"] != r["giver_id"]:
            raise ApiError(403, 1403, "You may only change your own listings")
        d = json_body()
        reject_unknown(d, LISTING_FIELDS)
        if not d:
            raise ApiError(400, 1010, f"Send at least one of: {', '.join(LISTING_FIELDS)}")
        if r["status"] != "available":
            raise ApiError(409, 1416, f"Only available listings can be changed (this one is {r['status']})")
        f = read_listing_fields(d, s["user_id"], current=r)
        start, end = f.get("pickup_start", r["pickup_start"]), f.get("pickup_end", r["pickup_end"])
        if end <= start:
            raise ApiError(400, 1034, "The pickup window must end after it starts")
        c = db()
        c.execute(f"UPDATE listings SET {', '.join(k + '=?' for k in f)} WHERE id=?",
                  (*f.values(), listing_id))
        if "expiration_date" in f:
            c.execute("UPDATE favourites SET listing_expiration=? WHERE listing_id=?",
                      (f["expiration_date"], listing_id))
        c.commit()
        return jsonify(listing_json(get_listing(listing_id)))

    @app.delete("/api/listings/<int:listing_id>")
    def delete_listing(listing_id):
        """Soft delete, only while unclaimed. Access: that Giver."""
        s = current_session()
        r = get_listing(listing_id)
        if s["role"] != "Giver" or s["user_id"] != r["giver_id"]:
            raise ApiError(403, 1403, "You may only delete your own listings")
        if r["status"] not in ("available", "expired"):
            raise ApiError(409, 1417, f"A {r['status']} listing cannot be deleted")
        c = db()
        c.execute("UPDATE listings SET status='deleted' WHERE id=?", (listing_id,))
        remove_favourites_for(listing_id)
        c.commit()
        refresh_giver_counts(r["giver_id"])
        return "", 204

    @app.route("/api/listings", methods=["PATCH", "PUT", "DELETE"])
    def listings_collection_not_allowed():
        raise ApiError(405, 1405, "Listings are changed one at a time through /listings/:listingId")

    # ----------------------------------------------------------------- claims
    def claim_json(r):
        """A claim, plus what the dashboards need: the listing's card details, both
        names (only the two people on the claim can read it) and the rating the
        signed-in person gave on it, if any (the rater may read their own rating)."""
        lst = listing_summary(r["listing_id"])
        gid = db().execute("SELECT giver_id FROM listings WHERE id=?", (r["listing_id"],)).fetchone()[0]
        s = g.get("session")
        mine = s is not None and db().execute(
            "SELECT id, stars, comment FROM ratings WHERE claim_id=? AND rater_role=?", (r["id"], s["role"])).fetchone()
        return {"id": r["id"], "listingId": r["listing_id"], "receiverId": r["receiver_id"],
                "claimDate": r["claim_date"], "status": r["status"],
                "giverConfirmed": bool(r["giver_confirmed"]),
                "receiverConfirmed": bool(r["receiver_confirmed"]),
                "giverId": gid, "giverName": party_name("Giver", gid),
                "receiverName": party_name("Receiver", r["receiver_id"]),
                "listing": lst, "ratedByMe": bool(mine),
                "myRating": {"id": mine["id"], "stars": mine["stars"], "comment": mine["comment"]} if mine else None}

    def claim_parties(cl):
        """(giver_id, receiver_id) for a claim."""
        gid = db().execute("SELECT giver_id FROM listings WHERE id=?", (cl["listing_id"],)).fetchone()[0]
        return gid, cl["receiver_id"]

    def require_party(s, giver_id, receiver_id, what="claim"):
        if not ((s["role"] == "Giver" and s["user_id"] == giver_id) or
                (s["role"] == "Receiver" and s["user_id"] == receiver_id)):
            raise ApiError(403, 1403, f"Only the Giver or Receiver on this {what} may do this")

    @app.post("/api/listings/<int:listing_id>/claims")
    def create_claim(listing_id):
        """Claim in one step: only succeeds if the listing is still available. Access: Receiver."""
        s = current_session()
        if s["role"] != "Receiver":
            raise ApiError(403, 1403, "Only Receivers can claim listings")
        get_active_receiver(s["user_id"])
        if request.get_data() and request.get_json(silent=True) not in ({}, None):
            raise ApiError(400, 1005, "A claim takes no request body; every field is set by the system")
        r = get_listing(listing_id)
        c = db()
        # One conditional UPDATE: if two Receivers claim at once, only one row change succeeds.
        changed = c.execute("UPDATE listings SET status='claimed' WHERE id=? AND status='available' "
                            "AND expiration_date>?", (listing_id, iso(now()))).rowcount
        if changed == 0:
            c.rollback()
            raise ApiError(409, 1418, f"This listing can no longer be claimed (it is {r['status']})")
        cur = c.execute("INSERT INTO claims (listing_id,receiver_id,claim_date) VALUES (?,?,?)",
                        (listing_id, s["user_id"], iso(now())))
        remove_favourites_for(listing_id)
        c.commit()
        refresh_receiver_counts(s["user_id"])
        refresh_giver_counts(r["giver_id"])
        return jsonify(claim_json(c.execute("SELECT * FROM claims WHERE id=?", (cur.lastrowid,)).fetchone())), 201

    @app.get("/api/listings/<int:listing_id>/claims")
    def list_listing_claims(listing_id):
        """Filter by status; pagination; newest first. Access: that listing's Giver."""
        s = current_session()
        r = get_listing(listing_id)
        if s["role"] != "Giver" or s["user_id"] != r["giver_id"]:
            raise ApiError(403, 1403, "Only this listing's Giver can see its claims")
        page, size, order_by = paging(request.args, ("status",), {"claimDate": "claim_date"},
                                      "claimDate", {"claimDate": "desc"})
        where, params = "listing_id=?", [listing_id]
        st = request.args.get("status")
        if st is not None:
            if st not in CLAIM_STATUSES:
                raise ApiError(400, 1023, f"'status' must be one of: {', '.join(CLAIM_STATUSES)}")
            where += " AND status=?"; params.append(st)
        rows, total = run_page(where, tuple(params), order_by, page, size, "claims")
        return page_response(rows, total, page, size, claim_json)

    @app.get("/api/claims")
    def list_my_claims():
        """The signed-in user's claims. Pagination; sort by claimDate (newest first);
        filter by status. Receiver: claims they made. Giver: claims on their listings."""
        s = current_session()
        page, size, order_by = paging(request.args, ("status",), {"claimDate": "claim_date"},
                                      "claimDate", {"claimDate": "desc"})
        if s["role"] == "Receiver":
            where, params = "receiver_id=?", [s["user_id"]]
        else:
            where, params = "listing_id IN (SELECT id FROM listings WHERE giver_id=?)", [s["user_id"]]
        st = request.args.get("status")
        if st is not None:
            if st not in CLAIM_STATUSES:
                raise ApiError(400, 1023, f"'status' must be one of: {', '.join(CLAIM_STATUSES)}")
            where += " AND status=?"; params.append(st)
        rows, total = run_page(where, tuple(params), order_by, page, size, "claims")
        return page_response(rows, total, page, size, claim_json)

    def get_claim_for(s, claim_id):
        cl = db().execute("SELECT * FROM claims WHERE id=?", (claim_id,)).fetchone()
        if cl is None:
            raise ApiError(404, 1404, "Claim not found")
        gid, rid = claim_parties(cl)
        require_party(s, gid, rid)
        return cl, gid, rid

    @app.get("/api/claims/<int:claim_id>")
    def get_claim(claim_id):
        """Access: the Giver or Receiver on that claim."""
        cl, _, _ = get_claim_for(current_session(), claim_id)
        return jsonify(claim_json(cl))

    @app.patch("/api/claims/<int:claim_id>")
    def update_claim(claim_id):
        """Giver sends {"giverConfirmed": true}; Receiver sends {"receiverConfirmed": true}
        or {"status": "cancelled"}. Completed when both confirm. A cancelled claim puts the
        listing back to available, or expired if its time has passed."""
        s = current_session()
        cl, gid, rid = get_claim_for(s, claim_id)
        d = json_body()
        mine = "giverConfirmed" if s["role"] == "Giver" else "receiverConfirmed"
        allowed = (mine,) if s["role"] == "Giver" else (mine, "status")
        extra = sorted(set(d) - set(allowed))
        if extra:
            raise ApiError(400, 1005, f"You may only change: {', '.join(allowed)} (not {', '.join(extra)})")
        if len(d) != 1:
            raise ApiError(400, 1010, f"Send exactly one of: {', '.join(allowed)}")
        if cl["status"] in ("completed", "cancelled"):
            raise ApiError(409, 1419, f"This claim is already {cl['status']}")
        c = db()
        if "status" in d:
            if d["status"] != "cancelled":
                raise ApiError(400, 1037, "The only status a Receiver can set is 'cancelled'")
            if cl["status"] != "pending":
                raise ApiError(409, 1419, "Only a pending claim can be cancelled")
            c.execute("UPDATE claims SET status='cancelled' WHERE id=?", (claim_id,))
            back = "available"
            lst = c.execute("SELECT expiration_date FROM listings WHERE id=?", (cl["listing_id"],)).fetchone()
            if lst["expiration_date"] <= iso(now()):
                back = "expired"
            c.execute("UPDATE listings SET status=? WHERE id=?", (back, cl["listing_id"]))
        else:
            if d[mine] is not True:
                raise ApiError(400, 1038, f"'{mine}' can only be set to true")
            col = "giver_confirmed" if mine == "giverConfirmed" else "receiver_confirmed"
            c.execute(f"UPDATE claims SET {col}=1 WHERE id=?", (claim_id,))
            if app.config["DEMO_MODE"]:
                demo_data.neighbour_confirms(c, cl, s["role"], s["user_id"])
            now_cl = c.execute("SELECT * FROM claims WHERE id=?", (claim_id,)).fetchone()
            if now_cl["giver_confirmed"] and now_cl["receiver_confirmed"]:
                c.execute("UPDATE claims SET status='completed' WHERE id=?", (claim_id,))
                c.execute("UPDATE listings SET status='completed' WHERE id=?", (cl["listing_id"],))
        c.commit()
        refresh_receiver_counts(rid)
        refresh_giver_counts(gid)
        return jsonify(claim_json(c.execute("SELECT * FROM claims WHERE id=?", (claim_id,)).fetchone()))

    @app.route("/api/claims", methods=["POST", "PATCH", "DELETE"])
    def claims_collection_not_allowed():
        raise ApiError(405, 1405, "Claims are always created through a listing: POST /listings/:listingId/claims")

    @app.route("/api/claims/<int:claim_id>", methods=["DELETE", "PUT"])
    def claim_not_deletable(claim_id):
        raise ApiError(405, 1405, "Claims are kept as a record; cancel one with PATCH instead")

    # ---------------------------------------------------------------- reports
    def report_json(r):
        return {"id": r["id"], "listingId": r["listing_id"], "claimId": r["claim_id"],
                "type": r["type"], "description": r["description"],
                "filedBy": {"role": r["filed_by_role"], "id": r["filed_by_id"]},
                "filedAgainst": {"role": r["filed_against_role"], "id": r["filed_against_id"]},
                "filedDate": r["filed_date"], "status": r["status"]}

    @app.post("/api/listings/<int:listing_id>/reports")
    def create_report(listing_id):
        """File a report on the listing's claim. Access: the Giver or Receiver on that claim."""
        s = current_session()
        get_listing(listing_id)
        cl = active_claim(listing_id)
        if cl is None:
            raise ApiError(409, 1420, "This listing has no claim to report on")
        gid, rid = claim_parties(cl)
        require_party(s, gid, rid)
        d = json_body()
        reject_unknown(d, ("type", "description"))
        if d.get("type") not in REPORT_TYPES:
            raise ApiError(400, 1039, f"'type' must be one of: {', '.join(REPORT_TYPES)}")
        desc = require_text(d, "description")
        against = ("Receiver", rid) if s["role"] == "Giver" else ("Giver", gid)
        c = db()
        cur = c.execute(
            "INSERT INTO reports (listing_id,claim_id,type,description,filed_by_role,filed_by_id,"
            "filed_against_role,filed_against_id,filed_date) VALUES (?,?,?,?,?,?,?,?,?)",
            (listing_id, cl["id"], d["type"], desc, s["role"], s["user_id"], against[0], against[1], iso(now())))
        if cl["status"] == "pending":
            c.execute("UPDATE claims SET status='disputed' WHERE id=?", (cl["id"],))
        c.commit()
        return jsonify(report_json(c.execute("SELECT * FROM reports WHERE id=?", (cur.lastrowid,)).fetchone())), 201

    @app.get("/api/listings/<int:listing_id>/reports")
    def list_listing_reports(listing_id):
        """Pagination; sort by filedDate (newest first); filter by status.
        Access: the Giver or Receiver on the listing's claim."""
        s = current_session()
        r = get_listing(listing_id)
        cl = active_claim(listing_id)
        if cl is None:
            if not (s["role"] == "Giver" and s["user_id"] == r["giver_id"]):
                raise ApiError(403, 1403, "Only the Giver or Receiver on this listing's claim may see its reports")
        else:
            require_party(s, *claim_parties(cl), what="listing's claim")
        page, size, order_by = paging(request.args, ("status",), {"filedDate": "filed_date"},
                                      "filedDate", {"filedDate": "desc"})
        where, params = "listing_id=?", [listing_id]
        st = request.args.get("status")
        if st is not None:
            if st not in ("Open", "Resolved"):
                raise ApiError(400, 1023, "'status' must be Open or Resolved")
            where += " AND status=?"; params.append(st)
        rows, total = run_page(where, tuple(params), order_by, page, size, "reports")
        return page_response(rows, total, page, size, report_json)

    @app.get("/api/reports/<int:report_id>")
    def get_report(report_id):
        """Access: the two parties on the claim (support staff is not built yet)."""
        s = current_session()
        rp = db().execute("SELECT * FROM reports WHERE id=?", (report_id,)).fetchone()
        if rp is None:
            raise ApiError(404, 1404, "Report not found")
        cl = db().execute("SELECT * FROM claims WHERE id=?", (rp["claim_id"],)).fetchone()
        require_party(s, *claim_parties(cl), what="report's claim")
        return jsonify(report_json(rp))

    @app.get("/api/reports")
    def list_all_reports():
        """Support staff only. That role is outside Givers and Receivers and is not built."""
        current_session()
        raise ApiError(403, 1403, "Only support staff can list all reports")

    @app.patch("/api/reports/<int:report_id>")
    def resolve_report(report_id):
        """Support staff only (Open to Resolved). Not available to Givers or Receivers."""
        current_session()
        raise ApiError(403, 1403, "Only support staff can resolve reports")

    @app.route("/api/reports", methods=["POST", "DELETE"])
    def reports_collection_not_allowed():
        raise ApiError(405, 1405, "Reports are filed through a listing: POST /listings/:listingId/reports")

    @app.route("/api/reports/<int:report_id>", methods=["DELETE", "PUT"])
    def report_not_deletable(report_id):
        raise ApiError(405, 1405, "Reports are kept as a permanent record of disputes")

    # ================================================== 7A shared access rules
    def claim_or_404(claim_id):
        cl = db().execute("SELECT * FROM claims WHERE id=?", (claim_id,)).fetchone()
        if cl is None:
            raise ApiError(404, 1404, "Claim not found")
        return cl

    def is_party(s, cl):
        gid, rid = claim_parties(cl)
        return (s["role"] == "Giver" and s["user_id"] == gid) or \
               (s["role"] == "Receiver" and s["user_id"] == rid)

    def other_party(s, cl):
        gid, rid = claim_parties(cl)
        return ("Receiver", rid) if s["role"] == "Giver" else ("Giver", gid)

    def read_int(d, field, code):
        v = d.get(field)
        if not isinstance(v, int) or isinstance(v, bool):
            raise ApiError(400, code, f"'{field}' is required and must be an integer")
        return v

    # =============================================================== messages
    def message_json(r):
        return {"id": r["id"], "claimId": r["claim_id"], "content": r["content"],
                "senderId": r["sender_id"], "senderRole": r["sender_role"],
                "sentAt": r["sent_at"], "status": r["status"]}

    @app.post("/api/messages")
    def create_message():
        """Access: the Giver or Receiver on that claim."""
        s = g.session
        d = json_body()
        reject_unknown(d, ("claimId", "content"))
        cl = claim_or_404(read_int(d, "claimId", 1040))
        if not is_party(s, cl):
            raise ApiError(403, 1403, "Only the Giver or Receiver on this claim can send messages on it")
        if cl["status"] == "cancelled":
            raise ApiError(409, 1421, "Messages cannot be sent on a cancelled claim")
        content = require_text(d, "content")
        c = db()
        cur = c.execute("INSERT INTO messages (claim_id,content,sender_role,sender_id,sent_at) VALUES (?,?,?,?,?)",
                        (cl["id"], content, s["role"], s["user_id"], iso(now())))
        if app.config["DEMO_MODE"]:
            demo_data.neighbour_replies(c, cl, s["role"], s["user_id"])
        c.commit()
        return jsonify(message_json(c.execute("SELECT * FROM messages WHERE id=?", (cur.lastrowid,)).fetchone())), 201

    @app.get("/api/messages")
    def list_messages():
        """claimId is required. Pagination; sorted by Sent At (oldest first).
        Access: the Giver or Receiver on that claim."""
        s = g.session
        if "claimId" not in request.args:
            raise ApiError(400, 1041, "'claimId' is required: messages are never listed across claims")
        try:
            claim_id = int(request.args["claimId"])
        except ValueError:
            raise ApiError(400, 1041, "'claimId' must be an integer")
        cl = claim_or_404(claim_id)
        if not is_party(s, cl):
            raise ApiError(403, 1403, "Only the Giver or Receiver on this claim can read its messages")
        page, size, order_by = paging(request.args, ("claimId",), {"sentAt": "sent_at"},
                                      "sentAt", {"sentAt": "asc"})
        rows, total = run_page("claim_id=? AND status='visible'", (claim_id,), order_by, page, size, "messages")
        return page_response(rows, total, page, size, message_json)

    def get_message_for(s, message_id):
        m = db().execute("SELECT * FROM messages WHERE id=? AND status='visible'", (message_id,)).fetchone()
        if m is None:
            raise ApiError(404, 1404, "Message not found")
        if not is_party(s, claim_or_404(m["claim_id"])):
            raise ApiError(403, 1403, "Only the Giver or Receiver on this claim can read this message")
        return m

    @app.get("/api/messages/<int:message_id>")
    def get_message(message_id):
        """Access: the Giver or Receiver on that claim."""
        return jsonify(message_json(get_message_for(g.session, message_id)))

    @app.delete("/api/messages/<int:message_id>")
    def delete_message(message_id):
        """Soft delete: hidden from the conversation, kept for reports. Access: the sender."""
        s = g.session
        m = get_message_for(s, message_id)
        if not (s["role"] == m["sender_role"] and s["user_id"] == m["sender_id"]):
            raise ApiError(403, 1403, "Only the person who sent a message can delete it")
        c = db()
        c.execute("UPDATE messages SET status='deleted' WHERE id=?", (message_id,))
        c.commit()
        return "", 204

    @app.route("/api/messages", methods=["PATCH", "PUT", "DELETE"])
    def messages_collection_not_allowed():
        raise ApiError(405, 1405, "Messages are sent, read and deleted one at a time")

    @app.route("/api/messages/<int:message_id>", methods=["PATCH", "PUT"])
    def message_not_editable(message_id):
        raise ApiError(405, 1405, "Messages cannot be edited after they are sent")

    # ================================================================ ratings
    def rating_json(r):
        return {"id": r["id"], "claimId": r["claim_id"], "stars": r["stars"], "comment": r["comment"],
                "rater": {"role": r["rater_role"], "id": r["rater_id"],
                          "name": party_name(r["rater_role"], r["rater_id"])},
                "ratedParty": {"role": r["rated_party_role"], "id": r["rated_party_id"],
                               "name": party_name(r["rated_party_role"], r["rated_party_id"])},
                "date": r["date"]}

    def refresh_average(role, uid):
        """Rating Aggregation: keeps Average Rating on the Giver or Receiver record up to date."""
        c = db()
        avg = c.execute("SELECT AVG(stars) FROM ratings WHERE rated_party_role=? AND rated_party_id=?",
                        (role, uid)).fetchone()[0]
        table = "givers" if role == "Giver" else "receivers"
        c.execute(f"UPDATE {table} SET average_rating=? WHERE id=?",
                  (round(avg, 2) if avg is not None else None, uid))

    def is_rater_or_rated(s, r):
        return (s["role"], s["user_id"]) in ((r["rater_role"], r["rater_id"]),
                                             (r["rated_party_role"], r["rated_party_id"]))

    def get_rating_for(s, rating_id):
        r = db().execute("SELECT * FROM ratings WHERE id=?", (rating_id,)).fetchone()
        if r is None:
            raise ApiError(404, 1404, "Rating not found")
        if not is_rater_or_rated(s, r):
            raise ApiError(403, 1403, "Only the rater and the rated person can see this rating")
        return r

    @app.post("/api/ratings")
    def create_rating():
        """Rate the other person on a completed claim, once. Access: the Giver or Receiver on it."""
        s = g.session
        d = json_body()
        reject_unknown(d, ("claimId", "stars", "comment"))
        cl = claim_or_404(read_int(d, "claimId", 1042))
        if not is_party(s, cl):
            raise ApiError(403, 1403, "Only the Giver or Receiver on this claim can rate it")
        stars = d.get("stars")
        if not isinstance(stars, int) or isinstance(stars, bool) or not 1 <= stars <= 5:
            raise ApiError(400, 1043, "'stars' must be a whole number from 1 to 5")
        comment = d.get("comment")
        if comment is not None and not isinstance(comment, str):
            raise ApiError(400, 1044, "'comment' must be a string")
        if cl["status"] != "completed":
            raise ApiError(409, 1422, f"Only completed claims can be rated (this one is {cl['status']})")
        c = db()
        if c.execute("SELECT 1 FROM ratings WHERE claim_id=? AND rater_role=?", (cl["id"], s["role"])).fetchone():
            raise ApiError(409, 1424, "You have already rated this claim")
        role, uid = other_party(s, cl)
        cur = c.execute("INSERT INTO ratings (claim_id,stars,comment,rater_role,rater_id,rated_party_role,"
                        "rated_party_id,date) VALUES (?,?,?,?,?,?,?,?)",
                        (cl["id"], stars, comment, s["role"], s["user_id"], role, uid, iso(now())))
        refresh_average(role, uid)
        c.commit()
        return jsonify(rating_json(c.execute("SELECT * FROM ratings WHERE id=?", (cur.lastrowid,)).fetchone())), 201

    @app.get("/api/ratings")
    def list_ratings():
        """Ratings the signed-in person received. Pagination; sort by date (newest first)
        or stars; filter by ratedPartyId and ratedPartyRole (must be yourself), claimId or stars.
        Access: the rated person (System services are not built)."""
        s = g.session
        q = request.args
        page, size, order_by = paging(q, ("ratedPartyId", "ratedPartyRole", "claimId", "stars"),
                                      {"date": "date", "stars": "stars"}, "date",
                                      {"date": "desc", "stars": "desc"})
        if "ratedPartyRole" in q and q["ratedPartyRole"] not in ("Giver", "Receiver"):
            raise ApiError(400, 1045, "'ratedPartyRole' must be Giver or Receiver")
        if q.get("ratedPartyRole", s["role"]) != s["role"] or \
                q.get("ratedPartyId", str(s["user_id"])) != str(s["user_id"]):
            raise ApiError(403, 1403, "You can only list the ratings you received")
        where, params = ["rated_party_role=?", "rated_party_id=?"], [s["role"], s["user_id"]]
        for key, col in (("claimId", "claim_id"), ("stars", "stars")):
            if key in q:
                try:
                    params.append(int(q[key]))
                except ValueError:
                    raise ApiError(400, 1046, f"'{key}' must be an integer")
                where.append(f"{col}=?")
        rows, total = run_page(" AND ".join(where), tuple(params), order_by, page, size, "ratings")
        return page_response(rows, total, page, size, rating_json)

    @app.get("/api/ratings/<int:rating_id>")
    def get_rating(rating_id):
        """Access: the rater and the rated person."""
        return jsonify(rating_json(get_rating_for(g.session, rating_id)))

    @app.route("/api/ratings/<int:rating_id>", methods=["PATCH", "PUT", "DELETE"])
    def rating_not_editable(rating_id):
        raise ApiError(405, 1405, "A rating is final and is kept as a permanent record")

    @app.route("/api/ratings", methods=["PATCH", "PUT", "DELETE"])
    def ratings_collection_not_allowed():
        raise ApiError(405, 1405, "Ratings are final and are kept as a permanent record")

    # ------------------------------------------------------ rating responses
    def response_json(r):
        return {"id": r["id"], "ratingId": r["rating_id"], "responseText": r["response_text"],
                "responder": {"role": r["responder_role"], "id": r["responder_id"]},
                "datePosted": r["date_posted"], "status": r["status"]}

    @app.post("/api/ratings/<int:rating_id>/responses")
    def create_response(rating_id):
        """Reply to a rating, only once. Access: the rated person."""
        s = g.session
        r = get_rating_for(s, rating_id)
        if (s["role"], s["user_id"]) != (r["rated_party_role"], r["rated_party_id"]):
            raise ApiError(403, 1403, "Only the person who was rated can reply")
        d = json_body()
        reject_unknown(d, ("responseText",))
        text = require_text(d, "responseText")
        c = db()
        if c.execute("SELECT 1 FROM rating_responses WHERE rating_id=?", (rating_id,)).fetchone():
            raise ApiError(409, 1425, "This rating already has a reply")
        cur = c.execute("INSERT INTO rating_responses (rating_id,response_text,responder_role,responder_id,"
                        "date_posted) VALUES (?,?,?,?,?)", (rating_id, text, s["role"], s["user_id"], iso(now())))
        c.commit()
        return jsonify(response_json(c.execute("SELECT * FROM rating_responses WHERE id=?",
                                               (cur.lastrowid,)).fetchone())), 201

    @app.get("/api/ratings/<int:rating_id>/responses")
    def list_responses(rating_id):
        """Zero or one reply. Access: the rater and the rated person."""
        get_rating_for(g.session, rating_id)
        rows = db().execute("SELECT * FROM rating_responses WHERE rating_id=? AND status='visible'",
                            (rating_id,)).fetchall()
        return jsonify({"data": [response_json(r) for r in rows], "count": len(rows),
                        "success": True, "httpStatusCode": 200})

    def get_response_for(s, response_id):
        r = db().execute("SELECT * FROM rating_responses WHERE id=? AND status='visible'",
                         (response_id,)).fetchone()
        if r is None:
            raise ApiError(404, 1404, "Rating response not found")
        get_rating_for(s, r["rating_id"])
        return r

    def require_author(s, r):
        if (s["role"], s["user_id"]) != (r["responder_role"], r["responder_id"]):
            raise ApiError(403, 1403, "Only the reply's author can change it")

    @app.get("/api/responses/<int:response_id>")
    def get_response(response_id):
        """Access: the rater and the rated person."""
        return jsonify(response_json(get_response_for(g.session, response_id)))

    @app.patch("/api/responses/<int:response_id>")
    def update_response(response_id):
        """Edit the text. Access: the reply's author."""
        s = g.session
        r = get_response_for(s, response_id)
        require_author(s, r)
        d = json_body()
        reject_unknown(d, ("responseText",))
        c = db()
        c.execute("UPDATE rating_responses SET response_text=? WHERE id=?",
                  (require_text(d, "responseText"), response_id))
        c.commit()
        return jsonify(response_json(c.execute("SELECT * FROM rating_responses WHERE id=?",
                                               (response_id,)).fetchone()))

    @app.delete("/api/responses/<int:response_id>")
    def delete_response(response_id):
        """Soft delete: hidden but kept for audit. Access: the reply's author."""
        s = g.session
        r = get_response_for(s, response_id)
        require_author(s, r)
        c = db()
        c.execute("UPDATE rating_responses SET status='deleted' WHERE id=?", (response_id,))
        c.commit()
        return "", 204

    @app.route("/api/responses", methods=["GET", "POST"])
    def responses_collection_not_allowed():
        raise ApiError(405, 1405, "Replies are created and listed through their rating")

    # ======================================================= computed URLs
    @app.get("/api/listings/<int:listing_id>/distance")
    def listing_distance(listing_id):
        """Approximate distance, rounded to the nearest 0.5 km; the address is never
        revealed. Access: Receiver."""
        s = g.session
        if s["role"] != "Receiver":
            raise ApiError(403, 1403, "Only Receivers can ask for the distance to a listing")
        extra = sorted(set(request.args) - {"latitude", "longitude"})
        if extra:
            raise ApiError(400, 1020, f"Unknown query parameters: {', '.join(extra)}")
        try:
            lat, lon = float(request.args["latitude"]), float(request.args["longitude"])
        except (KeyError, ValueError):
            raise ApiError(400, 1047, "'latitude' and 'longitude' are required numbers")
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise ApiError(400, 1047, "'latitude' must be -90 to 90 and 'longitude' -180 to 180")
        r = get_listing(listing_id)
        cl = active_claim(listing_id)
        if r["status"] != "available" and not (cl is not None and cl["receiver_id"] == s["user_id"]):
            raise ApiError(403, 1403, "This listing is no longer available")
        loc = db().execute("SELECT latitude, longitude FROM pickup_locations WHERE id=?",
                           (r["pickup_location_id"],)).fetchone()
        p1, p2 = math.radians(lat), math.radians(loc["latitude"])
        dp, dl = p2 - p1, math.radians(loc["longitude"] - lon)
        a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
        km = 6371 * 2 * math.asin(math.sqrt(a))
        return jsonify({"listingId": listing_id, "latitude": lat, "longitude": lon,
                        "distanceKm": round(km * 2) / 2})

    @app.get("/api/rating-summaries")
    def rating_summary():
        """Average stars, total and count per star level, worked out each time.
        Access: any signed-in Giver or Receiver."""
        q = request.args
        extra = sorted(set(q) - {"ratedPartyId", "ratedPartyRole"})
        if extra:
            raise ApiError(400, 1020, f"Unknown query parameters: {', '.join(extra)}")
        role = q.get("ratedPartyRole")
        if role not in ("Giver", "Receiver"):
            raise ApiError(400, 1045, "'ratedPartyRole' is required and must be Giver or Receiver")
        try:
            uid = int(q["ratedPartyId"])
        except (KeyError, ValueError):
            raise ApiError(400, 1046, "'ratedPartyId' is required and must be an integer")
        table = "givers" if role == "Giver" else "receivers"
        if db().execute(f"SELECT 1 FROM {table} WHERE id=? AND account_status='active'", (uid,)).fetchone() is None:
            raise ApiError(404, 1404, f"{role} not found")
        rows = db().execute("SELECT stars, COUNT(*) n FROM ratings WHERE rated_party_role=? AND rated_party_id=? "
                            "GROUP BY stars", (role, uid)).fetchall()
        counts = {str(k): 0 for k in range(1, 6)}
        for r in rows:
            counts[str(r["stars"])] = r["n"]
        total = sum(counts.values())
        avg = round(sum(int(k) * v for k, v in counts.items()) / total, 2) if total else None
        return jsonify({"ratedPartyId": uid, "ratedPartyRole": role, "averageStars": avg,
                        "totalRatings": total, "countByStars": counts})

    @app.get("/api/areas")
    def list_areas():
        """The neighbourhoods the Mapping Gateway knows, with their centre points.
        Used for the area filter and to pick a location for distances. Contains no
        private data. Access: any signed-in Giver or Receiver."""
        a = mapping.areas()
        return jsonify({"data": a, "count": len(a), "success": True, "httpStatusCode": 200})

    @app.route("/api/rating-summaries", methods=["POST", "PATCH", "PUT", "DELETE"])
    def rating_summaries_not_allowed():
        raise ApiError(405, 1405, "The summary is calculated each time and cannot be changed")

    @app.route("/api/listings/<int:listing_id>/distance", methods=["POST", "PATCH", "PUT", "DELETE"])
    def distance_not_allowed(listing_id):
        raise ApiError(405, 1405, "The distance is calculated each time and is not stored")

    # ================================================================ website
    @app.get("/")
    def website():
        """The single-page website. Screens are switched in the browser (#/browse, ...)."""
        return app.send_static_file("index.html")

    return app


if __name__ == "__main__":
    create_app().run(host="0.0.0.0", port=int(os.environ.get("PORT", 8080)))
