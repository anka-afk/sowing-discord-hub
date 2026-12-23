import json

from fastapi import HTTPException
from fastapi.testclient import TestClient
import pytest

from app.main import create_app
from app.routers import admin
from tests.conftest import (
    collector_headers, make_animated_gif_bytes, make_pattern_image_bytes, register_bot_instance,
)
from tests.test_crowd_votes import BASE, ballot, participant, task


def rich(voter):
    res = voter.post(BASE + "/next", json={"rich": True})
    assert res.status_code == 200
    return res.json()["task"]


def media(voter, assignment, slot=0):
    return voter.post(BASE + "/media", json={"ticket": assignment["ticket"], "slot": slot})


def upload(client, gif=False, headers=None):
    file = ("a.gif", make_animated_gif_bytes(), "image/gif") if gif else (
        "a.png", make_pattern_image_bytes(), "image/png")
    r = client.post("/api/v1/submissions/media", files={"file": file}, headers=headers)
    assert r.status_code == 200 and not r.json()["duplicate"]
    return {"type": "gif" if gif else "image", "media_id": r.json()["media_id"]}


def create(client, blocks, headers=None):
    res = client.post("/api/v1/submissions", headers=headers, json={"blocks": blocks})
    assert res.status_code == 201
    return res.json()


def test_backfill_initial_only_and_no_duplicate_or_reset(client, test_settings):
    old = create(client, [upload(client)])
    assert not old["crowd_review"]
    for status in ("rejected", "approved", "takedown", "pending_recheck"):
        item = create(client, [{"type": "text", "text": status}])
        with client.app.state.db.write() as db:
            db.execute("UPDATE items SET status=? WHERE id=?", (status, item["submission_id"]))
    test_settings.crowd_all_submissions = True
    with TestClient(create_app(test_settings)) as api:
        assert api.get("/api/v1/meta").json()["capabilities"]["crowd_all_submissions"]
        assert rich(api) is None  # 历史网页投稿的来源地址仍不能参与自审
        with participant(api, "192.0.2.1") as voter:
            assert task(voter) is None  # 旧版纯文本客户端
            assignment = rich(voter)
            assert media(voter, assignment).status_code == 200
            ballot(voter, assignment["ticket"], "risk")
    with create_app(test_settings).state.db.read() as db:
        cases = db.execute("SELECT item_id,state FROM crowd_cases").fetchall()
        assert [tuple(c) for c in cases] == [(old["submission_id"], "arbitration")]
        assert db.execute("SELECT COUNT(*) FROM crowd_ballots").fetchone()[0] == 1


@pytest.mark.parametrize("gif", [True, False])
def test_plugin_media_requires_assigned_preview_and_promotes_after_commit(client, test_settings, gif, monkeypatch):
    test_settings.crowd_all_submissions = True
    headers = {"Authorization": "Bearer " + register_bot_instance(client)["instance_token"]}
    asset = upload(client, gif, headers)
    item = create(client, [{"type": "text", "text": "图说日常"}, asset], headers)
    assert item["crowd_review"]
    path = "/api/v1/items/" + item["submission_id"]
    for n in range(3):
        with participant(client, f"192.0.2.{n + 3}") as voter:
            assignment = rich(voter)
            assert asset["media_id"] not in str(assignment) and "/admin/" not in str(assignment)
            assert assignment["parts"][1] == {"kind": "image", "slot": 0}
            with participant(client, "192.0.2.8") as other:
                other.get(BASE + "/me")
                assert media(other, assignment).status_code == 409
            assert media(voter, assignment, 1).status_code == 404
            ballot(voter, assignment["ticket"], status=422)
            preview = media(voter, assignment)
            assert preview.headers["content-type"] == ("image/gif" if gif else "image/webp")
            assert "no-store" in preview.headers["cache-control"]
            if n == 2:
                with monkeypatch.context() as patch:
                    def fail(*args, **kwargs):
                        raise HTTPException(503, "test rollback")
                    patch.setattr(admin, "_commit_approval", fail)
                    ballot(voter, assignment["ticket"], status=503)
                assert not list((client.app.state.storage.base_dir / "public").rglob("*.*"))
                assert media(voter, assignment).content == preview.content
            ballot(voter, assignment["ticket"])
            assert media(voter, assignment).status_code == 409
            if n < 2:
                assert client.get(path).status_code != 200
    posted = client.get(path).json()["blocks"][1]
    assert "/media/public/" in posted["url"] and "media_id" not in posted
    assert client.get(posted["url"]).content == preview.content


