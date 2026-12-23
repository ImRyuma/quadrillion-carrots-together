"""The Multiplayer screen with real keys and clicks (main menu and pause menu), and pictures of the other players'
figures. Sends real input to the foreground window."""

import shutil
import time

import qc
import winshot
from tests import HOST_CTRL, _check, _log, _start_client, _start_host, _wait

ENTER, ESC, SPACE = 0x0D, 0x1B, 0x20


def _mp(ctl) -> dict:
    return ctl.call("state")["mp"]


def test_menu(keep: bool = False) -> bool:
    ok = True
    ini = qc.GAME_DIR / "QCMP" / "qcmp.ini"
    before = ini.read_bytes()
    qc.kill_all()
    time.sleep(1)
    shutil.rmtree(qc.RUNS / "menu", ignore_errors=True)
    try:
        p = qc.launch("steam", HOST_CTRL, "menu", width=1280, height=720)
        c = qc.Ctl(HOST_CTRL).connect(120)
        win = winshot.main_window(p.pid)
        winshot.move_window(win, 0, 40)
        c.wait_for(lambda s: s.get("scene") == "Menu" and (s.get("mp") or {}).get("panel_buttons"), "main menu", timeout=120)
        time.sleep(3)

        def key(vk, wait=0.5):
            winshot.key(win, vk)
            time.sleep(wait)

        def shot(name):
            winshot.capture_png(win, str(qc.RUNS / "menu" / f"{name}.png"))

        def own(option) -> float:
            return c.call("state")["tweaks"][option]["own"]

        def shown(text) -> bool:
            return bool(_wait(lambda: text in _mp(c)["panel_buttons"], 3))

        # New game is selected (a fresh save has no Continue): ours is the next one down.
        winshot.focus(win)
        time.sleep(0.5)
        key(winshot.at("S"))
        shot("selected")
        key(ENTER, 1.2)
        ok &= _check(_mp(c)["panel_open"], "S and Enter in the main menu open the Multiplayer screen")
        key(winshot.at("E"), 0.8)
        ok &= _check(_mp(c)["panel_tab"] == "Difficulty", f"E goes to the next tab ({_mp(c)['panel_tab']})")
        key(winshot.at("D"), 0.8)
        ok &= _check(shown("Difficulty: Hard") and own("tweaks") == 1 and own("price_multiplier") == 1.5, "D on Difficulty: from Normal to Hard")
        shot("hard")
        key(winshot.at("S"))
        key(winshot.at("S"))
        key(winshot.at("D"), 0.8)
        ok &= _check(own("coin_multiplier") == 1 and shown("Difficulty: Custom"), "D on Coins earned raises it: now it's Custom")
        shot("custom")
        key(winshot.at("W"))
        key(ENTER, 0.8)
        ok &= _check(shown("Gameplay options: off"), "W and Enter turn the switch above it off")
        key(winshot.at("W"))
        key(ENTER, 0.8)
        shot("list")
        key(ESC, 0.8)
        ok &= _check(_mp(c)["panel_open"], "Esc closes the list of choices, not the screen")
        c.call("mp_press", label="Difficulty: Custom")
        ok &= _check(shown("Difficulty: Easy") and "Gameplay options: on" in _mp(c)["panel_buttons"], "after Custom comes Easy")
        shot("easy")
        key(winshot.at("E"), 0.8)
        c.call("tweaks", set={"chat": 0})
        time.sleep(0.5)
        r = c.call("mp_button", label="Reset to default")
        winshot.click(win, round(r["x"]), round(r["y"]))
        ok &= _check(shown("Chat: on"), "a real click on Reset to default puts the options back")
        key(ESC, 1)
        ok &= _check(not _mp(c)["panel_open"], "Esc goes back to the main menu")
        qc.kill_all()
        time.sleep(2)

        hp, h = _start_host(fresh=True)
        cp, c = _start_client()
        win = winshot.main_window(hp.pid)
        key(ESC, 1.2)
        ok &= _check(_mp(h)["panel_visible"], "Esc in the game: the pause menu")
        shot("pause")
        h.call("ui_show", id="QCMP_Multiplayer")
        time.sleep(1)
        ok &= _check(_mp(h)["panel_open"], "the screen opens over the pause menu")
        shot("pause-multiplayer")
        key(ESC, 1)
        ok &= _check(_mp(h)["panel_visible"] and not _mp(h)["panel_open"], "Esc goes back to the pause menu")
        key(ESC, 1)
        ok &= _check(not _mp(h)["panel_visible"], "and Esc again to the game")

        # The figures, as the host sees the client.
        h.call("look", yaw=0, pitch=5)
        at = h.call("state")["player"]["pos"]
        c.call("teleport", pos=[at[0], at[1] + 0.3, at[2] + 2.2])
        c.call("look", yaw=180, pitch=0)
        time.sleep(1.5)
        for model in range(6):
            h.call("avatar_model", player=1, model=model)
            time.sleep(0.4)
            shot(f"figure{model}")
        for emote, wait in ((1, 0.8), (2, 1.0), (5, 1.0)):
            c.call("emote", id=emote)
            time.sleep(wait)
            shot(f"emote{emote}")
            time.sleep(1)
    except Exception as e:  # noqa: BLE001
        _log(f"FAIL: {e!r}")
        ok = False
    finally:
        if not keep:
            qc.kill_all()
            time.sleep(1)
        ini.write_bytes(before)
    _log("PASS" if ok else "FAIL")
    return ok
