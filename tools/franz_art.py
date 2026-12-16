"""Turn the Franz artwork (design/franz/*.png) into what the player and the web page use.

The artwork is raster (12 moods on one sheet, the logo, the app icon) on a cream
background. Here it is cut out, freed from the background and turned into
  - colour pictures with transparency for the web (plus a dark-mode variant with
    light extras such as notes and "zzz"),
  - 16-grey-level pictures for the OLED (light outline, grey body, black eyes,
    white shine - like an OLED negative of the drawing),
  - the app icons (rounded, full-bleed for iOS, maskable for Android).
"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from PIL import Image

MOODS = [["normal", "play", "sleep", "listen", "wait", "ask"],
         ["excited", "sad", "confused", "surprised", "angry", "thinking"]]
SHEET_ROWS = [(21, 264), (336, 574)]          # face rows on the mood sheet (labels excluded)
LEFT, TOP, WIDTH, HEIGHT = 46, 42, 345, 258     # common canvas: body top-left at (LEFT, TOP)
FLIEDER = (233, 221, 247)


def biggest_part(mask: np.ndarray) -> np.ndarray:
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), 8)
    if count <= 1:
        return np.zeros(mask.shape, bool)
    return labels == 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))


def filled(mask: np.ndarray) -> np.ndarray:
    """The mask with its holes filled (eyes, cheeks inside the body)."""
    outside = (~mask).astype(np.uint8)
    flood = np.zeros((mask.shape[0] + 2, mask.shape[1] + 2), np.uint8)
    cv2.floodFill(outside, flood, (0, 0), 2)
    return outside != 2


def cut_out(rgb: np.ndarray, background: np.ndarray, softness: float = 110.0) -> np.ndarray:
    """Remove the cream background; the body and everything inside it stays fully opaque."""
    diff = np.abs(rgb.astype(float) - background[None, None, :]).max(axis=2)
    alpha = np.clip(diff / softness, 0, 1)
    a = np.maximum(alpha, 1e-3)[..., None]
    colour = np.clip((rgb.astype(float) - (1 - a) * background[None, None, :]) / a, 0, 255)
    inside = filled(biggest_part(alpha > 0.5))
    inner = cv2.erode(inside.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
    alpha[inner] = 1.0
    colour[inner] = rgb[inner]
    return np.dstack([colour, alpha * 255]).astype(np.uint8)


def body_box(rgba: np.ndarray) -> tuple[int, int, int, int]:
    x, y, w, h = cv2.boundingRect(biggest_part(rgba[..., 3] > 128).astype(np.uint8))
    return x, y, w, h


def moods(sheet: Path) -> dict[str, Image.Image]:
    image = np.asarray(Image.open(sheet).convert("RGB"))
    background = np.median(image[0:10, 0:400].reshape(-1, 3), axis=0).astype(float)
    ink = np.abs(image.astype(int) - background.astype(int)).sum(axis=2) > 40
    result = {}
    for (y0, y1), names in zip(SHEET_ROWS, MOODS):
        columns = ink[y0:y1].sum(axis=0)
        bands, start = [], None
        for x, value in enumerate(columns):
            if value > 0 and start is None:
                start = x
            if value == 0 and start is not None:
                bands.append((start, x))
                start = None
        merged: list[tuple[int, int]] = []
        for band in bands:
            if merged and band[0] - merged[-1][1] < 25:
                merged[-1] = (merged[-1][0], band[1])
            else:
                merged.append(band)
        if len(merged) != len(names):
            raise ValueError(f"expected {len(names)} faces in a row, found {len(merged)}")
        for (x0, x1), name in zip(merged, names):
            rgba = cut_out(image[y0 - 6:y1 + 6, x0 - 6:x1 + 6], background)
            bx, by, _w, _h = body_box(rgba)
            canvas = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
            piece = Image.fromarray(rgba).crop((max(0, bx - LEFT), max(0, by - TOP), rgba.shape[1], rgba.shape[0]))
            canvas.alpha_composite(piece, (max(0, LEFT - bx), max(0, TOP - by)))
            result[name] = canvas
    return result


def dark_variant(picture: Image.Image) -> Image.Image:
    """Dark extras (notes, zzz, lines, letters) turned light, for dark backgrounds."""
    a = np.asarray(picture).copy()
    body = cv2.dilate(biggest_part(a[..., 3] > 128).astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool)
    dark_extra = (a[..., 3] > 0) & ~body & (a[..., :3].astype(int).mean(axis=2) < 110)
    a[dark_extra, 0], a[dark_extra, 1], a[dark_extra, 2] = FLIEDER
    return Image.fromarray(a)


def to_oled(picture: Image.Image, width: int, height: int, crop: tuple[int, int, int, int] | None = None) -> Image.Image:
    """The drawing as an OLED negative in 16 grey levels, fitted into width x height (bottom aligned)."""
    a = np.asarray(picture).astype(int)
    rgb, alpha = a[..., :3], a[..., 3] / 255.0
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    luminance = 0.3 * r + 0.59 * g + 0.11 * b
    inside = filled(biggest_part(alpha > 0.5))
    exterior = ~inside
    grey = np.clip(72 + (luminance - 110) * 0.35, 60, 130)            # purple body, soft shading kept
    dark = (luminance < 85) & (alpha > 0.3)
    count, labels, _stats, _ = cv2.connectedComponentsWithStats(dark.astype(np.uint8), 8)
    touching = cv2.dilate(exterior.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool)
    outline_ids = list(set(np.unique(labels[dark & touching])) - {0})
    outline = np.isin(labels, outline_ids) & dark
    grey[dark] = 0                       # eyes, mouth, brows
    grey[outline] = 232                  # outline and extras: light
    yellow = (r > 190) & (g > 140) & (b < 130)
    orange = (r > 180) & (g > 90) & (g <= 160) & (b < 90)
    grey[yellow & inside] = 160
    grey[orange & inside] = 110
    grey[(yellow | orange) & exterior] = 232
    pink = (r > 215) & (r - b > 10) & (g < 205) & (b > 150)
    grey[pink & inside] = 150
    white = (luminance > 225) & ((rgb.max(axis=2) - rgb.min(axis=2)) < 40)
    grey[white] = 255
    rest = exterior & ~dark & ~yellow & ~orange
    grey[rest] = np.clip(luminance[rest] * 1.6, 0, 232)
    image = Image.fromarray((grey * alpha).astype(np.uint8), "L")
    if crop:
        image = image.crop(crop)
    scale = min(width / image.width, height / image.height)
    small = image.resize((max(1, round(image.width * scale)), max(1, round(image.height * scale))), Image.LANCZOS)
    tile = Image.new("L", (width, height), 0)
    tile.paste(small, ((width - small.width) // 2, height - small.height))
    return tile.point(lambda value: (value // 17) * 17)


def oled_face(picture: Image.Image) -> Image.Image:
    return to_oled(picture, 70, 62, crop=(LEFT - 30, 0, LEFT + 290, HEIGHT))


def logo(path: Path) -> Image.Image:
    image = np.asarray(Image.open(path).convert("RGB"))
    background = np.median(image[0:10, 0:300].reshape(-1, 3), axis=0).astype(float)
    picture = Image.fromarray(cut_out(image, background))
    box = picture.getchannel("A").point(lambda value: 255 if value > 40 else 0).getbbox()
    pad = 6
    return picture.crop((max(0, box[0] - pad), max(0, box[1] - pad),
                         min(picture.width, box[2] + pad), min(picture.height, box[3] + pad)))


def app_icon(path: Path) -> tuple[Image.Image, Image.Image]:
    """(rounded icon with transparent corners, full-bleed square for iOS/maskable)."""
    image = np.asarray(Image.open(path).convert("RGB")).astype(np.uint8)
    values = image.astype(int)
    saturated = (values.max(axis=2) - values.min(axis=2) > 45) | (values.mean(axis=2) < 90)
    shape = filled(biggest_part(saturated)).astype(np.uint8)
    shape = cv2.morphologyEx(shape, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    x, y, w, h = cv2.boundingRect(shape)
    side = max(w, h)
    crop = image[y:y + side, x:x + side].copy()
    mask = cv2.erode(shape[y:y + side, x:x + side], np.ones((3, 3), np.uint8))
    soft = cv2.GaussianBlur(mask.astype(np.float32), (0, 0), 1.2)
    rounded = Image.fromarray(np.dstack([crop, (soft * 255).astype(np.uint8)]))
    holes = (1 - mask).astype(np.uint8) * 255
    small = cv2.resize(crop, (side // 4, side // 4), interpolation=cv2.INTER_AREA)
    small_holes = cv2.dilate(cv2.resize(holes, (side // 4, side // 4), interpolation=cv2.INTER_NEAREST),
                             np.ones((3, 3), np.uint8))
    filled_small = cv2.GaussianBlur(cv2.inpaint(small, small_holes, 12, cv2.INPAINT_TELEA), (0, 0), 6)
    big = cv2.resize(filled_small, (side, side), interpolation=cv2.INTER_CUBIC)
    bleed = (crop * soft[..., None] + big * (1 - soft[..., None])).astype(np.uint8)
    return rounded, Image.fromarray(bleed)
