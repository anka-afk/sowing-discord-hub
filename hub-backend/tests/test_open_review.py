from fastapi.testclient import TestClient
import pytest

from app.cli_admin import create_admin
from app.jobs import run_media_cleanup
from tests.conftest import login_admin
from tests.test_crowd_votes import BASE, ballot, participant, submit, task

MINE = BASE + "/submissions"
MEMBERS = "/api/v1/admin/crowd/members"


@pytest.mark.parametrize("overrides", [
    {"crowd_review": False},
    {"attribution": {"submitter_name": "署名用户"}},
    {"title": "请加微 信"},
    {"title": "这串数字", "blocks": [{"type": "text", "text": "１３８ 一二三四 ５６７８"}]},
    {"tags": ["example.org"]},
    {"title": "我的 wx abc_dEf"},
    {"title": "例子 example.org请看这里"},
    {"tags": ["联系方式＠邮箱"]},
    {"blocks": [{"type": "text", "text": "群友" + chr(0x200b) + "聊天"}]},
    {"blocks": [{"type": "video_link", "url": "https://www.bilibili.com/video/BV1web"}]},
])
def test_private_by_default_and_sensitive_fallback(client, overrides):
    data = {"crowd_review": True, "blocks": [{"type": "text", "text": "普通文本"}], **overrides}
    res = client.post("/api/v1/submissions", json=data)
    assert res.status_code == 201 and res.json()["crowd_review"] is False
    assert not res.cookies
    with participant(client, "192.0.2.84") as visitor:
        assert task(visitor) is None
    with client.app.state.db.read() as conn:
        assert conn.execute("SELECT status FROM items").fetchone()[0] == "pending"
        assert conn.execute("SELECT COUNT(*) FROM crowd_cases").fetchone()[0] == 0


def test_consent_cors_and_old_clients(client):
    url = "/api/v1/submissions"
    data = {"blocks": [{"type": "text", "text": "一个段子"}]}
    for path in (url, BASE + "/next"):
        res = client.options(path, headers={
            "Origin": "https://hub.example.org", "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        })
        assert res.status_code == 200
        assert res.headers["access-control-allow-credentials"] == "true"
        assert res.headers["access-control-allow-origin"] == "https://hub.example.org"
    assert client.post(url, json=dict(data, crowd_review="yes")).status_code == 422
    assert client.post(url, json=dict(data, crowd_review=True),
                       headers={"Origin": "https://other.example.org"}).status_code == 403
    res = client.post(url, json=data)
    assert not res.json()["crowd_review"] and not res.cookies
    client.app.state.settings.capability_crowd_review = False
    assert client.get("/api/v1/meta").json()["capabilities"]["crowd_review"] is False
    assert client.post(BASE + "/next", json={}).status_code == 404


def test_only_submitter_can_appeal_once_and_staff_can_correct_result(client):
    item = submit(client)
    path = MINE + "/" + item + "/appeal"
    for n in range(3):
        with participant(client, f"192.0.2.{n+1}") as voter:
            ballot(voter, task(voter)["ticket"], "reject")
    with participant(client, "192.0.2.9") as stranger:
        stranger.get(BASE + "/me")
        assert stranger.get(MINE).json()["items"] == []
        assert stranger.post(path).status_code == 404
    assert client.get(MINE).json()["items"][0]["can_appeal"]
    assert client.post(path, headers={"origin": "https://untrusted.invalid"}).status_code == 403
    assert client.post(path).status_code == 200
    assert client.post(path).status_code == 409
    with participant(client, "192.0.2.15") as visitor:
        assert task(visitor) is None
    headers = {"Authorization": "Bearer " + login_admin(client)}
    queue = client.get("/api/v1/admin/queue?status=pending_recheck", headers=headers).json()["items"][0]
    assert queue["crowd_appeal"] and queue["review_epoch"] == 1
    assert client.post(f"/api/v1/admin/items/{item}/review", headers=headers,
                       json={"action": "approve", "expected_review_epoch": 1}).status_code == 200
    assert client.get(MINE).json()["items"][0]["status"] == "approved"
    with client.app.state.db.read() as conn:
        assert tuple(conn.execute("SELECT SUM(matched),SUM(missed) FROM crowd_members").fetchone()) == (0, 3)
        assert tuple(conn.execute("SELECT approved_cnt,rejected_cnt FROM submitter_reputation").fetchone()) == (1, 0)
        assert conn.execute("SELECT COUNT(*) FROM audit_logs WHERE action='crowd_appeal'").fetchone()[0] == 1


def test_expired_appeal_is_closed(client):
    item = submit(client)
    for n in range(3):
        with participant(client, f"192.0.2.{n+1}") as voter:
            ballot(voter, task(voter)["ticket"], "reject")
    with client.app.state.db.write() as conn:
        conn.execute("UPDATE items SET reviewed_at='2020-01-01T00:00:00Z'")
    assert not client.get(MINE).json()["items"][0]["can_appeal"]
    assert client.post(MINE + "/" + item + "/appeal").status_code == 409


def test_only_super_admin_may_suspend_and_voted_cases_escalate(client):
    item = submit(client)
    db = client.app.state.db
    owner = {"Authorization": "Bearer " + login_admin(client)}
    create_admin(db, "mod", "moderator-test-only", "moderator")
    mod = {"Authorization": "Bearer " + login_admin(client, "mod", "moderator-test-only")}
    assert client.get(MEMBERS).status_code == 401
    assert client.get(MEMBERS, headers=mod).status_code == 403
    with participant(client, "192.0.2.2") as voter, participant(client, "192.0.2.3") as other:
        ballot(voter, task(voter)["ticket"])
        ticket = task(other)["ticket"]
        member = client.get(MEMBERS, headers=owner, params={"item_id": item}).json()["items"][0]
        assert set(member) == {"alias", "votes", "matched", "missed", "banned", "decision"}
        assert member["decision"] == "approve"
        path = MEMBERS + "/" + member["alias"]
        assert client.post(path, headers=mod, json={"banned": True}).status_code == 403
        assert client.post(path, headers=owner, json={"banned": True}).status_code == 200
        ballot(other, ticket, status=409)
        assert voter.post(BASE + "/next", json={}).status_code == 403
        assert client.post(path, headers=owner, json={"banned": False}).status_code == 200
        assert task(voter) is None
        with db.read() as conn:
            assert conn.execute("SELECT state FROM crowd_cases").fetchone()[0] == "arbitration"
            assert conn.execute("SELECT COUNT(*) FROM audit_logs WHERE action LIKE 'crowd_%'").fetchone()[0] == 2


def test_cleanup_expires_unfinished_cases_without_scoring(client):
    submit(client)
    state = client.app.state
    with participant(client, "192.0.2.5") as voter:
        ballot(voter, task(voter)["ticket"])
        with state.db.write() as conn:
            conn.execute("UPDATE items SET created_at='2020-01-01T00:00:00Z'")
        run_media_cleanup(state.db, state.storage, state.settings)
        assert voter.get(BASE + "/me").json()["accuracy"] is None
        with state.db.read() as conn:
            assert conn.execute("SELECT state FROM crowd_cases").fetchone()[0] == "resolved"
