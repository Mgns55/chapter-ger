"""Pictures for the OLED: fonts, Franz's faces, control symbols and book covers.

Everything here is made once and kept: the display loop only pastes small
ready-made images, so the Pi 3A+ stays quick. The covers are fetched in the
background, turned into 16 grey levels and stored on the SD card, so they are
there offline too.

Grey values follow the Franz design: #E8E8E8 for primary things, #9A9A9A for
secondary ones, #333333 for tracks.
"""

from __future__ import annotations

import io
import os
import re
import threading
import time
import urllib.parse
import urllib.request
from collections import OrderedDict, deque
from pathlib import Path
from typing import Callable

PRIMARY = 232
SECONDARY = 154
TRACK = 51

ASSET_DIR = Path(__file__).resolve().parent / "assets"
FONT_DIR = ASSET_DIR / "fonts"
FACE_DIR = ASSET_DIR / "oled"
FACE_HEIGHT = 62
COVER_SIZE = 60
SUPERSAMPLE = 4

FALLBACK_FONTS = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
)

_fonts: dict[tuple[str, int], object] = {}
_faces: dict[str, object] = {}
_icons: dict[tuple, object] = {}
_lock = threading.Lock()


# ------------------------------------------------------------------ fonts
def font(kind: str, size: int):
    """kind: 'bold' / 'regular' (Andika, made for beginning readers), 'mono' (times)."""
    key = (kind, size)
    cached = _fonts.get(key)
    if cached is not None:
        return cached
    from PIL import ImageFont

    names = {
        "bold": "Andika-Bold.ttf",
        "regular": "Andika-Regular.ttf",
        "mono": "JetBrainsMono-SemiBold.ttf",
    }
    loaded = None
    for path in (FONT_DIR / names.get(kind, names["bold"]), *map(Path, FALLBACK_FONTS)):
        try:
            loaded = ImageFont.truetype(str(path), size=size, layout_engine=ImageFont.Layout.BASIC)
            break
        except (OSError, ValueError):
            continue
    if loaded is None:
        loaded = ImageFont.load_default()
    _fonts[key] = loaded
    return loaded


def text_width(text: str, used_font) -> int:
    try:
        return int(round(used_font.getlength(text)))
    except AttributeError:      # bitmap fallback font
        left, _top, right, _bottom = used_font.getbbox(text)
        return right - left


def fit(text: str, used_font, width: int) -> str:
    if text_width(text, used_font) <= width:
        return text
    while text and text_width(text + "…", used_font) > width:
        text = text[:-1]
    return text.rstrip() + "…"


def wrap_two(text: str, used_font, width: int) -> tuple[str, str]:
    """One line if it fits; otherwise the most balanced split into two (the second shortened if needed)."""
    if text_width(text, used_font) <= width:
        return text, ""
    words = text.split()
    best: tuple[float, str, str] | None = None
    for cut in range(1, len(words)):
        first, second = " ".join(words[:cut]), " ".join(words[cut:])
        if text_width(first, used_font) <= width:
            score = abs(text_width(first, used_font) - min(text_width(second, used_font), width))
            if text_width(second, used_font) > width:
                score += 1000          # prefer splits where both lines fit
            if best is None or score < best[0]:
                best = (score, first, second)
    if best is None:
        return fit(text, used_font, width), ""
    return best[1], fit(best[2], used_font, width)


# ------------------------------------------------------------------ Franz
MOODS = ("normal", "play", "sleep", "listen", "wait", "ask",
         "excited", "sad", "confused", "surprised", "angry", "thinking")


def face(mood: str):
    """Franz as a ready 70 x 62 grey picture (made from design/franz by tools/make_assets.py)."""
    cached = _faces.get(mood)
    if cached is not None:
        return cached
    from PIL import Image

    try:
        image = Image.open(FACE_DIR / f"franz-{mood}.png").convert("L")
        image.load()
    except OSError:
        image = Image.new("L", (70, FACE_HEIGHT), 0)
    _faces[mood] = image
    return image


def logo():
    """The Franz logo (mascot + name) for the start picture, 56 px high."""
    cached = _faces.get("__logo__")
    if cached is not None:
        return cached
    from PIL import Image

    try:
        image = Image.open(FACE_DIR / "logo.png").convert("L")
        image.load()
    except OSError:
        image = None
    _faces["__logo__"] = image
    return image


