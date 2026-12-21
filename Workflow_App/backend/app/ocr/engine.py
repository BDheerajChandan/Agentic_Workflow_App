# app/ocr/engine.py
# Tesseract OCR engine: language discovery, in-memory preprocessing, orientation handling,
# stroke-width processing and structured recognition.
# Images are decoded from bytes and handed to Tesseract over stdin: no image file is ever written.

import csv
import io
import logging
import os
import re
import shutil
import subprocess
import threading
import time

import cv2
import numpy as np
from PIL import Image, ImageOps

log = logging.getLogger(__name__)

MAX_PIXELS = int(float(os.getenv("OCR_MAX_PIXELS", "40000000")))
MIN_SIDE = 8
LIST_TIMEOUT = float(os.getenv("TESSERACT_LIST_TIMEOUT", "10"))
DEFAULT_TIMEOUT = 120
OSD_MIN_CONF = 1.5
OSD_TIMEOUT = float(os.getenv("OCR_OSD_TIMEOUT", "45"))
OSD_MAX_SIDE = 1600
MAX_REGIONS = 80
PSM_OPTIONS = (3, 4, 6, 7, 8, 11, 12, 13)
ORIENTATION_MODES = ("region_wise_auto", "whole_page_osd", "off")
LANG_TOKEN = re.compile(r"^[A-Za-z0-9_]+(?:/[A-Za-z0-9_\-]+)?$")
INSTALL_HELP = (
    "Download the missing .traineddata file(s) from https://github.com/tesseract-ocr/tessdata "
    "into Tesseract's tessdata folder (or set TESSDATA_PREFIX), then press Refresh."
)

_slots = threading.BoundedSemaphore(max(1, int(os.getenv("OCR_MAX_CONCURRENT", "2"))))

LANGUAGE_NAMES = {
    "eng": "English", "hin": "Hindi", "ori": "Odia", "ben": "Bengali", "tam": "Tamil",
    "tel": "Telugu", "kan": "Kannada", "mal": "Malayalam", "mar": "Marathi", "guj": "Gujarati",
    "pan": "Punjabi", "urd": "Urdu", "nep": "Nepali", "san": "Sanskrit", "asm": "Assamese",
    "sin": "Sinhala", "fra": "French", "deu": "German", "spa": "Spanish", "ita": "Italian",
    "por": "Portuguese", "nld": "Dutch", "rus": "Russian", "ukr": "Ukrainian", "pol": "Polish",
    "ces": "Czech", "tur": "Turkish", "ara": "Arabic", "heb": "Hebrew", "fas": "Persian",
    "jpn": "Japanese", "kor": "Korean", "chi_sim": "Chinese (Simplified)",
    "chi_tra": "Chinese (Traditional)", "tha": "Thai", "vie": "Vietnamese", "ind": "Indonesian",
    "swe": "Swedish", "nor": "Norwegian", "dan": "Danish", "fin": "Finnish", "ell": "Greek",
    "hun": "Hungarian", "ron": "Romanian", "bul": "Bulgarian", "cat": "Catalan",
    "equ": "Math / Equations",
}


class OcrError(ValueError):
    """User-facing OCR error (safe to show in the UI)."""


class _StdinFailed(Exception):
    pass


# ───────────────────────── executable + languages ─────────────────────────

def tesseract_cmd() -> str:
    configured = os.getenv("TESSERACT_CMD", "").strip()
    if configured:
        found = shutil.which(configured) or (configured if os.path.isfile(configured) else None)
        if not found:
            raise OcrError(f"TESSERACT_CMD is set to '{configured}', but that executable was not found.")
        return found
    found = shutil.which("tesseract")
    if found:
        return found
    if os.name == "nt":
        for cand in (
            r"C:\Program Files\Tesseract-OCR\tesseract.exe",
            r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
        ):
            if os.path.isfile(cand):
                return cand
    raise OcrError(
        "Tesseract OCR is not installed or not on PATH. Install it, or set the TESSERACT_CMD "
        "environment variable to the tesseract executable."
    )


def installed_codes() -> list[str]:
    """Raw output of `tesseract --list-langs` (includes 'osd')."""
    cmd = tesseract_cmd()
    try:
        proc = subprocess.run([cmd, "--list-langs"], capture_output=True, text=True, timeout=LIST_TIMEOUT)
    except subprocess.TimeoutExpired:
        raise OcrError("Timed out while listing the installed Tesseract languages.")
    except OSError:
        raise OcrError("The configured Tesseract executable could not be run.")
    if proc.returncode != 0:
        raise OcrError("Tesseract could not list its installed languages.")
    codes: list[str] = []
    for line in f"{proc.stdout}\n{proc.stderr}".splitlines():
        s = line.strip()
        if not s or s.lower().startswith("list of available languages"):
            continue
        if LANG_TOKEN.match(s) and s not in codes:
            codes.append(s)
    return sorted(codes)


def language_name(code: str) -> str:
    return LANGUAGE_NAMES.get(code, code)


