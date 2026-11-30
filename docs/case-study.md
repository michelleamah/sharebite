# ShareBite: designing a neighbourhood food-sharing app, from scenarios to a live prototype

**Role:** product and system designer · **Type:** class project, extended into a working prototype · **Prototype built with:** AI coding assistance (Claude Code)
**Live demo:** [sharebite-a5fc.onrender.com](https://sharebite-a5fc.onrender.com) · **Code:** [github.com/michelleamah/sharebite](https://github.com/michelleamah/sharebite)

![ShareBite on desktop: browsing free food near Oakland, Pittsburgh](screenshots/00-desktop-browse.jpg)

## The problem

Good food gets thrown out at home every day: the extra half tray from Sunday dinner, a glut of garden tomatoes, groceries bought twice. Often someone a few streets away would gladly use it. What's missing is a simple, trustworthy way to say "this is available, come and get it" without posting your home address to strangers.

ShareBite is a web app where neighbours post food they won't use, and people nearby claim it before it goes to waste.

## Users

- **Givers** have surplus food. They want posting to take a minute, to hand food over to someone reliable, and to keep their address private until someone has actually committed to coming.
- **Receivers** want free food nearby. They need to know what it is, roughly where it is, when they can pick it up, and that it's really theirs before they travel.

Two more roles exist in the design but have no screens: **support staff**, who review reports, and **system services**, such as the scheduler that expires listings.

## My design process

I worked from the outside in, letting each step define the next.

### 1. Scenarios

I started with ten scenarios in plain language. For example: *a Giver creates a listing with a photo, quantity and pickup window*, *a Receiver claims a listing, marking it unavailable to others*, and *Givers and Receivers rate each other after a completed pickup*. Each scenario became a short sequence of what the person does and what the system must do, which surfaced the hard parts early. Two people claiming the same food at once was one of them.

### 2. Entities

From the scenarios I identified **11 business entities**: Giver, Receiver, Listing, Claim, Message, Notification, Rating, Favourite, Pickup Location, Report and Rating Response. Each got its properties, constraints and relationships. For example, *a listing can have at most one active claim*, and *a party can rate a claim only once*. An ER diagram tied them together.

### 3. Logic and workflows

Next came the decisions the system makes, not just the data it stores:

- **8 pieces of business logic:** Listing Availability Check, Claim Validation, Distance Calculation, Search/Filter, Contact Info Reveal, Notification Trigger, Listing Expiration and Rating Aggregation
- **2 workflows:** the **Listing Lifecycle** (post → claim → reveal → message → confirm → complete, or expire) with its exceptions (cancellations, no-shows, disputes, one-sided confirmation), and **Account Registration**

### 4. Services

I grouped the logic into **19 services in five layers**: data, business, workflow, gateway and utility. The layering rule is that requests flow down the layers and **data services never call each other**. That rule forced clear decisions. For example, claiming a listing and creating the claim had to live in the same data service (Listing & Claim Management), so a claim happens in one step and nothing needs undoing if it fails.

### 5. REST API

Each data service became a resource: Giver (with Pickup Locations), Receiver (with Favourites), Listing (with Claims and Reports), Message, and Rating (with Responses). Two **computed resources**, a Distance Calculation and a Rating Summary, are worked out on request and never stored. I also wrote down which URLs should **not** exist and why. For example: *no `GET /givers`, because emails and phones are private*, and *no `PATCH /messages`, because a conversation can't be rewritten after a dispute*.

### 6. Access control

For every URL I wrote down exactly who may call it: anyone, any signed-in user, "that Giver", the people on a claim, the rated person, support staff, or system only. This was the hardest step. A data service can't check another service's data, so the workflow and the gateway had to do those checks first. I also learned that internal services need access rules too, not just users.

### 7. Prototype

The API was built during the class, with 80 tests covering every URL and access rule. For my portfolio I turned it into a working product:

- a **mobile-first website** for both roles, following my UI mockups (Browse, Listing Detail and Activity Dashboard)
- **demo mode:** one click on "Try as Receiver" or "Try as Giver" opens a fresh account in Pittsburgh with history already in it
- a **free deployment** that updates on every push

I directed and reviewed the build, made the product calls, and used Claude Code as an AI coding assistant for the implementation.

## Key decisions

| Decision | Why |
|---|---|
| **Claim in one step** (a single conditional update) | Two people racing for the same food must never both "win". Reliability was one of my two highest-priority quality attributes. |
| **Address only after claiming** | A leaked home address is a safety risk, not just a privacy one. Before claiming, Receivers see only the neighbourhood. |
| **Distance rounded to 0.5 km** | I realised a calculation can leak private data: exact distances from a few points could locate a home. |
| **Access rule on every URL** | 401 without a valid session, 403 for anyone the rule doesn't allow, and 405 for URLs that shouldn't exist. |
| **Soft deletes** | Past claims, ratings and reports must still make sense after someone deletes a listing or their account. |
| **Internal login rather than "Sign in with Google"** | One person can be both a Giver and a Receiver with separate accounts, which doesn't fit a single Google identity. The cost: I'm responsible for hashing passwords and locking accounts after failed logins. |

## The result

| Browse | Before a claim | After a claim | Messages | Rating |
|---|---|---|---|---|
| ![Browse](screenshots/02-browse.jpg) | ![Before claim](screenshots/03-before-claim.jpg) | ![After claim](screenshots/04-after-claim.jpg) | ![Messages](screenshots/06-messages.jpg) | ![Rating](screenshots/07-rate.jpg) |

On the Giver side, a dashboard shows incoming claims and pickups still to rate, and posting food takes about a minute, with a photo or a friendly default drawing.

| Giver dashboard | Posting food | Profile and rating summary |
|---|---|---|
| ![Giver dashboard](screenshots/09-giver-dashboard.jpg) | ![Post food](screenshots/10-post-food.jpg) | ![Profile](screenshots/08-profile.jpg) |

## What I learned

- **Access control is product design.** Deciding who can see an address, a phone number or a rating shaped the screens as much as any wireframe did. The "before" and "after" states of the listing page come straight from the access rules.
- **Calculations can leak private data.** A helpful "how far away is it?" feature could have revealed someone's home. Rounding it was a small change with a big safety payoff.
- **Writing down what not to build is useful.** Listing the URLs that shouldn't exist, and why, made the API simpler and made the privacy rules easy to explain.
- **A layering rule forces good decisions.** "Data services never call each other" felt strict, but it's why the claim is safe: the check and the update had to live in one place.
- **A demo needs its own design.** For strangers to try a two-sided app alone, they need ready-made history and a counterpart who responds. Demo accounts with made-up neighbours made the whole flow explorable in a couple of minutes.

## What I'd do next

- **Notifications:** in-app alerts when a listing is claimed or a message arrives (a scenario in my design that the prototype doesn't build yet), then email or SMS
- **A real scheduler** for listing expiry, and automatic completion after a grace period when only one side confirms
- **A support-staff tool** to review and resolve reports without touching the database
- **Real geocoding** behind the existing Mapping Gateway, so ShareBite works beyond Pittsburgh
- **Persistent storage** (a hosted database and image storage) instead of the demo's temporary disk
- **Accessibility and multiple languages,** which I rated as long-term priorities for a service meant for every neighbour
