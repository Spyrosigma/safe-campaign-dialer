"""Read one consistent workspace snapshot for the browser."""

from fastapi import HTTPException

from .db import balance
from .worker import next_open


def overview(conn, workspace_id):
    conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
    wallet = conn.execute(
        "SELECT *, now() AS instant FROM workspaces WHERE id=%s", (workspace_id,)
    ).fetchone()
    if not wallet:
        raise HTTPException(404, "Workspace not found")
    campaigns = conn.execute(
        """SELECT c.id, c.name, c.started, c.created_at, count(l.id) AS total,
            count(*) FILTER (WHERE state='answered') AS answered,
            count(*) FILTER (WHERE state='blocked') AS blocked,
            count(*) FILTER (WHERE state='active') AS active,
            count(*) FILTER (WHERE state='pending') AS pending,
            count(*) FILTER (WHERE state='exhausted') AS exhausted,
            min(due_at) FILTER (WHERE state='pending') AS due
        FROM campaigns c LEFT JOIN leads l ON l.campaign_id=c.id
        WHERE c.workspace_id=%s GROUP BY c.id
        ORDER BY c.created_at DESC NULLS LAST, c.id""", (workspace_id,)
    ).fetchall()
    activity = conn.execute(
        """SELECT (a.started_at AT TIME ZONE 'Asia/Kolkata')::date AS day,
            count(*) AS total,
            count(*) FILTER (WHERE a.outcome='answered' AND a.settled_at IS NOT NULL) AS answered,
            count(*) FILTER (WHERE a.outcome='busy' AND a.settled_at IS NOT NULL) AS busy,
            count(*) FILTER (WHERE a.outcome='no_answer' AND a.settled_at IS NOT NULL) AS no_answer
        FROM attempts a JOIN leads l ON l.id=a.lead_id
        JOIN campaigns c ON c.id=l.campaign_id
        WHERE c.workspace_id=%s GROUP BY day ORDER BY day""", (workspace_id,)
    ).fetchall()
    blocked = conn.execute(
        "SELECT phone FROM blocked WHERE workspace_id=%s ORDER BY phone", (workspace_id,)
    ).fetchall()
    now = wallet["instant"]
    return {
        "workspace": balance(wallet),
        "campaigns": campaigns,
        "blocked": [item["phone"] for item in blocked],
        "activity": activity,
        "now": now,
        "next_opening": next_open(now) if next_open(now) > now else None,
    }
