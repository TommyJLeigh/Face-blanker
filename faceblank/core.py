"""Per-frame pipeline: find faces -> track -> fill/distort -> frame out."""
import cv2
import numpy as np

from faceblank import effects
from faceblank.finder import Finder


def _iou(a, b):
    x1, y1 = max(a[0], b[0]), max(a[1], b[1])
    x2, y2 = min(a[0] + a[2], b[0] + b[2]), min(a[1] + a[3], b[1] + b[3])
    inter = max(0, x2 - x1) * max(0, y2 - y1)
    u = a[2] * a[3] + b[2] * b[3] - inter
    return inter / u if u else 0


def _bbox(c):
    return cv2.boundingRect(c.astype(np.float32))


class Tracker:
    """Smooths outlines between frames and keeps a face covered for a few
    frames after the detector loses it."""

    def __init__(self, hold=6, smooth=0.45):
        self.tracks, self.hold, self.smooth = [], hold, smooth
        self._next = 0

    def update(self, contours):
        used = set()
        for t in self.tracks:
            tb = _bbox(t["contour"])
            best, bi = 0.15, None
            for i, c in enumerate(contours):
                if i in used:
                    continue
                s = _iou(tb, _bbox(c))
                if s > best:
                    best, bi = s, i
            if bi is None:
                t["missed"] += 1
            else:
                used.add(bi)
                c = contours[bi]
                if c.shape == t["contour"].shape:
                    t["contour"] = self.smooth * t["contour"] + \
                        (1 - self.smooth) * c
                else:
                    t["contour"] = c
                t["missed"] = 0
        for i, c in enumerate(contours):
            if i not in used:
                self.tracks.append({"contour": c.copy(), "missed": 0,
                                    "color": None, "id": self._next})
                self._next += 1
        self.tracks = [t for t in self.tracks if t["missed"] <= self.hold]
        return self.tracks


def skin_field(roi, core, w, track):
    """Smooth colour field matched to the face's own lighting: the skin pixels
    (minus eyes, brows, lips, shadows) blurred across the whole face."""
    m = core > 0.5
    if m.sum() < 30:
        return np.full(roi.shape, 160, np.float32)
    lum = roi.mean(2)
    med_l = np.median(lum[m])
    mad = np.median(np.abs(lum[m] - med_l)) + 1.0
    keep = m & (np.abs(lum - med_l) < 2.2 * mad + 6)
    if keep.sum() < 30:
        keep = m
    med = np.median(roi[keep], axis=0)
    track["color"] = med if track["color"] is None else \
        0.9 * track["color"] + 0.1 * med
    # The field is very smooth, so compute it at low resolution (fast).
    H, W = keep.shape
    f = min(1.0, 64.0 / max(w, 1))
    sw, sh = max(2, int(W * f)), max(2, int(H * f))
    kf = cv2.resize(keep.astype(np.float32), (sw, sh),
                    interpolation=cv2.INTER_AREA)
    sr = cv2.resize(roi, (sw, sh), interpolation=cv2.INTER_AREA)
    sigma = max(2.0, 0.22 * w * f)
    num = cv2.GaussianBlur(sr * kf[:, :, None], (0, 0), sigma)
    den = cv2.GaussianBlur(kf, (0, 0), sigma)[:, :, None]
    field = np.where(den > 0.03, num / np.maximum(den, 1e-3), med)
    field = cv2.resize(field.astype(np.float32), (W, H),
                       interpolation=cv2.INTER_LINEAR)
    return (0.75 * field + 0.25 * track["color"]).astype(np.float32)


