"""The Yeti head: the icon next to the clock, and (through tools\\make_icons.py) the program's icon.
Redrawn from the Yeti picture as a few smooth shapes, because the picture itself is a blur at 16 pixels."""
import math

HORN, FUR, SHADE = "#5F6E96", "#DCE9FF", "#7FA3E0"
FACE, EYE, DARK, WHITE, CHEEK = "#1F5FD6", "#FFC61A", "#0B1B45", "#FFFFFF", "#6E6BE0"
BADGE = "#E5322D"


def yeti(size, asleep=False, bad=False, small=None):
    """The head on a see-through square. small = fewer and bolder shapes (the default up to 32 pixels)."""
    from PIL import Image, ImageDraw
    small = size <= 32 if small is None else small
    N = 1024
    k = N / 64                      # drawn on a 64 x 64 grid
    img = Image.new("RGBA", (N, N), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    def oval(cx, cy, rx, ry, fill):
        d.ellipse(((cx - rx) * k, (cy - ry) * k, (cx + rx) * k, (cy + ry) * k), fill=fill)

    def shape(points, fill):
        d.polygon([(x * k, y * k) for x, y in points], fill=fill)

    def line(points, w, fill):
        d.line([(x * k, y * k) for x, y in points], fill=fill, width=int(w * k), joint="curve")
        for x, y in (points[0], points[-1]):
            oval(x, y, w / 2, w / 2, fill)

    def curve(a, c, b):
        return [((1 - t) ** 2 * a[0] + 2 * t * (1 - t) * c[0] + t * t * b[0],
                 (1 - t) ** 2 * a[1] + 2 * t * (1 - t) * c[1] + t * t * b[1]) for t in (i / 16 for i in range(17))]

    def fur(size, dy, fill):
        """The furry head: tufts that hang down on both sides and a small peak on top."""
        n, depth = (5, 0.10) if small else (8, 0.085)
        step = math.pi / n

        def at(angle, r):           # angle from the top of the head, clockwise
            x, y = math.sin(angle), -math.cos(angle)
            return 32 + 28.5 * size * r * x, 34.5 + dy + (27 if y < 0 else 25.5) * size * r * y

        side = []
        for i in range(n):
            a, b = i * step, (i + 1) * step
            tip = at(min(b + 0.12 * step, math.pi), 1 + depth)
            side += curve(at(a, 1), at((a + b) / 2, 1.1 + depth), tip) + curve(tip, at(b, 1.02), at(b, 1))
        shape(side + [(64 - x, y) for x, y in reversed(side)], fill)
        shape(curve(at(-0.42, 0.97), at(-0.1, 1.06), at(0.16, 1.2)) + curve(at(0.16, 1.2), at(0.2, 1.05), at(0.45, 0.97)), fill)

    for s in (-1, 1):               # horns: short, high on the head
        w = 4.6 if small else 3.6
        shape(curve((32 + s * (18 + w), 14), (32 + s * (20 + w), 7), (32 + s * 22.5, 1.5))
              + curve((32 + s * 22.5, 1.5), (32 + s * 17, 7), (32 + s * (19 - w), 13)), HORN)
    fur(1, 0, SHADE)                # the darker fur outside also shows on a light taskbar
    fur(0.86 if small else 0.88, -1.5, FUR)
    if small:                       # face, eyes, two teeth: all that 16 pixels can hold
        oval(32, 37.5, 24.5, 18.5, FACE)
        shape([(23, 19), (41, 19), (32, 30)], FUR)
        for s in (-1, 1):
            x = 32 + s * 11.8
            if asleep:
                line([(x - 5.5, 36), (x, 39.5), (x + 5.5, 36)], 4.6, WHITE)
            else:
                oval(x, 36, 9.6, 10, EYE)
                oval(x - s * 1.4, 36, 4.2, 5.2, DARK)
            if not bad:
                shape([(32 + s * 1.4, 47.5), (32 + s * 7.6, 47.5), (32 + s * 4.5, 54)], WHITE)
    else:
        oval(32, 38.5, 19.5, 15.6, FACE)
        shape([(17, 20), (47, 20), (43, 27.5), (39.5, 25), (36.5, 28), (34.5, 26.5), (32, 32), (29.5, 26.5), (27.5, 28), (24.5, 25), (21, 27.5)], FUR)
        for s in (-1, 1):
            x = 32 + s * 9.2
            oval(32 + s * 14.6, 44.6, 3.2, 2.1, CHEEK)
            if asleep:
                line([(x - 5.5, 36.5), (x, 39.5), (x + 5.5, 36.5)], 2.6, WHITE)
            else:
                oval(x, 36.4, 7.4, 7.6, WHITE)
                oval(x - s * 0.8, 36.2, 6, 6.6, EYE)
                oval(x - s * 1.3, 36, 3.3, 3.9, DARK)
                oval(x - s * 1.3 - 1.2, 34.4, 1.2, 1.3, WHITE)
        oval(32, 43.4, 1.9, 1.3, DARK)
        d.chord((25.5 * k, 42.5 * k, 38.5 * k, 50.5 * k), 15, 165, fill=DARK)
        for s in (-1, 1):
            shape([(32 + s * 1.8, 48.6), (32 + s * 4.8, 48.2), (32 + s * 3.4, 51.8)], WHITE)
    if asleep:                      # paused: no color
        a = img.getchannel("A")
        img = img.convert("L").convert("RGBA")
        img.putalpha(a)
        d = ImageDraw.Draw(img)
    if bad:                         # a red mark in the corner, with a see-through ring around it
        oval(48.5, 48.5, 18, 18, (0, 0, 0, 0))
        oval(48.5, 48.5, 15, 15, BADGE)
        line([(48.5, 40.5), (48.5, 48.5)], 5.2, WHITE)
        oval(48.5, 56.5, 2.9, 2.9, WHITE)
    return img.resize((size, size), Image.LANCZOS)


def tray_image(state, light=False):
    """state: 'ok', 'paused' (grey, asleep), 'bad' (red mark). The same drawing fits a dark and a light taskbar."""
    return yeti(64, asleep=state == "paused", bad=state == "bad", small=True)   # Windows makes it 16-32 pixels
