# Memorial presentations — instructions for Claude Code

This folder makes quiet, tasteful looping photo presentations for funerals with `memorial.py`
(see README.md). The FAL_KEY environment variable is already set; never print it or write it to a file.

## Product context
- A high-taste memorial service. Families send photos of a person who died: often old prints photographed
  with a phone, sometimes digital photos.
- Deliverables: `presentation.mp4`, a quiet looping presentation that plays on a screen while guests arrive
  and gather at the funeral, plus a private web page with the presentation and the photos.
  It is not a movie and not a slideshow template.
- The look: restrained and timeless, like a fine photo book. Warm paper-white or very dark background,
  each photo in a fixed frame with space around it, fine serif type for the name and years, slow crossfades.
  Motion is barely noticeable: `drift` (most photos), `parallax` (5–8), `alive` (max 2–3 frontal
  portraits), `still`.
- Rules:
  1. **Faces come first.** A family must never see a stranger's face. If in doubt, use `drift` with the
     original photo (`"restore": false`). Claude flags problems; the user gives the final approval on every face.
  2. **Never invent facts.** No captions, places or dates the user didn't provide.
  3. **Costs.** Before any paid fal step, show the plan and the cost estimate, and wait for the user's OK.
     Restore about $0.08 per photo, `alive` clip about $0.56, depth maps free.
  4. **Privacy.** Customer photos and outputs live only in `inbox/` and `jobs/` and are never committed.
     Photos go to fal.ai only for people who have consented to cloud processing. When the user says a job
     is delivered, delete its `inbox/` and `jobs/` folders.

## Folders
- Photos arrive in `inbox/<name>/` (I drag them into the file explorer). Jobs live in `jobs/<name>/`.
- Both folders are in .gitignore. Never commit customer photos, outputs or anything inside them.

## When I give you a photos folder
1. Ask me (in one message) for: the name, the years, an optional short line, and the job name.
   Skip any I already gave you.
2. `python memorial.py init inbox/<name> --job jobs/<name>`, then `prep --autocrop` with the same `--job`.
3. Look at every photo yourself (Read tool) and propose a plan in plan.json:
   - order: roughly chronological (clothing, photo style, age of the person)
   - motion: `drift` for most; `parallax` for 5–8 photos with clear foreground/background depth;
     `alive` for at most 2–3 frontal, sharp single portraits; `still` for documents or group photos
     with many small faces
   - captions only if I gave you facts. Never invent places, dates or names.
   Show me the proposal as a short table and wait for my OK before any paid step.
4. `restore`, then `animate`, then `review`. Open every review sheet and compare each face with the original.
   Flag anything that changed: eyes, mouth, expression, age, extra teeth or fingers, a different smile.
   For a flagged photo: switch it to `drift` and/or set `"restore": false`, and tell me which ones you changed.
5. `render`. Extract 4–6 frames with ffmpeg, look at them, and fix anything clumsy
   (pace, captions, title) before telling me it's done.
6. Report: the output path, the length, and the cost estimate (restore ~$0.08/photo, alive ~$0.56/clip).

## Taste rules
- Quiet beats impressive. No new effects, transitions, templates, flowers or doves.
- Never regenerate or "improve" a face beyond restoration. Face creativity stays at 0.
- Don't change DEFAULT_SETTINGS in memorial.py; put overrides in that job's plan.json.
- If the script fails, fix the script, re-run only the failed step, and tell me what you changed.
