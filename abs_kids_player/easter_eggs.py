"""Easter eggs: hold a knob for 5 seconds and Franz plays a sound.

  Menu knob    -> "Was ist denn hier los?"
  Volume knob  -> a perfect fart

The sound files are not part of the repository. The player downloads them once from
the addresses below (as soon as it is online) and keeps them in its cache folder.
"""
from __future__ import annotations

import os
import threading
import time
import urllib.request
from pathlib import Path

from .playback import load_gstreamer, volume_amplitude

SOUNDS = {
    "menu": ("was-ist-denn-hier-los.mp3", "https://www.myinstants.com/media/sounds/was-ist-denn-hier-los.mp3"),
    "volume": ("perfect-fart.mp3", "https://www.myinstants.com/media/sounds/perfect-fart.mp3"),
}
MAX_SOUND_BYTES = 3 * 1024 * 1024
MIN_EGG_VOLUME_PERCENT = 25          # audible even when the player is turned all the way down
PREFETCH_RETRY_SECONDS = 600.0
PLAY_TIMEOUT_SECONDS = 20


def sound_dir() -> Path:
    audio = os.environ.get("CHAPTER_AUDIO_CACHE_DIR", "").strip()
    base = Path(audio).expanduser().parent if audio else Path.home() / ".cache" / "chapter"
    return base / "sounds"


def sound_path(name: str) -> Path | None:
    entry = SOUNDS.get(name)
    return sound_dir() / entry[0] if entry else None


def looks_like_mp3(head: bytes) -> bool:
    return head.startswith(b"ID3") or (len(head) >= 2 and head[0] == 0xFF and head[1] & 0xE0 == 0xE0)


def download_sound(name: str, opener=urllib.request.urlopen) -> Path | None:
    entry = SOUNDS.get(name)
    if entry is None:
        return None
    path = sound_dir() / entry[0]
    if path.exists() and path.stat().st_size > 0:
        return path
    request = urllib.request.Request(entry[1], headers={"User-Agent": "Mozilla/5.0 (Chapter audiobook player)"})
    try:
        with opener(request, timeout=15) as response:
            data = response.read(MAX_SOUND_BYTES + 1)
    except Exception as error:
        print(f"Easter egg sound {name} could not be downloaded: {error}")
        return None
    if len(data) > MAX_SOUND_BYTES or not looks_like_mp3(data[:4]):
        print(f"Easter egg sound {name}: the download is not an MP3")
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".part")
    temporary.write_bytes(data)
    os.replace(temporary, path)
    return path


def egg_volume(volume_percent: int, muted: bool, scale: float = 1.0) -> float:
    percent = MIN_EGG_VOLUME_PERCENT if muted or volume_percent <= 0 else max(volume_percent, MIN_EGG_VOLUME_PERCENT)
    return volume_amplitude(percent) * scale


class EasterEggPlayer:
    def __init__(self) -> None:
        self._active = 0
        self._lock = threading.Lock()
        self._last_prefetch = -1e9

    @property
    def active(self) -> bool:
        return self._active > 0

    def prefetch(self) -> None:
        """Download missing sounds in the background (at most every 10 minutes)."""
        if all((sound_path(name) or Path()).exists() for name in SOUNDS):
            return
        now = time.monotonic()
        if now - self._last_prefetch < PREFETCH_RETRY_SECONDS:
            return
        self._last_prefetch = now

        def run() -> None:
            for name in SOUNDS:
                download_sound(name)

        threading.Thread(target=run, daemon=True, name="chapter-egg-download").start()

    def play(self, name: str, volume: float, device: str = "") -> bool:
        with self._lock:
            if self._active:
                return False            # one at a time
            self._active += 1

        def run() -> None:
            try:
                path = download_sound(name)
                if path is not None:
                    play_file(path, volume, device)
            except Exception as error:
                print(f"Easter egg {name} failed: {error}")
            finally:
                with self._lock:
                    self._active -= 1

        threading.Thread(target=run, daemon=True, name="chapter-egg").start()
        return True


def play_file(path: Path, volume: float, device: str = "") -> None:
    Gst = load_gstreamer()
    player = Gst.ElementFactory.make("playbin", None)
    if player is None:
        return
    player.set_property("uri", path.resolve().as_uri())
    player.set_property("volume", max(0.0, min(volume, 1.0)))
    if device:
        sink = Gst.ElementFactory.make("alsasink", None)
        if sink is not None:
            sink.set_property("device", device)
            player.set_property("audio-sink", sink)
    try:
        player.set_state(Gst.State.PLAYING)
        player.get_bus().timed_pop_filtered(
            PLAY_TIMEOUT_SECONDS * Gst.SECOND, Gst.MessageType.EOS | Gst.MessageType.ERROR
        )
    finally:
        player.set_state(Gst.State.NULL)
