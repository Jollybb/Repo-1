# memorial.py

Turns a folder of family photos into a quiet looping presentation:
`presentation.mp4` for the venue screen and a `web/` page for the family.

## Option A: GitHub Codespaces (nothing to install)

1. Create a **private** GitHub repository and upload everything in this folder, including `.devcontainer/` and `.gitignore`.
2. GitHub → Settings → Codespaces → **Secrets** → New secret: name `FAL_KEY`, value = your fal key,
   repository access = this repo.
3. In the repo: **Code → Codespaces → Create codespace**. The first start takes a few minutes; it installs
   Python packages, ffmpeg, a Garamond font and Claude Code automatically.
4. In the codespace terminal run `claude` and log in once.
5. Drag the photos into `inbox/anna/` in the file explorer on the left, then tell Claude:
   *"New job from inbox/anna: Anna Beispiel, 1938–2026."*
6. Download the results: right-click `jobs/anna/6_output/presentation.mp4` → Download.
7. When the job is done, delete `inbox/anna` and `jobs/anna`. Stop the codespace when you're not using it.

## Option B: your own computer

### One-time setup

1. Install **Python 3.10+** and **ffmpeg** (Windows: `winget install ffmpeg`; macOS: `brew install ffmpeg`).
2. In this folder: `pip install -r requirements.txt`
3. Set your fal key as an environment variable. Never put it in the code or a chat:
   - Windows: `setx FAL_KEY "your-key"`, then open a **new** terminal
   - macOS/Linux: add `export FAL_KEY=your-key` to `~/.zshrc`
4. Recommended font: install **Cormorant Garamond** (free from Google Fonts), or put
   `CormorantGaramond-Light.ttf` and `CormorantGaramond-LightItalic.ttf` into a `fonts/` folder next to the script.

## Per presentation (manual commands; with Claude Code you just describe the job)

```
python memorial.py init   C:\path\to\photos --job anna
```
Open `anna/plan.json` and set:
- `name`, `years`, `line` (one short sentence, or empty)
- the photo order (move the entries) and `caption` per photo (optional)
- `motion` per photo: `drift` (default) · `parallax` (5–8 photos) · `alive` (1–3 portraits max) · `still`

Then:
```
python memorial.py prep    --job anna --autocrop   # --autocrop straightens phone shots of prints
python memorial.py restore --job anna              # ~$0.08 per photo
python memorial.py animate --job anna              # depth maps + alive clips (~$0.56 each)
python memorial.py review  --job anna              # open anna/5_review and CHECK EVERY FACE
python memorial.py render  --job anna              # anna/6_output/presentation.mp4 + web/
```
Every step caches its results. Change plan.json and re-run `render` as often as you like; it costs nothing.
Use `--force` to redo a step (for example a new alive clip you didn't like).

## Settings (plan.json → "settings")
- `background`: `#f3f0eb` paper white, or `#0e0e0e` for a dark room
- `hold_seconds` (8) and `fade_seconds` (2): the pace
- `music`: path to an audio file (it fades in and out; use music you have the rights to)
- More options (zoom amount, parallax strength, restore model, the alive prompt) are listed in
  `DEFAULT_SETTINGS` at the top of memorial.py. Copy any of them into plan.json to override.

## The rule that's never skipped
After `animate`, look at every face in `5_review`. If a face looks even slightly unlike the person,
set that photo to `drift` (and/or `"restore": false`) and render again.

## Test without fal
`python memorial.py all photos --job test --offline` runs everything locally (no restoration, fake depth).

## Privacy
Photos are uploaded to fal.ai for restoration and animation. Check fal's data-processing terms
before using customer photos, and tell families where their photos are processed.
