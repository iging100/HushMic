# -*- coding: utf-8 -*-
"""HushMic - background noise blocker for any microphone on Windows.

License: GPL-3.0-or-later.

How it works:
- Equalizer APO (installed by our installer) runs filters directly on the microphone in Windows,
  so every app (Discord, Zoom, OBS...) hears the cleaned voice.
- This app writes the filter file HushMic.txt into Equalizer APO's config folder and makes
  config.txt include it. Equalizer APO applies every change immediately.
- Plugins (in <install dir>/plugins): RNNoise (rnnoise_stereo.dll, AI noise suppression, GPL-3.0,
  github.com/werman/noise-suppression-for-voice).

Command line:
  HushMic.exe            open the window (or show the running one)
  HushMic.exe --tray     start hidden next to the clock (used at Windows start)
  HushMic.exe --register [guid]  (admin) connect Equalizer APO to the chosen microphone, restart audio
  HushMic.exe --fix guid         (admin) connect it and set the microphone to 48000 Hz, restart audio
  HushMic.exe --cleanup  remove our filter file and config.txt line (used by the uninstaller)
  HushMic.exe --write    write the filter file from the saved settings and print it
"""
import ctypes
import os
import queue
import socket
import subprocess
import sys
import tempfile
import threading
import time
import updater
from texts import LANG_NAMES, RTL_LANGS, TEXTS

from ui_widgets import make_ui
from config import DEFAULT_LEVEL, MIC_VOL_DEFAULT, CUSTOM_DEFAULT, CUSTOM_RANGE, APP_NAME, DATA_DIR, DONATE_URL, ERROR_LOG, FROZEN, LEVELS, MUTEX_NAME, REPO, RES_DIR, SETTINGS_FILE, SINGLE_PORT, UPDATE_DIR, VERSION
from autostart import get_autostart, run_elevated, set_autostart
from eapo import install_eapo, restart_audio, uninstall, unload
from filters import build_filters, cleanup, write_filters
from mics import find_mic, mic_endpoints, mic_volume, mic_opens, mic_status, read_rate_keys, register, target_endpoint, write_rate_keys
from settings import load_settings, save_settings
from theme import PALETTES, taskbar_is_light
from tray import tray_image


# ---------------------------------------------------------------- updates

def check_update():
    """Returns dict(version, notes, url, sha256) if a newer release exists on GitHub, else None."""
    return updater.check_update(REPO, VERSION)


def download_and_install(url, sha256):
    """Download and check the installer (see updater.py), then start it: it restarts the app."""
    path = updater.download(url, sha256, UPDATE_DIR)
    os.startfile(path, arguments="/SILENT /SUPPRESSMSGBOXES /NORESTART")