def available_languages() -> list[dict]:
    return [{"code": c, "name": language_name(c)} for c in installed_codes() if c != "osd"]


def normalize_languages(value) -> list[str]:
    if isinstance(value, str):
        items = [p for p in re.split(r"[+,\s]+", value) if p]
    elif isinstance(value, (list, tuple)):
        items = [str(p).strip() for p in value if str(p).strip()]
    else:
        items = []
    out: list[str] = []
    for code in items:
        if not LANG_TOKEN.match(code):
            raise OcrError(f"Invalid OCR language code '{code[:30]}'.")
        if code not in out:
            out.append(code)
    return out or ["eng"]


def validate_languages(codes: list[str], installed: list[str] | None = None) -> str:
    installed = installed if installed is not None else installed_codes()
    usable = [c for c in installed if c != "osd"]
    missing = [c for c in codes if c not in usable]
    if missing:
        raise OcrError(
            f"Tesseract language pack(s) not installed: {', '.join(missing)}. "
            f"Installed: {', '.join(usable) or 'none'}. {INSTALL_HELP}"
        )
    return "+".join(codes)


# ───────────────────────── options ─────────────────────────

def _num(value, name, lo, hi, default, cast=float):
    if value is None or value == "":
        return default
    try:
        x = cast(value)
    except (TypeError, ValueError):
        raise OcrError(f"Invalid value for {name}.")
    if x < lo or x > hi:
        raise OcrError(f"{name} must be between {lo} and {hi}.")
    return x


def _sec(cfg, key):
    v = cfg.get(key)
    return v if isinstance(v, dict) else {}


def normalize_options(cfg: dict) -> dict:
    cfg = cfg or {}
    pre = _sec(cfg, "preprocess")
    up, gr, dn = _sec(pre, "upscale"), _sec(pre, "grayscale"), _sec(pre, "denoise")
    sh, ct, cl = _sec(pre, "sharpen"), _sec(pre, "contrast"), _sec(pre, "clahe")
    ot, ad = _sec(pre, "otsu"), _sec(pre, "adaptive")

    block = _num(ad.get("block_size"), "Adaptive threshold block size", 3, 99, 31, int)
    if block % 2 == 0:
        raise OcrError("Adaptive threshold block size must be an odd number.")
    options = {
        "languages": normalize_languages(cfg.get("languages", cfg.get("language"))),
        "psm": _num(cfg.get("psm"), "Page segmentation mode", 0, 13, 3, int),
        "orientation_mode": str(cfg.get("orientation_mode") or "off").strip().lower(),
        "timeout": _num(cfg.get("timeout_seconds"), "OCR timeout", 5, 600, DEFAULT_TIMEOUT, float),
        "save_processed_image": bool(cfg.get("save_processed_image")),
        "osd_orientation": cfg.get("osd_orientation", True) is not False,
        "preprocess": {
            "upscale": {"enabled": bool(up.get("enabled")), "factor": _num(up.get("factor"), "Upscaling factor", 1.0, 4.0, 2.0)},
            "grayscale": {"enabled": gr.get("enabled", True) is not False},
            "denoise": {"enabled": bool(dn.get("enabled")), "strength": _num(dn.get("strength"), "Denoising strength", 1, 30, 10.0)},
            "sharpen": {"enabled": bool(sh.get("enabled")), "strength": _num(sh.get("strength"), "Sharpening strength", 0.1, 5.0, 0.5)},
            "contrast": {"enabled": bool(ct.get("enabled")), "factor": _num(ct.get("factor"), "Contrast factor", 1.0, 3.0, 1.5)},
            "clahe": {
                "enabled": bool(cl.get("enabled")),
                "clip_limit": _num(cl.get("clip_limit"), "CLAHE clip limit", 1.0, 10.0, 2.0),
                "tile_size": _num(cl.get("tile_size"), "CLAHE tile size", 2, 32, 8, int),
            },
            "otsu": {"enabled": bool(ot.get("enabled"))},
            "adaptive": {
                "enabled": bool(ad.get("enabled")), "block_size": block,
                "constant": _num(ad.get("constant"), "Adaptive threshold constant", -50, 50, 11.0),
            },
        },
    }
    if options["psm"] not in PSM_OPTIONS:
        raise OcrError(f"Unsupported page segmentation mode {options['psm']}.")
    if options["orientation_mode"] not in ORIENTATION_MODES:
        raise OcrError("Unsupported orientation mode.")
    p = options["preprocess"]
    if p["otsu"]["enabled"] and p["adaptive"]["enabled"]:
        raise OcrError("Choose either Otsu thresholding or Adaptive thresholding, not both.")

    st = _sec(cfg, "stroke")
    stroke = {"enabled": bool(st.get("enabled")), "normalize": bool(st.get("normalize"))}
    if stroke["enabled"]:
        lo = _num(st.get("min_width"), "Minimum stroke width", 0, 200, None)
        hi = _num(st.get("max_width"), "Maximum stroke width", 0, 200, None)
        if lo is None or hi is None:
            raise OcrError("Enter both a minimum and a maximum stroke width.")
        if hi <= lo:
            raise OcrError("Maximum stroke width must be greater than the minimum.")
        stroke.update(min_width=lo, max_width=hi)
    options["stroke"] = stroke

    sk = _sec(cfg, "skew")
    skew = {"enabled": bool(sk.get("enabled"))}
    skew.update(
        angle_min=_num(sk.get("angle_min"), "Angle min", -180, 180, -45.0),
        angle_max=_num(sk.get("angle_max"), "Angle max", -180, 180, 45.0),
        angle_step=_num(sk.get("angle_step"), "Angle step", 0.01, 90, 1.0),
    )
    if skew["enabled"]:
        if skew["angle_min"] >= skew["angle_max"]:
            raise OcrError("Angle minimum must be less than the angle maximum.")
        if skew["angle_max"] - skew["angle_min"] > 360:
            raise OcrError("Angle scan range cannot exceed 360 degrees.")
    options["skew"] = skew

    px = _sec(cfg, "pixel_analysis")
    pixel = {
        "enabled": bool(px.get("enabled")),
        "show_boxes": px.get("show_boxes", True) is not False,
        "box_width": _num(px.get("box_width"), "Box width", 1, 5000, 100, int),
        "box_height": _num(px.get("box_height"), "Box height", 1, 5000, 100, int),
        "stride_x": _num(px.get("stride_x"), "Stride X", 1, 5000, 50, int),
        "stride_y": _num(px.get("stride_y"), "Stride Y", 1, 5000, 50, int),
        "pixel_threshold": _num(px.get("pixel_threshold"), "Pixel threshold", 0, 255, 160, int),
        "density_threshold": _num(px.get("density_threshold"), "Min box density", 0, 100, 2.0),
    }
    options["pixel_analysis"] = pixel
    return options


