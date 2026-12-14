"""A fake start is a committed attempt row. A later poll delivers its result."""

import logging
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import psycopg

from .db import database, lock_workspace

IST = ZoneInfo("Asia/Kolkata")
DURATION = timedelta(seconds=2)
RETRY_DELAYS = (30, 60)


def next_open(instant: datetime) -> datetime:
    local = instant.astimezone(IST)
    morning = local.replace(hour=9, minute=0, second=0, microsecond=0)
    if local.hour < 9:
        return morning
    if local.hour >= 21:
        return morning + timedelta(days=1)
    return local


def now(conn, clock):
    # Read after locking. PostgreSQL now() would give the start of the transaction.
    return (
        clock()
        if clock
        else conn.execute("SELECT clock_timestamp() AS t").fetchone()["t"]
    )


def admit_one(conn, workspace_id, clock=None):
    """Caller owns one transaction. All writers take the workspace lock first."""
    wallet = lock_workspace(conn, workspace_id)
    conn.execute(
        """UPDATE leads l SET state='blocked'
        FROM campaigns c JOIN blocked b ON b.workspace_id=c.workspace_id
        WHERE c.workspace_id=%s AND c.started AND l.campaign_id=c.id
          AND l.state='pending' AND l.phone=b.phone""",
        (workspace_id,),
    )
    if (
        wallet["active"] >= wallet["cap"]
        or wallet["spent"] + wallet["active"] >= wallet["purchased"]
    ):
        return None
    lead = conn.execute(
        """SELECT l.* FROM leads l JOIN campaigns c ON l.campaign_id=c.id
        WHERE c.workspace_id=%s AND c.started AND l.state='pending' AND l.due_at<=%s
        ORDER BY l.due_at,l.id LIMIT 1 FOR UPDATE OF l""",
        (workspace_id, now(conn, clock)),
    ).fetchone()
    if not lead:
        return None

    start = now(conn, clock)
    opening = next_open(start)
    if opening > start:
        conn.execute(
            """UPDATE leads l SET due_at=%s FROM campaigns c
            WHERE l.campaign_id=c.id AND c.workspace_id=%s AND c.started
            AND l.state='pending' AND l.due_at<%s""",
            (opening, workspace_id, opening),
        )
        return None

    # Incrementing active reserves both a minute and a slot. No external I/O.
    conn.execute("UPDATE workspaces SET active=active+1 WHERE id=%s", (workspace_id,))
    conn.execute(
        "UPDATE leads SET state='active', tries=tries+1 WHERE id=%s", (lead["id"],)
    )
    script = lead["script"]
    outcome = script[min(lead["tries"], len(script) - 1)]
    return conn.execute(
        """INSERT INTO attempts(lead_id,number,started_at,finishes_at,outcome)
        VALUES (%s,%s,%s,%s,%s) RETURNING id""",
        (lead["id"], lead["tries"] + 1, start, start + DURATION, outcome),
    ).fetchone()["id"]


def settle(conn, workspace_id, attempt_id, clock=None):
    """Only the transaction that changes settled_at may debit or schedule retries."""
    lock_workspace(conn, workspace_id)
    instant = now(conn, clock)
    attempt = conn.execute(
        """UPDATE attempts a SET settled_at=%s FROM leads l
        JOIN campaigns c ON c.id=l.campaign_id
        WHERE c.workspace_id=%s AND a.id=%s AND l.id=a.lead_id
        AND a.settled_at IS NULL AND a.finishes_at<=%s RETURNING a.*""",
        (instant, workspace_id, attempt_id, instant),
    ).fetchone()
    if not attempt:
        return False

    answered = attempt["outcome"] == "answered"
    conn.execute(
        "UPDATE workspaces SET active=active-1, spent=spent+%s WHERE id=%s",
        (int(answered), workspace_id),
    )
    state = "answered" if answered else "exhausted"
    due = instant
    if not answered and attempt["number"] <= len(RETRY_DELAYS):
        state = "pending"
        due = next_open(
            instant + timedelta(seconds=RETRY_DELAYS[attempt["number"] - 1])
        )
    conn.execute(
        "UPDATE leads SET state=%s,due_at=%s WHERE id=%s",
        (state, due, attempt["lead_id"]),
    )
    return True


def tick(pool, clock=None):
    """Discovery can be stale. Recheck every decision under the per-workspace lock."""
    with pool.connection() as conn:
        instant = now(conn, clock)
        finished = conn.execute(
            """SELECT c.workspace_id, a.id FROM attempts a
            JOIN leads l ON l.id=a.lead_id JOIN campaigns c ON c.id=l.campaign_id
            WHERE a.settled_at IS NULL AND a.finishes_at<=%s ORDER BY a.finishes_at""",
            (instant,),
        ).fetchall()
    for attempt in finished:
        with pool.connection() as conn:
            settle(conn, attempt["workspace_id"], attempt["id"], clock)

    with pool.connection() as conn:
        ready = conn.execute(
            """SELECT DISTINCT c.workspace_id FROM campaigns c
            JOIN leads l ON c.id=l.campaign_id WHERE c.started AND l.state='pending'
            AND l.due_at<=%s""",
            (now(conn, clock),),
        ).fetchall()
    for workspace in ready:
        # Bound each pass so one large campaign cannot hold up other workspaces.
        for _ in range(100):
            with pool.connection() as conn:
                if not admit_one(conn, workspace["workspace_id"], clock):
                    break


def main():
    with database() as pool:
        print("Fake dialler ready (Asia/Kolkata, 09:00–21:00)")
        while True:
            try:
                tick(pool)
            except psycopg.OperationalError:
                logging.getLogger(__name__).exception(
                    "Database unavailable. Retrying on next poll"
                )
            time.sleep(0.5)


if __name__ == "__main__":
    main()
