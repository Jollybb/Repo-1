#!/usr/bin/env python3
"""
memorial.py - quiet, tasteful photo presentations for a memorial.

Pipeline (each step caches its results; re-run any step safely):

  python memorial.py init    PHOTOS_DIR [--job JOB]   copy photos, create plan.json
  python memorial.py prep    [--job JOB] [--autocrop]  fix rotation, optional auto-crop of phone shots
  python memorial.py restore [--job JOB]               AI restoration (fal.ai / Topaz)
  python memorial.py animate [--job JOB]               depth maps + "alive" clips (fal.ai)
  python memorial.py review  [--job JOB]               sheets to CHECK EVERY FACE before rendering
  python memorial.py render  [--job JOB]               presentation.mp4 (loop) + web/ page
  python memorial.py all     PHOTOS_DIR [--job JOB]    everything in one go

In plan.json you set the name, years, an optional line, the photo order,
captions and the motion per photo:
  "drift"    slow camera move inside the frame (default, no AI, zero face risk)
  "parallax" subtle depth movement from an AI depth map (face not regenerated)
  "alive"    AI-generated near-stillness (breath / blink) - use for 1-3 photos max
  "still"    no movement at all

Needs: Python 3.9+, ffmpeg on PATH, pip install -r requirements.txt
fal.ai key: set environment variable FAL_KEY (never paste it into code or chat).
--offline: test everything without fal (copies instead of restoring, fake depth).
"""

import argparse
import json
import math
import os
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps

IMG_EXT = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".tif", ".tiff", ".bmp"}

DEFAULT_SETTINGS = {
    "width": 1920,
    "height": 1080,
    "fps": 25,
    "hold_seconds": 8.0,          # time per photo
    "fade_seconds": 2.0,          # crossfade between photos
    "title_seconds": 9.0,
    "background": "#f3f0eb",      # warm paper white; try "#0e0e0e" for a dark room
    "text_color": "#2a2622",
    "caption_color": "#6b645c",
    "frame_margin": 0.09,         # empty space around each photo (share of height)
    "drift_zoom": 0.05,           # how far the slow zoom goes (5%)
    "parallax_amount": 0.010,     # depth movement, share of width - keep it small
    "font": "",                   # path to a .ttf; leave empty to auto-detect
    "font_italic": "",
    "music": "",                  # optional path to an audio file
    "restore_model": "Recovery V2",
    "restore_long_side": 2400,
    "face_enhancement_strength": 0.6,
    "alive_endpoint": "fal-ai/kling-video/o1/image-to-video",
    "alive_seconds": "5",
    "alive_prompt": (
        "@Image1 A still, quiet living photograph. The person stays almost completely "
        "still: one slow, gentle breath and a single soft, natural blink. Camera locked "
        "off, no zoom, no pan. Expression unchanged, mouth closed, no talking, no new "
        "objects, lighting unchanged. The clip ends exactly on @Image2."
    ),
}

FAL_RESTORE = "fal-ai/topaz/upscale/image"
FAL_DEPTH = "fal-ai/image-preprocessors/depth-anything/v2"


# --------------------------------------------------------------------------- utils

def log(msg):
    print(msg, flush=True)


def job_paths(job):
    j = Path(job)
    return {
        "job": j,
        "plan": j / "plan.json",
        "orig": j / "1_originals",
        "prep": j / "2_prepped",
        "rest": j / "3_restored",
        "depth": j / "4_depth",
        "clips": j / "4_clips",
        "review": j / "5_review",
        "out": j / "6_output",
    }


def load_plan(job):
    p = job_paths(job)["plan"]
    if not p.exists():
        sys.exit(f"No plan.json in {job}. Run: python memorial.py init PHOTOS_DIR --job {job}")
    plan = json.loads(p.read_text(encoding="utf-8"))
    s = dict(DEFAULT_SETTINGS)
    s.update(plan.get("settings", {}))
    plan["settings"] = s
    return plan


