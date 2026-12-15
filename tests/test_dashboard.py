from uuid import uuid4

from dialler.demo import post, workspace


def test_dashboard_and_sample_workspace(api):
    assert api.get("/").status_code == 200
    assert api.get("/assets/app.js").status_code == 200
    demo = post(api, "/demo/workspace", "sample")
    assert demo == post(api, "/demo/workspace", "sample")
    info = api.get("/workspaces/" + demo["workspace_id"]).json()
    assert sum(day["answered"] for day in info["activity"]) == info["workspace"]["spent_minutes"]
    assert info["campaigns"][0]["started"] is False
    assert info["workspace"]["active_calls"] == 0
    assert api.get(f"/workspaces/{uuid4()}").status_code == 404


def test_named_upload_and_replay(api):
    root = "/workspaces/" + workspace(api, 1, 1)
    url = root + "/campaigns"
    files = {"file": "phone\n9876543210\n"}
    post(api, url, "file", files=files, data={"name": "Follow up"})
    conflict = api.post(url, headers={"Idempotency-Key": "file"}, files=files, data={"name": "New"})
    assert conflict.status_code == 409
    assert api.get(root).json()["campaigns"][0]["name"] == "Follow up"


def test_demo_race_isolated(api):
    root = "/workspaces/" + workspace(api, 5, 5)
    result = post(api, "/demo/race", "race", json={"minutes": 1, "cap": 10})
    assert sum(result["started"]) == result["reserved_minutes"] == 1
    assert result["pending"] == 19
    assert api.get(root).json()["workspace"]["available_minutes"] == 5
