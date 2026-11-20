# Photobooth

A local FastAPI booth for a USB tethered Nikon camera, Supabase Realtime phone control, Pillow photo-strip rendering, Supabase Storage, and a static GitHub Pages gallery.

## Quick start with the fake camera

```sh
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Keep CAMERA=fake and DEV=1 for local development; blank cloud settings in .env keep the run fully local.
python make_sample_templates.py
uvicorn booth.app:app --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000/booth`. Press Space to start the local test flow. For a scripted four-photo flow, run `python scripts/dev_flow.py` in another terminal. Local development can render and save strips without Supabase credentials.

## Camera setup

On macOS install libgphoto2 before installing the Python binding:

```sh
brew install libgphoto2 pkg-config
pip install gphoto2
```

Set `CAMERA=gphoto` in `.env`; configure the D7100 for JPEG Fine / Large manually. The camera service selects the memory card target when the camera exposes that option. Run `./run.sh` to stop macOS's PTP handler, keep the Mac awake, and serve the booth bound to loopback. Startup retries a failed USB claim five times. If it still fails, close Photos, Image Capture, or other camera software, then disconnect and reconnect the camera before rerunning the script. `scripts/test_camera.py` checks preview, capture, and preview resumption.

## Supabase and GitHub Pages

Create a public Storage bucket named `strips` and enable Realtime with public channel access. The app joins public Broadcast channels, so no Realtime RLS policies are needed for this configuration. Anyone who obtains a strip URL can view that public image. Put `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `SUPABASE_SECRET_KEY`, and `PAGES_URL` in the Mac's `.env`. The secret key is only read by the Mac. Legacy `SUPABASE_ANON_KEY` and `SUPABASE_SERVICE_KEY` variables are also accepted for existing setups. Configure only the public URL and publishable key in `docs/config.js`; never put the secret key in `docs/`.

Publish `docs/` as the GitHub Pages root. The phone pages use the pinned Supabase JS CDN module and join `booth-<session id>`. Phone command traffic uses Realtime Broadcast; the Mac serves only the TV UI and local read-only assets. Set the Pages URL without a trailing slash. The Mac server binds to `127.0.0.1` only.

Storage paths are session scoped. Only compressed rendered strips and the manifest are uploaded; review previews stay local, and full camera originals remain on the SD card and under `data/sessions/<id>/orig/`. The manifest is uploaded last. By default, completed Supabase session folders (including strips and manifest) are deleted after `SUPABASE_SESSION_RETENTION_SECONDS=120`; the originals, rendered strips, and a local manifest remain under `data/sessions/<id>/`. The booth resumes pending expirations after a restart. `python scripts/cleanup_sessions.py --older-than-days 30` remains available for older sessions from before automatic expiry was enabled. `python scripts/rebuild_session.py <session-id>` rebuilds strips from local originals.

## Templates and development

Open `http://127.0.0.1:8000/studio` on the booth Mac to make a template: upload a background image, optionally upload a transparent foreground overlay, and drag four photo areas over the image. Give it a format group and theme label. New themes appear in the phone flow under format group → theme. The booth renders only the selected theme. For manual templates, each folder under `templates/` contains `template.json`, `overlay.png`, and `preview.jpg`; `background_image` can point to a full-canvas image behind the photos instead of a solid `background` color. Every template must define exactly four photo slots. `python make_sample_templates.py` regenerates the bundled `classic` and `grid` samples.

`DEV=1` enables `/api/dev/cmd` for local test sessions. Turn it off for normal booth operation. The server does not expose a phone control page locally. The TV uses `/api/state` and `/preview.mjpg`; browser Space starts a local fake-camera test session.

## Notes

The Realtime Python adapter is isolated in `booth/transport.py`. Browser control uses the publishable key; the Mac uses the secret key for Storage uploads. The app uses public Realtime Broadcast channels. Keep the secret key only in the Mac `.env`. Mac camera operations use `gphoto2`; the fake camera requires no hardware.
