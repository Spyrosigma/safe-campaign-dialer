import hashlib
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, FastAPI, Form, Header, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from .dashboard import overview
from .db import balance, database, lock_workspace
from .imports import MAX_BYTES, normalize, parse_csv
from .simulation import add_sample_history, run_race

WEB = Path(__file__).with_name("web")

Key = Annotated[str, Header(alias="Idempotency-Key", pattern=r"^[!-~]{1,128}$")]
ROOT = "/workspaces/{workspace_id}"
CAMPAIGN = ROOT + "/campaigns/{campaign_id}"


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Workspace(Payload):
    minutes: int = Field(ge=0, le=1_000_000)
    cap: int = Field(ge=1, le=100)


class Credit(Payload):
    minutes: int = Field(ge=1, le=1_000_000)


class Block(Payload):
    phone: str = Field(max_length=40)


router = APIRouter()


def require_workspace(conn, workspace_id):
    row = lock_workspace(conn, workspace_id)
    if not row:
        raise HTTPException(404, "Workspace not found")
    return row


def once(request, scope, key, payload, operation):
    """Serialize a key before looking it up. A failed transaction leaves no replay."""
    digest = hashlib.sha256(payload).hexdigest()
    with request.app.state.pool.connection() as conn:
        conn.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"{scope}:{key}",)
        )
        previous = conn.execute(
            "SELECT * FROM requests WHERE scope=%s AND key=%s", (scope, key)
        ).fetchone()
        if previous:
            if previous["fingerprint"] != digest:
                raise HTTPException(409, "Key already used with different input")
            return previous["response"]
        response = operation(conn)
        conn.execute(
            "INSERT INTO requests VALUES (%s,%s,%s,%s)",
            (scope, key, digest, Jsonb(response)),
        )
        return response


@router.get("/health")
def health(request: Request):
    with request.app.state.pool.connection() as conn:
        conn.execute("SELECT 1")
    return {"status": "ok"}


@router.get("/", include_in_schema=False)
def dashboard():
    return FileResponse(WEB / "index.html")


@router.get(ROOT)
def workspace_overview(request: Request, workspace_id: UUID):
    with request.app.state.pool.connection() as conn:
        return overview(conn, workspace_id)


@router.post("/demo/workspace", status_code=201)
def demo_workspace(request: Request, key: Key):
    def create(conn):
        row = conn.execute(
            "INSERT INTO workspaces(cap,purchased) VALUES (5,3000) RETURNING id"
        ).fetchone()
        add_sample_history(conn, row["id"])
        return {"workspace_id": str(row["id"])}

    return once(request, "demo-workspace", key, b"", create)


@router.post("/demo/race")
def demo_race(request: Request, body: Workspace, key: Key):
    def simulate(conn):
        # Only one 20-connection demonstration may run at a time.
        if not conn.execute("SELECT pg_try_advisory_xact_lock(840032) AS ok").fetchone()["ok"]:
            raise HTTPException(409, "Another demo is running. Try again shortly.")
        return run_race(body.minutes, body.cap)

    return once(request, "demo-race", key, body.model_dump_json().encode(), simulate)


@router.post("/workspaces", status_code=201)
def create_workspace(request: Request, body: Workspace, key: Key):
    def create(conn):
        row = conn.execute(
            "INSERT INTO workspaces(cap,purchased) VALUES (%s,%s) RETURNING *",
            (body.cap, body.minutes),
        ).fetchone()
        return {"workspace_id": str(row["id"]), **balance(row)}

    return once(request, "create", key, body.model_dump_json().encode(), create)


@router.post(ROOT + "/credits")
def add_demo_minutes(request: Request, workspace_id: UUID, body: Credit, key: Key):
    def credit(conn):
        require_workspace(conn, workspace_id)
        row = conn.execute(
            "UPDATE workspaces SET purchased=purchased+%s WHERE id=%s RETURNING *",
            (body.minutes, workspace_id),
        ).fetchone()
        return balance(row)

    return once(
        request, f"{workspace_id}:credit", key, body.model_dump_json().encode(), credit
    )


@router.put(ROOT + "/do-not-call")
def block_phone(request: Request, workspace_id: UUID, body: Block):
    """Add a number. A repeated PUT is harmless."""
    phone = normalize(body.phone)
    with request.app.state.pool.connection() as conn:
        require_workspace(conn, workspace_id)
        conn.execute(
            "INSERT INTO blocked VALUES (%s,%s) ON CONFLICT DO NOTHING",
            (workspace_id, phone),
        )
        return {"blocked": phone}


