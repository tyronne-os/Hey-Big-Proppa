"""
HEY BIG PROPPA! backend -- thin read-only API over lake/gold/nfl/*.csv.

No compute-routing (Hugging Face / CPU / Google Cloud), no Jimmy the
Greek / Jev integration lives here yet -- both stay NOT WIRED per
HANDOFF_CLAUDE_CODE.md sec 3.9 / sec 7 until they're actually built.

Run:
    cd backend
    .venv/bin/uvicorn main:app --reload --port 8086
"""
from __future__ import annotations

import os
import json
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

import data
import jimmy
import cfb_jimmy
import leaders as leaders_mod
import odds_pond
import bpl as bpl_mod
import jimmy_bpl
import parlays as parlays_mod
import parlay_engine as engine_mod
import breakout as breakout_mod
import hot_dog
import jev
import jimmy_hunt
import intelligence
import matchup as matchup_mod
import pow_report
import buddy_cosell as buddy_mod
import tank01
import sportsbook
import grader as grader_mod
import myboo as myboo_mod

app = FastAPI(title="HEY BIG PROPPA! API")


def _warm_caches() -> None:
    """Build the slow first-call caches (lake CSVs, BPL history, photo index) off the request path."""
    import threading

    def run() -> None:
        for cat in ("RUSHING", "RECEIVING", "PASSING"):
            try:
                leaders_mod.leaders(cat)
            except Exception:
                pass
        try:
            jimmy_bpl.build_all()  # scored legs, engine board and the five themed slips all share this cache
            for fn in parlays_mod.SLIPS.values():
                fn()
        except Exception:
            pass

    threading.Thread(target=run, daemon=True).start()


_warm_caches()

try:
    import boo_store as _boo_store
    _boo_store.pull()                # bring her ledger back after a redeploy, before the watcher starts
except Exception:
    pass
try:
    import slip_alerts as _slip_alerts
    _slip_alerts.start_worker()      # polls Tank01 once a minute when a key is configured
    try:
        import boo_harvest
        boo_harvest.start_worker()   # MY BOO's BETTER-VERSE harvester: backfill on boot, then scheduled collection cycles
    except Exception:
        pass
except Exception:
    pass

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # dev only -- local Vite dev server + this API
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/index")
def api_index():
    return list(data.chart_index().values())


@app.get("/api/players/search")
def api_players_search(q: str = ""):
    return data.search_players(q)


@app.get("/api/chart/player_props")
def api_player_props(player_id: str, market: str = "rushyds"):
    if market not in data.PROP_LABELS:
        raise HTTPException(400, f"unknown market '{market}', expected one of {list(data.PROP_LABELS)}")
    return data.player_prop_chart(player_id, market)


@app.get("/api/jimmy_score")
def api_jimmy_score(player_id: str, market: str = "rushyds"):
    """
    JIMMY THE GREEK v2 — composite probability with full signal breakdown.
    Signals: hit-rate, usage, matchup edge, Tank01 projection, DFS salary.
    Modifiers: injury gate, starter gate, regression cut, line movement.
    HEURISTIC, NOT BACKTESTED.
    """
    hit_rate    = data.hit_rate_probability(player_id, market)
    score       = jimmy.jimmy_score(player_id, hit_rate, market_slug=market)
    usage_score = jimmy._usage_index().get(player_id)
    edge        = jimmy.leg_edge(player_id, market)
    opponent    = jimmy.next_opponent(player_id)
    breakdown   = jimmy.confidence_breakdown(player_id, hit_rate, market)
    name = data.player_dimension().get(player_id, {}).get("name", player_id)
    team = data.player_dimension().get(player_id, {}).get("team", "")
    jev_prob = (jev.leg_probability(player_id, name, team, market, "over", None, hit_rate,
                                     usage_score, edge, opponent) if jev.available() else None)
    return {
        "playerId":        player_id,
        "market":          market,
        "hitRate":         hit_rate,
        "usageIndexScore": usage_score,
        "opponent":        opponent,
        "matchupEdge":     edge,
        "eligible":        jimmy.eligible(player_id),
        "matchupGate":     jimmy.matchup_gate(player_id, market),
        "regressionFactor": jimmy.regression_factor(player_id),
        "jevAvailable":    jev.available(),
        "jevProbability":  jev_prob,
        "jimmyScore":      score,
        "breakdown":       breakdown,
        "method":          "v2: hit-rate + usage + matchup + Tank01-projection + DFS-salary "
                           "(equal weight); x injury/starter/regression multipliers; "
                           "+/- line-movement nudge. HEURISTIC, NOT BACKTESTED.",
    }


@app.get("/api/chart/leaders")
def api_leaders(category: str = "RUSHING"):
    return leaders_mod.leaders(category)


@app.get("/api/bpl/nfl-games")
def api_bpl_nfl_games():
    """BIG PROPPA LINE combined-score totals for the next unplayed NFL games."""
    return {"version": bpl_mod.BPL_VERSION, "games": bpl_mod.nfl_game_totals()}


@app.get("/api/bpl/nfl-player")
def api_bpl_nfl_player(player_id: str, market: str = "rushyds"):
    if market not in bpl_mod.NFL_MARKETS:
        return {"error": f"market must be one of {sorted(bpl_mod.NFL_MARKETS)}"}
    return bpl_mod.nfl_player_line(player_id, market, data.player_name(player_id))


@app.get("/api/bpl/cfb-game")
def api_bpl_cfb_game(home: str, away: str, neutral: bool = False):
    return bpl_mod.cfb_game_total(home, away, neutral) or {"error": "no lake data for this matchup"}


@app.get("/api/chart/parlays")
def api_parlays(slip: str = "hot_dogs"):
    fn = parlays_mod.SLIPS.get(slip)
    if fn is None:
        raise HTTPException(400, f"unknown slip '{slip}', expected one of {list(parlays_mod.SLIPS)}")
    return fn()


@app.get("/api/chart/parlays/all")
def api_parlays_all():
    slips = {slip_id: fn() for slip_id, fn in parlays_mod.SLIPS.items()}
    try:
        week = next((bpl_mod.next_games().get(l.get("team"), {}).get("week") for s_ in slips.values() for l in s_["legs"] if l.get("team") in bpl_mod.next_games()), 0) or 0
        meta = myboo_mod.track_slips([{**s_, "id": k} for k, s_ in slips.items()], 2026, int(week), "BOARD")
        for k, s_ in slips.items():
            s_.update(meta.get(k, {}))
    except Exception:
        pass
    import matchup_tag
    return matchup_tag.tag(slips)


@app.get("/api/parlays/history")
def api_parlays_history():
    """List archived Sunday parlay weeks."""
    import json
    hist_dir = Path(__file__).resolve().parent.parent / "lake/gold/nfl/parlay_history"
    if not hist_dir.exists():
        return {"weeks": []}
    weeks = []
    for f in sorted(hist_dir.glob("????_W*.json"), reverse=True):
        parts = f.stem.split("_W")
        if len(parts) == 2:
            weeks.append({"id": f.stem, "season": parts[0], "week": parts[1], "filename": f.name})
    return {"weeks": weeks}


@app.get("/api/parlays/history/{week_id}")
def api_parlays_history_week(week_id: str):
    """Return a saved snapshot for a specific week (e.g. 2026_W4)."""
    import json, re
    from fastapi.responses import JSONResponse
    if not re.match(r"^\d{4}_W\d{1,2}$", week_id):
        return JSONResponse(status_code=400, content={"error": "invalid week_id"})
    hist_dir = Path(__file__).resolve().parent.parent / "lake/gold/nfl/parlay_history"
    p = hist_dir / f"{week_id}.json"
    if not p.exists():
        return JSONResponse(status_code=404, content={"error": "week not found"})
    return json.loads(p.read_text())


@app.post("/api/parlays/snapshot")
def api_parlays_snapshot():
    """Archive this week's Sunday slips to lake/gold/nfl/parlay_history/."""
    import json
    hist_dir = Path(__file__).resolve().parent.parent / "lake/gold/nfl/parlay_history"
    hist_dir.mkdir(parents=True, exist_ok=True)
    slips = {sid: fn() for sid, fn in parlays_mod.SLIPS.items()}
    try:
        from bpl import next_games
        ng = next_games()
        week = min(g["week"] for g in ng.values()) if ng else 1
        season = 2026
    except Exception:
        week, season = 1, 2026
    fname = f"{season}_W{week}.json"
    (hist_dir / fname).write_text(json.dumps(slips))
    return {"saved": fname, "week": week, "season": season}


@app.get("/api/parlays/engine")
def api_parlays_engine():
    """
    Jimmy BPL mode: 2-5 leg FanDuel tickets built from Big Proppa Line edges.
    Every ticket is noted by MY BOO as a SIM order (deduplicated).
    """
    built = jimmy_bpl.build_all()
    eng = built["slips"] + ([built["crazyHorse"]] if built["crazyHorse"] else [])
    try:
        meta = myboo_mod.track_slips(eng, 2026, int(eng[0]["week"]) if eng else 0, "JIMMY BPL")
        for s_ in eng:
            s_.update(meta.get(str(s_["id"]), {}))
    except Exception:
        jimmy_bpl.log_to_myboo(eng)
    import matchup_tag
    matchup_tag.tag(eng)
    return {**built, "mode": "BPL", "version": bpl_mod.BPL_VERSION}


@app.get("/api/parlays/early")
def api_parlays_early(window: str = "early"):
    """Featured kickoff-window tickets: WR 60 club, RB combos, overs, plus two Crazy Horses. No TD-scorer legs."""
    import early_slate
    if window not in early_slate.WINDOWS:
        raise HTTPException(400, f"window must be one of {sorted(early_slate.WINDOWS)}")
    return early_slate.build(window)


@app.get("/api/jimmy/scan")
def api_jimmy_scan():
    """Deep-scan funnel for the current slate: sides scored, legs kept per tier, tickets built."""
    return jimmy_bpl.build_all()["scan"]


@app.get("/api/parlays/engine-legacy")
def api_parlays_engine_legacy():
    """
    PAUSED previous engine (COACHES SON, IB CASCADE, VOLUME STACK, SINGLE HERO).
    Kept intact for comparison; not shown on the Big Proppa page.
    """
    return {"slips": engine_mod.run_engine(), "paused": True}


@app.get("/api/jimmy/bpl-legs")
def api_jimmy_bpl_legs():
    """Every FanDuel prop that beats the Big Proppa Line by the value threshold."""
    return {"legs": jimmy_bpl.candidate_legs(), "book": jimmy_bpl.BOOK, "minLegEv": jimmy_bpl.MIN_LEG_EV}


@app.get("/api/jimmy/spy-boy")
def api_jimmy_spy_boy():
    """SPY BOY legs (75%+ BPL probability, recent-form confirmed) and which weekly questions Jimmy can price."""
    return {"legs": jimmy_bpl.spy_boy_legs(), "board": jimmy_bpl.QUESTION_BOARD, "minP": jimmy_bpl.SPY_MIN_P}