def save_plan(job, plan):
    job_paths(job)["plan"].write_text(json.dumps(plan, indent=2, ensure_ascii=False), encoding="utf-8")


def stem(name):
    return Path(name).stem


def best_source(job, name):
    """Restored > prepped > original."""
    P = job_paths(job)
    for d in (P["rest"], P["prep"]):
        f = d / (stem(name) + ".png")
        if f.exists():
            return f
        f = d / (stem(name) + ".jpg")
        if f.exists():
            return f
    return P["orig"] / name


def read_rgb(path):
    try:
        im = Image.open(path)
    except Exception:
        # HEIC etc. need pillow-heif
        try:
            import pillow_heif  # noqa: F401
            pillow_heif.register_heif_opener()
            im = Image.open(path)
        except Exception as e:
            sys.exit(f"Cannot read {path}: {e}  (for HEIC: pip install pillow-heif)")
    im = ImageOps.exif_transpose(im).convert("RGB")
    return im


def hex_to_bgr(h):
    h = h.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return (b, g, r)


def ease(t):
    t = min(max(t, 0.0), 1.0)
    return t * t * (3 - 2 * t)


def require_fal():
    if not os.environ.get("FAL_KEY"):
        sys.exit("FAL_KEY is not set. Windows: setx FAL_KEY \"your-key\" (then open a new terminal)."
                 "  macOS/Linux: export FAL_KEY=your-key")
    try:
        import fal_client  # noqa: F401
    except ImportError:
        sys.exit("pip install fal-client")
    import fal_client
    return fal_client


def fal_call(fal_client, endpoint, args):
    res = fal_client.subscribe(endpoint, arguments=args, with_logs=False)
    return res


