# Face Blanker

Anonymises faces in video. The default replaces each face with a smooth,
skin-toned blank that follows the real face outline (not a blur). Runs
entirely on your own computer; nothing is uploaded.

## Effects
- **Blank face** - smooth skin-toned fill matched to the face's own lighting.
- **Scratched out** - looks scratched off the plate; the scratches keep shifting.
- **Extreme grain** - absurd-ISO noise over the face, fading out around it.
- **Massive smear** - the face dragged into long streaks.
- **Datamosh (face only)** - looks like video with its keyframes deleted: the face
  region smears and blooms in blocks along your real movement, with patchwork
  colour-shifted blocks, and keeps moshing slowly even when you sit still. It is
  built only from the smooth fill and the pixels around your face, so none of
  the real face is ever in it. Effect strength: low = tidy and fast to recover,
  high = heavy smearing. It costs more CPU than the others; if the picture
  lags, lower the Quality setting.

Every effect first replaces the face with a smooth fill, so none of the original
face survives underneath. "Effect strength" scales scratch density, grain and
smear length. With **Keep fingers/hands in front** on, hands over the face are
left visible and only the face around them is covered.

## Use the app
1. Download the zip for your system from **Releases** (or from the latest
   **Actions** run -> Artifacts) and unzip it.
2. Open **FaceBlanker**.
3. Pick an **input** (video file or camera) and an **output** (video file, or
   virtual camera for live use in Zoom, OBS, Teams...).
4. Press **Start**.

Notes
- macOS may warn about an unidentified developer the first time: right-click
  the app -> Open.
- From source, the face/hand models download once on first use, which needs
  Online (or `--offline` off for the command line). Packaged apps include them.
- Virtual camera output needs a virtual camera driver: install OBS Studio and
  start its virtual camera once (Windows/macOS).
- Keeping the original audio when saving a file needs `ffmpeg` on your PATH.
  Without it the saved video is silent.
- Hand cut-out relies on hand detection. If a hand is missed, that part of the
  face is simply covered (the safe failure). Turn the option off to cover the
  whole face regardless.
- The face detector can miss faces (strong turns, masks, blur, low light).
  Lower the sensitivity slider and raise "Hold frames" for stricter coverage,
  and always review the result before publishing.

## Using it in Google Meet, Zoom, Teams (virtual camera, no OBS)
A meeting app can only show a picture that comes from a camera device, so
Face Blanker acts as one. It cannot reach into a meeting app and swap the
picture; you choose its camera once in that app.

One-time setup (Windows):
1. Open Face Blanker, choose **Virtual camera** as the output, and press
   **Set up virtual camera (one-time)**. Windows asks for administrator
   approval, because adding a camera device needs it. Let the black window
   finish (press a key if asked).
2. Restart your browser or meeting app.

Each time:
1. Start Face Blanker first: input **Camera**, output **Virtual camera**,
   press **Start**.
2. In Meet/Zoom/Teams, open camera settings and pick **Unity Video Capture**.
   The meeting app now shows the blanked picture. It remembers the choice.

Notes
- **Quality** (next to Camera number) sets the camera picture size. The default,
  720p widescreen, fills a meeting tile with no black side bars. 1080p is sharper
  but needs a faster PC; if the window lags, drop to 720p or 480p. If a camera
  can't deliver the size you pick, the app falls back to its own default.
- Only one program can use your real camera at a time. If a meeting app is
  already holding it, close the camera there (or leave the call and rejoin)
  before pressing Start.
- Stopping Face Blanker makes the virtual camera go blank/idle in the meeting.
- **Remove it** in the app (or `Uninstall.bat` in `~/.faceblank/vcam`) takes the
  virtual camera back out of Windows.
- If you already use OBS, its virtual camera works too and no setup is needed.
- The virtual camera is the open-source "Unity Capture" DirectShow filter
  (MIT licence), bundled in the Windows build. macOS has no built-in
  equivalent here; use OBS's virtual camera there.

## Online switch and updates
The **Online** tick-box at the top of the window is **off by default**. While
it is off the app never touches the internet: no update checks, no downloads.
You update by downloading the new zip from GitHub yourself. Your choice is
remembered between launches.

Turn it **on** and the app checks GitHub Releases when it opens (and whenever
you press **Check for updates**). If a newer version exists a bar appears:
- **Update now** downloads it, swaps the files in place and restarts.
- **Open download page** opens the Releases page in your browser instead.

Requirements: the repository must be **public** (a private repo's releases are
invisible to the app), and the app should live somewhere you own, such as
Documents or Desktop, not Program Files. The face and hand models are built
into the app, so blanking works fully offline either way.

## Build the app
On GitHub: **Actions** -> **Build apps** -> **Run workflow**.
- **Test build:** choose **Windows**, **macOS** or **Both**, leave
  *release_version* empty. The zip appears on that run under Artifacts.
- **Publish an update:** type a version in *release_version* (for example
  `0.3.1`). It builds Windows and macOS, creates the `v0.3.1` tag and a
  Release, and attaches both zips. Apps with Online on will offer it.
  Always use **Run workflow**, never "Re-run jobs" (that rebuilds old code).

(Pushing a `v*` git tag does the same as a release build.)

## Run from source
```
pip install -r requirements.txt
python run_app.py                        # app
python blank_faces.py in.mp4 out.mp4     # command line (add --offline to forbid downloads)
```