class FaceBlanker:
    """Frame in, anonymised frame out."""

    def __init__(self, pad=0.06, hold=6, score=0.6, grain=2.0,
                 effect="blank", intensity=1.0, hands=True):
        self.pad, self.grain = pad, grain
        self.effect, self.intensity, self.hands = effect, intensity, hands
        self.finder = Finder(score, use_hands=True)
        self.tracker = Tracker(hold)
        self.t = 0
        self._mosh = {}            # face id -> effects.MoshState
        self._last_g = self._prev_g = self._cur_g = None
        self._fscale = 1.0

    @property
    def mode(self):
        return self.finder.mode

    def configure(self, pad=None, hold=None, score=None, grain=None,
                  effect=None, intensity=None, hands=None):
        if pad is not None:
            self.pad = pad
        if hold is not None:
            self.tracker.hold = hold
        if score is not None:
            self.finder.set_score(score)
        if grain is not None:
            self.grain = grain
        if effect is not None:
            if effect != self.effect:
                self._mosh, self._last_g = {}, None
            self.effect = effect
        if intensity is not None:
            self.intensity = intensity
        if hands is not None:
            self.hands = hands

    def process(self, frame):
        self.t += 1
        contours, hand_mask = self.finder.find(frame)
        if not self.hands:
            hand_mask = None
        self._prep_motion(frame)
        tracks = self.tracker.update(contours)
        for tr in tracks:
            self._render(frame, tr, hand_mask)
        live = {t["id"] for t in tracks}
        self._mosh = {i: s for i, s in self._mosh.items() if i in live}
        return frame

    def _prep_motion(self, frame):
        """Keep a small grey copy of this and the previous frame (before we
        draw on it) so the datamosh can measure real movement."""
        if self.effect != "datamosh":
            self._cur_g = self._prev_g = None
            return
        H, W = frame.shape[:2]
        self._fscale = 0.5 if max(H, W) > 640 else 1.0
        g = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        if self._fscale != 1.0:
            g = cv2.resize(g, None, fx=self._fscale, fy=self._fscale,
                           interpolation=cv2.INTER_AREA)
        last = self._last_g
        self._prev_g = last if (last is not None and last.shape == g.shape) \
            else None
        self._cur_g = self._last_g = g

    def _flow(self, rect, gh, gw):
        """Optical flow (pixels per frame, full-res) inside one face region."""
        zero = np.zeros((gh, gw, 2), np.float32)
        if self._prev_g is None or self._cur_g is None:
            return zero
        f = self._fscale
        x0, y0, x1, y1 = [int(v * f) for v in rect]
        a = self._prev_g[y0:y1, x0:x1]
        b = self._cur_g[y0:y1, x0:x1]
        if a.shape[0] < 16 or a.shape[1] < 16 or a.shape != b.shape:
            return zero
        # Blocks only need coarse motion, so measure it on a tiny copy.
        s2 = min(1.0, 96.0 / max(a.shape))
        if s2 < 1.0:
            sz = (max(16, int(a.shape[1] * s2)), max(16, int(a.shape[0] * s2)))
            a = cv2.resize(a, sz, interpolation=cv2.INTER_AREA)
            b = cv2.resize(b, sz, interpolation=cv2.INTER_AREA)
        fl = cv2.calcOpticalFlowFarneback(a, b, None, 0.5, 2, 9, 2, 5, 1.1, 0)
        return cv2.resize(fl, (gw, gh), interpolation=cv2.INTER_LINEAR) / (f * s2)

    def _render(self, frame, tr, hand_mask):
        H, W = frame.shape[:2]
        c = tr["contour"]
        centre = c.mean(0)
        c = centre + (c - centre) * (1 + self.pad)
        x, y, w, h = cv2.boundingRect(c.astype(np.float32))
        if w < 4 or h < 4:
            return
        eff = self.effect if self.effect in effects.EFFECTS else "blank"
        mg = effects.MARGIN[eff] * (max(1.0, self.intensity)
                                    if eff == "smear" else 1.0)
        mx, my = int(mg * w), int(mg * w)
        x0, y0 = max(0, x - mx), max(0, y - my)
        x1, y1 = min(W, x + w + mx), min(H, y + h + my)
        if x1 <= x0 or y1 <= y0:
            return

        gh, gw = y1 - y0, x1 - x0
        local = (c - [x0, y0]).astype(np.float32)
        mask = np.zeros((gh, gw), np.uint8)
        cv2.fillConvexPoly(mask, cv2.convexHull(local).astype(np.int32), 255)
        k = max(3, int(0.035 * w)) | 1
        m = cv2.GaussianBlur(mask, (k, k), 0).astype(np.float32) / 255.0
        core = mask.astype(np.float32) / 255.0

        if hand_mask is not None:  # keep fingers/hands in front of the blank
            hm = hand_mask[y0:y1, x0:x1]
            m = m * (1 - hm)
            core = core * (1 - (hm > 0.3))

        roi = frame[y0:y1, x0:x1].astype(np.float32)
        field = skin_field(roi, core, w, tr)
        ctx = {"w": w, "t": self.t, "intensity": self.intensity,
               "grain": self.grain,
               # scratches/grain re-roll every other frame, per face
               "rng": np.random.default_rng(
                   (self.t // 2) * 1009 + tr["id"] * 7919)}
        if eff == "datamosh":
            st = self._mosh.get(tr["id"])
            if st is None or st.S.shape[:2] != (H, W):
                st = self._mosh[tr["id"]] = effects.MoshState(H, W)
            ctx.update(mosh=st, rect=(x0, y0, x1, y1),
                       flow=self._flow((x0, y0, x1, y1), gh, gw),
                       hand=(hand_mask[y0:y1, x0:x1]
                             if hand_mask is not None else None))
        out = effects.EFFECTS[eff](roi, m, field, ctx)
        frame[y0:y1, x0:x1] = np.clip(out, 0, 255).astype(np.uint8)
