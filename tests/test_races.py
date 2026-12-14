from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

import pytest

from dialler.demo import campaign, compete, post, workspace
from dialler.worker import admit_one, settle, tick


@pytest.mark.parametrize("minutes,cap,expected", [(1, 10, 1), (20, 2, 2), (5, 5, 5)])
def test_shared_workspace_contention(api, pool, noon, minutes, cap, expected):
    wid = workspace(api, minutes, cap)
    paths = [
        campaign(
            api,
            wid,
            "phone\n"
            + "".join(f"{9000000000 + i}\n" for i in range(offset, offset + 10)),
        )
        for offset in (0, 10)
    ]
    starts = compete(pool, 20, lambda conn: admit_one(conn, wid, noon))
    assert sum(bool(x) for x in starts) == expected
    snapshots = [api.get(path).json() for path in paths]
    assert sum(len(s["recent_attempts"]) for s in snapshots) == expected
    wallet = snapshots[0]["workspace"]
    assert wallet["active_calls"] == wallet["reserved_minutes"] == expected
    assert wallet["available_minutes"] == minutes - expected
    assert wallet["spent_minutes"] == 0
    later = noon() + timedelta(seconds=3)
    tick(pool, lambda: later)
    wallet = api.get(paths[0]).json()["workspace"]
    assert wallet["spent_minutes"] == expected
    assert wallet["active_calls"] == min(cap, minutes - expected)
    assert (
        wallet["available_minutes"] + wallet["active_calls"] + wallet["spent_minutes"]
        == minutes
    )


@pytest.mark.parametrize("outcome", ["answered", "busy"])
def test_one_lead_and_duplicate_completion(api, pool, noon, outcome):
    wid = workspace(api, 10, 10)
    path = campaign(api, wid, f"phone,outcomes\n9876543210,{outcome}\n")
    results = compete(pool, 10, lambda conn: admit_one(conn, wid, noon))
    (attempt,) = [r for r in results if r]
    results = compete(
        pool,
        10,
        lambda conn: settle(conn, wid, attempt, lambda: noon() + timedelta(seconds=2)),
    )
    assert sum(results) == 1
    snap = api.get(path).json()
    assert snap["workspace"]["active_calls"] == 0
    assert snap["workspace"]["spent_minutes"] == int(outcome == "answered")
    assert snap["leads"] == (
        {"answered": 1} if outcome == "answered" else {"pending": 1}
    )
    assert len(snap["recent_attempts"]) == 1


def test_simultaneous_http_replays(api, pool, noon):
    def race(fn):
        barrier = Barrier(8, timeout=10)

        def call(_):
            barrier.wait()
            return fn()

        with ThreadPoolExecutor(8) as executor:
            results = list(executor.map(call, range(8)))
        assert all(r == results[0] for r in results)
        return results[0]

    wid = workspace(api, 0, 10)
    root = f"/workspaces/{wid}"
    race(lambda: post(api, root + "/credits", "pay", json={"minutes": 5}))
    data = race(
        lambda: post(
            api, root + "/campaigns", "import", files={"file": "phone\n9999999999\n"}
        )
    )
    path = root + "/campaigns/" + data["campaign_id"]
    race(lambda: post(api, path + "/start", "go"))
    tick(pool, noon)
    post(api, path + "/start", "another-key")
    tick(pool, noon)
    snap = api.get(path).json()
    assert snap["workspace"]["purchased_minutes"] == 5
    assert len(snap["recent_attempts"]) == 1
    with pool.connection() as conn:
        assert conn.execute("SELECT count(*) AS n FROM campaigns").fetchone()["n"] == 1


def test_independent_workspace_during_lock(api, pool, noon):
    a, b = workspace(api, 1, 1), workspace(api, 1, 1)
    campaign(api, a, "phone\n9999999999")
    campaign(api, b, "phone\n9999999999")
    with pool.connection() as first, pool.connection() as second:
        assert admit_one(first, a, noon)
        # The first transaction is still open, so a shared global lock would time out.
        second.execute("SET LOCAL lock_timeout='2s'")
        assert admit_one(second, b, noon)
