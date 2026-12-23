"""The Mods page and the same-mods check in the real game: a mod turned on in the panel runs after a restart, a player
without it is turned away with the reason, and gets in once it's on. Needs examples/hello/build.cmd's zip."""

import shutil
import time

import qc
import winshot
from tests import CLIENT_CTRL, HOST_CTRL, _check, _log, _peer, _wait


def test_mods(keep: bool = False) -> bool:
    src = qc.ROOT / "build" / "examples" / "HelloCarrots.zip"
    folder = qc.GAME_DIR / "QCMP" / "mods"
    if not src.exists():
        _log(f"FAIL: build {src} first (examples/hello/build.cmd)")
        return False
    if folder.exists() and any(p.name != ".cache" for p in folder.iterdir()):
        _log(f"FAIL: {folder} isn't empty; this test doesn't touch your own mods")
        return False
    folder.mkdir(parents=True, exist_ok=True)
    state = folder / "enabled.txt"
    ok = True
    shutil.copy2(src, folder / src.name)

    def start(role, port, tag, **kw):
        shutil.rmtree(qc.RUNS / tag, ignore_errors=True)
        p = qc.launch(role, port, tag, **kw)
        c = qc.Ctl(port).connect(120)
        winshot.move_window(winshot.main_window(p.pid), 0, 40)
        c.wait_for(lambda s: s.get("scene") == "Menu", f"{tag} main menu", timeout=120)
        return p, c

    try:
        qc.kill_all()
        # 21:9, where the panel has the least height.
        p, c = start("steam", HOST_CTRL, "mods-panel", width=1720, height=720)
        c.wait_for(lambda s: "Mods" in ((s.get("mp") or {}).get("panel_buttons") or []), "panel with Mods", timeout=60)
        win = winshot.main_window(p.pid)

        def page(label, name):
            c.call("mp_press", label=label)
            time.sleep(1)
            winshot.capture_png(win, str(qc.RUNS / "mods-panel" / f"{name}.png"))
            mp = c.call("state")["mp"]
            _log(f"{name}: {mp['panel_status']!r} {mp['panel_buttons']}")
            return mp["panel_buttons"]

        mp = c.call("state")["mp"]
        ok &= _check(mp["panel_in_menu"] and not mp["panel_open"], "our button is in the game's menu, the card is closed")
        time.sleep(1)
        winshot.capture_png(win, str(qc.RUNS / "mods-panel" / "menu.png"))
        c.call("mp_button", label="Mods")  # opens the card
        time.sleep(1)
        winshot.capture_png(win, str(qc.RUNS / "mods-panel" / "main.png"))
        page("Options", "options")
        page("Multiplayer options", "options-multiplayer")
        page("Back", "back")
        buttons = page("Mods", "mods-off")
        off = next((b for b in buttons if b.startswith("[OFF] HelloCarrots")), None)
        ok &= _check(off is not None, "a new mod is listed, and off")
        page(off or "", "mods-on")
        s = c.call("state")
        ok &= _check(s["mods"][0]["on"] and not s["mods"][0]["loaded"] and s["mods_restart"], "turned on: waits for a restart")
        qc.kill_all()
        time.sleep(2)

        hp, h = start("host", HOST_CTRL, "mods-host")
        ok &= _check(h.call("state")["mods"][0]["loaded"], "host: the mod is loaded after the restart")
        log = next((qc.RUNS / "mods-host").glob("qcmp-*.log"))
        ok &= _check("hello from a mod" in log.read_text(encoding="utf-8", errors="replace"), "host: the mod ran")

        saved = state.read_bytes()
        state.unlink()
        cp, c = start("client", CLIENT_CTRL, "mods-client", extra_env={"QCMP_JOIN": "0"})
        clog = next((qc.RUNS / "mods-client").glob("qcmp-*.log"))
        ok &= _check(_wait(lambda: "turned away: Your mods don't match" in clog.read_text(encoding="utf-8", errors="replace"), 15),
                     "client without the mod: turned away with the reason")
        _log(f"client panel: {(c.call('state').get('mp') or {}).get('panel_status')!r}")
        ok &= _check(_peer(h.call("state"), 1) is None, "host: that player isn't in the game")
        winshot.capture_png(winshot.main_window(cp.pid), str(qc.RUNS / "mods-client" / "refused.png"))
        cp.kill()
        cp.wait(10)
        c.sock.close()
        time.sleep(2)

        state.write_bytes(saved)
        cp, c = start("client", CLIENT_CTRL, "mods-client2", extra_env={"QCMP_JOIN": "0"})
        ok &= _check(bool(_wait(lambda: _peer(h.call("state"), 1), 20)), "client with the same mod: let in")
    except Exception as e:  # noqa: BLE001
        _log(f"FAIL: {e!r}")
        ok = False
    finally:
        if not keep:
            qc.kill_all()
            time.sleep(1)
            for f in (folder / src.name, state):
                f.unlink(missing_ok=True)
            shutil.rmtree(folder / ".cache", ignore_errors=True)
    _log("PASS" if ok else "FAIL")
    return ok