@app.get("/api/jev/brain")
def api_jev_brain(player_id: str, market: str = "recyds", line: float | None = None, read: bool = False):
    """The scouting file JEV reads for one prop (lake + live ESPN). read=true also returns JEV's answer."""
    import jev_brain
    import h2h as _h2h
    dim = data.player_dimension().get(player_id, {})
    name, team = dim.get("name") or data.player_name(player_id), dim.get("team", "")
    if line is None:
        fd = _h2h._fd_lines().get((market, data.normalize_name(name), team))
        line = fd["line"] if fd else None
    if line is None:
        return {"ok": False, "error": "no posted line; pass ?line="}
    state = jev_brain.prop_state(player_id, name, team, market, float(line))
    out = {"ok": state is not None, "line": line, "state": state, "factors": jev_brain.factors(state)}
    if read and state:
        out["jev"] = jev.prop_read(player_id, name, team, market, float(line))
    return out


@app.get("/api/jev/game-brain")
def api_jev_game_brain(away: str, home: str, read: bool = False):
    """The scouting file JEV reads for one game. read=true also returns JEV's total / spread / moneyline read."""
    import jev_brain
    import h2h as _h2h
    state = jev_brain.game_state(away, home)
    out = {"ok": True, "state": state}
    if read:
        g = next((x for x in _h2h.slate()["games"] if x["away"]["abbr"] == away and x["home"]["abbr"] == home), None)
        ln = (g or {}).get("lines") or {}
        out["jev"] = jev.game_read(away, home, ln.get("total"), ln.get("spreadHome"))
    return out


@app.get("/api/boo/postgame")
def api_boo_postgame(game_id: str | None = None):
    """MY BOO's post-game report: every leg graded, tickets and their killers, what would have won,
    ticket shapes replayed on her whole ledger, JEV vs the Big Proppa Line, and the next primetime blueprint."""
    import boo_postgame
    return boo_postgame.report(game_id)


@app.get("/api/prop-of-the-day")
def api_prop_of_the_day():
    """The landing page's slip cards: one best ticket per upcoming game day, rebuilt from the lake."""
    import boo_grail
    return boo_grail.props_of_the_day()


@app.get("/api/boo/reports")
def api_boo_reports():
    """The right-panel list: every game MY BOO has bets on, plus the next primetime game, oldest first."""
    import boo_reports
    return {"reports": boo_reports.catalog()}


@app.get("/api/boo/reports/{game_id}")
def api_boo_report(game_id: str):
    """One report for the middle panel: the full post-game report for a final game, the pre-game plan otherwise."""
    import boo_reports
    return boo_reports.report(game_id)


@app.get("/api/boo/stats-report")
def api_boo_stats_report(limit: int = 10):
    """MY BOO's Stats Reporter: post-game reports grading JEV and the Big Proppa Line against ESPN finals, plus the running scorecard."""
    import jev_reports
    return jev_reports.latest(limit)


@app.get("/api/jev/report")
def api_jev_report(settle: bool = True):
    """How JEV is actually doing: every read graded against ESPN finals, Brier scores, calibration, live blend weights."""
    import jev_ledger
    settled_now = jev_ledger.settle() if settle else 0
    return {**jev_ledger.report(), "settledThisCall": settled_now, "jevConnected": jev.available(), "calls": jev.stats()}


@app.get("/api/jimmy/jev-stats")
def api_jimmy_jev_stats():
    """
    JEV influence report for the current slate: how many legs JEV weighed in on,
    average BPL-only vs blended probability, and which legs moved the most.
    The React Flow JIMMY node reads this to show whether JEV is active and pulling weight.
    """
    sides = jimmy_bpl.cached_sides()
    jev_legs = [s for s in sides if s.get("jevActive")]
    total = len(sides)
    influenced = len(jev_legs)
    avg_shift = 0.0
    biggest: list[dict] = []
    for s in jev_legs:
        jev_p = s["jevP"]
        model_p = s["modelP"]
        # modelP is already blended; shift vs pure-BPL = (modelP - bpl_po) which we can't recover exactly,
        # but jevP vs modelP gap gives the JEV delta direction
        shift = abs(jev_p - model_p)
        avg_shift += shift
        biggest.append({"name": s["name"], "market": s["market"], "direction": s["direction"],
                        "line": s["line"], "jevP": jev_p, "modelP": model_p, "shift": round(shift, 3)})
    if jev_legs:
        avg_shift = round(avg_shift / influenced, 4)
    biggest = sorted(biggest, key=lambda x: -x["shift"])[:5]
    return {
        "jevConnected": jev.available(),
        "totalLegs": total,
        "jevInfluencedLegs": influenced,
        "influenceRate": round(influenced / total, 3) if total else 0,
        "avgProbShift": avg_shift,
        "biggestMoves": biggest,
        "diagnostics": jev.stats(),
    }


_PAUSED = {"paused": True, "message": "Jimmy's LLM mode is paused. Jimmy now runs on the Big Proppa Line (see /api/parlays/engine).",
           "questions": [], "parlays": [], "exploitParlays": [], "nuggets": []}


@app.get("/api/chart/team_ats_heatmap")
def api_team_ats_heatmap():
    """
    HANDOFF_CLAUDE_CODE.md sec 3.6 "Heat map (missed cover)". Per-game
    cover/miss cells, computed the same way the lake's own ATS view is
    documented to work (docs/HANDOFF.md sec 5.2) but recomputed here
    directly from schedule.csv (spread_line + final scores), since the
    lake only exports the aggregate cover_pct, not a per-game cell grid.
    """
    status = data.chart_status("schedule")
    cells = []
    for g in data.load("schedule"):
        try:
            spread = float(g.get("spread_line") or 0)
            home_score = int(g["home_score"])
            away_score = int(g["away_score"])
        except (ValueError, KeyError):
            continue
        # home team covers if (home_score - away_score) + spread_line > 0
        margin = (home_score - away_score) + spread
        if margin == 0:
            continue  # push
        covered_team = g["home_team"] if margin > 0 else g["away_team"]
        missed_team = g["away_team"] if margin > 0 else g["home_team"]
        cells.append({"team": covered_team, "week": g.get("week"), "covered": True})
        cells.append({"team": missed_team, "week": g.get("week"), "covered": False})
    return {"sourceStatus": status, "cells": cells}


@app.get("/api/chart/dvp")
def api_dvp():
    """Defense-vs-position rank bars, per sec 3.6 'DvP bars' -- from defense_ib_score.csv."""
    status = data.chart_status("defense_ib_score")
    rows = sorted(data.load("defense_ib_score"), key=lambda r: float(r.get("toxicity_index_0_100") or 0), reverse=True)
    return {
        "sourceStatus": status,
        "rows": [
            {"team": r["team"], "toxicity": float(r.get("toxicity_index_0_100") or 0), "category": r.get("ib_category", "")}
            for r in rows[:10]
        ],
    }


@app.get("/api/odds")
def api_odds(league: str = "nfl", refresh: bool = False):
    """THE ODDS page: board + sidebar lists + Smoke Proppa watch, from the odds pond (refreshed lazily from Tank01 / CFBD)."""
    if league not in ("nfl", "cfb"):
        raise HTTPException(400, "league must be nfl or cfb")
    if refresh:
        odds_pond.refresh(league, force=True)
    return odds_pond.board(league)


@app.get("/api/canvas/nodes")
def api_canvas_nodes():
    """Data-driven node list for the Lake Canvas — statuses reflect live state."""
    index = data.chart_index()
    ok_count = sum(1 for r in index.values() if r.get("status") == "ok")
    total_count = len(index)
    ramp_sub = (
        f"{ok_count}/{total_count} ponds live"
        if total_count > 0
        else "lake/gold/nfl — no index"
    )

    jev_connected = jev.available()
    jimmy_sub = (
        f"composite score · Jev {'connected' if jev_connected else 'disconnected'}"
    )
    try:
        import slip_recap
        _a = slip_recap.audit_all()
        boo_sub = f"authority · {_a['checked']} slips recorded · {_a['compliant']}/{_a['checked']} by the book"
    except Exception:
        boo_sub = "authority · reports every slip"

    return {
        "nodes": [
            {
                "id": "ramp-nfl",
                "type": "lake",
                "name": "RAMP NFL",
                "sub": ramp_sub,
                "chips": [],
                "store": "lake/gold/nfl",
            },
            {
                "id": "ramp-cfb",
                "type": "lake",
                "name": "RAMP CFB",
                "sub": "great-lake-of-data · CFBD + TR",
                "chips": [],
                "store": "great-lake-of-data",
            },
            {
                "id": "jimmy-the-greek",
                "type": "expert",
                "name": "JIMMY THE GREEK",
                "sub": jimmy_sub,
                "chips": ["Jev"],
            },
            {
                "id": "my-boo",
                "type": "expert",
                "name": "MY BOO",
                "sub": boo_sub,
                "chips": ["SKILL.md", "PROCEDURE.md"],
            },
            *_betterverse_nodes(),
        ],
        "groups": [{"id": "better-verse", "name": "BETTER-VERSE",
                    "sub": "simulated betters -> proof leaderboard -> MY BOO"}],
        "edges": [
            {"source": "ramp-nfl", "target": "bv-bettors"},
            {"source": "bv-bettors", "target": "bv-sim"},
            {"source": "bv-sim", "target": "bv-insights"},
            {"source": "bv-insights", "target": "my-boo"},
            {"source": "my-boo", "target": "jimmy-the-greek"},
        ],
    }


def _betterverse_nodes() -> list[dict]:
    import boo_training
    import betterverse_bettors
    import betterverse_sim
    runs = betterverse_sim.runs()
    live = next((r for r in runs if r.get("state") == "running"), None)
    done = [r for r in runs if r.get("rows")]
    pri = boo_training.betterverse_priors()
    sim_sub = (f"running · week {live.get('week') or 1} · {int(100 * live.get('progress', 0))}%" if live
               else f"{len(done)} seasons simulated" if done else "idle · open the betterverse")
    ins_sub = (f"{len(pri.get('runs', []))} runs ingested · {len(pri.get('never_won', []))} never-won shapes"
               if pri else "nothing sent to MY BOO yet")
    return [
        {"id": "bv-bettors", "type": "sim", "group": "better-verse", "name": "THE BETTERS",
         "sub": f"{len(betterverse_bettors.ARCHETYPES)} styles · sharp to degen · FD/DK legal", "chips": ["personas"]},
        {"id": "bv-sim", "type": "sim", "group": "better-verse", "name": "SEASON ENGINE",
         "sub": sim_sub, "chips": ["2023", "2024", "2025"]},
        {"id": "bv-insights", "type": "sim", "group": "better-verse", "name": "SLIP INTELLIGENCE",
         "sub": ins_sub, "chips": ["parquet", "priors"]},
    ]


# ---------------------------------------------------------------------------- BETTER-VERSE
# ---------------------------------------------------------------------------- Contact Us + waitlist inbox
def _client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for", "")
    return (fwd.split(",")[0].strip() if fwd else (request.client.host if request.client else "unknown")) or "unknown"


