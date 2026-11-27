# Memorial presentations — instructions for Claude Code

This folder makes quiet, tasteful looping photo presentations for funerals with `memorial.py`
(see README.md). The FAL_KEY environment variable is already set; never print it or write it to a file.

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
