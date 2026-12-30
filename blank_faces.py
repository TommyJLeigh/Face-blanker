#!/usr/bin/env python3
"""Command-line version.  python blank_faces.py input.mp4 output.mp4 [--preview]"""
import argparse
import os
import shutil
import subprocess
import sys

import cv2

from faceblank import netgate
from faceblank.core import FaceBlanker


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("input")
    ap.add_argument("output")
    ap.add_argument("--effect", choices=["blank", "scratch", "grain", "smear", "datamosh"],
                    default="blank")
    ap.add_argument("--intensity", type=float, default=1.0)
    ap.add_argument("--no-hands", action="store_true",
                    help="blank the whole face even where fingers cover it")
    ap.add_argument("--pad", type=float, default=0.06)
    ap.add_argument("--hold", type=int, default=6)
    ap.add_argument("--score", type=float, default=0.6)
    ap.add_argument("--grain", type=float, default=2.0)
    ap.add_argument("--offline", action="store_true",
                    help="never use the internet (model files must already exist)")
    ap.add_argument("--preview", action="store_true")
    a = ap.parse_args()
    netgate.set_allowed(not a.offline)  # only to fetch missing models

    cap = cv2.VideoCapture(a.input)
    if not cap.isOpened():
        sys.exit(f"Can't open {a.input}")
    fps = cap.get(cv2.CAP_PROP_FPS) or 25
    W = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    H = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    tmp = a.output + ".noaudio.mp4"
    out = cv2.VideoWriter(tmp, cv2.VideoWriter_fourcc(*"mp4v"), fps, (W, H))
    fb = FaceBlanker(a.pad, a.hold, a.score, a.grain, a.effect, a.intensity,
                     not a.no_hands)

    n = 0
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        out.write(fb.process(frame))
        n += 1
        if n % 50 == 0:
            print(f"\r{n}/{total or '?'} frames", end="", flush=True)
        if a.preview:
            cv2.imshow("preview (q to stop)", frame)
            if cv2.waitKey(1) & 0xFF == ord("q"):
                break
    cap.release()
    out.release()
    cv2.destroyAllWindows()
    print()

    if shutil.which("ffmpeg"):
        r = subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-i", tmp, "-i", a.input,
             "-map", "0:v", "-map", "1:a?", "-c:v", "libx264", "-crf", "18",
             "-pix_fmt", "yuv420p", "-c:a", "copy", "-shortest", a.output])
        if r.returncode == 0:
            os.remove(tmp)
            print(f"Done: {a.output}")
            return
    os.replace(tmp, a.output)
    print(f"Done (no audio; install ffmpeg to keep it): {a.output}")


if __name__ == "__main__":
    main()