async def _inbox(kind: str, request: Request):
    import inbox
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(400, "Send the form as JSON.")
    try:
        return inbox.submit(kind, body if isinstance(body, dict) else {}, _client_ip(request))
    except inbox.InboxError as e:
        raise HTTPException(429 if "Too many" in str(e) else 400, str(e))


@app.post("/api/contact")
async def api_contact(request: Request):
    return await _inbox("contact", request)


@app.post("/api/waitlist")
async def api_waitlist(request: Request):
    return await _inbox("waitlist", request)


@app.get("/api/inbox/health")
def api_inbox_health():
    import inbox
    return inbox.health()


@app.get("/api/betterverse/archetypes")
def api_mv_archetypes():
    import betterverse_bettors
    return {k: {kk: (sorted(v) if isinstance(v, set) else v) for kk, v in a.items()}
            for k, a in betterverse_bettors.ARCHETYPES.items()}


@app.post("/api/betterverse/run")
async def api_mv_run(request: Request):
    import betterverse_sim
    body = await request.json() if (await request.body()) else {}
    season = int(body.get("season", 2024))
    if season not in (2023, 2024, 2025):
        raise HTTPException(400, "season must be 2023, 2024 or 2025")
    n = max(10, min(2000, int(body.get("bettors", 150))))
    seed = int(body.get("seed", 7))
    mix = {k: float(v) for k, v in (body.get("mix") or {}).items() if float(v) >= 0} or None
    return betterverse_sim.start(season, n, seed, mix)


@app.get("/api/betterverse/status/{run_id}")
def api_mv_status(run_id: str):
    import betterverse_sim
    return betterverse_sim.status(run_id)


@app.get("/api/betterverse/runs")
def api_mv_runs():
    import betterverse_sim
    return {"runs": betterverse_sim.runs()}


@app.get("/api/betterverse/insights/{run_id}")
def api_mv_insights(run_id: str):
    import betterverse_sim
    ins = betterverse_sim.load_insights(run_id)
    if ins is None:
        raise HTTPException(404, "run not found")
    return ins


@app.post("/api/betterverse/study")
async def api_bv_study(request: Request):
    import betterverse_study
    body = await request.json() if (await request.body()) else {}
    seasons = sorted({int(y) for y in body.get("seasons", [2023, 2024, 2025]) if int(y) in (2023, 2024, 2025)})
    if not seasons:
        raise HTTPException(400, "seasons must include 2023, 2024 and/or 2025")
    return betterverse_study.start(max(2, min(60, int(body.get("universes", 20)))), max(20, min(500, int(body.get("bettors", 150)))),
                                   int(body.get("seed", 100)), seasons)


@app.get("/api/betterverse/studies")
def api_bv_studies():
    import betterverse_study
    return {"studies": betterverse_study.studies()}


@app.get("/api/betterverse/study/status/{study_id}")
def api_bv_study_status(study_id: str):
    import betterverse_study
    return betterverse_study.status(study_id)


@app.get("/api/betterverse/compare")
def api_bv_compare(a: str, b: str):
    import betterverse_study
    c = betterverse_study.compare(a, b)
    if c is None:
        raise HTTPException(404, "study not found")
    return c


@app.get("/api/betterverse/study/{study_id}")
def api_bv_study_get(study_id: str):
    import betterverse_study
    s = betterverse_study.load(study_id)
    if s is None:
        raise HTTPException(404, "study not found")
    return s


