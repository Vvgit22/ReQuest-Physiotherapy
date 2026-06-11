"""
test_api.py
-----------
Smoke tests covering the rep-detection logic and the main REST endpoints.
Run:  python test_api.py     (no pytest required, but pytest also works)
"""
import os
# isolated test DB
os.environ["DATABASE_URL"] = "sqlite:///./test_request.db"

import datetime as dt
import game_logic as gl


def test_rep_detection_counts_full_reps_only():
    det = gl.RepDetector(target_rom=78)
    # a half-rep that never reaches the zone -> no count
    for rom in [10, 30, 50, 30, 5]:
        assert det.feed(rom) is None
    # a full rep: pull past target then return to rest
    seq = [10, 40, 70, 85, 90, 60, 20, 3]
    rep = None
    for rom in seq:
        out = det.feed(rom)
        if out:
            rep = out
    assert rep is not None, "a full rep should be detected"
    assert rep["quality"] in ("perfect", "good")
    print("PASS rep detection")


def test_classify_and_xp():
    assert gl.classify_rep(60, 78) == "incomplete"
    assert gl.classify_rep(80, 78) == "good"
    assert gl.classify_rep(95, 78) == "perfect"
    assert gl.xp_for_rep("perfect") == 15
    assert gl.xp_for_rep("incomplete") == 0
    print("PASS classify + xp")


def test_level_rollover():
    st = gl.apply_xp(level=14, xp=340, gained=15)
    assert st["level"] == 14 and st["xp"] == 355
    st = gl.apply_xp(level=1, xp=490, gained=30)   # crosses a level
    assert st["level"] == 2 and st["xp"] == 20 and st["levels_gained"] == 1
    print("PASS level rollover")


def test_streak():
    today = dt.date(2026, 6, 2)
    yesterday = dt.datetime(2026, 6, 1)
    assert gl.update_streak(yesterday, 5, today) == 6      # consecutive
    assert gl.update_streak(dt.datetime(2026, 5, 30), 5, today) == 1  # gap resets
    assert gl.update_streak(None, 0, today) == 1           # first ever
    print("PASS streak")


def test_adherence():
    today = dt.date(2026, 6, 2)
    completed = {today: 60, today - dt.timedelta(days=1): 30}
    out = gl.adherence_series(prescribed_per_day=60, completed_by_day=completed,
                              days=7, today=today)
    assert out["series"][-1]["adherence"] == 100   # 60/60 capped
    assert out["series"][-2]["adherence"] == 50     # 30/60
    assert 0 <= out["average"] <= 100
    print("PASS adherence")


def test_endpoints_with_testclient():
    """End-to-end against the real app via Starlette's TestClient (needs httpx)."""
    try:
        from fastapi.testclient import TestClient
    except Exception as e:
        print(f"SKIP endpoint test (TestClient unavailable: {e})")
        return
    import seed
    seed.run()  # fresh seeded test DB
    import main
    client = TestClient(main.app)

    # exercise library
    r = client.get("/exercises")
    assert r.status_code == 200 and len(r.json()) >= 4

    # physio caseload (DEV header auth)
    r = client.get("/physio/1/caseload")
    assert r.status_code == 200 and len(r.json()) == 4
    assert all("adherence" in p for p in r.json())

    # patient dashboard
    r = client.get("/patients/2/dashboard")
    assert r.status_code == 200
    body = r.json()
    assert body["player"]["level"] == 14
    assert len(body["today_quest"]) == 3

    # start a session and record a rep as patient 2 (DEV auth header)
    h = {"X-Demo-User-Id": "2"}
    sid = client.post("/sessions", headers=h).json()["id"]
    rep = client.post(f"/sessions/{sid}/reps", headers=h,
                      json={"peak_rom": 95, "target_rom": 78}).json()
    assert rep["quality"] == "perfect"
    done = client.post(f"/sessions/{sid}/complete", headers=h).json()
    assert done["status"] == "completed"
    print("PASS endpoints (TestClient)")


if __name__ == "__main__":
    test_rep_detection_counts_full_reps_only()
    test_classify_and_xp()
    test_level_rollover()
    test_streak()
    test_adherence()
    test_endpoints_with_testclient()
    print("\nALL TESTS PASSED")