def download(url, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    urllib.request.urlretrieve(url, dest)


# --------------------------------------------------------------------------- init

def cmd_init(args):
    P = job_paths(args.job)
    src = Path(args.photos)
    files = sorted([f for f in src.iterdir() if f.suffix.lower() in IMG_EXT], key=lambda f: f.name.lower())
    if not files:
        sys.exit(f"No photos found in {src}")
    P["orig"].mkdir(parents=True, exist_ok=True)
    for f in files:
        shutil.copy2(f, P["orig"] / f.name)
    if P["plan"].exists() and not args.force:
        log(f"plan.json exists, keeping it ({P['plan']}). Use --force to recreate.")
        return
    plan = {
        "name": "Vorname Nachname",
        "years": "1938 – 2026",
        "line": "",
        "photos": [{"file": f.name, "motion": "drift", "caption": ""} for f in files],
        "settings": {k: DEFAULT_SETTINGS[k] for k in
                     ("background", "text_color", "hold_seconds", "fade_seconds", "music", "font")},
    }
    save_plan(args.job, plan)
    log(f"{len(files)} photos copied. Now edit {P['plan']}:")
    log("  name / years / line, photo order, captions, and motion: drift | parallax | alive | still")


# --------------------------------------------------------------------------- prep

def order_corners(pts):
    pts = pts.reshape(4, 2).astype(np.float32)
    s = pts.sum(1)
    d = np.diff(pts, axis=1).ravel()
    return np.array([pts[np.argmin(s)], pts[np.argmin(d)], pts[np.argmax(s)], pts[np.argmax(d)]], np.float32)


def auto_crop_print(bgr):
    """Find a photo print lying on a table and straighten it. Returns None if unsure."""
    h, w = bgr.shape[:2]
    scale = 1000.0 / max(h, w)
    small = cv2.resize(bgr, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
    gray = cv2.GaussianBlur(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), (5, 5), 0)
    edges = cv2.dilate(cv2.Canny(gray, 40, 120), np.ones((3, 3), np.uint8))
    cnts, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    area_img = small.shape[0] * small.shape[1]
    for c in sorted(cnts, key=cv2.contourArea, reverse=True)[:5]:
        a = cv2.contourArea(c)
        if a < 0.25 * area_img or a > 0.97 * area_img:
            continue
        approx = cv2.approxPolyDP(c, 0.02 * cv2.arcLength(c, True), True)
        if len(approx) != 4 or not cv2.isContourConvex(approx):
            continue
        q = order_corners(approx) / scale
        wa = np.linalg.norm(q[1] - q[0]); wb = np.linalg.norm(q[2] - q[3])
        ha = np.linalg.norm(q[3] - q[0]); hb = np.linalg.norm(q[2] - q[1])
        W, H = int(max(wa, wb)), int(max(ha, hb))
        if W < 300 or H < 300:
            continue
        M = cv2.getPerspectiveTransform(q, np.array([[0, 0], [W, 0], [W, H], [0, H]], np.float32))
        return cv2.warpPerspective(bgr, M, (W, H), flags=cv2.INTER_CUBIC)
    return None


def cmd_prep(args):
    P = job_paths(args.job)
    plan = load_plan(args.job)
    P["prep"].mkdir(parents=True, exist_ok=True)
    for ph in plan["photos"]:
        out = P["prep"] / (stem(ph["file"]) + ".png")
        if out.exists() and not args.force:
            continue
        im = read_rgb(P["orig"] / ph["file"])
        bgr = cv2.cvtColor(np.array(im), cv2.COLOR_RGB2BGR)
        note = ""
        if args.autocrop or ph.get("autocrop"):
            cropped = auto_crop_print(bgr)
            if cropped is not None:
                bgr, note = cropped, " (auto-cropped)"
            else:
                note = " (auto-crop not sure, kept as is)"
        h, w = bgr.shape[:2]
        m = 3200
        if max(h, w) > m:
            f = m / max(h, w)
            bgr = cv2.resize(bgr, (int(w * f), int(h * f)), interpolation=cv2.INTER_AREA)
        cv2.imwrite(str(out), bgr)
        log(f"prep  {ph['file']}{note}")


# --------------------------------------------------------------------------- restore

def cmd_restore(args):
    P = job_paths(args.job)
    plan = load_plan(args.job)
    s = plan["settings"]
    P["rest"].mkdir(parents=True, exist_ok=True)
    fal = None if args.offline else require_fal()
    for ph in plan["photos"]:
        if ph.get("restore") is False:
            continue
        out = P["rest"] / (stem(ph["file"]) + ".jpg")
        if out.exists() and not args.force:
            continue
        src = P["prep"] / (stem(ph["file"]) + ".png")
        if not src.exists():
            src = P["orig"] / ph["file"]
        if args.offline:
            read_rgb(src).save(out, quality=95)
            log(f"restore (offline copy)  {ph['file']}")
            continue
        w, h = Image.open(src).size
        factor = max(1.0, min(4.0, s["restore_long_side"] / max(w, h)))
        url = fal.upload_file(str(src))
        res = fal_call(fal, FAL_RESTORE, {
            "image_url": url,
            "model": s["restore_model"],
            "upscale_factor": round(factor, 2),
            "face_enhancement": True,
            "face_enhancement_strength": s["face_enhancement_strength"],
            "face_enhancement_creativity": 0,   # never invent a face
            "output_format": "jpeg",
        })
        download(res["image"]["url"], out)
        log(f"restore  {ph['file']}  x{factor:.2f}")


# --------------------------------------------------------------------------- animate

def fake_depth(bgr):
    """Offline test only: brighter = nearer, centre-weighted."""
    h, w = bgr.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    d = 1 - np.sqrt(((xx - w / 2) / w) ** 2 + ((yy - h * 0.45) / h) ** 2) * 1.6
    return (np.clip(d, 0, 1) * 255).astype(np.uint8)


def cmd_animate(args):
    P = job_paths(args.job)
    plan = load_plan(args.job)
    s = plan["settings"]
    P["depth"].mkdir(parents=True, exist_ok=True)
    P["clips"].mkdir(parents=True, exist_ok=True)
    wanted = [ph for ph in plan["photos"] if ph.get("motion") in ("parallax", "alive")]
    if not wanted:
        log("No photo has motion 'parallax' or 'alive' in plan.json - nothing to animate.")
        return
    fal = None if args.offline else require_fal()
    for ph in wanted:
        src = best_source(args.job, ph["file"])
        st = stem(ph["file"])
        # depth map for parallax photos, and for "alive" photos as a fallback (free on fal)
        out = P["depth"] / (st + ".png")
        if not out.exists() or args.force:
            if args.offline:
                cv2.imwrite(str(out), fake_depth(cv2.imread(str(src))))
            else:
                res = fal_call(fal, FAL_DEPTH, {"image_url": fal.upload_file(str(src))})
                download(res["image"]["url"], out)
            log(f"depth  {ph['file']}")
        if ph["motion"] == "alive":
            out = P["clips"] / (st + ".mp4")
            if out.exists() and not args.force:
                continue
            if args.offline:
                log(f"alive  {ph['file']}  (offline: skipped, will render as parallax)")
                continue
            url = fal.upload_file(str(src))
            res = fal_call(fal, s["alive_endpoint"], {
                "prompt": s["alive_prompt"],
                "start_image_url": url,
                "end_image_url": url,          # same first and last frame = stillness + seamless
                "duration": str(s["alive_seconds"]),
            })
            download(res["video"]["url"], out)
            log(f"alive  {ph['file']}  -> CHECK THE FACE in review")


# --------------------------------------------------------------------------- review

def cmd_review(args):
    P = job_paths(args.job)
    plan = load_plan(args.job)
    P["review"].mkdir(parents=True, exist_ok=True)
    H = 700
    for i, ph in enumerate(plan["photos"], 1):
        st = stem(ph["file"])
        orig = cv2.cvtColor(np.array(read_rgb(P["orig"] / ph["file"])), cv2.COLOR_RGB2BGR)
        best = cv2.imread(str(best_source(args.job, ph["file"])))
        tiles = [orig, best]
        clip = P["clips"] / (st + ".mp4")
        if ph.get("motion") == "alive" and clip.exists():
            cap = cv2.VideoCapture(str(clip))
            n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) or 1
            for k in (0.25, 0.5, 0.75):
                cap.set(cv2.CAP_PROP_POS_FRAMES, int(n * k))
                ok, fr = cap.read()
                if ok:
                    tiles.append(fr)
            cap.release()
        row = [cv2.resize(t, (int(t.shape[1] * H / t.shape[0]), H), interpolation=cv2.INTER_AREA) for t in tiles]
        sheet = np.concatenate([np.pad(r, ((0, 0), (0, 12), (0, 0)), constant_values=255) for r in row], axis=1)
        cv2.imwrite(str(P["review"] / f"{i:02d}_{st}.jpg"), sheet, [cv2.IMWRITE_JPEG_QUALITY, 90])
    log(f"Review sheets in {P['review']}: original | restored | (alive frames).")
    log("Check every face. If a face looks different, set that photo to 'drift' or \"restore\": false.")


