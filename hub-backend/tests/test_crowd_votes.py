"""公开派单的隐私边界、互斥席位、信誉与纠偏。"""
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from app.crowd import review_summary, revise_review, weight_tenths
from tests.conftest import login_admin

BASE = "/api/v1/crowd"
TEXT = "今天我把工牌当成了地铁卡"


def participant(client, ip, cookies=None):
    return TestClient(client.app, client=(ip, 4321), cookies=cookies)


def submit(client, text=TEXT):
    r = client.post("/api/v1/submissions", json={
        "crowd_review": True, "title": "地铁", "tags": ["生活"], "blocks": [{"type": "text", "text": text}],
    })
    assert r.status_code == 201 and r.json()["crowd_review"]
    return r.json()["submission_id"]


def task(voter):
    r = voter.post(BASE + "/next", json={})
    assert r.status_code == 200 and "no-store" in r.headers["cache-control"]
    return r.json()["task"]


def ballot(voter, ticket, decision="approve", status=200):
    r = voter.post(BASE + "/vote", json={"ticket": ticket, "decision": decision})
    assert r.status_code == status
    if status == 200:
        assert r.json() == {"ok": True}


def test_signed_session_origin_and_no_empty_member_rows(client):
    trusted = {"Origin": "https://hub.example.org"}
    first = client.get(BASE + "/me", headers=trusted)
    assert "HttpOnly" in first.headers["set-cookie"]
    assert "SameSite=lax" in first.headers["set-cookie"]
    assert "no-store" in first.headers["cache-control"]
    assert first.headers["access-control-allow-origin"] == trusted["Origin"]
    assert first.headers["access-control-allow-credentials"] == "true"
    assert first.json() == {
        "alias": first.json()["alias"], "weight": 1, "votes": 0, "points": 0, "leaders": [], "accuracy": None,
        "banned": False,
    }
    assert client.get(BASE + "/me").json() == first.json()
    assert task(client) is None
    with client.app.state.db.read() as conn:
        assert conn.execute("SELECT COUNT(*) FROM crowd_members").fetchone()[0] == 0
    for headers in ({"Origin": "https://untrusted.example.org"}, {"Origin": "null"}, {"Sec-Fetch-Site": "cross-site"}):
        denied = client.post(BASE + "/next", json={}, headers=headers)
        assert denied.status_code == 403
        assert "access-control-allow-origin" not in denied.headers
        assert "no-store" in denied.headers["cache-control"]
    with participant(client, "192.0.2.1", {"hub_review": "x" * 43 + ".invalid"}) as other:
        ballot(other, "fake", status=401)
        assert other.get(BASE + "/me").json()["alias"] != first.json()["alias"]


def test_production_identity_is_host_only_and_secure(client, test_settings):
    test_settings.app_env = "production"
    with TestClient(client.app, base_url="https://api.example.org") as https:
        first = https.get(BASE + "/me", headers={"Origin": test_settings.web_base_url})
        cookie = first.headers["set-cookie"]
        assert cookie.startswith("__Host-hub_review=")
        assert "Secure" in cookie and "Path=/" in cookie and "Domain=" not in cookie
        assert https.get(BASE + "/me").json()["alias"] == first.json()["alias"]
        assert https.get(BASE + "/me", headers={"Origin": "http://localhost:5173"}).status_code == 403


def test_ticket_binding_no_self_review_no_leaks_no_replays(client):
    with participant(client, "2001:db8:5::1") as author:
        item = submit(author)
        assert task(author) is None
        with participant(client, "2001:db8:5::2") as same_network:
            assert task(same_network) is None
        with participant(client, "192.0.2.7", author.cookies) as moved:
            assert task(moved) is None
    with participant(client, "192.0.2.1") as one, participant(client, "192.0.2.2") as two:
        assert one.post(BASE + "/next", json={"item_id": item}).status_code == 422
        preview = task(one)
        assert preview == task(one)
        assert set(preview) == {"ticket", "expires_at", "title", "text", "tags"}
        assert preview["text"] == TEXT and preview["tags"] == ["生活"]
        assert two.post(BASE + "/vote", json={"ticket": preview["ticket"], "decision": "approve"}).status_code == 401
        ticket2 = task(two)["ticket"]
        ballot(two, preview["ticket"], status=409)
        with participant(client, "192.0.2.3", one.cookies) as moved:
            ballot(moved, preview["ticket"], status=409)
        ballot(one, preview["ticket"])
        ballot(one, preview["ticket"], "reject", status=409)
        assert task(one) is None
        with participant(client, "::ffff:192.0.2.1") as new_cookie:
            assert task(new_cookie) is None
        ballot(two, ticket2, "risk")
        with participant(client, "192.0.2.4") as later:
            assert task(later) is None
        assert two.get(BASE + "/me").json()["accuracy"] is None
        with client.app.state.db.read() as conn:
            assert review_summary(conn, item, 0) == {"state": "arbitration", "approve": 1, "reject": 0, "risk": 1}


def test_lease_rechecks_content_before_vote_and_reissue(client):
    item = submit(client)
    with participant(client, "192.0.2.40") as voter:
        ticket = task(voter)["ticket"]
        with client.app.state.db.write() as conn:
            conn.execute("UPDATE items SET title='收件人联系方式' WHERE id=?", (item,))
        ballot(voter, ticket, status=409)
        assert task(voter) is None
        with client.app.state.db.read() as conn:
            assert review_summary(conn, item, 0) == {"state": "arbitration", "approve": 0, "reject": 0, "risk": 0}


