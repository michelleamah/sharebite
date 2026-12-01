# ShareBite 🍅

**Good food, shared with neighbours.** ShareBite is a web app where people post food they won't use, such as extra groceries, home-cooked leftovers or garden produce, so neighbours nearby can claim it before it goes to waste.

### [▶ Try the live demo](https://sharebite-a5fc.onrender.com)

Click **Try as Receiver** or **Try as Giver**. No sign-up needed: each click opens a fresh demo account in Pittsburgh with some history already in it.
<sub>It runs on a free plan, so the first visit after a quiet spell can take about a minute to wake up.</sub>

![ShareBite on desktop: browsing free food near Oakland, Pittsburgh](docs/screenshots/00-desktop-browse.jpg)

---

## The problem

A lot of good food is thrown away at home: the extra half tray of lasagna, a bag of apples from the garden, groceries bought twice. At the same time, people a few streets away would happily use it. Giving food to a neighbour is awkward without a simple way to say "this is available, come get it", and posting your home address publicly to do it isn't safe.

ShareBite connects the two sides:

- **Givers** post a listing (photo, quantity, pickup window, expiry) from one of their saved pickup locations.
- **Receivers** browse nearby listings by food type, area and pickup time, see only the **neighbourhood and a rounded distance**, and claim in one tap. Only then do they see the address and the Giver's phone number.
- Both sides **message**, **confirm the pickup**, and **rate each other**. Either side can **report** a no-show or dispute.

## See it in action

<table>
<tr>
<td width="34%"><img src="docs/demo.gif" alt="Animated walkthrough: landing page, browsing, claiming, messaging and rating on a phone"></td>
<td>

**The Receiver flow on a phone**

1. Browse free food near you, sorted by what expires soonest
2. Before claiming: just the neighbourhood and "3 km away"
3. Claim in one tap: the address and contact details appear
4. Message the Giver to arrange pickup
5. Both confirm, then rate each other

Every screen works on a phone first, then widens for desktop.

</td>
</tr>
</table>

