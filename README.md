# Green Basket Natural Foods API

Practice project for the Byte City (RUET CSE Fest 2K27) API preliminary. It implements the mock problem in
[SPEC.md](SPEC.md): products, stock, and orders for a fictional natural-foods shop.

## Run on Windows

First setup (needs Python 3.13):

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
```

Start the server:

```powershell
.\.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

- Shop window for people: http://127.0.0.1:8000/
- Technical API page: http://127.0.0.1:8000/docs
- Health check: http://127.0.0.1:8000/health

## Hosting

`render.yaml` describes a free Render web service: it installs `requirements.txt`, starts
`uvicorn app.main:app --host 0.0.0.0 --port $PORT`, and uses `/health` as the health check.
In Render, choose **New → Blueprint** and pick this repository.

Render's free plan sleeps after about 15 minutes without traffic, and the first request after that
can take up to a minute. Because data lives in memory, the shop resets to its 12 sample products after a sleep or restart.

## Check it

```powershell
.\.venv\Scripts\python -m pytest -q
.\.venv\Scripts\python judge_check.py http://127.0.0.1:8000
```

`pytest` runs 81 rule checks inside Python. `judge_check.py` acts like the contest grader: it calls a running server over
HTTP with public-style and hidden-style cases and reports PASS/FAIL and response times.

## Files

| File | Job |
|---|---|
| `SPEC.md` | The problem statement (written to mimic the organisers) |
| `app/models.py` | Input rules: types, lengths, allowed values |
| `app/store.py` | Shop memory and business rules: stock, expiry, orders, status changes |
| `app/main.py` | The addresses (endpoints) and the single error format |
| `static/index.html` | Shop-window demo page (not graded) |
| `tests/test_api.py` | Automated tests |
| `judge_check.py` | Grader-style HTTP checks |

## Design notes

- Data is kept in memory (Python dictionaries). It resets when the server restarts. The spec does not require a database.
- Money is stored as whole poisha, so totals are always exact.
- A lock around order placement and cancellation means parallel orders can never oversell stock (tested with 30 parallel orders).
- Orders are all-or-nothing: every check runs before any stock is changed.

## Tech stack and credits

- Python 3.13, [FastAPI](https://fastapi.tiangolo.com/) (MIT), [Pydantic](https://docs.pydantic.dev/) (MIT),
  [Uvicorn](https://www.uvicorn.org/) (BSD-3), [pytest](https://pytest.org/) (MIT), [HTTPX](https://www.python-httpx.org/) (BSD-3)
- No AI models or datasets are used by the API itself. Product data is fictional.

## AI tools used

- **Claude Code** (Anthropic, Claude Opus 5.5) wrote the spec, code, tests and this README as a rehearsal, with the team reviewing.
