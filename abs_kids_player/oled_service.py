from __future__ import annotations

import argparse
import faulthandler
import math
import os
import queue
import signal
import subprocess
import threading
import time
import traceback
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from .api import AudiobookshelfClient, AudiobookshelfError, client_from_config
from .audio_cache import AudioCache, OfflineProgressClient, shared_cache
from .oled_art import CoverCache
from .appliance_io import (
    AmpShutdownPin,
    InputEvent,
    Ky040Pins,
    NavigationRotaryInput,
    Sh1122Display,
    VolumeRotaryInput,
    create_display,
)
from .battery import BatteryMonitor
from .listening_log import record_listening
from .audio import (
    DEFAULT_MIXER_CONTROLS,
    AudioError,
    VolumeState,
    change_volume,
    play_boot_chime,
    play_control_click,
    toggle_mute,
)
from .bluetooth_audio import (
    BluetoothActionResult,
    BluetoothDevice,
    bluetooth_powered,
    connected_bluetooth_audio_device,
    pair_bluetooth_device,
    preferred_bluetooth_alsa_device,
    scan_bluetooth_devices,
    set_bluetooth_power,
    unpair_connected_bluetooth_audio_device,
)
from .config import (
    DEFAULT_SCREEN_SAVER_DIM_PERCENT,
    screen_saver_word,
    LIBRARY_SORT_ADDED,
    LIBRARY_SORT_AUTHOR,
    LIBRARY_SORT_TITLE,
    SCREEN_SAVER_BOOKS,
    SCREEN_SAVER_CHAPTER,
    SCREEN_SAVER_CLOCK,
    AMP_SHUTDOWN_GPIO,
    AppConfig,
    activate_profile,
    load_config,
    save_config,
)
from .library_cache import load_cached_books, save_cached_books
from .models import Book
from .network import get_lan_ip
from .player_control import (
    WebPlayerStatus,
    consume_web_player_commands,
    queue_web_player_command,
    save_web_player_status,
)
from .player_state import clear_last_playback, load_player_state, save_last_playback
from .podcast import (
    PodcastError,
    PodcastProgressClient,
    latest_podcast_session,
    podcast_by_book_id,
    podcast_books,
)
from .playback import GStreamerPlayback, PlaybackError
from .rotary_ui import (
    ApplianceMenu,
    CommandType,
    DisplayFrame,
    HomeFrame,
    MenuCommand,
    ScreenSaverFrame,
    SplashFrame,
    SpokenSelection,
    TwoLineFrame,
    VolumeFrame,
    WifiSetupFrame,
    author_sort_text,
    book_is_podcast,
    title_sort_text,
)
from .spoken_navigation import SpokenNavigationFeedback
from .software_update import load_update_state, mark_update_display_ready, update_state_is_active, update_state_path
from .wifi import (
    SETUP_HOTSPOT_SSID,
    SETUP_HOTSPOT_URL,
    WifiStatus,
    has_saved_home_wifi,
    run_status_command,
    wifi_status,
)
from .config import config_path
from . import easter_eggs


DEFAULT_REFRESH_SECONDS = 0.14
ANIMATION_REFRESH_SECONDS = 1 / 30       # while something glides or fades (the A-Z bar)
DEFAULT_STATUS_REFRESH_SECONDS = 5.0
DEFAULT_SPLASH_SECONDS = 0.5
DEFAULT_STARTUP_NETWORK_GRACE_SECONDS = 30.0
DEFAULT_HOME_REFRESH_SECONDS = 60.0
# While a book plays the library rarely changes; reloading it is the heaviest job the
# player has (download + parse), so do it rarely and never while someone turns a knob.
LIBRARY_REFRESH_WHILE_PLAYING_SECONDS = 900.0
LIBRARY_REFRESH_INPUT_QUIET_SECONDS = 8.0
MIN_LOOP_SECONDS = 0.03                 # an input wakes the loop at once, but not more often
CONFIG_RECHECK_SECONDS = 30.0           # reread settings at least this often even if unchanged
DEFAULT_TITLE_SCROLL_DELAY_SECONDS = 2.0
DEFAULT_TITLE_SCROLL_PX_PER_SECOND = 16.0
DEFAULT_TITLE_SCROLL_LOOP_PAUSE_SECONDS = 2.0
DEFAULT_VOLUME_OVERLAY_SECONDS = 3.0
DEFAULT_IP_OVERLAY_SECONDS = 5.0
DEFAULT_SCREEN_SAVER_IDLE_SECONDS = 300.0
LOOP_STALL_WARN_SECONDS = 2.0
HEALTH_LOG_SECONDS = 300.0
DEFAULT_SCREEN_SAVER_FRAMES_PER_SECOND = 8.0
DEFAULT_UNMUTE_VOLUME_PERCENT = 10
DEFAULT_BOOT_SPLASH_HANDOFF_PATH = "/tmp/audiobookshelf-player-oled-starting"
DEFAULT_BOOT_SPLASH_HANDOFF_SETTLE_SECONDS = 0.3
DEFAULT_PLAYBACK_STATE_SAVE_SECONDS = 5.0
DEFAULT_CONTROL_CLICK_MIN_INTERVAL_SECONDS = 0.13   # each click starts a small program: max ~8 per second
DEFAULT_SLEEP_CONFIRM_SECONDS = 30
DEFAULT_ACTIVE_BRIGHTNESS_PERCENT = 100
DEFAULT_RUNTIME_CONFIG_REFRESH_SECONDS = 1.0
DEFAULT_SOFTWARE_UPDATE_REFRESH_SECONDS = 0.2
DEFAULT_WAKE_INPUT_QUIET_SECONDS = 0.35
AMP_IDLE_OFF_SECONDS = 8.0          # amplifier off this long after the last sound
BATTERY_SHUTDOWN_DELAY_SECONDS = 4.0
VOLUME_STEP_PERCENT = 5
SPOKEN_VOLUME_INTERVAL_PERCENT = 10
SPOKEN_NAVIGATION_MIN_VOLUME_PERCENT = 10
BOOK_LOADING_FRAME = TwoLineFrame("Grabbing that book", "from the shelf...")
BLUETOOTH_PAIRING_FRAME = TwoLineFrame("Pair Bluetooth", "Put device in pair mode")
BLUETOOTH_POWER_FRAME = TwoLineFrame("Bluetooth", "Updating...")
SOFTWARE_UPDATE_FRAME = TwoLineFrame("UPDATING", "DO NOT POWER OFF")


class PlaybackCommandResult:
    def __init__(
        self,
        session=None,
        client=None,
        error_frame: DisplayFrame | None = None,
    ) -> None:
        self.session = session
        self.client = client
        self.error_frame = error_frame


class BookLoadResult:
    def __init__(
        self,
        books: list[Book] | None = None,
        error_frame: DisplayFrame | None = None,
        generation: int = 0,
    ) -> None:
        self.books = books
        self.error_frame = error_frame
        self.generation = generation


@dataclass(frozen=True)
class BluetoothStatusResult:
    enabled: bool
    connected: bool


@dataclass
class ListeningSleepTimer:
    listened_seconds: float = 0.0
    session_id: str = ""
    prompt_deadline: float = 0.0
    sleeping: bool = False
    sleep_started_at: float = 0.0

    @property
    def prompt_active(self) -> bool:
        return self.prompt_deadline > 0

    def update(
        self,
        now: float,
        elapsed_seconds: float,
        enabled: bool,
        minutes: int,
        session_id: str,
        is_playing: bool,
    ) -> str:
        if not enabled or not session_id:
            was_active = self.prompt_active or self.sleeping
            self.reset(session_id)
            return "cancel" if was_active else ""

        if session_id != self.session_id:
            self.reset(session_id)

        if self.sleeping:
            return ""

        if self.prompt_active:
            if now >= self.prompt_deadline:
                self.prompt_deadline = 0.0
                self.sleeping = True
                self.sleep_started_at = now
                return "sleep"
            return ""

        if is_playing:
            self.listened_seconds += max(0.0, elapsed_seconds)
        if self.listened_seconds < max(1, minutes) * 60:
            return ""

        self.prompt_deadline = now + DEFAULT_SLEEP_CONFIRM_SECONDS
        return "prompt"

    def countdown_seconds(self, now: float) -> int:
        if not self.prompt_active:
            return 0
        return max(0, math.ceil(self.prompt_deadline - now))

    def confirm(self) -> None:
        self.listened_seconds = 0.0
        self.prompt_deadline = 0.0
        self.sleeping = False
        self.sleep_started_at = 0.0

    def wake(self) -> bool:
        if not self.sleeping:
            return False
        self.confirm()
        return True

    def reset(self, session_id: str = "") -> None:
        self.listened_seconds = 0.0
        self.session_id = session_id
        self.prompt_deadline = 0.0
        self.sleeping = False
        self.sleep_started_at = 0.0


@dataclass
class ManualSleepTimer:
    """Einschlaf-Timer chosen on the device: 15 / 30 minutes of listening or end of chapter."""
    choice: str = ""                 # "", "15", "30" or "chapter"
    remaining_seconds: float = 0.0
    chapter_end: float = 0.0         # book position where the chosen chapter ends
    session_id: str = ""

    @property
    def active(self) -> bool:
        return bool(self.choice)

    def set(self, choice: str, session: Any, current_time: float) -> None:
        if choice not in ("15", "30", "chapter") or session is None:
            self.clear()
            return
        self.choice = choice
        self.session_id = session.id or session.library_item_id
        if choice == "chapter":
            self.chapter_end = chapter_end_after(session, current_time)
        else:
            self.remaining_seconds = int(choice) * 60.0

    def clear(self) -> None:
        self.choice = ""
        self.remaining_seconds = 0.0
        self.chapter_end = 0.0
        self.session_id = ""

    def tick(self, elapsed_seconds: float, session: Any, current_time: float, is_playing: bool) -> bool:
        """True once when the timer runs out; counts only time actually listened."""
        if not self.active:
            return False
        if session is None or (session.id or session.library_item_id) != self.session_id:
            self.clear()                 # another book or playback stopped
            return False
        if not is_playing:
            return False
        if self.choice == "chapter":
            expired = current_time >= self.chapter_end - 0.3
        else:
            self.remaining_seconds -= max(0.0, elapsed_seconds)
            expired = self.remaining_seconds <= 0
        if expired:
            self.clear()
        return expired

    @property
    def label(self) -> str:
        if self.choice == "chapter":
            return "Ch. end"
        if self.active:
            return f"{max(1, math.ceil(self.remaining_seconds / 60))} min"
        return ""


def chapter_end_after(session: Any, current_time: float) -> float:
    for chapter in getattr(session, "chapters", None) or []:
        if chapter.start <= current_time < chapter.end:
            return float(chapter.end)
    return float(getattr(session, "duration", 0) or 0)


def bluetooth_result_frame(result: BluetoothActionResult) -> DisplayFrame:
    if result.success and result.devices:
        return TwoLineFrame("Choose device", "Scroll and click")
    if result.success and result.connected is False:
        return TwoLineFrame("Bluetooth unpaired", "Internal speaker")
    if result.success and result.device_name:
        return TwoLineFrame("Paired Successfully!", result.device_name)
    if result.success:
        return TwoLineFrame("Bluetooth", "On" if result.enabled else "Off")
    return TwoLineFrame("Bluetooth failed", result.message)


def bluetooth_scanning_frame(now: float) -> TwoLineFrame:
    dots = "." * ((int(now * 2) % 3) + 1)
    return TwoLineFrame("Put your device in pairing mode", f"Searching{dots}")


def bluetooth_pairing_frame(frame: TwoLineFrame, now: float) -> TwoLineFrame:
    dots = "." * ((int(now * 2) % 3) + 1)
    return replace(frame, top=f"Pairing{dots}")


class Shutdown:
    requested = False

    def request(self, _signum: int, _frame: object) -> None:
        self.requested = True


class ControlClickFeedback:
    def __init__(self, min_interval_seconds: float = DEFAULT_CONTROL_CLICK_MIN_INTERVAL_SECONDS) -> None:
        self.min_interval_seconds = min_interval_seconds
        self.last_click_at = 0.0

    def click(self, volume_percent: int, muted: bool) -> None:
        if muted or volume_percent <= 0:
            return
        now = time.monotonic()
        if now - self.last_click_at < self.min_interval_seconds:
            return
        self.last_click_at = now
        play_control_click(min(volume_percent, 12))


def enable_stack_dump_signal() -> None:
    try:
        faulthandler.register(signal.SIGUSR1, all_threads=True)
        print("Stack dump enabled on SIGUSR1")
    except Exception as error:
        print(f"Stack dump signal could not be enabled: {error}")


