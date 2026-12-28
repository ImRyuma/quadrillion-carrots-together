"""The December 2026 expansion: rafts, balloon bridges, targets, exploding carrots, and the boss.

Run through qc.py: python harness/qc.py test expansion|objectives|boss
"""
import time

import qc
import tests
import winshot
from tests import _dist, _log, _peer, start_pair


def _things(ctl) -> dict:
    return ctl.call("expansion", timeout_ms=20000)


def test_objectives(keep: bool = False) -> bool:
    """The objectives go on for both, whoever does them; collectables, tools lying around, zones and the giant carrot are gone or open for both."""
    ok = True
    hp, cp, h, c = start_pair()
    get = lambda ctl: ctl.call("objectives", timeout_ms=20000)
    try:
        c.wait_for(lambda s: (p := _peer(s, 0)) is not None and p["in_game"], "client sees host", 30)
        time.sleep(2)

        def same(what: str) -> None:
            nonlocal ok
            time.sleep(1.5)
            a, b = get(h), get(c)
            wrong = {k: (a[k], b[k]) for k in ("steps", "current", "collectable", "toolpickup", "zone", "prop") if a[k] != b[k]}
            ok &= not wrong
            _log(f"{'FAIL' if wrong else 'ok'}: {what}: {wrong or 'the same, at ' + repr(a['current'])}")

        same("at the start")
        for who, tag, condition in ((c, "client", 0), (h, "host", 0), (c, "client", 1), (h, "host", 2), (c, "client", 4)):
            before = get(who)["steps"]
            who.call("objective_report", condition=condition, amount=1)
            _log(f"{tag} did {condition}: {before} -> {get(who)['steps']}")
            same(f"objective {condition} by the {tag}")
        # A real gate, opened by the client with a key: the objective is done for the host too.
        c.call("add_key")
        gate = next(g for g in c.call("list", kind="gate")["items"] if not g["unlocked"])
        for x, z in ((0, 0), (4, 0), (-4, 0), (0, 4), (0, -4)):  # it only opens from the side of a zone that is open
            if x or z:
                c.call("teleport", pos=[gate["pos"][0] + x, gate["pos"][1] + 1, gate["pos"][2] + z])
                time.sleep(0.5)
            c.call("interact", kind="gate", id=gate["id"])
            if next(g for g in c.call("list", kind="gate")["items"] if g["id"] == gate["id"])["unlocked"]:
                break
        _log(f"gate {gate['id']} opened from {x}, {z}, client: {get(c)['steps']}")
        same("a gate opened by the client")
        if get(h)["steps"].get("unlock-gate") != 1:
            _log("FAIL: opening a gate didn't count")
            ok = False
        for kind in ("collectable", "toolpickup", "zone"):
            for (who, tag), i in zip(((c, "client"), (h, "host")), [i for i, v in get(h)[kind].items() if v == 0]):
                who.call("once_use", kind=kind, id=i)
                if get(who)[kind][i] != 1:
                    _log(f"FAIL: the {tag}'s own {kind} {i} didn't change")
                    ok = False
                same(f"{kind} by the {tag}")
        for i, health in get(h)["prop"].items():
            coins = h.call("state")["world"]["coins"]
            for who, tag, damage in ((c, "client", 500), (h, "host", 500), (c, "client", 1e6)):
                who.call("once_use", kind="prop", id=i, damage=damage)
                same(f"giant carrot pulled by the {tag}, {health} at first")
            now = [x.call("state")["world"]["coins"] for x in (h, c)]
            _log(f"coins {coins} -> {now}")
            if abs(now[0] - now[1]) > 1 or now[0] <= coins:
                _log("FAIL: its coins aren't shared")
                ok = False
    finally:
        if not keep:
            qc.kill_all()
    _log("PASS" if ok else "FAIL")
    return ok


def _state(ctl, kind, i) -> str:
    v = _things(ctl)[kind].get(i)
    return "gone" if v is None else str(v["state"])


