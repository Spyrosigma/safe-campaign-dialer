"""Repeatable, isolated walkthrough. Run with python -m dialler.demo."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from threading import Barrier
from uuid import uuid4

from fastapi.testclient import TestClient

from .api import create_app
from .worker import IST, admit_one, tick


def post(client, path, key=None, **kwargs):
    result = client.post(
        path, headers={"Idempotency-Key": key or str(uuid4())}, **kwargs
    )
    result.raise_for_status()
    return result.json()


def workspace(client, minutes, cap):
    row = post(client, "/workspaces", json={"minutes": minutes, "cap": cap})
    return row["workspace_id"]


def campaign(client, wid, csv):
    root = f"/workspaces/{wid}/campaigns"
    data = post(client, root, files={"file": ("leads.csv", csv, "text/csv")})
    path = f"{root}/{data['campaign_id']}"
    key = str(uuid4())
    first = post(client, path + "/start", key)
    replay = post(client, path + "/start", key)
    assert first == replay
    return path


def compete(pool, count, operation):
    """Every competitor holds its own connection before the barrier opens."""
    barrier = Barrier(count, timeout=20)

    def contender(_):
        with pool.connection() as conn:
            barrier.wait()
            return operation(conn)

    with ThreadPoolExecutor(max_workers=count) as executor:
        return list(executor.map(contender, range(count)))


def show(client, path, label):
    snapshot = client.get(path).raise_for_status().json()
    wallet = snapshot["workspace"]
    print(
        f"  {label:<22} {snapshot['leads']}  |  "
        f"available {wallet['available_minutes']}  reserved {wallet['reserved_minutes']}  "
        f"spent {wallet['spent_minutes']}  slots {wallet['active_calls']}/{wallet['cap']}"
    )
    return snapshot


def run(client):
    pool = client.app.state.pool
    instant = datetime(2026, 12, 15, 14, 0, tzinfo=IST)

    def clock():
        return instant

    print("1. Upload, replay start and block one number (simulated IST)")
    wid = workspace(client, 2, 2)
    path = campaign(
        client,
        wid,
        "phone,outcomes\n9876543210,answered\n9876543211,busy|answered\n9876543212,answered\n",
    )
    client.put(
        f"/workspaces/{wid}/do-not-call", json={"phone": "+91 98765 43212"}
    ).raise_for_status()
    tick(pool, clock)
    assert show(client, path, "14:00:00")["leads"] == {"active": 2, "blocked": 1}
    instant += timedelta(seconds=2)
    tick(pool, clock)
    assert show(client, path, "14:00:02 • busy")["workspace"]["available_minutes"] == 1
    instant += timedelta(seconds=30)
    tick(pool, clock)
    show(client, path, "14:00:32 • retry")
    instant += timedelta(seconds=2)
    tick(pool, clock)
    assert show(client, path, "14:00:34 • done")["status"] == "completed"

    for minutes, cap, expected in [(1, 10, 1), (20, 2, 2)]:
        print(f"\n20 simultaneous starts, {minutes} prepaid minute(s), cap {cap}")
        wid = workspace(client, minutes, cap)
        path = campaign(
            client, wid, "phone\n" + "".join(f"{9000000000 + i}\n" for i in range(20))
        )
        results = compete(pool, 20, lambda conn, wid=wid: admit_one(conn, wid, clock))
        snap = show(client, path, "After contention")
        assert len(snap["recent_attempts"]) == sum(bool(x) for x in results) == expected
        print(f"  Verified {expected} actual start(s)")

    print("\nClosing time and next-day retry")
    instant = instant.replace(hour=20, minute=59, second=50)
    wid = workspace(client, 1, 1)
    path = campaign(client, wid, "phone,outcomes\n9988776655,no_answer|answered\n")
    tick(pool, clock)
    instant += timedelta(seconds=2)
    tick(pool, clock)
    instant += timedelta(seconds=30)
    tick(pool, clock)
    assert show(client, path, "21:00:22 • deferred")["leads"] == {"pending": 1}
    instant = (instant + timedelta(days=1)).replace(hour=9, minute=0, second=0)
    tick(pool, clock)
    assert show(client, path, "09:00:00 • retry")["leads"] == {"active": 1}
    print("\nAll demo checks passed. No real calls were placed.")


if __name__ == "__main__":
    with TestClient(create_app(isolated=True)) as api:
        run(api)
