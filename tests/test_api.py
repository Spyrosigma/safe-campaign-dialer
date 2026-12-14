from uuid import uuid4

import pytest

from dialler.demo import campaign, post, workspace
from dialler.worker import tick


def test_upload_normalization_and_replay(api, pool, noon):
    wid = workspace(api, 3, 3)
    root = f"/workspaces/{wid}/campaigns"
    data = "phone\n9876543210\n+91 98765 43210\n09876543211\n"
    one = post(api, root, "one", files={"file": data})
    assert one["accepted"] == 2 and one["duplicates"] == 1
    assert post(api, root, "one", files={"file": data}) == one
    path = root + "/" + one["campaign_id"]
    tick(pool, noon)
    draft = api.get(path).json()
    assert draft["status"] == "draft" and not draft["recent_attempts"]
    mismatch = api.post(
        root, headers={"Idempotency-Key": "one"}, files={"file": data + "9000000000\n"}
    )
    assert mismatch.status_code == 409
    second = post(api, root, files={"file": data})
    post(api, path + "/start", "start")
    assert (
        api.post(
            root + "/" + second["campaign_id"] + "/start",
            headers={"Idempotency-Key": "start"},
        ).status_code
        == 409
    )


@pytest.mark.parametrize(
    "data,code",
    [
        ("name\nabc", 422),
        ("phone\n", 422),
        ("phone\n9999999999\nbad", 422),
        ("phone,outcomes\n9876543210,invalid", 422),
        ("phone\n9876543210,foo", 422),
        (b"phone\n\xff", 422),
        ("phone\n" + "9876543210\n" * 5001, 413),
        (b"x" * 1048577, 413),
    ],
)
def test_invalid_upload_atomic_and_key_reusable(api, pool, data, code):
    wid = workspace(api, 1, 1)
    root = f"/workspaces/{wid}/campaigns"
    response = api.post(root, headers={"Idempotency-Key": "try"}, files={"file": data})
    assert response.status_code == code
    with pool.connection() as conn:
        assert conn.execute("SELECT count(*) n FROM campaigns").fetchone()["n"] == 0
    assert post(api, root, "try", files={"file": "phone\n9876543210"})["accepted"] == 1


def test_required_key_and_limits(api):
    valid = {"minutes": 1, "cap": 1}
    assert api.post("/workspaces", json=valid).status_code == 422
    for body in [
        {"minutes": -1, "cap": 1},
        {"minutes": 1, "cap": 0},
        {"minutes": 1.5, "cap": 2},
    ]:
        assert (
            api.post(
                "/workspaces", headers={"Idempotency-Key": "key"}, json=body
            ).status_code
            == 422
        )
    one = post(api, "/workspaces", "key", json=valid)
    assert one == post(api, "/workspaces", "key", json=valid)


def test_workspace_isolation_and_blocking(api, pool, noon):
    a, b = workspace(api, 1, 1), workspace(api, 1, 1)
    data = "phone\n9999999999\n9888888888"
    path_a, path_b = campaign(api, a, data), campaign(api, b, data)
    for _ in range(2):
        api.put(
            f"/workspaces/{a}/do-not-call", json={"phone": "+91 99999 99999"}
        ).raise_for_status()
    wrong = path_a.replace(a, b)
    assert api.get(wrong).status_code == 404
    assert (
        api.post(wrong + "/start", headers={"Idempotency-Key": "new"}).status_code
        == 404
    )
    assert api.get(f"/workspaces/{a}/campaigns/{uuid4()}").status_code == 404
    tick(pool, noon)
    assert api.get(path_a).json()["leads"] == {"blocked": 1, "active": 1}
    assert api.get(path_b).json()["leads"] == {"pending": 1, "active": 1}


def test_prepaid_top_up_unblocks_pending(api, pool, noon):
    wid = workspace(api, 0, 1)
    path = campaign(api, wid, "phone\n9999999999")
    tick(pool, noon)
    assert api.get(path).json()["leads"] == {"pending": 1}
    post(api, f"/workspaces/{wid}/credits", json={"minutes": 1})
    tick(pool, noon)
    assert api.get(path).json()["workspace"]["reserved_minutes"] == 1
