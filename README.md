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
python tests/run_tests.py     # runs the test suite on its own empty database
```

Stop anything already using port 8080 before running the tests.