# ------------------------------------------------------------------ symbols
def icon(name: str, size: int, colour: int = PRIMARY, background: int = 0, **options):
    """A control symbol as a grey picture (size x size), drawn smooth once and kept."""
    key = (name, size, colour, background, tuple(sorted(options.items())))
    with _lock:
        cached = _icons.get(key)
    if cached is not None:
        return cached
    from PIL import Image, ImageDraw

    s = size * SUPERSAMPLE
    big = Image.new("L", (s, s), background)
    draw = ImageDraw.Draw(big)
    DRAWERS[name](draw, s, colour, background, **options)
    image = big.resize((size, size), Image.LANCZOS)
    with _lock:
        _icons[key] = image
    return image


def _poly(draw, s, points, colour):
    draw.polygon([(x * s, y * s) for x, y in points], fill=colour)


def _rect(draw, s, box, radius, colour):
    x0, y0, x1, y1 = box
    draw.rounded_rectangle((x0 * s, y0 * s, x1 * s, y1 * s), radius=radius * s, fill=colour)


def _line(draw, s, points, colour, width):
    draw.line([(x * s, y * s) for x, y in points], fill=colour, width=max(1, int(width * s)), joint="curve")
    for x, y in (points[0], points[-1]):
        r = width * s / 2
        draw.ellipse((x * s - r, y * s - r, x * s + r, y * s + r), fill=colour)


def _home(draw, s, c, _bg):
    _poly(draw, s, [(.5, .1), (.95, .5), (.82, .5), (.82, .9), (.18, .9), (.18, .5), (.05, .5)], c)


def _prev(draw, s, c, _bg):
    _rect(draw, s, (.12, .2, .25, .8), .03, c)
    _poly(draw, s, [(.9, .2), (.9, .8), (.3, .5)], c)


def _next(draw, s, c, _bg):
    _rect(draw, s, (.75, .2, .88, .8), .03, c)
    _poly(draw, s, [(.1, .2), (.1, .8), (.7, .5)], c)


def _play(draw, s, c, _bg):
    _poly(draw, s, [(.25, .12), (.25, .88), (.88, .5)], c)


def _pause(draw, s, c, _bg):
    _rect(draw, s, (.22, .15, .42, .85), .05, c)
    _rect(draw, s, (.58, .15, .78, .85), .05, c)


def _moon(draw, s, c, bg):
    draw.ellipse((.12 * s, .1 * s, .88 * s, .86 * s), fill=c)
    draw.ellipse((.36 * s, -.02 * s, 1.04 * s, .66 * s), fill=bg)


def _speaker(draw, s, c, _bg, waves: int = 2, muted: bool = False):
    _poly(draw, s, [(.08, .36), (.28, .36), (.52, .14), (.52, .86), (.28, .64), (.08, .64)], c)
    if muted:
        _line(draw, s, [(.66, .34), (.94, .66)], c, .09)
        _line(draw, s, [(.94, .34), (.66, .66)], c, .09)
        return
    for index in range(waves):
        r = .2 + .16 * index
        draw.arc(((.5 - r) * s, (.5 - r) * s, (.5 + r) * s, (.5 + r) * s), -50, 50, fill=c, width=int(.08 * s))


def _check(draw, s, c, _bg):
    _line(draw, s, [(.15, .52), (.4, .78), (.88, .24)], c, .14)


def _cross(draw, s, c, _bg):
    _line(draw, s, [(.22, .22), (.78, .78)], c, .14)
    _line(draw, s, [(.78, .22), (.22, .78)], c, .14)


def _back(draw, s, c, _bg):
    _line(draw, s, [(.85, .5), (.2, .5)], c, .12)
    _line(draw, s, [(.45, .22), (.17, .5), (.45, .78)], c, .12)


def _restart(draw, s, c, _bg):
    draw.arc((.14 * s, .14 * s, .86 * s, .86 * s), 200, 470, fill=c, width=int(.11 * s))
    _poly(draw, s, [(.06, .28), (.34, .3), (.18, .52)], c)


def _headphones(draw, s, c, _bg):
    draw.arc((.12 * s, .1 * s, .88 * s, .86 * s), 180, 360, fill=c, width=int(.1 * s))
    _rect(draw, s, (.08, .48, .3, .9), .06, c)
    _rect(draw, s, (.7, .48, .92, .9), .06, c)


