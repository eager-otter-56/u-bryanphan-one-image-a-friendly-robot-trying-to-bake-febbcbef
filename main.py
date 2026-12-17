#!/usr/bin/env python3
"""A tiny flour-dusted robot proudly holding a hilariously lopsided loaf.

Pure-stdlib procedural illustration: a small supersampling rasteriser
(polygons, ellipses, capsules, bezier outlines) plus a hand-rolled PNG
writer. Deterministic, no network, no assets.
"""
import math
import os
import struct
import sys
import zlib

W = H = 1024
SS = 2                      # supersampling factor for anti-aliasing
CW, CH = W * SS, H * SS


def C(hexstr, a=255):
    h = hexstr.lstrip('#')
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), a)


# ---- palette -------------------------------------------------------------
INK      = C('#4a2c20')     # warm dark-brown outline
CREAM    = C('#fff4dd')
WALL_TOP = C('#ffe9c4')
WALL_BOT = C('#ffd9a3')
ARCH_IN  = C('#fff7e3')
ARCH_RIM = C('#eda06a')
WOOD     = C('#b97748')
WOOD_D   = C('#9a5f36')
TEAL     = C('#2fa8a0')
TEAL_D   = C('#1f7d78')
TEAL_L   = C('#7fd8cf')
SCREEN   = C('#21303e')
EYE_W    = C('#ffffff')
BLUSH    = C('#ff9d9d')
RED      = C('#e14b4b')
RED_D    = C('#b93434')
CRUST    = C('#dd9040')
CRUST_D  = C('#b96a26')
CRUST_L  = C('#f4b968')
SCORE    = C('#ffe3ae')
FLOUR    = C('#ffffff')
GOLD     = C('#ffc93c')


_TABLE_CACHE = {}


