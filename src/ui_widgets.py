"""Drawing helpers of the window: rounded shapes, switches, cards, buttons, text lines and the window frame colors.
They need the window (root), the colors (P) and the settings (s), so they are built by make_ui() and returned as a
namespace; hushmic.run_app unpacks them. Code is the same as it was inside run_app."""
from types import SimpleNamespace

import ctypes

from config import DEFAULT_LEVEL
from texts import RTL_LANGS
from theme import PALETTES


def make_ui(tk, root, P, s, t, style, Image, ImageDraw, ImageTk, small, body, CARD_W, TEXT_W):
    RLE, PDF = "\u202b", "\u202c"   # right-to-left embedding marks (used by he_lines)

    def rr_image(w, h, r, fill, outline=None, under=None, knob=None, glow=0):
        """A smooth rounded rectangle (drawn 4x bigger, then scaled down). None without PIL.
        glow > 0: a faint halo in the outline color, glow px wide, around the shape (image grows by it)."""
        if Image is None or w < 2 or h < 2:
            return None
        k = 4
        g = glow * k
        im = Image.new("RGBA", (w * k + 2 * g, h * k + 2 * g), (0, 0, 0, 0))   # see-through corners
        if glow and outline:
            from PIL import ImageFilter
            rgb = tuple(int(outline[i:i + 2], 16) for i in (1, 3, 5))
            halo = Image.new("RGBA", im.size, rgb + (0,))   # same color where clear, so the blur does not go dark
            ImageDraw.Draw(halo).rounded_rectangle((g, g, g + w * k - 1, g + h * k - 1), r * k,
                                                   outline=rgb + (255,), width=3 * k)
            im.alpha_composite(halo.filter(ImageFilter.GaussianBlur(glow * k / 2.5)))
        d = ImageDraw.Draw(im)
        d.rounded_rectangle((g, g, g + w * k - 1, g + h * k - 1), r * k, fill=fill, outline=outline,
                            width=k if outline else 0)
        if glow:
            return ImageTk.PhotoImage(im.resize((w + 2 * glow, h + 2 * glow), Image.LANCZOS))
        if knob is not None:   # (x0, y0, size): white circle of the switch
            x, y, n = knob
            d.ellipse((x * k, y * k, (x + n) * k, (y + n) * k), fill="#ffffff")
        return ImageTk.PhotoImage(im.resize((w, h), Image.LANCZOS))

    def donate_img():
        """Small yellow "Buy me a coffee" button with a cup."""
        from PIL import ImageFont
        k = 4
        ink, yellow = "#000000", "#FFDD00"
        h, icon, pad = 34, 23, 38   # pad: room for the golden mist, wide enough that it fades out before the edge
        ft = None
        for f in ("comicbd.ttf", "segoeuib.ttf"):
            try:
                ft = ImageFont.truetype(f, 15 * k)
                break
            except Exception:  # noqa: BLE001
                pass
        if ft is None:
            ft = ImageFont.load_default()
        text = "Buy me a coffee"
        w = icon + int(ft.getlength(text) / k) + 30
        from PIL import ImageFilter
        im = Image.new("RGBA", ((w + 2 * pad) * k, (h + 2 * pad) * k), (255, 196, 0, 0))
        for blur, alpha in ((12, 240), (5, 220)):   # soft gold mist plus a tighter bright one (fades within pad)
            glow = Image.new("RGBA", im.size, (255, 196, 0, 0))   # gold also where clear, so the blur does not go dark
            ImageDraw.Draw(glow).rounded_rectangle((pad * k, pad * k, (pad + w) * k - 1, (pad + h) * k - 1), 8 * k,
                                                   fill=(255, 196, 0, alpha))
            im.alpha_composite(glow.filter(ImageFilter.GaussianBlur(blur * k)))
        d = ImageDraw.Draw(im)
        d.rounded_rectangle((pad * k, pad * k, (pad + w) * k - 1, (pad + h) * k - 1), 8 * k, fill=yellow)
        u, ox, oy = icon * k / 24.0, (pad + 12) * k, (pad * 2 + h - icon) * k / 2
        wd = max(2, int(1.7 * u))
        d.rounded_rectangle((ox + 5 * u, oy + 9 * u, ox + 17 * u, oy + 19.5 * u), 4 * u, fill="#ffffff", outline=ink, width=wd)
        d.arc((ox + 13 * u, oy + 10 * u, ox + 20.5 * u, oy + 16.5 * u), -90, 90, fill=ink, width=wd)
        for sx in (8, 12):
            d.line((ox + sx * u, oy + 3 * u, ox + (sx + 1) * u, oy + 5.5 * u), fill=ink, width=wd)
        d.line((ox + 3.5 * u, oy + 21.5 * u, ox + 18.5 * u, oy + 21.5 * u), fill=ink, width=wd)
        d.text(((pad + 12 + icon + 8) * k, (pad + h / 2) * k), text, font=ft, fill=ink, anchor="lm")
        return ImageTk.PhotoImage(im.resize((w + 2 * pad, h + 2 * pad), Image.LANCZOS))

    def rr_draw(cv, x0, y0, x1, y1, r, fill, outline=None, tag="bg"):
        """Draw a rounded rectangle on a canvas (picture if possible, else a polygon)."""
        img = rr_image(x1 - x0, y1 - y0, r, fill, outline, under=cv["bg"])
        if img is not None:
            cv.__dict__.setdefault("_imgs", []).append(img)
            cv.create_image(x0, y0, image=img, anchor="nw", tags=tag)
            return
        pts = [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1, x1 - r, y1, x0 + r, y1,
               x0, y1, x0, y1 - r, x0, y0 + r, x0, y0]
        cv.create_polygon(pts, smooth=True, fill=fill, outline=outline or fill, tags=tag)

    def color_ref(hexc):
        r, g, b = int(hexc[1:3], 16), int(hexc[3:5], 16), int(hexc[5:7], 16)
        return ctypes.c_int(r | (g << 8) | (b << 16))

    def paint_frame(win):
        """Window frame (title bar) in the same colors as the window: dark in dark mode."""
        try:
            win.update_idletasks()
            hwnd = int(win.wm_frame(), 16)
            dwm = ctypes.windll.dwmapi
            dark = ctypes.c_int(1 if s["theme"] == "dark" else 0)
            for attr in (20, 19):   # immersive dark mode (19 = older Windows 10)
                if dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(dark), 4) == 0:
                    break
            dwm.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(color_ref(P["bg"])), 4)   # caption color
            dwm.DwmSetWindowAttribute(hwnd, 36, ctypes.byref(color_ref(P["fg"])), 4)   # caption text
            dwm.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(color_ref(P["border"])), 4)  # border
            ctypes.windll.user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x0027)   # redraw the frame
        except Exception:  # noqa: BLE001
            pass

    def round_corners(win):
        try:
            win.update_idletasks()
            hwnd = int(win.wm_frame(), 16)
            dwm = ctypes.windll.dwmapi
            dwm.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(ctypes.c_int(3)), 4)          # small round corners
            dwm.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(color_ref(P["border"])), 4)  # thin border color
        except Exception:  # noqa: BLE001
            pass

    def apply_theme():
        P.update(PALETTES[s["theme"]])
        style.theme_use("clam")
        style.configure(".", background=P["bg"], foreground=P["fg"], fieldbackground=P["field"],
                        bordercolor=P["border"], lightcolor=P["btn"], darkcolor=P["btn"],
                        troughcolor=P["field"], focuscolor=P["bg"])
        style.configure("TButton", background=P["btn"], foreground=P["fg"], padding=(10, 4))
        style.map("TButton", background=[("active", P["sel"]), ("disabled", P["bg"])],
                  foreground=[("disabled", P["faint"])])
        root.configure(bg=P["bg"])
        paint_frame(root)
        for w in root.winfo_children():
            if isinstance(w, tk.Toplevel) and w.winfo_exists():
                paint_frame(w)

    def tk_bg():
        return P["bg"]

    def he_lines(text, font, width):
        """Tk shows a line that mixes Hebrew and English in a jumbled order. So Hebrew text is wrapped
        here by hand, and every line is put inside a right-to-left mark (RLE ... PDF)."""
        out = []
        for para in text.split("\n"):
            cur = ""
            for w in para.split(" "):
                test = (cur + " " + w).strip()
                if cur and int(root.tk.call("font", "measure", font, test)) > width:
                    out.append(cur)
                    cur = w
                else:
                    cur = test
            out.append(cur)
        return "\n".join(RLE + ln + PDF for ln in out)

    def text_label(parent, text, font, width, **kw):
        """A label whose text wraps at width; Hebrew is laid out right to left correctly."""
        if s["lang"] in RTL_LANGS:
            return tk.Label(parent, text=he_lines(text, font, width), font=font, justify="right", **kw)
        return tk.Label(parent, text=text, font=font, wraplength=width, justify="left", **kw)

    def card(parent, pady=(0, 6)):
        """A white box with rounded corners. Returns the frame to put things in."""
        cv = tk.Canvas(parent, width=CARD_W, bg=P["bg"], highlightthickness=0, bd=0)
        cv.pack(fill="x", pady=pady)
        inner = tk.Frame(cv, bg=P["card"], padx=8, pady=3)
        G = 5   # room around the card for its faint glow
        win = cv.create_window(G + 6, G + 6, window=inner, anchor="nw")   # inset, so the round corners show

        def redraw(_e=None):
            w, h = cv.winfo_width(), inner.winfo_reqheight() + 12 + 2 * G + cv.__dict__.get("_extra", 0)
            if w < 14 + 2 * G:
                return
            cv.itemconfig(win, width=w - 12 - 2 * G)
            cv.config(height=h)
            if cv.__dict__.get("_size") == (w, h):
                return   # same size: the picture is already right
            cv.__dict__["_size"] = (w, h)
            cv.delete("bg")
            cv.__dict__["_imgs"] = []
            x0, y0, x1, y1, r = G, G, w - 1 - G, h - G, 12   # quick plain shape while the size changes
            pts = [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1, x1 - r, y1, x0 + r, y1,
                   x0, y1, x0, y1 - r, x0, y0 + r, x0, y0]
            cv.create_polygon(pts, smooth=True, fill=P["card"], outline=P["border"], tags="bg")
            cv.tag_lower("bg")
            # the blurred glow is slow (~70 ms): add it once the size stops changing (e.g. after a slide)
            job = cv.__dict__.get("_glow_job")
            if job is not None:
                cv.after_cancel(job)
            cv.__dict__["_glow_job"] = cv.after(120, glow_now)

        def glow_now():
            cv.__dict__["_glow_job"] = None
            if not cv.winfo_exists() or "_size" not in cv.__dict__:
                return
            w, h = cv.__dict__["_size"]
            img = rr_image(w - 1 - 2 * G, h - 2 * G, 12, P["card"], P["border"], glow=G)
            if img is None:
                return
            cv.delete("bg")
            cv.__dict__["_imgs"] = [img]
            cv.create_image(0, 0, image=img, anchor="nw", tags="bg")
            cv.tag_lower("bg")
        cv.bind("<Configure>", redraw)
        inner.bind("<Configure>", redraw)
        cv.redraw = redraw
        return inner

    def switch(parent, value, command, label):
        """On/off switch: green when on, grey when off. Click, Space or Enter flips it."""
        W, H = 50, 28
        cv = tk.Canvas(parent, width=W, height=H, bg=parent["bg"], highlightthickness=1,
                       highlightbackground=parent["bg"], highlightcolor=P["accent"], bd=0,
                       cursor="hand2", takefocus=1)
        state = {"on": value}

        def draw():
            cv.delete("all")
            on = state["on"]
            fill = P["on"] if on else P["off"]
            # on: knob toward the reading end (right in English, left in Hebrew)
            right = on != (s["lang"] in RTL_LANGS)
            kx = W - H + 3 if right else 3
            o = 1   # the canvas's 1px focus ring sits on top of coordinates 0..1
            img = rr_image(W, H, H // 2, fill, knob=(kx, 3, H - 6))
            if img is not None:
                cv._img = img
                cv.create_image(o, o, image=img, anchor="nw")
            else:
                rr_draw(cv, o, o, W + o, H + o, H // 2, fill)
                cv.create_oval(kx + o, 3 + o, kx + o + H - 6, H - 3 + o, fill="#ffffff", outline="#ffffff")

        def flip(_e=None):
            state["on"] = not state["on"]
            draw()
            command(state["on"])
        cv.bind("<Button-1>", flip)
        cv.bind("<space>", flip)
        cv.bind("<Return>", flip)
        cv.set = lambda v: (state.update(on=v), draw())
        draw()
        return cv

    def setting_row(parent, text, hint, value, command, divider=False, recommended=False):
        row = tk.Frame(parent, bg=P["card"])
        row.pack(fill="x")
        if divider:
            tk.Frame(row, bg=P["border"], height=1).pack(fill="x", pady=(0, 10))
        rtl = s["lang"] in RTL_LANGS
        sw = switch(row, value, command, text)
        sw.pack(side="left" if rtl else "right", padx=(0, 10) if rtl else (10, 0))
        txt = tk.Frame(row, bg=P["card"])
        txt.pack(side="right" if rtl else "left", fill="x", expand=True)
        a = "e" if rtl else "w"
        just = "right" if rtl else "left"
        head = tk.Frame(txt, bg=P["card"])
        head.pack(anchor=a)
        tk.Label(head, text=text, font=body, bg=P["card"], fg=P["fg"], wraplength=TEXT_W - 140,
                 justify=just).pack(side="right" if rtl else "left")
        if recommended:   # small grey "(recommended)" right after the name
            tk.Label(head, text="(" + t()["rec_tag"] + ")", font=small, bg=P["card"], fg=P["muted"]).pack(
                side="right" if rtl else "left", padx=(0, 6) if rtl else (6, 0))
        sub = None
        if hint is not None:
            sub = tk.Label(txt, text=hint, font=small, bg=P["card"], fg=P["muted"], wraplength=TEXT_W - 60, justify=just)
            sub.pack(anchor=a)
        return sw, sub

    def segments(parent, keys, choose, field="level", label=None, recommend=DEFAULT_LEVEL):
        """Buttons in one strip (e.g. low / high). The chosen one is light blue."""
        label = label or (lambda key: t()["levels"][key][0])
        H = 48
        cv = tk.Canvas(parent, width=TEXT_W, height=H, bg=P["card"], highlightthickness=0, bd=0, cursor="hand2")
        rtl = s["lang"] in RTL_LANGS

        def order():
            return list(reversed(keys)) if rtl else list(keys)

        def draw(_e=None):
            w = cv.winfo_width()
            if w < 10:
                return
            cv.delete("all")
            cv.__dict__["_imgs"] = []
            rr_draw(cv, 0, 0, w, H, 10, P["track"], tag="track")
            n = len(keys)
            cw = (w - 8) / n
            for i, key in enumerate(order()):
                x0 = 4 + i * cw
                sel = key == s[field]
                if sel:
                    rr_draw(cv, int(x0), 4, int(x0 + cw), H - 4, 8,
                            P["pick"] if s["enabled"] else P["pick_off"], tag="pill")
                fg = (P["pick_fg"] if sel else P["muted"]) if s["enabled"] else P["faint"]
                name = label(key)
                cx = x0 + cw / 2
                if key == recommend:
                    cv.create_text(cx, H / 2 - 8, text=name, font=("Segoe UI", 11, "bold" if sel else "normal"), fill=fg)
                    cv.create_text(cx, H / 2 + 10, text="(" + t()["rec_tag"] + ")", font=("Segoe UI", 8), fill=fg)
                else:
                    cv.create_text(cx, H / 2, text=name, font=("Segoe UI", 11, "bold" if sel else "normal"), fill=fg)

        def click(e):
            if not s["enabled"]:
                return
            w = cv.winfo_width()
            i = int((e.x - 4) // ((w - 8) / len(keys)))
            if 0 <= i < len(keys):
                choose(order()[i])
                draw()
        cv.bind("<Configure>", draw)
        cv.bind("<Button-1>", click)
        cv.redraw = draw
        return cv

    def chip(parent, draw_inside, width, command, tip, H=32):
        """Small rounded button at the top (language, theme)."""
        cv = tk.Canvas(parent, width=width, height=H, bg=parent["bg"], highlightthickness=0, bd=0, cursor="hand2")

        def paint(hover=False):
            cv.delete("all")
            cv.__dict__["_imgs"] = []
            base = P["card"] if parent["bg"] == P["bg"] else P["bg"]
            rr_draw(cv, 0, 0, width, H, 8, P["track"] if hover else base, P["border"])
            draw_inside(cv, width, H)
        cv.bind("<Enter>", lambda e: paint(True))
        cv.bind("<Leave>", lambda e: paint(False))
        cv.bind("<Button-1>", lambda e: command(cv))
        paint()
        return cv

    def big_button(parent, text, command, width=180, dot=True, small_size=False):
        """Rounded button with a blue border and a red record dot, so it clearly looks clickable.
        small_size: a lower button with smaller text (the record button)."""
        H = 34 if small_size else 42
        cv = tk.Canvas(parent, width=width, height=H, bg=parent["bg"], highlightthickness=0, bd=0, cursor="hand2",
                       takefocus=1)
        state = {"on": True, "hover": False, "text": text}

        def paint(_e=None):
            w = cv.winfo_width()
            if w < 10:
                return
            cv.delete("all")
            cv.__dict__["_imgs"] = []
            text = state["text"]
            on = state["on"]
            fill = (P["btn_hover"] if state["hover"] else P["btn_bg"]) if on else P["track"]
            rr_draw(cv, 0, 0, w, H, 8 if small_size else 10, fill, P["btn_line"] if on else P["border"])
            f = ("Segoe UI", 11, "bold")
            tw = cv.tk.call("font", "measure", f, text)
            d, gap = ((8, 6) if small_size else (10, 8)) if dot else (0, 0)
            x0 = (w - (tw + d + gap)) / 2            # dot + text, centered together
            rtl = s["lang"] in RTL_LANGS
            dx = x0 + tw + gap if rtl else x0        # the dot sits before the text in reading order
            tx = x0 if rtl else x0 + d + gap
            if dot:
                cv.create_oval(dx, H / 2 - d / 2, dx + d, H / 2 + d / 2, width=0,
                               fill=P["err"] if on else P["faint"])
            cv.create_text(tx, H / 2, text=text, anchor="w", font=f, fill=P["link"] if on else P["faint"])

        def hover(v):
            state["hover"] = v
            cv.config(cursor="hand2" if state["on"] else "arrow")
            paint()

        def press(_e=None):
            if state["on"]:
                command()
        cv.bind("<Configure>", paint)
        cv.bind("<Enter>", lambda e: hover(True))
        cv.bind("<Leave>", lambda e: hover(False))
        cv.bind("<Button-1>", press)
        cv.bind("<space>", press)
        cv.bind("<Return>", press)
        cv.set_enabled = lambda v: (state.update(on=v), hover(state["hover"]))
        cv.set_text = lambda v: (state.update(text=v), paint())
        return cv

    def mix(hexc, other, f):
        """Colour hexc moved f (0..1) of the way to colour other. Both are '#rrggbb'."""
        a = [int(hexc[i:i + 2], 16) for i in (1, 3, 5)]
        b = [int(other[i:i + 2], 16) for i in (1, 3, 5)]
        return "#%02x%02x%02x" % tuple(int(round(x + (y - x) * f)) for x, y in zip(a, b))

    def power_image(w, h, base, size, pad=0, glow=False):
        """Round button: soft top-to-bottom shade of one colour, white microphone in the middle. pad: clear room
        around the circle for the green glow (only drawn when glow is True)."""
        k = 4
        W, H = w * k, h * k
        pk = pad * k
        cw, ch = W - 2 * pk, H - 2 * pk                      # the circle itself
        top = mix(base, "#ffffff", 0.30)
        grad = Image.linear_gradient("L").resize((cw, ch))   # black at the top, white at the bottom
        disc = Image.composite(Image.new("RGB", (cw, ch), base), Image.new("RGB", (cw, ch), top), grad).convert("RGBA")
        mask = Image.new("L", (cw, ch), 0)
        ImageDraw.Draw(mask).ellipse((0, 0, cw - 1, ch - 1), fill=255)
        disc.putalpha(mask)
        gc = tuple(int(base[i:i + 2], 16) for i in (1, 3, 5))
        im = Image.new("RGBA", (W, H), gc + (0,))            # same colour where clear, so the blur stays coloured
        if glow:
            from PIL import ImageFilter
            for blur, alpha in ((8, 190), (4, 150)):
                g = Image.new("RGBA", (W, H), gc + (0,))
                ImageDraw.Draw(g).ellipse((pk, pk, W - pk - 1, H - pk - 1), fill=gc + (alpha,))
                im.alpha_composite(g.filter(ImageFilter.GaussianBlur(blur * k)))
        im.alpha_composite(disc, (pk, pk))
        d = ImageDraw.Draw(im)
        u = size * k / 24.0                                  # the microphone is drawn on a 24-unit grid
        ox, oy = W / 2 - 12 * u, H / 2 - 12 * u
        white = "#ffffff"
        d.rounded_rectangle((ox + 9 * u, oy + 3 * u, ox + 15 * u, oy + 14 * u), 3 * u, fill=white)
        d.arc((ox + 5 * u, oy + 4 * u, ox + 19 * u, oy + 18 * u), 0, 180, fill=white, width=max(2, int(2 * u)))
        d.rectangle((ox + 11 * u, oy + 18 * u, ox + 13 * u, oy + 21 * u), fill=white)
        return ImageTk.PhotoImage(im.resize((w, h), Image.LANCZOS))

    def power_button(parent, value, command, size=88, icon=40):
        """The big round blocking button: green when on, grey when off. Click, Space or Enter flips it."""
        pad = 12                       # room around the circle for the glow
        size += 2 * pad
        height = size
        cv = tk.Canvas(parent, width=size, height=size, bg=parent["bg"], highlightthickness=0, bd=0,
                       cursor="hand2", takefocus=1)
        state = {"on": value, "hover": False, "key": None}

        def draw(_e=None):
            w = cv.winfo_width()
            if w < 20:
                return
            base = P["on"] if state["on"] else P["off"]
            if state["hover"]:
                base = mix(base, "#ffffff", 0.08)
            key = (w, base, state["on"])
            if key == state["key"]:
                return
            state["key"] = key
            cv.delete("all")
            if Image is not None:
                cv._img = power_image(w, height, base, icon, pad, state["on"])
                cv.create_image(0, 0, image=cv._img, anchor="nw")
            else:   # no PIL: flat button with a simple microphone
                cv.create_oval(pad, pad, w - pad - 1, height - pad - 1, fill=base, outline=base)
                cx, cy = w / 2, height / 2
                cv.create_rectangle(cx - 4, cy - 11, cx + 4, cy + 3, fill="#ffffff", width=0)
                cv.create_arc(cx - 9, cy - 8, cx + 9, cy + 10, start=180, extent=180, style="arc", outline="#ffffff", width=2)
                cv.create_line(cx, cy + 10, cx, cy + 14, fill="#ffffff", width=2)

        def flip(_e=None):
            state["on"] = not state["on"]
            draw()
            command(state["on"])

        def hover(v):
            state["hover"] = v
            draw()
        cv.bind("<Configure>", draw)
        cv.bind("<Enter>", lambda e: hover(True))
        cv.bind("<Leave>", lambda e: hover(False))
        cv.bind("<Button-1>", flip)
        cv.bind("<space>", flip)
        cv.bind("<Return>", flip)
        cv.set = lambda v: (state.update(on=v), draw())
        return cv

    def logo_image(path, size):
        """The app icon cut into a small circle. None without PIL."""
        if Image is None:
            return None
        k = 4
        im = Image.open(path).convert("RGBA").resize((size * k, size * k), Image.LANCZOS)
        mask = Image.new("L", (size * k, size * k), 0)
        ImageDraw.Draw(mask).ellipse((0, 0, size * k - 1, size * k - 1), fill=255)
        im.putalpha(Image.composite(im.getchannel("A"), mask, mask))
        return ImageTk.PhotoImage(im.resize((size, size), Image.LANCZOS))

    def side_strip(parent, get_text, command, width=30):
        """Thin vertical bar at the side of the window: its text runs top to bottom, a click opens or closes
        the second screen. get_text() returns the current text."""
        cv = tk.Canvas(parent, width=width, bg=P["card"], highlightthickness=0, bd=0, cursor="hand2", takefocus=1)
        state = {"hover": False}

        def draw(_e=None):
            h = cv.winfo_height()
            if h < 20:
                return
            cv.delete("all")
            for x in (0, width - 1):
                cv.create_line(x, 0, x, h, fill=P["border"])
            cv.create_text(width / 2, h / 2, text=get_text(), angle=270, font=small,
                           fill=P["accent"] if state["hover"] else P["faint"])

        def hover(v):
            state["hover"] = v
            draw()
        cv.bind("<Configure>", draw)
        cv.bind("<Enter>", lambda e: hover(True))
        cv.bind("<Leave>", lambda e: hover(False))
        cv.bind("<Button-1>", lambda e: command())
        cv.bind("<space>", lambda e: command())
        cv.bind("<Return>", lambda e: command())
        cv.redraw = draw
        return cv

    def slider(parent, value, command, lo=0, hi=100, always=False):
        """A slider lo..hi (drawn like the rest of the window). Low end is at the reading start side.
        command(v) is called on every move; the pill shows the chosen part."""
        H, R = 34, 12
        cv = tk.Canvas(parent, width=TEXT_W, height=H, bg=P["card"], highlightthickness=0, bd=0, cursor="hand2")
        state = {"v": value}
        rtl = s["lang"] in RTL_LANGS

        def xs():
            w = cv.winfo_width()
            return R + 2, w - R - 2

        def draw(_e=None):
            w = cv.winfo_width()
            if w < 10:
                return
            a, b = xs()
            frac = (state["v"] - lo) / (hi - lo)
            kx = (b - (b - a) * frac) if rtl else (a + (b - a) * frac)
            cv.delete("all")
            cv.__dict__["_imgs"] = []
            on = s["enabled"] or always
            rr_draw(cv, a - 2, H // 2 - 3, b + 2, H // 2 + 3, 3, P["track"], tag="track")
            x0, x1 = (kx, b + 2) if rtl else (a - 2, kx)
            if x1 - x0 > 6:
                rr_draw(cv, int(x0), H // 2 - 3, int(x1), H // 2 + 3, 3, P["pick"] if on else P["pick_off"], tag="fill")
            rr_draw(cv, int(kx - R), H // 2 - R, int(kx + R), H // 2 + R, R, P["pick"] if on else P["pick_off"],
                    P["card"], tag="knob")

        def move(e):
            if not (s["enabled"] or always):
                return
            a, b = xs()
            frac = (e.x - a) / max(1, b - a)
            frac = 1 - frac if rtl else frac
            v = int(round(lo + max(0, min(1, frac)) * (hi - lo)))
            if v != state["v"]:
                state["v"] = v
                draw()
                command(v)
        cv.bind("<Configure>", draw)
        cv.bind("<Button-1>", move)
        cv.bind("<B1-Motion>", move)
        cv.redraw = draw
        cv.set = lambda v: (state.update(v=v), draw())
        return cv


    return SimpleNamespace(
        rr_image=rr_image,
        donate_img=donate_img,
        rr_draw=rr_draw,
        color_ref=color_ref,
        paint_frame=paint_frame,
        round_corners=round_corners,
        apply_theme=apply_theme,
        tk_bg=tk_bg,
        he_lines=he_lines,
        text_label=text_label,
        card=card,
        switch=switch,
        setting_row=setting_row,
        segments=segments,
        chip=chip,
        big_button=big_button,
        slider=slider,
        power_button=power_button,
        logo_image=logo_image,
        side_strip=side_strip,
    )