def _bluetooth(draw, s, c, _bg):
    points = [(.3, .3), (.72, .7), (.5, .9), (.5, .1), (.72, .3), (.3, .7)]
    draw.line([(x * s, y * s) for x, y in points], fill=c, width=int(.1 * s), joint="curve")


def _battery(draw, s, c, bg, level: int = 100, charging: bool = False):
    draw.rounded_rectangle((.04 * s, .26 * s, .86 * s, .74 * s), radius=.1 * s, outline=c, width=int(.08 * s))
    _rect(draw, s, (.88, .4, .96, .6), .02, c)
    inner = max(0.0, min(1.0, level / 100))
    if inner > 0:
        _rect(draw, s, (.14, .36, .14 + .62 * inner, .64), .04, c)
    if charging:
        _poly(draw, s, [(.5, .3), (.34, .53), (.47, .53), (.42, .72), (.6, .46), (.48, .46)], bg)


DRAWERS: dict[str, Callable] = {
    "home": _home, "prev": _prev, "next": _next, "play": _play, "pause": _pause, "moon": _moon,
    "speaker": _speaker, "check": _check, "cross": _cross, "back": _back, "restart": _restart,
    "headphones": _headphones, "bluetooth": _bluetooth, "battery": _battery,
}


# ------------------------------------------------------------------ covers
def cover_from_bytes(data: bytes, size: int = COVER_SIZE):
    """A cover as a size x size picture in the panel's 16 grey levels (Floyd-Steinberg)."""
    from PIL import Image, ImageDraw, ImageOps

    image = Image.open(io.BytesIO(data))
    image.draft("RGB", (size * 4, size * 4))           # JPEG: decode small, much faster on the Pi
    image = ImageOps.exif_transpose(image).convert("L")
    image = ImageOps.fit(image, (size, size), Image.LANCZOS)
    image = ImageOps.autocontrast(image, cutoff=1)
    # the lowest grey levels hardly show on an OLED: lift the dark end a little
    image = image.point(lambda v: 0 if v < 8 else int(24 + v * (255 - 24) / 255))
    palette = Image.new("P", (1, 1))
    palette.putpalette(sum(([level * 17] * 3 for level in range(16)), []) + [0] * (768 - 48))
    image = image.convert("RGB").quantize(palette=palette, dither=Image.Dither.FLOYDSTEINBERG).convert("L")
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size - 1, size - 1), radius=7, fill=255)
    result = Image.new("L", (size, size), 0)
    result.paste(image, (0, 0), mask)
    return result


def sized_cover_url(url: str, width: int = 128) -> str:
    """Ask Audiobookshelf for a small picture instead of the full-size cover."""
    parsed = urllib.parse.urlparse(url)
    if "/api/items/" not in parsed.path or not parsed.path.endswith("/cover"):
        return url
    query = [(k, v) for k, v in urllib.parse.parse_qsl(parsed.query) if k not in ("width", "format")]
    query += [("width", str(width)), ("format", "jpeg")]
    return urllib.parse.urlunparse(parsed._replace(query=urllib.parse.urlencode(query)))


def default_cover_dir() -> Path:
    configured = os.environ.get("ABS_KIDS_PLAYER_STATE_DIR", "").strip()
    base = Path(configured).expanduser() if configured else Path.home() / ".local" / "state" / "abs-kids-player"
    return base / "covers"


def _download(url: str, timeout: float = 8.0, limit: int = 3 * 1024 * 1024) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "Franz/1"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("cover too large")
    return data