def frame_for_wifi_status(status: WifiStatus, lan_ip: str | None = None) -> DisplayFrame:
    if status.connected and status.ssid == SETUP_HOTSPOT_SSID:
        return setup_frame()

    if status.connected:
        return setup_address_frame(lan_ip)

    return setup_frame()


def splash_frame() -> SplashFrame:
    return SplashFrame("chapter")


CONNECTING_WIFI_FRAME = TwoLineFrame("Connecting to Wi-Fi", "Please wait")
BATTERY_LOW_FRAME = TwoLineFrame("Battery low", "Please charge")
BATTERY_EMPTY_FRAME = TwoLineFrame("Battery empty", "Switching off")
PROFILE_SWITCH_FRAME = TwoLineFrame("Switching profile", "Please wait")

# Extra fields for the web/MQTT status that the playback object does not know.
STATUS_EXTRAS: dict = {
    "battery_percent": -1, "charging": False, "profile": "", "profiles": (),
    "output": "speaker", "headphones_available": False,
    "sleep_timer": "", "sleep_remaining": 0,
}
EASTER_EGG_FRAMES = {
    "menu": TwoLineFrame("What's going on here?!", ""),
    "volume": TwoLineFrame("Oops!", ""),
}
EASTER_EGG_FACE_SECONDS = 3.5
# Nacht-Timer chosen on the setup page: None = nothing pending, "" = off, "15" / "30" / "chapter"
PENDING_SLEEP_REQUEST: dict = {"value": None}
WEB_SEEK_LIMIT_SECONDS = 600
# "speaker" / "headphones" requested from the setup page or Home Assistant, handled by the main loop
PENDING_OUTPUT_REQUEST: dict = {"value": ""}
HEADPHONES_FRAME = TwoLineFrame("Headphones", "Speaker off")
SPEAKER_FRAME = TwoLineFrame("Speaker", "Headphones off")


def current_chapter_title(playback) -> str:
    session = getattr(playback, "session", None)
    if session is None or not getattr(session, "chapters", None):
        return ""
    for chapter in session.chapters:
        if chapter.start <= playback.current_time < chapter.end:
            return chapter.title
    return session.chapters[-1].title


def request_poweroff() -> None:
    """Shut the Pi down (allowed for the service user by /etc/sudoers.d/chapter-power)."""
    import subprocess

    print("Battery empty: shutting down")
    try:
        subprocess.run(["sudo", "-n", "/usr/bin/systemctl", "poweroff"], check=False, timeout=20)
    except (OSError, subprocess.SubprocessError) as error:
        print(f"Shutdown failed: {error}")


def profile_names(config: AppConfig) -> list[str]:
    return [profile.name for profile in config.profiles]


def switch_player_profile(name: str) -> bool:
    try:
        config = activate_profile(load_config(), name)
    except KeyError:
        print(f"Unknown profile: {name}")
        return False
    save_config(config)
    print(f"Switched to profile {name}")
    return True



def setup_frame() -> WifiSetupFrame:
    return WifiSetupFrame(SETUP_HOTSPOT_SSID, SETUP_HOTSPOT_URL)


def setup_address_frame(lan_ip: str | None = None) -> TwoLineFrame:
    ip = lan_ip or get_lan_ip()
    if ip == "IP unavailable":
        return TwoLineFrame("Wi-Fi connected", "Open setup page")
    return TwoLineFrame("Setup address", f"http://{ip}")


def frame_for_boot_state(
    status: WifiStatus,
    home_frame: DisplayFrame | None = None,
    lan_ip: str | None = None,
    startup_waiting: bool = False,
    saved_wifi: bool = False,
) -> DisplayFrame:
    if startup_waiting and not status.connected:
        return splash_frame()
    if status.connected and status.ssid == SETUP_HOTSPOT_SSID:
        return setup_frame()
    if not status.connected:
        # A home network is saved but not joined yet: say so instead of asking
        # to connect to the setup hotspot, which is not running.
        if saved_wifi:
            return CONNECTING_WIFI_FRAME
        return setup_frame()
    return home_frame or setup_address_frame(lan_ip)


def load_home_frame(
    config: AppConfig | None = None,
    client_factory=AudiobookshelfClient,
    lan_ip: str | None = None,
) -> DisplayFrame:
    if config is None:
        config = load_config()
    if not config.is_ready:
        return setup_address_frame(lan_ip)

    try:
        return home_frame_for_books(load_library_books(config, client_factory))
    except AudiobookshelfError:
        return TwoLineFrame("Books unavailable", "Check setup")


def load_library_books(
    config: AppConfig | None = None,
    client_factory=AudiobookshelfClient,
) -> list[Book]:
    config = config or load_config()
    if not config.is_ready:
        return []

    client = client_from_config(config, client_factory)
    library_id = client.choose_library_id(config.library_id)
    return books_for_menu(
        [*client.get_books(library_id), *podcast_books(config.podcasts)],
        config,
    )


def books_for_menu(books: list[Book], config: AppConfig) -> list[Book]:
    """Library as the menu shows it: optionally without finished books, in the chosen order."""
    if config.hide_finished:
        books = [book for book in books if book_is_podcast(book) or not book.finished]
    return sorted_books_for_menu(books, config.library_sort_mode)


def sorted_books_for_menu(
    books: list[Book],
    sort_mode: str = LIBRARY_SORT_TITLE,
) -> list[Book]:
    return sorted(books, key=lambda book: book_menu_sort_key(book, sort_mode))


def book_menu_sort_key(
    book: Book,
    sort_mode: str = LIBRARY_SORT_TITLE,
) -> tuple:
    title = book.display_title
    if sort_mode == LIBRARY_SORT_ADDED:
        return (-book.added_at, title_sort_text(title), title.casefold(), "")
    if sort_mode == LIBRARY_SORT_AUTHOR:
        return (
            author_sort_text(book.author) or "\uffff",
            book.author.casefold(),
            title_sort_text(title),
            title.casefold(),
        )
    return (title_sort_text(title), title.casefold(), book.author.casefold(), "")


def book_load_result(
    config: AppConfig,
    client_factory=AudiobookshelfClient,
    lan_ip: str | None = None,
) -> BookLoadResult:
    if not config.is_ready:
        return BookLoadResult(error_frame=setup_address_frame(lan_ip))

    try:
        return BookLoadResult(books=load_library_books(config, client_factory))
    except AudiobookshelfError as error:
        print(f"Book refresh failed: {error}")
        return BookLoadResult(error_frame=TwoLineFrame("Books unavailable", "Check setup"))


def start_book_load_worker(
    config: AppConfig,
    results: queue.SimpleQueue[BookLoadResult],
    client_factory=AudiobookshelfClient,
    generation: int = 0,
    cache_writer: Callable[[AppConfig, list[Book]], None] | None = None,
) -> None:
    def run() -> None:
        try:
            result = book_load_result(config, client_factory)
            result.generation = generation
            if result.books is not None and cache_writer is not None:
                cache_writer(config, result.books)
            results.put(result)
        except Exception:
            print("Book refresh worker failed:")
            traceback.print_exc()
            results.put(BookLoadResult(error_frame=TwoLineFrame("Books unavailable", "Check setup"), generation=generation))

    threading.Thread(target=run, daemon=True).start()


def bluetooth_status_result() -> BluetoothStatusResult:
    enabled = bluetooth_powered()
    connected = connected_bluetooth_audio_device() is not None if enabled else False
    return BluetoothStatusResult(enabled=enabled, connected=connected)


def start_bluetooth_status_worker(
    results: queue.SimpleQueue[BluetoothStatusResult],
    status_loader: Callable[[], BluetoothStatusResult] = bluetooth_status_result,
) -> None:
    def run() -> None:
        try:
            results.put(status_loader())
        except Exception:
            print("Bluetooth startup status worker failed:")
            traceback.print_exc()

    threading.Thread(target=run, daemon=True).start()


def home_frame_for_books(books: list[Book]) -> DisplayFrame:
    if not books:
        return TwoLineFrame("No books", "Check library")
    book = books[0]
    return HomeFrame(
        book.display_title,
        book.author,
        series_position=book.series_position,
        is_podcast=book_is_podcast(book),
    )


def scrolled_home_frame(
    frame: DisplayFrame,
    elapsed_seconds: float,
    delay_seconds: float = DEFAULT_TITLE_SCROLL_DELAY_SECONDS,
    pixels_per_second: float = DEFAULT_TITLE_SCROLL_PX_PER_SECOND,
    loop_pause_seconds: float = DEFAULT_TITLE_SCROLL_LOOP_PAUSE_SECONDS,
) -> DisplayFrame:
    if not isinstance(frame, HomeFrame) or elapsed_seconds < delay_seconds:
        return frame
    active_seconds = elapsed_seconds - delay_seconds
    loop_pause_px = round(loop_pause_seconds * pixels_per_second)
    raw_scroll_px = round(active_seconds * pixels_per_second)
    if loop_pause_px and raw_scroll_px % loop_pause_px == 0:
        scroll_px = raw_scroll_px
    else:
        scroll_px = raw_scroll_px
    return HomeFrame(
        title=frame.title,
        author=frame.author,
        series_position=frame.series_position,
        title_scroll_px=scroll_px,
        title_scrolling=True,
        section_letter=frame.section_letter,
        section_letter_fill=frame.section_letter_fill,
        muted=frame.muted,
        bluetooth_connected=frame.bluetooth_connected,
        is_podcast=frame.is_podcast,
    )


def refresh_home_cache(
    cached_home_frame: DisplayFrame | None,
    next_home_frame: DisplayFrame,
    home_frame_loaded_at: float,
    now: float,
) -> tuple[DisplayFrame, float]:
    if same_home_cache_subject(cached_home_frame, next_home_frame):
        return next_home_frame, home_frame_loaded_at
    return next_home_frame, now


def same_home_cache_subject(frame: DisplayFrame | None, next_frame: DisplayFrame) -> bool:
    if isinstance(frame, HomeFrame) and isinstance(next_frame, HomeFrame):
        return (
            frame.title == next_frame.title
            and frame.author == next_frame.author
            and frame.series_position == next_frame.series_position
            and frame.is_podcast == next_frame.is_podcast
        )
    return frame == next_frame


def volume_frame_for_state(state: VolumeState) -> VolumeFrame:
    return VolumeFrame(state.percent, muted=state.muted or state.percent <= 0)


def frame_with_mute_indicator(frame: DisplayFrame, muted: bool) -> DisplayFrame:
    if not muted or isinstance(frame, VolumeFrame):
        return frame
    if hasattr(frame, "muted"):
        return replace(frame, muted=True)
    return frame


def frame_with_status_indicators(
    frame: DisplayFrame,
    muted: bool,
    bluetooth_connected: bool,
) -> DisplayFrame:
    if hasattr(frame, "bluetooth_connected"):
        frame = replace(frame, bluetooth_connected=bluetooth_connected)
    return frame_with_mute_indicator(frame, muted)


def is_bluetooth_pairing_overlay(frame: DisplayFrame | None) -> bool:
    return isinstance(frame, TwoLineFrame) and frame.top.startswith("Pairing")


def screen_saver_is_active(now: float, last_input_at: float, idle_seconds: float) -> bool:
    return idle_seconds > 0 and now - last_input_at >= idle_seconds


def screen_saver_frame(
    now: float,
    last_input_at: float,
    frames_per_second: float = DEFAULT_SCREEN_SAVER_FRAMES_PER_SECOND,
    mode: str = SCREEN_SAVER_CHAPTER,
    words: tuple[str, ...] = ("chapter",),
    brightness_percent: int = DEFAULT_SCREEN_SAVER_DIM_PERCENT,
) -> ScreenSaverFrame:
    elapsed = max(0.0, now - last_input_at)
    if mode == SCREEN_SAVER_CLOCK:
        return ScreenSaverFrame(
            frame_index=int(elapsed * frames_per_second),
            mode=mode,
            words=(),
            clock_text=clock_screen_saver_text(),
            brightness_percent=brightness_percent,
        )
    if mode == SCREEN_SAVER_BOOKS:
        return ScreenSaverFrame(
            frame_index=int(elapsed * frames_per_second),
            mode=mode,
            words=words or ("chapter",),
            brightness_percent=brightness_percent,
        )
    return ScreenSaverFrame(
        frame_index=int(elapsed * frames_per_second),
        mode=SCREEN_SAVER_CHAPTER,
        words=words or ("chapter",),
        brightness_percent=brightness_percent,
    )


def clock_screen_saver_text(now: datetime | None = None) -> str:
    current = now or datetime.now()
    return current.strftime("%H:%M")


def screen_saver_words_for_mode(mode: str, books: list[Book], word: str = "chapter") -> tuple[str, ...]:
    if mode == SCREEN_SAVER_BOOKS:
        titles = tuple(book.display_title for book in books if book.display_title)
        return titles or (word,)
    return (word,)


