"""Finds faces (as outlines) and hands in a frame.

Best path: MediaPipe Face Landmarker gives the true face outline and Hand
Landmarker lets fingers stay in front of the blank. YuNet (and Haar as a last
resort) run alongside as a safety net so a face the landmarker misses is still
covered, using an oriented ellipse instead of the exact outline.
"""
import math
import os
import sys
import urllib.request

import logging

import cv2
import numpy as np

from faceblank import netgate

log = logging.getLogger("faceblank")

MODELS = {
    "face_detection_yunet_2023mar.onnx":
        "https://github.com/opencv/opencv_zoo/raw/main/models/"
        "face_detection_yunet/face_detection_yunet_2023mar.onnx",
    "face_landmarker.task":
        "https://storage.googleapis.com/mediapipe-models/face_landmarker/"
        "face_landmarker/float16/1/face_landmarker.task",
    "hand_landmarker.task":
        "https://storage.googleapis.com/mediapipe-models/hand_landmarker/"
        "hand_landmarker/float16/1/hand_landmarker.task",
}

# Ordered landmark indices of the face outline (forehead -> jaw -> forehead)
FACE_OVAL = [10, 338, 297, 332, 284, 251, 389, 356, 454, 323, 361, 288, 397,
             365, 379, 378, 400, 377, 152, 148, 176, 149, 150, 136, 172, 58,
             132, 93, 234, 127, 162, 21, 54, 103, 67, 109]

FINGERS = [[1, 2, 3, 4], [5, 6, 7, 8], [9, 10, 11, 12], [13, 14, 15, 16],
           [17, 18, 19, 20]]


def find_asset(name):
    """Locate a model file (bundled, beside the code, cached) or download it.
    Returns a path, or None if it can't be had."""
    cands = []
    if getattr(sys, "_MEIPASS", None):
        cands.append(os.path.join(sys._MEIPASS, name))
    here = os.path.dirname(os.path.abspath(__file__))
    cands += [os.path.join(here, name), os.path.join(os.path.dirname(here), name)]
    cache = os.path.join(os.path.expanduser("~"), ".faceblank")
    cands.append(os.path.join(cache, name))
    for c in cands:
        if os.path.exists(c):
            return c
    try:
        netgate.require()   # no internet unless the user turned Online on
        os.makedirs(cache, exist_ok=True)
        dest = os.path.join(cache, name)
        urllib.request.urlretrieve(MODELS[name], dest)
        return dest
    except Exception as e:
        print(f"Could not get {name}: {e}")
        log.warning("Could not get %s: %s", name, e)
        return None


def ellipse_contour(box, lm=None, n=36):
    """Oriented ellipse around a detector box (tilted using the eye line)."""
    x, y, w, h = box
    ang = 0.0
    if lm is not None:
        ang = math.atan2(lm[3] - lm[1], lm[2] - lm[0])
    cx, cy = x + w / 2, y + h * 0.42
    a, b = 0.62 * w, 0.72 * h
    t = np.linspace(0, 2 * math.pi, n, endpoint=False)
    px, py = a * np.cos(t), b * np.sin(t)
    ca, sa = math.cos(ang), math.sin(ang)
    return np.stack([cx + px * ca - py * sa, cy + px * sa + py * ca], 1)