def test_expansion(keep: bool = False) -> bool:
    """A raft dropped, a bridge's balloons popped, a target shattered and an exploding carrot set off by one player: for both."""
    ok = True
    hp, cp, h, c = start_pair()
    try:
        c.wait_for(lambda s: (p := _peer(s, 0)) is not None and p["in_game"], "client sees host", 30)
        a, b = _things(h), _things(c)
        _log("in this world: " + ", ".join(f"{len(a[k])} {k}s" for k in ("raft", "bridge", "target", "wild")))
        _log(f"rafts: {a['raft']}")
        for kind in ("raft", "bridge", "target"):
            if not a[kind] and not b[kind]:
                _log(f"(no {kind} in this world)")
                continue
            ids = [i for i, v in a[kind].items() if v["state"] == 0]
            if set(a[kind]) != set(b[kind]) or len(ids) < 2:
                _log(f"FAIL: {kind}: the two games don't know the same ones ({len(a[kind])}, {len(b[kind])})")
                ok = False
                continue
            for who, tag, i in ((c, "client", ids[0]), (h, "host", ids[1])):
                who.call("expansion_hit", kind=kind, id=i)
                if kind == "raft":
                    for t in range(6):  # its fall, in both games
                        time.sleep(0.25)
                        _log("  " + " / ".join(str(_things(x)[kind].get(i)) for x in (h, c)))
                time.sleep(1.5)
                x, y = _state(h, kind, i), _state(c, kind, i)
                _log(f"{kind} hit by the {tag}: host {x}, client {y}")
                if x == "0" or x != y:
                    _log(f"FAIL: the {tag}'s {kind} isn't shared")
                    ok = False
            if kind == "bridge":  # the other end, by the other player
                h.call("expansion_hit", kind=kind, id=ids[0])
                time.sleep(1.5)
                x, y = _state(h, kind, ids[0]), _state(c, kind, ids[0])
                if x != y:
                    _log(f"FAIL: the second end: host {x}, client {y}")
                    ok = False
        wild = [i for i, v in a["wild"].items() if not v["removed"] and "field" in v]
        if not wild:
            _log("(no exploding carrots in this world)")
        else:
            at = a["wild"][wild[0]]["field"]
            h.call("teleport", pos=[at[0] + 200, at[1] + 60, at[2]])  # each game brings up those near its own player
            c.call("teleport", pos=[at[0] - 3, at[1] + 2, at[2]])
            time.sleep(6)
            if not _things(c)["wild"][wild[0]]["live"]:
                _log("FAIL: no exploding carrot for a client far from the host")
                ok = False
            for ctl, dx in ((h, 3), (c, -3)):
                ctl.call("teleport", pos=[at[0] + dx, at[1] + 2, at[2]])
            time.sleep(6)
            x, y = _things(h)["wild"], _things(c)["wild"]
            both = [i for i in wild if x[i]["live"] and y[i]["live"]]
            _log(f"exploding carrots up for both: {len(both)}")
            if both:
                c.call("expansion_hit", kind="wild", id=both[0])
                time.sleep(2)
                x, y = _things(h)["wild"][both[0]], _things(c)["wild"][both[0]]
                _log(f"set off by the client: host {x} client {y}")
                if x["live"] or y["live"]:
                    _log("FAIL: the host still has the carrot the client set off")
                    ok = False
    except Exception as e:  # noqa: BLE001
        _log(f"FAIL: {e}")
        ok = False
    finally:
        if not keep:
            qc.kill_all()
    _log("PASS" if ok else "FAIL")
    return ok


