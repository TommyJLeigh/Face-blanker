"""Face Blanker - desktop app.

Pick an input (video file or camera), pick an output (video file or virtual
camera), press Start. Faces are replaced with a smooth skin-toned blank.
"""
import base64
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
import traceback
import tkinter as tk
import webbrowser
from tkinter import filedialog, messagebox, ttk

import cv2

from faceblank import netgate, updater, vcam as vcamlib
from faceblank.core import FaceBlanker
from faceblank.version import __version__

EFFECT_KEYS = {"Blank face": "blank", "Scratched out": "scratch",
               "Extreme grain": "grain", "Massive smear": "smear",
               "Datamosh (face only)": "datamosh"}
EFFECT_NAMES = list(EFFECT_KEYS)
# camera picture size: widescreen so meeting apps show no black side bars
RESOLUTIONS = {"720p widescreen (recommended)": (1280, 720),
               "1080p widescreen (needs a fast PC)": (1920, 1080),
               "480p (fastest)": (640, 480),
               "Camera default": None}
RES_NAMES = list(RESOLUTIONS)

pyvirtualcam = vcamlib.pyvirtualcam


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"Face Blanker {__version__}")
        self.minsize(780, 790)

        self.worker = None
        self.stop_flag = threading.Event()
        self.latest = None          # newest preview frame (BGR)
        self.status_text = "Ready."
        self.blanker = None

        self._update_url = None
        self._build()
        self.after(40, self._tick)
        self._apply_online(startup=True)
        self._refresh_vcam_status()
        self.protocol("WM_DELETE_WINDOW", self._close)

    # ---------- UI ----------
    def _build(self):
        pad = {"padx": 10, "pady": 6}

        # Online switch (OFF by default: the app never connects unless on)
        self.top = ttk.Frame(self)
        self.top.pack(fill="x", padx=10, pady=(8, 0))
        self.online_v = tk.BooleanVar(value=netgate.load_online())
        ttk.Checkbutton(self.top, text="Online", variable=self.online_v,
                        command=self._apply_online).pack(side="left")
        self.check_btn = ttk.Button(self.top, text="Check for updates",
                                    command=self._manual_check)
        self.check_btn.pack(side="left", padx=10)
        self.online_note = ttk.Label(self.top, text="")
        self.online_note.pack(side="left")

        # Update bar (hidden until an update is found)
        self.update_bar = ttk.Frame(self)
        self.update_label = ttk.Label(self.update_bar, text="")
        self.update_label.pack(side="left", padx=10, pady=4)
        self.update_btn = ttk.Button(self.update_bar, text="Update now",
                                     command=self._do_update)
        self.update_btn.pack(side="left")
        self.page_btn = ttk.Button(self.update_bar, text="Open download page",
                                   command=lambda: webbrowser.open(
                                       updater.RELEASES_PAGE))
        self.page_btn.pack(side="left", padx=6)
        self.update_prog = ttk.Progressbar(self.update_bar, length=160,
                                           mode="determinate")

        inp = ttk.LabelFrame(self, text="1. Input")
        inp.pack(fill="x", **pad)
        self.in_mode = tk.StringVar(value="file")
        ttk.Radiobutton(inp, text="Video file", variable=self.in_mode,
                        value="file").grid(row=0, column=0, sticky="w", padx=6)
        self.in_path = tk.StringVar()
        ttk.Entry(inp, textvariable=self.in_path, width=48).grid(
            row=0, column=1, padx=4, pady=4)
        ttk.Button(inp, text="Browse...", command=self._pick_in).grid(
            row=0, column=2, padx=4)
        ttk.Radiobutton(inp, text="Camera", variable=self.in_mode,
                        value="camera").grid(row=1, column=0, sticky="w", padx=6)
        self.cam_idx = tk.IntVar(value=0)
        cam = ttk.Frame(inp)
        cam.grid(row=1, column=1, sticky="w")
        self.res_v = tk.StringVar(value=RES_NAMES[0])
        ttk.Label(cam, text="Quality:").pack(side="left")
        ttk.Combobox(cam, textvariable=self.res_v, state="readonly",
                     values=RES_NAMES, width=32).pack(side="left", padx=(4, 14))
        ttk.Label(cam, text="Camera number:").pack(side="left")
        ttk.Spinbox(cam, from_=0, to=9, width=4,
                    textvariable=self.cam_idx).pack(side="left", padx=4)

        out = ttk.LabelFrame(self, text="2. Output")
        out.pack(fill="x", **pad)
        self.out_mode = tk.StringVar(value="file")
        ttk.Radiobutton(out, text="Video file", variable=self.out_mode,
                        value="file").grid(row=0, column=0, sticky="w", padx=6)
        self.out_path = tk.StringVar()
        ttk.Entry(out, textvariable=self.out_path, width=48).grid(
            row=0, column=1, padx=4, pady=4)
        ttk.Button(out, text="Save as...", command=self._pick_out).grid(
            row=0, column=2, padx=4)
        vc_text = "Virtual camera (use in Zoom, OBS, Teams...)"
        if pyvirtualcam is None:
            vc_text += " - not available in this build"
        self.vc_radio = ttk.Radiobutton(out, text=vc_text,
                                        variable=self.out_mode, value="vcam")
        self.vc_radio.grid(row=1, column=0, columnspan=3, sticky="w", padx=6)
        if vcamlib.can_install():
            vb = ttk.Frame(out)
            vb.grid(row=2, column=0, columnspan=3, sticky="w", padx=24, pady=2)
            ttk.Button(vb, text="Set up virtual camera (one-time)",
                       command=self._setup_vcam).pack(side="left")
            ttk.Button(vb, text="Remove it",
                       command=self._remove_vcam).pack(side="left", padx=6)
            self.vc_status = ttk.Label(vb, text="")
            self.vc_status.pack(side="left", padx=10)
        self.vc_hint = ttk.Label(
            out, text="In Meet/Zoom/Teams, choose the virtual camera as your "
                      "camera. Start Face Blanker first.")
        self.vc_hint.grid(row=3, column=0, columnspan=3, sticky="w", padx=24)
        if pyvirtualcam is None:
            self.vc_radio.state(["disabled"])

        tune = ttk.LabelFrame(self, text="3. Look and tuning")
        tune.pack(fill="x", **pad)
        self.pad_v = tk.DoubleVar(value=0.06)
        self.hold_v = tk.IntVar(value=6)
        self.score_v = tk.DoubleVar(value=0.6)
        self.grain_v = tk.DoubleVar(value=2.0)
        self.int_v = tk.DoubleVar(value=1.0)
        self.hands_v = tk.BooleanVar(value=True)
        self.effect_v = tk.StringVar(value=EFFECT_NAMES[0])

        look = ttk.Frame(tune)
        look.grid(row=0, column=0, columnspan=2, sticky="w", padx=6, pady=4)
        ttk.Label(look, text="Effect:").pack(side="left")
        box = ttk.Combobox(look, textvariable=self.effect_v, state="readonly",
                           values=EFFECT_NAMES, width=18)
        box.pack(side="left", padx=6)
        box.bind("<<ComboboxSelected>>", lambda e: self._apply_tuning())
        ttk.Checkbutton(look, text="Keep fingers/hands in front",
                        variable=self.hands_v,
                        command=self._apply_tuning).pack(side="left", padx=12)
        rows = [("Effect strength", self.int_v, 0.3, 2.5),
                ("Coverage (grow outline)", self.pad_v, 0.0, 0.4),
                ("Hold frames after a miss", self.hold_v, 0, 30),
                ("Detector sensitivity (lower = catches more)", self.score_v,
                 0.2, 0.95),
                ("Grain", self.grain_v, 0.0, 8.0)]
        for i, (label, var, lo, hi) in enumerate(rows):
            ttk.Label(tune, text=label).grid(row=i + 1, column=0,
                                             sticky="w", padx=6)
            ttk.Scale(tune, from_=lo, to=hi, variable=var, length=300,
                      command=lambda _=None: self._apply_tuning()).grid(
                row=i + 1, column=1, padx=6, pady=2)
        tune.columnconfigure(1, weight=1)

        ctl = ttk.Frame(self)
        ctl.pack(fill="x", **pad)
        self.start_btn = ttk.Button(ctl, text="Start", command=self._start)
        self.start_btn.pack(side="left")
        self.stop_btn = ttk.Button(ctl, text="Stop", command=self._stop,
                                   state="disabled")
        self.stop_btn.pack(side="left", padx=6)
        self.progress = ttk.Progressbar(ctl, mode="determinate", length=260)
        self.progress.pack(side="left", padx=10)
        self.status = ttk.Label(ctl, text=self.status_text)
        self.status.pack(side="left")

        self.preview = tk.Label(self, bg="#222", text="Preview",
                                fg="#888")
        self.preview.pack(fill="both", expand=True, **pad)
        self._photo = None

    def _pick_in(self):
        p = filedialog.askopenfilename(
            filetypes=[("Video", "*.mp4 *.mov *.avi *.mkv *.m4v *.webm"),
                       ("All files", "*.*")])
        if p:
            self.in_path.set(p)
            self.in_mode.set("file")
            if not self.out_path.get():
                base, _ = os.path.splitext(p)
                self.out_path.set(base + "_blanked.mp4")

    def _pick_out(self):
        p = filedialog.asksaveasfilename(defaultextension=".mp4",
                                         filetypes=[("MP4 video", "*.mp4")])
        if p:
            self.out_path.set(p)
            self.out_mode.set("file")

    def _apply_tuning(self):
        if self.blanker:
            self.blanker.configure(pad=self.pad_v.get(),
                                   hold=int(self.hold_v.get()),
                                   score=self.score_v.get(),
                                   grain=self.grain_v.get(),
                                   effect=EFFECT_KEYS[self.effect_v.get()],
                                   intensity=self.int_v.get(),
                                   hands=self.hands_v.get())

    # ---------- updates ----------
    def _apply_online(self, startup=False):
        on = bool(self.online_v.get())
        netgate.set_allowed(on)
        netgate.save_online(on)
        if on:
            self.check_btn.state(["!disabled"])
            self.online_note.config(text="Update checks on.")
            self._start_check(manual=False)
        else:
            self.check_btn.state(["disabled"])
            self.online_note.config(
                text="Offline - no internet use. Update by downloading "
                     "manually from GitHub.")
            self.update_bar.pack_forget()

    def _manual_check(self):
        self._start_check(manual=True)

    def _start_check(self, manual):
        if not netgate.ALLOWED:
            return
        self.online_note.config(text="Checking for updates...")
        threading.Thread(target=self._check_update, args=(manual,),
                         daemon=True).start()

    def _check_update(self, manual):
        try:
            newer, version, url, _ = updater.update_available()
        except netgate.Offline:
            return
        except Exception as e:
            logging.getLogger("faceblank").warning("update check: %s", e)
            self.after(0, lambda: self.online_note.config(
                text="Couldn't reach GitHub for updates. If the repository "
                     "is private, the app can't see releases."
                if manual else "Update check unavailable."))
            return
        if newer:
            self._update_url = url
            self.after(0, lambda: self._show_update(version))
        else:
            self.after(0, lambda: self.online_note.config(
                text=f"You're up to date ({__version__})."))

    def _show_update(self, version):
        self.online_note.config(text="")
        self.update_label.config(
            text=f"Version {version} is available (you have {__version__}).")
        # In-place update only works for the packaged app; from source,
        # just offer the download page.
        if updater.is_packaged():
            self.update_btn.pack(side="left", before=self.page_btn)
        else:
            self.update_btn.pack_forget()
        self.update_bar.pack(fill="x", after=self.top)

    def _do_update(self):
        if not netgate.ALLOWED:
            return
        if self.worker and self.worker.is_alive():
            return messagebox.showinfo(
                "Face Blanker", "Stop the current job first, then update.")
        self.update_btn.state(["disabled"])
        self.update_prog.pack(side="left", padx=8)
        threading.Thread(target=self._update_worker, daemon=True).start()

    def _update_worker(self):
        try:
            extracted = updater.download(
                self._update_url,
                lambda p: self.update_prog.config(value=p))
            if updater.apply_and_restart(extracted):
                self.after(0, self._close)  # helper swaps files and relaunches
            else:
                raise RuntimeError("couldn't apply the update")
        except Exception as e:
            self.after(0, lambda: (
                self.update_btn.state(["!disabled"]),
                messagebox.showerror("Face Blanker", f"Update failed: {e}")))

    # ---------- virtual camera setup ----------
    def _setup_vcam(self):
        try:
            vcamlib.install()
        except Exception as e:
            return messagebox.showerror("Face Blanker", str(e))
        messagebox.showinfo(
            "Face Blanker",
            "Approve the Windows prompt and let the black window finish "
            "(press a key if it asks).\n\nThen fully close and reopen "
            "Chrome (check Task Manager for leftover Chrome processes), "
            "press Start here, and pick 'Unity Video Capture' as the "
            "camera.")

    def _refresh_vcam_status(self):
        if hasattr(self, "vc_status"):
            self.vc_status.config(
                text="Installed: Unity Video Capture" if vcamlib.is_installed()
                else "Not installed")
            self.after(2000, self._refresh_vcam_status)

    def _remove_vcam(self):
        if not messagebox.askyesno("Face Blanker",
                                   "Remove the virtual camera from Windows?"):
            return
        try:
            vcamlib.uninstall()
        except Exception as e:
            messagebox.showerror("Face Blanker", str(e))

    # ---------- run control ----------
    def _start(self):
        if self.in_mode.get() == "file" and not os.path.exists(
                self.in_path.get()):
            return messagebox.showwarning("Face Blanker",
                                          "Choose an input video first.")
        if self.out_mode.get() == "file" and not self.out_path.get():
            return messagebox.showwarning("Face Blanker",
                                          "Choose where to save the output.")
        if (self.in_mode.get() == "file" and self.out_mode.get() == "file"
                and os.path.abspath(self.in_path.get()) ==
                os.path.abspath(self.out_path.get())):
            return messagebox.showwarning(
                "Face Blanker", "Output must be a different file from the "
                "input, so the original is never overwritten.")
        self.stop_flag.clear()
        self.start_btn.state(["disabled"])
        self.stop_btn.state(["!disabled"])
        self.progress["value"] = 0
        self.worker = threading.Thread(target=self._run, daemon=True)
        self.worker.start()

    def _stop(self):
        self.stop_flag.set()

    def _close(self):
        self.stop_flag.set()
        self.destroy()

    def _finish(self, msg):
        self.status_text = msg
        self.start_btn.state(["!disabled"])
        self.stop_btn.state(["disabled"])

    # ---------- worker thread ----------
    def _run(self):
        try:
            self._process()
        except Exception as e:  # show errors instead of dying silently
            logging.getLogger("faceblank").error(traceback.format_exc())
            self.status_text = f"Error: {e} (details in ~/.faceblank/log.txt)"
        finally:
            self.after(0, lambda: self._finish(self.status_text))

    def _open_capture(self, src, live, size=None):
        """Open the input. For a camera: ask for the chosen picture size, and
        wait for a real frame. If a camera won't deliver that, fall back to its
        own default, then to the DirectShow driver on Windows."""
        if not live:
            cap = cv2.VideoCapture(src)
            if cap.isOpened():
                return cap, None
            cap.release()
            return None, None

        backends = [None]
        if sys.platform == "win32":
            backends = [None, cv2.CAP_DSHOW]
        attempts = []
        for be in backends:
            if size:
                attempts.append((be, size))
            attempts.append((be, None))
        for be, sz in attempts:
            cap = cv2.VideoCapture(src) if be is None else \
                cv2.VideoCapture(src, be)
            if not cap.isOpened():
                cap.release()
                continue
            if sz:
                # MJPG first: most webcams only reach HD at 30 fps with it
                cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
                cap.set(cv2.CAP_PROP_FRAME_WIDTH, sz[0])
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, sz[1])
                cap.set(cv2.CAP_PROP_FPS, 30)
            for _ in range(60):  # up to ~3 s for the first frame
                ok, frame = cap.read()
                if ok:
                    return cap, frame
                time.sleep(0.05)
            cap.release()
        return None, None

    def _process(self):
        live = self.in_mode.get() == "camera"
        src = int(self.cam_idx.get()) if live else self.in_path.get()

        # Load the models first so the camera isn't left idle while they load.
        self.status_text = "Loading face models (first start takes a moment)..."
        self.blanker = FaceBlanker(
            self.pad_v.get(), int(self.hold_v.get()), self.score_v.get(),
            self.grain_v.get(), EFFECT_KEYS[self.effect_v.get()],
            self.int_v.get(), self.hands_v.get())

        self.status_text = "Opening the input..."
        cap, first = self._open_capture(src, live,
                                        RESOLUTIONS[self.res_v.get()])
        if cap is None:
            self.status_text = (
                "Error: no picture from the camera. Close other apps using "
                "it (including any older Face Blanker window) or try "
                "another camera number." if live else
                "Error: can't open that video file.")
            return
        fps = cap.get(cv2.CAP_PROP_FPS) or 30
        if first is not None:
            H, W = first.shape[:2]
        else:
            W = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
            H = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        total = 0 if live else int(cap.get(cv2.CAP_PROP_FRAME_COUNT))

        writer = vcam = None
        swap_rgb = False
        tmp = None
        if self.out_mode.get() == "vcam":
            if pyvirtualcam is None:
                self.status_text = "Error: virtual camera not available."
                return
            try:
                vcam, swap_rgb = vcamlib.open_camera(W, H, fps)
            except vcamlib.NoVirtualCamera as e:
                cap.release()
                logging.getLogger("faceblank").warning("vcam: %s", e)
                self.status_text = "Error: " + vcamlib.friendly_error(e)
                return
        else:
            tmp = self.out_path.get() + ".noaudio.mp4"
            writer = cv2.VideoWriter(tmp, cv2.VideoWriter_fourcc(*"mp4v"),
                                     fps, (W, H))

        n = 0
        mode = ("exact face outline" if self.blanker.mode == "precise"
                else "basic face shape - outline model unavailable")
        hands = ("hands detected" if self.blanker.finder.hand_lm is not None
                 else "hand model unavailable")
        self.status_text = f"Running {W}x{H} ({mode}; {hands})"
        if vcam:
            name = getattr(vcam, "device", None) or "the virtual camera"
            self.status_text += f" - pick '{name}' as the camera in your meeting app"
        pending, fails = first, 0
        while not self.stop_flag.is_set():
            if pending is not None:
                ok, frame, pending = True, pending, None
            else:
                ok, frame = cap.read()
            if not ok:
                fails += 1
                # a live camera can drop a frame; a file ends for real
                if live and fails < 40:
                    time.sleep(0.05)
                    continue
                break
            fails = 0
            frame = self.blanker.process(frame)
            if vcam:
                vcam.send(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                          if swap_rgb else frame)
                vcam.sleep_until_next_frame()
            else:
                writer.write(frame)
            self.latest = frame
            n += 1
            if total:
                self.progress["value"] = 100 * n / total
        cap.release()
        if writer:
            writer.release()
        if vcam:
            vcam.close()

        if n == 0:
            if tmp and os.path.exists(tmp):
                os.remove(tmp)
            self.status_text = "Error: the input gave no frames."
            return
        if tmp:
            done = self._mux_audio(tmp, self.in_path.get() if not live else None)
            self.status_text = ("Saved: " if done else "Saved (no audio): ") + \
                self.out_path.get()
        else:
            self.status_text = "Stopped."

    def _mux_audio(self, tmp, original):
        out = self.out_path.get()
        ff = shutil.which("ffmpeg")
        if ff and original:
            r = subprocess.run(
                [ff, "-y", "-loglevel", "error", "-i", tmp, "-i", original,
                 "-map", "0:v", "-map", "1:a?", "-c:v", "libx264", "-crf",
                 "18", "-pix_fmt", "yuv420p", "-c:a", "copy", "-shortest",
                 out])
            if r.returncode == 0:
                os.remove(tmp)
                return True
        os.replace(tmp, out)
        return False

    # ---------- UI refresh ----------
    def _tick(self):
        self.status.config(text=self.status_text)
        f = self.latest
        if f is not None:
            h, w = f.shape[:2]
            maxw = max(200, self.preview.winfo_width() - 4)
            maxh = max(150, self.preview.winfo_height() - 4)
            s = min(maxw / w, maxh / h, 1.0)
            small = cv2.resize(f, (int(w * s), int(h * s)))
            ok, png = cv2.imencode(".png", small)
            if ok:
                self._photo = tk.PhotoImage(
                    data=base64.b64encode(png.tobytes()))
                self.preview.config(image=self._photo, text="")
        self.after(40, self._tick)


def main():
    d = os.path.join(os.path.expanduser("~"), ".faceblank")
    try:
        os.makedirs(d, exist_ok=True)
        logging.basicConfig(filename=os.path.join(d, "log.txt"),
                            level=logging.INFO,
                            format="%(asctime)s %(levelname)s %(message)s")
    except Exception:
        pass
    App().mainloop()


if __name__ == "__main__":
    main()