@router.post(ROOT + "/campaigns", status_code=201)
def upload_csv(request: Request, workspace_id: UUID, file: UploadFile, key: Key,
               name: str = Form("", max_length=80)):
    """Upload a UTF-8 CSV with phone and optional outcomes columns."""
    data = file.file.read(MAX_BYTES + 1)
    leads, duplicates = parse_csv(data)

    def upload(conn):
        if not conn.execute(
            "SELECT 1 FROM workspaces WHERE id=%s", (workspace_id,)
        ).fetchone():
            raise HTTPException(404, "Workspace not found")
        campaign = conn.execute(
            "INSERT INTO campaigns(workspace_id,name,created_at) VALUES (%s,%s,now()) RETURNING id",
            (workspace_id, name.strip() or None),
        ).fetchone()["id"]
        with conn.cursor().copy(
            "COPY leads(campaign_id,phone,script) FROM STDIN"
        ) as copy:
            for phone, script in leads.items():
                copy.write_row((campaign, phone, script))
        return {
            "campaign_id": str(campaign),
            "accepted": len(leads),
            "duplicates": duplicates,
        }

    # Keep fingerprints compatible with existing uploads that had no name.
    payload = b"\xff" + name.encode() + b"\0" + data if name else data
    return once(request, f"{workspace_id}:upload", key, payload, upload)


@router.post(CAMPAIGN + "/start")
def start_campaign(request: Request, workspace_id: UUID, campaign_id: UUID, key: Key):
    def start(conn):
        require_workspace(conn, workspace_id)
        updated = conn.execute(
            """UPDATE campaigns SET started=true
            WHERE workspace_id=%s AND id=%s AND NOT started""",
            (workspace_id, campaign_id),
        )
        if (
            not updated.rowcount
            and not conn.execute(
                "SELECT 1 FROM campaigns WHERE workspace_id=%s AND id=%s",
                (workspace_id, campaign_id),
            ).fetchone()
        ):
            raise HTTPException(404, "Campaign not found")
        return {"campaign_id": str(campaign_id), "started": True}

    return once(request, f"{workspace_id}:start", key, campaign_id.bytes, start)


@router.get(CAMPAIGN)
def status(request: Request, workspace_id: UUID, campaign_id: UUID):
    """Consistent campaign snapshot and workspace-wide billing totals."""
    with request.app.state.pool.connection() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        row = conn.execute(
            """SELECT w.*, c.started FROM campaigns c
            JOIN workspaces w ON c.workspace_id=w.id WHERE w.id=%s AND c.id=%s""",
            (workspace_id, campaign_id),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Campaign not found")
        counts = {
            item["state"]: item["n"]
            for item in conn.execute(
                "SELECT state,count(*) n FROM leads WHERE campaign_id=%s GROUP BY state",
                (campaign_id,),
            )
        }
        attempts = conn.execute(
            """SELECT a.id, right(l.phone,4) phone_suffix, a.number,
            a.started_at, a.settled_at, CASE WHEN a.settled_at IS NULL THEN 'active' ELSE a.outcome END result
            FROM attempts a JOIN leads l ON a.lead_id=l.id WHERE l.campaign_id=%s
            ORDER BY a.started_at DESC,l.id DESC LIMIT 20""",
            (campaign_id,),
        ).fetchall()
        due = conn.execute(
            """SELECT min(due_at) FILTER (WHERE tries>0) AS next_retry,
                min(due_at) FILTER (WHERE tries=0 AND due_at>'epoch') AS next_opening FROM leads
            WHERE campaign_id=%s AND state='pending'""",
            (campaign_id,),
        ).fetchone()
        state = "running" if "pending" in counts or "active" in counts else "completed"
        return {
            "campaign_id": campaign_id,
            "status": state if row["started"] else "draft",
            "leads": counts,
            "workspace": balance(row),
            **due,
            "recent_attempts": attempts,
        }


def create_app(*, isolated=False):
    @asynccontextmanager
    async def lifespan(app):
        with database(isolated=isolated) as pool:
            app.state.pool = pool
            yield

    app = FastAPI(
        title="Safe Campaign Dialler",
        version="1.0",
        lifespan=lifespan,
        description="Local simulation only. Supply a unique Idempotency-Key for every new POST.",
    )
    app.include_router(router)
    app.mount("/assets", StaticFiles(directory=WEB), name="assets")
    return app


app = create_app()
