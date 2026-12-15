import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import availability as av
import data


def _tables():
    sched = [dict(season="2026", week=str(w), home_team="JAX", away_team="PIT", home_score="20", away_score="10") for w in (11, 12, 13)]
    sched.append(dict(season="2026", week="14", home_team="JAX", away_team="PIT", home_score="", away_score=""))
    scr = []
    for w in (11, 12, 13):
        for pid in ("starter", "q", "back2"):
            scr.append(dict(player_id=pid, season="2026", week=str(w), team="JAX", scrimmage_yards="50", scrimmage_tds="0", receptions="1", opponent_team="PIT"))
    passing = [dict(player_id="benched", season="2026", week="11", team="JAX")]
    inj = [dict(gsis_id="out1", team="JAX", season="2026", week="14", report_status="Out", report_primary_injury="Shoulder"),
           dict(gsis_id="q", team="JAX", season="2026", week="14", report_status="Questionable", report_primary_injury="Ankle")]
    depth = [dict(team="JAX", season="2026", week="14", snapshot_at="t", pos_abb="QB", pos_rank="1", player_id="starter"),
             dict(team="JAX", season="2026", week="14", snapshot_at="t", pos_abb="RB", pos_rank="1", player_id="q"),
             dict(team="JAX", season="2026", week="14", snapshot_at="t", pos_abb="RB", pos_rank="4", player_id="back2"),
             dict(team="JAX", season="2026", week="14", snapshot_at="t", pos_abb="RB", pos_rank="2", player_id="newguy")]
    return {"schedule": sched, "player_scrimmage_week": scr, "player_passing_week": passing, "injury_report_official": inj, "depth_chart_pregame": depth}


@pytest.fixture(autouse=True)
def lake(monkeypatch):
    t = _tables()
    monkeypatch.setattr(data, "load", lambda name: t.get(name, []))


def test_benched_qb_off_the_depth_chart_is_excluded():
    v = av.check("benched", "JAX", 2026, 14, "QB")
    assert v["status"] == "NOT_ACTIVE" and not v["bet"]


def test_player_ruled_out_is_excluded():
    assert av.check("out1", "JAX", 2026, 14)["status"] == "OUT"


def test_back_at_depth_rank_four_is_not_a_main_market_player():
    v = av.check("back2", "JAX", 2026, 14, "RB")
    assert v["status"] == "NOT_ACTIVE" and v["role"]["rank"] == 4


def test_questionable_player_is_bettable_but_flagged():
    v = av.check("q", "JAX", 2026, 14, "RB")
    assert v["status"] == "QUESTIONABLE" and v["bet"] and "questionable" in v["reasons"][-1]


def test_new_acquisition_is_flagged_not_blocked():
    v = av.check("newguy", "JAX", 2026, 14, "RB")
    assert v["status"] == "NEW_TO_TEAM" and v["bet"]


def test_starter_ok_and_ticket_audit():
    assert av.check("starter", "JAX", 2026, 14, "QB")["status"] == "OK"
    a = av.audit_legs([dict(player_id="starter", team="JAX"), dict(player_id="out1", team="JAX")], 2026, 14)
    assert not a["ok"] and [x["status"] for x in a["legs"]] == ["OK", "OUT"]


def test_stale_stats_are_detected(monkeypatch):
    t = _tables()
    t["schedule"].append(dict(season="2026", week="14", home_team="A", away_team="B", home_score="3", away_score="0"))
    monkeypatch.setattr(data, "load", lambda name: t.get(name, []))
    f = av.data_freshness(2026)
    assert f["lag"] == 1 and not f["fresh"]