# ───────────────────────── decoding ─────────────────────────

def decode_image(data: bytes) -> np.ndarray:
    try:
        img = Image.open(io.BytesIO(data))
        w, h = img.size
    except Exception:  # noqa: BLE001
        raise OcrError("The image is corrupted or in an unsupported format.")
    if w < MIN_SIDE or h < MIN_SIDE:
        raise OcrError(f"The image is too small ({w}x{h}); each side must be at least {MIN_SIDE}px.")
    if w * h > MAX_PIXELS:
        raise OcrError(f"The image is too large ({w}x{h}); the limit is {MAX_PIXELS // 1_000_000} megapixels.")
    try:
        img = ImageOps.exif_transpose(img)
        if img.mode in ("I;16", "I;16L", "I;16B", "I", "F"):
            a = np.array(img).astype(np.float32)
            a = a / max(float(a.max()), 1.0) * 255.0
            img = Image.fromarray(a.astype(np.uint8))
        if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
            rgba = img.convert("RGBA")
            bg = Image.new("RGB", rgba.size, (255, 255, 255))
            bg.paste(rgba, mask=rgba.split()[3])
            img = bg
        elif img.mode != "RGB":
            img = img.convert("RGB")
        arr = np.array(img)
    except Exception:  # noqa: BLE001
        raise OcrError("The image is corrupted or could not be decoded.")
    return cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)


def encode_png(img: np.ndarray) -> bytes:
    ok, buf = cv2.imencode(".png", img)
    if not ok:
        raise OcrError("Could not encode the processed image.")
    return buf.tobytes()


# ───────────────────────── preprocessing ─────────────────────────

def _to_gray(img):
    return img if img.ndim == 2 else cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)


def apply_preprocessing(img: np.ndarray, pre: dict):
    scale = 1.0
    h, w = img.shape[:2]
    if pre["upscale"]["enabled"] and pre["upscale"]["factor"] > 1.0 and max(h, w) < 2000:
        f = pre["upscale"]["factor"]
        if int(w * f) * int(h * f) > MAX_PIXELS:
            raise OcrError("Upscaling would make the image too large; lower the upscaling factor.")
        img = cv2.resize(img, None, fx=f, fy=f, interpolation=cv2.INTER_CUBIC)
        scale = f
    needs_gray = pre["grayscale"]["enabled"] or any(
        pre[k]["enabled"] for k in ("denoise", "clahe", "otsu", "adaptive")
    )
    if needs_gray:
        img = _to_gray(img)
    if pre["denoise"]["enabled"]:
        img = cv2.fastNlMeansDenoising(img, None, h=float(pre["denoise"]["strength"]),
                                       templateWindowSize=7, searchWindowSize=21)
    if pre["contrast"]["enabled"]:
        a = float(pre["contrast"]["factor"])
        img = cv2.convertScaleAbs(img, alpha=a, beta=float(np.mean(img)) * (1.0 - a))
    if pre["clahe"]["enabled"]:
        t = int(pre["clahe"]["tile_size"])
        img = cv2.createCLAHE(clipLimit=float(pre["clahe"]["clip_limit"]), tileGridSize=(t, t)).apply(img)
    if pre["sharpen"]["enabled"]:
        s = float(pre["sharpen"]["strength"])
        img = cv2.addWeighted(img, 1.0 + s, cv2.GaussianBlur(img, (0, 0), 2), -s, 0)
    if pre["otsu"]["enabled"]:
        _, img = cv2.threshold(img, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    elif pre["adaptive"]["enabled"]:
        img = cv2.adaptiveThreshold(
            img, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY,
            int(pre["adaptive"]["block_size"]), float(pre["adaptive"]["constant"]),
        )
    return img, scale


def _binary_text_mask(gray):
    _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)
    if np.count_nonzero(binary) > binary.size / 2:  # light text on dark background
        binary = cv2.bitwise_not(binary)
    return binary