def test_chat_is_anonymized_and_held_for_rendering(client, test_settings):
    test_settings.crowd_all_submissions = True
    img = upload(client)
    nested = {"sender_alias": "保密昵称", "time_label": "原始时间", "content": [img]}
    message = {"sender_alias": "真实姓名", "content": [
        {"type": "text", "text": "群里今天真热闹"},
        {"type": "forward_quote", "title": "敏感群名", "messages": [nested]},
    ]}
    assert create(client, [{"type": "chat_record", "messages": [message]}])["crowd_review"]
    assert rich(client) is None
    for n in range(3):
        with participant(client, f"192.0.2.{n+1}") as voter:
            a = rich(voter)
            assert a["staff_final"] and "群友1" in str(a) and "群友2" in str(a)
            for forbidden in ("保密昵称", "敏感群名", "真实姓名", "原始时间", img["media_id"]):
                assert forbidden not in str(a)
            assert media(voter, a).status_code == 200
            ballot(voter, a["ticket"])
    with client.app.state.db.read() as db:
        assert db.execute("SELECT state FROM crowd_cases").fetchone()[0] == "arbitration"
        assert db.execute("SELECT status FROM items").fetchone()[0] == "pending"


def test_distributed_digits_in_chat_are_hidden(client, test_settings):
    test_settings.crowd_all_submissions = True
    messages = [{"sender_alias": "甲", "content": [{"type": "text", "text": t}]}
                for t in ("今天得了１１１分", "昨天是222分")]
    assert create(client, [{"type": "chat_record", "messages": messages}])["crowd_review"]
    with participant(client, "192.0.2.7") as voter:
        a = rich(voter)
        assert a["masked"] and a["staff_final"]
        assert [p["text"] for p in a["parts"] if p["kind"] == "text"] == ["今天得了＊＊＊分", "昨天是＊＊＊分"]


def test_masked_media_votes_always_require_staff(client, test_settings):
    test_settings.crowd_all_submissions = True
    img = upload(client)
    response = create(client, [{"type": "text", "text": "联系 test@example.org"}, img])
    assert response["crowd_review"]
    for n in range(3):
        with participant(client, f"192.0.2.{n+1}") as voter:
            a = rich(voter)
            assert a["masked"] and a["staff_final"] and "example" not in str(a)
            assert media(voter, a).status_code == 200
            ballot(voter, a["ticket"])
    with client.app.state.db.read() as db:
        assert db.execute("SELECT state FROM crowd_cases").fetchone()[0] == "arbitration"
        assert db.execute("SELECT status FROM items").fetchone()[0] == "pending"


def test_all_sources_sensitive_text_and_collector(client, test_settings):
    test_settings.crowd_all_submissions = True
    assert not create(client, [{"type": "text", "text": "我的联系方式 test@example.com"}])["crowd_review"]
    path = "/api/v1/internal/collector/ingest"
    raw = json.dumps({"source_msg_id": "secretid", "blocks": [{"type": "text", "text": "企鹅趣闻"}]}).encode()
    headers = collector_headers(test_settings.collector_hmac_secret, "POST", path, raw)
    res = client.post(path, content=raw, headers={"Content-Type": "application/json", **headers})
    assert res.status_code == 201
    with participant(client, "192.0.2.5") as voter:
        a = rich(voter)
        assert a["text"] == "企鹅趣闻" and "secretid" not in str(a)
    with client.app.state.db.read() as db:
        assert sorted(r[0] for r in db.execute("SELECT state FROM crowd_cases")) == ["arbitration", "voting"]