# --------------------------------------------------------------------------- render

FONT_CANDIDATES = [
    "fonts/CormorantGaramond-Light.ttf", "fonts/CormorantGaramond-Regular.ttf",
    "C:/Windows/Fonts/CormorantGaramond-Light.ttf", "C:/Windows/Fonts/GARA.TTF", "C:/Windows/Fonts/georgia.ttf",
    "/Library/Fonts/CormorantGaramond-Light.ttf", "/System/Library/Fonts/Supplemental/Georgia.ttf",
]
ITALIC_CANDIDATES = [
    "fonts/CormorantGaramond-LightItalic.ttf", "fonts/CormorantGaramond-Italic.ttf",
    "C:/Windows/Fonts/GARAIT.TTF", "C:/Windows/Fonts/georgiai.ttf",
    "/System/Library/Fonts/Supplemental/Georgia Italic.ttf",
]


def find_font(user, candidates, italic=False):
    here = Path(__file__).resolve().parent
    for c in ([user] if user else []) + candidates:
        for p in (Path(c), here / c):
            if p.exists():
                return str(p)
    # search installed fonts (e.g. Codespaces with fonts-ebgaramond)
    pats = (["*Cormorant*Garamond*Light*Italic*", "*EBGaramond*Italic*", "*EBGaramond12-It*"] if italic else
            ["*Cormorant*Garamond*Light.*", "*EBGaramond-Regular*", "*EBGaramond12-Regular*", "*EBGaramond*Regular*"])
    roots = [here / "fonts", Path("/usr/share/fonts"), Path.home() / ".local/share/fonts",
             Path("/Library/Fonts"), Path.home() / "Library/Fonts", Path("C:/Windows/Fonts")]
    for pat in pats:
        for r in roots:
            if r.exists():
                hits = sorted(r.rglob(pat))
                if hits:
                    return str(hits[0])
    fallback = Path("/usr/share/fonts/truetype/dejavu/" + ("DejaVuSerif-Italic.ttf" if italic else "DejaVuSerif.ttf"))
    return str(fallback) if fallback.exists() else None