def estimate_stroke_width(img) -> float:
    """Typical foreground stroke width (2 x median inscribed radius) in source pixels."""
    ink = cv2.threshold(_to_gray(img), 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]
    if cv2.countNonZero(ink) < 10:
        return 0.0
    values = cv2.distanceTransform(ink, cv2.DIST_L2, 5)[ink > 0]
    values = values[values > 0]
    return float(2.0 * np.median(values)) if values.size else 0.0


def normalize_bold_strokes(img, lo, hi, apply=True):
    """Thin an image/crop only if its estimated stroke width lies in [lo, hi]."""
    measured = estimate_stroke_width(img)
    if not apply or measured < lo or measured > hi:
        return img, measured, False
    ink = cv2.threshold(_to_gray(img), 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]
    thinned = cv2.erode(ink, cv2.getStructuringElement(cv2.MORPH_RECT, (2, 2)), iterations=1)
    out = np.full_like(ink, 255)
    out[thinned > 0] = 0
    return cv2.cvtColor(out, cv2.COLOR_GRAY2BGR), measured, True


# ───────────────────────── tesseract I/O (stdin, no temp files) ─────────────────────────

def _to_pil(img):
    return Image.fromarray(img) if img.ndim == 2 else Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))


def _lang_error(stderr: str) -> OcrError | None:
    low = (stderr or "").lower()
    if "failed loading language" in low or "error opening data file" in low or "could not initialize tesseract" in low:
        return OcrError(f"A required Tesseract language pack could not be loaded. {INSTALL_HELP}")
    return None


def _stdin_run(img, args: list[str], timeout: float) -> str:
    cmd = [tesseract_cmd(), "stdin", "stdout", *args]
    try:
        env = os.environ.copy()
        env.setdefault("OMP_THREAD_LIMIT", "1")  # avoids OpenMP thread oversubscription stalls
        proc = subprocess.run(cmd, input=encode_png(img), capture_output=True, timeout=max(timeout, 1), env=env)
    except subprocess.TimeoutExpired:
        raise OcrError("OCR timed out. Increase the OCR timeout or use a smaller image.")
    except OSError:
        raise OcrError("The configured Tesseract executable could not be run.")
    err = proc.stderr.decode("utf-8", errors="replace")
    if proc.returncode != 0:
        raise _lang_error(err) or _StdinFailed(err[:300])
    return proc.stdout.decode("utf-8", errors="replace")


def _parse_tsv(tsv: str) -> dict:
    cols = ["level", "page_num", "block_num", "par_num", "line_num", "word_num",
            "left", "top", "width", "height", "conf", "text"]
    data = {c: [] for c in cols}
    for line in tsv.splitlines()[1:]:
        parts = line.rstrip("\r\n").split("\t", 11)
        if len(parts) < 11:
            continue
        if len(parts) == 11:
            parts.append("")
        for c, v in zip(cols, parts):
            if c == "text":
                data[c].append(v)
            elif c == "conf":
                data[c].append(float(v))
            else:
                data[c].append(int(v))
    return data


def _pytesseract_fallback(kind, img, lang, psm, timeout):
    import pytesseract
    from pytesseract import Output
    pytesseract.pytesseract.tesseract_cmd = tesseract_cmd()
    pil, cfg = _to_pil(img), f"--oem 3 --psm {psm}"
    try:
        if kind == "string":
            return pytesseract.image_to_string(pil, lang=lang, config=cfg, timeout=timeout)
        if kind == "data":
            return pytesseract.image_to_data(pil, lang=lang, config=cfg, output_type=Output.DICT, timeout=timeout)
        return pytesseract.image_to_osd(pil, config="--psm 0", output_type=Output.DICT, timeout=timeout)
    except RuntimeError:
        raise OcrError("OCR timed out. Increase the OCR timeout or use a smaller image.")
    except pytesseract.TesseractNotFoundError:
        raise OcrError("Tesseract OCR is not installed or not on PATH.")
    except pytesseract.TesseractError as exc:
        raise _lang_error(str(exc)) or OcrError("Tesseract failed to process the image.")


def ocr_string(img, lang, psm, timeout) -> str:
    try:
        return _stdin_run(img, ["-l", lang, "--oem", "3", "--psm", str(psm)], timeout)
    except _StdinFailed:
        return _pytesseract_fallback("string", img, lang, psm, timeout)