class CoverCache:
    """Covers by book id: memory, then SD card, else fetched by one quiet background thread."""

    MEMORY_ITEMS = 48
    RETRY_SECONDS = 300.0
    PAUSE_BETWEEN_DOWNLOADS = 0.25

    def __init__(self, directory: Path | None = None, fetch: Callable[[str], bytes] = _download,
                 start_thread: bool = True) -> None:
        self.directory = directory or default_cover_dir()
        self.fetch = fetch
        self.generation = 0                 # goes up whenever a new cover is ready (redraw)
        self._memory: OrderedDict[str, object] = OrderedDict()
        self._queue: deque[tuple[str, str]] = deque()
        self._queued: set[str] = set()
        self._failed: dict[str, float] = {}
        self._missing_on_disk: set[str] = set()
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None
        self._start_thread = start_thread

    @staticmethod
    def file_name(key: str) -> str:
        return re.sub(r"[^A-Za-z0-9_.-]", "_", key)[:120] + ".png"

    def get(self, key: str, url: str = ""):
        """The cover if it is ready; otherwise None (and it is fetched in the background)."""
        if not key:
            return None
        with self._lock:
            image = self._memory.get(key)
            if image is not None:
                self._memory.move_to_end(key)
                return image
            on_disk_known_missing = key in self._missing_on_disk
        if not on_disk_known_missing:
            image = self._load_from_disk(key)
            if image is not None:
                return image
        if url:
            self.request(key, url, urgent=True)
        return None

    def _load_from_disk(self, key: str):
        from PIL import Image

        path = self.directory / self.file_name(key)
        try:
            image = Image.open(path).convert("L")
            image.load()
        except (OSError, ValueError):
            with self._lock:
                self._missing_on_disk.add(key)
            return None
        self._remember(key, image)
        return image

    def _remember(self, key: str, image) -> None:
        with self._lock:
            self._memory[key] = image
            self._memory.move_to_end(key)
            while len(self._memory) > self.MEMORY_ITEMS:
                self._memory.popitem(last=False)

    def request(self, key: str, url: str, urgent: bool = False) -> None:
        if not key or not url:
            return
        with self._lock:
            if key in self._memory:
                return
            failed_at = self._failed.get(key)
            if failed_at is not None and time.monotonic() - failed_at < self.RETRY_SECONDS:
                return
            if key in self._queued:
                if urgent:          # move to the front
                    try:
                        self._queue.remove((key, url))
                    except ValueError:
                        pass
                    self._queue.appendleft((key, url))
                return
            self._queued.add(key)
            if urgent:
                self._queue.appendleft((key, url))
            else:
                self._queue.append((key, url))
        self._ensure_thread()
        self._wake.set()

    def prefetch(self, items) -> None:
        """Fetch covers that are not on the SD card yet, quietly one after the other."""
        for key, url in items:
            if key and url and not (self.directory / self.file_name(key)).exists():
                self.request(key, url)

    def _ensure_thread(self) -> None:
        if not self._start_thread or (self._thread is not None and self._thread.is_alive()):
            return
        self._thread = threading.Thread(target=self._run, name="covers", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        while True:
            self._wake.wait(timeout=30)
            self._wake.clear()
            while self.work_once():
                time.sleep(self.PAUSE_BETWEEN_DOWNLOADS)

    def work_once(self) -> bool:
        with self._lock:
            if not self._queue:
                return False
            key, url = self._queue.popleft()
        try:
            image = cover_from_bytes(self.fetch(sized_cover_url(url)))
            self.directory.mkdir(parents=True, exist_ok=True)
            path = self.directory / self.file_name(key)
            temporary = path.with_suffix(".tmp")
            image.save(temporary, format="PNG")
            temporary.replace(path)
        except Exception as error:          # no cover is never an error for the player
            print(f"Cover for {key} not available: {error}")
            with self._lock:
                self._failed[key] = time.monotonic()
                self._queued.discard(key)
            return True
        self._remember(key, image)
        with self._lock:
            self._queued.discard(key)
            self._missing_on_disk.discard(key)
            self.generation += 1
        return True


# ------------------------------------------------------------------ shapes
_shapes: dict[tuple, object] = {}


def shape(width: int, height: int, radius: float, fill: int | None = None, outline: int | None = None,
          line: float = 1.0):
    """A smooth rounded box (pill, button, track) as a grey picture, made once and kept."""
    key = (width, height, radius, fill, outline, line)
    with _lock:
        cached = _shapes.get(key)
    if cached is not None:
        return cached
    from PIL import Image, ImageDraw

    s = SUPERSAMPLE
    big = Image.new("L", (max(1, width) * s, max(1, height) * s), 0)
    ImageDraw.Draw(big).rounded_rectangle(
        (0, 0, width * s - 1, height * s - 1), radius=radius * s, fill=fill,
        outline=outline, width=max(1, int(line * s)) if outline is not None else 0,
    )
    image = big.resize((max(1, width), max(1, height)), Image.LANCZOS)
    with _lock:
        _shapes[key] = image
    return image


def product_badge() -> str:
    """'PRO' on a Franz Pro (host name ending in 'pro'), else nothing."""
    import socket

    name = (socket.gethostname() or "").split(".")[0].lower()
    return "PRO" if name.endswith("pro") and name != "pro" else ""
