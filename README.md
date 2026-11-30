# ShareBite

ShareBite is a web app where neighbours post food they won't use, such as extra groceries, home-cooked leftovers or garden produce, so people nearby can claim it before it goes to waste.

> Work in progress. A full README with a live demo link is coming.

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

Tests (stop anything using port 8080 first):

```bash
python tests/run_tests.py                  # the original 80 API tests, on their own empty database
python -m unittest tests/test_portfolio.py  # tests for the portfolio additions
```