def font(path, size):
    return ImageFont.truetype(path, size) if path else ImageFont.load_default()


def draw_text_centered(canvas_bgr, lines, s):
    """lines: list of (text, font_path, size, color_hex, tracking, gap_after)."""
    im = Image.fromarray(cv2.cvtColor(canvas_bgr, cv2.COLOR_BGR2RGB))
    d = ImageDraw.Draw(im)
    W, H = im.size
    blocks = []
    for text, fp, size, col, track, gap in lines:
        if not text:
            continue
        f = font(fp, size)
        widths = [d.textlength(ch, font=f) for ch in text]
        tw = sum(widths) + track * (len(text) - 1)
        asc, desc = f.getmetrics()
        blocks.append((text, f, col, track, widths, tw, asc + desc, gap))
    total = sum(b[6] + b[7] for b in blocks)
    y = (H - total) / 2
    for text, f, col, track, widths, tw, lh, gap in blocks:
        x = (W - tw) / 2
        for ch, cw in zip(text, widths):
            d.text((x, y), ch, font=f, fill=col)
            x += cw + track
        y += lh + gap
    return cv2.cvtColor(np.array(im), cv2.COLOR_RGB2BGR)


class Segment:
    def __init__(self, n):
        self.n = n

    def frame(self, i):
        raise NotImplementedError


class Flat(Segment):
    def __init__(self, n, img):
        super().__init__(n)
        self.img = img

    def frame(self, i):
        return self.img