def update_display_brightness(display, percent: int, current_percent: int) -> int:
    percent = min(max(int(percent), 0), 100)
    if percent == current_percent:
        return current_percent
    try:
        display.set_brightness(percent)
    except Exception as error:
        print(f"OLED brightness update failed: {error}")
    return percent


def input_activity_seen(
    overlay: DisplayFrame | None,
    menu_changed: bool,
    commands: list[MenuCommand],
    pause_playback: bool,
) -> bool:
    return overlay is not None or menu_changed or bool(commands) or pause_playback


def consume_screen_saver_wake_input(
    events: queue.SimpleQueue[InputEvent],
    screen_saver_visible: bool,
    now: float,
    quiet_until: float,
    quiet_seconds: float = DEFAULT_WAKE_INPUT_QUIET_SECONDS,
) -> tuple[bool, float]:
    if not screen_saver_visible and now >= quiet_until:
        return False, quiet_until

    consumed = False
    while True:
        try:
            events.get_nowait()
            consumed = True
        except queue.Empty:
            break

    if consumed:
        quiet_until = now + quiet_seconds
    return screen_saver_visible and consumed, quiet_until


def drain_input_events(events: queue.SimpleQueue[InputEvent]) -> None:
    while True:
        try:
            events.get_nowait()
        except queue.Empty:
            return


def effective_muted(percent: int, muted: bool) -> bool:
    return muted or percent <= 0


def speech_volume(volume_percent: int, playback) -> int:
    """Spoken feedback follows the headphone volume limit."""
    scale = getattr(playback, "headphone_volume_scale", 1.0) if getattr(playback, "headphones_output", False) else 1.0
    try:
        return max(1, round(volume_percent * float(scale)))
    except (TypeError, ValueError):
        return volume_percent


def speech_active(feedback) -> bool:
    return getattr(feedback, "pending", None) is not None or getattr(feedback, "audio_process", None) is not None


def set_amp_shutdown(amp_shutdown, muted: bool, volume_percent: int) -> bool:
    shutdown = effective_muted(volume_percent, muted)
    if amp_shutdown is not None:
        amp_shutdown.set_shutdown(shutdown)
    return shutdown