def run_app(start_hidden):
    import tkinter as tk
    from tkinter import ttk, messagebox
    import numpy as np
    import sounddevice as sd

    updater.clean_download(UPDATE_DIR)   # an installer left from the last update (fails safely while it still runs)
    updater.clean_download(os.path.join(tempfile.gettempdir(), "HushMic-update"))   # where older versions put it

    # single instance: if already running, ask it to show its window
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        srv.bind(("127.0.0.1", SINGLE_PORT))
        srv.listen(2)
    except OSError:
        try:
            with socket.create_connection(("127.0.0.1", SINGLE_PORT), timeout=3) as c:
                c.sendall(b"show")
        except OSError:
            pass
        return
    ctypes.windll.kernel32.CreateMutexW(None, False, MUTEX_NAME)
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("HushMic.app")
    except Exception:  # noqa: BLE001
        pass

    s = load_settings()
    first_run = not os.path.exists(SETTINGS_FILE)
    events = queue.Queue()          # work coming from other threads, handled in the window's thread
    st = dict(frm=None, visible=False, stream=None, peak=0.0, mic=None, tray=None, hidden_note=False,
              status="", fix_btn=None, testing=False)

    def listen():
        while True:
            try:
                c, _ = srv.accept()
                with c:
                    if c.recv(16) == b"show":
                        events.put(("show",))
            except OSError:
                return
    threading.Thread(target=listen, daemon=True).start()

    root = tk.Tk()
    try:
        root.iconbitmap(default=os.path.join(RES_DIR, "icon.ico"))
    except tk.TclError:
        pass
    root.resizable(False, False)
    root.option_add("*Font", ("Segoe UI", 11))
    P = dict(PALETTES["light"])
    style = ttk.Style(root)

    imgs = {}
    try:
        from PIL import Image, ImageDraw, ImageTk
    except Exception:  # noqa: BLE001
        Image = ImageDraw = ImageTk = None

    small = ("Segoe UI", 10)
    body = ("Segoe UI", 11)
    CARD_W = 430        # width of the boxes; text inside wraps at TEXT_W
    TEXT_W = CARD_W - 40

    def t():
        return TEXTS[s["lang"]]

    # the drawing helpers (rounded shapes, switches, cards, window frame colors) are in ui_widgets.py
    W = make_ui(tk, root, P, s, t, style, Image, ImageDraw, ImageTk, small, body, CARD_W, TEXT_W)
    donate_img, paint_frame, round_corners, apply_theme, tk_bg, he_lines, text_label, card, setting_row, segments, chip, big_button, slider = (
        W.donate_img, W.paint_frame, W.round_corners, W.apply_theme, W.tk_bg, W.he_lines, W.text_label, W.card, W.setting_row, W.segments, W.chip, W.big_button, W.slider)
    power_button, logo_image = W.power_button, W.logo_image

    # ---- donate button picture (drawn 4x bigger, then scaled down)
    apply_theme()

    bold = ("Segoe UI", 11, "bold")
    status = tk.StringVar(value="")
    micvar = tk.StringVar(value="")

    def notify(msg):
        if st["tray"] is not None:
            try:
                st["tray"].notify(msg, APP_NAME)
            except Exception:  # noqa: BLE001
                pass

    def set_status(msg, error=False):
        status.set(msg)
        lbl = st.get("status_lbl")
        if lbl is not None and lbl.winfo_exists():
            lbl.config(fg=P["err"] if error else P["ok"])

    def apply_now():
        """Save the settings first (always), then write the filter file. A locked filter file must not lose the settings."""
        ok = True
        try:
            save_settings(s)
        except OSError:
            ok = False
        try:
            write_filters(s)
        except OSError:
            ok = False
        if ok:
            set_status("")
        else:
            set_status(t()["save_err"], error=True)
        show_state()
        update_tray()
        if st["tray"] is not None:
            st["tray"].update_menu()

    def tray_state():
        """'paused' when the user switched blocking off, 'bad' when it is on but the microphone setup is broken."""
        if not s["enabled"]:
            return "paused"
        if st["mic"] not in (None, "ok"):
            return "bad"
        return "ok"

    def update_tray():
        """Icon next to the clock: color and badge + hover text follow the real state. Only redraws on a change."""
        tray = st.get("tray")
        if tray is None:
            return
        key = (tray_state(), taskbar_is_light(), s["lang"])
        if key == st.get("tray_key"):
            return
        st["tray_key"] = key
        try:
            tray.icon = tray_image(key[0], key[1])
            tray.title = t()["tray_" + {"ok": "ok", "paused": "paused", "bad": "bad"}[key[0]]]
        except Exception:  # noqa: BLE001
            pass

    def show_state():
        """The line under the main switch: green when on, red when off."""
        lbl = st.get("state_lbl")
        if lbl is None or not lbl.winfo_exists():
            return
        if s["enabled"]:
            if s["level"] == DEFAULT_LEVEL:   # the recommended level needs no name: just "On"
                lbl.config(text="\u25CF " + t()["on_plain"], fg=P["on_fg"])
            else:
                lvl = t()["levels"][s["level"]][0]
                lbl.config(text="\u25CF " + t()["on"].format(level=lvl).rstrip(" \u2713"), fg=P["on_fg"])
        else:
            lbl.config(text="\u25CF " + t()["off"], fg=P["off_fg"])
        sw = st.get("main_sw")
        if sw is not None and sw.winfo_exists():
            sw.set(s["enabled"])
        for cv in [st.get("seg")] + st.get("redraws", []):   # strips and sliders turn grey when blocking is off
            if cv is not None and cv.winfo_exists():
                cv.redraw()

    # ---- level meter (only while the window is visible)
    def meter_start():
        if st["stream"] is not None or st["testing"]:
            return
        try:
            dev = find_mic(sd)
            if dev is None:
                return

            def cb(indata, frames, ti, stt):
                p = float(np.max(np.abs(indata))) if frames else 0.0
                st["peak"] = max(p, st["peak"])
            st["stream"] = sd.InputStream(device=dev, channels=1, samplerate=48000, blocksize=1024, callback=cb)
            st["stream"].start()
        except Exception:  # noqa: BLE001
            st["stream"] = None

    def meter_stop():
        if st["stream"] is not None:
            try:
                st["stream"].stop()
                st["stream"].close()
            except Exception:  # noqa: BLE001
                pass
            st["stream"] = None

    def monitor_stop():
        """Stop hearing yourself live (the window is hidden, or the switch was turned off)."""
        m = st.get("monitor")
        if m is None:
            return
        try:
            m.stop()
            m.close()
        except Exception:  # noqa: BLE001
            pass
        st["monitor"] = None
        st["testing"] = False
        sw = st.get("mon_sw")
        if sw is not None and sw.winfo_exists():
            sw.set(False)

    def meter_tick():
        cv = st.get("meter")
        if cv is not None and cv.winfo_exists():
            p = st["peak"]
            st["peak"] = p * 0.6
            db = 20 * np.log10(p + 1e-9)
            frac = min(max((db + 60) / 60, 0), 1)
            w = int(cv.winfo_width() * frac)
            color = P["ok"] if db < -12 else ("#d90" if db < -3 else P["err"])
            if s["lang"] in RTL_LANGS:
                cv.coords("bar", cv.winfo_width() - w, 0, cv.winfo_width(), 8)
            else:
                cv.coords("bar", 0, 0, w, 8)
            cv.itemconfig("bar", fill=color)
        root.after(60, meter_tick)

    # ---- microphone state (every 3 s)
    def refresh_mic(rebuild=False):
        """Read which microphone HushMic works on and its state. When the microphone changed (another
        one chosen, or Windows' main microphone changed in automatic mode) point the filters at it."""
        old_state, old_ep = st["mic"], st.get("ep")
        new, ep = mic_status(s)
        if s.get("mic") and ep and ep["guid"].lower() != s["mic"].lower():
            s["mic"] = ep["guid"]   # Windows gave the chosen microphone a new entry: remember the new one
            save_settings(s)
        moved = (old_ep or {}).get("guid") != (ep or {}).get("guid")
        st["mic"], st["ep"] = new, ep
        if new == "ok" or moved:
            st["manual"] = False   # the by-hand instructions were for an earlier problem or another microphone
        if old_state is not None and new != old_state and not moved:
            if new == "missing":
                notify(t()["n_gone"])
                meter_stop()
            elif old_state == "missing":
                notify(t()["n_back"])
                if st["visible"]:
                    root.after(1500, meter_start)
        if old_state is not None and (new == "fx") != (old_state == "fx"):
            rebuild = True   # the button under the microphone changes ("open sound settings" for this one)
        if moved or rebuild:
            meter_stop()
            apply_now()
            if st["frm"] is not None:
                build()
            if st["visible"]:
                root.after(500, meter_start)
        show_mic()
        update_tray()

    def mic_tick():
        if not st.get("fixing"):
            refresh_mic()
        root.after(3000, mic_tick)

    def show_mic():
        m, ep = st["mic"], st.get("ep")
        name = ep["name"] if ep else ""
        top = {"missing": t()["mic_missing"].format(name=name) if ep else t()["mic_none"],
               "no_eapo": t()["no_eapo"]}.get(m, "")
        fixing = st.get("fixing")
        need_fix = m in ("unreg", "rate", "fx") or fixing
        rate_text = t()["rate_manual"] if st.get("manual") else t()["rate_warn"]
        if st.get("manual"):   # the automatic fix did not work: tell the user how to do it by hand
            fx_text = t()["fx_pick"] if (ep or {}).get("pick") else t()["fx_on"]
        else:
            fx_text = t()["fx_auto"]
        why = t()["fixing"] if fixing else {"unreg": t()["mic_unreg"], "fx": fx_text,
                                            "rate": rate_text.format(r=(ep or {}).get("rate") or "?")}.get(m, "")
        he = s["lang"] in RTL_LANGS
        micvar.set(he_lines(top, small, CARD_W - 20) if he and top else top)
        lbl, anchor = st.get("mic_lbl"), st.get("mic_anchor")
        if lbl is not None and lbl.winfo_exists():
            if top:
                lbl.pack(anchor=st["side"], pady=(0, 6), before=anchor)
            else:
                lbl.pack_forget()
        box, fl, b = st.get("fix_box"), st.get("fix_lbl"), st.get("fix_btn")
        if box is not None and box.winfo_exists():
            if need_fix:
                fl.config(text=he_lines(why, small, TEXT_W) if he else why,
                          wraplength=0 if he else TEXT_W, justify="right" if he else "left")
                b.set_enabled(not fixing)
                box.pack(fill="x")
            else:
                box.pack_forget()

    def fix_mic():
        ep = st.get("ep")
        if ep is None:
            return
        if st["mic"] == "fx" and st.get("manual"):   # our fix did not work on this PC: open this microphone's page in Windows' settings
            try:
                os.startfile("ms-settings:sound-properties?endpointId={0.0.1.00000000}." + ep["guid"])
            except OSError:
                subprocess.Popen(["control", "mmsys.cpl,,1"], creationflags=0x08000000)
            return
        if st.get("manual") and st["mic"] == "rate":   # our fix did not work on this PC: Windows' own settings
            subprocess.Popen(["control", "mmsys.cpl,,1"], creationflags=0x08000000)
            return
        st["fixing"] = True
        show_mic()

        def work():
            code = run_elevated(f"--fix {ep['guid']}")
            events.put(("fixed", code))
        threading.Thread(target=work, daemon=True).start()

    # ---- updates
    def update_check(manual):
        def work():
            try:
                events.put(("update", check_update(), manual, None))
            except Exception as e:  # noqa: BLE001
                events.put(("update", None, manual, e))
        threading.Thread(target=work, daemon=True).start()

    def on_update(info, manual, err):
        if err is not None:
            if manual:
                messagebox.showinfo(APP_NAME, t()["upd_fail"].format(e=err))
            return
        if info is None:
            if manual:
                messagebox.showinfo(APP_NAME, t()["upd_none"])
            return
        if not manual and s.get("skip_version") == info["version"]:
            return
        if not st["visible"]:
            notify(t()["n_update"].format(v=info["version"]))
            show()
        dlg = tk.Toplevel(root)
        dlg.title(t()["upd_title"])
        dlg.resizable(False, False)
        dlg.transient(root)
        dlg.configure(bg=tk_bg())
        paint_frame(dlg)
        side = "e" if s["lang"] in RTL_LANGS else "w"
        f = ttk.Frame(dlg, padding=16)
        f.pack(fill="both")
        ttk.Label(f, text=t()["upd_text"].format(v=info["version"], cur=VERSION), font=bold).pack(anchor=side)
        if info["notes"]:
            ttk.Label(f, text=info["notes"][:1500], font=small, wraplength=420,
                      justify="right" if s["lang"] in RTL_LANGS else "left").pack(anchor=side, pady=(8, 0))
        msg = tk.StringVar(value="")
        ttk.Label(f, textvariable=msg, foreground=P["ok"]).pack(anchor=side, pady=(8, 0))
        row = ttk.Frame(f)
        row.pack(anchor=side, pady=(10, 0))

        def enable_buttons():
            for w in row.winfo_children():
                if w.winfo_exists():
                    w.config(state="normal")

        def go():
            msg.set(t()["upd_dl"])
            for w in row.winfo_children():
                w.config(state="disabled")

            def work():
                try:
                    download_and_install(info["url"], info.get("sha256", ""))
                    events.put(("quit",))
                except updater.UpdateVerifyError:
                    events.put(("msg", msg, t()["upd_unsafe"], enable_buttons))
                except Exception as e:  # noqa: BLE001
                    events.put(("msg", msg, t()["upd_fail"].format(e=e), enable_buttons))
            threading.Thread(target=work, daemon=True).start()

        def later():
            s["skip_version"] = info["version"]
            save_settings(s)
            dlg.destroy()
        ttk.Button(row, text=t()["upd_now"], command=go).pack(side="right" if s["lang"] in RTL_LANGS else "left")
        ttk.Button(row, text=t()["later"], command=later).pack(side="right" if s["lang"] in RTL_LANGS else "left",
                                                               padx=8)

    def daily_update():
        update_check(False)
        root.after(24 * 3600 * 1000, daily_update)

    # ---- tips

    def show_tips():
        dlg = tk.Toplevel(root)
        dlg.title(t()["tips_title"])
        dlg.resizable(False, False)
        dlg.transient(root)
        dlg.configure(bg=tk_bg())
        paint_frame(dlg)
        rtl = s["lang"] in RTL_LANGS
        f = tk.Frame(dlg, bg=P["bg"], padx=16, pady=16)
        f.pack(fill="both")
        a = "e" if rtl else "w"
        for tip in t()["tips_text"]:
            text_label(f, "• " + tip, body, 460, bg=P["bg"], fg=P["fg"]).pack(anchor=a, pady=3)
        tk.Frame(f, bg=P["border"], height=1).pack(fill="x", pady=8)
        text_label(f, t()["credits"], small, 460, bg=P["bg"], fg=P["muted"]).pack(anchor=a)
        tk.Label(f, text=t()["version"].format(v=VERSION), font=small, bg=P["bg"], fg=P["muted"]).pack(anchor=a)
        tk.Label(f, text=f"github.com/{REPO}", font=small, bg=P["bg"], fg=P["link"]).pack(anchor=a)

    # ---- window
    def toggle_more():
        """Open or close the second screen next to the main one. In a right-to-left language the window grows
        to the left, so the main screen stays where it was."""
        on = not st.get("more", False)
        st["more"] = on
        rtl = s["lang"] in RTL_LANGS
        near = "right" if rtl else "left"
        root.update_idletasks()
        old_w, x, y = root.winfo_width(), root.winfo_x(), root.winfo_y()
        edge = st.pop("more_edge", None) if not on else None   # right edge the window had before it opened
        root.geometry("")
        if on:
            st["secp"].pack(side=near, fill="y")
        else:
            st["secp"].pack_forget()
        root.update_idletasks()
        new_w = root.winfo_reqwidth()
        nx = x - (new_w - old_w) if rtl else x
        if on and rtl:
            st["more_edge"] = x + old_w
        if edge is not None and rtl and x == st.get("more_x"):   # not moved meanwhile: back to the exact old spot
            nx = edge - new_w
        nx = max(0, min(nx, root.winfo_screenwidth() - new_w))
        st["more_x"] = nx
        # set the size and place at once, then go back to "size follows the content" (the sliders change it later)
        root.geometry(f"{new_w}x{root.winfo_reqheight()}+{nx}+{y}")
        root.after(30, lambda: root.geometry(""))
        root.after(80, align_cards)

    def align_cards():
        """Line up the bottom of the last card of both screens (the shorter one grows a little)."""
        pair = st.get("align_pair") or [None, None]
        cards = [c for c in pair if c is not None and c.winfo_exists()]
        if len(cards) != 2:
            return
        both = st.get("more") and st["secp"].winfo_ismapped()
        root.update_idletasks()
        base = [c.winfo_rooty() + c.winfo_height() - c.__dict__.get("_extra", 0) for c in cards]
        for c, b in zip(cards, base):
            extra = (max(base) - b) if both else 0
            if c.__dict__.get("_extra", 0) != extra:
                c.__dict__["_extra"] = extra
                c.redraw()

    def build():
        # the new window content is made out of sight and swapped in at the end, so the window does not
        # stretch and flicker while it is being made (seen when switching language)
        old = st["frm"]
        rtl = s["lang"] in RTL_LANGS
        side = "e" if rtl else "w"
        just = "right" if rtl else "left"
        near, far = ("right", "left") if rtl else ("left", "right")
        st["side"] = side
        root.title(t()["title"])
        frm = tk.Frame(root, bg=P["bg"])
        st["frm"] = frm
        # two screens side by side: the main one and the second one (only when opened from the logo)
        mainp = tk.Frame(frm, bg=P["bg"], padx=10, pady=6)
        secp = tk.Frame(frm, bg=P["bg"], padx=10, pady=6)
        st["secp"] = secp
        mainp.pack(side=near, fill="y")
        if st.get("more"):
            secp.pack(side=near, fill="y")
        bottom_main = tk.Frame(mainp, bg=P["bg"])   # the bottom links are packed first, so they stay at the bottom
        bottom_main.pack(side="bottom", fill="x")

        def switch_lang(lang):
            if lang == s["lang"]:
                return
            s["lang"] = lang
            save_settings(s)
            build()
            apply_now()
            show_mic()

        def switch_theme(_cv=None):
            s["theme"] = "light" if s["theme"] == "dark" else "dark"
            save_settings(s)
            apply_theme()
            build()
            apply_now()
            show_mic()

        # -- top: round icon | language and theme
        top = tk.Frame(mainp, bg=P["bg"])
        top.pack(fill="x", pady=(0, 8))
        brand = tk.Frame(top, bg=P["bg"])
        brand.pack(side=near)
        if "logo" not in imgs:
            try:
                imgs["logo"] = logo_image(os.path.join(RES_DIR, "icon.png"), 34)
            except Exception:  # noqa: BLE001
                imgs["logo"] = None
        # a rounded button (same look as the language and theme buttons) opens and closes the second screen
        def more_inside(cv, w, h):
            cv.create_text(w / 2, h / 2, text=t()["more"], font=small, fill=P["fg"])
        mw_ = int(root.tk.call("font", "measure", small, t()["more"])) + 32
        chip(brand, more_inside, mw_, lambda cv: toggle_more(), "", H=34).pack(side=near)

        def globe(cv, w, h):
            x, y, r = (w - 18, h / 2, 6) if rtl else (14, h / 2, 6)
            c = P["fg"]
            cv.create_oval(x - r, y - r, x + r, y + r, outline=c)
            cv.create_oval(x - r / 2.4, y - r, x + r / 2.4, y + r, outline=c)
            cv.create_line(x - r, y, x + r, y, fill=c)
            tx = w - 32 if rtl else 26
            cv.create_text(tx, h / 2, text=s["lang"].upper() + " ▾", font=("Segoe UI", 11, "bold"),
                           fill=c, anchor="e" if rtl else "w")

        def pick_list(cv, items, current, on_pick):
            """Small rounded list under a button. items: (key, text). Click outside or Esc closes it."""
            old = st.get("pop")
            if old is not None and old.winfo_exists():
                old.destroy()
                return
            if time.time() - st.get("pop_closed", 0) < 0.3:   # the click that closed it
                return
            pop = tk.Toplevel(root)
            pop.overrideredirect(True)
            pop.attributes("-topmost", True)
            pop.configure(bg=P["card"])
            st["pop"] = pop
            box = tk.Frame(pop, bg=P["card"], padx=4, pady=4)
            box.pack(fill="both", expand=True)

            def close(_e=None):
                if pop.winfo_exists():
                    st["pop_closed"] = time.time()
                    pop.destroy()

            def pick(key):
                close()
                on_pick(key)
            for key, name in items:
                cur = key == current
                row = tk.Frame(box, bg=P["card"], cursor="hand2")
                row.pack(fill="x")
                mark = tk.Label(row, text="✓" if cur else "", width=2, font=("Segoe UI", 11, "bold"),
                                bg=P["card"], fg=P["accent"])
                lab = tk.Label(row, text=name, font=("Segoe UI", 10, "bold" if cur else "normal"),
                               bg=P["card"], fg=P["fg"], anchor=side, pady=5)
                mark.pack(side=near, padx=(0, 4) if not rtl else (4, 0))
                lab.pack(side=near, fill="x", expand=True, padx=(0, 10) if not rtl else (10, 0))
                parts = (row, mark, lab)
                for wdg in parts:
                    wdg.bind("<Enter>", lambda e, p=parts: [x.config(bg=P["track"]) for x in p])
                    wdg.bind("<Leave>", lambda e, p=parts: [x.config(bg=P["card"]) for x in p])
                    wdg.bind("<Button-1>", lambda e, k=key: pick(k))
            pop.update_idletasks()
            w = max(pop.winfo_reqwidth(), 140)
            # line up with the button's outer edge (left in Hebrew, right in English)
            left_edge = cv.winfo_rootx() + cv.winfo_width() / 2 < root.winfo_rootx() + root.winfo_width() / 2
            x = cv.winfo_rootx() if left_edge else cv.winfo_rootx() + cv.winfo_width() - w
            pop.geometry(f"{w}x{pop.winfo_reqheight()}+{int(x)}+{cv.winfo_rooty() + cv.winfo_height() + 4}")
            round_corners(pop)
            pop.bind("<Escape>", close)

            def lost(_e=None):
                if not pop.winfo_exists():
                    return
                f = pop.focus_get()
                if f is None or not str(f).startswith(str(pop)):
                    close()
            pop.bind("<FocusOut>", lambda e: pop.after(60, lost))
            pop.focus_force()

        def lang_menu(cv):
            pick_list(cv, list(LANG_NAMES.items()), s["lang"], switch_lang)

        def mic_menu(cv):
            items = [("", t()["mic_auto"])]
            items += [(e["guid"], e["name"]) for e in mic_endpoints() if e["active"]]
            pick_list(cv, items, s["mic"], choose_mic)

        def theme_icon(cv, w, h):
            cv.create_text(w / 2, h / 2, text="☀" if s["theme"] == "dark" else "☾",
                           font=("Segoe UI Symbol", 14), fill=P["fg"])

        chips = tk.Frame(top, bg=P["bg"])
        chips.pack(side=far)
        chip(chips, theme_icon, 38, switch_theme, t()["theme_light" if s["theme"] == "dark" else "theme_dark"], H=34).pack(
            side=far)
        chip(chips, globe, 80, lang_menu, "", H=34).pack(side=far, padx=6)

        def open_donate(_e=None):
            try:
                os.startfile(DONATE_URL)   # the default browser, like the other links
            except Exception:  # noqa: BLE001
                import webbrowser
                webbrowser.open(DONATE_URL)

        def choose_mic(guid):
            if guid == s["mic"]:
                return
            s["mic"] = guid
            save_settings(s)
            refresh_mic(rebuild=True)
            if st["mic"] in ("unreg", "rate"):
                fix_mic()   # attach to it right away (Windows asks for approval once)

        # -- microphone state (only when something needs attention)
        st["mic_lbl"] = tk.Label(mainp, textvariable=micvar, font=small, bg=P["bg"], fg=P["warn"],
                                 justify=just, wraplength=0 if rtl else CARD_W)
        st["mic_anchor"] = tk.Frame(mainp, bg=P["bg"], height=0)
        st["mic_anchor"].pack(fill="x")

        # -- main switch: the wide button, its name and the state line under it
        def on_toggle(v):
            s["enabled"] = v
            apply_now()
        st["main_sw"] = power_button(mainp, s["enabled"], on_toggle)
        st["main_sw"].pack(pady=(0, 0))
        tk.Label(mainp, text=t()["enable"], font=("Segoe UI", 12, "bold"), bg=P["bg"], fg=P["fg"]).pack(pady=(0, 0))
        st["state_lbl"] = tk.Label(mainp, text="", font=small, bg=P["bg"], fg=P["on_fg"])
        st["state_lbl"].pack(pady=(0, 8))

        # microphone: which one HushMic works on (automatic = Windows' main microphone)
        c1 = card(mainp)
        mrow = tk.Frame(c1, bg=P["card"])
        mrow.pack(fill="x")
        tk.Label(mrow, text=t()["mic_title_auto" if not s["mic"] else "mic_title"], font=body, bg=P["card"],
                 fg=P["fg"]).pack(side=near)
        ep = st.get("ep")
        mic_text = (ep["name"] if ep else t()["mic_none"])
        if len(mic_text) > 26:
            mic_text = mic_text[:25] + "…"
        mfont = ("Segoe UI", 10)

        def mic_inside(cv, w, h):
            cv.create_text(w / 2, h / 2, text=mic_text + "  ▾", font=mfont, fill=P["fg"])
        mw = int(root.tk.call("font", "measure", mfont, mic_text + "  ▾")) + 24
        chip(mrow, mic_inside, mw, mic_menu, "").pack(side=far)
        # microphone volume: Windows' own recording level of this microphone
        mv = mic_volume(ep["guid"]) if ep else None
        if mv is not None:
            vrow = tk.Frame(c1, bg=P["card"])
            vrow.pack(fill="x", pady=(8, 0))
            tk.Label(vrow, text=t()["mic_vol"], font=body, bg=P["card"], fg=P["fg"]).pack(side=near)
            vval = tk.Label(vrow, text="%d%%" % mv, font=("Segoe UI", 11, "bold"), bg=P["card"], fg=P["fg"])
            vval.pack(side=far)
            vjob = {"id": None}

            def vol_moved(v):
                vval.config(text="%d%%" % v)
                if vjob["id"] is not None:
                    root.after_cancel(vjob["id"])
                vjob["id"] = root.after(60, lambda: mic_volume(ep["guid"], v))
            vsl = slider(c1, mv, vol_moved, 0, 100, always=True)
            vsl.pack(fill="x", pady=(2, 0))

            def vol_reset(_cv=None):
                vsl.set(MIC_VOL_DEFAULT)
                vol_moved(MIC_VOL_DEFAULT)

            def reset_inside(cv, w, h):
                cv.create_text(w / 2, h / 2, text=t()["vol_reset"], font=small, fill=P["fg"])
            rsw = int(root.tk.call("font", "measure", small, t()["vol_reset"])) + 22
            chip(vrow, reset_inside, rsw, vol_reset, "", H=28).pack(side=near, padx=10)
        # only when needed: why the microphone needs fixing, and the button that fixes it
        fixbox = tk.Frame(c1, bg=P["card"])
        st["fix_box"] = fixbox
        st["fix_lbl"] = tk.Label(fixbox, text="", font=small, bg=P["card"], fg=P["warn"])
        st["fix_lbl"].pack(anchor=side, pady=(8, 6))
        manual = st.get("manual") and st["mic"] in ("rate", "fx")
        fix_text = t()["open_sound"] if manual else t()["fix_rate"] if st["mic"] == "rate" else t()["fix"]
        fw = int(root.tk.call("font", "measure", ("Segoe UI", 11, "bold"), fix_text)) + 48
        st["fix_btn"] = big_button(fixbox, fix_text, fix_mic, width=fw, dot=False)
        st["fix_btn"].pack(anchor=side)

        # -- second screen: title and close button, then blocking strength
        head2 = tk.Frame(secp, bg=P["bg"])
        head2.pack(fill="x", pady=(0, 8))
        tk.Label(head2, text=t()["more"], font=("Segoe UI", 12, "bold"), bg=P["bg"], fg=P["fg"]).pack(side=near, padx=4)

        def close_inside(cv, w, h):
            cv.create_text(w / 2, h / 2, text=t()["more_close"], font=small, fill=P["fg"])
        cw = int(root.tk.call("font", "measure", small, t()["more_close"])) + 24
        chip(head2, close_inside, cw, lambda cv: toggle_more(), "", H=34).pack(side=far)

        c2 = card(secp)
        tk.Label(c2, text=t()["level_title"].rstrip(":"), font=("Segoe UI", 11, "bold"), bg=P["card"],
                 fg=P["muted"]).pack(anchor=side, pady=(0, 8))
        desc = tk.Label(c2, text="", font=small, bg=P["card"], fg=P["muted"], wraplength=TEXT_W, justify=just)

        wrap = tk.Frame(c2, bg=P["card"])   # clips the sliders while they slide open
        cust = tk.Frame(wrap, bg=P["card"])   # the three sliders: shown only for the "custom" level
        cust.pack(fill="x", side="top")
        slide = {"job": None}

        def give_back(px):
            """While the sliders open, the stretched last card shrinks by the same amount, so the window
            itself does not grow on every step (that made the slide stutter)."""
            c = (st.get("align_pair") or [None])[0]
            if c is not None and c.winfo_exists() and slide.get("extra0"):
                extra = max(0, slide["extra0"] - px)
                if c.__dict__.get("_extra", 0) != extra:
                    c.__dict__["_extra"] = extra
                    c.redraw()

        def slide_open(t0=None, ms=300.0):
            if not wrap.winfo_exists():   # the window was rebuilt (language / theme) during the slide
                return
            now = time.perf_counter()
            t0 = now if t0 is None else t0
            full = cust.winfo_reqheight()
            p = min(1.0, (now - t0) * 1000 / ms)   # by the clock, so a slow PC still ends on time
            if p >= 1 or full < 2:
                wrap.pack_propagate(True)
                wrap.config(height=0)
                slide["job"] = None
                root.after(30, align_cards)
                return
            e = 1 - (1 - p) ** 3   # ease-out: fast start, soft landing
            wrap.config(height=max(1, int(full * e)))
            give_back(int(full * e))
            slide["job"] = root.after(15, lambda: slide_open(t0, ms))

        def show_cust(animate=False):
            if slide["job"] is not None:
                root.after_cancel(slide["job"])
                slide["job"] = None
            if s["level"] == "custom":   # the sliders replace the short description
                desc.pack_forget()
                if animate:
                    c = (st.get("align_pair") or [None])[0]
                    slide["extra0"] = c.__dict__.get("_extra", 0) if c is not None else 0
                    wrap.pack_propagate(False)
                    wrap.config(height=1)
                    wrap.pack(fill="x")
                    slide_open()
                else:
                    wrap.pack_propagate(True)
                    wrap.pack(fill="x")
            else:
                wrap.pack_forget()
                desc.pack(anchor=side, pady=(8, 0))
            root.after(80, align_cards)

        def choose(key):
            changed = s["level"] != key
            s["level"] = key
            desc.config(text=t()["levels"][key][1])
            show_cust(animate=changed)   # a second click on the chosen option does not slide again
            apply_now()
        seg = segments(c2, list(LEVELS), choose, recommend=None)
        seg.pack(fill="x")
        desc.config(text=t()["levels"][s["level"]][1])
        st["seg"] = seg
        st["redraws"] = []

        # -- sliders of the "custom" level (plugin units: threshold 1/100, periods 10 ms)
        apply_job = st["apply_job"] = {"id": None}

        def apply_later():
            if apply_job["id"] is not None:
                root.after_cancel(apply_job["id"])
            apply_job["id"] = root.after(250, apply_now)   # while dragging, write the filter file once the hand rests

        ctrls = []

        def add_slider(key, title, hint, fmt):
            top = tk.Frame(cust, bg=P["card"])
            top.pack(fill="x", pady=(8, 0))
            tk.Label(top, text=title, font=body, bg=P["card"], fg=P["fg"]).pack(side=near)
            val = tk.Label(top, text=fmt(s[key]), font=("Segoe UI", 11, "bold"), bg=P["card"], fg=P["fg"])
            val.pack(side=far)

            def moved(v):
                s[key] = v
                val.config(text=fmt(v))
                apply_later()
            lo, hi = CUSTOM_RANGE[key]
            sl = slider(cust, s[key], moved, lo, hi)
            sl.pack(fill="x", pady=(2, 0))
            st["redraws"].append(sl)
            ctrls.append((key, sl, val, fmt))

        add_slider("thr", t()["sl_thr"], t()["sl_thr_hint"], lambda v: "%.2f" % (v / 100))
        add_slider("grace", t()["sl_grace"], t()["sl_grace_hint"], lambda v: "%d ms" % (v * 10))
        add_slider("retro", t()["sl_retro"], t()["sl_retro_hint"], lambda v: "%d ms" % (v * 10))

        def reset_custom():
            for key, sl, val, fmt in ctrls:
                s[key] = CUSTOM_DEFAULT[key]
                sl.set(s[key])
                val.config(text=fmt(s[key]))
            apply_now()
        rw = int(root.tk.call("font", "measure", ("Segoe UI", 11, "bold"), t()["sl_reset"])) + 40
        big_button(cust, t()["sl_reset"], reset_custom, width=rw, dot=False, small_size=True).pack(
            anchor=side, pady=(8, 2))
        show_cust()

        # -- studio sound (podcast-style EQ)
        c2b = card(mainp)

        def set_studio(on):
            s["studio"] = bool(on)
            apply_now()
        setting_row(c2b, t()["studio"], t()["studio_hint"], s["studio"], set_studio)

        # -- start with Windows
        c3 = card(mainp)
        setting_row(c3, t()["autostart"], None, get_autostart(), set_autostart, recommended=True)

        # -- level meter and test
        c4 = card(secp)
        st["align_pair"] = [c4.master, None]   # last card of each screen: their bottoms are lined up
        tk.Label(c4, text=t()["meter"].rstrip(":"), font=("Segoe UI", 11, "bold"), bg=P["card"],
                 fg=P["muted"]).pack(anchor=side)
        text_label(c4, t()["test_hint"], small, TEXT_W, bg=P["card"], fg=P["muted"]).pack(anchor=side, pady=(2, 0))
        cv = tk.Canvas(c4, width=TEXT_W, height=8, bg=P["track"], highlightthickness=0, bd=0)
        cv.pack(fill="x", pady=(6, 7))
        cv.create_rectangle(0, 0, 0, 8, fill=P["ok"], width=0, tags="bar")
        st["meter"] = cv

        def refresh_test_buttons():
            """Record / Stop and Play again follow the state: idle, recording, playing or live listening."""
            rec_on = st.get("rec_stream") is not None
            playing = bool(st.get("playing"))
            busy = st["testing"] and not rec_on and not playing
            tb, rb = st.get("test_btn"), st.get("replay_btn")
            if tb is not None and tb.winfo_exists():
                tb.set_text(t()["test_stop"] if rec_on or playing else t()["test"])   # Stop also ends the playback
                tb.set_enabled(rec_on or playing or not busy)
            if rb is not None and rb.winfo_exists():
                rb.set_enabled(st.get("rec_audio") is not None and not st["testing"])

        def play_audio(audio):
            """Play a recording in a thread; when it ends the buttons come back (event test_end)."""
            lang = s["lang"]
            st["playing"] = True
            refresh_test_buttons()

            def say(m):
                root.after(0, status.set, m)

            def work():
                try:
                    say(TEXTS[lang]["play"])
                    sd.play(audio, 48000)
                    sd.wait()
                    say(TEXTS[lang]["done"])
                except Exception as e:  # noqa: BLE001
                    say(TEXTS[lang]["test_err"].format(e=e))
                finally:
                    events.put(("test_end",))
            threading.Thread(target=work, daemon=True).start()

        def test_recording():
            """First press: start recording. Second press: stop, and play it back at once."""
            lang = s["lang"]
            if st.get("playing"):   # Stop pressed while the recording is playing
                try:
                    sd.stop()
                except Exception:  # noqa: BLE001
                    pass
                return
            if st.get("rec_stream") is not None:
                stream, st["rec_stream"] = st["rec_stream"], None
                try:
                    stream.stop()
                    stream.close()
                except Exception:  # noqa: BLE001
                    pass
                chunks, st["rec_chunks"] = st["rec_chunks"], []
                if not chunks:
                    st["testing"] = False
                    status.set("")
                    refresh_test_buttons()
                    if st["visible"]:
                        meter_start()
                    return
                st["rec_audio"] = np.concatenate(chunks)
                refresh_test_buttons()
                play_audio(st["rec_audio"])
                return
            if st["testing"]:
                return
            try:
                dev = find_mic(sd)
                if dev is None:
                    raise OSError(t()["mic_none"])
                chunks, size = [], [0]

                def cb(indata, frames, ti, stt):
                    if size[0] < 48000 * 120:   # at most two minutes
                        chunks.append(indata.copy())
                        size[0] += frames
                    p = float(np.max(np.abs(indata))) if frames else 0.0
                    st["peak"] = max(p, st["peak"])
                meter_stop()
                stream = sd.InputStream(device=dev, channels=1, samplerate=48000, blocksize=1024, dtype="float32", callback=cb)
                stream.start()
            except Exception as e:  # noqa: BLE001
                status.set(TEXTS[lang]["test_err"].format(e=e))
                if st["visible"]:
                    meter_start()
                return
            st["rec_stream"], st["rec_chunks"], st["testing"] = stream, chunks, True
            status.set(TEXTS[lang]["rec"])
            refresh_test_buttons()

        def replay():
            if st.get("rec_audio") is None or st["testing"]:
                return
            st["testing"] = True
            meter_stop()
            refresh_test_buttons()
            play_audio(st["rec_audio"])

        btns = tk.Frame(c4, bg=P["card"])
        btns.pack(anchor=side)
        test_btn = big_button(btns, t()["test"], test_recording, width=136, small_size=True)
        test_btn.pack(side=near, padx=(0, 8))
        replay_btn = big_button(btns, t()["replay"], replay, width=136, dot=False, small_size=True)
        replay_btn.pack(side=near)
        st["test_btn"], st["replay_btn"], st["refresh_test"] = test_btn, replay_btn, refresh_test_buttons

        # -- hear yourself live, through the headphones (the voice after all the filters)
        mon_row = tk.Frame(c4, bg=P["card"])
        mon_row.pack(fill="x", pady=(12, 0))
        tk.Frame(mon_row, bg=P["border"], height=1).pack(fill="x", pady=(0, 10))

        def set_monitor(on):
            if on and st.get("monitor") is None:
                if st["testing"]:   # recording or playing right now
                    st["mon_sw"].set(False)
                    return
                try:
                    dev = find_mic(sd)
                    out = sd.default.device[1]
                    if dev is None or out is None or out < 0:
                        raise OSError(t()["mic_none"])

                    def cb(indata, outdata, frames, ti, stt):
                        outdata[:] = indata[:, [0] * outdata.shape[1]]
                        p = float(np.max(np.abs(indata))) if frames else 0.0
                        st["peak"] = max(p, st["peak"])
                    meter_stop()
                    stream = sd.Stream(device=(dev, out), channels=(1, 2), samplerate=48000, latency="low",
                                       dtype="float32", callback=cb)
                    stream.start()
                except Exception as e:  # noqa: BLE001
                    status.set(t()["mon_err"].format(e=e))
                    st["mon_sw"].set(False)
                    if st["visible"]:
                        meter_start()
                    return
                st["monitor"], st["testing"] = stream, True
            elif not on:
                monitor_stop()
                if st["visible"]:
                    meter_start()
            refresh_test_buttons()
        st["mon_sw"], _sub = setting_row(mon_row, t()["monitor"], t()["monitor_hint"], st.get("monitor") is not None,
                                         set_monitor)
        refresh_test_buttons()
        st["status_lbl"] = tk.Label(c4, textvariable=status, font=small, bg=P["card"], fg=P["ok"],
                                    wraplength=TEXT_W, justify=just)

        def show_status(*_a):
            lbl = st["status_lbl"]
            if not lbl.winfo_exists():
                return
            if status.get():
                lbl.pack(anchor=side, pady=(6, 0))
            else:
                lbl.pack_forget()
        if st.get("status_trace"):
            status.trace_remove("write", st["status_trace"])
        st["status_trace"] = status.trace_add("write", show_status)
        show_status()

        # -- donate: one small card, text on one side and the yellow button on the other
        if Image is not None and imgs.get("donate") is None:   # a failed drawing is tried again on the next rebuild
            try:
                imgs["donate"] = donate_img()
            except Exception:  # noqa: BLE001   # no picture = no card, never a broken window
                imgs["donate"] = None
        if imgs.get("donate") is not None:
            cd = card(mainp)
            st["align_pair"][1] = cd.master
            row = tk.Frame(cd, bg=P["card"])
            row.pack(fill="x")
            btn = tk.Label(row, image=imgs["donate"], bg=P["card"], bd=0, cursor="hand2",
                           takefocus=1, highlightthickness=1, highlightbackground=P["card"], highlightcolor=P["fg"])
            btn.pack(side=far)
            btn.bind("<Button-1>", open_donate)
            btn.bind("<Return>", open_donate)   # keyboard: Tab to the button, then Enter or Space
            btn.bind("<space>", open_donate)
            tx = tk.Frame(row, bg=P["card"])
            tx.pack(side=near)
            text_label(tx, t()["donate_title"], ("Segoe UI", 11, "bold"), 170, bg=P["card"], fg=P["fg"]).pack(anchor=side)
            text_label(tx, t()["donate_sub"], small, 170, bg=P["card"], fg=P["muted"]).pack(anchor=side)

        # -- links at the bottom of each screen
        links = tk.Frame(bottom_main, bg=P["bg"])
        links.pack(anchor="center")   # tips and check for updates, together at the bottom middle
        for text, cmd in ((t()["tips"], show_tips), (t()["update_check"], lambda: update_check(True))):
            lb = tk.Label(links, text=text, font=small, bg=P["bg"], fg=P["link"], cursor="hand2")
            lb.pack(side="right" if rtl else "left", padx=12, pady=(2, 0))
            lb.bind("<Button-1>", lambda e, c=cmd: c())
        root.after(80, align_cards)
        show_mic()
        show_state()   # the "On: ..." line under the main switch (else it stays empty after a rebuild)
        if old is not None:
            # each card starts at Tk's default canvas height (~265 px) and shrinks a moment later, which
            # stretched the whole window: keep the window at its size until the cards have measured themselves
            root.geometry(f"{root.winfo_width()}x{root.winfo_height()}")
            old.destroy()
            frm.pack(fill="both")
            root.update_idletasks()
            root.after(30, lambda: root.geometry(""))
        else:
            frm.pack(fill="both")

    def center():
        """Put the window in the middle of the screen's work area (without the taskbar)."""
        root.update_idletasks()
        w, h = root.winfo_reqwidth(), root.winfo_reqheight()
        l, tp, r, b = 0, 0, root.winfo_screenwidth(), root.winfo_screenheight()
        try:
            import ctypes.wintypes
            rc = ctypes.wintypes.RECT()
            if ctypes.windll.user32.SystemParametersInfoW(0x30, 0, ctypes.byref(rc), 0):   # SPI_GETWORKAREA
                l, tp, r, b = rc.left, rc.top, rc.right, rc.bottom
        except Exception:  # noqa: BLE001
            pass
        x = l + max(0, (r - l - w) // 2)
        y = tp + max(0, (b - tp - h - 32) // 2)   # 32: room for the title bar
        root.geometry(f"+{x}+{y}")

    def show():
        if not st.get("visible"):
            center()   # opening (at start or from the tray icon): in the middle of the screen
        root.deiconify()
        paint_frame(root)
        root.lift()
        root.focus_force()
        st["visible"] = True
        meter_start()

    def hide():
        flush_pending()
        monitor_stop()
        meter_stop()
        root.withdraw()
        st["visible"] = False
        if st["tray"] is None:
            quit_app()
        elif not st["hidden_note"]:
            st["hidden_note"] = True
            notify(t()["n_hidden"])

    def flush_pending():
        """A slider moved a moment ago and its delayed save has not run yet: save now."""
        job = st.get("apply_job")
        if job and job["id"] is not None:
            root.after_cancel(job["id"])
            job["id"] = None
            apply_now()

    def quit_app():
        flush_pending()
        meter_stop()
        if st["tray"] is not None:
            try:
                st["tray"].stop()
            except Exception:  # noqa: BLE001
                pass
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", hide)

    # ---- icon next to the clock
    try:
        import pystray
        from PIL import Image

        def tray_toggle(icon, item):
            events.put(("toggle",))
        menu = pystray.Menu(
            pystray.MenuItem(lambda i: t()["tray_open"], lambda i, it: events.put(("show",)), default=True),
            pystray.MenuItem(lambda i: t()["tray_toggle"], tray_toggle, checked=lambda it: s["enabled"]),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(lambda i: t()["tray_exit"], lambda i, it: events.put(("quit",))))
        st["tray"] = pystray.Icon("HushMic", tray_image(tray_state(), taskbar_is_light()), APP_NAME, menu)
        st["tray"].run_detached()
        update_tray()
    except Exception:  # noqa: BLE001
        st["tray"] = None

    def pump():
        while True:
            try:
                ev = events.get_nowait()
            except queue.Empty:
                break
            kind = ev[0]
            if kind == "show":
                show()
            elif kind == "quit":
                quit_app()
                return
            elif kind == "toggle":
                s["enabled"] = not s["enabled"]
                apply_now()
            elif kind == "update":
                on_update(*ev[1:])
            elif kind == "fixed":
                st["fixing"] = False
                st["manual"] = ev[1] in (3, 4)
                refresh_mic(rebuild=True)
                status.set(t()["fix_done"] if ev[1] == 0 else "" if ev[1] in (3, 4) else t()["fix_fail"])
            elif kind == "test_end":
                st["testing"] = False
                st["playing"] = False
                refresh_test = st.get("refresh_test")
                if refresh_test is not None:   # back to idle: Record, and Play again when a recording exists
                    refresh_test()
                if st["visible"]:
                    meter_start()
            elif kind == "msg":
                ev[1].set(ev[2])
                if len(ev) > 3:
                    ev[3]()   # e.g. let the user press the button again after a failed download
        root.after(100, pump)

    st["mic"], st["ep"] = mic_status(s)
    if first_run or "--fresh" in sys.argv:   # new install: microphone volume to the default (before the slider is drawn)
        ep0 = target_endpoint(s)
        if ep0:
            mic_volume(ep0["guid"], MIC_VOL_DEFAULT)
    build()
    apply_now()
    if first_run:
        save_settings(s)
    if FROZEN and (first_run or "--fresh" in sys.argv or get_autostart()):
        set_autostart(True)   # on for a new install; updates keep the user's choice (checkbox in the window)
    if start_hidden and st["tray"] is not None:
        root.withdraw()
    else:
        show()
    root.after(100, pump)
    root.after(60, meter_tick)
    root.after(3000, mic_tick)
    root.after(10000, daily_update)
    root.mainloop()


def say(msg):
    if sys.stdout is not None:   # the windowed .exe has no console
        print(msg)


def main():
    args = sys.argv[1:]
    if "--version" in args:
        say(VERSION)
    elif "--register" in args or "--fix" in args:
        flag = "--fix" if "--fix" in args else "--register"
        i = args.index(flag)
        guid = args[i + 1] if i + 1 < len(args) and args[i + 1].startswith("{") else None
        if guid is None:
            ep = target_endpoint()
            guid = ep["guid"] if ep else None
        fix = flag == "--fix"
        before = read_rate_keys(guid) if fix and guid else {}
        n = register([guid], fix_rate=fix)
        if n:
            restart_audio()
        code = 0
        if fix and before and read_rate_keys(guid) != before and not mic_opens(guid):
            # this PC keeps the rate somewhere we don't know: undo, so the microphone keeps working,
            # and the window asks the user to pick 48000 Hz in Windows' own sound settings
            write_rate_keys(guid, before)
            restart_audio()
            code = 3
        if not code and guid and any(e["guid"].lower() == guid.lower() and e.get("fx", "ok") != "ok"
                                     for e in mic_endpoints()):
            code = 4   # Windows' audio enhancements still block the filters: the window shows how to set it by hand
        say(f"changed {n}")
        try:
            write_filters(load_settings())
        except OSError:
            pass
        if code:
            sys.exit(code)
    elif "--install-eapo" in args:
        sys.exit(0 if install_eapo(args[args.index("--install-eapo") + 1]) else 2)
    elif "--unload" in args:
        unload()
    elif "--uninstall" in args:
        uninstall()
    elif "--cleanup" in args:
        cleanup()
    elif "--write" in args:
        s = load_settings()
        write_filters(s)
        say(build_filters(s))
    else:
        run_app(start_hidden="--tray" in args)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:  # noqa: BLE001
        try:
            os.makedirs(DATA_DIR, exist_ok=True)
            with open(ERROR_LOG, "a", encoding="utf-8") as f:
                f.write(f"{time.ctime()} {sys.argv[1:]}: {e!r}\n")
        except OSError:
            pass
        sys.exit(1)
