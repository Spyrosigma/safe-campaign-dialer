CREATE TABLE IF NOT EXISTS workspaces (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    cap integer NOT NULL CHECK (cap BETWEEN 1 AND 100),
    purchased bigint NOT NULL CHECK (purchased >= 0),
    spent bigint NOT NULL DEFAULT 0 CHECK (spent >= 0),
    active integer NOT NULL DEFAULT 0 CHECK (active BETWEEN 0 AND cap),
    CHECK (active + spent <= purchased)
);

CREATE TABLE IF NOT EXISTS blocked (
    workspace_id uuid REFERENCES workspaces,
    phone text NOT NULL,
    PRIMARY KEY (workspace_id, phone)
);

CREATE TABLE IF NOT EXISTS campaigns (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id uuid NOT NULL REFERENCES workspaces,
    started boolean NOT NULL DEFAULT false
);
CREATE INDEX IF NOT EXISTS campaigns_by_workspace ON campaigns(workspace_id);

CREATE TABLE IF NOT EXISTS leads (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    campaign_id uuid NOT NULL REFERENCES campaigns,
    phone text NOT NULL,
    script text[] NOT NULL,
    state text NOT NULL DEFAULT 'pending'
        CHECK (state IN ('pending','active','answered','blocked','exhausted')),
    tries smallint NOT NULL DEFAULT 0 CHECK (tries BETWEEN 0 AND 3),
    due_at timestamptz NOT NULL DEFAULT 'epoch',
    UNIQUE (campaign_id, phone)
);
CREATE INDEX IF NOT EXISTS ready_leads ON leads(campaign_id, due_at, id)
    WHERE state = 'pending';

CREATE TABLE IF NOT EXISTS attempts (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    lead_id bigint NOT NULL REFERENCES leads,
    number smallint NOT NULL CHECK (number BETWEEN 1 AND 3),
    started_at timestamptz NOT NULL,
    finishes_at timestamptz NOT NULL,
    outcome text NOT NULL CHECK (outcome IN ('answered','busy','no_answer')),
    settled_at timestamptz,
    UNIQUE (lead_id, number)
);
CREATE UNIQUE INDEX IF NOT EXISTS one_live_attempt ON attempts(lead_id)
    WHERE settled_at IS NULL;
CREATE INDEX IF NOT EXISTS due_completions ON attempts(finishes_at)
    WHERE settled_at IS NULL;

CREATE TABLE IF NOT EXISTS requests (
    scope text NOT NULL,
    key text NOT NULL,
    fingerprint text NOT NULL,
    response jsonb NOT NULL,
    PRIMARY KEY (scope, key)
);

-- Existing campaigns keep their IDs. Older uploads have no name or upload date.
ALTER TABLE campaigns ADD COLUMN IF NOT EXISTS name text;
ALTER TABLE campaigns ADD COLUMN IF NOT EXISTS created_at timestamptz;