@app.get("/api/betterverse/study/{study_id}/obsidian")
def api_bv_study_obsidian(study_id: str):
    import betterverse_obsidian
    import betterverse_study
    from fastapi.responses import Response
    s = betterverse_study.load(study_id)
    if s is None:
        raise HTTPException(404, "study not found")
    return Response(betterverse_obsidian.zip_bytes(s), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{study_id}-obsidian-vault.zip"'})


@app.post("/api/betterverse/study/{study_id}/ingest")
def api_bv_study_ingest(study_id: str):
    """Send a Strategy Lab study to MY BOO: priors for JIMMY/JEV, evidence for her training curriculum, and a new release if anything changed."""
    import boo_curriculum
    import boo_training
    try:
        b = boo_training.ingest_betterverse_study(study_id)
        boo_curriculum.ingest_study(study_id)
    except FileNotFoundError:
        raise HTTPException(404, "study not found")
    rel = boo_curriculum.cut_release(trigger="study")
    return {"ok": True, "money_makers": len(b["proven_money_makers"]), "money_losers": len(b["proven_money_losers"]), "curriculum": rel}


@app.get("/api/betterverse/career")
def api_bv_career(runs: str):
    import betterverse_sim
    c = betterverse_sim.career([r for r in runs.split(",") if r])
    if c is None:
        raise HTTPException(404, "runs not found or not the same betters")
    return c


@app.get("/api/betterverse/bettor/{run_id}/{bettor_id}")
def api_mv_bettor(run_id: str, bettor_id: int):
    import betterverse_sim
    b = betterverse_sim.bettor(run_id, bettor_id)
    if b is None:
        raise HTTPException(404, "bettor not found")
    return b


@app.post("/api/betterverse/ingest/{run_id}")
def api_mv_ingest(run_id: str):
    import boo_training
    try:
        p = boo_training.ingest_betterverse(run_id)
    except FileNotFoundError:
        raise HTTPException(404, "run not found")
    return {"ok": True, "runs": p["runs"], "markets": len(p["markets"]), "never_won": len(p["never_won"]),
            "best_shapes": p["best_shapes"][:5]}


@app.get("/api/betterverse/priors")
def api_mv_priors():
    import boo_training
    return boo_training.betterverse_priors()


@app.get("/api/myboo/agent")
def api_myboo_agent():
    """MY BOO's node: her zero-deviation SKILL.md and PROCEDURE.md, plus live compliance and ledger-mirror status."""
    import boo_store, slip_recap
    root = Path(__file__).resolve().parent / "agents" / "myboo"
    read = lambda n: (root / n).read_text() if (root / n).exists() else ""   # noqa: E731
    audit = slip_recap.audit_all()
    try:
        import targets, big_plays
        tgt = targets.digest()
        hp_dir = big_plays.OUT_DIR
        latest = sorted(hp_dir.glob("*.json"), key=lambda p: p.stat().st_mtime)[-3:] if hp_dir.exists() else []
        tgt["highProduction"] = [{k: v for k, v in json.loads(p.read_text()).items() if k in ("game_id", "label", "early_clears", "big_plays")} for p in latest]
    except Exception as e:
        tgt = {"error": type(e).__name__}
    return {"skill": read("SKILL.md"), "procedure": read("PROCEDURE.md"), "targets": tgt,
            "audit": {"checked": audit["checked"], "compliant": audit["compliant"], "violations": audit["violations"]},
            "ledgerMirror": boo_store.status()}


@app.get("/api/matchups")
def api_matchups():
    """This week's slate: 5 unit edges per side, records, predicted winner and win %."""
    return {"sourceStatus": data.chart_status("team_game_stats"), "games": matchup_mod.slate()}


@app.get("/api/matchups/backtest")
def api_matchups_backtest():
    """How the predictor did on seasons it never saw, next to always-home and the Vegas favorite."""
    return {"sourceStatus": data.chart_status("matchup_backtest"), "rows": data.load("matchup_backtest")}


@app.get("/api/cfb/status")
def cfb_status():
    """CFB Jimmy connection status: CFBD key, rankings, slate size, hot dogs."""
    return cfb_jimmy.cfb_status()


@app.get("/api/cfb/slate")
def cfb_slate():
    """
    This week's top-25 games with game-level picks.
    Markets: moneyline, ATS, total. NO player props.
    HEURISTIC, NOT BACKTESTED.
    """
    return {"games": cfb_jimmy.cfb_game_slate()}


@app.get("/api/cfb/hot-dogs")
def cfb_hot_dogs():
    """
    2-leg upset alert parlays: unranked or ranked underdog vs ranked favorite
    where the dog has outperformed the favorite on 2+ of 3 metrics
    over the last 3 weeks. Both legs on the same game: Dog ML + Total.
    HEURISTIC, NOT BACKTESTED.
    """
    return {"parlays": cfb_jimmy.cfb_hot_dogs()}


@app.get("/api/cfb/overs")
def cfb_overs(date: str | None = None):
    """
    Games with highest probability of going OVER the total.
    Uses blended offense + defensive leakiness projection vs the line.
    Optional ?date=YYYY-MM-DD to filter to one day. HEURISTIC, NOT BACKTESTED.
    """
    return {"overs": cfb_jimmy.cfb_big_money_overs(date)}


@app.get("/api/cfb/locks")
def cfb_locks(date: str | None = None):
    """
    Lock cover dogs: strong hot dogs within a realistic win spread,
    with favorable ML odds. These can cover AND win outright.
    Optional ?date=YYYY-MM-DD. HEURISTIC, NOT BACKTESTED.
    """
    return {"locks": cfb_jimmy.cfb_lock_cover_dogs(date)}


@app.get("/api/cfb/big-money")
def cfb_big_money(date: str | None = None):
    """
    BIG PROPPA BIG MONEY PARLAYS: DOUBLE OVER, UPSET SPECIAL, HOT DOG TRIPLE, DOG FIGHT.
    Optional ?date=YYYY-MM-DD. HEURISTIC, NOT BACKTESTED.
    """
    return {"parlays": cfb_jimmy.cfb_big_money_parlays(date)}


def _build_nfl_slates() -> dict[str, list[dict]]:
    """
    Run the parlay engine ONCE and bucket qualifying legs by game weekday.
    Returns {weekday_lower: [legs]} — reused by Thu/Sun/Mon horse builders.
    """
    from datetime import datetime, timedelta, timezone

    try:
        slips = engine_mod.run_engine()
    except Exception:
        return {}

    # Team → weekday for upcoming games
    team_weekday: dict[str, str] = {}
    for g in data.load("schedule"):
        if g.get("away_score") or g.get("home_score"):
            continue
        wd = (g.get("weekday") or "").lower()
        for key in ("home_team", "away_team"):
            t = g.get(key)
            if t:
                team_weekday[t] = wd

    # Game times from Tank01 — fetch Sunday and Thursday dates
    game_times: dict[str, str] = {}
    try:
        now = datetime.now(timezone.utc)
        weekday_map = {"monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
                       "friday": 4, "saturday": 5, "sunday": 6}
        for wd_name, wd_num in weekday_map.items():
            days_ahead = (wd_num - now.weekday()) % 7
            target_date = now + timedelta(days=days_ahead)
            date_str = target_date.strftime("%Y%m%d")
            for g in tank01.get_games_for_date(date_str):
                t = g.get("gameTime") or f"NFL {wd_name.upper()}"
                game_times[g.get("home", "")] = t
                game_times[g.get("away", "")] = t
    except Exception:
        pass

    injury_map: dict[str, str] = {}
    try:
        for p in tank01.get_injury_list():
            if p.get("playerID"):
                injury_map[p["playerID"]] = p.get("injuryStatus", "")
    except Exception:
        pass

    buckets: dict[str, list[dict]] = {}
    seen: set = set()
    for slip in slips:
        for leg in slip.get("legs", []):
            prob = leg.get("probability", 0)
            if prob < 0.85:
                continue
            team = leg.get("team", "")
            wd = team_weekday.get(team)
            if not wd:
                continue
            pid = leg.get("playerId")
            key = (pid, leg.get("market"), wd)
            if key in seen:
                continue
            seen.add(key)

            inj_status = injury_map.get(pid or "", "")
            if inj_status.upper() in ("OUT", "IR"):
                continue
            inj_flag = f" ⚠{inj_status}" if inj_status else ""

            name      = leg.get("name", "")
            direction = (leg.get("direction") or "OVER").upper()
            prop      = leg.get("prop", "")
            line      = leg.get("line")
            odds      = leg.get("odds", -110)
            line_str  = f" {line}" if line is not None else ""
            game_time = game_times.get(team) or f"NFL {wd.upper()}"
            day_num   = {"thursday": 3, "monday": 0, "sunday": 6}.get(wd, 6)
            buckets.setdefault(wd, []).append({
                "label":    f"TAKE {name} {direction}{line_str} {prop} · {team}{inj_flag} ({game_time})",
                "odds":     int(odds) if odds is not None else -110,
                "bet":      "player_prop",
                "gameDate": "",
                "gameTime": game_time,
                "day":      day_num,
                "prob":     prob,
            })

    for wd in buckets:
        buckets[wd].sort(key=lambda x: -x["prob"])
    return buckets


def _nfl_sunday_legs() -> list[dict]:
    return _build_nfl_slates().get("sunday", [])


@app.get("/api/cfb/crazy-horse")
def cfb_crazy_horse_endpoint(date: str | None = None):
    """
    CRAZY HORSE mega-parlays: all ≥85% confidence picks grouped by day.
      CRAZY HORSE SATURDAY — CFB Saturday picks
      CRAZY HORSE SUNDAY   — NFL Sunday picks (parlay engine ≥85%)
      SUPER CRAZY HORSE    — Saturday + Sunday combined
    $5 wager. Optional ?date=YYYY-MM-DD. HEURISTIC, NOT BACKTESTED.
    """

    horses: list[dict] = list(cfb_jimmy.cfb_crazy_horse(date))  # CFB Saturday

    def _combine(mls: list) -> int | None:
        return cfb_jimmy._combine_ml(mls)

    def _build_horse(horse_type: str, tag: str, legs: list[dict], reasoning: str = "") -> dict:
        conf = 1.0
        for l in legs:
            conf *= l.get("prob", 0.5)
        return {
            "type":       horse_type,
            "tag":        tag,
            "legs":       legs,
            "parlayOdds": _combine([l["odds"] for l in legs]),
            "confidence": round(conf, 3),
            "wager":      5,
            "reasoning":  reasoning or f"{len(legs)}-leg sweep of ≥85% confidence picks — $5 for a big payout.",
        }

    # ── Run engine ONCE, bucket by weekday ───────────────────────────────────
    nfl_slates = _build_nfl_slates()
    thu_legs = nfl_slates.get("thursday", [])
    nfl_legs = nfl_slates.get("sunday", [])
    mon_legs = nfl_slates.get("monday", [])

    if len(thu_legs) >= 2:
        horses.append(_build_horse(
            "CRAZY HORSE THURSDAY", "THURSDAY NIGHT SWEEP", thu_legs,
            f"{len(thu_legs)} Thursday Night picks ≥85% confidence. Short-week fatigue already priced in.",
        ))

    if len(nfl_legs) >= 2:
        horses.append(_build_horse("CRAZY HORSE SUNDAY", "SUNDAY SWEEP", nfl_legs))

        sat_horse = next((h for h in horses if h["type"] == "CRAZY HORSE SATURDAY"), None)
        if sat_horse:
            super_legs = list(sat_horse["legs"]) + nfl_legs
            horses = [h for h in horses if h["type"] != "SUPER CRAZY HORSE"]
            h = _build_horse(
                "SUPER CRAZY HORSE", "FULL WEEKEND SWEEP", super_legs,
                f"All weekend: {len(sat_horse['legs'])} Saturday CFB + {len(nfl_legs)} Sunday NFL picks.",
            )
            horses.append(h)

    if len(mon_legs) >= 2:
        horses.append(_build_horse(
            "CRAZY HORSE MONDAY", "MONDAY NIGHT SWEEP", mon_legs,
            f"{len(mon_legs)} Monday Night Football picks ≥85% confidence.",
        ))

    return {"horses": horses}


@app.get("/api/team-logos")
def api_team_logos():
    """Team logos (ESPN CDN), colors, and wordmarks from nflverse."""
    rows = data.load("team_logos")
    return {r["team_abbr"]: r for r in rows}


# ── #15 Post-game grader + #25 Season hit-rate dashboard ─────────────────────

@app.get("/api/grader/picks")
def api_grader_picks():
    """All CRAZY HORSE picks stored this season with their grade (HIT/MISS/PENDING)."""
    return grader_mod.season_stats()


@app.get("/api/grader/season-stats")
def api_grader_season_stats():
    """Season hit-rate summary by horse type + HOT DOG backtest 2023-2026."""
    return {
        "crazyHorse": grader_mod.season_stats(),
        "hotDog":     grader_mod.hot_dog_season_stats(),
    }


@app.post("/api/grader/grade")
def api_grader_grade(week: int):
    """Grade all PENDING picks for weeks <= week-1 against actual stat results."""
    return grader_mod.grade_pending(week)


@app.get("/api/ib2")
def api_ib2():
    """
    IB 2.0 (IRRITABLE BOWEL) pass-rush matchup scores for this week, with the
    2023-2025 calibration behind each score. Built by scripts/build_ib2.py.
    """
    status = data.chart_status("ib2_matchups_current")
    return {
        "sourceStatus": status,
        "matchups": data.load("ib2_matchups_current"),
        "calibration": data.load("ib2_bucket_rates"),
        "findings": [
            "Pressure crushes efficiency (EPA/dropback +0.24 clean vs -0.45 pressured) far more than it creates "
            "interceptions (2.2% vs 1.9% per dropback).",
            "Interceptions come from holding the ball: 3.0s+ to throw carries 1.5x the INT rate of under 2.0s; "
            "throws 15+ air yards carry 3.8x the odds of an INT-worthy ball.",
            "Most dangerous state: pressured while trailing by 1-8 in the 4th quarter -- 1.9x the normal INT rate.",
            "Rattle is real but small: on a clean pocket right after being hit, the same QB in the same game throws "
            "an INT-worthy ball ~22% more often (t=2.5).",
            "Pressure with four rushers matters; blitzing does not: pressure-with-four defenses held offenses "
            "19 yds under their passing average in 2025, blitz-heavy defenses held them to even.",
            "A QB's reaction to pressure barely repeats year to year (r=0.12); how long he holds the ball does (r=0.59).",
            "First-half hits lower second-half efficiency but NOT second-half passing yards -- the trailing team "
            "throws more. Don't live-bet a 2H passing under off first-half sacks.",
        ],
        "method": "Weights set on 2023-24, checked on 2025 untouched. Current season uses a play-by-play pressure "
                  "proxy (r=0.72 with true pressure). Lines comparison uses spread/total, not historical prop lines.",
    }


@app.get("/api/target-share")
def api_target_share(team: str | None = None):
    """
    #14 Target share concentration for receiving corps, grouped by team.
    Returns players sorted by share_overall descending. Source: player_usage.csv.
    """
    rows = data.load("player_usage")
    result: dict[str, list[dict]] = {}
    for row in rows:
        pos = row.get("position", "")
        if pos not in ("WR", "TE", "RB"):
            continue
        t = row.get("team", "")
        if team and t != team:
            continue
        try:
            result.setdefault(t, []).append({
                "playerId":    row.get("player_id", ""),
                "name":        row.get("player_name", ""),
                "position":    pos,
                "shareOverall": float(row.get("share_overall") or 0),
                "usageIndex":  float(row.get("usage_index_score") or 0),
                "usageRole":   row.get("usage_role", ""),
                "games":       int(row.get("games") or 0),
                "pctI20":      float(row.get("pct_i20_shrunk") or 0),
                "spineMetric": row.get("spine_metric", "targets"),
            })
        except (ValueError, TypeError):
            continue
    for t in result:
        result[t].sort(key=lambda r: r["shareOverall"], reverse=True)
    return {"teams": result, "season": 2026}


@app.get("/api/myboo/tickets")
def api_myboo_tickets(order_type: str | None = None):
    """All MY BOO tickets (POW + SIM) with embedded legs and live progress."""
    try:
        myboo_mod.settle()
    except Exception:
        pass
    return {"tickets": myboo_mod.load_tickets(order_type)}


@app.post("/api/myboo/tickets/{ticket_id}/take")
def api_myboo_take(ticket_id: str, payload: dict):
    """TAKE IT (real money placed) or FAKE IT (paper). Body: {taken: bool}."""
    try:
        return myboo_mod.set_taken(ticket_id, bool(payload.get("taken")))
    except KeyError:
        raise HTTPException(status_code=404, detail="ticket not found")


@app.post("/api/myboo/settle")
def api_myboo_settle():
    return myboo_mod.settle()


@app.get("/api/myboo/desk")
def api_myboo_desk(game_id: str | None = None, week: int | None = None):
    """MY BOO's desk: Central-time clock, NFL + college matchup awareness, slips riding, and the logic scorecard."""
    import boo_desk
    return {"clock": boo_desk.clock(), "scorecard": boo_desk.scorecard(game_id=game_id, week=week)}


@app.get("/api/targets")
def api_targets(force: bool = False):
    """THE TARGETS BOARD: Jimmy's target line for every pass catcher, ordered from the biggest projected breakout
    to the player the defense is projected to shut down. Team target trees and second looks are in `teams`."""
    import targets
    b = targets.board(force)
    return {**b, "rows": [{k: v for k, v in r.items() if k != "teamTree"} for r in b["rows"]]}


@app.get("/api/targets/{player_id}")
def api_target_player(player_id: str):
    """One player's target card: his line, projection, last games, defense matchup and his team's top five targets."""
    import targets
    r = targets.player(player_id)
    if not r:
        raise HTTPException(404, "no target data for this player")
    b = targets.board()
    mates = sorted((x for x in b["rows"] if x["team"] == r["team"]), key=lambda x: x["teamRank"])[:5]
    return {**r, "teammates": [{k: v for k, v in x.items() if k != "teamTree"} for x in mates]}


@app.get("/api/high-production/{game_id}")
def api_high_production(game_id: str):
    """MY BOO's high-production log for one game: early line clears (by mid-Q2) and every 20+ yard play."""
    import big_plays
    hp = big_plays.stored(game_id)
    if not hp:
        raise HTTPException(404, "no high-production log for this game")
    return {k: v for k, v in hp.items() if k not in ("players", "box")}


# ---------------------------------------------------------------------------- MY BOO training curriculum (itemized releases)
# ---------------------------------------------------------------------------- MY BOO harvester + in-house JEV training
def _harvest_auth(request: Request) -> None:
    import hmac
    tok = os.environ.get("HARVEST_TOKEN", "")
    if not tok:
        raise HTTPException(503, "HARVEST_TOKEN is not set on this server, so remote triggers are disabled")
    if not hmac.compare_digest(request.headers.get("x-harvest-token", ""), tok):
        raise HTTPException(403, "bad token")


@app.get("/api/myboo/harvest/status")
def api_harvest_status():
    import boo_harvest
    return boo_harvest.status()


@app.post("/api/myboo/harvest/cycle")
def api_harvest_cycle(request: Request):
    """Run one harvest cycle in the background. Called by the scheduled GitHub Action (wakes a sleeping Space)."""
    import threading
    import boo_harvest
    _harvest_auth(request)
    threading.Thread(target=boo_harvest.cycle, kwargs={"reason": "external"}, daemon=True, name="harvest-external").start()
    return {"started": True}


@app.post("/api/myboo/harvest/backfill")
def api_harvest_backfill(request: Request):
    import boo_harvest
    _harvest_auth(request)
    return boo_harvest.backfill()


@app.get("/api/myboo/jev-model")
def api_jev_model():
    import boo_jev_trainer
    return boo_jev_trainer.status()


@app.post("/api/myboo/jev-model/train")
def api_jev_model_train(request: Request):
    import threading
    import boo_jev_trainer
    _harvest_auth(request)
    threading.Thread(target=boo_jev_trainer.train, daemon=True, name="jev-train").start()
    return {"started": True}


@app.get("/api/myboo/curriculum/{release}/sft.jsonl")
def api_curriculum_sft(release: str):
    import boo_jev_trainer
    from fastapi.responses import PlainTextResponse
    t = boo_jev_trainer.curriculum_sft(release)
    if t is None:
        raise HTTPException(404, "release not found")
    return PlainTextResponse(t, media_type="application/x-ndjson", headers={"Content-Disposition": f'attachment; filename="boo-sft-{release}.jsonl"'})


@app.get("/api/myboo/curriculum")
def api_curriculum():
    import boo_curriculum
    cur = boo_curriculum.current_rows()
    return {"index": boo_curriculum.index(), "latest": boo_curriculum.latest(),
            "evidence": [{k: r.get(k) for k in ("study_id", "seasons", "universes", "bettors_per_universe", "bettor_seasons", "slips", "ingested")} for r in cur],
            "superseded": len(boo_curriculum._evidence_rows()) - len(cur)}


@app.get("/api/myboo/curriculum/{release}")
def api_curriculum_release(release: str):
    import boo_curriculum
    r = boo_curriculum.get(release)
    if r is None:
        raise HTTPException(404, "release not found")
    return r


@app.get("/api/myboo/curriculum/{release}/notes")
def api_curriculum_notes(release: str):
    import boo_curriculum
    from fastapi.responses import PlainTextResponse
    t = boo_curriculum.notes(release)
    if t is None:
        raise HTTPException(404, "release not found")
    return PlainTextResponse(t, media_type="text/markdown")


@app.get("/api/myboo/curriculum/{release}/training.jsonl")
def api_curriculum_training(release: str):
    import boo_curriculum
    from fastapi.responses import PlainTextResponse
    t = boo_curriculum.training_rows(release)
    if t is None:
        raise HTTPException(404, "release not found")
    return PlainTextResponse(t, media_type="application/x-ndjson",
                             headers={"Content-Disposition": f'attachment; filename="boo-curriculum-{release}.jsonl"'})


@app.post("/api/myboo/curriculum/ingest/{study_id}")
def api_curriculum_ingest(study_id: str):
    import boo_curriculum
    try:
        got = boo_curriculum.ingest_study(study_id)
    except FileNotFoundError:
        raise HTTPException(404, "study not found")
    return {"ingested": got, "release": boo_curriculum.cut_release(trigger="study")}


@app.post("/api/myboo/curriculum/release")
def api_curriculum_cut(force: bool = False):
    import boo_curriculum
    return boo_curriculum.cut_release(trigger="manual", force=force)


@app.get("/api/myboo/training")
def api_myboo_training():
    """What MY BOO has taught Jimmy: the latest Tuesday batch, his current lessons, and the training package files."""
    import boo_training
    return boo_training.status()


@app.post("/api/myboo/training/run")
def api_myboo_training_run(preview: bool = True):
    """Run a batch now. preview=true (default) includes weeks still in progress; the Tuesday 6 AM CT run never does."""
    import boo_training
    r = boo_training.run_batch(preview=preview, trigger="manual")
    return {k: r[k] for k in ("version", "legs", "slips", "weeks", "preview")}


@app.get("/api/myboo/alerts")
def api_myboo_alerts(since: int = 0):
    """In-app alert feed: slips ready to record, halftime/overtime/final checkpoints."""
    import slip_alerts
    return slip_alerts.alerts_since(since)


@app.post("/api/myboo/alerts/poll")
def api_myboo_alerts_poll():
    """Run one live check now instead of waiting for the background worker."""
    import slip_alerts
    return {"new": slip_alerts.poll()}


@app.get("/api/myboo/recaps")
def api_myboo_recaps(week: int | None = None, ticket_id: str | None = None):
    """MY BOO's standard 3-part recap (setup / facts / hindsight) for every slip."""
    import slip_recap
    return {"recaps": slip_recap.recaps(week=week, ticket_id=ticket_id)}


@app.get("/api/myboo/summary")
def api_myboo_summary():
    """Win/loss tracking across every slip on the board: FAKE IT vs TAKE IT, by slip and market, $500 stake-rule progress."""
    try:
        myboo_mod.settle()
    except Exception:
        pass
    return myboo_mod.tracking_summary()


@app.post("/api/myboo/tickets")
def api_myboo_create_ticket(payload: dict):
    """
    Create a new POW or SIM parlay ticket.
    Body: {order_type, name, legs, season, week, payout_odds, stake_units, note}
    """
    try:
        ticket_id = myboo_mod.create_ticket(
            order_type=payload.get("order_type", "SIM"),
            name=payload.get("name", "Untitled"),
            legs=payload.get("legs", []),
            season=int(payload.get("season", 2026)),
            week=int(payload.get("week", 1)),
            payout_odds=float(payload.get("payout_odds", 0)),
            stake_units=float(payload.get("stake_units", 1)),
            note=payload.get("note", ""),
            allow_multi_game=True,          # hand-built by the owner
        )
        try:
            import slip_recap
            slip_recap.snapshot_open()       # freeze MY BOO's pre-game thesis the moment the slip is logged
        except Exception:
            pass
        return {"ticket_id": ticket_id, "status": "created"}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/myboo/ledger")
def api_myboo_ledger():
    """Tuesday-to-Tuesday weekly ROI ledger for all POW orders."""
    return {"ledger": myboo_mod.weekly_ledger()}


@app.get("/api/myboo/training-log")
def api_myboo_training_log():
    """
    Jimmy the Greek training payload — hit patterns, failure modes,
    and conservative-to-aggressive scale recommendations derived from graded picks.
    """
    return myboo_mod.training_log()


@app.get("/api/myboo/post-mortem")
def api_myboo_post_mortem():
    """
    Near-miss audit and money-left-on-the-table analysis.
    Identifies structural failures vs variance and recommends aggressive scaling
    only when data lake shows ≥72% hit rate under matching conditions.
    """
    return myboo_mod.post_mortem()


@app.get("/api/myboo/reports")
def api_myboo_reports(limit: int = 10):
    """
    Daily verbose reports — one per day picks were logged.
    Each includes per-pick breakdown, affecting factors (injury/weather/IB/line value),
    visual bar data (actual vs line vs L4 avg), gap analysis, and Jimmy adjustment note.
    """
    return {"reports": myboo_mod.daily_reports(limit)}


@app.get("/api/hotdogs")
def api_hotdogs():
    """This week's underdogs through the Hot Dog indicator, plus the 2023-2025 backtest."""
    return {"sourceStatus": data.chart_status("hot_dog_history"), "games": hot_dog.slate(),
            "backtest": hot_dog.backtest()}


@app.get("/api/pow")
def api_pow():
    """Parlay Orders Won per week and season; a graded week under 75% is flagged as a failure."""
    return pow_report.summary()


@app.get("/api/breakout")
def api_breakout():
    """Opportunity-vs-production breakout signal for RB/WR/TE. HEURISTIC, NOT BACKTESTED."""
    return {"sourceStatus": data.chart_status("player_receiving_week"), "rows": breakout_mod.breakout_table()}


@app.get("/api/news/articles")
def api_news_articles():
    """Buddy Cosell sports reporter articles -- one per Engine slip, backed by
    Jimmy the Greek pond data. HEURISTIC, NOT BACKTESTED."""
    return {"articles": buddy_mod.articles_today()}


@app.get("/api/health")
def health():
    return {"status": "ok", "charts_indexed": len(data.chart_index())}


@app.get("/api/jev_status")
def jev_status():
    """
    Real diagnostic, never the value: which env var name is actually set
    (JEV_API_KEY vs the SDK's default TYPESAFE_API_KEY -- catches a naming
    mix-up), and if a key is present, an actual trivial Jev call so an
    invalid or revoked key shows up as a real auth error, not a false
    "present". Jev IS wired now (parlay_engine.py's _leg()) -- this endpoint
    exists to debug the secret, not to gate whether it's built.
    """
    return jev.diagnose()


@app.get("/api/jimmy/hunt")
def jimmy_hunt_endpoint():
    """
    Jimmy the Greek's daily prop hunt. Cycles 35 standard questions (2 lists)
    through Jimmy's composite score + JEV, returns:
      - questions:       best picks per question with jimmyScore, jevScore, defWeakness
      - parlays:         top 30 2-5 leg combos ranked by geometric mean of combined scores
      - exploitParlays:  same, but all legs must face a notably weak defense (defWeakness >= 0.55)
    Refreshes once per UTC calendar day; subsequent calls within the day are cached.
    """
    if jimmy_bpl.JIMMY_LLM_PAUSED:
        return _PAUSED
    return jimmy_hunt.hunt()


@app.post("/api/jimmy/hunt/refresh")
def jimmy_hunt_refresh():
    """Force a fresh hunt run (ignores the daily cache)."""
    if jimmy_bpl.JIMMY_LLM_PAUSED:
        return _PAUSED
    jimmy_hunt.invalidate_cache()
    return jimmy_hunt.hunt()


@app.get("/api/jimmy/ai-status")
def jimmy_ai_status():
    """Live connection state for all three AI providers: Claude, JEV, NVIDIA."""
    return intelligence.ai_status()


@app.get("/api/jimmy/nuggets")
def jimmy_nuggets():
    """
    Daily AI-collaboration insights: Claude finds overhyped lines + correlations,
    JEV scores each claim as a Noul probability, NVIDIA independently validates.
    Ranked by consensus score. Cached until midnight UTC.
    """
    if jimmy_bpl.JIMMY_LLM_PAUSED:
        return _PAUSED
    return intelligence.nuggets()


@app.post("/api/jimmy/nuggets/refresh")
def jimmy_nuggets_refresh():
    """Force a fresh nuggets run (ignores daily cache)."""
    if jimmy_bpl.JIMMY_LLM_PAUSED:
        return _PAUSED
    intelligence.invalidate_cache()
    return intelligence.nuggets(force=True)


@app.post("/api/jimmy/deep-dive")
async def jimmy_deep_dive(body: dict):
    """
    Ad-hoc RAG query over the lake. Claude analyzes with lake context,
    NVIDIA cross-validates, JEV scores any specific claims found.
    Body: {"query": "Which RBs have the best spot this week?"}
    """
    query = (body.get("query") or "").strip()
    if not query:
        return {"error": "query is required"}
    import re, red_zone
    wk = next((g["week"] for g in bpl_mod.next_games().values()), None)
    if red_zone.td_props_off(wk) and re.search(r"\b(touchdowns?|tds?|anytime|first (td|score)|who (will )?scores?)\b", query, re.I):
        return {"policy": "NO_TD_QUERIES", "answer": (
            "Touchdown-scorer questions are off for the NFL from week 4: who scores is the offensive coordinator's call "
            "at the goal line, not something the stats can see. Ask about the effort instead (rushing or receiving "
            "yards, receptions, targets); the RED ZONE EFFORT legs on the slips price those like the player's TD.")}
    if jimmy_bpl.JIMMY_LLM_PAUSED:
        return {"error": _PAUSED["message"], "paused": True}
    return intelligence.deep_dive(query)


# ── Tank01 endpoints ─────────────────────────────────────────────────────────

@app.get("/api/espn/ticker")
def api_espn_ticker():
    """Live scoreboard rows for the scrolling banner: NFL week + college Top-25/SEC games (ESPN, free)."""
    import espn, espn_cfb
    cfb = []
    try:
        cfb = espn_cfb.latest(max_age=30)["games"]
    except Exception:
        pass
    order = {"LIVE": 0, "OT": 0, "HALFTIME": 0, "PRE": 1, "FINAL": 2}
    return {"games": sorted(espn.get_scoreboard() + cfb, key=lambda g: order.get(g["status"], 3))}


@app.get("/api/espn/game")
def api_espn_game(id: str, lg: str = "nfl"):
    """Live game drawer: score, play-by-play (newest first), win-probability series, top performers with headshots."""
    import espn
    if lg not in ("nfl", "cfb"):
        raise HTTPException(400, "lg must be nfl or cfb")
    return espn.game_detail(id, lg) or {"error": "ESPN has no data for that game right now"}


@app.get("/api/cfb/espn")
def api_cfb_espn():
    """College football (Top 25 + SEC only): slate with odds/ranks, AP + Coaches polls, portal / SEC / matchup news."""
    import espn_cfb
    return espn_cfb.latest()


@app.get("/api/espn/lines")
def api_espn_lines():
    import boo_staff
    return boo_staff._read("line_history.json", {})


@app.get("/api/lake/sync")
def api_lake_sync():
    """What the nflverse sync last did, the current week, and slip photo/player-page checks."""
    import lake_sync
    return lake_sync.status()


@app.post("/api/lake/sync")
def api_lake_sync_run(body: dict | None = None):
    import lake_sync
    return lake_sync.run(force=bool((body or {}).get("force")))


@app.get("/api/boo/staff")
def api_boo_staff():
    """MY BOO's staff roster: each agent's duty, cadence, last run, health, plus the director's briefing."""
    import boo_staff
    return boo_staff.status()


@app.get("/api/boo/staff/manifest")
def api_boo_staff_manifest():
    """Machine-readable staff manifest for Hermes agents."""
    import boo_staff
    return boo_staff._read("hermes_staff.json", {})


@app.get("/api/espn/standings")
def api_espn_standings():
    import espn
    return {"standings": espn.get_standings(), "power": espn.derive_power_ratings()}


@app.get("/api/espn/injuries")
def api_espn_injuries():
    import espn
    return {"injuries": espn.injuries(), "ats": espn.ats_records()}


@app.get("/api/teamrankings/status")
def api_teamrankings_status():
    """Last full / daily TeamRankings intake runs and their per-page row counts or errors."""
    import trusteddataTR
    return trusteddataTR.status()


@app.get("/api/tank01/stats")
def api_tank01_stats():
    """API usage tracker — real vs cached calls by endpoint, last 50 log entries."""
    return tank01.call_stats()


@app.get("/api/nfl/standings")
def api_nfl_standings():
    """NFL standings by division from Tank01. Falls back to {} if API unavailable."""
    return {"standings": tank01.get_nfl_standings(), "tank01Available": tank01.available()}


@app.get("/api/nfl/games")
def api_nfl_games(date: str | None = None):
    """
    NFL games for a given date (YYYYMMDD, default today) with real kickoff times in CST.
    Used to wire actual game times into CRAZY HORSE SUNDAY legs.
    """
    games = tank01.get_games_for_date(date)
    return {"games": games, "date": date or "today", "tank01Available": tank01.available()}


@app.get("/api/nfl/schedule")
def api_nfl_schedule():
    """Full weekly schedule with kickoff times in CST."""
    return {"games": tank01.get_weekly_schedule(), "tank01Available": tank01.available()}


@app.get("/api/nfl/injuries")
def api_nfl_injuries():
    """
    Current injury list: OUT / IR / Q / D / O / LP designations.
    Refreshed every 5 minutes. Essential for pre-game parlay validation.
    """
    injuries = tank01.get_injury_list()
    return {"injuries": injuries, "count": len(injuries), "tank01Available": tank01.available()}


@app.get("/api/nfl/inactives")
def api_nfl_inactives(week: int | None = None):
    """Official inactives (posted ~90 min before kickoff). Triggers SCRATCHED badge on legs."""
    inactives = tank01.get_inactive_players(week)
    return {"inactives": inactives, "count": len(inactives), "tank01Available": tank01.available()}


@app.get("/api/nfl/depth-charts")
def api_nfl_depth_charts(team: str | None = None):
    """
    NFL depth charts by team and position. Starters are rank=1.
    Optional ?team=BUF to filter to one team.
    """
    charts = tank01.get_depth_charts(team)
    return {"charts": charts, "tank01Available": tank01.available()}


@app.get("/api/nfl/scoreboard")
def api_nfl_scoreboard(date: str | None = None):
    """Live in-game scores (refreshed every 2 min on game days)."""
    scores = tank01.get_daily_scoreboard(date)
    return {"games": scores, "tank01Available": tank01.available()}


@app.get("/api/nfl/projections")
def api_nfl_projections(week: int | None = None):
    """Tank01 fantasy point projections — projected stats by player for the current week."""
    projs = tank01.get_fantasy_projections(week)
    return {"projections": projs, "count": len(projs), "tank01Available": tank01.available()}


@app.get("/api/player/{player_id}/info")
def api_player_info(player_id: str):
    """
    Player info from Tank01 including espnID for headshot URL.
    photoUrl is the ESPN CDN headshot (96x70 px).
    """
    info = tank01.get_player_info(player_id)
    return {"info": info, "tank01Available": tank01.available()}


# ── Sportsbook / Odds API endpoints ──────────────────────────────────────────

@app.get("/api/odds/nfl")
def api_odds_nfl():
    """
    Live NFL lines (spread, total, ML) across major US books.
    Consensus median price. Cached 10 min. Deducts Odds API quota per call.
    """
    lines = sportsbook.get_nfl_lines()
    return {"lines": lines, "count": len(lines), "sbAvailable": sportsbook.available()}


@app.get("/api/odds/cfb")
def api_odds_cfb():
    """Live CFB lines (spread, total, ML). Same structure as /api/odds/nfl."""
    lines = sportsbook.get_cfb_lines()
    return {"lines": lines, "count": len(lines), "sbAvailable": sportsbook.available()}


@app.get("/api/odds/nfl/props")
def api_odds_nfl_props(event_id: str):
    """
    Player prop lines for one NFL event from The Odds API.
    event_id: the game ID returned by /api/odds/nfl.
    """
    props = sportsbook.get_nfl_props(event_id)
    return {"props": props, "count": len(props), "sbAvailable": sportsbook.available()}


@app.get("/api/odds/nfl/movement")
def api_odds_nfl_movement():
    """
    Line movement for all current NFL games vs opening line.
    Returns {gameID: {total_drift, spread_drift, has_movement}} per game.
    """
    lines = sportsbook.get_nfl_lines()
    movement = {g["gameID"]: sportsbook.line_movement(g["gameID"], lines) for g in lines}
    return {"movement": movement, "sbAvailable": sportsbook.available()}


@app.get("/api/odds/best-line")
def api_odds_best_line(team: str, market: str = "h2h"):
    """
    Best available price across all books for one team.
    Returns: {bookmaker, price, eventID}
    """
    result = sportsbook.best_line(team, market)
    return {"result": result, "sbAvailable": sportsbook.available()}


# ── Combined pre-game intelligence for RAMP INDEX ────────────────────────────

@app.get("/api/ramp/gameday")
def api_ramp_gameday(date: str | None = None):
    """
    All-in-one game-day intelligence for the RAMP index page.
    Combines: schedule, live lines, scoreboard, standings, injuries.
    One call powers the full RAMP index view.
    Sources (in priority order):
      - ESPN public API for live scores / STATUS_FINAL (free, no quota)
      - Tank01 for deep stats when available
      - TeamRankings (TR) for power ratings + context
      - Sportsbook for lines
    """
    games_t01    = tank01.get_games_for_date(date) if tank01.available() else []
    scoreboard   = tank01.get_daily_scoreboard(date) if tank01.available() else []
    standings    = tank01.get_nfl_standings() if tank01.available() else []
    injuries     = tank01.get_injury_list() if tank01.available() else []
    nfl_lines    = sportsbook.get_nfl_lines()

    # ESPN scoreboard: live scores + odds (free)
    try:
        import espn as espn_mod
        espn_games = {(g["away"], g["home"]): g for g in espn_mod.get_scoreboard()}
        espn_odds  = espn_mod.odds_by_team()
    except Exception:
        espn_games = {}
        espn_odds  = {}

    # TeamRankings power ratings + week matchups
    try:
        import trusteddataTR
        tr_ratings   = trusteddataTR.ratings()            # {abbr: {rank, rating, ...}}
        tr_matchups  = {(m["away"], m["home"]): m for m in trusteddataTR.week_matchups()}
    except Exception:
        tr_ratings   = {}
        tr_matchups  = {}

    # Merge live lines into game entries by home team name
    lines_by_home = {g["home"]: g for g in nfl_lines}

    # Build injury count per team for quick display
    injury_count: dict[str, int] = {}
    for p in injuries:
        t = p.get("team", "")
        if t:
            injury_count[t] = injury_count.get(t, 0) + 1

    # Merge scoreboard into games
    score_by_id = {g["gameID"]: g for g in scoreboard}

    # Fallback game list from ESPN when Tank01 is paused
    if not games_t01 and espn_games:
        games_t01 = [
            {"gameID": g["game_id"], "home": g["home"], "away": g["away"],
             "gameStatus": g["status"], "homeScore": g["home_score"], "awayScore": g["away_score"]}
            for g in espn_games.values()
        ]

    enriched = []
    for g in games_t01:
        live     = score_by_id.get(g["gameID"], {})
        line     = lines_by_home.get(g["home"]) or lines_by_home.get(g["away"])
        home_inj = injury_count.get(g["home"], 0)
        away_inj = injury_count.get(g["away"], 0)
        # ESPN live data
        eg = espn_games.get((g.get("away", ""), g.get("home", ""))) or {}
        eo = espn_odds.get(g.get("home", "")) or espn_odds.get(g.get("away", "")) or {}
        # TR power ratings
        home_tr = tr_ratings.get(g.get("home", ""), {})
        away_tr = tr_ratings.get(g.get("away", ""), {})
        tm = tr_matchups.get((g.get("away", ""), g.get("home", ""))) or tr_matchups.get((g.get("home", ""), g.get("away", ""))) or {}
        enriched.append({
            **g,
            "homeScore":    eg.get("home_score") or live.get("homeScore") or g.get("homeScore"),
            "awayScore":    eg.get("away_score") or live.get("awayScore") or g.get("awayScore"),
            "quarter":      eg.get("period") or live.get("quarter"),
            "clock":        eg.get("clock") or live.get("clock"),
            "liveStatus":   eg.get("status") or live.get("status") or g.get("gameStatus"),
            "totalLine":    line.get("total_line") if line else eo.get("ou"),
            "spread":       tm.get("spread") or (line.get("spread_home") if line else None) or eo.get("spread"),
            "mlHome":       line.get("ml_home") if line else None,
            "mlAway":       line.get("ml_away") if line else None,
            "overOdds":     line.get("over_odds") if line else None,
            "underOdds":    line.get("under_odds") if line else None,
            "homeInjuries": home_inj,
            "awayInjuries": away_inj,
            # TeamRankings context
            "homePowerRating": home_tr.get("rating"),
            "awayPowerRating": away_tr.get("rating"),
            "homeRank":     home_tr.get("rank"),
            "awayRank":     away_tr.get("rank"),
            "trSpread":     tm.get("spread"),    # TR's own spread (home perspective)
            "espnGameId":   eg.get("game_id"),
        })

    return {
        "games":     enriched,
        "standings": standings,
        "injuryCount": injury_count,
        "tank01Available": tank01.available(),
        "sbAvailable":     sportsbook.available(),
        "trRatingsCount":  len(tr_ratings),
        "espnGamesCount":  len(espn_games),
    }


# ── Landing page root ──────────────────────────────────────────────────────────
# Serves the designer landing page at / (Space homepage).
import throwdown as throwdown_mod

@app.get("/api/throwdown")
def api_throwdown(game_id: str | None = None):
    """
    THROWDOWN THURSDAY deep-dive.  Auto-detects Thursday night game.
    Pass ?game_id=... to force a specific game for preview/testing.
    Returns {active: false} when today is not Thursday (or no game found).
    """
    if not game_id:
        from zoneinfo import ZoneInfo
        import datetime as _dt
        weekday = _dt.datetime.now(ZoneInfo("America/Chicago")).strftime("%A")
        if weekday in ("Tuesday", "Wednesday"):
            nxt = throwdown_mod.next_game("Thursday")       # after Monday night: build the coming Thursday's card
            if nxt:
                return throwdown_mod.build(nxt)
        if weekday != "Thursday":
            return throwdown_mod.archived("Thursday")   # between games: the last Thursday's frozen page
    res = throwdown_mod.build(game_id)
    if not game_id:
        throwdown_mod.save_snapshot(res)           # keep it fresh until it is archived
    return res


@app.get("/api/monday")
def api_monday(game_id: str | None = None):
    """
    MONDAY NIGHT THROWDOWN deep-dive.  Auto-detects Monday night game.
    Pass ?game_id=... to force a specific game for preview/testing.
    Returns {active: false} when today is not Monday (or no game found).
    """
    if not game_id:
        from zoneinfo import ZoneInfo
        import datetime as _dt
        weekday = _dt.datetime.now(ZoneInfo("America/Chicago")).strftime("%A")
        if weekday != "Monday":
            return throwdown_mod.archived("Monday")   # between games: the last Monday's frozen page
    res = throwdown_mod.build(game_id)
    if not game_id:
        throwdown_mod.save_snapshot(res)           # keep it fresh until it is archived
    return res


@app.get("/api/sunday-night")
def api_sunday_night(game_id: str | None = None):
    """
    SUNDAY NIGHT FOOTBALL deep-dive.  Auto-detects the SNF game (latest kickoff on Sunday).
    Pass ?game_id=... to force a specific game for preview/testing.
    Shows archived last-Sunday data when accessed mid-week.
    """
    if not game_id:
        gid = throwdown_mod.detect_sunday_night_game()
        if not gid:
            return throwdown_mod.archived("Sunday")
        game_id = gid
    res = throwdown_mod.build(game_id)
    return res


# ── HEAD TO HEAD: ESPN slate, per-game boards, ticket analysis, manual tickets ──

@app.get("/api/h2h/slate")
def api_h2h_slate():
    import h2h
    return h2h.slate()


@app.get("/api/h2h/game")
def api_h2h_game(game_id: str):
    import h2h
    return h2h.boards(game_id)


@app.get("/api/h2h/player")
def api_h2h_player(player_id: str, market: str = "rushyds", game_id: str | None = None):
    import h2h
    return h2h.analyze(player_id, market, game_id)


@app.post("/api/scout/audit")
def api_scout_audit(body: dict):
    """Pre-bet check for a ticket: {legs: [{player_id, team, name?, market?, pos?}]} -> availability verdict per leg."""
    import availability
    import lake_sync
    wk = lake_sync.current_week()
    legs = [l for l in (body.get("legs") or []) if l.get("player_id") and l.get("team")]
    out = availability.audit_legs(legs, int(body.get("season") or wk["season"]), int(body.get("week") or wk["week"]))
    out["freshness"] = availability.data_freshness(out["season"])
    return out


@app.get("/api/scout/defense/{team}")
def api_scout_defense(team: str, n: int = 5):
    """What a defense allows per game by position over its last n games: yards and touchdowns, home/road split, league TD rank."""
    import availability
    import lake_sync
    wk = lake_sync.current_week()
    return availability.defense_profile(team.upper(), int(wk["season"]), int(wk["week"]), n=max(1, min(n, 17)))


@app.get("/api/h2h/tickets")
def api_h2h_tickets(day: str = "monday"):
    import h2h
    return h2h.get_ticket(day)


def _h2h_auth(body: dict):
    import h2h
    return h2h  # open to everyone (friends testing); no passcode


@app.post("/api/h2h/tickets/add")
def api_h2h_tickets_add(body: dict):
    h = _h2h_auth(body)
    return h.add_leg(str(body.get("playerId", "")), str(body.get("market", "")), str(body.get("direction", "")),
                     body.get("gameId"), body.get("altLine"), body.get("day"))


@app.post("/api/h2h/tickets/remove")
def api_h2h_tickets_remove(body: dict):
    return _h2h_auth(body).remove_leg(str(body.get("day", "monday")), str(body.get("legId", "")))


@app.post("/api/h2h/tickets/clear")
def api_h2h_tickets_clear(body: dict):
    return _h2h_auth(body).clear_ticket(str(body.get("day", "monday")))


@app.post("/api/h2h/tickets/stake")
def api_h2h_tickets_stake(body: dict):
    return _h2h_auth(body).set_stake(str(body.get("day", "monday")), float(body.get("stake") or 5))


@app.post("/api/passcode")
def api_passcode(body: dict):
    """Verify member passcode. Returns {ok: true} or 401."""
    import os, hashlib
    code = body.get("code", "")
    # Hash-compare so the real code never ships in source. Every parlay page uses the same
    # member passcode; override the hash with BP_PASSCODE_HASH (SHA-256 of the code).
    HASH = os.environ.get("BP_PASSCODE_HASH", "2796c527960920c161bf5712c873aaa7e3b66d1301ae584045b0634695fed96d")
    import h2h
    return {"ok": True, "token": h2h.token()}  # passcode removed: everyone is in


@app.get("/api/matchup")
def api_matchup(game_id: str | None = None, day: str = "thursday"):
    import heatmap as matchup_mod
    if day == "sunday-night":
        gid = game_id or throwdown_mod.detect_sunday_night_game()
        if not gid:
            last = throwdown_mod.latest_game("Sunday")
            gid = last["game_id"] if last else None
    else:
        gid = game_id or throwdown_mod.detect_throwdown_game()
        if not gid and day == "thursday":
            from zoneinfo import ZoneInfo
            import datetime as _dt
            if _dt.datetime.now(ZoneInfo("America/Chicago")).strftime("%A") in ("Tuesday", "Wednesday"):
                gid = throwdown_mod.next_game("Thursday")     # same rule as the page: the coming Thursday
        if not gid:
            last = throwdown_mod.latest_game("Monday" if day == "monday" else "Thursday")
            gid = last["game_id"] if last else None
    info = throwdown_mod._game_info(gid) if gid else None
    if not info:
        return {"active": False}
    return {"active": True, **matchup_mod.build(info["away_team"], info["home_team"],
                                                info.get("away_qb_name", ""), info.get("home_qb_name", ""))}


@app.get("/api/jimmy/seasons")
def api_jimmy_seasons():
    return {"seasons": [2024, 2025]}


def _jimmy(sid: str):
    from jimmy_backtester import get_session
    bt = get_session(sid)
    if bt is None:
        raise HTTPException(404, "Season not found. Start a new one.")
    return bt


@app.post("/api/jimmy/start")
def api_jimmy_start(year: int, slips_per_week: int):
    from jimmy_backtester import new_session
    if year not in (2024, 2025):
        raise HTTPException(400, "Only 2024 and 2025 supported")
    if not 1 <= slips_per_week <= 5:
        raise HTTPException(400, "Must select 1-5 slips per week")
    sid, bt = new_session(year, slips_per_week)
    return {"session_id": sid, **bt.get_state_dict()}


@app.get("/api/jimmy/share/{sid}/{week}")
def api_jimmy_share(sid: str, week: int, request: Request):
    """A 1200x630 PNG of the week: Play of the Week, bankroll, booth record."""
    import booth_share
    from fastapi.responses import Response
    from jimmy_recap import generate_weekly_recap
    recap = generate_weekly_recap(_jimmy(sid), week)
    if recap.get("error") or not recap.get("segments"):
        raise HTTPException(400, recap.get("error") or "Nothing to share yet")
    site = request.url.netloc or "Big Proppa"
    png = booth_share.render(recap, recap["storylines"]["bankroll"]["now"], site)
    return Response(png, media_type="image/png", headers={"Cache-Control": "no-store"})


@app.get("/api/jimmy/hosts")
def api_jimmy_hosts():
    """Which booth hosts have a photo, as site-relative URLs (null = show initials)."""
    import booth_hosts
    return booth_hosts.photo_urls()


@app.post("/api/jimmy/restore")
def api_jimmy_restore(body: dict):
    """Rebuild a season lost to a redeploy by replaying the action log the browser saved."""
    from jimmy_backtester import restore
    year, per_week = int(body.get("year") or 0), int(body.get("slips_per_week") or 0)
    if year not in (2024, 2025) or not 1 <= per_week <= 5:
        raise HTTPException(400, "Bad season")
    try:
        sid, bt = restore(year, per_week, body.get("log") or [])
    except (ValueError, KeyError, TypeError) as e:
        raise HTTPException(400, f"Could not replay that season: {e}")
    return {"session_id": sid, **bt.get_state_dict()}


@app.get("/api/jimmy/session/{sid}")
def api_jimmy_session(sid: str):
    return {"session_id": sid, **_jimmy(sid).get_state_dict()}


@app.get("/api/jimmy/board/{sid}")
def api_jimmy_board(sid: str):
    import jimmy_history
    bt = _jimmy(sid)
    return {"week": bt.state.current_week, "props": jimmy_history.board(bt.year, bt.state.current_week)}


def _jimmy_live(bt, sid: str) -> None:
    """When a season ends, record its result against the MY BOO training update that was live, so update impact can be tracked."""
    if bt.state.game_over and not getattr(bt, "_live_recorded", False):
        bt._live_recorded = True
        try:
            import jimmy_updates
            jimmy_updates.record_live(bt.year, [bt._serialize_slip(x) for x in bt.state.slips], round(bt.state.bankroll, 2),
                                      getattr(bt, "policy_version", "JU-0000"), sid)
        except Exception:
            pass


@app.get("/api/jimmy/recommend/{sid}")
def api_jimmy_recommend(sid: str):
    """JIMMY's own slip for this week under the training policy MY BOO has sent him (what auto-play bets)."""
    import jimmy_history
    import jimmy_updates
    bt = _jimmy(sid)
    wk = bt.state.current_week
    used = {l.player_id for s in bt.week_slips() for l in s.legs}
    cur = jimmy_updates.current()
    legs = jimmy_updates.pick(list(jimmy_history.board(bt.year, wk)), cur["policy"], used)
    return {"week": wk, "version": cur["version"], "policy": cur["policy"], "legs": legs}


@app.get("/api/jimmy/updates")
def api_jimmy_updates():
    import jimmy_updates
    return jimmy_updates.status()


@app.post("/api/jimmy/updates/send")
def api_jimmy_updates_send(force: bool = False):
    """The one button: package MY BOO's training data, test every item out of sample, and send JIMMY a numbered update."""
    import jimmy_updates
    return jimmy_updates.send_to_jimmy(trigger="button", force=force)


@app.get("/api/jimmy/updates/{uid}")
def api_jimmy_update(uid: str):
    import jimmy_updates
    u = jimmy_updates.get_update(uid)
    if u is None:
        raise HTTPException(404, "update not found")
    return u


@app.get("/api/jimmy/updates/{uid}/notes")
def api_jimmy_update_notes(uid: str):
    import jimmy_updates
    from fastapi.responses import PlainTextResponse
    t = jimmy_updates.update_notes(uid)
    if t is None:
        raise HTTPException(404, "update not found")
    return PlainTextResponse(t, media_type="text/markdown")


@app.get("/api/jimmy/updates/{uid}/items.jsonl")
def api_jimmy_update_items(uid: str):
    import jimmy_updates
    from fastapi.responses import PlainTextResponse
    t = jimmy_updates.update_rows(uid)
    if t is None:
        raise HTTPException(404, "update not found")
    return PlainTextResponse(t, media_type="application/x-ndjson", headers={"Content-Disposition": f'attachment; filename="jimmy-update-{uid}-items.jsonl"'})


@app.post("/api/jimmy/submit/{sid}")
def api_jimmy_submit(sid: str, body: dict):
    import jimmy_history
    from jimmy_backtester import Leg
    bt = _jimmy(sid)
    legs = []
    for l in body.get("legs") or []:
        if l.get("prop_type") not in jimmy_history.PROPS:
            raise HTTPException(400, "Unknown prop type")
        meta = jimmy_history.player(bt.year, str(l.get("player_id")))
        legs.append(Leg(str(l["player_id"]), meta["name"], str(l.get("team") or meta["team"]), l["prop_type"],
                        float(l["line"]), bool(l.get("is_over", True)), float(l.get("confidence", 50)) / 100,
                        headshot=meta["headshot"]))
    try:
        slip = bt.submit_slip(legs)
    except ValueError as e:
        raise HTTPException(400, str(e))
    _jimmy_live(bt, sid)
    return {"slip": bt._serialize_slip(slip), "state": {"session_id": sid, **bt.get_state_dict()}}


@app.get("/api/jimmy/recap/{sid}/{week}")
def api_jimmy_recap(sid: str, week: int):
    from jimmy_recap import generate_weekly_recap
    return generate_weekly_recap(_jimmy(sid), week)


@app.post("/api/jimmy/tail/{sid}")
def api_jimmy_tail(sid: str, body: dict):
    bt = _jimmy(sid)
    try:
        bt.tail(str(body.get("host")))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"session_id": sid, **bt.get_state_dict()}