def test_boss(keep: bool = False) -> bool:
    """The boss, run by the host: the same for both, after either player, tougher with two, beaten for both."""
    ok = True

    def fail(why):
        nonlocal ok
        ok = False
        _log("FAIL: " + why)

    hp, cp, h, c = start_pair()
    try:
        c.wait_for(lambda s: (p := _peer(s, 0)) is not None and p["in_game"], "client sees host", 30)
        b = h.call("boss")
        _log(f"boss: {b}")
        home, full = b["home"], b["max_health"]
        if abs(b["scale"] - 1.5) > 0.001:
            fail(f"two players should make its health x1.5, not x{b['scale']}")
        if [round(s, 4) for s in b["scales"]] != [1, 1.5, 2.25, 3.375, 5.0625]:
            fail(f"health for 1 to 5 players: {b['scales']}")
        h.call("teleport", pos=[home[0] + 14, home[1] + 2, home[2]])
        c.call("teleport", pos=[home[0] - 14, home[1] + 2, home[2]])
        time.sleep(1.5)
        h.call("boss_wake")
        phases, targets, worst, far = set(), set(), 0.0, 0
        start = time.time()
        while time.time() - start < 38:
            time.sleep(0.4)
            x, y = h.call("boss"), c.call("boss")
            phases.add((x["phase"], y["phase"]))
            if x["phase"] == "Fighting":
                targets.add(x["target"])
                d = _dist(x["pos"], y["pos"])
                worst = max(worst, d)
                far += d > 4
        for i, tag in enumerate(("host", "client")):
            winshot.capture_png(winshot.main_window((hp, cp)[i].pid), str(qc.RUNS / tag / "boss.png"))
        _log(f"phases seen (host, client): {sorted(phases)}")
        _log(f"it went for players {sorted(targets)}; client's boss at most {worst:.1f} m off, {far} times beyond 4 m")
        x, y = h.call("boss"), c.call("boss")
        _log(f"host {x}")
        _log(f"client {y}")
        if ("Fighting", "Fighting") not in phases:
            fail("the fight didn't start for both")
        if targets != {0, 1}:
            fail("it should go for both players")
        if far > 6:
            fail("the client's boss isn't where the host's is")
        if not x["waves_sent"] or y["waves_felt"] != x["waves_sent"]:
            fail(f"shock waves: {x['waves_sent']} sent, {y['waves_felt']} felt")
        if x["carrots_out"] != y["carrots_out"]:
            fail(f"exploding carrots: {x['carrots_out']} on the host, {y['carrots_out']} on the client")

        # A hit by the client: on the host's boss, divided by 1.5, with the carrots for the client.
        for _ in range(40):
            x = h.call("boss")
            if x["phase"] == "Fighting":
                break
            time.sleep(0.5)
        for who, tag in ((c, "client"), (h, "host")):
            before = h.call("boss")
            dealt = sum(who.call("boss_hit", damage=150).get("dealt", 0) for _ in range(20))
            time.sleep(1)
            after = h.call("boss")
            lost = before["health"] - after["health"]
            _log(f"{tag} deals {dealt:.1f}: health {before['health']} -> {after['health']} of {full}")
            if not dealt or abs(lost * 1.5 - dealt) > 0.05 * dealt + 2:
                fail(f"{dealt:.1f} dealt should take {dealt / 1.5:.1f}, took {lost}")
        y = c.call("boss")
        if y["health"] != h.call("boss")["health"]:
            fail("the client shows another health")
        if not y["loot"]:
            fail("the client's hits knocked out no carrots for the client")

        # Stunned (a raft fell on it): hits count double, for both, and it gets up again.
        h.call("boss_stun")
        time.sleep(1.5)
        x, y = h.call("boss"), c.call("boss")
        hurt = c.call("boss_hit", damage=150).get("dealt", 0)
        _log(f"stunned: host {x['phase']}, client {y['phase']}, one hit deals {hurt} instead of {dealt / 20:.1f}")
        if (x["phase"], y["phase"]) != ("Stunned", "Stunned") or abs(hurt - dealt / 10) > 0.5:
            fail("the stun isn't the same for both")
        seen, deadline = set(), time.time() + 25
        while time.time() < deadline and ("Fighting", "Fighting") not in seen:
            time.sleep(0.4)
            seen.add((h.call("boss")["phase"], c.call("boss")["phase"]))
        _log(f"then: {sorted(seen)}")
        if ("Fighting", "Fighting") not in seen:
            fail("it didn't get up for both")

        # The host leaves: it stays in the fight with the client.
        h.call("teleport", pos=[home[0] + 250, home[1] + 40, home[2]])
        time.sleep(4)
        x, y = h.call("boss"), c.call("boss")
        _log(f"host away: {x['phase']}, after player {x['target']}, health bar: host {x['bar']}, client {y['bar']}")
        if x["phase"] not in ("Fighting", "Healing") or x["target"] != 1:
            fail("the boss gave up on the client when the host left")
        if x["bar"] or not y["bar"]:
            fail("the health bar is for those in the arena")

        # Beaten by the client.
        deadline = time.time() + 25
        while time.time() < deadline and h.call("boss")["phase"] != "Defeated":
            for _ in range(10):
                c.call("boss_hit", damage=1e6)
            h.call("boss_health", health=min(40, h.call("boss")["health"]))
            time.sleep(0.3)
        time.sleep(8)
        x, y = h.call("boss"), c.call("boss")
        _log(f"end: host {x}")
        _log(f"end: client {y}")
        if (x["phase"], y["phase"]) != ("Defeated", "Defeated") or not x["rewarded"] or not y["rewarded"]:
            fail("it isn't beaten for both")
        if x.get("field_pulled") != y.get("field_pulled"):
            fail(f"its field: {x.get('field_pulled')} pulled on the host, {y.get('field_pulled')} on the client")
        hb, cb = (len(ctl.call("entities", timeout_ms=15000)["boxes"]) for ctl in (h, c))
        _log(f"boxes: host {hb}, client {cb}")
        if hb != cb or not hb:
            fail("its boxes aren't there for both")
    except Exception as e:  # noqa: BLE001
        fail(str(e))
    finally:
        if not keep:
            qc.kill_all()
    _log("PASS" if ok else "FAIL")
    return ok


