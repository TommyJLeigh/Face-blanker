# Face Blanker

Anonymises faces in video. The default replaces each face with a smooth,
skin-toned blank that follows the real face outline (not a blur). Runs
entirely on your own computer; nothing is uploaded.

## Effects
- **Blank face** - smooth skin-toned fill matched to the face's own lighting.
- **Scratched out** - looks scratched off the plate; the scratches keep shifting.
- **Extreme grain** - absurd-ISO noise over the face, fading out around it.
- **Massive smear** - the face dragged into long streaks.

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

## Build the app
On GitHub: **Actions** -> **Build apps** -> **Run workflow**, then choose
**Windows**, **macOS** or **Both**. The finished zip appears on that run under
Artifacts.

To publish an update that installed apps can pick up themselves, push a tag
(`git tag v0.1.1 && git push --tags`). A tag always builds both and attaches
them to a Release.

## Updates
The packaged app checks GitHub Releases on startup. If a newer version exists
it shows an **Update now** bar; clicking it downloads the update, swaps the
files in place and restarts. The repo must be public for this check to work.
Installing into a protected folder (e.g. Program Files) may block the swap;
keep the app somewhere you own, like Documents or Desktop.

## Run from source
```
pip install -r requirements.txt
python run_app.py                        # app
python blank_faces.py in.mp4 out.mp4     # command line
```
