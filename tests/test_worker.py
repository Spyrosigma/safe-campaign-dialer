from datetime import UTC, datetime, timedelta

import pytest

from dialler.demo import campaign, workspace
from dialler.worker import IST, admit_one, settle, tick


@pytest.mark.parametrize(
    "local_time,allowed",
    [("08:59:59", False), ("09:00:00", True), ("20:59:59", True), ("21:00:00", False)],
)
def test_ist_boundaries(api, pool, local_time, allowed):
    wid = workspace(api, 1, 1)
    path = campaign(api, wid, "phone\n9876543210")
    start = datetime.fromisoformat("2026-12-15T" + local_time).replace(tzinfo=IST)
    tick(pool, lambda: start.astimezone(UTC))
    assert len(api.get(path).json()["recent_attempts"]) == int(allowed)
    if not allowed:
        opening = start.replace(hour=9, minute=0, second=0) + timedelta(
            days=int(start.hour >= 21)
        )
        tick(pool, lambda: opening)
        assert api.get(path).json()["leads"] == {"active": 1}


def test_retry_at_next_opening(api, pool):
    wid = workspace(api, 1, 1)
    path = campaign(api, wid, "phone,outcomes\n9876543210,busy|answered")
    start = datetime(2026, 12, 15, 20, 59, 59, tzinfo=IST)
    tick(pool, lambda: start)
    tick(pool, lambda: start + timedelta(seconds=2))
    morning = datetime(2026, 12, 16, 9, tzinfo=IST)
    tick(pool, lambda: morning - timedelta(seconds=1))
    snap = api.get(path).json()
    assert snap["workspace"]["available_minutes"] == 1
    assert datetime.fromisoformat(snap["next_retry"]) == morning
    assert len(snap["recent_attempts"]) == 1
    tick(pool, lambda: morning)
    tick(pool, lambda: morning + timedelta(seconds=2))
    snap = api.get(path).json()
    assert snap["status"] == "completed"
    assert snap["workspace"]["spent_minutes"] == 1
    assert [a["result"] for a in snap["recent_attempts"]] == ["answered", "busy"]


def test_suppression_between_attempts(api, pool, noon):
    wid = workspace(api, 1, 1)
    path = campaign(api, wid, "phone,outcomes\n9876543210,no_answer|answered")
    tick(pool, noon)
    tick(pool, lambda: noon() + timedelta(seconds=2))
    api.put(
        f"/workspaces/{wid}/do-not-call", json={"phone": "9876543210"}
    ).raise_for_status()
    tick(pool, lambda: noon() + timedelta(seconds=32))
    snap = api.get(path).json()
    assert snap["leads"] == {"blocked": 1}
    assert len(snap["recent_attempts"]) == 1
    assert snap["workspace"]["available_minutes"] == 1


def test_backoff_and_exhaustion(api, pool, noon):
    wid = workspace(api, 1, 1)
    path = campaign(api, wid, "phone,outcomes\n9876543210,busy")
    for seconds, count in [
        (0, 1),
        (2, 1),
        (31, 1),
        (32, 2),
        (34, 2),
        (93, 2),
        (94, 3),
        (96, 3),
        (999, 3),
    ]:
        tick(pool, lambda seconds=seconds: noon() + timedelta(seconds=seconds))
        snap = api.get(path).json()
        assert len(snap["recent_attempts"]) == count
    assert snap["leads"] == {"exhausted": 1}
    assert snap["workspace"]["available_minutes"] == 1


def test_rollback_and_recovery(api, pool, noon):
    wid = workspace(api, 1, 1)
    path = campaign(api, wid, "phone\n9876543210")
    with pytest.raises(RuntimeError), pool.connection() as conn:
        assert admit_one(conn, wid, noon)
        raise RuntimeError("simulate worker exit before commit")
    snap = api.get(path).json()
    assert snap["workspace"]["active_calls"] == 0 and not snap["recent_attempts"]
    with pool.connection() as conn:
        attempt = admit_one(conn, wid, noon)
    with pool.connection() as conn:
        assert not settle(conn, wid, attempt, noon)
    # A fresh poll needs no in-memory data from the original worker.
    tick(pool, lambda: noon() + timedelta(hours=1))
    snap = api.get(path).json()
    assert snap["workspace"]["spent_minutes"] == 1
    assert snap["status"] == "completed"


def test_closing_time_rechecked_after_selecting_lead(api, pool):
    wid = workspace(api, 1, 1)
    path = campaign(api, wid, "phone\n9876543210")
    before = datetime(2026, 12, 15, 20, 59, 59, tzinfo=IST)
    instants = iter([before, before + timedelta(seconds=1)])
    with pool.connection() as conn:
        assert admit_one(conn, wid, lambda: next(instants)) is None
    snapshot = api.get(path).json()
    assert datetime.fromisoformat(snapshot["next_opening"]) == datetime(
        2026, 12, 16, 9, tzinfo=IST
    )
    assert snapshot["workspace"]["available_minutes"] == 1
    assert snapshot["recent_attempts"] == []
