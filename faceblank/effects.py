"""The four looks. Every effect first REPLACES the face with a smooth fill, so
nothing of the original face survives underneath, then adds its own character.

All functions take float32 BGR arrays:
    roi    - the crop around the face
    m      - HxW float mask (1 = face, feathered edge, fingers already cut out)
    field  - smooth skin-toned fill matched to this face's lighting
    ctx    - dict: w (face width px), t (frame no.), rng, intensity, grain
"""
import math

import cv2
import numpy as np


def _blend(roi, fill, m):
    m3 = m[:, :, None]
    return roi * (1 - m3) + fill * m3


def blank(roi, m, field, ctx):
    fill = field
    g = ctx["grain"]
    if g > 0:
        n = np.random.normal(0, g, roi.shape[:2]).astype(np.float32)
        n = cv2.GaussianBlur(n, (0, 0), 0.6) * 1.6
        fill = fill + n[:, :, None]
    return _blend(roi, fill, m)


def scratch(roi, m, field, ctx):
    """Looks like the face was scratched off the plate. The scratches are
    redrawn every couple of frames so they keep shifting."""
    rng, w, k = ctx["rng"], ctx["w"], ctx["intensity"]
    H, W = m.shape

    # Bare "emulsion removed" surface: darker, desaturated version of the fill
    grey = field.mean(2, keepdims=True)
    base = (0.5 * field + 0.5 * grey) * 0.72
    base = base + rng.normal(0, 3, (H, W, 1)).astype(np.float32)

    # Ragged outer edge, always fully covering the core of the face
    core = (m > 0.5).astype(np.uint8)
    big = cv2.GaussianBlur(m, (0, 0), max(2.0, 0.05 * w))
    lr = rng.random((H // 6 + 2, W // 6 + 2)).astype(np.float32)
    nz = cv2.resize(lr, (W, H), interpolation=cv2.INTER_CUBIC)
    mr = np.clip((big + (nz - 0.5) * 0.9 - 0.42) * 5 + 0.5, 0, 1)
    ek = max(3, int(0.08 * w)) | 1
    inner = cv2.erode(core, np.ones((ek, ek), np.uint8)).astype(np.float32)
    mr = np.maximum(mr, inner)

    canvas = np.clip(_blend(roi, base, mr), 0, 255).astype(np.uint8)
    lum = float(field.mean())

    def colour(light):
        if light:
            v = min(240.0, lum + rng.uniform(30, 95))
            return (v * 0.93, v * 0.97, v)
        v = lum * rng.uniform(0.15, 0.5)
        return (v, v, v)

    mains = [rng.uniform(25, 55), rng.uniform(115, 145)]
    cx0, cy0 = W / 2, H / 2

    def seg(cx, cy, a, L, col, thick=1):
        dx, dy = math.cos(a) * L / 2, math.sin(a) * L / 2
        cv2.line(canvas, (int(cx - dx), int(cy - dy)),
                 (int(cx + dx), int(cy + dy)), col, thick, cv2.LINE_AA)

    # bundles of near-parallel scratches, like a hand raking across the plate
    for _ in range(int(20 * k)):
        a = math.radians(mains[rng.integers(0, 2)] + rng.normal(0, 10)
                         if rng.random() < 0.8 else rng.uniform(0, 180))
        cx = cx0 + rng.uniform(-0.5, 0.5) * w
        cy = cy0 + rng.uniform(-0.6, 0.6) * w
        n = int(rng.integers(5, 14))
        gap = rng.uniform(0.008, 0.02) * w
        base_L = rng.uniform(0.25, 0.8) * w
        nx, ny = -math.sin(a), math.cos(a)
        for i in range(n):
            off = (i - n / 2) * gap + rng.normal(0, gap * 0.4)
            seg(cx + nx * off, cy + ny * off, a + rng.normal(0, 0.03),
                base_L * rng.uniform(0.6, 1.2),
                colour(rng.random() < 0.65), 1)
    # loose strays
    for _ in range(int(70 * k)):
        a = math.radians(rng.uniform(0, 180))
        seg(cx0 + rng.uniform(-0.55, 0.55) * w,
            cy0 + rng.uniform(-0.65, 0.65) * w, a,
            rng.uniform(0.1, 0.5) * w, colour(rng.random() < 0.6), 1)
    # a few deeper, wobbly gouges
    for _ in range(int(4 * k)):
        x = cx0 + rng.uniform(-0.5, 0.5) * w
        y = cy0 + rng.uniform(-0.6, 0.6) * w
        a = math.radians(mains[rng.integers(0, 2)] + rng.normal(0, 12))
        pts = []
        for _s in range(int(rng.integers(5, 10))):
            pts.append((int(x), int(y)))
            a += rng.normal(0, 0.3)
            x += math.cos(a) * 0.1 * w
            y += math.sin(a) * 0.1 * w
        cv2.polylines(canvas, [np.array(pts, np.int32).reshape(-1, 1, 2)],
                      False, colour(rng.random() < 0.4), 2, cv2.LINE_AA)
    canvas = cv2.GaussianBlur(canvas, (0, 0), 0.5)

    # lines only live on/near the face
    dk = max(3, int(0.07 * w)) | 1
    clip = cv2.dilate(core, np.ones((dk, dk), np.uint8)).astype(np.float32)
    clip = cv2.GaussianBlur(clip, (0, 0), 2.0)
    return _blend(roi, canvas.astype(np.float32), np.maximum(clip, mr))


def grain(roi, m, field, ctx):
    """Absurdly high-ISO noise over the face, fading out around it."""
    rng, w, k = ctx["rng"], ctx["w"], ctx["intensity"]
    H, W = m.shape
    amp = 55 + 55 * k
    luma = rng.normal(0, amp, (H, W, 1)).astype(np.float32)
    chroma = rng.normal(0, amp, (H, W, 3)).astype(np.float32)
    coarse = cv2.resize(rng.normal(0, amp * 0.9, (H // 2 + 1, W // 2 + 1))
                        .astype(np.float32), (W, H))[:, :, None]
    noise = 0.55 * luma + 0.35 * chroma + 0.5 * coarse
    sp = rng.random((H, W, 1))
    noise = np.where(sp < 0.025, -255.0, np.where(sp > 0.975, 255.0, noise))

    dk = max(3, int(0.10 * w)) | 1
    halo = cv2.dilate((m > 0.5).astype(np.float32), np.ones((dk, dk), np.uint8))
    halo = cv2.GaussianBlur(halo, (0, 0), max(2.0, 0.09 * w))
    halo = np.maximum(halo, m)[:, :, None]
    # face is first replaced by the smooth fill, then noise is added on top
    base = _blend(roi, field, m)
    return base + noise * halo


def smear(roi, m, field, ctx):
    """Massive directional smear, like dragging a wet thumb across the face."""
    w, t, k = ctx["w"], ctx["t"], ctx["intensity"]
    H, W = m.shape
    base = _blend(roi, field, m)

    # The smear is soft anyway, so compute it at reduced size for speed.
    f = 0.5 if max(H, W) > 200 else 1.0
    sb = cv2.resize(base, (max(2, int(W * f)), max(2, int(H * f))),
                    interpolation=cv2.INTER_AREA) if f != 1.0 else base
    sh, sw = sb.shape[:2]
    sw_face = w * f

    L = int(min(sw_face * 1.5 * k, min(sh, sw) - 2))
    L = max(9, L | 1)
    ang = math.radians(10 + 7 * math.sin(t * 0.07))
    ker = np.zeros((L, L), np.float32)
    c = L // 2
    dx, dy = math.cos(ang) * c, math.sin(ang) * c
    cv2.line(ker, (int(c - dx), int(c - dy)), (int(c + dx), int(c + dy)), 1.0, 1)
    ker /= max(ker.sum(), 1e-6)
    sm = cv2.filter2D(sb, -1, ker, borderType=cv2.BORDER_REPLICATE)

    # streaky texture along the drag direction (paint-dragged look)
    rng = ctx["rng"]
    sk = max(5, (L // 3) | 1)
    k2 = np.zeros((sk, sk), np.float32)
    c2 = sk // 2
    cv2.line(k2, (int(c2 - math.cos(ang) * c2), int(c2 - math.sin(ang) * c2)),
             (int(c2 + math.cos(ang) * c2), int(c2 + math.sin(ang) * c2)), 1.0, 1)
    k2 /= max(k2.sum(), 1e-6)
    streak = cv2.filter2D(rng.normal(0, 1, (sh, sw)).astype(np.float32), -1, k2,
                          borderType=cv2.BORDER_REFLECT)
    streak = streak / (streak.std() + 1e-6)
    lum_s = sm.mean(2, keepdims=True)
    sm = sm + streak[:, :, None] * (0.22 * lum_s + 6)

    # wet, wavy drag
    A, P = 0.03 * sw_face * k, max(10.0, 0.55 * sw_face)
    ys, xs = np.mgrid[0:sh, 0:sw].astype(np.float32)
    mx = xs + A * np.sin(2 * math.pi * ys / P + t * 0.12)
    my = ys + 0.35 * A * np.sin(2 * math.pi * xs / P + t * 0.09)
    sm = cv2.remap(sm, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    if f != 1.0:
        sm = cv2.resize(sm, (W, H), interpolation=cv2.INTER_LINEAR)

    dk = max(3, int(0.22 * w)) | 1
    ws = cv2.dilate((m > 0.5).astype(np.float32), np.ones((dk, dk), np.uint8))
    ws = cv2.GaussianBlur(ws, (0, 0), max(2.0, 0.18 * w))
    ws = np.clip(ws * 1.4, 0, 1)
    ws = np.maximum(ws, m)
    return _blend(base, sm, ws)


EFFECTS = {"blank": blank, "scratch": scratch, "grain": grain, "smear": smear}
# how far beyond the face (as a fraction of its width) each effect needs room
MARGIN = {"blank": 0.15, "scratch": 0.25, "grain": 0.35, "smear": 1.1}