def ocr_data(img, lang, psm, timeout) -> dict:
    try:
        return _parse_tsv(_stdin_run(img, ["-l", lang, "--oem", "3", "--psm", str(psm), "tsv"], timeout))
    except _StdinFailed:
        return _pytesseract_fallback("data", img, lang, psm, timeout)


def ocr_osd(img, timeout) -> dict:
    """Orientation/script detection over stdin only (no pytesseract temp-file fallback)."""
    m = max(img.shape[:2])
    if m > OSD_MAX_SIDE:
        f = OSD_MAX_SIDE / m
        img = cv2.resize(img, None, fx=f, fy=f, interpolation=cv2.INTER_AREA)
    try:
        out = _stdin_run(img, ["--psm", "0", "-c", "min_characters_to_try=5"], timeout)
    except _StdinFailed:
        raise OcrError("there is too little text to detect the orientation")
    rot = re.search(r"Rotate:\s*(\d+)", out)
    conf = re.search(r"Orientation confidence:\s*([\d.]+)", out)
    return {"rotate": int(rot.group(1)) if rot else 0, "orientation_conf": float(conf.group(1)) if conf else 0.0}


# ───────────────────────── orientation ─────────────────────────

def rotate_cw(img, deg: int):
    deg %= 360
    if deg == 90:
        return cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE)
    if deg == 180:
        return cv2.rotate(img, cv2.ROTATE_180)
    if deg == 270:
        return cv2.rotate(img, cv2.ROTATE_90_COUNTERCLOCKWISE)
    return img.copy()


class _Clock:
    def __init__(self, seconds):
        self.end = time.monotonic() + seconds

    def left(self) -> float:
        rem = self.end - time.monotonic()
        if rem <= 0:
            raise OcrError("OCR timed out. Increase the OCR timeout or use a smaller image.")
        return rem


def whole_page_osd(img, installed, clock: _Clock):
    info = {"mode": "whole_page_osd", "detected_rotation": 0}
    if "osd" not in installed:
        info["warning"] = "osd.traineddata is not installed; orientation detection was skipped. " + INSTALL_HELP
        return img, info
    budget = min(clock.left(), OSD_TIMEOUT)
    try:
        osd = ocr_osd(img, budget)
    except OcrError as exc:
        # Orientation detection is best-effort: never fail the whole run because of it.
        info["warning"] = f"Orientation detection skipped ({str(exc).rstrip('.')}); the image was used as is."
        return img, info
    conf = float(osd.get("orientation_conf", 0.0))
    rot = int(osd.get("rotate", 0)) % 360
    info["orientation_confidence"] = round(conf, 2)
    if conf < OSD_MIN_CONF or rot not in (0, 90, 180, 270):
        info["warning"] = "Orientation detection was unreliable; the image was used as is."
        return img, info
    info["detected_rotation"] = rot
    return rotate_cw(img, rot), info


def _merge_rectangles(rectangles, gap=8):
    rectangles = [list(map(int, r)) for r in rectangles]
    changed = True
    while changed:
        changed = False
        merged = []
        while rectangles:
            x, y, w, h = rectangles.pop(0)
            x2, y2 = x + w, y + h
            i = 0
            while i < len(rectangles):
                a, b, c, d = rectangles[i]
                a2, b2 = a + c, b + d
                if not (x2 + gap < a or a2 + gap < x or y2 + gap < b or b2 + gap < y):
                    x, y = min(x, a), min(y, b)
                    x2, y2 = max(x2, a2), max(y2, b2)
                    rectangles.pop(i)
                    changed = True
                else:
                    i += 1
            merged.append([x, y, x2 - x, y2 - y])
        rectangles = merged
    return rectangles


