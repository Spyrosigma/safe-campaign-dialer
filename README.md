# Safe Campaign Dialler

**What happens when 20 workers try to spend the last prepaid minute at the same time?**

I built this small FastAPI experiment to learn how PostgreSQL row locks prevent double spending. The dialler simulates calls so I can test how workers check a shared balance, reserve a minute and handle retries.

Only one worker can reserve the last minute. The database lock lasts just long enough to save the reservation. The call can then run without holding the lock.

## Run it

With Docker and Compose v2 installed, run these commands from the project root.

```sh
docker compose build api
docker compose up -d --wait
docker compose exec -T api python -m dialler.demo
```

The demo works at any hour. It runs two races with 20 workers. With one minute left, **one call starts**. With 20 minutes and a two-call limit, **two calls start**. Use synthetic phone numbers only.

Open the [dashboard](http://localhost:3000) to start with zero minutes and two call slots. Choose **Run demo** for an isolated 20-worker race, or **New campaign** to upload [leads.csv](examples/leads.csv) and start a campaign. Use **Add minutes** to fund the workspace. You can also select **Use sample CSV** in the upload form.

[API docs](http://localhost:3000/docs) are also available. Each POST needs a new `Idempotency-Key`. Reuse it with the same input to retry safely.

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