class PhotoSegment(Segment):
    """A photo in a fixed frame on the page; the content moves very slowly inside."""

    def __init__(self, n, index, photo_bgr, s, motion, caption, depth=None, clip=None, fonts=None):
        super().__init__(n)
        W, H = s["width"], s["height"]
        self.s, self.motion, self.index = s, motion, index
        self.bg = np.full((H, W, 3), hex_to_bgr(s["background"]), np.uint8)
        cap_space = int(H * 0.06) if caption else 0
        margin = int(H * s["frame_margin"])
        box_w, box_h = W - 2 * margin, H - 2 * margin - cap_space
        ph, pw = photo_bgr.shape[:2]
        f = min(box_w / pw, box_h / ph)
        self.fw, self.fh = int(pw * f) // 2 * 2, int(ph * f) // 2 * 2
        self.fx = (W - self.fw) // 2
        self.fy = margin + (box_h - self.fh) // 2
        zoom = 1.0 + s["drift_zoom"] + (s["parallax_amount"] * 2.5 if motion == "parallax" else 0)
        self.zoom_max = zoom
        # pre-scale source to the largest size we will show (sharp, no aliasing)
        self.src = cv2.resize(photo_bgr, (int(self.fw * zoom) + 2, int(self.fh * zoom) + 2), interpolation=cv2.INTER_AREA)
        if caption:
            im = Image.fromarray(cv2.cvtColor(self.bg, cv2.COLOR_BGR2RGB))
            d = ImageDraw.Draw(im)
            f = font(fonts["italic"], int(H * 0.030))
            tw = d.textlength(caption, font=f)
            d.text(((W - tw) / 2, self.fy + self.fh + int(H * 0.028)), caption, font=f, fill=s["caption_color"])
            self.bg = cv2.cvtColor(np.array(im), cv2.COLOR_RGB2BGR)
        self.depth = None
        if depth is not None:
            d = cv2.resize(depth, (self.src.shape[1], self.src.shape[0]), interpolation=cv2.INTER_LINEAR).astype(np.float32)
            d = cv2.GaussianBlur(d, (0, 0), sigmaX=max(3, self.src.shape[1] / 120))
            d = (d - d.min()) / max(1e-6, d.max() - d.min())
            self.depth = d - 0.5
            yy, xx = np.mgrid[0:self.src.shape[0], 0:self.src.shape[1]].astype(np.float32)
            self.grid = (xx, yy)
        self.clip = clip  # list of frames or None
        # alternate directions so the sequence breathes
        self.dir = 1 if index % 2 == 0 else -1

    def content(self, i):
        t = i / max(1, self.n - 1)
        e = ease(t)
        s = self.s
        sh, sw = self.src.shape[:2]
        # z = zoom factor: 1.0 shows the whole photo, larger = closer
        if self.motion == "still":
            z, ox, oy = 1.0, 0.5, 0.5
        else:
            z_a = 1.0 + s["drift_zoom"] * (0.0 if self.dir > 0 else 1.0)   # even photos push in,
            z_b = 1.0 + s["drift_zoom"] * (1.0 if self.dir > 0 else 0.0)   # odd photos pull back
            z = z_a + (z_b - z_a) * e
            if self.motion == "parallax":
                z += s["parallax_amount"] * 2.5      # hide the edges the depth shift reveals
            ox = 0.5 + 0.35 * self.dir * (e - 0.5)
            oy = 0.5 - 0.20 * (e - 0.5)
        src = self.src
        if self.motion == "parallax" and self.depth is not None:
            amp = s["parallax_amount"] * sw * math.sin((e - 0.5) * math.pi) * self.dir
            xx, yy = self.grid
            mapx = xx - amp * self.depth
            mapy = yy - amp * 0.35 * self.depth
            src = cv2.remap(self.src, mapx, mapy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
        cw, ch = sw / z, sh / z                        # visible window in source pixels
        cx = (sw - cw) * ox + cw / 2 if sw > cw else sw / 2
        cy = (sh - ch) * oy + ch / 2 if sh > ch else sh / 2
        M = np.array([[cw / self.fw, 0, cx - cw / 2], [0, ch / self.fh, cy - ch / 2]], np.float32)
        return cv2.warpAffine(src, M, (self.fw, self.fh), flags=cv2.WARP_INVERSE_MAP | cv2.INTER_LINEAR,
                              borderMode=cv2.BORDER_REFLECT)

    def frame(self, i):
        out = self.bg.copy()
        if self.clip is not None:
            k = min(i, len(self.clip) - 1)
            fr = self.clip[k]
            c = cv2.resize(fr, (self.fw, self.fh), interpolation=cv2.INTER_AREA)
        else:
            c = self.content(i)
        out[self.fy:self.fy + self.fh, self.fx:self.fx + self.fw] = c
        return out


def load_clip(path, fw_fh_aspect):
    cap = cv2.VideoCapture(str(path))
    frames = []
    while True:
        ok, fr = cap.read()
        if not ok:
            break
        frames.append(fr)
    cap.release()
    return frames


def cmd_render(args):
    P = job_paths(args.job)
    plan = load_plan(args.job)
    s = plan["settings"]
    W, H, fps = s["width"], s["height"], s["fps"]
    if shutil.which("ffmpeg") is None:
        sys.exit("ffmpeg not found on PATH")
    P["out"].mkdir(parents=True, exist_ok=True)
    fonts = {"regular": find_font(s.get("font"), FONT_CANDIDATES),
             "italic": find_font(s.get("font_italic"), ITALIC_CANDIDATES, italic=True)}
    fonts["italic"] = fonts["italic"] or fonts["regular"]
    if not fonts["regular"]:
        log("No serif font found - install 'Cormorant Garamond' or set settings.font")
    F = int(s["fade_seconds"] * fps)
    bg = np.full((H, W, 3), hex_to_bgr(s["background"]), np.uint8)

    title = draw_text_centered(bg.copy(), [
        (plan.get("name", ""), fonts["regular"], int(H * 0.075), s["text_color"], 2, int(H * 0.03)),
        (plan.get("years", ""), fonts["regular"], int(H * 0.032), s["caption_color"], int(H * 0.006), int(H * 0.04)),
        (plan.get("line", ""), fonts["italic"], int(H * 0.034), s["caption_color"], 1, 0),
    ], s)

    segs = [Flat(F + 1, bg), Flat(int(s["title_seconds"] * fps), title)]
    for idx, ph in enumerate(plan["photos"]):
        st = stem(ph["file"])
        img = cv2.imread(str(best_source(args.job, ph["file"])))
        motion = ph.get("motion", "drift")
        depth = clip = None
        n = int(s["hold_seconds"] * fps)
        if motion == "alive":
            cp = P["clips"] / (st + ".mp4")
            if cp.exists():
                clip = load_clip(cp, None)
                # play the clip, then rest on its (identical) last frame
                n = max(n, len(clip) + F)
            else:
                motion = "parallax"
        if motion == "parallax":
            dp = P["depth"] / (st + ".png")
            if dp.exists():
                depth = cv2.imread(str(dp), cv2.IMREAD_GRAYSCALE)
            else:
                log(f"  no depth map for {ph['file']} - using drift (run animate)")
                motion = "drift"
        segs.append(PhotoSegment(n, idx, img, s, motion, ph.get("caption", ""), depth, clip, fonts))
        log(f"render  {ph['file']}  [{motion}]")
    segs.append(Flat(int(s["title_seconds"] * fps * 0.6), title))
    segs.append(Flat(F + 1, bg))

    starts, t = [], 0
    for sg in segs:
        starts.append(t)
        t += sg.n - F
    total = t + F
    silent = P["out"] / "_silent.mp4"
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}",
           "-r", str(fps), "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-crf", "17",
           "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(silent)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    k = 0
    for g in range(total):
        while k + 1 < len(segs) and g >= starts[k + 1] + F:
            k += 1
        a = segs[k]
        ia = g - starts[k]
        fr = a.frame(min(ia, a.n - 1)).astype(np.float32)
        if k + 1 < len(segs) and g >= starts[k + 1]:
            b = segs[k + 1]
            ib = g - starts[k + 1]
            w = ease((ib + 1) / (F + 1))
            fr = fr * (1 - w) + b.frame(ib).astype(np.float32) * w
        proc.stdin.write(fr.astype(np.uint8).tobytes())
        if g % (fps * 10) == 0:
            log(f"  {g / fps:5.0f}s / {total / fps:.0f}s")
    proc.stdin.close()
    proc.wait()

    final = P["out"] / "presentation.mp4"
    music = s.get("music")
    if music and Path(music).exists():
        dur = total / fps
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(silent), "-stream_loop", "-1",
                        "-i", music, "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac",
                        "-b:a", "192k", "-af", f"afade=t=in:d=3,afade=t=out:st={max(0, dur - 4):.2f}:d=4",
                        "-t", f"{dur:.2f}", str(final)], check=True)
        silent.unlink()
    else:
        silent.replace(final)
    make_web(args.job, plan, final)
    log(f"\nDone: {final}  ({total / fps / 60:.1f} min, loops seamlessly)")
    log(f"Web version: {P['out'] / 'web' / 'index.html'}")


