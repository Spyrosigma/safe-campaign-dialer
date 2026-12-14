"""Exercise the running HTTP service and background worker with synthetic data."""

import sys
import time
from uuid import uuid4

import httpx2


def main(base_url):
    with httpx2.Client(base_url=base_url, trust_env=False) as client:

        def post(path, **kwargs):
            return (
                client.post(path, headers={"Idempotency-Key": str(uuid4())}, **kwargs)
                .raise_for_status()
                .json()
            )

        wid = post("/workspaces", json={"minutes": 1, "cap": 2})["workspace_id"]
        root = "/workspaces/" + wid
        client.put(
            root + "/do-not-call", json={"phone": "+91 98765 43211"}
        ).raise_for_status()
        data = post(
            root + "/campaigns",
            files={"file": ("demo.csv", "phone\n9876543210\n9876543211\n", "text/csv")},
        )
        path = root + "/campaigns/" + data["campaign_id"]
        post(path + "/start")
        print("Campaign status", path)
        previous = None
        for _ in range(40):
            snap = client.get(path).raise_for_status().json()
            if snap != previous:
                print(snap["leads"], snap["workspace"])
                previous = snap
            if snap["status"] == "completed":
                assert snap["leads"] == {"answered": 1, "blocked": 1}
                assert snap["workspace"]["spent_minutes"] == 1
                print("Live check passed.")
                return
            if snap["next_opening"]:
                print("Outside calling hours. Deferred until", snap["next_opening"])
                return
            time.sleep(0.25)
        raise SystemExit(
            "Worker did not complete within 10 seconds. Check worker logs."
        )


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:3000")
