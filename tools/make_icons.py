"""Makes assets\\icon.ico and assets\\icon.png from the drawing in src\\tray.py, and build\\icons.png to look at.
Run:  python tools\\make_icons.py"""
import io
import os
import sys

from PIL import Image, ImageDraw

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "src"))
from tray import tray_image, yeti  # noqa: E402

SIZES = (16, 20, 24, 32, 48, 64, 128, 256)


def as_the_tray(state, size):
    """What Windows shows: pystray hands over an .ico, Windows takes its 32 pixel picture and shrinks it."""
    f = io.BytesIO()
    tray_image(state).save(f, "ICO")
    f.seek(0)
    ico = Image.open(f)
    ico.size = (32, 32)
    return ico.convert("RGBA").resize((size, size), Image.BILINEAR)


def sheet(pics):
    """Real size on top, 6 times bigger below, on a dark and a light taskbar."""
    w = 1500
    out = Image.new("RGB", (w, 1240), "white")
    d = ImageDraw.Draw(out)
    for top, bg, fg in ((0, "#1C1C1C", "white"), (620, "#EEF1F6", "black")):
        d.rectangle((0, top, w, top + 620), fill=bg)
        x = 20
        for s in (16, 20, 24, 32, 48, 256):
            p = pics[s]
            out.paste(p, (x, top + 24), p)
            d.text((x, top + 6), str(s), fill=fg)
            if s <= 32:
                b = p.resize((s * 6, s * 6), Image.NEAREST)
                out.paste(b, (20 + {16: 0, 20: 110, 24: 245, 32: 405}[s], top + 100), b)
            x += s + 30 if s != 48 else 400
        x = 20
        for state in ("ok", "paused", "bad"):
            for s in (16, 24):
                p = as_the_tray(state, s)
                d.text((x, top + 330), f"tray {state} {s}", fill=fg)
                out.paste(p, (x, top + 350), p)
                b = p.resize((s * 7, s * 7), Image.NEAREST)
                out.paste(b, (x, top + 390), b)
                x += s * 7 + 40
    return out


def main():
    pics = {s: yeti(s) for s in SIZES}
    pics[256].save(os.path.join(ROOT, "assets", "icon.ico"), sizes=[(s, s) for s in SIZES],
                   append_images=[pics[s] for s in SIZES[:-1]])
    yeti(512).save(os.path.join(ROOT, "assets", "icon.png"), optimize=True)
    os.makedirs(os.path.join(ROOT, "build"), exist_ok=True)
    sheet(pics).save(os.path.join(ROOT, "build", "icons.png"))


if __name__ == "__main__":
    main()