def detect_text_regions(img):
    """Horizontal and vertical text groups (two morphology passes), merged and de-duplicated."""
    binary = cv2.threshold(_to_gray(img), 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]
    h, w = binary.shape
    hk, vk = max(12, min(90, w // 24)), max(12, min(90, h // 24))
    passes = (
        ("h", cv2.getStructuringElement(cv2.MORPH_RECT, (hk, 3))),
        ("v", cv2.getStructuringElement(cv2.MORPH_RECT, (3, vk))),
    )
    regions = []
    for kind, kernel in passes:
        joined = cv2.dilate(binary, kernel, iterations=1)
        joined = cv2.morphologyEx(joined, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3)))
        contours, _ = cv2.findContours(joined, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for c in contours:
            x, y, rw, rh = cv2.boundingRect(c)
            if kind == "h" and rw < rh * 1.25:
                continue
            if kind == "v" and rh < rw * 1.25:
                continue
            if rw * rh < max(180, (w * h) * 0.00015) or rw < 8 or rh < 8:
                continue
            if rw > w * 0.96 and rh > h * 0.96:
                continue
            pad = 5
            x1, y1 = max(0, x - pad), max(0, y - pad)
            x2, y2 = min(w, x + rw + pad), min(h, y + rh + pad)
            regions.append([x1, y1, x2 - x1, y2 - y1])

    regions = _merge_rectangles(regions, gap=5)
    kept = []
    for i, (x, y, rw, rh) in enumerate(regions):
        inside = any(
            j != i and qx <= x and qy <= y and qx + qw >= x + rw and qy + qh >= y + rh and qw * qh > rw * rh * 1.15
            for j, (qx, qy, qw, qh) in enumerate(regions)
        )
        if not inside:
            kept.append([x, y, rw, rh])
    kept = sorted(kept, key=lambda r: r[2] * r[3], reverse=True)[:MAX_REGIONS]
    return sorted(kept, key=lambda r: (r[1], r[0]))


def _orientation_score(crop, lang, clock: _Clock):
    best_angle, best_score = 0, -1.0
    for angle in (0, 90, 180, 270):
        gray = _to_gray(rotate_cw(crop, angle))
        try:
            data = ocr_data(gray, lang, 6, clock.left())
            confs = [c for c, t in zip(data["conf"], data["text"]) if t.strip() and c >= 0]
            score = (float(np.mean(confs)) if confs else 0.0) + min(len(confs), 12) * 1.5
        except OcrError as exc:
            if "timed out" in str(exc) or "language pack" in str(exc):
                raise
            score = -1.0
        if score > best_score:
            best_angle, best_score = angle, score
    return best_angle, best_score


def region_wise_auto(img, lang, opts, clock: _Clock):
    """Pick the most readable quarter-turn per text region, then reflow regions top-to-bottom."""
    info = {"mode": "region_wise_auto", "detected_rotation": 0, "regions_detected": 0}
    if img.ndim == 2:
        img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    boxes = detect_text_regions(img)
    if not boxes:
        info["warning"] = "No text regions were found; the image was used as is."
        return img, info, []

    st = opts["stroke"]
    corrected = []
    for x, y, w, h in boxes:
        crop = img[y:y + h, x:x + w]
        if crop.size == 0:
            continue
        stroke_px, normalized = estimate_stroke_width(crop), False
        ocr_crop = crop
        if st["enabled"]:
            ocr_crop, stroke_px, normalized = normalize_bold_strokes(
                crop, st["min_width"], st["max_width"], apply=st["normalize"]
            )
        angle, score = _orientation_score(ocr_crop, lang, clock)
        rotated = rotate_cw(ocr_crop, angle)
        ink = cv2.threshold(_to_gray(rotated), 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]
        pts = cv2.findNonZero(ink)
        if pts is not None:
            bx, by, bw, bh = cv2.boundingRect(pts)
            rotated = rotated[max(0, by - 3):min(rotated.shape[0], by + bh + 3),
                              max(0, bx - 3):min(rotated.shape[1], bx + bw + 3)]
        corrected.append({"image": rotated, "angle": angle, "score": score,
                          "stroke": stroke_px, "normalized": normalized, "box": (x, y, w, h)})
    if not corrected:
        return img, info, []

    margin, gap = 24, 18
    cw = max(c["image"].shape[1] for c in corrected) + margin * 2
    ch = margin * 2 + sum(c["image"].shape[0] for c in corrected) + gap * (len(corrected) - 1)
    if cw * ch > MAX_PIXELS:
        raise OcrError("The reassembled text layout is too large to process.")
    canvas = np.full((max(ch, 100), max(cw, 100), 3), 255, dtype=np.uint8)
    cursor = margin
    for c in corrected:
        rh, rw = c["image"].shape[:2]
        x0 = max(margin, (canvas.shape[1] - rw) // 2)
        canvas[cursor:cursor + rh, x0:x0 + rw] = c["image"]
        cursor += rh + gap

    layout = [{
        "source": {"left": c["box"][0], "top": c["box"][1], "width": c["box"][2], "height": c["box"][3]},
        "rotation": c["angle"], "score": round(c["score"], 2),
        "stroke_width_px": round(c["stroke"], 2), "bold_normalized": c["normalized"],
    } for c in corrected]
    rotated_angles = [l["rotation"] for l in layout if l["rotation"]]
    info.update(
        regions_detected=len(layout),
        region_rotations=[l["rotation"] for l in layout],
        detected_rotation=max(set(rotated_angles), key=rotated_angles.count) if rotated_angles else 0,
    )
    return canvas, info, layout


# ───────────────────────── skew + pixel boxes ─────────────────────────

def estimate_skew_angle(img, sk, clock: _Clock):
    binary = cv2.threshold(_to_gray(img), 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]
    binary = cv2.morphologyEx(binary, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    h0, w0 = binary.shape
    if min(h0, w0) < 10 or cv2.countNonZero(binary) < 20:
        return 0.0, 0.0
    scale = min(1.0, 1200.0 / max(h0, w0))
    work = cv2.resize(binary, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else binary
    h, w = work.shape
    center = (w / 2.0, h / 2.0)
    best_angle, best_score = 0.0, -1.0
    for i, angle in enumerate(np.arange(sk["angle_min"], sk["angle_max"] + sk["angle_step"] * 0.5, sk["angle_step"])):
        if i % 20 == 0:
            clock.left()
        m = cv2.getRotationMatrix2D(center, float(angle), 1.0)
        rotated = cv2.warpAffine(work, m, (w, h), flags=cv2.INTER_NEAREST,
                                 borderMode=cv2.BORDER_CONSTANT, borderValue=0)
        score = float(np.var(np.sum(rotated > 0, axis=1).astype(np.float32)))
        if score > best_score:
            best_angle, best_score = float(angle), score
    return best_angle, best_score


def rotate_expand(img, angle):
    h, w = img.shape[:2]
    center = (w / 2.0, h / 2.0)
    m = cv2.getRotationMatrix2D(center, angle, 1.0)
    c, s = abs(m[0, 0]), abs(m[0, 1])
    new_w, new_h = int(h * s + w * c), int(h * c + w * s)
    if new_w * new_h > MAX_PIXELS:
        raise OcrError("Skew correction would make the image too large.")
    m[0, 2] += new_w / 2.0 - center[0]
    m[1, 2] += new_h / 2.0 - center[1]
    return cv2.warpAffine(img, m, (new_w, new_h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)


MAX_BOXES = 200000


def analyze_pixel_boxes(img, px, overlay: bool = False):
    gray = _to_gray(img)
    fg = (gray <= px["pixel_threshold"]).astype(np.uint8)
    height, width = gray.shape
    if ((height + px["stride_y"] - 1) // px["stride_y"]) * ((width + px["stride_x"] - 1) // px["stride_x"]) > MAX_BOXES:
        raise OcrError("Pixel box analysis would create too many boxes; increase the stride.")
    integral = cv2.integral(fg)
    canvas = (cv2.cvtColor(img, cv2.COLOR_GRAY2BGR) if img.ndim == 2 else img.copy()) if overlay else None
    results = []
    for y in range(0, height, px["stride_y"]):
        y2 = min(y + px["box_height"], height)
        for x in range(0, width, px["stride_x"]):
            x2 = min(x + px["box_width"], width)
            total = (x2 - x) * (y2 - y)
            fgc = int(integral[y2, x2] - integral[y, x2] - integral[y2, x] + integral[y, x])
            density = fgc / total * 100.0 if total else 0.0
            is_text = density >= px["density_threshold"]
            results.append({
                "x": x, "y": y, "x2": x2, "y2": y2, "width": x2 - x, "height": y2 - y,
                "total_pixels": total, "foreground_pixels": fgc, "background_pixels": total - fgc,
                "foreground_density_percent": round(density, 3), "likely_text_region": is_text,
            })
            if canvas is not None and px["show_boxes"]:
                cv2.rectangle(canvas, (x, y), (x2 - 1, y2 - 1), (0, 200, 0) if is_text else (0, 165, 255), 1)
    return results, canvas


# ───────────────────────── pipeline ─────────────────────────

def process_image(data: bytes, opts: dict, lang: str, installed: list[str], clock: _Clock,
                  upto: str = "processed", overlay: bool = False):
    """Order matches the desktop app: stroke/orientation -> skew -> pixel boxes -> preprocessing."""
    img = decode_image(data)
    h0, w0 = img.shape[:2]
    mode = opts["orientation_mode"]
    stroke_info, layout = None, []

    if mode == "region_wise_auto":
        img, orient, layout = region_wise_auto(img, lang, opts, clock)
    else:
        st = opts["stroke"]
        if st["enabled"]:
            img, px_w, done = normalize_bold_strokes(img, st["min_width"], st["max_width"], apply=st["normalize"])
            stroke_info = {"stroke_width_px": round(px_w, 2), "normalized": done}
        if mode == "whole_page_osd" and opts["osd_orientation"]:
            img, orient = whole_page_osd(img, installed, clock)
        elif mode == "whole_page_osd":
            orient = {"mode": mode, "detected_rotation": 0, "warning": "OSD orientation is switched off."}
        else:
            orient = {"mode": "off", "detected_rotation": 0}

    skew = {"enabled": False, "angle": 0.0, "score": 0.0, "applied": False}
    if opts["skew"]["enabled"]:
        angle, score = estimate_skew_angle(img, opts["skew"], clock)
        skew.update(enabled=True, angle=round(angle, 3), score=round(score, 2))
        if abs(angle) >= opts["skew"]["angle_step"] / 2:
            img = rotate_expand(img, angle)
            skew["applied"] = True

    pixel_results, overlay_img = [], None
    if opts["pixel_analysis"]["enabled"]:
        pixel_results, overlay_img = analyze_pixel_boxes(img, opts["pixel_analysis"], overlay)

    oriented = img
    if upto == "oriented":
        processed, scale = img, 1.0
    else:
        processed, scale = apply_preprocessing(img, opts["preprocess"])

    h1, w1 = processed.shape[:2]
    transform = {
        "original_width": w0, "original_height": h0,
        "oriented_width": oriented.shape[1], "oriented_height": oriented.shape[0],
        "processed_width": w1, "processed_height": h1,
        "scale": scale,
        "page_rotation_clockwise": orient["detected_rotation"] if mode == "whole_page_osd" else 0,
        "region_layout": layout,
        "skew": skew,
    }
    if stroke_info:
        transform["stroke_width"] = stroke_info
    return processed, orient, transform, {"pixel_results": pixel_results, "overlay": overlay_img}


def build_structure(data: dict):
    words, lines = [], {}
    for i, raw in enumerate(data["text"]):
        text, conf = (raw or "").strip(), float(data["conf"][i])
        if not text or conf < 0:
            continue
        words.append({
            "text": text, "confidence": round(conf, 1),
            "left": data["left"][i], "top": data["top"][i],
            "width": data["width"][i], "height": data["height"][i],
            "block": data["block_num"][i], "paragraph": data["par_num"][i],
            "line": data["line_num"][i], "word": data["word_num"][i],
        })
        lines.setdefault((data["block_num"][i], data["par_num"][i], data["line_num"][i]), []).append(len(words) - 1)

    line_out = []
    for idxs in lines.values():
        ws = [words[j] for j in idxs]
        left, top = min(w["left"] for w in ws), min(w["top"] for w in ws)
        right = max(w["left"] + w["width"] for w in ws)
        bottom = max(w["top"] + w["height"] for w in ws)
        line_out.append({
            "text": " ".join(w["text"] for w in ws),
            "confidence": round(sum(w["confidence"] for w in ws) / len(ws), 1),
            "left": left, "top": top, "width": right - left, "height": bottom - top,
            "word_indices": idxs,
        })
    avg = round(sum(w["confidence"] for w in words) / len(words), 1) if words else None
    return words, line_out, avg


MAX_OUTPUT_BOXES = 20000


def _acquire(opts):
    if not _slots.acquire(timeout=min(opts["timeout"], 60)):
        raise OcrError("The OCR engine is busy with other workflows; try again shortly.")


def _lang_for(opts, installed):
    return validate_languages(opts["languages"], installed)


def run(data: bytes, opts: dict, want_processed_png: bool = False):
    """Returns (result_dict, processed_png_bytes | None). Raises OcrError for user-facing failures."""
    installed = installed_codes()
    lang = _lang_for(opts, installed)
    clock = _Clock(opts["timeout"])
    _acquire(opts)
    try:
        img, orient, transform, extras = process_image(data, opts, lang, installed, clock)
        text = ocr_string(img, lang, opts["psm"], clock.left()).strip()
        words, lines, avg = build_structure(ocr_data(img, lang, opts["psm"], clock.left()))
        png = encode_png(img) if want_processed_png else None
    finally:
        _slots.release()

    result = {
        "status": "success" if text or words else "empty",
        "ocr": {
            "text": text, "language": lang, "psm": opts["psm"],
            "average_confidence": avg, "orientation": orient,
            "regions": words, "lines": lines,
        },
        "processing": transform,
    }
    if opts["pixel_analysis"]["enabled"]:
        boxes = extras["pixel_results"]
        result["pixel_analysis"] = {
            "summary": {
                "box_count": len(boxes),
                "text_box_count": sum(1 for b in boxes if b["likely_text_region"]),
                "coordinate_space": "oriented image (after orientation and skew correction, before preprocessing)",
                "truncated": len(boxes) > MAX_OUTPUT_BOXES,
            },
            "boxes": boxes[:MAX_OUTPUT_BOXES],
        }
    if result["status"] == "empty":
        result["message"] = "No readable text was found in the image."
    return result, png


def _stage(data, opts, upto, overlay=False):
    installed = installed_codes()
    lang = _lang_for(opts, installed) if opts["orientation_mode"] == "region_wise_auto" else "+".join(opts["languages"])
    clock = _Clock(opts["timeout"])
    _acquire(opts)
    try:
        return process_image(data, opts, lang, installed, clock, upto=upto, overlay=overlay)
    finally:
        _slots.release()


def preview(data: bytes, opts: dict, view: str = "processed") -> bytes:
    """PNG for the settings panel. Never touches the stored original."""
    if view == "overlay":
        if not opts["pixel_analysis"]["enabled"]:
            raise OcrError("Enable Pixel Box Analysis to preview the box overlay.")
        _, _, _, extras = _stage(data, opts, "oriented", overlay=True)
        return encode_png(extras["overlay"])
    img, _, _, _ = _stage(data, opts, "processed")
    return encode_png(img)


def pixel_csv(data: bytes, opts: dict) -> str:
    if not opts["pixel_analysis"]["enabled"]:
        raise OcrError("Enable Pixel Box Analysis to export the pixel CSV.")
    _, _, _, extras = _stage(data, opts, "oriented")
    rows = extras["pixel_results"]
    if not rows:
        raise OcrError("No pixel boxes were produced.")
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=list(rows[0].keys()))
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()