class Finder:
    def __init__(self, score=0.6, use_hands=True):
        self.score, self.use_hands = score, use_hands
        self.yunet = self.haar = self.haar_profile = None
        self.face_lm = self.hand_lm = None
        self._ts = 0
        self.mode = "basic"

        path = find_asset("face_detection_yunet_2023mar.onnx")
        try:
            if path:
                self.yunet = cv2.FaceDetectorYN.create(
                    path, "", (320, 320), score_threshold=score)
        except Exception as e:
            print(f"YuNet unavailable: {e}")
        if self.yunet is None:
            self.haar = cv2.CascadeClassifier(
                cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
            self.haar_profile = cv2.CascadeClassifier(
                cv2.data.haarcascades + "haarcascade_profileface.xml")

        try:
            import mediapipe as mp
            from mediapipe.tasks.python import BaseOptions, vision
            self.mp = mp
            fpath = find_asset("face_landmarker.task")
            if fpath:
                self.face_lm = vision.FaceLandmarker.create_from_options(
                    vision.FaceLandmarkerOptions(
                        base_options=BaseOptions(model_asset_path=fpath),
                        running_mode=vision.RunningMode.VIDEO, num_faces=8,
                        min_face_detection_confidence=0.4,
                        min_face_presence_confidence=0.4,
                        min_tracking_confidence=0.4))
                self.mode = "precise"
            hpath = find_asset("hand_landmarker.task") if use_hands else None
            if hpath:
                self.hand_lm = vision.HandLandmarker.create_from_options(
                    vision.HandLandmarkerOptions(
                        base_options=BaseOptions(model_asset_path=hpath),
                        running_mode=vision.RunningMode.VIDEO, num_hands=6,
                        min_hand_detection_confidence=0.4,
                        min_hand_presence_confidence=0.4,
                        min_tracking_confidence=0.4))
        except Exception as e:
            print(f"MediaPipe unavailable ({e}); using basic face shapes.")
            log.warning("MediaPipe unavailable: %s", e)
            self.face_lm = self.hand_lm = None

    def set_score(self, score):
        self.score = score
        if self.yunet is not None:
            self.yunet.setScoreThreshold(score)

    # ---- detectors ----
    def _boxes(self, frame):
        """Return [(box, landmarks_or_None)] in full-frame pixels. Detection
        runs on a copy no bigger than 640 px so HD video isn't slower to scan."""
        h, w = frame.shape[:2]
        scale = min(1.0, 640.0 / max(h, w))
        if scale < 1.0:
            small = cv2.resize(frame, (max(1, int(w * scale)),
                                       max(1, int(h * scale))),
                               interpolation=cv2.INTER_AREA)
        else:
            small = frame
        sh, sw = small.shape[:2]
        if self.yunet is not None:
            self.yunet.setInputSize((sw, sh))
            _, faces = self.yunet.detect(small)
            if faces is None:
                return []
            return [(tuple(float(v) / scale for v in f[:4]),
                     np.asarray(f[4:8], dtype=np.float32) / scale)
                    for f in faces]
        if self.haar.empty() or self.haar_profile.empty():
            return []
        gray = cv2.equalizeHist(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY))
        mn = max(20, int(40 * scale))
        out = list(self.haar.detectMultiScale(gray, 1.1, 5, minSize=(mn, mn)))
        out += list(self.haar_profile.detectMultiScale(gray, 1.1, 5,
                                                       minSize=(mn, mn)))
        return [(tuple(float(v) / scale for v in b), None) for b in out]

    @staticmethod
    def _bbox(c):
        x, y, w, h = cv2.boundingRect(c.astype(np.float32))
        return (x, y, w, h)

    @staticmethod
    def _iou(a, b):
        x1, y1 = max(a[0], b[0]), max(a[1], b[1])
        x2 = min(a[0] + a[2], b[0] + b[2])
        y2 = min(a[1] + a[3], b[1] + b[3])
        inter = max(0, x2 - x1) * max(0, y2 - y1)
        u = a[2] * a[3] + b[2] * b[3] - inter
        return inter / u if u else 0

    def find(self, frame):
        """Return (contours, hand_mask). contours: list of Nx2 float arrays.
        hand_mask: HxW float32 in [0,1] where fingers/palms are, or None."""
        H, W = frame.shape[:2]
        contours, hand_mask = [], None

        if self.face_lm is not None:
            try:
                self._ts += 1
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                img = self.mp.Image(image_format=self.mp.ImageFormat.SRGB,
                                    data=rgb)
                res = self.face_lm.detect_for_video(img, self._ts * 33)
                for lms in res.face_landmarks:
                    contours.append(np.array(
                        [[lms[i].x * W, lms[i].y * H] for i in FACE_OVAL],
                        dtype=np.float32))
                if self.hand_lm is not None:
                    hres = self.hand_lm.detect_for_video(img, self._ts * 33)
                    hand_mask = self._hands(hres.hand_landmarks, H, W)
            except Exception as e:
                print(f"landmarker error, using detector only: {e}")
                log.warning("landmarker error: %s", e)

        # Safety net: any detected face with no outline gets an ellipse.
        have = [self._bbox(c) for c in contours]
        for box, lm in self._boxes(frame):
            if all(self._iou(box, b) < 0.25 for b in have):
                contours.append(ellipse_contour(box, lm).astype(np.float32))
        return contours, hand_mask

    @staticmethod
    def _hands(hands, H, W):
        if not hands:
            return None
        m = np.zeros((H, W), np.uint8)
        for hl in hands:
            p = np.array([[l.x * W, l.y * H] for l in hl], dtype=np.float32)
            palm_w = max(np.linalg.norm(p[5] - p[17]),
                         0.6 * np.linalg.norm(p[0] - p[9]), 6.0)
            th = max(3, int(0.34 * palm_w))
            palm = cv2.convexHull(p[[0, 1, 5, 9, 13, 17]]).astype(np.int32)
            cv2.fillConvexPoly(m, palm, 255)
            for i, chain in enumerate(FINGERS):
                pts = p[chain].astype(np.int32).reshape(-1, 1, 2)
                cv2.polylines(m, [pts], False, 255,
                              int(th * (1.15 if i == 0 else 1.0)))
        m = cv2.GaussianBlur(m, (0, 0), 1.5).astype(np.float32) / 255.0
        return m