def restored_audible_volume_state(mixer_controls: tuple[str, ...]) -> VolumeState:
    steps = max(1, DEFAULT_UNMUTE_VOLUME_PERCENT // VOLUME_STEP_PERCENT)
    try:
        state = change_volume(steps, controls=mixer_controls)
    except AudioError:
        return VolumeState(percent=DEFAULT_UNMUTE_VOLUME_PERCENT, muted=False)
    if effective_muted(state.percent, state.muted):
        return VolumeState(percent=DEFAULT_UNMUTE_VOLUME_PERCENT, muted=False)
    return state


def software_volume_state_for_event(
    event: InputEvent,
    fallback_percent: int,
    fallback_muted: bool,
) -> VolumeState:
    if event.name == "volume":
        return VolumeState(
            percent=min(max(fallback_percent + event.steps * VOLUME_STEP_PERCENT, 0), 100),
            muted=False,
        )

    if event.name == "volume_click":
        if effective_muted(fallback_percent, fallback_muted):
            return VolumeState(
                percent=fallback_percent if fallback_percent > 0 else DEFAULT_UNMUTE_VOLUME_PERCENT,
                muted=False,
            )
        return VolumeState(percent=fallback_percent, muted=True)

    return VolumeState(percent=fallback_percent, muted=fallback_muted)


def unmute_for_audible_playback_commands(
    commands: list[MenuCommand],
    fallback_percent: int,
    fallback_muted: bool,
    mixer_controls: tuple[str, ...] = DEFAULT_MIXER_CONTROLS,
    software_volume_only: bool = False,
) -> tuple[list[MenuCommand], int, bool, bool, bool]:
    if not effective_muted(fallback_percent, fallback_muted):
        return commands, fallback_percent, fallback_muted, False, False

    audible_command_types = {CommandType.PLAY_BOOK, CommandType.TOGGLE_PLAYBACK}
    if not any(command.type in audible_command_types for command in commands):
        return commands, fallback_percent, fallback_muted, False, False

    if software_volume_only:
        state = VolumeState(
            percent=fallback_percent if fallback_percent > 0 else DEFAULT_UNMUTE_VOLUME_PERCENT,
            muted=False,
        )
    else:
        state = restored_audible_volume_state(mixer_controls)

    resume_from_muted_play = any(command.type == CommandType.TOGGLE_PLAYBACK for command in commands)
    filtered_commands = [command for command in commands if command.type != CommandType.TOGGLE_PLAYBACK]
    return filtered_commands, state.percent, state.muted, True, resume_from_muted_play


def run_playback_action(action, label: str) -> None:
    def run() -> None:
        try:
            action()
        except Exception:
            print(f"Playback {label} failed:")
            traceback.print_exc()

    threading.Thread(target=run, daemon=True).start()


def save_playback_state(playback: GStreamerPlayback) -> bool:
    if playback.session is None:
        return False
    save_last_playback(
        playback.session.library_item_id,
        playback.session.title,
        playback.current_time,
    )
    return True


def poll_playback_safely(playback: GStreamerPlayback) -> DisplayFrame | None:
    session = getattr(playback, "session", None)
    local = getattr(playback, "playing_local_file", False) is True
    try:
        playback.poll()
    except PlaybackError as error:
        print(f"Playback poll failed: {error}")
        cache = getattr(playback, "audio_cache", None)
        if local and isinstance(cache, AudioCache) and session is not None:
            # a stored copy that cannot be played is dropped and downloaded again later
            print(f"Removing the local copy of {session.title}")
            cache.forget_item(session.library_item_id)
        return TwoLineFrame("Playback stopped", "Check audio")
    return None


def web_status_for_playback(
    playback: GStreamerPlayback,
    volume_percent: int,
    muted: bool,
) -> WebPlayerStatus:
    extras = dict(
        battery_percent=STATUS_EXTRAS["battery_percent"],
        charging=STATUS_EXTRAS["charging"],
        profile=STATUS_EXTRAS["profile"],
        profiles=tuple(STATUS_EXTRAS["profiles"]),
        output=STATUS_EXTRAS["output"],
        headphones_available=STATUS_EXTRAS["headphones_available"],
        sleep_timer=STATUS_EXTRAS["sleep_timer"],
        sleep_remaining=STATUS_EXTRAS["sleep_remaining"],
    )
    if playback.session is None:
        return WebPlayerStatus(volume_percent=volume_percent, muted=muted or volume_percent <= 0, **extras)
    return WebPlayerStatus(
        title=playback.session.title,
        author=playback.session.author,
        current_time=playback.current_time,
        duration=playback.session.duration,
        is_playing=playback.is_playing,
        volume_percent=volume_percent,
        muted=muted or volume_percent <= 0,
        chapter=current_chapter_title(playback),
        item_id=str(getattr(playback.session, "library_item_id", "") or ""),
        **extras,
    )


WEB_STATUS_MIN_WRITE_SECONDS = 2.0
_last_web_status: WebPlayerStatus | None = None
_last_web_status_written_at = 0.0


def publish_web_player_status(
    playback: GStreamerPlayback,
    volume_percent: int,
    muted: bool,
    force: bool = False,
) -> None:
    """Write the status for the web page, but not on every loop pass.

    The loop runs about seven times a second; writing the file each time keeps
    the SD card and the single CPU core busy. Write at once when something other
    than the play position changed, otherwise at most every two seconds.
    """
    global _last_web_status, _last_web_status_written_at
    status = web_status_for_playback(playback, volume_percent, muted)
    now = time.monotonic()
    previous = _last_web_status
    only_position_moved = previous is not None and replace(
        previous, current_time=status.current_time, sleep_remaining=status.sleep_remaining
    ) == status
    if (
        not force
        and previous is not None
        and (status == previous or only_position_moved)
        and now - _last_web_status_written_at < WEB_STATUS_MIN_WRITE_SECONDS
    ):
        return
    save_web_player_status(status)
    _last_web_status = status
    _last_web_status_written_at = now


def pause_and_publish_playback(
    playback: GStreamerPlayback,
    menu: ApplianceMenu,
    volume_percent: int,
    muted: bool,
) -> None:
    if playback.is_playing:
        playback.pause(sync=True)
    playback.is_playing = False
    menu.update_playback(playback.current_time, False)
    publish_web_player_status(playback, volume_percent, muted, force=True)


def handle_web_player_commands(
    playback: GStreamerPlayback,
    menu: ApplianceMenu,
    volume_percent: int,
    muted: bool,
) -> tuple[int, bool, bool, bool]:
    changed = False
    refresh_library = False
    for command in consume_web_player_commands():
        if command.action == "set_output":
            PENDING_OUTPUT_REQUEST["value"] = command.text
            changed = True
            continue

        if command.action == "sleep_timer":
            PENDING_SLEEP_REQUEST["value"] = command.text if command.text in ("15", "30", "chapter") else ""
            changed = True
            continue

        if command.action == "seek" and command.value is not None:
            if playback.session is not None:
                offset = min(max(command.value, -WEB_SEEK_LIMIT_SECONDS), WEB_SEEK_LIMIT_SECONDS)
                playback.seek_global(playback.current_time + offset)
                menu.update_playback(playback.current_time, playback.is_playing)
                changed = True
            continue

        if command.action == "switch_profile":
            if not switch_player_profile(command.text):
                continue
            command = replace(command, action="refresh_library")
        if command.action == "reload_books":      # e.g. "hide finished" changed: keep playing
            changed = True
            refresh_library = True
            continue

        if command.action == "refresh_library":
            if playback.is_playing:
                playback.pause(sync=True)
            playback.stop()
            clear_last_playback()
            menu.set_books([])
            menu.reset_to_library()
            changed = True
            refresh_library = True
            continue

        if command.action == "resort_library":
            selected_book_id = menu.books[menu.book_index].id if menu.books else ""
            sort_mode = load_config().library_sort_mode
            menu.set_library_sort_mode(sort_mode)
            menu.set_books(sorted_books_for_menu(menu.books, sort_mode))
            if selected_book_id:
                menu.book_index = next(
                    (index for index, book in enumerate(menu.books) if book.id == selected_book_id),
                    menu.book_index,
                )
            changed = True
            continue

        if command.action == "pause":
            if playback.is_playing:
                playback.pause(sync=True)
                menu.update_playback(playback.current_time, playback.is_playing)
                changed = True
            continue

        if command.action == "play":
            if playback.session is not None and not playback.is_playing:
                if volume_percent <= 0:
                    volume_percent = DEFAULT_UNMUTE_VOLUME_PERCENT
                muted = False
                playback.resume(sync=False, percent=volume_percent, muted=muted)
                menu.update_playback(playback.current_time, playback.is_playing)
                changed = True
            continue

        if command.action == "volume" and command.value is not None:
            was_effectively_muted = effective_muted(volume_percent, muted)
            volume_percent = min(max(command.value, 0), 100)
            muted = volume_percent <= 0
            playback.set_volume_state(volume_percent, muted)
            if volume_percent <= 0 and playback.is_playing:
                playback.pause(sync=False)
                menu.update_playback(playback.current_time, playback.is_playing)
            elif was_effectively_muted and volume_percent > 0:
                muted = False
                playback.set_volume_state(volume_percent, muted)
            changed = True
    return volume_percent, muted, changed, refresh_library


class WakingInputQueue:
    """The input queue; a knob turn or press also wakes the display loop at once."""

    def __init__(self) -> None:
        self._queue: queue.SimpleQueue[InputEvent] = queue.SimpleQueue()
        self.wake = threading.Event()

    def put(self, item: InputEvent) -> None:
        self._queue.put(item)
        self.wake.set()

    def get_nowait(self) -> InputEvent:
        return self._queue.get_nowait()

    def get(self, block: bool = True, timeout: float | None = None) -> InputEvent:
        return self._queue.get(block, timeout)

    def empty(self) -> bool:
        return self._queue.empty()


def wait_for_input_or_timeout(shutdown: "Shutdown", events: Any, seconds: float, loop_started: float) -> None:
    wake = getattr(events, "wake", None)
    if wake is None:
        sleep_until_shutdown(shutdown, seconds)
        return
    remaining = max(0.0, loop_started + seconds - time.monotonic())
    if remaining > 0 and not shutdown.requested:
        wake.wait(remaining)
    wake.clear()
    spare = loop_started + MIN_LOOP_SECONDS - time.monotonic()
    if spare > 0:
        time.sleep(spare)


class WifiStatusPoller:
    """Asks NetworkManager for the Wi-Fi state on a background thread.

    nmcli can take a long time when NetworkManager is busy (reconnecting, scanning);
    before, the display loop waited for it - every 5 seconds, without a time limit."""

    def __init__(self, interval_seconds: float) -> None:
        self.interval_seconds = interval_seconds
        self.status: WifiStatus | None = None
        self.saved_wifi = False
        self._thread: threading.Thread | None = None

    def refresh(self) -> None:
        status = wifi_status(run_status_command)
        saved = self.saved_wifi
        if not status.connected:
            saved = has_saved_home_wifi(run_status_command)
        self.saved_wifi = saved
        self.status = status

    def start(self) -> None:
        def run() -> None:
            while True:
                try:
                    self.refresh()
                except Exception as error:
                    print(f"Wi-Fi status check failed: {error}")
                time.sleep(self.interval_seconds)

        self._thread = threading.Thread(target=run, daemon=True, name="chapter-wifi-status")
        self._thread.start()


def file_signature(path: Path) -> tuple[int, int] | None:
    try:
        stat = path.stat()
    except OSError:
        return None
    return (stat.st_mtime_ns, stat.st_size)


def prefetch_covers(display, books) -> None:
    """Fetch the covers that are not on the SD card yet, one by one in the background."""
    covers = getattr(display, "covers", None)
    if covers is None:
        return
    try:
        covers.prefetch((book.id, book.cover_url) for book in books)
    except Exception as error:
        print(f"Cover prefetch failed: {error}")


def run_oled_service(
    display: Sh1122Display,
    refresh_seconds: float = DEFAULT_REFRESH_SECONDS,
    status_refresh_seconds: float = DEFAULT_STATUS_REFRESH_SECONDS,
    splash_seconds: float = DEFAULT_SPLASH_SECONDS,
    startup_network_grace_seconds: float = DEFAULT_STARTUP_NETWORK_GRACE_SECONDS,
    home_refresh_seconds: float = DEFAULT_HOME_REFRESH_SECONDS,
    nav_input_enabled: bool = True,
    nav_pins: Ky040Pins = Ky040Pins(clk=5, dt=6, sw=13, reversed=True),
    volume_input_enabled: bool = True,
    volume_pins: Ky040Pins = Ky040Pins(clk=12, dt=16, sw=26, reversed=True),
    mixer_controls: tuple[str, ...] = DEFAULT_MIXER_CONTROLS,
    screen_saver_idle_seconds: float = DEFAULT_SCREEN_SAVER_IDLE_SECONDS,
    screen_saver_frames_per_second: float = DEFAULT_SCREEN_SAVER_FRAMES_PER_SECOND,
    amp_shutdown_pin: int | None = None,
    software_volume_only: bool = True,
) -> None:
    enable_stack_dump_signal()
    shutdown = Shutdown()
    signal.signal(signal.SIGTERM, shutdown.request)
    signal.signal(signal.SIGINT, shutdown.request)
    playback = GStreamerPlayback()
    playback.audio_cache = shared_cache()
    playback.listening_recorder = lambda item_id, title, seconds: record_listening(
        item_id, title, seconds, profile=STATUS_EXTRAS["profile"]
    )
    spoken_navigation = SpokenNavigationFeedback(playback.set_spoken_navigation_ducked)
    announcer = SpokenNavigationFeedback(playback.set_spoken_navigation_ducked)
    battery_monitor = BatteryMonitor()
    battery_monitor.detect_once()        # once at start; without a PiSugar never asked again
    battery_shutdown_at = 0.0
    amp_pin_failed = False
    last_sound_at = time.monotonic()
    headphones_on = False          # always start on the speaker
    amp_shutdown: AmpShutdownPin | None = None
    service_started_at = time.monotonic()

    if getattr(display, "covers", None) is None:
        try:
            display.covers = CoverCache()          # book covers, fetched quietly in the background
        except Exception as error:
            print(f"Covers unavailable: {error}")

    try:
        display.show(splash_frame())
        sleep_until_shutdown(shutdown, splash_seconds)

        events = WakingInputQueue()
        easter_egg_events: queue.SimpleQueue[str] = queue.SimpleQueue()
        egg_player = easter_eggs.EasterEggPlayer()
        nav_input: NavigationRotaryInput | None = None
        if nav_input_enabled:
            try:
                nav_input = NavigationRotaryInput(
                    events, nav=nav_pins, on_long_hold=lambda: easter_egg_events.put("menu")
                )
                print(
                    "Navigation rotary enabled on "
                    f"CLK GPIO{nav_pins.clk}, DT GPIO{nav_pins.dt}, SW GPIO{nav_pins.sw}, "
                    f"reversed={nav_pins.reversed}"
                )
            except Exception as error:
                print(f"Navigation rotary could not start: {error}")

        volume_input: VolumeRotaryInput | None = None
        if volume_input_enabled:
            try:
                volume_input = VolumeRotaryInput(
                    events, volume=volume_pins, on_long_hold=lambda: easter_egg_events.put("volume")
                )
                print(
                    "Volume rotary enabled on "
                    f"CLK GPIO{volume_pins.clk}, DT GPIO{volume_pins.dt}, SW GPIO{volume_pins.sw}"
                )
            except Exception as error:
                print(f"Volume rotary could not start: {error}")

        software_volume = 50
        software_muted = False
        control_click_feedback = ControlClickFeedback()
        if software_volume_only:
            print("Software-only volume control enabled")
        if amp_shutdown_pin is not None:
            try:
                amp_shutdown = AmpShutdownPin(amp_shutdown_pin)
                set_amp_shutdown(amp_shutdown, muted=False, volume_percent=software_volume)
                print(f"MAX98357 amp shutdown enabled on GPIO{amp_shutdown_pin}")
            except Exception as error:
                amp_shutdown = None
                print(f"MAX98357 amp shutdown could not start: {error}")

        startup_config = load_config()
        runtime_config = startup_config
        playback.set_playback_rate(startup_config.playback_speed)
        menu = ApplianceMenu(
            books_for_menu(load_cached_books(startup_config), startup_config),
            library_sort_mode=startup_config.library_sort_mode,
        )
        menu.set_group_series(startup_config.group_series)
        menu.set_profiles(profile_names(startup_config), startup_config.active_profile)
        STATUS_EXTRAS["profile"] = startup_config.active_profile or startup_config.username
        STATUS_EXTRAS["profiles"] = tuple(profile_names(startup_config))
        STATUS_EXTRAS["headphones_available"] = startup_config.headphones_enabled
        menu.set_headphones(startup_config.headphones_enabled, False)
        menu.set_bluetooth_enabled(False)
        menu.set_bluetooth_connected(False)
        menu.set_startup_resume(load_player_state())
        books_error_frame: DisplayFrame | None = None
        cached_home_frame: DisplayFrame | None = None
        home_frame_loaded_at = 0.0
        last_home_load = 0.0
        book_refresh_started = False
        book_load_in_progress = False
        book_load_generation = 0
        overlay_frame: DisplayFrame | None = None
        egg_face: DisplayFrame | None = None
        overlay_until = 0.0
        playback_loading = False
        bluetooth_enabled = False
        bluetooth_connected = False
        bluetooth_pairing_in_progress = False
        saved_wifi = False
        playback_results: queue.SimpleQueue[PlaybackCommandResult] = queue.SimpleQueue()
        book_load_results: queue.SimpleQueue[BookLoadResult] = queue.SimpleQueue()
        bluetooth_results: queue.SimpleQueue[BluetoothActionResult] = queue.SimpleQueue()
        bluetooth_status_results: queue.SimpleQueue[BluetoothStatusResult] = queue.SimpleQueue()
        if startup_config.bluetooth_enabled:
            start_bluetooth_status_worker(bluetooth_status_results)
        wifi_poller = WifiStatusPoller(status_refresh_seconds)
        wifi_poller.start()
        config_signature = file_signature(config_path())
        update_signature: tuple[int, int] | None = (-1, -1)
        last_input_at = time.monotonic()
        last_loop_at = last_input_at
        last_runtime_config_load = last_input_at
        last_full_config_load = last_input_at
        last_software_update_load = 0.0
        software_update_active = False
        software_update_display_ready = False
        software_update_screen_visible = False
        sleep_timer = ListeningSleepTimer()
        manual_sleep_timer = ManualSleepTimer()
        display_brightness_percent = DEFAULT_ACTIVE_BRIGHTNESS_PERCENT
        screen_saver_visible = False
        wake_input_quiet_until = 0.0
        paused_for_mute = False
        last_playback_volume_state: tuple[int, bool] | None = None
        last_playback_state_save = 0.0
        last_health_log = time.monotonic() - HEALTH_LOG_SECONDS + 60
        boot_chime_played = False
        while not shutdown.requested:
            try:
                now = time.monotonic()
                full_loop_elapsed = max(0.0, now - last_loop_at)
                loop_elapsed = min(full_loop_elapsed, 1.0)
                last_loop_at = now
                if full_loop_elapsed >= LOOP_STALL_WARN_SECONDS:
                    print(f"Health: display loop stalled for {full_loop_elapsed:.1f} s")
                if now - last_health_log >= HEALTH_LOG_SECONDS:
                    last_health_log = now
                    log_health(playback)
                if now - last_software_update_load >= DEFAULT_SOFTWARE_UPDATE_REFRESH_SECONDS:
                    last_software_update_load = now
                    signature = file_signature(update_state_path())
                    if signature != update_signature:
                        update_signature = signature
                        software_update_state = load_update_state()
                        software_update_active = update_state_is_active(software_update_state)
                        software_update_display_ready = software_update_state.display_ready
                if software_update_active:
                    drain_input_events(events)
                    spoken_navigation.cancel()
                    screen_saver_visible = False
                    display_brightness_percent = update_display_brightness(
                        display,
                        runtime_config.display_brightness_percent,
                        display_brightness_percent,
                    )
                    display.show(SOFTWARE_UPDATE_FRAME)
                    if not software_update_screen_visible:
                        software_update_screen_visible = True
                        pause_and_publish_playback(
                            playback,
                            menu,
                            software_volume,
                            software_muted,
                        )
                    if not software_update_display_ready:
                        try:
                            software_update_display_ready = mark_update_display_ready()
                        except OSError as error:
                            print(f"Software update display acknowledgement failed: {error}")
                    sleep_until_shutdown(shutdown, refresh_seconds)
                    continue
                software_update_screen_visible = False
                if now - last_runtime_config_load >= DEFAULT_RUNTIME_CONFIG_REFRESH_SECONDS:
                    last_runtime_config_load = now
                    signature = file_signature(config_path())
                    if signature != config_signature or now - last_full_config_load >= CONFIG_RECHECK_SECONDS:
                        config_signature = signature
                        last_full_config_load = now
                        config_changed = True
                    else:
                        config_changed = False
                else:
                    config_changed = False
                if config_changed:
                    refreshed_config = load_config()
                    if refreshed_config.playback_speed != runtime_config.playback_speed:
                        try:
                            playback.set_playback_rate(refreshed_config.playback_speed)
                        except PlaybackError as error:
                            print(f"Playback speed update failed: {error}")
                    runtime_config = refreshed_config
                    last_runtime_config_load = now
                    menu.set_group_series(runtime_config.group_series)
                    menu.set_profiles(profile_names(runtime_config), runtime_config.active_profile)
                    STATUS_EXTRAS["profile"] = runtime_config.active_profile or runtime_config.username
                    STATUS_EXTRAS["profiles"] = tuple(profile_names(runtime_config))
                    if headphones_on and not runtime_config.headphones_enabled:
                        PENDING_OUTPUT_REQUEST["value"] = "speaker"
                    elif headphones_on and playback.headphone_volume_scale != runtime_config.headphone_max_percent / 100:
                        run_playback_action(
                            lambda: playback.set_headphones_output(True, runtime_config.headphone_max_percent),
                            "headphone volume limit",
                        )
                    menu.set_headphones(runtime_config.headphones_enabled, headphones_on)
                    STATUS_EXTRAS["headphones_available"] = runtime_config.headphones_enabled
                woke_screen_saver, wake_input_quiet_until = consume_screen_saver_wake_input(
                    events,
                    screen_saver_visible,
                    now,
                    wake_input_quiet_until,
                )
                suppress_wake_input = woke_screen_saver or now < wake_input_quiet_until
                if woke_screen_saver:
                    screen_saver_visible = False
                    last_input_at = now
                    if sleep_timer.wake():
                        menu.dismiss_sleep_confirmation()
                    display_brightness_percent = update_display_brightness(
                        display,
                        runtime_config.display_brightness_percent,
                        display_brightness_percent,
                    )
                if suppress_wake_input:
                    overlay = None
                    menu_changed = False
                    commands = []
                    pause_playback = False
                    resume_playback = False
                else:
                    (
                        overlay,
                        software_volume,
                        software_muted,
                        menu_changed,
                        commands,
                        pause_playback,
                        resume_playback,
                    ) = handle_oled_input_events(
                        events,
                        menu,
                        mixer_controls=mixer_controls,
                        fallback_percent=software_volume,
                        fallback_muted=software_muted,
                        software_volume_only=software_volume_only,
                        bluetooth_enabled=bluetooth_enabled,
                        bluetooth_connected=bluetooth_connected,
                        bluetooth_available=runtime_config.bluetooth_enabled,
                        control_click_feedback=(
                            lambda: control_click_feedback.click(software_volume, software_muted)
                            if runtime_config.control_click_enabled
                            else None
                        ),
                        spoken_navigation_feedback=(
                            lambda selection: spoken_navigation.request(
                                selection.text,
                                delay_seconds=selection.delay_seconds,
                                volume_percent=speech_volume(software_volume, playback),
                                muted=software_muted,
                            )
                            if runtime_config.spoken_navigation_enabled
                            else None
                        ),
                        spoken_navigation_cancel=(
                            spoken_navigation.cancel
                            if runtime_config.spoken_navigation_enabled
                            else None
                        ),
                    )
                commands, software_volume, software_muted, unmuted_for_play, resume_from_muted_play = (
                    unmute_for_audible_playback_commands(
                        commands,
                        software_volume,
                        software_muted,
                        mixer_controls=mixer_controls,
                        software_volume_only=software_volume_only,
                    )
                )
                if unmuted_for_play:
                    resume_playback = resume_playback or resume_from_muted_play
                    menu_changed = True
                while True:
                    try:
                        playback_result = playback_results.get_nowait()
                    except queue.Empty:
                        break
                    playback_loading = False
                    menu_changed = True
                    cached_home_frame = None
                    home_frame_loaded_at = now
                    if playback_result.error_frame is not None:
                        overlay = playback_result.error_frame
                    elif playback_result.session is not None:
                        menu.set_session(playback_result.session, is_playing=playback.is_playing)
                        if save_playback_state(playback):
                            last_playback_state_save = now
                while True:
                    try:
                        book_result = book_load_results.get_nowait()
                    except queue.Empty:
                        break
                    if book_result.generation != book_load_generation:
                        continue
                    book_load_in_progress = False
                    cached_home_frame = None
                    home_frame_loaded_at = now
                    if book_result.books is not None:
                        menu.set_books(book_result.books)
                        prefetch_covers(display, book_result.books)
                        books_error_frame = (
                            None
                            if book_result.books
                            else TwoLineFrame("No books", "Check library")
                        )
                    elif book_result.error_frame is not None and not menu.books:
                        books_error_frame = book_result.error_frame
                while True:
                    try:
                        bluetooth_status = bluetooth_status_results.get_nowait()
                    except queue.Empty:
                        break
                    bluetooth_enabled = bluetooth_status.enabled
                    bluetooth_connected = bluetooth_status.connected
                    menu.set_bluetooth_enabled(bluetooth_enabled)
                    menu.set_bluetooth_connected(bluetooth_connected)
                    playback.set_bluetooth_output_enabled(bluetooth_connected)
                    if bluetooth_connected:
                        run_playback_action(playback.refresh_audio_output, "Bluetooth startup audio output refresh")
                    menu_changed = True
                while True:
                    try:
                        bluetooth_result = bluetooth_results.get_nowait()
                    except queue.Empty:
                        break
                    bluetooth_enabled = bluetooth_result.enabled if bluetooth_result.enabled is not None else bluetooth_enabled
                    if bluetooth_result.connected is not None:
                        bluetooth_connected = bluetooth_result.connected
                    elif bluetooth_result.enabled is False:
                        bluetooth_connected = False
                    menu.set_bluetooth_enabled(bluetooth_enabled)
                    menu.set_bluetooth_connected(bluetooth_connected)
                    playback.set_bluetooth_output_enabled(bluetooth_connected)
                    menu_changed = True
                    bluetooth_pairing_in_progress = False
                    if bluetooth_result.devices:
                        menu.set_bluetooth_devices(
                            [(device.address, device.name) for device in bluetooth_result.devices]
                        )
                        overlay = None
                    else:
                        if (
                            bluetooth_result.success
                            and bluetooth_result.device_name
                            and bluetooth_result.connected is not False
                        ):
                            bluetooth_connected = True
                            menu.set_bluetooth_connected(True)
                            menu.close_bluetooth_menu()
                        overlay = bluetooth_result_frame(bluetooth_result)
                    if bluetooth_result.success:
                        run_playback_action(playback.refresh_audio_output, "Bluetooth audio output refresh")
                playback_volume_state = (software_volume, software_muted)
                if playback_volume_state != last_playback_volume_state and not resume_playback:
                    if unmuted_for_play:
                        playback.set_volume_state(software_volume, software_muted)
                    else:
                        run_playback_action(
                            lambda percent=software_volume, muted=software_muted: playback.set_volume_state(
                                percent, muted
                            ),
                            "volume update",
                        )
                    last_playback_volume_state = playback_volume_state
                input_activity = input_activity_seen(
                    overlay,
                    menu_changed,
                    commands,
                    pause_playback or resume_playback,
                )
                if input_activity:
                    last_input_at = now
                    menu.note_input_activity()
                    if sleep_timer.wake():
                        menu.dismiss_sleep_confirmation()
                        menu_changed = True
                    display_brightness_percent = update_display_brightness(
                        display,
                        runtime_config.display_brightness_percent,
                        display_brightness_percent,
                    )
                menu.tick_section_letter(loop_elapsed)

                # Battery (PiSugar): show the level, warn once, shut down cleanly when empty.
                battery_event = battery_monitor.update(now)
                battery_state = battery_monitor.display_state
                try:
                    display.battery = battery_state
                except AttributeError:
                    pass
                STATUS_EXTRAS["battery_percent"] = battery_state[0] if battery_state else -1
                STATUS_EXTRAS["charging"] = bool(battery_state and battery_state[1])
                if battery_event == "warn":
                    overlay = BATTERY_LOW_FRAME
                    announcer.request("Battery low. Please charge.", volume_percent=max(software_volume, 30))
                elif battery_event == "shutdown" and not battery_shutdown_at:
                    pause_and_publish_playback(playback, menu, software_volume, software_muted)
                    save_playback_state(playback)
                    overlay = BATTERY_EMPTY_FRAME
                    announcer.request("Battery empty. Switching off.", volume_percent=max(software_volume, 30))
                    battery_shutdown_at = now + BATTERY_SHUTDOWN_DELAY_SECONDS
                if battery_shutdown_at and now >= battery_shutdown_at:
                    display.show(BATTERY_EMPTY_FRAME)
                    request_poweroff()
                    battery_shutdown_at = now + 60.0

                # Easter eggs: hold a knob for 5 seconds.
                while True:
                    try:
                        egg = easter_egg_events.get_nowait()
                    except queue.Empty:
                        break
                    menu.close_quick_menus()
                    menu_changed = True
                    last_input_at = now
                    started = egg_player.play(
                        egg,
                        volume=easter_eggs.egg_volume(
                            software_volume,
                            software_muted,
                            playback.headphone_volume_scale if headphones_on else 1.0,
                        ),
                        device=(
                            playback.audio_output_device
                            or ("headphones" if headphones_on else "")
                        ),
                    )
                    print(f"Easter egg: {egg}")
                    if started:                     # Franz makes the matching face (shown below)
                        egg_face = EASTER_EGG_FRAMES.get(egg)

                # Amplifier: off while muted and - if enabled - while nothing is playing.
                # That avoids the click when the audio stream starts or stops.
                if (
                    input_activity
                    or playback.is_playing
                    or playback_loading
                    or speech_active(spoken_navigation)
                    or speech_active(announcer)
                    or egg_player.active
                ):
                    last_sound_at = now
                if runtime_config.amp_idle_off and amp_shutdown is None and not amp_pin_failed:
                    try:
                        amp_shutdown = AmpShutdownPin(AMP_SHUTDOWN_GPIO)
                        print(f"MAX98357 amp shutdown enabled on GPIO{AMP_SHUTDOWN_GPIO}")
                    except Exception as error:
                        amp_pin_failed = True
                        print(f"MAX98357 amp shutdown could not start: {error}")
                amp_off = (effective_muted(software_volume, software_muted) and not egg_player.active) or headphones_on
                if runtime_config.amp_idle_off and now - last_sound_at >= AMP_IDLE_OFF_SECONDS:
                    amp_off = True
                try:
                    if amp_shutdown is not None:
                        amp_shutdown.set_shutdown(amp_off)
                except Exception as error:
                    amp_shutdown = None
                    print(f"MAX98357 amp shutdown control failed: {error}")

                if pause_playback and not resume_playback:
                    paused_for_mute = paused_for_mute or playback.is_playing
                    playback.is_playing = False
                    run_playback_action(lambda: playback.pause(sync=False), "mute pause")
                    menu.update_playback(playback.current_time, playback.is_playing)
                    publish_web_player_status(playback, software_volume, software_muted)
                    menu_changed = True
                elif resume_playback:
                    if paused_for_mute and not playback.is_playing:
                        run_playback_action(
                            lambda percent=software_volume, muted=software_muted: playback.resume(
                                sync=False,
                                percent=percent,
                                muted=muted,
                            ),
                            "mute resume",
                        )
                        last_playback_volume_state = playback_volume_state
                        menu.update_playback(playback.current_time, True)
                        publish_web_player_status(playback, software_volume, software_muted)
                        menu_changed = True
                    elif unmuted_for_play:
                        playback.set_volume_state(software_volume, software_muted)
                        last_playback_volume_state = playback_volume_state
                    paused_for_mute = False
                elif unmuted_for_play:
                    paused_for_mute = False
                if menu_changed:
                    overlay_frame = None
                    cached_home_frame = None
                    home_frame_loaded_at = now
                if egg_face is not None:
                    overlay_frame = egg_face
                    overlay_until = now + EASTER_EGG_FACE_SECONDS
                    egg_face = None
                for command in commands:
                    if command.type == CommandType.SET_SLEEP_TIMER:
                        manual_sleep_timer.set(command.sleep_choice, playback.session, playback.current_time)
                        menu.set_sleep_timer_state(manual_sleep_timer.choice, manual_sleep_timer.label)
                        print(f"Sleep timer: {command.sleep_choice}")
                        menu_changed = True
                        continue
                    if command.type == CommandType.SET_HEADPHONES:
                        PENDING_OUTPUT_REQUEST["value"] = "headphones" if command.headphones else "speaker"
                        menu_changed = True
                        continue
                    if command.type == CommandType.SWITCH_PROFILE:
                        if command.profile_name and command.profile_name != runtime_config.active_profile:
                            queue_web_player_command("switch_profile", text=command.profile_name)
                            overlay = PROFILE_SWITCH_FRAME
                        menu_changed = True
                        continue
                    if command.type == CommandType.CONFIRM_STILL_LISTENING:
                        sleep_timer.confirm()
                    command_overlay = handle_menu_command(command, menu, playback, playback_results, bluetooth_results)
                    if command.type in (
                        CommandType.PAUSE_PLAYBACK,
                        CommandType.TOGGLE_PLAYBACK,
                        CommandType.SEEK_CHAPTER,
                        CommandType.HOME,
                        CommandType.CONFIRM_STILL_LISTENING,
                    ):
                        publish_web_player_status(playback, software_volume, software_muted)
                    menu_changed = True
                    cached_home_frame = None
                    home_frame_loaded_at = now
                    if command.type == CommandType.PAIR_BLUETOOTH_DEVICE:
                        bluetooth_pairing_in_progress = True
                    if command_overlay is not None:
                        overlay = command_overlay
                    if command_overlay == BOOK_LOADING_FRAME:
                        playback_loading = True
                web_volume, web_muted, web_changed, web_refresh_library = handle_web_player_commands(
                    playback,
                    menu,
                    software_volume,
                    software_muted,
                )
                if web_changed:
                    software_volume = web_volume
                    software_muted = web_muted
                    last_playback_volume_state = (software_volume, software_muted)
                    menu_changed = True
                    cached_home_frame = None
                    home_frame_loaded_at = now
                    if playback.is_playing and (sleep_timer.prompt_active or sleep_timer.sleeping):
                        sleep_timer.confirm()
                        menu.dismiss_sleep_confirmation()
                        last_input_at = now
                        display_brightness_percent = update_display_brightness(
                            display,
                            runtime_config.display_brightness_percent,
                            display_brightness_percent,
                        )
                requested_output = PENDING_OUTPUT_REQUEST["value"]
                PENDING_OUTPUT_REQUEST["value"] = ""
                if requested_output in ("speaker", "headphones"):
                    wanted = requested_output == "headphones" and runtime_config.headphones_enabled
                    if wanted != headphones_on:
                        headphones_on = wanted
                        run_playback_action(
                            lambda on=wanted: playback.set_headphones_output(on, runtime_config.headphone_max_percent),
                            "audio output switch",
                        )
                        overlay = HEADPHONES_FRAME if wanted else SPEAKER_FRAME
                        announcer.request(
                            "Headphones" if wanted else "Speaker",
                            volume_percent=speech_volume(software_volume, playback),
                            muted=software_muted,
                        )
                        last_sound_at = now
                    menu.set_headphones(runtime_config.headphones_enabled, headphones_on)
                    STATUS_EXTRAS["output"] = "headphones" if headphones_on else "speaker"
                    publish_web_player_status(playback, software_volume, software_muted, force=True)
                    menu_changed = True
                if web_refresh_library:
                    book_load_generation += 1
                    book_refresh_started = False
                    book_load_in_progress = False
                    books_error_frame = None
                    last_home_load = 0.0
                    playback_loading = False
                if runtime_config.spoken_navigation_enabled:
                    speech_output_device = playback.audio_output_device
                    if (
                        bluetooth_connected
                        and not speech_output_device
                        and spoken_navigation.ready_to_start
                    ):
                        speech_output_device = preferred_bluetooth_alsa_device()
                    spoken_navigation.poll(speech_output_device)
                else:
                    spoken_navigation.cancel()
                announcer.poll(playback.audio_output_device)
                if overlay is not None:
                    overlay_frame = overlay
                    overlay_seconds = (
                        60.0
                        if overlay in (BOOK_LOADING_FRAME, BLUETOOTH_PAIRING_FRAME)
                        or is_bluetooth_pairing_overlay(overlay)
                        else DEFAULT_IP_OVERLAY_SECONDS
                        if isinstance(overlay, TwoLineFrame)
                        else DEFAULT_VOLUME_OVERLAY_SECONDS
                    )
                    overlay_until = now + overlay_seconds
                if playback_loading and overlay_frame is None:
                    overlay_frame = BOOK_LOADING_FRAME
                    overlay_until = now + 60.0

                session_id = ""
                if playback.session is not None:
                    session_id = playback.session.id or playback.session.library_item_id
                sleep_event = sleep_timer.update(
                    now=now,
                    elapsed_seconds=full_loop_elapsed,
                    enabled=runtime_config.sleep_timer_enabled,
                    minutes=runtime_config.sleep_timer_minutes,
                    session_id=session_id,
                    is_playing=playback.is_playing,
                )
                if sleep_event == "prompt":
                    pause_and_publish_playback(
                        playback,
                        menu,
                        software_volume,
                        software_muted,
                    )
                    menu.show_sleep_confirmation(sleep_timer.countdown_seconds(now))
                    overlay_frame = None
                    overlay_until = 0.0
                    last_input_at = now
                    menu_changed = True
                elif sleep_event == "sleep":
                    pause_and_publish_playback(
                        playback,
                        menu,
                        software_volume,
                        software_muted,
                    )
                    menu.dismiss_sleep_confirmation()
                    menu_changed = True
                elif sleep_event == "cancel":
                    menu.dismiss_sleep_confirmation()
                    if playback.session is not None and not playback.is_playing:
                        playback.resume(sync=False)
                        menu.update_playback(playback.current_time, playback.is_playing)
                    menu_changed = True
                if sleep_timer.prompt_active:
                    menu.update_sleep_confirmation(sleep_timer.countdown_seconds(now))
                requested_sleep = PENDING_SLEEP_REQUEST["value"]
                if requested_sleep is not None:
                    PENDING_SLEEP_REQUEST["value"] = None
                    manual_sleep_timer.set(requested_sleep, playback.session, playback.current_time)
                    print(f"Sleep timer from the setup page: {requested_sleep or 'off'}")
                    menu_changed = True
                if manual_sleep_timer.tick(
                    full_loop_elapsed, playback.session, playback.current_time, playback.is_playing
                ):
                    print("Sleep timer: time is up, pausing")
                    pause_and_publish_playback(playback, menu, software_volume, software_muted)
                    menu_changed = True
                if (manual_sleep_timer.choice, manual_sleep_timer.label) != (
                    menu.sleep_timer_choice, menu.sleep_timer_label
                ):
                    menu.set_sleep_timer_state(manual_sleep_timer.choice, manual_sleep_timer.label)
                    menu_changed = True
                STATUS_EXTRAS["sleep_timer"] = manual_sleep_timer.choice
                STATUS_EXTRAS["sleep_remaining"] = (
                    int(manual_sleep_timer.remaining_seconds) if manual_sleep_timer.choice in ("15", "30") else 0
                )

                status = wifi_poller.status or WifiStatus(connected=False, message="Checking Wi-Fi")
                saved_wifi = wifi_poller.saved_wifi
                if status.connected and status.ssid != SETUP_HOTSPOT_SSID:
                    egg_player.prefetch()           # fetch the easter egg sounds once, when online
                startup_waiting = now - service_started_at < startup_network_grace_seconds

                if overlay_frame is not None and now < overlay_until:
                    if bluetooth_pairing_in_progress and is_bluetooth_pairing_overlay(overlay_frame):
                        overlay_until = now + 60.0
                    visible_overlay = (
                        bluetooth_scanning_frame(now)
                        if overlay_frame == BLUETOOTH_PAIRING_FRAME
                        else bluetooth_pairing_frame(overlay_frame, now)
                        if bluetooth_pairing_in_progress and is_bluetooth_pairing_overlay(overlay_frame)
                        else overlay_frame
                    )
                    display_brightness_percent = update_display_brightness(
                        display,
                        runtime_config.display_brightness_percent,
                        display_brightness_percent,
                    )
                    screen_saver_visible = False
                    display.show(
                        frame_with_status_indicators(
                            visible_overlay,
                            software_muted or software_volume <= 0,
                            bluetooth_connected,
                        )
                    )
                    wait_for_input_or_timeout(shutdown, events, refresh_seconds, now)
                    continue
                overlay_frame = None

                online = status.connected and status.ssid != SETUP_HOTSPOT_SSID
                # Without Wi-Fi (e.g. in the car) keep the library usable: stored books play offline.
                offline_library = (
                    not online and not startup_waiting and bool(menu.books) and runtime_config.is_ready
                )
                if online or offline_library:
                    if playback.session is not None and not playback_loading:
                        playback_error_frame = poll_playback_safely(playback)
                        if playback_error_frame is not None:
                            overlay_frame = playback_error_frame
                            overlay_until = now + DEFAULT_IP_OVERLAY_SECONDS
                            menu_changed = True
                            cached_home_frame = None
                            home_frame_loaded_at = now
                            display_brightness_percent = update_display_brightness(
                                display,
                                runtime_config.display_brightness_percent,
                                display_brightness_percent,
                            )
                            screen_saver_visible = False
                            display.show(
                                frame_with_status_indicators(
                                    overlay_frame,
                                    software_muted or software_volume <= 0,
                                    bluetooth_connected,
                                )
                            )
                            wait_for_input_or_timeout(shutdown, events, refresh_seconds, now)
                            continue
                        menu.update_playback(playback.current_time, playback.is_playing)
                        if now - last_playback_state_save >= DEFAULT_PLAYBACK_STATE_SAVE_SECONDS:
                            if save_playback_state(playback):
                                last_playback_state_save = now
                        menu.update_title_scroll(
                            loop_elapsed,
                            delay_seconds=DEFAULT_TITLE_SCROLL_DELAY_SECONDS,
                            pixels_per_second=DEFAULT_TITLE_SCROLL_PX_PER_SECOND,
                        )
                        if menu.tick_chapter_confirm_timeout(loop_elapsed):
                            cached_home_frame = None
                            home_frame_loaded_at = now
                        if menu.tick_home_return_timeout(loop_elapsed):
                            cached_home_frame = None
                            home_frame_loaded_at = now
                    library_refresh_seconds = (
                        LIBRARY_REFRESH_WHILE_PLAYING_SECONDS if playback.is_playing else home_refresh_seconds
                    )
                    if (
                        not book_load_in_progress
                        and (
                            not book_refresh_started
                            or (
                                now - last_home_load >= library_refresh_seconds
                                and now - last_input_at >= LIBRARY_REFRESH_INPUT_QUIET_SECONDS
                            )
                        )
                    ):
                        last_home_load = now
                        book_refresh_started = True
                        config = load_config()
                        if not config.is_ready:
                            books_error_frame = setup_address_frame()
                        else:
                            book_load_in_progress = True
                            menu.set_library_sort_mode(config.library_sort_mode)
                            start_book_load_worker(
                                config,
                                book_load_results,
                                generation=book_load_generation,
                                cache_writer=save_cached_books,
                            )

                    next_home_frame = books_error_frame if books_error_frame and not menu.books else menu.render()
                    cached_home_frame, home_frame_loaded_at = refresh_home_cache(
                        cached_home_frame,
                        next_home_frame,
                        home_frame_loaded_at,
                        now,
                    )
                    home_frame = scrolled_home_frame(cached_home_frame, now - home_frame_loaded_at)
                    frame = (
                        home_frame
                        if offline_library
                        else frame_for_boot_state(status, home_frame, startup_waiting=startup_waiting, saved_wifi=saved_wifi)
                    )
                else:
                    books_error_frame = None
                    book_refresh_started = False
                    cached_home_frame = None
                    frame = frame_for_boot_state(status, startup_waiting=startup_waiting, saved_wifi=saved_wifi)
                if not boot_chime_played and not isinstance(frame, SplashFrame):
                    boot_chime_played = True
                    play_boot_chime()
                normal_screen_saver_active = screen_saver_is_active(
                    now,
                    last_input_at,
                    screen_saver_idle_seconds,
                ) and not sleep_timer.prompt_active
                screen_saver_active = sleep_timer.sleeping or normal_screen_saver_active
                if screen_saver_active:
                    screen_saver_mode = runtime_config.screen_saver_mode
                    screen_saver_started_at = (
                        sleep_timer.sleep_started_at
                        if sleep_timer.sleeping
                        else last_input_at
                    )
                    frame = screen_saver_frame(
                        now,
                        screen_saver_started_at,
                        screen_saver_frames_per_second,
                        mode=screen_saver_mode,
                        words=screen_saver_words_for_mode(
                            screen_saver_mode, menu.books, screen_saver_word(runtime_config)
                        ),
                        brightness_percent=runtime_config.screen_saver_dim_percent,
                    )
                display_brightness_percent = update_display_brightness(
                    display,
                    runtime_config.display_brightness_percent,
                    display_brightness_percent,
                )
                screen_saver_visible = screen_saver_active
                publish_web_player_status(playback, software_volume, software_muted)
                display.show(
                    frame_with_status_indicators(
                        frame,
                        software_muted or software_volume <= 0,
                        bluetooth_connected,
                    )
                )
                animating = getattr(menu, "animating", False) and not screen_saver_visible
                wait_for_input_or_timeout(
                    shutdown, events, ANIMATION_REFRESH_SECONDS if animating else refresh_seconds, now
                )
            except Exception:
                print("OLED service loop error:")
                traceback.print_exc()
                try:
                    screen_saver_visible = False
                    display.show(TwoLineFrame("OLED error", "See log"))
                except Exception:
                    print("OLED error frame could not be displayed:")
                traceback.print_exc()
                sleep_until_shutdown(shutdown, 5.0)
    finally:
        spoken_navigation.close()
        if amp_shutdown is not None:
            amp_shutdown.close()
        playback.stop()
        display.close()


def handle_input_events(
    events: queue.SimpleQueue[InputEvent],
    mixer_controls: tuple[str, ...] = DEFAULT_MIXER_CONTROLS,
) -> tuple[DisplayFrame | None, int, bool]:
    return handle_input_events_with_fallback(events, mixer_controls=mixer_controls)


def handle_oled_input_events(
    events: queue.SimpleQueue[InputEvent],
    menu: ApplianceMenu,
    mixer_controls: tuple[str, ...] = DEFAULT_MIXER_CONTROLS,
    fallback_percent: int = 50,
    fallback_muted: bool = False,
    software_volume_only: bool = False,
    bluetooth_enabled: bool = True,
    bluetooth_connected: bool = False,
    control_click_feedback: Callable[[], None] | None = None,
    spoken_navigation_feedback: Callable[[SpokenSelection], None] | None = None,
    spoken_navigation_cancel: Callable[[], None] | None = None,
    bluetooth_available: bool = True,
) -> tuple[DisplayFrame | None, int, bool, bool, list[MenuCommand], bool, bool]:
    frame: DisplayFrame | None = None
    menu_changed = False
    commands = []
    pause_playback = False
    resume_playback = False
    spoken_navigation_enabled = spoken_navigation_feedback is not None
    while True:
        try:
            event = events.get_nowait()
        except queue.Empty:
            return frame, fallback_percent, fallback_muted, menu_changed, commands, pause_playback, resume_playback

        if event.name == "nav":
            if event.steps and control_click_feedback is not None:
                control_click_feedback()
            previous_selection = menu.spoken_selection()
            menu.rotate_nav(event.steps)
            speak_changed_selection(menu, previous_selection, spoken_navigation_feedback)
            menu_changed = True
            continue

        if event.name == "nav_click":
            if control_click_feedback is not None:
                control_click_feedback()
            print("Navigation click received")
            if spoken_navigation_cancel is not None:
                spoken_navigation_cancel()
            previous_selection = menu.spoken_selection()
            commands.extend(menu.click_nav())
            speak_changed_selection(menu, previous_selection, spoken_navigation_feedback)
            menu_changed = True
            continue

        if event.name == "nav_hold":
            print("Navigation hold received")
            if not bluetooth_available:
                if getattr(menu, "quick_menu_available", False) is True:
                    if spoken_navigation_cancel is not None:
                        spoken_navigation_cancel()
                    previous_selection = menu.spoken_selection()
                    menu.open_profile_menu()
                    speak_changed_selection(menu, previous_selection, spoken_navigation_feedback)
                    menu_changed = True
                continue
            if spoken_navigation_cancel is not None:
                spoken_navigation_cancel()
            previous_selection = menu.spoken_selection()
            commands.extend(
                menu.hold_nav(
                    bluetooth_enabled=bluetooth_enabled,
                    bluetooth_connected=bluetooth_connected,
                )
            )
            speak_changed_selection(menu, previous_selection, spoken_navigation_feedback)
            menu_changed = True
            continue

        was_effectively_muted = effective_muted(fallback_percent, fallback_muted)
        previous_percent = fallback_percent
        if software_volume_only and event.name in {"volume", "volume_click"}:
            mute_blocked = (
                event.name == "volume_click"
                and spoken_navigation_enabled
                and not was_effectively_muted
            )
            if mute_blocked:
                state = VolumeState(
                    percent=max(fallback_percent, SPOKEN_NAVIGATION_MIN_VOLUME_PERCENT),
                    muted=False,
                )
            else:
                state = software_volume_state_for_event(event, fallback_percent, fallback_muted)
            if spoken_navigation_enabled and state.percent < SPOKEN_NAVIGATION_MIN_VOLUME_PERCENT:
                state = VolumeState(percent=SPOKEN_NAVIGATION_MIN_VOLUME_PERCENT, muted=False)
            fallback_percent = state.percent
            fallback_muted = state.muted
            frame = volume_frame_for_state(state)
            pause_playback = pause_playback or (not was_effectively_muted and frame.is_muted)
            resume_playback = resume_playback or (was_effectively_muted and not frame.is_muted)
            if not mute_blocked:
                speak_volume_state(
                    frame,
                    event.name,
                    was_effectively_muted,
                    previous_percent,
                    spoken_navigation_feedback,
                )
            continue

        mute_blocked = False
        try:
            if event.name == "volume":
                if (
                    spoken_navigation_enabled
                    and fallback_percent <= SPOKEN_NAVIGATION_MIN_VOLUME_PERCENT
                    and event.steps < 0
                ):
                    state = VolumeState(percent=SPOKEN_NAVIGATION_MIN_VOLUME_PERCENT, muted=False)
                else:
                    state = change_volume(event.steps, controls=mixer_controls)
                    if spoken_navigation_enabled and state.percent < SPOKEN_NAVIGATION_MIN_VOLUME_PERCENT:
                        correction_steps = max(
                            1,
                            math.ceil((SPOKEN_NAVIGATION_MIN_VOLUME_PERCENT - state.percent) / VOLUME_STEP_PERCENT),
                        )
                        state = change_volume(correction_steps, controls=mixer_controls)
                fallback_percent = state.percent
                fallback_muted = state.muted
                frame = volume_frame_for_state(state)
                pause_playback = pause_playback or (not was_effectively_muted and frame.is_muted)
                resume_playback = resume_playback or (was_effectively_muted and not frame.is_muted)
            elif event.name == "volume_click":
                if spoken_navigation_enabled and not was_effectively_muted:
                    state = VolumeState(
                        percent=max(fallback_percent, SPOKEN_NAVIGATION_MIN_VOLUME_PERCENT),
                        muted=False,
                    )
                    mute_blocked = True
                else:
                    state = toggle_mute(controls=mixer_controls)
                    if was_effectively_muted and effective_muted(state.percent, state.muted):
                        state = restored_audible_volume_state(mixer_controls)
                fallback_percent = state.percent
                fallback_muted = state.muted
                frame = volume_frame_for_state(state)
                pause_playback = pause_playback or (not was_effectively_muted and frame.is_muted)
                resume_playback = resume_playback or (was_effectively_muted and not frame.is_muted)
            elif event.name == "show_ip":
                frame = setup_address_frame()

        except AudioError as error:
            print(f"Volume control failed: {error}")
            if event.name == "volume":
                fallback_percent = min(max(fallback_percent + event.steps * 5, 0), 100)
                if spoken_navigation_enabled:
                    fallback_percent = max(fallback_percent, SPOKEN_NAVIGATION_MIN_VOLUME_PERCENT)
                fallback_muted = False
                frame = VolumeFrame(fallback_percent, muted=fallback_percent <= 0)
                pause_playback = pause_playback or (not was_effectively_muted and frame.is_muted)
                resume_playback = resume_playback or (was_effectively_muted and not frame.is_muted)
            elif event.name == "volume_click":
                if spoken_navigation_enabled and not was_effectively_muted:
                    fallback_muted = False
                    fallback_percent = max(fallback_percent, SPOKEN_NAVIGATION_MIN_VOLUME_PERCENT)
                    mute_blocked = True
                elif was_effectively_muted and fallback_percent <= 0:
                    fallback_percent = DEFAULT_UNMUTE_VOLUME_PERCENT
                    fallback_muted = False
                else:
                    fallback_muted = not fallback_muted
                frame = VolumeFrame(fallback_percent, muted=fallback_muted or fallback_percent <= 0)
                pause_playback = pause_playback or (not was_effectively_muted and frame.is_muted)
                resume_playback = resume_playback or (was_effectively_muted and not frame.is_muted)
            elif event.name == "show_ip":
                frame = setup_address_frame()

        if (
            not mute_blocked
            and event.name in {"volume", "volume_click"}
            and isinstance(frame, VolumeFrame)
        ):
            speak_volume_state(
                frame,
                event.name,
                was_effectively_muted,
                previous_percent,
                spoken_navigation_feedback,
            )


def speak_volume_state(
    frame: VolumeFrame,
    event_name: str,
    was_effectively_muted: bool,
    previous_percent: int,
    feedback: Callable[[SpokenSelection], None] | None,
) -> None:
    if feedback is None:
        return
    if frame.is_muted:
        feedback(SpokenSelection("Muted"))
        return
    if was_effectively_muted:
        feedback(SpokenSelection(f"Volume {frame.percent} percent"))
        return
    if (
        event_name == "volume_click"
        or (
            frame.percent != previous_percent
            and frame.percent % SPOKEN_VOLUME_INTERVAL_PERCENT == 0
        )
    ):
        feedback(SpokenSelection(f"Volume {frame.percent} percent"))


def speak_changed_selection(
    menu: ApplianceMenu,
    previous_selection: SpokenSelection | None,
    feedback: Callable[[SpokenSelection], None] | None,
) -> None:
    if feedback is None:
        return
    selection = menu.spoken_selection()
    if selection is not None and selection != previous_selection:
        feedback(selection)


def handle_menu_command(
    command: MenuCommand,
    menu: ApplianceMenu,
    playback: GStreamerPlayback,
    playback_results: queue.SimpleQueue[PlaybackCommandResult] | None = None,
    bluetooth_results: queue.SimpleQueue[BluetoothActionResult] | None = None,
) -> DisplayFrame | None:
    if command.type == CommandType.PLAY_BOOK:
        if should_return_to_active_session(command, playback):
            menu.set_session(playback.session, is_playing=playback.is_playing)
            menu.update_playback(playback.current_time, playback.is_playing)
            return None

        if playback_results is not None:
            start_play_book_worker(command, playback, playback_results)
            return BOOK_LOADING_FRAME

        try:
            result = play_book_command_result(command, playback)
            if result.error_frame is not None:
                return result.error_frame
            session = result.session
            if session is None:
                return TwoLineFrame("Could not play", "Check setup")
            menu.set_session(session, is_playing=True)
            return None
        except (AudiobookshelfError, PlaybackError) as error:
            print(f"Playback failed: {error}")
            return TwoLineFrame("Could not play", "Check setup")

    if command.type == CommandType.PAUSE_PLAYBACK:
        if playback.is_playing:
            playback.pause(sync=True)
            menu.update_playback(playback.current_time, playback.is_playing)
        return None

    if command.type == CommandType.TOGGLE_PLAYBACK:
        playback.toggle()
        menu.update_playback(playback.current_time, playback.is_playing)
        return None

    if command.type == CommandType.SEEK_CHAPTER:
        playback.seek_global(command.seek_time)
        if not playback.is_playing:
            playback.resume(sync=False)
        menu.update_playback(playback.current_time, playback.is_playing)
        return None

    if command.type == CommandType.CONFIRM_STILL_LISTENING:
        if playback.session is not None and not playback.is_playing:
            playback.resume(sync=False)
        menu.update_playback(playback.current_time, playback.is_playing)
        return None

    if command.type == CommandType.HOME:
        return None

    if command.type == CommandType.CLEAR_LAST_PLAYBACK:
        clear_last_playback()
        return None

    if command.type == CommandType.SET_BLUETOOTH_ENABLED:
        menu.set_bluetooth_enabled(command.bluetooth_enabled)
        if bluetooth_results is not None:
            start_bluetooth_power_worker(command.bluetooth_enabled, bluetooth_results)
            return BLUETOOTH_POWER_FRAME
        result = set_bluetooth_power(command.bluetooth_enabled)
        menu.set_bluetooth_enabled(result.enabled if result.enabled is not None else command.bluetooth_enabled)
        if result.success:
            playback.refresh_audio_output()
        return bluetooth_result_frame(result)

    if command.type == CommandType.START_BLUETOOTH_SCAN:
        if bluetooth_results is not None:
            start_bluetooth_scan_worker(bluetooth_results)
            return BLUETOOTH_PAIRING_FRAME
        result = scan_bluetooth_devices()
        menu.set_bluetooth_enabled(result.enabled if result.enabled is not None else True)
        if result.devices:
            menu.set_bluetooth_devices([(device.address, device.name) for device in result.devices])
            return None
        return bluetooth_result_frame(result)

    if command.type == CommandType.PAIR_BLUETOOTH_DEVICE:
        device = BluetoothDevice(command.bluetooth_device_address, command.bluetooth_device_name)
        if bluetooth_results is not None:
            start_bluetooth_pairing_worker(device, bluetooth_results)
            return TwoLineFrame("Pairing", command.bluetooth_device_name)
        result = pair_bluetooth_device(device)
        menu.set_bluetooth_enabled(result.enabled if result.enabled is not None else True)
        if result.success:
            playback.refresh_audio_output()
        return bluetooth_result_frame(result)

    if command.type == CommandType.UNPAIR_BLUETOOTH_DEVICE:
        if bluetooth_results is not None:
            start_bluetooth_unpair_worker(bluetooth_results)
            return TwoLineFrame("Unpairing", "Bluetooth device")
        result = unpair_connected_bluetooth_audio_device()
        if result.connected is not None:
            menu.set_bluetooth_connected(result.connected)
        if result.success:
            playback.refresh_audio_output()
        return bluetooth_result_frame(result)

    return None


def start_play_book_worker(
    command: MenuCommand,
    playback: GStreamerPlayback,
    playback_results: queue.SimpleQueue[PlaybackCommandResult],
) -> None:
    def run() -> None:
        playback_results.put(play_book_command_result(command, playback))

    threading.Thread(target=run, daemon=True).start()


def start_bluetooth_power_worker(
    enabled: bool,
    bluetooth_results: queue.SimpleQueue[BluetoothActionResult],
) -> None:
    def run() -> None:
        try:
            bluetooth_results.put(set_bluetooth_power(enabled))
        except Exception:
            print("Bluetooth power worker failed:")
            traceback.print_exc()
            bluetooth_results.put(BluetoothActionResult(False, "Bluetooth error", enabled=None))

    threading.Thread(target=run, daemon=True).start()


def start_bluetooth_pairing_worker(
    device: BluetoothDevice,
    bluetooth_results: queue.SimpleQueue[BluetoothActionResult],
) -> None:
    def run() -> None:
        try:
            bluetooth_results.put(pair_bluetooth_device(device))
        except Exception:
            print("Bluetooth pairing worker failed:")
            traceback.print_exc()
            bluetooth_results.put(BluetoothActionResult(False, "Pairing error", enabled=True))

    threading.Thread(target=run, daemon=True).start()


def start_bluetooth_unpair_worker(
    bluetooth_results: queue.SimpleQueue[BluetoothActionResult],
) -> None:
    def run() -> None:
        try:
            bluetooth_results.put(unpair_connected_bluetooth_audio_device())
        except Exception:
            print("Bluetooth unpair worker failed:")
            traceback.print_exc()
            bluetooth_results.put(BluetoothActionResult(False, "Unpairing error", enabled=True, connected=True))

    threading.Thread(target=run, daemon=True).start()


def start_bluetooth_scan_worker(
    bluetooth_results: queue.SimpleQueue[BluetoothActionResult],
) -> None:
    def run() -> None:
        try:
            bluetooth_results.put(scan_bluetooth_devices())
        except Exception:
            print("Bluetooth scan worker failed:")
            traceback.print_exc()
            bluetooth_results.put(BluetoothActionResult(False, "Scan error", enabled=True))

    threading.Thread(target=run, daemon=True).start()


def play_book_command_result(command: MenuCommand, playback: GStreamerPlayback) -> PlaybackCommandResult:
    try:
        config = load_config()
        podcast = podcast_by_book_id(command.book_id, config.podcasts)
        if podcast is not None:
            session = latest_podcast_session(
                podcast,
                resume_time=command.resume_time,
                start_over=command.start_over,
            )
            client = PodcastProgressClient()
            playback.start(session, client)
            return PlaybackCommandResult(session=session, client=client)

        if not config.is_ready:
            return PlaybackCommandResult(error_frame=setup_address_frame())
        client = client_from_config(config, AudiobookshelfClient)
        cache = getattr(playback, "audio_cache", None)
        cache = cache if isinstance(cache, AudioCache) else None
        if cache is not None:
            cache.user = config.username
            cache.stream_busy = lambda: bool(playback.is_playing and not playback.playing_local_file)
        try:
            session = client.start_playback(
                command.book_id,
                start_over=command.start_over,
                resume_time=command.resume_time,
            )
        except AudiobookshelfError as error:
            offline = cache.offline_session(command.book_id, start_over=command.start_over) if cache else None
            if offline is None:
                raise
            print(f"Audiobookshelf not reachable ({error}); playing the local copy")
            offline_client = OfflineProgressClient(cache)
            playback.start(offline, offline_client)
            return PlaybackCommandResult(session=offline, client=offline_client)
        if cache is not None and not command.start_over:
            local = cache.local_progress(command.book_id)
            if local and local.get("pending"):   # listened offline since the last sync
                session.current_time = float(local.get("current_time") or session.current_time)
        playback.start(session, client)
        if cache is not None:
            cache.start_download(session, client)
        return PlaybackCommandResult(session=session, client=client)
    except (AudiobookshelfError, PlaybackError, PodcastError) as error:
        print(f"Playback failed: {error}")
        return PlaybackCommandResult(error_frame=TwoLineFrame("Could not play", "Check setup"))


def should_return_to_active_session(command: MenuCommand, playback: GStreamerPlayback) -> bool:
    return (
        not command.start_over
        and playback.session is not None
        and playback.is_playing
        and playback.session.library_item_id == command.book_id
    )


def handle_input_events_with_fallback(
    events: queue.SimpleQueue[InputEvent],
    mixer_controls: tuple[str, ...] = DEFAULT_MIXER_CONTROLS,
    fallback_percent: int = 50,
    fallback_muted: bool = False,
) -> tuple[DisplayFrame | None, int, bool]:
    frame: DisplayFrame | None = None
    while True:
        try:
            event = events.get_nowait()
        except queue.Empty:
            return frame, fallback_percent, fallback_muted

        try:
            if event.name == "volume":
                state = change_volume(event.steps, controls=mixer_controls)
                fallback_percent = state.percent
                fallback_muted = state.muted
                frame = volume_frame_for_state(state)
            elif event.name == "volume_click":
                was_effectively_muted = effective_muted(fallback_percent, fallback_muted)
                state = toggle_mute(controls=mixer_controls)
                if was_effectively_muted and effective_muted(state.percent, state.muted):
                    state = restored_audible_volume_state(mixer_controls)
                fallback_percent = state.percent
                fallback_muted = state.muted
                frame = volume_frame_for_state(state)
            elif event.name == "show_ip":
                frame = setup_address_frame()
        except AudioError as error:
            print(f"Volume control failed: {error}")
            if event.name == "volume":
                fallback_percent = min(max(fallback_percent + event.steps * 5, 0), 100)
                fallback_muted = False
                frame = VolumeFrame(fallback_percent, muted=fallback_percent <= 0)
            elif event.name == "volume_click":
                if effective_muted(fallback_percent, fallback_muted) and fallback_percent <= 0:
                    fallback_percent = DEFAULT_UNMUTE_VOLUME_PERCENT
                    fallback_muted = False
                else:
                    fallback_muted = not fallback_muted
                frame = VolumeFrame(fallback_percent, muted=fallback_muted or fallback_percent <= 0)
            elif event.name == "show_ip":
                frame = setup_address_frame()


def health_snapshot(playback: Any = None) -> str:
    """One log line with the numbers that explain stutter and freezes on a small Pi."""
    parts = []
    try:
        parts.append("load " + " ".join(f"{v:.2f}" for v in os.getloadavg()))
    except OSError:
        pass
    try:
        meminfo = {}
        for line in Path("/proc/meminfo").read_text().splitlines():
            key, _, value = line.partition(":")
            meminfo[key] = int(value.split()[0]) // 1024
        parts.append(f"mem free {meminfo.get('MemAvailable', 0)} MB, dirty {meminfo.get('Dirty', 0)} MB,"
                     f" swap used {meminfo.get('SwapTotal', 0) - meminfo.get('SwapFree', 0)} MB")
    except (OSError, ValueError):
        pass
    try:
        temp = int(Path("/sys/class/thermal/thermal_zone0/temp").read_text()) / 1000
        parts.append(f"cpu {temp:.0f} C")
    except (OSError, ValueError):
        pass
    try:
        throttled = subprocess.run(["vcgencmd", "get_throttled"], capture_output=True, text=True, timeout=2)
        value = throttled.stdout.strip().partition("=")[2]
        if value:
            parts.append(f"throttled {value}" + (" (UNDER-VOLTAGE)" if int(value, 16) & 0x50005 else ""))
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    cache = getattr(playback, "audio_cache", None)
    if isinstance(cache, AudioCache):
        parts.append(f"cache {cache.status}")
    if playback is not None and getattr(playback, "session", None) is not None:
        source = "local" if getattr(playback, "playing_local_file", False) else "stream"
        parts.append(f"playing {source}" if getattr(playback, "is_playing", False) else "paused")
    return "; ".join(parts)


def log_health(playback: Any = None) -> None:
    try:
        print("Health: " + health_snapshot(playback))
    except Exception as error:
        print(f"Health: snapshot failed: {error}")


def sleep_until_shutdown(shutdown: Shutdown, seconds: float) -> None:
    deadline = time.monotonic() + seconds
    while not shutdown.requested and time.monotonic() < deadline:
        time.sleep(min(0.1, max(0.0, deadline - time.monotonic())))


def signal_boot_splash_handoff(
    path: str = DEFAULT_BOOT_SPLASH_HANDOFF_PATH,
    settle_seconds: float = DEFAULT_BOOT_SPLASH_HANDOFF_SETTLE_SECONDS,
) -> None:
    try:
        Path(path).write_text("starting\n", encoding="utf-8")
    except OSError as error:
        print(f"Boot splash handoff marker could not be written: {error}")
        return
    if settle_seconds > 0:
        time.sleep(settle_seconds)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the Chapter Player for Audiobookshelf OLED status service.")
    parser.add_argument("--spi-bus", type=int, default=0)
    parser.add_argument("--spi-device", type=int, default=0)
    parser.add_argument("--dc-pin", type=int, default=24)
    parser.add_argument("--reset-pin", type=int, default=25)
    parser.add_argument("--cs-pin", type=int, default=None)
    parser.add_argument("--speed", type=int, default=4_000_000)
    parser.add_argument("--refresh-seconds", type=float, default=DEFAULT_REFRESH_SECONDS)
    parser.add_argument("--status-refresh-seconds", type=float, default=DEFAULT_STATUS_REFRESH_SECONDS)
    parser.add_argument("--splash-seconds", type=float, default=DEFAULT_SPLASH_SECONDS)
    parser.add_argument(
        "--startup-network-grace-seconds",
        type=float,
        default=DEFAULT_STARTUP_NETWORK_GRACE_SECONDS,
    )
    parser.add_argument("--home-refresh-seconds", type=float, default=DEFAULT_HOME_REFRESH_SECONDS)
    parser.add_argument("--no-nav-input", action="store_true")
    parser.add_argument("--nav-clk-pin", type=int, default=5)
    parser.add_argument("--nav-dt-pin", type=int, default=6)
    parser.add_argument("--nav-sw-pin", type=int, default=13)
    nav_direction = parser.add_mutually_exclusive_group()
    nav_direction.add_argument("--nav-normal-direction", dest="nav_reversed", action="store_false")
    nav_direction.add_argument("--nav-reversed", dest="nav_reversed", action="store_true")
    parser.set_defaults(nav_reversed=True)
    parser.add_argument("--no-volume-input", action="store_true")
    parser.add_argument("--volume-clk-pin", type=int, default=12)
    parser.add_argument("--volume-dt-pin", type=int, default=16)
    parser.add_argument("--volume-sw-pin", type=int, default=26)
    parser.add_argument("--volume-normal-direction", action="store_true")
    parser.add_argument("--mixer-control", action="append", default=None)
    parser.add_argument("--system-volume-control", action="store_true")
    parser.add_argument("--amp-shutdown-pin", type=int, default=None)
    parser.add_argument("--screen-saver-idle-seconds", type=float, default=DEFAULT_SCREEN_SAVER_IDLE_SECONDS)
    parser.add_argument("--screen-saver-fps", type=float, default=DEFAULT_SCREEN_SAVER_FRAMES_PER_SECOND)
    parser.add_argument("--no-screen-saver", action="store_true")
    parser.add_argument("--boot-splash-handoff-path", default=DEFAULT_BOOT_SPLASH_HANDOFF_PATH)
    parser.add_argument("--boot-splash-handoff-settle-seconds", type=float, default=DEFAULT_BOOT_SPLASH_HANDOFF_SETTLE_SECONDS)
    args = parser.parse_args()

    if args.boot_splash_handoff_path:
        signal_boot_splash_handoff(
            args.boot_splash_handoff_path,
            settle_seconds=args.boot_splash_handoff_settle_seconds,
        )

    display = create_display(
        load_config().display_type,
        spi_bus=args.spi_bus,
        spi_device=args.spi_device,
        dc_pin=args.dc_pin,
        reset_pin=args.reset_pin,
        cs_pin=args.cs_pin,
        max_speed_hz=args.speed,
    )
    run_oled_service(
        display,
        refresh_seconds=args.refresh_seconds,
        status_refresh_seconds=args.status_refresh_seconds,
        splash_seconds=args.splash_seconds,
        startup_network_grace_seconds=args.startup_network_grace_seconds,
        home_refresh_seconds=args.home_refresh_seconds,
        nav_input_enabled=not args.no_nav_input,
        nav_pins=Ky040Pins(
            clk=args.nav_clk_pin,
            dt=args.nav_dt_pin,
            sw=args.nav_sw_pin,
            reversed=args.nav_reversed,
        ),
        volume_input_enabled=not args.no_volume_input,
        volume_pins=Ky040Pins(
            clk=args.volume_clk_pin,
            dt=args.volume_dt_pin,
            sw=args.volume_sw_pin,
            reversed=not args.volume_normal_direction,
        ),
        mixer_controls=tuple(args.mixer_control or DEFAULT_MIXER_CONTROLS),
        screen_saver_idle_seconds=0.0 if args.no_screen_saver else args.screen_saver_idle_seconds,
        screen_saver_frames_per_second=args.screen_saver_fps,
        amp_shutdown_pin=args.amp_shutdown_pin,
        software_volume_only=not args.system_volume_control,
    )


if __name__ == "__main__":
    main()