def _blend_tables(r, g, b, a):
    key = (r, g, b, a)
    tabs = _TABLE_CACHE.get(key)
    if tabs is None:
        ia = 255 - a
        tabs = tuple(bytes((s * a + v * ia) // 255 for v in range(256))
                     for s in (r, g, b))
        _TABLE_CACHE[key] = tabs
    return tabs


class Canvas:
    def __init__(self):
        self.px = bytearray(CW * CH * 3)

    # -- low level ---------------------------------------------------------
    def _span(self, y, x0, x1, col):
        """Fill horizontal span [x0,x1) on row y (device pixels)."""
        if y < 0 or y >= CH:
            return
        x0 = max(0, x0); x1 = min(CW, x1)
        if x1 <= x0:
            return
        r, g, b, a = col
        base = (y * CW + x0) * 3
        n = x1 - x0
        if a >= 255:
            self.px[base:base + n * 3] = bytes((r, g, b)) * n
        else:
            # per-channel blend via cached 256-entry translation tables,
            # applied to strided slices at C speed
            tabs = _blend_tables(r, g, b, a)
            px = self.px
            end = base + n * 3
            for ch in range(3):
                px[base + ch:end:3] = bytes(px[base + ch:end:3]).translate(tabs[ch])

    def vgradient(self, y0, y1, top, bot):
        for yy in range(int(y0 * SS), int(y1 * SS)):
            t = (yy / SS - y0) / max(1.0, (y1 - y0))
            col = tuple(int(top[i] + (bot[i] - top[i]) * t) for i in range(3)) + (255,)
            self._span(yy, 0, CW, col)

    # -- shapes (all coordinates in 1024-space) ----------------------------
    def polygon(self, pts, col):
        pts = [(x * SS, y * SS) for x, y in pts]
        ys = [p[1] for p in pts]
        y_lo, y_hi = int(min(ys)), int(max(ys))
        n = len(pts)
        for y in range(y_lo, y_hi + 1):
            yc = y + 0.5
            xs = []
            for i in range(n):
                x1, y1 = pts[i]
                x2, y2 = pts[(i + 1) % n]
                if (y1 <= yc < y2) or (y2 <= yc < y1):
                    xs.append(x1 + (yc - y1) * (x2 - x1) / (y2 - y1))
            xs.sort()
            for i in range(0, len(xs) - 1, 2):
                self._span(y, int(xs[i]), int(xs[i + 1]) + 1, col)

    def ellipse(self, cx, cy, rx, ry, col):
        y_lo = int((cy - ry) * SS); y_hi = int((cy + ry) * SS)
        for y in range(y_lo, y_hi + 1):
            t = ((y + 0.5) / SS - cy) / ry
            if abs(t) >= 1:
                continue
            dx = rx * math.sqrt(1 - t * t)
            self._span(y, int((cx - dx) * SS), int((cx + dx) * SS) + 1, col)

    def circle(self, cx, cy, r, col):
        self.ellipse(cx, cy, r, r, col)

    def rrect(self, x, y, w, h, rad, col):
        self.polygon([(x + rad, y), (x + w - rad, y), (x + w, y + rad),
                      (x + w, y + h - rad), (x + w - rad, y + h),
                      (x + rad, y + h), (x, y + h - rad), (x, y + rad)], col)
        for cx, cy in ((x + rad, y + rad), (x + w - rad, y + rad),
                       (x + w - rad, y + h - rad), (x + rad, y + h - rad)):
            self.circle(cx, cy, rad, col)

    def capsule(self, x1, y1, x2, y2, r, col):
        """Thick line segment with round caps.

        Per row the covered x-set is the union of at most three intervals
        (the strip around the segment clipped to its projection range, plus
        a disc at each endpoint), solved analytically.
        """
        y_lo = int((min(y1, y2) - r) * SS); y_hi = int((max(y1, y2) + r) * SS)
        dx, dy = x2 - x1, y2 - y1
        L2 = dx * dx + dy * dy
        L = math.sqrt(L2)
        for y in range(y_lo, y_hi + 1):
            py = (y + 0.5) / SS
            ivs = []
            for ex, ey in ((x1, y1), (x2, y2)):            # endpoint discs
                ddy = py - ey
                if abs(ddy) < r:
                    w = math.sqrt(r * r - ddy * ddy)
                    ivs.append((ex - w, ex + w))
            if L > 0:                                      # strip
                lo, hi = -1e18, 1e18
                if abs(dy) > 1e-9:
                    c = x1 + (py - y1) * dx / dy
                    w = r * L / abs(dy)
                    lo, hi = c - w, c + w
                elif abs(py - y1) > r:
                    lo, hi = 1.0, -1.0                     # empty
                if abs(dx) > 1e-9:                         # projection clip
                    a = x1 - (py - y1) * dy / dx
                    b = x1 + (L2 - (py - y1) * dy) / dx
                    lo = max(lo, min(a, b)); hi = min(hi, max(a, b))
                elif not (min(y1, y2) <= py <= max(y1, y2)):
                    lo, hi = 1.0, -1.0
                if hi >= lo:
                    ivs.append((lo, hi))
            if not ivs:
                continue
            ivs.sort()
            cs, ce = ivs[0]
            for s, e in ivs[1:]:
                if s <= ce:
                    ce = max(ce, e)
                else:
                    self._span(y, int(cs * SS), int(ce * SS) + 1, col)
                    cs, ce = s, e
            self._span(y, int(cs * SS), int(ce * SS) + 1, col)

    def polyline(self, pts, r, col, closed=False):
        seq = list(pts) + ([pts[0]] if closed else [])
        for (x1, y1), (x2, y2) in zip(seq, seq[1:]):
            self.capsule(x1, y1, x2, y2, r, col)
        for x, y in pts:
            self.circle(x, y, r, col)

    def ellipse_outline(self, cx, cy, rx, ry, r, col, a0=0.0, a1=2 * math.pi):
        steps = max(24, int(abs(a1 - a0) * max(rx, ry) / 16))
        pts = [(cx + rx * math.cos(a0 + (a1 - a0) * i / steps),
                cy + ry * math.sin(a0 + (a1 - a0) * i / steps))
               for i in range(steps + 1)]
        self.polyline(pts, r, col)

    def soft_blob(self, cx, cy, rx, ry, col, alpha):
        """Layered translucent ellipses -> soft shadow / glow."""
        for i in range(10, 0, -1):
            t = i / 10
            self.ellipse(cx, cy, rx * t, ry * t,
                         (col[0], col[1], col[2], max(1, int(alpha / 5))))


def bez(p0, p1, p2, p3, n=28):
    pts = []
    for i in range(n + 1):
        t = i / n; u = 1 - t
        pts.append((u**3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t**3 * p3[0],
                    u**3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t**3 * p3[1]))
    return pts


def star(cv, cx, cy, r, col):
    pts = []
    for i in range(8):
        ang = math.pi / 4 * i - math.pi / 2
        rad = r if i % 2 == 0 else r * 0.32
        pts.append((cx + rad * math.cos(ang), cy + rad * math.sin(ang)))
    cv.polygon(pts, col)


# ---- scene ---------------------------------------------------------------
def draw():
    cv = Canvas()

    # wall + faint tiles
    cv.vgradient(0, 1024, WALL_TOP, WALL_BOT)
    tile = C('#f2c184', 90)
    for x in range(64, 1024, 128):
        cv.capsule(x, 0, x, 800, 2, tile)
    for y in range(64, 800, 128):
        cv.capsule(0, y, 1024, y, 2, tile)

    # arched oven-window halo behind the hero (silhouette stage)
    arch = bez((512, 36), (220, 36), (138, 200), (138, 470)) + \
           [(138, 800), (886, 800), (886, 470)] + \
           bez((886, 470), (886, 200), (804, 36), (512, 36))
    cv.polygon([(x + 14, y + 10) for x, y in arch], C('#d98d54', 120))  # drop shade
    cv.polygon(arch, ARCH_RIM)
    inner = bez((512, 70), (252, 70), (172, 216), (172, 470)) + \
            [(172, 800), (852, 800), (852, 470)] + \
            bez((852, 470), (852, 216), (772, 70), (512, 70))
    cv.polygon(inner, ARCH_IN)
    cv.soft_blob(512, 430, 330, 330, C('#ffd98f'), 60)   # warm glow

    # counter
    cv.polygon([(0, 800), (1024, 800), (1024, 1024), (0, 1024)], WOOD)
    cv.polygon([(0, 800), (1024, 800), (1024, 826), (0, 826)], C('#cf8f5c'))
    for x in (150, 420, 700, 920):
        cv.capsule(x, 838, x - 30, 1024, 3, C('#8a552e', 160))
    cv.capsule(0, 802, 1024, 802, 4, INK)

    # ground shadow
    cv.soft_blob(512, 918, 300, 46, C('#7a4a26'), 110)

    # ---- arms (behind loaf, in front of body sides) drawn later in part --
    # legs + feet
    for sx in (-1, 1):
        cv.capsule(512 + sx * 62, 838, 512 + sx * 78, 892, 26, TEAL_D)
        cv.ellipse(512 + sx * 88, 906, 62, 26, INK)
        cv.ellipse(512 + sx * 88, 900, 58, 24, RED)
        cv.ellipse(512 + sx * 70, 892, 26, 10, C('#ff8a7a'))

    # body
    cv.rrect(408, 676, 208, 176, 58, INK)
    cv.rrect(416, 684, 192, 160, 52, TEAL)
    cv.ellipse(470, 724, 52, 30, C('#8fe3da', 140))          # sheen
    # apron
    apron = [(466, 706), (558, 706)] + \
            bez((558, 706), (584, 756), (592, 806), (562, 840)) + \
            bez((562, 840), (530, 852), (494, 852), (462, 840)) + \
            bez((462, 840), (432, 806), (440, 756), (466, 706))
    cv.polygon(apron, CREAM)
    cv.polyline(apron, 4, C('#e3c493'), closed=True)
    cv.capsule(472, 710, 452, 678, 9, CREAM)                  # apron straps
    cv.capsule(552, 710, 572, 678, 9, CREAM)
    cv.rrect(478, 788, 68, 42, 12, C('#ffe9c4'))              # pocket
    cv.polyline([(478, 800), (546, 800)], 4, C('#e3c493'))
    star(cv, 512, 748, 16, GOLD)                              # proud badge
    # neckerchief
    cv.polygon([(452, 668), (572, 668), (512, 736)], RED)
    cv.polygon([(452, 668), (572, 668), (512, 736)], C('#000000', 0))
    cv.circle(512, 678, 17, RED_D)
    cv.circle(506, 672, 6, C('#ff9a8a'))

    # ---- arms raised high, straining a little ---------------------------
    # left arm up to loaf underside, right arm up to the droopy side
    for (sx, hx, hy) in ((-1, 315, 478), (1, 735, 522)):
        ex, ey = 512 + sx * 188, 618          # elbow out wide
        cv.capsule(512 + sx * 92, 712, ex, ey, 30, INK)
        cv.capsule(ex, ey, hx, hy, 28, INK)
        cv.capsule(512 + sx * 92, 712, ex, ey, 23, TEAL)
        cv.capsule(ex, ey, hx, hy, 21, TEAL)
        cv.circle(ex, ey, 27, TEAL_D)         # elbow joint
        cv.circle(ex, ey, 12, TEAL_L)

    # ---- THE LOAF: huge, lopsided, drooping on the right ----------------
    loaf = []
    loaf += bez((240, 455), (198, 330), (268, 196), (398, 150))     # left bulge rears up
    loaf += bez((398, 150), (448, 132), (492, 152), (536, 182))     # proud ear, then a saddle dip
    loaf += bez((536, 182), (618, 196), (706, 238), (782, 318))     # smaller right hump slides down
    loaf += bez((782, 318), (862, 402), (888, 496), (848, 552))     # droopy lobe flops BELOW the belly
    loaf += bez((848, 552), (812, 588), (740, 562), (694, 524))     # lobe underside
    loaf += bez((694, 524), (560, 532), (380, 512), (296, 488))     # belly sags toward the droop
    loaf += bez((296, 488), (262, 480), (244, 470), (240, 455))
    cv.polygon([(x, y + 16) for x, y in loaf], C('#8a4f1c', 90))    # soft drop shade
    cv.polygon(loaf, CRUST)
    # darker baked underside band
    under = bez((266, 452), (430, 508), (640, 532), (762, 528)) + \
            bez((762, 528), (640, 576), (400, 556), (304, 500)) + \
            bez((304, 500), (280, 486), (266, 470), (266, 452))
    cv.polygon(under, C('#c4742e', 200))
    # golden highlight on the proud bulge
    cv.soft_blob(410, 232, 180, 92, CRUST_L, 115)
    cv.soft_blob(690, 320, 110, 72, CRUST_L, 60)
    # outline
    cv.polyline(loaf, 7, INK, closed=True)
    # scoring slashes (pale, opening like little smiles)
    for (x, y, s, tilt) in ((348, 252, 0.9, -0.62), (486, 206, 1.0, -0.58),
                            (624, 238, 0.95, -0.5), (742, 322, 0.75, -0.3)):
        pts = []
        for i in range(21):
            t = i / 20
            lx = (t - 0.5) * 118 * s
            ly = -math.sin(t * math.pi) * 18 * s
            pts.append((x + lx * math.cos(tilt) - ly * math.sin(tilt),
                        y + lx * math.sin(tilt) + ly * math.cos(tilt)))
        cv.polyline(pts, 10 * s, CRUST_D)
        cv.polyline([(px, py - 4) for px, py in pts], 7.5 * s, SCORE)
    # crust speckles
    seed = 7
    for _ in range(42):
        seed = (seed * 1103515245 + 12345) % (2 ** 31)
        x = 270 + seed % 560
        seed = (seed * 1103515245 + 12345) % (2 ** 31)
        y = 180 + seed % 300
        if y < 500 - abs(x - 520) * 0.32:
            cv.circle(x, y, 2 + seed % 3, C('#a55d20', 85))
    # flour dusting on top of the loaf
    for (x, y, r) in ((330, 200, 42), (438, 166, 34), (560, 196, 26)):
        cv.soft_blob(x, y, r, r * 0.45, FLOUR, 95)

    # hands gripping the loaf underside (drawn over crust)
    for (hx, hy) in ((315, 484), (735, 528)):
        for fx in (-17, 0, 17):                     # fingertips over the crust
            cv.capsule(hx + fx, hy - 2, hx + fx * 1.1, hy - 26, 9.5, INK)
            cv.capsule(hx + fx, hy - 2, hx + fx * 1.1, hy - 26, 7, TEAL_L)
        cv.ellipse(hx, hy + 6, 36, 30, INK)         # palm cupping underneath
        cv.ellipse(hx, hy + 4, 30, 24, TEAL_L)
        cv.circle(hx - 10, hy - 2, 8, C('#d8fffb'))

    # ---- head ------------------------------------------------------------
    # ear caps / side dials
    for sx in (-1, 1):
        cv.circle(512 + sx * 158, 596, 34, INK)
        cv.circle(512 + sx * 158, 596, 27, RED)
        cv.circle(512 + sx * 158, 596, 12, C('#ffd166'))
    cv.rrect(356, 492, 312, 196, 74, INK)
    cv.rrect(364, 500, 296, 180, 68, TEAL)
    cv.ellipse(440, 536, 84, 30, C('#8fe3da', 130))           # head sheen
    # face screen
    cv.rrect(394, 528, 236, 132, 52, SCREEN)
    cv.ellipse(470, 556, 66, 20, C('#3d5a70', 160))           # screen gloss
    # eyes: big, looking UP at the loaf, starry with pride
    for sx in (-1, 1):
        ex = 512 + sx * 56
        cv.ellipse(ex, 582, 27, 34, EYE_W)
        cv.ellipse(ex + sx * 3, 564, 15, 20, C('#1b2733'))    # pupil high = looking up
        cv.circle(ex - 4, 556, 6, EYE_W)
        cv.circle(ex + 7, 578, 3.5, EYE_W)
    # raised proud brows
    cv.polyline(bez((420, 540), (446, 526), (478, 526), (492, 538)), 7, C('#bfeee9'))
    cv.polyline(bez((532, 538), (546, 526), (578, 526), (604, 540)), 7, C('#bfeee9'))
    # open delighted smile
    mouth = bez((466, 614), (484, 656), (540, 656), (558, 614)) + \
            bez((558, 614), (534, 630), (490, 630), (466, 614))
    cv.polygon(mouth, C('#7a2e2e'))
    cv.ellipse(512, 642, 24, 10, C('#ff8f8f'))                # tongue
    cv.polyline(bez((466, 614), (484, 656), (540, 656), (558, 614)), 6, C('#bfeee9'))
    # blush
    for sx in (-1, 1):
        cv.soft_blob(512 + sx * 92, 622, 27, 16, BLUSH, 200)

    # chef hat, tilted jauntily, flour-dusted
    hat = []
    hat += bez((376, 514), (344, 462), (366, 414), (418, 408))
    hat += bez((418, 408), (432, 376), (484, 372), (504, 400))
    hat += bez((504, 400), (542, 398), (562, 434), (544, 470))
    hat += bez((544, 470), (530, 500), (496, 514), (462, 514))
    hat += bez((462, 514), (424, 516), (390, 518), (376, 514))
    cv.polygon(hat, C('#ffffff'))
    cv.polyline(hat, 6, INK, closed=True)
    cv.rrect(374, 494, 182, 38, 17, INK)
    cv.rrect(380, 499, 170, 28, 13, C('#fdfdfd'))
    cv.polyline([(406, 502), (406, 524)], 4, C('#d9e2e8'))
    cv.polyline([(464, 502), (464, 524)], 4, C('#d9e2e8'))
    cv.polyline([(522, 502), (522, 524)], 4, C('#d9e2e8'))

    # flour on the robot: cap dusting, cheek smudge, body splats
    for (x, y, r) in ((420, 398, 34), (500, 382, 26), (640, 540, 22),
                      (388, 640, 18), (452, 700, 16), (588, 724, 14)):
        cv.soft_blob(x, y, r, r * 0.55, FLOUR, 170)
    cv.circle(618, 616, 10, C('#ffffff', 220))                # cheek flour blob
    cv.circle(632, 604, 6, C('#ffffff', 200))

    # flour puffs bursting around the hands + falling dust
    for (x, y, r) in ((268, 420, 30), (300, 386, 20), (776, 448, 28),
                      (806, 414, 18), (214, 520, 16), (826, 540, 15)):
        cv.soft_blob(x, y, r, r * 0.8, FLOUR, 95)
    seed = 99
    for _ in range(70):
        seed = (seed * 1103515245 + 12345) % (2 ** 31)
        x = 180 + seed % 670
        seed = (seed * 1103515245 + 12345) % (2 ** 31)
        y = 90 + seed % 720
        cv.circle(x, y, 2 + seed % 4, C('#ffffff', 150))

    # sweat drops flying off: this loaf is HEAVY
    for (x, y, s, flip) in ((292, 580, 0.9, -1), (740, 596, 0.75, 1), (266, 652, 0.6, -1)):
        drop = bez((x, y - 30 * s), (x + 20 * s * flip, y - 2 * s),
                   (x + 16 * s * flip, y + 22 * s), (x, y + 24 * s)) + \
               bez((x, y + 24 * s), (x - 16 * s * flip, y + 22 * s),
                   (x - 20 * s * flip, y - 2 * s), (x, y - 30 * s))
        cv.polygon(drop, C('#7fd4f7'))
        cv.polyline(drop, 4, C('#3d8fc4'), closed=True)
        cv.circle(x - 5 * s * flip, y + 8 * s, 4.5 * s, EYE_W)

    # sparkles of pride
    for (x, y, r) in ((176, 300, 30), (884, 262, 34), (856, 612, 24),
                      (158, 640, 22), (660, 96, 20)):
        star(cv, x, y, r, GOLD)
        star(cv, x, y, r * 0.45, C('#fff3c4'))

    # counter props: flour sack (left), rolling pin (right)
    sack = bez((96, 884), (84, 812), (110, 772), (152, 768)) + \
           bez((152, 768), (196, 772), (220, 812), (208, 884)) + \
           bez((208, 884), (170, 898), (134, 898), (96, 884))
    cv.polygon(sack, C('#e8d3ac'))
    cv.polyline(sack, 6, INK, closed=True)
    cv.ellipse(152, 776, 44, 16, FLOUR)                       # flour mounded in sack
    cv.polyline(bez((112, 806), (140, 822), (168, 822), (194, 806)), 6, C('#c8a86e'))
    star(cv, 152, 848, 18, C('#c98d4e'))
    cv.soft_blob(152, 904, 84, 18, FLOUR, 150)                # spilled flour
    # rolling pin
    cv.capsule(792, 894, 942, 866, 29, INK)
    cv.capsule(792, 894, 942, 866, 23, C('#e6b877'))
    cv.capsule(756, 901, 796, 893, 12, C('#a55d20'))
    cv.capsule(938, 867, 978, 859, 12, C('#a55d20'))
    cv.soft_blob(866, 912, 90, 15, FLOUR, 130)
    # flour footprints marching to the counter edge
    for (x, y) in ((404, 950), (468, 972), (548, 956), (618, 976)):
        cv.ellipse(x, y, 20, 11, C('#ffffff', 170))

    # gentle corner shade
    for (x, y) in ((0, 0), (1024, 0), (0, 1024), (1024, 1024)):
        cv.soft_blob(x, y, 330, 330, C('#8a4f1c'), 42)
    return cv


def downsample(cv):
    """2x2 box filter to 1024x1024 RGB bytes.

    Each source byte is widened into a 16-bit lane of a big integer, so a
    whole row pair is summed (vertically, then horizontally via a 48-bit
    shift = one pixel) at C speed; lane sums stay under 1024, so no lane
    ever carries into its neighbour.
    """
    src = cv.px
    stride = CW * 3
    out = bytearray(W * H * 3)
    for y in range(H):
        r0 = (2 * y) * stride
        e0 = bytearray(stride * 2); e0[1::2] = src[r0:r0 + stride]
        e1 = bytearray(stride * 2); e1[1::2] = src[r0 + stride:r0 + 2 * stride]
        s = int.from_bytes(e0, 'big') + int.from_bytes(e1, 'big')
        s = (s + (s >> 48)) >> 2
        low = s.to_bytes(stride * 2, 'big')[1::2]   # odd pixels hold pair sums
        o = y * W * 3
        out[o:o + W * 3:3]     = low[3::6]
        out[o + 1:o + W * 3:3] = low[4::6]
        out[o + 2:o + W * 3:3] = low[5::6]
    return bytes(out)


def write_png(path, rgb):
    raw = bytearray()
    row = W * 3
    for y in range(H):
        raw.append(0)
        raw += rgb[y * row:(y + 1) * row]
    def chunk(tag, data):
        c = struct.pack('>I', len(data)) + tag + data
        return c + struct.pack('>I', zlib.crc32(tag + data) & 0xffffffff)
    png = b'\x89PNG\r\n\x1a\n'
    png += chunk(b'IHDR', struct.pack('>IIBBBBB', W, H, 8, 2, 0, 0, 0))
    png += chunk(b'IDAT', zlib.compress(bytes(raw), 9))
    png += chunk(b'IEND', b'')
    with open(path, 'wb') as f:
        f.write(png)
    return len(png)


def main(argv):
    out_dir = os.environ.get('MAKEFUN_OUTPUT_DIR') or '/output'
    if '--output' in argv:
        out_dir = argv[argv.index('--output') + 1]
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, 'entry.png')
    n = write_png(path, downsample(draw()))
    print(f'wrote {path} ({W}x{H}, {n} bytes)')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