def test_bossjoin(keep: bool = False) -> bool:
    """A player joins in the middle of the boss's fight, then leaves: their boss follows the host's, then fights on alone."""
    ok = True

    def fail(why):
        nonlocal ok
        ok = False
        _log("FAIL: " + why)

    qc.kill_all()
    time.sleep(1)
    try:
        hp, h = tests._start_host(fresh=True)
        home = h.call("boss")["home"]
        h.call("teleport", pos=[home[0] + 14, home[1] + 2, home[2]])
        time.sleep(1.5)
        h.call("boss_wake")
        cp, c = tests._begin_client()
        c.wait_for(lambda s: tests._in_gameplay(s) and s["net"]["join"]["status"] == "joined", "client joined", timeout=180)
        joined = c.call("boss")
        tests._stand_up("client", cp, c)
        c.call("teleport", pos=[home[0] - 14, home[1] + 2, home[2]])
        time.sleep(6)
        x, y = h.call("boss"), c.call("boss")
        _log(f"host: {x}")
        _log(f"client: {y}, on joining: waves felt {joined['waves_felt']}, carrots {joined['carrots_out']}")
        if x["phase"] != y["phase"] or _dist(x["pos"], y["pos"]) > 6 or y["agent"]:
            fail("the joiner's boss doesn't follow the host's")
        if joined["waves_felt"] > 1 or joined["carrots_out"] > 5:
            fail("the joiner got the blows from before they joined")

        c.call("mp_leave")
        time.sleep(2)
        seen, places = set(), []
        for _ in range(25):
            b = c.call("boss")
            seen.add(b["phase"])
            places.append(b["pos"])
            time.sleep(0.6)
        moved = max(_dist(p[::2], places[0][::2]) for p in places)
        _log(f"after leaving: {sorted(seen)}, health x{b['scale']}, walks: {b['agent']}, went {moved:.1f} m")
        if not b["agent"] or moved < 3 or b["scale"] != 1:
            fail("the boss of the player who left is stuck")
        if h.call("boss")["scale"] != 1:
            fail("the host's boss still counts the player who left")
    except Exception as e:  # noqa: BLE001
        fail(str(e))
    finally:
        if not keep:
            qc.kill_all()
    _log("PASS" if ok else "FAIL")
    return ok
