# ShareBite

ShareBite is a web app where neighbours post food they won't use, such as extra groceries, home-cooked leftovers or garden produce, so people nearby can claim it before it goes to waste.

**Live demo: https://sharebite-a5fc.onrender.com** (click *Try as Receiver* or *Try as Giver*, no sign-up needed). It's on a free plan, so the first visit after a quiet spell can take about a minute to wake up.

> A full README is coming.

## Run it locally

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python app.py                 # API at http://localhost:8080/api
```

With `DEMO_MODE=1` (the default in `.env.example`), an empty database is filled with Pittsburgh sample data on start-up. To wipe it and start fresh:

```bash
python demo_data.py reset
```

## Deploy (Render, free)

`render.yaml` describes the service, so Render can set it up in one step: **New → Blueprint → pick this repo → Apply**. It runs `gunicorn` with one worker, turns on demo mode, and redeploys on every push to `main`. The free plan's disk is temporary, so the demo data starts fresh whenever the service restarts. The free service also sleeps after 15 minutes without visitors, and the next visit takes about a minute to wake it.

Tests (stop anything using port 8080 first):

```bash
python tests/run_tests.py                  # the original 80 API tests, on their own empty database
python -m unittest tests/test_portfolio.py  # tests for the portfolio additions
```
