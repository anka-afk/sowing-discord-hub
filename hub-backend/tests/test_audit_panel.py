from app.cli_admin import create_admin, set_admin_active
from tests.conftest import login_admin


def _account(client, username, role):
    password = "audit-test-only!"
    create_admin(client.app.state.db, username, password, role)
    return {"Authorization": f"Bearer {login_admin(client, username, password)}"}


def _submit(client, headers, text):
    result = client.post(
        "/api/v1/submissions",
        headers=headers,
        json={"title": text, "blocks": [{"type": "text", "text": text}]},
    )
    assert result.status_code == 201
    return result.json()["submission_id"]


def test_audit_scope_filters_and_pagination(client):
    owner = {"Authorization": f"Bearer {login_admin(client)}"}
    mod = _account(client, "alice", "moderator")
    observer = _account(client, "observer", "auditor")
    item = _submit(client, owner, "first")
    other = _submit(client, owner, "second")
    path = "/api/v1/admin/audit-logs"
    assert client.get(path).status_code == 401
    assert client.post(
        f"/api/v1/admin/items/{item}/review", headers=mod, json={"action": "approve"},
    ).status_code == 200
    assert client.post(
        f"/api/v1/admin/items/{other}/review", headers=owner,
        json={"action": "reject", "reject_reason": "duplicate"},
    ).status_code == 200
    takedown = f"/api/v1/admin/items/{item}/takedown"
    assert client.post(takedown, headers=owner, json={"reason": "removed"}).status_code == 200
    assert client.post(takedown, headers=owner, json={"reason": "again"}).status_code == 409

    personal = client.get(path, headers=mod).json()
    assert personal["scope"] == "personal"
    assert [row["action"] for row in personal["items"]] == ["review_approve"]
    assert client.get(path + "?username=admin", headers=mod).status_code == 403
    assert not client.get(path + "?action=takedown", headers=mod).json()["items"]
    assert not client.get(path + f"?target_id={other}", headers=mod).json()["items"]
    assert client.get(path + "?action=other", headers=owner).status_code == 422
    assert client.get(path + "?limit=101", headers=owner).status_code == 422
    assert client.get(path + "?offset=-1", headers=owner).status_code == 422
    for headers in (owner, observer):
        response = client.get(path + "?limit=2", headers=headers)
        assert "no-store" in response.headers["Cache-Control"]
        page = response.json()
        assert page["scope"] == "team" and page["has_more"]
        assert [r["action"] for r in page["items"]] == ["takedown", "review_reject"]
        assert page["items"][1]["detail"]["reason"] == "duplicate"
        end = client.get(path + "?limit=2&offset=2", headers=headers).json()
        assert not end["has_more"] and end["items"] == personal["items"]
        scoped = client.get(
            path, params={"username": "alice", "action": "review_approve", "target_id": item},
            headers=headers,
        )
        assert scoped.json()["items"] == personal["items"]


def test_auditor_cannot_review_or_use_privileged_media_and_submissions(client):
    observer = _account(client, "observer", "auditor")
    for path in ("queue", "stats"):
        assert client.get(f"/api/v1/admin/{path}", headers=observer).status_code == 403
    for suffix, payload in (("review", {"action": "approve"}), ("takedown", {"reason": "test"})):
        assert client.post(
            f"/api/v1/admin/items/test/{suffix}", headers=observer, json=payload,
        ).status_code == 403
    assert client.get("/api/v1/admin/media/test", headers=observer).status_code == 401
    assert client.post(
        "/api/v1/admin/media", headers=observer, files={"file": ("test.png", b"test", "image/png")},
    ).status_code == 403
    assert client.post(
        "/api/v1/submissions", headers=observer,
        json={"title": "test", "blocks": [{"type": "text", "text": "audit test"}]},
    ).status_code == 401
    set_admin_active(client.app.state.db, "observer", False)
    assert client.get("/api/v1/admin/audit-logs", headers=observer).status_code == 401


def test_stale_review_card_does_not_apply_after_report_reopens_item(client):
    owner = {"Authorization": f"Bearer {login_admin(client)}"}
    mod = _account(client, "alice", "moderator")
    item = _submit(client, owner, "stale review")
    queue = "/api/v1/admin/queue"
    url = f"/api/v1/admin/items/{item}/review"
    card = client.get(queue, headers=mod).json()["items"][0]
    assert card["review_epoch"] == 0
    assert client.post(
        url, headers=owner, json={"action": "approve", "expected_review_epoch": 0},
    ).status_code == 200
    with client.app.state.db.write() as conn:
        conn.execute("UPDATE items SET status='pending_recheck' WHERE id=?", (item,))
    for action in ("approve", "reject"):
        result = client.post(
            url, headers=mod, json={"action": action, "expected_review_epoch": card["review_epoch"]},
        )
        assert result.status_code == 409
    assert not client.get("/api/v1/admin/audit-logs", headers=mod).json()["items"]
    new = client.get(queue + "?status=pending_recheck", headers=mod).json()["items"][0]
    assert new["review_epoch"] == 1
    assert client.post(
        url, headers=mod, json={"action": "reject", "expected_review_epoch": new["review_epoch"]},
    ).status_code == 200