| Before a claim | After a claim | Messages | Rating |
|---|---|---|---|
| ![Listing before claiming: only the area and a rounded distance](docs/screenshots/03-before-claim.jpg) | ![After claiming: the pickup address and the Giver's phone](docs/screenshots/04-after-claim.jpg) | ![Messaging the Giver about a claim](docs/screenshots/06-messages.jpg) | ![Rating the Giver after a completed pickup](docs/screenshots/07-rate.jpg) |

| Giver dashboard | Posting food | Claim progress | Rating summary |
|---|---|---|---|
| ![Giver dashboard with stats and incoming claims](docs/screenshots/09-giver-dashboard.jpg) | ![The post food form](docs/screenshots/10-post-food.jpg) | ![The claim page with progress steps](docs/screenshots/05-claim.jpg) | ![Profile with rating summary](docs/screenshots/08-profile.jpg) |

## Architecture

The design report splits ShareBite into a presentation layer, a gateway, business and workflow services, and data services, with one layering rule: **requests flow down the layers, and data services never call each other.**

```mermaid
flowchart TB
    subgraph P["Presentation layer"]
        UI["Website · HTML, CSS, JavaScript<br/>Browse · Listing · Claim · Dashboard · Profile"]
    end
    subgraph GW["Gateway and utility services"]
        direction LR
        API["API Gateway<br/>token check on every URL"]
        AUTH["Authentication<br/>sessions, lockout"]
        MAP["Mapping Gateway<br/>address → neighbourhood"]
    end
    subgraph BL["Business and workflow services"]
        direction TB
        subgraph WF["Workflows"]
            direction LR
            W1["Listing Lifecycle"]
            W2["Account Registration"]
        end
        subgraph BZ["Business logic"]
            direction LR
            B1["Claim Validation"]
            B2["Contact Info Reveal"]
            B3["Listing Search<br/>+ Distance"]
            B4["Rating Aggregation"]
            B5["Listing Expiration"]
        end
    end
    subgraph DL["Data services · SQLite"]
        direction LR
        D1["Giver Mgmt<br/>Givers, Pickup Locations"]
        D2["Receiver Mgmt<br/>Receivers, Favourites"]
        D3["Listing & Claim Mgmt<br/>Listings, Claims, Reports"]
        D4["Message Mgmt<br/>Messages"]
        D5["Rating Mgmt<br/>Ratings, Responses"]
    end
    P -- "REST + JSON" --> GW
    GW --> BL
    BL --> DL
```

In the prototype these services are parts of one Flask app ([app.py](app.py), [mapping.py](mapping.py)), not separate deployments. That keeps it free to host and easy to read, while each part keeps the responsibilities and access rules from the design.

### REST resources

All URLs are under `/api`. Lists support `page` and `pageSize`, `sortBy` and `order`, and filters named after the property. Errors share one shape (`errorCode`, `errorMessage`, `httpStatusCode`).

| Resource | URLs |
|---|---|
| Session | `POST /sessions` (log in), `DELETE /sessions/current` (log out), `POST /demo-sessions` (demo only) |
| Giver + Pickup Locations | `/givers`, `/givers/:id`, `/givers/:id/pickuplocations`, `/pickuplocations/:id` |
| Receiver + Favourites | `/receivers`, `/receivers/:id`, `/receivers/:id/favourites`, `/favourites/:id` |
| Listing + Claims + Reports | `/listings`, `/listings/:id`, `/listings/:id/claims`, `/claims`, `/claims/:id`, `/listings/:id/reports`, `/reports/:id` |
| Message | `/messages?claimId=`, `/messages/:id` |
| Rating + Responses | `/ratings`, `/ratings/:id`, `/ratings/:id/responses`, `/responses/:id` |
| Computed | `GET /listings/:id/distance` (rounded to 0.5 km), `GET /rating-summaries`, `GET /areas` |

<details>
<summary><b>Who can call each URL</b> (access control)</summary>

| URL | Access |
|---|---|
| POST /sessions, POST /givers, POST /receivers, POST /demo-sessions | Anyone |
| DELETE /sessions/current, GET /rating-summaries, GET /areas | Any signed-in Giver or Receiver |
| GET, PATCH, DELETE /givers/:id; POST, GET /givers/:id/pickuplocations; GET, PATCH, DELETE /pickuplocations/:id | That Giver |
| GET, PATCH, DELETE /receivers/:id; POST, GET /receivers/:id/favourites; GET, DELETE /favourites/:id | That Receiver |
| DELETE /favourites?listingId= | System only (403 for users) |
| POST /listings | Giver |
| GET /listings | Receiver: available listings. Giver: their own listings |
| GET /listings/:id | Receiver (available, or the claim holder, who also gets the address and contact); that Giver |
| PATCH, DELETE /listings/:id; GET /listings/:id/claims | That listing's Giver |
| POST /listings/:id/claims; GET /listings/:id/distance | Receiver |
| GET, PATCH /claims/:id; POST, GET /listings/:id/reports; GET /reports/:id | The Giver or Receiver on the claim |
| GET /claims | Your own claims only |
| GET /reports, PATCH /reports/:id | Support staff only (403 for users) |
| POST /messages; GET /messages?claimId=; GET /messages/:id | The Giver or Receiver on the claim |
| DELETE /messages/:id | The sender |
| POST /ratings | The Giver or Receiver on a completed claim, once each |
| GET /ratings | The rated person (their own only) |
| GET /ratings/:id; GET /ratings/:id/responses; GET /responses/:id | The rater and the rated person |
| POST /ratings/:id/responses | The rated person, once per rating |
| PATCH, DELETE /responses/:id | The reply's author |

URLs left out on purpose (for example `GET /givers`, `PATCH /messages/:id`, `DELETE /ratings/:id`) answer **405** with the reason.
</details>

## Key design decisions

- **Claiming is one step, so two people can never claim the same food.** The claim is a single conditional database update (`UPDATE listings SET status='claimed' WHERE id=? AND status='available'`). If two Receivers press Claim at the same moment, only one update succeeds and the other gets a friendly "someone else just claimed this". See [`create_claim` in app.py](app.py#L1128).
- **The address is revealed only after claiming.** Before a claim, a Receiver sees only the neighbourhood. The full address and the Giver's phone are added to the listing only for the person holding the claim (Contact Info Reveal, [app.py](app.py#L1046)). Claims, favourites and browse results never contain the address.
- **Distance is rounded to the nearest 0.5 km.** An exact distance from a few points could pinpoint someone's home, so the distance URL only ever returns a rounded number ([app.py](app.py#L1650)).
- **Access control on every URL.** A gateway check runs before every API request ([app.py](app.py#L254)): no valid session token means **401**. Each URL then applies its own rule from the table above, and anyone else gets **403**. Passwords are hashed, only a hash of each session token is stored, sessions last an hour, and five failed logins lock an account for 15 minutes.
- **Soft deletes keep the history honest.** Accounts, listings, pickup locations, messages and rating replies are marked deleted or deactivated rather than erased, so past claims, ratings and reports still make sense. Ratings and reports can't be deleted at all. Favourites and sessions, which nothing depends on, are deleted for real.
- **Listings expire on their own.** Expired listings disappear from Browse and from everyone's favourites. The prototype checks this whenever listings are read, standing in for the scheduler in the design ([app.py](app.py#L657)).

## Tech stack

- **Back end:** Python 3.12, Flask 3, SQLite, gunicorn
- **Front end:** plain HTML, CSS and JavaScript modules, with no framework and no build step. Every value shown on screen is escaped, so user text can't inject code.
- **Maps:** a built-in lookup of Pittsburgh zip codes to neighbourhoods behind the Mapping Gateway (free, no API key, easy to swap for a real provider)
- **Hosting:** Render (free plan), deployed from [render.yaml](render.yaml) on every push to `main`
- **Tests:** 80 API tests covering every URL and access rule ([tests/run_tests.py](tests/run_tests.py)), plus 25 tests for privacy, demo mode and the prototype's additions ([tests/test_portfolio.py](tests/test_portfolio.py))

## Run it locally

You need Python 3.8 or newer.

```bash
git clone https://github.com/michelleamah/sharebite.git
cd sharebite
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python app.py
```

Open http://localhost:8080. With `DEMO_MODE=1` (the default in `.env.example`), an empty database is filled with Pittsburgh sample data. To wipe it and start fresh:

```bash
python demo_data.py reset
```

Run the tests (stop anything using port 8080 first):

```bash
python tests/run_tests.py
python -m unittest tests/test_portfolio.py
```

### Project layout

```
app.py            API: every URL, its access rule and the business logic
mapping.py        Mapping Gateway: Pittsburgh zip code -> neighbourhood and map point
demo_data.py      Demo data, one-click demo accounts, and demo neighbours who reply
static/           The website: index.html, css/, img/, js/ (one file per area of the app)
tests/            API tests and portfolio tests
render.yaml       Render deployment settings
```

## Deploy (Render, free)

[render.yaml](render.yaml) describes the service, so Render can set it up in one step: **New → Blueprint → pick this repo → Apply**. It runs gunicorn with one worker, turns on demo mode, and redeploys on every push to `main`. The free plan's disk is temporary, so the demo data starts fresh whenever the service restarts.

## About the demo

Everyone in the demo is made up. Each "Try as" click creates a separate account, so visitors don't see each other's activity. In demo mode only, the made-up neighbours reply to messages and confirm pickups, so a visitor can finish the whole flow alone. Support staff and system services are part of the design but have no screens. Their URLs answer 403 to Givers and Receivers.

The demo listings use free food photos from Unsplash ([credits](static/img/photos/CREDITS.md)). Listings without a photo, including food that visitors post without one, show a simple drawing for their kind of food. Icons are from [Lucide](https://lucide.dev) (ISC licence).

## My role

I designed ShareBite, both the product and the system: the scenarios, the business entities, the business logic and workflows, the services and their layering, the REST API, and the access rule for every URL. The design report is the source of truth for this prototype. The API began as my class homework. I then built this prototype (the website, demo mode, deployment and these docs), directing the work, reviewing it, and making the product decisions along the way.

Read the full case study: [docs/case-study.md](docs/case-study.md).
