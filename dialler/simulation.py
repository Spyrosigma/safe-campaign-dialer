"""Synthetic history and the isolated concurrency demo for the local dashboard."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from threading import Barrier

from .db import balance, database
from .worker import DURATION, IST, admit_one


def compete(pool, count, operation):
    """Every competitor holds its own connection before the barrier opens."""
    barrier = Barrier(count, timeout=20)

    def contender(_):
        with pool.connection() as conn:
            barrier.wait()
            return operation(conn)

    with ThreadPoolExecutor(max_workers=count) as executor:
        return list(executor.map(contender, range(count)))


def add_sample_history(conn, workspace_id):
    """Seed finished examples only. The independent worker can only pick up started drafts."""
    today = datetime.now(IST).replace(hour=10, minute=0, second=0, microsecond=0)
    # Each missed lead contributes three attempts. Each answered lead spends one minute.
    history = [
        ("Early access invites", 58, 10), ("Customer survey", 91, 13),
        ("Renewal reminders", 76, 11), ("Partner outreach", 124, 18),
        ("Trial feedback", 97, 13), ("Course enquiries", 109, 16),
        ("Account reviews", 69, 12), ("Demo follow-ups", 93, 14),
        ("Event invitations", 154, 19), ("Trial onboarding", 103, 13),
        ("Customer check-ins", 122, 15), ("Webinar follow-up", 172, 22),
        ("Plan renewals", 138, 16), ("Welcome calls", 184, 21),
    ]
    spent = sum(answered for _, answered, _ in history)
    conn.execute("UPDATE workspaces SET spent=%s WHERE id=%s", (spent, workspace_id))
    for offset, (name, answered, missed) in enumerate(history, -len(history)):
        day = today + timedelta(days=offset)
        campaign_id = conn.execute(
            "INSERT INTO campaigns(workspace_id, name, created_at, started) "
            "VALUES (%s, %s, %s, true) RETURNING id",
            (workspace_id, name, day),
        ).fetchone()["id"]
        leads = conn.execute(
            """INSERT INTO leads (campaign_id, phone, script, state, tries, due_at)
            SELECT %s, '+91900000' || lpad(i::text, 4, '0'),
                ARRAY[CASE WHEN i <= %s THEN 'answered'
                           WHEN i %% 3 = 0 THEN 'busy' ELSE 'no_answer' END],
                CASE WHEN i <= %s THEN 'answered' ELSE 'exhausted' END,
                CASE WHEN i <= %s THEN 1 ELSE 3 END, %s
            FROM generate_series(1, %s) AS i RETURNING id, script, tries""",
            (campaign_id, answered, answered, answered, day, answered + missed),
        ).fetchall()
        with conn.cursor().copy(
            "COPY attempts (lead_id, number, started_at, finishes_at, settled_at, outcome) FROM STDIN"
        ) as stream:
            for i, lead in enumerate(leads):
                for number, seconds in enumerate((0, 32, 94)[:lead['tries']], 1):
                    start = day + timedelta(seconds=5*i + seconds)
                    end = start + DURATION
                    stream.write_row((lead["id"], number, start, end, end, lead["script"][0]))

    draft = conn.execute(
        "INSERT INTO campaigns(workspace_id, name, created_at) "
        "VALUES (%s, 'Product launch outreach', now()) RETURNING id", (workspace_id,),
    ).fetchone()["id"]
    conn.execute(
        """INSERT INTO leads(campaign_id, phone, script)
        SELECT %s, '+9198765432' || lpad(i::text, 2, '0'),
               CASE WHEN i %% 5 = 0 THEN ARRAY['busy','answered']
                    ELSE ARRAY['answered'] END FROM generate_series(0, 23) AS i""",
        (draft,),
    )
    conn.execute("INSERT INTO blocked VALUES (%s, '+919876543213')", (workspace_id,))


def run_race(minutes, cap):
    """The test clock and competing connections only see this temporary schema."""
    with database(isolated=True) as pool:
        with pool.connection() as conn:
            wid = conn.execute(
                "INSERT INTO workspaces(purchased,cap) VALUES (%s,%s) RETURNING id",
                (minutes, cap),
            ).fetchone()["id"]
            for offset in (0, 10):
                conn.execute(
                    """WITH campaign AS (
                       INSERT INTO campaigns(workspace_id, started) VALUES (%s,true) RETURNING id
                    ) INSERT INTO leads(campaign_id,phone,script)
                    SELECT id, '+91' || (9000000000 + %s + i)::text, ARRAY['answered']
                    FROM campaign, generate_series(0,9) i""", (wid, offset)
                )
        noon = datetime.now(IST).replace(hour=12, minute=0, second=0, microsecond=0)
        attempts = compete(pool, 20, lambda conn: admit_one(conn, wid, lambda: noon))
        with pool.connection() as conn:
            wallet = conn.execute("SELECT * FROM workspaces WHERE id=%s", (wid,)).fetchone()
            pending = conn.execute("SELECT count(*) AS n FROM leads WHERE state='pending'").fetchone()
        return {"started": [bool(a) for a in attempts], "pending": pending["n"], **balance(wallet)}