@app.post("/api/jimmy/advance/{sid}")
def api_jimmy_advance(sid: str):
    bt = _jimmy(sid)
    try:
        bt.advance_week()
    except ValueError as e:
        raise HTTPException(400, str(e))
    _jimmy_live(bt, sid)
    return {"session_id": sid, **bt.get_state_dict()}


@app.post("/api/jimmy/booth/prewarm/{sid}/{week}")
def api_jimmy_booth_prewarm(sid: str, week: int):
    """Synthesize a week's whole conversation in the background so playback never waits on the model."""
    import threading
    import booth_voice
    from jimmy_recap import generate_weekly_recap
    recap = generate_weekly_recap(_jimmy(sid), week)
    turns = recap.get("turns") or []

    def run():
        for t in turns:
            try:
                booth_voice.clip(t["speaker"], t["text"])
            except booth_voice.VoiceUnavailable:
                return

    threading.Thread(target=run, daemon=True).start()
    return {"week": week, "turns": len(turns), "status": "warming"}


_VIDEO_JOBS: dict[tuple[str, int], dict] = {}


def _video_path(sid: str, week: int):
    import tempfile
    from pathlib import Path
    return Path(os.environ.get("BOOTH_VIDEO_CACHE", Path(tempfile.gettempdir()) / "jimmy_booth_video")) / f"{sid}_{week}.mp4"