def test_slots_expiry_and_permanent_skip(client):
    submit(client)
    voters = [participant(client, f"192.0.2.{n}") for n in range(1, 6)]
    try:
        with ThreadPoolExecutor(max_workers=5) as pool:
            initial = list(pool.map(task, voters))
        seated = [(v, t["ticket"]) for v, t in zip(voters, initial) if t]
        waiting = [v for v, t in zip(voters, initial) if not t]
        assert len(seated) == 3
        passed, skipped_ticket = seated[0]
        ballot(passed, skipped_ticket, "skip")
        assert task(passed) is None and passed.get(BASE + "/me").json()["votes"] == 0
        assert task(waiting[0]) is not None
        with client.app.state.db.write() as conn:
            conn.execute("UPDATE crowd_ballots SET expires_at='2000-01-01T00:00:00Z' WHERE ticket=?", (seated[1][1],))
        ballot(*seated[1], status=409)
        assert task(waiting[1]) is not None
        ballot(*seated[2], decision="risk")
        assert task(waiting[1]) is None
    finally:
        for voter in voters:
            voter.close()


def test_arbitration_updates_reputation_and_low_weight_requires_staff(client):
    item = submit(client)
    with participant(client, "192.0.2.1") as one, participant(client, "192.0.2.2") as two, participant(client, "192.0.2.3") as three:
        for voter, decision in [(one, "approve"), (two, "reject"), (three, "approve")]:
            ballot(voter, task(voter)["ticket"], decision)
        with client.app.state.db.read() as conn:
            assert review_summary(conn, item, 0)["state"] == "arbitration"
        owner = {"Authorization": f"Bearer {login_admin(client)}"}
        result = client.post(f"/api/v1/admin/items/{item}/review", json={"action": "approve"}, headers=owner)
        assert result.status_code == 200
        profile = one.get(BASE + "/me").json()
        assert (profile["points"], profile["accuracy"], profile["weight"]) == (2, 1, 1.1)
        assert len(profile["leaders"]) == 2
        assert all(set(member) == {"alias", "points", "votes"} for member in profile["leaders"])
        minority = two.get(BASE + "/me").json()
        assert (minority["points"], minority["accuracy"], minority["weight"]) == (0, 0, 0.9)

        next_item = submit(client, "回家时又刷了一次工牌")
        with participant(client, "192.0.2.4") as four, participant(client, "192.0.2.5") as five:
            for voter in [two, four, five]:
                ballot(voter, task(voter)["ticket"])
        with client.app.state.db.read() as conn:
            assert review_summary(conn, next_item, 0)["state"] == "arbitration"
        with client.app.state.db.write() as conn:
            for _ in range(2):
                revise_review(conn, item, 0, "reject")
        revised = one.get(BASE + "/me").json()
        assert (revised["points"], revised["accuracy"], revised["weight"]) == (0, 0, 0.9)
        assert two.get(BASE + "/me").json()["points"] == 2
        assert (weight_tenths(10, 0), weight_tenths(0, 10)) == (15, 5)


@pytest.mark.parametrize("auto, expected", [(False, "arbitration"), (True, "resolved")])
def test_unanimous_rejection_switch_and_ban(client, test_settings, auto, expected):
    test_settings.crowd_auto_resolve = auto
    item = submit(client)
    for n in (1, 2, 3):
        with participant(client, f"192.0.2.{n}") as voter:
            ballot(voter, task(voter)["ticket"], "reject")
    with client.app.state.db.write() as conn:
        assert review_summary(conn, item, 0) == {"state": expected, "approve": 0, "reject": 3, "risk": 0}
        assert conn.execute("SELECT status FROM items WHERE id=?", (item,)).fetchone()[0] == (
            "rejected" if auto else "pending"
        )
        conn.execute("UPDATE crowd_members SET banned=1")
    with participant(client, "192.0.2.3", voter.cookies) as banned:
        assert banned.get(BASE + "/me").json()["banned"] is True
        assert banned.post(BASE + "/next", json={}).status_code == 403
        ballot(banned, "invalid", status=403)
    assert client.get(BASE + "/me").json()["leaders"] == []


def test_review_suspension_preserves_author_appeal(client):
    with participant(client, "192.0.2.41") as author:
        submit(client)
        ballot(author, task(author)["ticket"], "risk")
        alias = author.get(BASE + "/me").json()["alias"]
        item = submit(author, "突然发现耳机没插，音乐全程外放")
        for n in (1, 2, 3):
            with participant(client, f"192.0.2.{n}") as voter:
                ballot(voter, task(voter)["ticket"], "reject")
        suspended = client.post(
            f"/api/v1/admin/crowd/members/{alias}", json={"banned": True},
            headers={"Authorization": f"Bearer {login_admin(client)}"},
        )
        assert suspended.status_code == 200
        assert author.get(BASE + "/me").json()["banned"] is True
        assert author.post(BASE + "/next", json={}).status_code == 403
        row, = author.get(BASE + "/submissions").json()["items"]
        assert row["id"] == item and row["can_appeal"] is True
        assert author.post(f"{BASE}/submissions/{item}/appeal").status_code == 200
        assert author.get(BASE + "/submissions").json()["items"][0]["status"] == "pending_recheck"


def test_rate_limit_and_disabled_routes(client, test_settings):
    for _ in range(30):
        assert task(client) is None
    limited = client.post(BASE + "/next", json={})
    assert limited.status_code == 429 and int(limited.headers["retry-after"]) > 0
    test_settings.capability_crowd_review = False
    assert client.get(BASE + "/me").status_code == 404
    assert client.post(BASE + "/next", json={}).status_code == 404
    ballot(client, "ticket", status=404)
