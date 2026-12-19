"""The icon next to the clock."""



# colors of the icon next to the clock: (microphone, badge, slash) for a dark / light taskbar
TRAY_COLORS = {
    "ok":     {False: ("#3DBA5E", "#23863F", None), True: ("#2E9E4A", "#1D7436", None)},
    "paused": {False: ("#8A8A8A", "#6B6B6B", "#D0D0D0"), True: ("#7A7A7A", "#6B6B6B", "#444444")},
    "bad":    {False: ("#FF6B5E", "#E5322D", None), True: ("#E5322D", "#C42620", None)},
}


def tray_image(state, light):
    """The icon next to the clock, drawn without a background: a microphone plus a small badge.
    state: 'ok' (green + check), 'paused' (grey, slashed + pause), 'bad' (red + exclamation)."""
    from PIL import Image, ImageDraw
    N = 512
    k = N / 70.0                       # design units (72-grid, cropped to x 4..74, y 3..73) -> pixels

    def p(x, y):
        return ((x - 4) * k, (y - 3) * k)

    def line(d, a, b, w, fill):
        (x1, y1), (x2, y2) = p(*a), p(*b)
        d.line((x1, y1, x2, y2), fill=fill, width=int(w * k))
        r = w * k / 2
        for x, y in ((x1, y1), (x2, y2)):
            d.ellipse((x - r, y - r, x + r, y + r), fill=fill)

    def disc(d, c, r, fill):
        x, y = p(*c)
        d.ellipse((x - r * k, y - r * k, x + r * k, y + r * k), fill=fill)

    mic, badge, slash = TRAY_COLORS[state][bool(light)]
    img = Image.new("RGBA", (N, N), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    x1, y1 = p(28, 6)
    x2, y2 = p(44, 36)
    d.rounded_rectangle((x1, y1, x2, y2), radius=8 * k, fill=mic)
    cx, cy = p(36, 28)
    r = 18.5 * k
    d.arc((cx - r, cy - r, cx + r, cy + r), 0, 180, fill=mic, width=int(5 * k))
    disc(d, (20, 28), 2.5, mic)
    disc(d, (52, 28), 2.5, mic)
    line(d, (36, 44), (36, 54), 5, mic)
    line(d, (26, 54), (46, 54), 5, mic)
    if slash:   # a see-through gap around the slash, then the slash itself
        cut = Image.new("L", (N, N), 0)
        line(ImageDraw.Draw(cut), (10, 6), (54, 54), 11, 255)
        img.paste((0, 0, 0, 0), mask=cut)
        d = ImageDraw.Draw(img)
        line(d, (10, 6), (54, 54), 5, slash)
    cut = Image.new("L", (N, N), 0)     # see-through ring around the badge
    disc(ImageDraw.Draw(cut), (57, 57), 17.5, 255)
    img.paste((0, 0, 0, 0), mask=cut)
    d = ImageDraw.Draw(img)
    disc(d, (57, 57), 14.5, badge)
    white = "#FFFFFF"
    if state == "ok":
        line(d, (50, 57), (55, 62), 4, white)
        line(d, (55, 62), (64, 52), 4, white)
    elif state == "paused":
        line(d, (53, 51), (53, 63), 4, white)
        line(d, (61, 51), (61, 63), 4, white)
    else:
        line(d, (57, 50), (57, 59), 4, white)
        disc(d, (57, 65), 2.2, white)
    return img.resize((64, 64), Image.LANCZOS)