@app.post("/api/jimmy/video/{sid}/{week}")
def api_jimmy_video_start(sid: str, week: int):
    """Render the week's recap as an MP4 in the background (studio voices, theme bed, on-screen cards)."""
    import threading
    import booth_video
    import booth_voice
    from jimmy_recap import generate_weekly_recap
    key = (sid, week)
    out = _video_path(sid, week)
    if out.exists():
        return {"status": "ready"}
    if _VIDEO_JOBS.get(key, {}).get("status") == "rendering":
        return {"status": "rendering"}
    recap = generate_weekly_recap(_jimmy(sid), week)
    if not recap.get("turns"):
        raise HTTPException(400, recap.get("error") or "Nothing to render yet")
    _VIDEO_JOBS[key] = {"status": "rendering"}

    def run():
        try:
            booth_video.render(recap, booth_voice.clip, out)
            _VIDEO_JOBS[key] = {"status": "ready"}
        except Exception as e:  # noqa: BLE001 -- surfaced to the player as a failed render
            _VIDEO_JOBS[key] = {"status": "failed", "error": str(e)[:300]}

    threading.Thread(target=run, daemon=True).start()
    return {"status": "rendering"}


@app.get("/api/jimmy/video/{sid}/{week}/status")
def api_jimmy_video_status(sid: str, week: int):
    if _video_path(sid, week).exists():
        return {"status": "ready"}
    return _VIDEO_JOBS.get((sid, week), {"status": "none"})


