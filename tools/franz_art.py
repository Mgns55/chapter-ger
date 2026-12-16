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

MOODS = ["normal", "play", "sleep", "listen",          # card sheet: 3 rows x 4 cards,
         "wait", "ask", "excited", "sad",                # each with the colour face on top
         "confused", "surprised", "angry", "thinking"]   # and a black OLED preview below
LEFT, TOP, WIDTH, HEIGHT = 30, 30, 280, 245     # common canvas: body top-left at (LEFT, TOP)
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


def keep_franz(rgba: np.ndarray) -> np.ndarray:
    """Franz plus real extras (the note); card edges, shadows and specks go."""
    solid = (rgba[..., 3] > 60).astype(np.uint8)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(solid, 8)
    if count <= 1:
        return rgba
    biggest = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    height, width = solid.shape
    keep = np.zeros(solid.shape, bool)
    for index in range(1, count):
        x, y, w, h, area = stats[index]
        touches_edge = x <= 1 or y <= 1 or x + w >= width - 1 or y + h >= height - 1
        if index == biggest or (area > 120 and not touches_edge):
            keep |= labels == index
    keep = cv2.dilate(keep.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool)
    result = rgba.copy()
    result[..., 3][~keep] = 0
    return result


def moods(sheet: Path) -> dict[str, Image.Image]:
    """The 12 faces of the card sheet, each on the same canvas (body at the same place)."""
    image = np.asarray(Image.open(sheet).convert("RGB"))
    dark = (image.astype(int).mean(axis=2) < 40).astype(np.uint8)
    count, _labels, stats, _ = cv2.connectedComponentsWithStats(dark, 8)
    previews = [tuple(int(v) for v in stats[i, :4]) for i in range(1, count)
                if 175 <= stats[i, 2] <= 195 and 118 <= stats[i, 3] <= 132]     # the black OLED previews
    previews.sort(key=lambda box: (round(box[1] / 100), box[0]))
    if len(previews) != len(MOODS):
        raise ValueError(f"expected {len(MOODS)} cards, found {len(previews)}")
    result = {}
    for (x, y, w, _h), name in zip(previews, MOODS):
        region = image[y - 245:y - 4, x - 45:x + w + 45]
        border = np.concatenate([region[:6].reshape(-1, 3), region[:, :6].reshape(-1, 3)])
        rgba = cut_out(region, np.median(border, axis=0).astype(float))
        rgba[..., 3][rgba[..., 3] < 30] = 0
        rgba = keep_franz(rgba)
        bx, by, _bw, _bh = body_box(rgba)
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
    return to_oled(picture, 70, 62)


def logo(path: Path) -> Image.Image:
    image = np.asarray(Image.open(path).convert("RGB"))
    background = np.median(image[0:10, 0:300].reshape(-1, 3), axis=0).astype(float)
    picture = Image.fromarray(cut_out(image, background))
    box = picture.getchannel("A").point(lambda value: 255 if value > 40 else 0).getbbox()
    pad = 6
    return picture.crop((max(0, box[0] - pad), max(0, box[1] - pad),
                         min(picture.width, box[2] + pad), min(picture.height, box[3] + pad)))


def app_icon(path: Path) -> tuple[Image.Image, Image.Image, Image.Image]:
    """From the full-bleed square artwork: (rounded with transparent corners, full bleed, maskable)."""
    from PIL import ImageDraw, ImageFilter

    square = Image.open(path).convert("RGB")
    side = min(square.size)
    square = square.crop((0, 0, side, side))
    big = side * 2
    mask = Image.new("L", (big, big), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, big - 1, big - 1), radius=big * 0.225, fill=255)
    rounded = square.convert("RGBA")
    rounded.putalpha(mask.resize((side, side), Image.LANCZOS))
    # maskable: the launcher may cut a circle (safe zone = middle 80 %), so give Franz room
    border = np.concatenate([np.asarray(square)[:8].reshape(-1, 3), np.asarray(square)[-8:].reshape(-1, 3),
                             np.asarray(square)[:, :8].reshape(-1, 3), np.asarray(square)[:, -8:].reshape(-1, 3)])
    maskable = Image.new("RGB", (side, side), tuple(int(v) for v in np.median(border, axis=0)))
    inner = round(side * 0.76)
    feather = Image.new("L", (inner, inner), 0)
    edge = round(inner * 0.08)
    ImageDraw.Draw(feather).rectangle((edge, edge, inner - edge, inner - edge), fill=255)
    feather = feather.filter(ImageFilter.GaussianBlur(edge / 2))
    maskable.paste(square.resize((inner, inner), Image.LANCZOS), ((side - inner) // 2, (side - inner) // 2), feather)
    return rounded, square, maskable


def splash_screen(path: Path, width: int, height: int) -> Image.Image:
    """The splash artwork (logo on cream) for one screen size: logo centred, 72 % of the width."""
    source = Image.open(path).convert("RGB")
    background = source.getpixel((4, 4))
    picture = logo(path)
    target_width = round(width * 0.72)
    scaled = picture.resize((target_width, round(picture.height * target_width / picture.width)), Image.LANCZOS)
    screen = Image.new("RGBA", (width, height), background + (255,))
    screen.alpha_composite(scaled, ((width - scaled.width) // 2, (height - scaled.height) // 2))
    return screen.convert("RGB")
