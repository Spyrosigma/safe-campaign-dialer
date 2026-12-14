# Safe Campaign Dialler

Upload a CSV of Indian mobile numbers, start a simulated calling campaign and track its progress through FastAPI. Calls and credits are simulated. Use synthetic data only.

## Run it

With Docker and Compose v2 installed, run these commands from the project root.

```sh
docker compose build api
docker compose up -d --wait
docker compose exec -T api python -m dialler.demo
```

The demo uses a simulated clock so it works at any hour. Watch what happens when 20 workers compete for the last prepaid minute. **Only one call starts.**

To try the API, open [Swagger UI](http://localhost:3000/docs), create a workspace, upload [leads.csv](examples/leads.csv) and start the campaign. Give each POST a new `Idempotency-Key`. Reuse it with the same input to retry safely.

## How it works

- The worker checks the workspace’s do-not-call list before each attempt. Calls can start from 9 AM until just before 9 PM IST.
- Campaigns share a workspace’s call limit and balance. A short PostgreSQL row lock lets the worker reserve one slot and one minute together.
- An answer spends the minute. Busy or unanswered calls release it and can retry after 30 seconds, then 60 seconds.

[Architecture diagram](docs/architecture.png) · [Editable Excalidraw file](sys.excalidraw)

## Tests

```sh
docker compose exec -T api python -m pytest -q -p no:cacheprovider
```

The [race tests](tests/test_races.py) cover simultaneous starts, duplicate results and repeated API requests. Run `docker compose down` to stop the services.