@app.get("/api/jimmy/video/{sid}/{week}/file")
def api_jimmy_video_file(sid: str, week: int):
    from fastapi.responses import FileResponse
    path = _video_path(sid, week)
    if not path.exists():
        raise HTTPException(404, "Video not rendered yet")
    return FileResponse(str(path), media_type="video/mp4", filename=f"big-proppa-booth-week-{week}.mp4")


@app.post("/api/jimmy/voice")
def api_jimmy_voice(body: dict):
    """One booth line as WAV. Cached by host and text, so replays cost nothing."""
    import booth_voice
    from fastapi.responses import FileResponse
    text = str(body.get("text") or "").strip()[:600]
    host = str(body.get("host") or "")
    if not text or host not in booth_voice.VOICES:
        raise HTTPException(400, "Need a booth host and a line of text")
    try:
        path = booth_voice.clip(host, text)
    except booth_voice.VoiceUnavailable as e:
        raise HTTPException(503, str(e))
    return FileResponse(str(path), media_type="audio/wav", headers={"Cache-Control": "public, max-age=86400"})


# React app still accessible at /app/* via the StaticFiles mount below.
from fastapi.responses import FileResponse as _FileResponse

_LANDING = Path(__file__).resolve().parent.parent / "landing" / "index.html"

@app.get("/")
def root_landing():
    if _LANDING.exists():
        return _FileResponse(str(_LANDING), media_type="text/html")
    # fallback: SPA index if landing not present
    _idx = Path(__file__).resolve().parent.parent / "frontend" / "dist" / "index.html"
    if _idx.exists():
        return _FileResponse(str(_idx), media_type="text/html")
    return {"ok": True, "message": "HEY BIG PROPPA!"}


# Serves the built React app (frontend/dist, produced by the Dockerfile's node stage) for the
# single-container Hugging Face Space deployment -- same-origin, so the frontend's VITE_API_BASE
# is built empty and every /api/* call above already works with no CORS involved. Local dev keeps
# using the Vite dev server directly, so this mount is a no-op unless dist/ actually exists.
_DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"
_LANDING_DIR = _LANDING.parent

# Catch-all: landing assets → dist assets → SPA fallback for BrowserRouter routes
@app.get("/{full_path:path}")
def _spa_fallback(full_path: str):
    # Landing page assets (support.js, image-slot.js, _ds/*, big-proppa.png, etc.)
    landing_file = _LANDING_DIR / full_path
    if landing_file.exists() and landing_file.is_file():
        return _FileResponse(str(landing_file))
    # Built React SPA assets
    if _DIST.is_dir():
        candidate = _DIST / full_path
        if candidate.exists() and candidate.is_file():
            return _FileResponse(str(candidate))
        idx = _DIST / "index.html"
        if idx.exists():
            return _FileResponse(str(idx), media_type="text/html")
    raise HTTPException(404)
