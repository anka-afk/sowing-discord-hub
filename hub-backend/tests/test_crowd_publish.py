"""Community decisions and staff decisions share one atomic publication path."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.routers import admin
from tests.conftest import login_admin


def submit(client, text="今天把工牌当成地铁卡", enroll=True):
    result = client.post(
        "/api/v1/submissions",
        json={"blocks": [{"type": "text", "text": text}], "crowd_review": enroll},
    )
    assert result.status_code == 201
    assert result.json()["crowd_review"] == enroll
    return result.json()["submission_id"]


def ballot(client, number, decision="approve"):
    voter = TestClient(client.app, client=(f"192.0.2.{number}", 1234))
    task = voter.post("/api/v1/crowd/next", json={}).json()["task"]
    return voter, {"ticket": task["ticket"], "decision": decision}


def vote(client, number, decision="approve"):
    voter, data = ballot(client, number, decision)
    with voter:
        response = voter.post("/api/v1/crowd/vote", json=data)
        assert response.status_code == 200


def test_automatic_publication_and_report_recheck(client):
    owner = {"Authorization": f"Bearer {login_admin(client)}"}
    item = submit(client)
    for number in range(1, 4):
        vote(client, number)
    public = client.get(f"/api/v1/items/{item}").json()
    assert public["summary"] == "今天把工牌当成地铁卡"
    assert public["seq"] == 1 and public["published_at"]
    assert "crowd" not in public
    path = f"/api/v1/admin/items/{item}/review"
    assert client.post(path, headers=owner, json={"action": "reject"}).status_code == 409
    logs = client.get("/api/v1/admin/audit-logs", headers=owner).json()["items"]
    assert len(logs) == 1
    assert (logs[0]["admin_id"], logs[0]["action"], logs[0]["detail"]["seq"]) == (
        "system:crowd", "review_approve", 1,
    )
    with client.app.state.db.write() as conn:
        assert conn.execute("SELECT SUM(matched) FROM crowd_members").fetchone()[0] == 3
        conn.execute("UPDATE items SET status='pending_recheck' WHERE id=?", (item,))
    stale = client.post(path, headers=owner, json={"action": "reject", "expected_review_epoch": 0})
    assert stale.status_code == 409
    review = client.post(path, headers=owner, json={"action": "reject", "expected_review_epoch": 1})
    assert review.status_code == 200
    with client.app.state.db.read() as conn:
        totals = conn.execute("SELECT SUM(matched), SUM(missed) FROM crowd_members").fetchone()
        assert tuple(totals) == (0, 3)


def test_arbitration_prioritized_and_takedown_undoes_scores(client):
    owner = {"Authorization": f"Bearer {login_admin(client)}"}
    other = submit(client, "旧稿要继续由管理员审核", enroll=False)
    item = submit(client)
    vote(client, 1)
    vote(client, 2, "risk")
    queue = client.get("/api/v1/admin/queue", headers=owner)
    assert "no-store" in queue.headers["cache-control"]
    first, second = queue.json()["items"]
    assert first["id"] == item
    assert first["crowd"] == {"state": "arbitration", "approve": 1, "reject": 0, "risk": 1}
    assert second["id"] == other and second["crowd"] is None
    base = f"/api/v1/admin/items/{item}"
    assert client.post(base + "/review", headers=owner, json={"action": "approve"}).status_code == 200
    with client.app.state.db.read() as conn:
        assert conn.execute("SELECT SUM(matched) FROM crowd_members").fetchone()[0] == 1
    assert client.post(base + "/takedown", headers=owner, json={"reason": "removed"}).status_code == 200
    with client.app.state.db.read() as conn:
        assert conn.execute("SELECT SUM(matched+missed) FROM crowd_members").fetchone()[0] == 0


def test_publication_rolls_back_with_last_ballot(client, monkeypatch):
    item = submit(client)
    vote(client, 1)
    vote(client, 2)
    voter, data = ballot(client, 3)

    def fail_settlement(*args):
        raise HTTPException(status_code=503, detail="Simulated settlement failure")

    with voter:
        with monkeypatch.context() as patch:
            patch.setattr(admin, "finish_review", fail_settlement)
            assert voter.post("/api/v1/crowd/vote", json=data).status_code == 503
        with client.app.state.db.read() as conn:
            row = conn.execute("SELECT * FROM items WHERE id=?", (item,)).fetchone()
            assert row["status"] == "pending" and row["seq"] is None
            assert conn.execute("SELECT current_seq FROM seq_generator").fetchone()[0] == 0
            assert conn.execute("SELECT COUNT(*) FROM audit_logs").fetchone()[0] == 0
            assert conn.execute("SELECT COUNT(decision) FROM crowd_ballots").fetchone()[0] == 2
            assert conn.execute("SELECT approved_cnt FROM submitter_reputation").fetchone()[0] == 0
        assert voter.post("/api/v1/crowd/vote", json=data).status_code == 200
    assert client.get(f"/api/v1/items/{item}").json()["seq"] == 1


def test_last_ballot_racing_staff_produces_one_decision(client):
    owner = {"Authorization": f"Bearer {login_admin(client)}"}
    item = submit(client)
    vote(client, 1, "reject")
    vote(client, 2, "reject")
    voter, data = ballot(client, 3, "reject")
    start = Barrier(2)

    def finalize(sender, url, **kwargs):
        start.wait(timeout=10)
        return sender.post(url, **kwargs).status_code

    with voter, ThreadPoolExecutor(max_workers=2) as pool:
        final_vote = pool.submit(finalize, voter, "/api/v1/crowd/vote", json=data)
        staff = pool.submit(
            finalize, client, f"/api/v1/admin/items/{item}/review",
            headers=owner, json={"action": "approve", "expected_review_epoch": 0},
        )
        results = final_vote.result(), staff.result()
    assert results.count(200) == 1
    with client.app.state.db.read() as conn:
        assert conn.execute("SELECT COUNT(*) FROM audit_logs").fetchone()[0] == 1
        rep = conn.execute("SELECT approved_cnt, rejected_cnt FROM submitter_reputation").fetchone()
        assert tuple(rep) == ((0, 1) if results[0] == 200 else (1, 0))


@pytest.mark.parametrize("enroll", [False, True])
def test_publication_guard_rejects_missing_consent_or_missing_votes(client, test_settings, enroll):
    item = submit(client, enroll=enroll)
    db = client.app.state.db
    with db.write() as conn:
        row = conn.execute("SELECT * FROM items WHERE id=?", (item,)).fetchone()
        with pytest.raises(HTTPException) as exc:
            admin.resolve_crowd(conn, row, "approve", test_settings, db)
        assert exc.value.status_code == 409
        assert db.current_global_seq(conn) == 0


def test_appeal_changes_staff_queue_and_reverses_reputation(client):
    owner = {"Authorization": f"Bearer {login_admin(client)}"}
    item = submit(client)
    for number in range(1, 4):
        vote(client, number, "reject")
    with client.app.state.db.read() as conn:
        assert conn.execute("SELECT rejected_cnt FROM submitter_reputation").fetchone()[0] == 1
    assert client.post(f"/api/v1/crowd/submissions/{item}/appeal").status_code == 200
    queue = client.get("/api/v1/admin/queue?status=pending_recheck", headers=owner).json()
    card = queue["items"][0]
    assert card["crowd_appeal"] is True and card["crowd"] is None and card["review_epoch"] == 1
    logs = client.get("/api/v1/admin/audit-logs?action=crowd_appeal", headers=owner).json()
    assert [entry["target_id"] for entry in logs["items"]] == [item]
    approved = client.post(
        f"/api/v1/admin/items/{item}/review",
        headers=owner, json={"action": "approve", "expected_review_epoch": 1},
    )
    assert approved.json()["seq"] == 1
    with client.app.state.db.read() as conn:
        rep = conn.execute("SELECT approved_cnt, rejected_cnt FROM submitter_reputation").fetchone()
        assert tuple(rep) == (1, 0)
        assert conn.execute("SELECT SUM(missed) FROM crowd_members").fetchone()[0] == 3
