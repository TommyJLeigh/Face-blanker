# Face Blanker

Replaces every face in a video with a smooth, skin-toned blank (not a blur).
Runs entirely on your own computer; nothing is uploaded.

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
- The face detector can miss faces (strong turns, masks, blur, low light).
  Lower the sensitivity slider and raise "Hold frames" for stricter coverage,
  and always review the result before publishing.

## Build the app
Push a tag (`git tag v0.1.0 && git push --tags`) or run the **Build apps**
workflow manually on GitHub. It builds Windows and macOS apps.

## Run from source
```
pip install -r requirements.txt
python run_app.py                        # app
python blank_faces.py in.mp4 out.mp4     # command line
```
