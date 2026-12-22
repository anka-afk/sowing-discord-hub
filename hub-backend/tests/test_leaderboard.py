from datetime import datetime, timezone

import pytest

from app.routers import feed
from app.services import compute_wilson_score


class Wednesday(datetime):
    @classmethod
    def now(cls, tz=None):
        # 北京时间 2026-12-23 周三 00:30
        return datetime(2026, 12, 22, 16, 30, tzinfo=timezone.utc).astimezone(tz)


NOW = "2026-12-22T16:30:00Z"


@pytest.fixture
def board(client, monkeypatch):
    monkeypatch.setattr(feed, "datetime", Wednesday)
    with client.app.state.db.write() as conn:
        for name, banned in (("valid", 0), ("banned", 1)):
            conn.execute(
                """INSERT INTO bot_instances(instance_id, token_hash, created_at, last_seen_at, is_banned)
                   VALUES (?, ?, ?, ?, ?)""",
                (name, name, NOW, NOW, banned),
            )

    def seed(name, events, *, level=0, status="approved", epoch=1, instance="valid"):
        with client.app.state.db.write() as conn:
            seq = client.app.state.db.next_global_seq(conn)
            conn.execute(
                """INSERT INTO items(id, seq, status, payload_json, nsfw_level, review_epoch,
                                     created_at, updated_at, likes)
                   VALUES (?, ?, ?, '{}', ?, 1, ?, ?, 99)""",
                (name, seq, status, level, NOW, NOW),
            )
            for idx, event in enumerate(events):
                action, ts = (event, NOW) if isinstance(event, str) else event
                conn.execute(
                    """INSERT INTO feedback_events(id, item_id, instance_id, voter_hash, group_hash,
                                                   action, review_epoch, occurred_at, created_at)
                       VALUES (?, ?, ?, ?, 'group', ?, ?, ?, ?)""",
                    (f"{name}-{idx}", name, instance, idx, action, epoch, NOW, ts),
                )

    return seed


def test_calendar_windows_and_scores(client, board):
    board("early", [
        ("like", "2026-12-20T15:59:59Z"),  # Sunday
        ("like", "2026-12-20T16:00:00Z"),  # Monday 00:00
        ("like", "2026-12-22T15:59:59Z"),  # Tuesday
        ("like", "2026-12-22T16:00:00Z"),  # Wednesday 00:00
        ("like", "2026-12-22T16:30:01Z"),  # future
    ])
    board("popular", ["like", "like", "report"])
    board("mixed", ["like", "dislike"])
    board("tie", ["like"])

    day = client.get("/api/v1/leaderboard")
    assert day.headers["cache-control"] == "no-store"
    assert day.json()["starts_at"] == "2026-12-23T00:00:00+08:00"
    rows = day.json()["entries"]
    assert [row["item"]["id"] for row in rows] == ["popular", "tie", "early", "mixed"]
    assert rows[2]["likes"] == 1
    assert rows[2]["item"]["stats"]["likes"] == 99  # cumulative metrics stay separate
    assert rows[3]["score"] == compute_wilson_score(1, 1)

    week = client.get("/api/v1/leaderboard?period=week&limit=1").json()
    assert week["starts_at"] == "2026-12-21T00:00:00+08:00"
    assert len(week["entries"]) == 1
    assert week["entries"][0]["item"]["id"] == "early"
    assert week["entries"][0]["likes"] == 3


def test_only_current_public_votes_and_ratings(client, board):
    for state in ("pending", "pending_recheck", "rejected", "takedown"):
        board(state, ["like"], status=state)
    board("old_epoch", ["like"], epoch=0)
    board("banned", ["like"], instance="banned")
    board("no_likes", ["dislike", "report"])
    board("l1", ["like"], level=1)
    board("l2", ["like", "like"], level=2)

    def ids(query=""):
        rows = client.get("/api/v1/leaderboard" + query).json()["entries"]
        return [row["item"]["id"] for row in rows]

    assert ids() == ["l1"]
    assert ids("?max_nsfw=0") == []
    assert ids("?max_nsfw=2") == ["l2", "l1"]
    for invalid in ("period=month", "max_nsfw=3", "limit=51"):
        assert client.get("/api/v1/leaderboard?" + invalid).status_code == 422
