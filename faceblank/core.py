"""Core face detection, tracking and blanking. Shared by the GUI and the CLI."""
import os
import sys
import urllib.request

import cv2
import numpy as np

MODEL_NAME = "face_detection_yunet_2023mar.onnx"
MODEL_URL = ("https://github.com/opencv/opencv_zoo/raw/main/models/"
             "face_detection_yunet/" + MODEL_NAME)


def find_model():
    """Locate the YuNet model: bundled with the app, beside the code, or in
    a per-user cache (downloaded on first use)."""
    candidates = []
    if getattr(sys, "_MEIPASS", None):  # PyInstaller bundle
        candidates.append(os.path.join(sys._MEIPASS, MODEL_NAME))
    here = os.path.dirname(os.path.abspath(__file__))
    candidates += [os.path.join(here, MODEL_NAME),
                   os.path.join(os.path.dirname(here), MODEL_NAME)]
    cache = os.path.join(os.path.expanduser("~"), ".faceblank")
    candidates.append(os.path.join(cache, MODEL_NAME))
    for c in candidates:
        if os.path.exists(c):
            return c
    os.makedirs(cache, exist_ok=True)
    dest = os.path.join(cache, MODEL_NAME)
    urllib.request.urlretrieve(MODEL_URL, dest)
    return dest


class Detector:
    """YuNet (accurate, handles angles) with Haar cascades as a fallback."""

    def __init__(self, score=0.6):
        self.yunet = None
        try:
            self.yunet = cv2.FaceDetectorYN.create(
                find_model(), "", (320, 320), score_threshold=score)
        except Exception as e:
            print(f"YuNet unavailable ({e}); using Haar cascade (less accurate).")
            self.haar = cv2.CascadeClassifier(
                cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
            self.haar_profile = cv2.CascadeClassifier(
                cv2.data.haarcascades + "haarcascade_profileface.xml")

    def set_score(self, score):
        if self.yunet is not None:
            self.yunet.setScoreThreshold(score)

    def __call__(self, frame):
        h, w = frame.shape[:2]
        if self.yunet is not None:
            self.yunet.setInputSize((w, h))
            _, faces = self.yunet.detect(frame)
            if faces is None:
                return []
            return [tuple(map(int, f[:4])) for f in faces]
        gray = cv2.equalizeHist(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY))
        boxes = list(self.haar.detectMultiScale(gray, 1.1, 5, minSize=(40, 40)))
        boxes += list(self.haar_profile.detectMultiScale(gray, 1.1, 5,
                                                         minSize=(40, 40)))
        return [tuple(map(int, b)) for b in boxes]


def iou(a, b):
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    x1, y1 = max(ax, bx), max(ay, by)
    x2, y2 = min(ax + aw, bx + bw), min(ay + ah, by + bh)
    inter = max(0, x2 - x1) * max(0, y2 - y1)
    union = aw * ah + bw * bh - inter
    return inter / union if union else 0


class Tracker:
    """Keeps faces blanked for a few frames after a missed detection and
    smooths box movement so the blank doesn't jitter."""

    def __init__(self, hold=6, smooth=0.6):
        self.tracks = []
        self.hold, self.smooth = hold, smooth

    def update(self, detections):
        used = set()
        for t in self.tracks:
            best, best_i = 0.15, None
            for i, d in enumerate(detections):
                if i in used:
                    continue
                s = iou(tuple(t["box"]), d)
                if s > best:
                    best, best_i = s, i
            if best_i is None:
                t["missed"] += 1
            else:
                used.add(best_i)
                new = np.array(detections[best_i], dtype=float)
                t["box"] = self.smooth * t["box"] + (1 - self.smooth) * new
                t["missed"] = 0
        for i, d in enumerate(detections):
            if i not in used:
                self.tracks.append({"box": np.array(d, dtype=float),
                                    "missed": 0, "color": None})
        self.tracks = [t for t in self.tracks if t["missed"] <= self.hold]
        return self.tracks


def skin_colour(frame, box):
    """Median colour of the cheek/forehead area, favouring skin-like pixels."""
    x, y, w, h = [int(v) for v in box]
    H, W = frame.shape[:2]
    x1, x2 = max(0, x + int(w * 0.2)), min(W, x + int(w * 0.8))
    y1, y2 = max(0, y + int(h * 0.15)), min(H, y + int(h * 0.85))
    roi = frame[y1:y2, x1:x2]
    if roi.size == 0:
        return np.array([150, 170, 200], dtype=float)
    ycrcb = cv2.cvtColor(roi, cv2.COLOR_BGR2YCrCb)
    skin = cv2.inRange(ycrcb, (0, 133, 77), (255, 173, 127)) > 0
    pixels = roi[skin] if skin.sum() > 50 else roi.reshape(-1, 3)
    return np.median(pixels, axis=0)


def blank_face(frame, track, pad=0.15, grain=2.0):
    H, W = frame.shape[:2]
    x, y, w, h = track["box"]
    cx = x + w / 2
    top = y - h * 0.18 * (1 + pad)
    bottom = y + h * (1 + pad * 0.5)
    left = cx - w / 2 * (1 + pad)
    right = cx + w / 2 * (1 + pad)
    cy = (top + bottom) / 2
    axes = (max(1, int((right - left) / 2)), max(1, int((bottom - top) / 2)))

    col = skin_colour(frame, track["box"])
    track["color"] = col if track["color"] is None else \
        0.9 * track["color"] + 0.1 * col
    col = track["color"]

    x0, y0 = max(0, int(left) - 5), max(0, int(top) - 5)
    x1, y1 = min(W, int(right) + 5), min(H, int(bottom) + 5)
    if x1 <= x0 or y1 <= y0:
        return
    gh, gw = y1 - y0, x1 - x0

    mask = np.zeros((gh, gw), np.uint8)
    cv2.ellipse(mask, (int(cx) - x0, int(cy) - y0), axes, 0, 0, 360, 255, -1)

    ramp = np.linspace(6, -12, gh, dtype=np.float32)[:, None, None]
    fill = np.clip(col[None, None, :] + ramp, 0, 255).repeat(gw, axis=1)
    if grain > 0:
        fill = fill + np.random.normal(0, grain, fill.shape)
    fill = np.clip(fill, 0, 255).astype(np.uint8)

    k = max(3, (min(gw, gh) // 12) | 1)
    m = cv2.GaussianBlur(mask, (k, k), 0).astype(np.float32)[:, :, None] / 255.0

    region = frame[y0:y1, x0:x1].astype(np.float32)
    frame[y0:y1, x0:x1] = (fill * m + region * (1 - m)).astype(np.uint8)


class FaceBlanker:
    """Stateful per-frame processor: frame in, blanked frame out."""

    def __init__(self, pad=0.15, hold=6, score=0.6, grain=2.0):
        self.pad, self.grain = pad, grain
        self.detector = Detector(score)
        self.tracker = Tracker(hold)

    def configure(self, pad=None, hold=None, score=None, grain=None):
        if pad is not None:
            self.pad = pad
        if hold is not None:
            self.tracker.hold = hold
        if score is not None:
            self.detector.set_score(score)
        if grain is not None:
            self.grain = grain

    def process(self, frame):
        for t in self.tracker.update(self.detector(frame)):
            blank_face(frame, t, self.pad, self.grain)
        return frame