def make_web(job, plan, video):
    P = job_paths(job)
    s = plan["settings"]
    web = P["out"] / "web"
    (web / "photos").mkdir(parents=True, exist_ok=True)
    shutil.copy2(video, web / "presentation.mp4")
    items = []
    for ph in plan["photos"]:
        src = best_source(job, ph["file"])
        im = read_rgb(src)
        im.thumbnail((1600, 1600))
        name = stem(ph["file"]) + ".jpg"
        im.save(web / "photos" / name, quality=88)
        cap = ph.get("caption", "")
        items.append(f'<figure><img loading="lazy" src="photos/{name}" alt="">'
                     f'{f"<figcaption>{cap}</figcaption>" if cap else ""}</figure>')
    html = f"""<!doctype html><html lang="de"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{plan.get('name', '')}</title>
<link href="https://fonts.googleapis.com/css2?family=Cormorant+Garamond:ital,wght@0,300;0,400;1,300&display=swap" rel="stylesheet">
<style>
:root{{--bg:{s['background']};--ink:{s['text_color']};--muted:{s['caption_color']}}}
*{{box-sizing:border-box;margin:0}}
body{{background:var(--bg);color:var(--ink);font-family:'Cormorant Garamond',Georgia,serif;font-weight:300}}
header{{min-height:70vh;display:flex;flex-direction:column;justify-content:center;align-items:center;text-align:center;padding:10vh 6vw}}
h1{{font-weight:300;font-size:clamp(2.4rem,6vw,4.6rem);letter-spacing:.02em}}
.years{{margin-top:1.2rem;color:var(--muted);letter-spacing:.35em;font-size:1.05rem}}
.line{{margin-top:2rem;font-style:italic;color:var(--muted);font-size:1.35rem;max-width:36rem}}
video{{display:block;width:min(92vw,1400px);margin:0 auto 14vh;aspect-ratio:16/9;background:var(--bg)}}
main{{width:min(88vw,900px);margin:0 auto;display:grid;gap:12vh;padding-bottom:20vh}}
figure img{{width:100%;height:auto;display:block}}
figcaption{{margin-top:1rem;text-align:center;font-style:italic;color:var(--muted);font-size:1.15rem}}
</style></head><body>
<header><h1>{plan.get('name', '')}</h1><div class="years">{plan.get('years', '')}</div>
{f'<p class="line">{plan.get("line")}</p>' if plan.get('line') else ''}</header>
<video src="presentation.mp4" controls playsinline loop preload="metadata"></video>
<main>{''.join(items)}</main>
</body></html>"""
    (web / "index.html").write_text(html, encoding="utf-8")


# --------------------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["init", "prep", "restore", "animate", "review", "render", "all"])
    ap.add_argument("photos", nargs="?", help="folder with photos (init / all)")
    ap.add_argument("--job", default="job")
    ap.add_argument("--force", action="store_true", help="redo this step even if results exist")
    ap.add_argument("--autocrop", action="store_true", help="prep: straighten phone shots of prints")
    ap.add_argument("--offline", action="store_true", help="test without fal.ai")
    args = ap.parse_args()
    if args.command in ("init", "all") and not args.photos:
        sys.exit("Give the photos folder: python memorial.py init PHOTOS_DIR")
    steps = {"init": cmd_init, "prep": cmd_prep, "restore": cmd_restore, "animate": cmd_animate,
             "review": cmd_review, "render": cmd_render}
    if args.command == "all":
        for name in ("init", "prep", "restore", "animate", "review", "render"):
            log(f"\n== {name} ==")
            steps[name](args)
    else:
        steps[args.command](args)


if __name__ == "__main__":
    main()
