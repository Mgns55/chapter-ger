from __future__ import annotations

import argparse
import hmac
import html
import shutil
import json
import re
import secrets
import socket
import urllib.request
import subprocess
import threading
import time
from dataclasses import replace
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, urlparse

from . import i18n
from . import web_ui
from . import __version__
from .audio_cache import AudioCache, cache_dir as audio_cache_dir
from .listening_log import summarize as summarize_listening
from .api import AudiobookshelfClient, AudiobookshelfError, client_from_config
from .bluetooth_audio import connected_bluetooth_audio_device
from .config import (
    LIBRARY_SORT_ADDED,
    LIBRARY_SORT_AUTHOR,
    LIBRARY_SORT_TITLE,
    MAX_SLEEP_TIMER_MINUTES,
    MIN_SLEEP_TIMER_MINUTES,
    PLAYBACK_SPEEDS,
    SCREEN_SAVER_BOOKS,
    SCREEN_SAVER_CHAPTER,
    SCREEN_SAVER_CLOCK,
    SCREEN_SAVER_DIM_LEVELS,
    AppConfig,
    PodcastConfig,
    load_config,
    profile_by_name,
    remove_profile,
    save_config,
    save_profile_from_login,
    HEADPHONE_MAX_PERCENTS,
    valid_display_type,
    valid_headphone_max_percent,
    valid_library_sort_mode,
    valid_display_brightness_percent,
    DISPLAY_BRIGHTNESS_LEVELS,
    valid_port,
    with_current_login_in_profile,
    valid_playback_speed,
    valid_screen_saver_dim_percent,
    valid_screen_saver_mode,
    valid_screen_saver_word,
    default_screen_saver_word,
    valid_sleep_timer_minutes,
)
from .library_cache import clear_cached_books
from .player_state import clear_last_playback
from .player_control import WebPlayerStatus, load_web_player_status, queue_web_player_command
from .podcast import PodcastError, resolve_podcast_config
from .software_update import (
    UPDATE_SERVICE_NAME,
    SoftwareUpdateState,
    save_update_state,
    update_status_payload,
    wait_for_update_display_ready,
)
from .wifi import (
    SETUP_HOTSPOT_SSID,
    SETUP_HOTSPOT_URL,
    WifiError,
    WifiStatus,
    connect_wifi,
    ensure_wifi_or_hotspot,
    forget_all_wifi_connections_and_start_hotspot,
    retry_home_wifi_from_hotspot,
    forget_current_wifi_and_start_hotspot,
    wifi_status,
)


DEFAULT_HOST = "0.0.0.0"
DEFAULT_PORT = 47831
WIFI_STARTUP_WAIT_SECONDS = 90.0
WIFI_CHANGE_DELAY_SECONDS = 5.0
SYSTEM_ACTION_DELAY_SECONDS = 3.0
PLAYER_EVENT_POLL_SECONDS = 0.25
PLAYER_EVENT_TIME_SECONDS = 1.0
PLAYER_EVENT_HEARTBEAT_SECONDS = 10.0
MAX_POST_BODY_BYTES = 64 * 1024
CSRF_FIELD_NAME = "csrf_token"
ASSET_DIR = Path(__file__).resolve().parent / "assets"
LOGO_PATH = ASSET_DIR / "chapter-logo.png"
APP_ICONS = {
    "/assets/icon-192.png": "icon-192.png",
    "/assets/icon-512.png": "icon-512.png",
    "/assets/icon-maskable-512.png": "icon-maskable-512.png",
    "/assets/apple-touch-icon.png": "apple-touch-icon.png",
    "/apple-touch-icon.png": "apple-touch-icon.png",
    "/assets/favicon-64.png": "favicon-64.png",
    "/favicon.ico": "favicon-64.png",
}
FRANZ_PICTURE = re.compile(r"^/assets/franz/([a-z0-9]+(?:-[a-z0-9]+)?)\.(png|webp)$")
# start screens of the installed web app on iPhones: (file size, css width, css height, pixel ratio)
IPHONE_SPLASHES = (
    ("1170x2532", 390, 844, 3), ("1179x2556", 393, 852, 3), ("1290x2796", 430, 932, 3),
    ("1206x2622", 402, 874, 3), ("1320x2868", 440, 956, 3), ("1125x2436", 375, 812, 3),
    ("1242x2688", 414, 896, 3), ("828x1792", 414, 896, 2), ("750x1334", 375, 667, 2),
    ("1242x2208", 414, 736, 3),
)
SPLASH_BACKGROUND = "#FCF7F1"
COVER_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,80}$")
COVER_CACHE_ITEMS = 6
COVER_TIMEOUT_SECONDS = 6
_cover_cache: dict[str, tuple[bytes, str]] = {}
_cover_lock = threading.Lock()
APP_TITLE = "Franz und Franz Pro"


PAGE = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
  <meta name="chapter-csrf-token" content="{csrf_token}">
  <meta name="theme-color" content="#f4f1f9" media="(prefers-color-scheme: light)">
  <meta name="theme-color" content="#0e0916" media="(prefers-color-scheme: dark)">
  <meta name="color-scheme" content="light dark">
  <meta name="apple-mobile-web-app-capable" content="yes">
  <meta name="mobile-web-app-capable" content="yes">
  <meta name="apple-mobile-web-app-status-bar-style" content="default">
  <meta name="apple-mobile-web-app-title" content="{device_name}">
  <meta name="application-name" content="{device_name}">
  <title>Franz und Franz Pro</title>
  <link rel="manifest" href="/manifest.webmanifest">
  <link rel="icon" type="image/png" sizes="64x64" href="/assets/favicon-64.png">
  <link rel="icon" type="image/png" sizes="192x192" href="/assets/icon-192.png">
  <link rel="apple-touch-icon" href="/assets/apple-touch-icon.png">
  {startup_images}
  <style>{styles}</style>
</head>
<body data-tab="overview">
  <header class="topbar">
    <div class="app-brand">
      <h1 class="sr-only">Franz und Franz Pro</h1>
      <picture class="app-logo">
        <source srcset="/assets/franz/logo-dark.png" media="(prefers-color-scheme: dark)">
        <img src="/assets/franz/logo.png" alt="Franz" width="124" height="38">
      </picture>
      {device_badge}
    </div>
    <div class="status-pills">
      {battery_pill}
      {wifi_pill}
    </div>
  </header>
  <main class="app-main">
    {message}
    <section class="tab-panel" id="panel-overview" role="tabpanel" aria-labelledby="tab-overview" data-tab-panel="overview">
      {status_panel}
    </section>
    <section class="tab-panel" id="panel-listening" role="tabpanel" aria-labelledby="tab-listening" data-tab-panel="listening" hidden>
      <h2 class="page-title">Listening time</h2>
      {listening_card}
    </section>
    <section class="tab-panel" id="panel-settings" role="tabpanel" aria-labelledby="tab-settings" data-tab-panel="settings" hidden>
      <h2 class="page-title">Settings</h2>
      {settings_card}
      {podcasts_card}
      <p class="footer-note">Franz - Made with 🤍 in Wuppertal</p>
    </section>
    <section class="tab-panel" id="panel-connections" role="tabpanel" aria-labelledby="tab-connections" data-tab-panel="connections" hidden>
      <h2 class="page-title">Connections</h2>
      {wifi_card}
      {audiobookshelf_card}
      {profiles_card}
      {mqtt_card}
      {bluetooth_card}
    </section>
    <section class="tab-panel" id="panel-system" role="tabpanel" aria-labelledby="tab-system" data-tab-panel="system" hidden>
      <h2 class="page-title">System</h2>
      {system_card}
    </section>
  </main>
  <div class="mini-player is-hidden" data-mini-player aria-hidden="true">
    <button class="mini-open" type="button" data-mini-open aria-label="Show now playing">
      <span class="mini-art"><img class="mini-franz" src="/assets/franz/play-dark.png" alt=""><img data-mini-cover alt="" hidden></span>
      <span class="mini-text"><strong data-mini-title></strong><span data-mini-sub></span></span>
    </button>
    <button class="mini-play" type="button" data-mini-play aria-label="Play">{icon_play}</button>
  </div>
  <nav class="dock" role="tablist" aria-label="Player sections">
    <button class="tab-button is-active" id="tab-overview" type="button" role="tab" aria-selected="true" aria-controls="panel-overview" data-tab-target="overview"><span class="dock-icon">{icon_now}</span><span>Now</span></button>
    <button class="tab-button" id="tab-listening" type="button" role="tab" aria-selected="false" aria-controls="panel-listening" tabindex="-1" data-tab-target="listening"><span class="dock-icon">{icon_listening}</span><span>Listening</span></button>
    <button class="tab-button" id="tab-settings" type="button" role="tab" aria-selected="false" aria-controls="panel-settings" tabindex="-1" data-tab-target="settings"><span class="dock-icon">{icon_settings}</span><span>Options</span></button>
    <button class="tab-button" id="tab-connections" type="button" role="tab" aria-selected="false" aria-controls="panel-connections" tabindex="-1" data-tab-target="connections"><span class="dock-icon">{icon_connections}</span><span>Connect</span></button>
    <button class="tab-button" id="tab-system" type="button" role="tab" aria-selected="false" aria-controls="panel-system" tabindex="-1" data-tab-target="system"><span class="dock-icon">{icon_system}</span><span>System</span></button>
  </nav>
  <div class="toast" data-toast role="status" aria-live="polite">{icon_check}<span></span></div>
  <template id="icon-play">{icon_play}</template>
  <template id="icon-pause">{icon_pause}</template>
  <script type="application/json" id="ui-texts">{ui_texts}</script>
  <script type="application/json" id="initial-status">{initial_status}</script>
  <script>{script}</script>
</body>
</html>
"""


HEALTH_PAGE = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Audiobookshelf Player Health</title>
  <style>
    body {{
      font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      margin: 0;
      min-height: 100vh;
      background: #f3f0e8;
      color: #20242a;
      display: grid;
      place-items: center;
    }}
    main {{
      width: min(92vw, 560px);
      background: #fff;
      border: 1px solid #d9d3c7;
      border-radius: 8px;
      padding: 24px;
      box-shadow: 0 18px 48px rgba(0, 0, 0, 0.12);
    }}
    h1 {{ margin: 0 0 18px; font-size: 1.5rem; }}
    .row {{
      border-top: 1px solid #eee7dc;
      padding: 16px 0;
    }}
    .label {{
      color: #59616d;
      font-size: 0.92rem;
      margin-bottom: 4px;
    }}
    .value {{ font-size: 1.1rem; }}
    .value strong {{ font-weight: 800; }}
    .ok {{ color: #176c4f; }}
    .bad {{ color: #9b2c2c; }}
    code {{ background: #f1f1f1; padding: 2px 4px; border-radius: 4px; }}
  </style>
</head>
<body>
  <main>
    <h1>Audiobookshelf Player Health</h1>
    <div class="row">
      <div class="label">Wi-Fi</div>
      <div class="value {wifi_class}">{wifi_value}</div>
    </div>
    <div class="row">
      <div class="label">Audiobookshelf</div>
      <div class="value {abs_class}">{abs_value}</div>
    </div>
    <div class="row">
      <div class="label">Software Version</div>
      <div class="value"><strong>v{version}</strong></div>
    </div>
    <div class="row">
      <div class="label">Setup Page</div>
      <div class="value"><a href="/">Open setup</a></div>
    </div>
  </main>
</body>
</html>
"""


class SetupHandler(BaseHTTPRequestHandler):
    server_version = f"ChapterPlayer/{__version__}"
    protocol_version = "HTTP/1.1"

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path == "/assets/chapter-logo.png":
            self.send_logo_png()
            return
        franz_picture = FRANZ_PICTURE.match(path)
        if franz_picture:
            name, kind = franz_picture.groups()
            self.send_static(ASSET_DIR / "franz" / f"{name}.{kind}", f"image/{kind}", "public, max-age=604800")
            return
        if path in APP_ICONS:
            self.send_static(ASSET_DIR / APP_ICONS[path], "image/png", "public, max-age=604800")
            return
        if path == "/manifest.webmanifest":
            self.send_manifest()
            return
        if path == "/sw.js":
            self.send_bytes(SERVICE_WORKER.encode("utf-8"), "text/javascript; charset=utf-8", "no-cache")
            return
        if path == "/player/cover":
            self.send_cover()
            return
        if path == "/player/events":
            self.send_player_events()
            return
        if path == "/player/status":
            self.send_player_status_json()
            return
        if path == "/system/update/status":
            self.send_system_update_status_json()
            return
        if path == "/health":
            self.send_health_page()
            return
        if path != "/":
            self.send_error(404)
            return
        self.send_page()

    def send_logo_png(self) -> None:
        body = LOGO_PATH.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "image/png")
        self.send_header("Cache-Control", "public, max-age=86400")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_bytes(self, body: bytes, content_type: str, cache_control: str = "no-store") -> None:
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", cache_control)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_static(self, path: Path, content_type: str, cache_control: str) -> None:
        try:
            body = path.read_bytes()
        except OSError:
            self.send_error(404)
            return
        self.send_bytes(body, content_type, cache_control)

    def send_manifest(self) -> None:
        body = json.dumps(web_app_manifest(), ensure_ascii=False, indent=2).encode("utf-8")
        self.send_bytes(body, "application/manifest+json; charset=utf-8", "no-cache")

    def send_cover(self) -> None:
        item_id = parse_qs(urlparse(self.path).query).get("id", [""])[0]
        cover = load_cover(item_id)
        if cover is None:
            self.send_response(404)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        body, content_type = cover
        self.send_bytes(body, content_type, "private, max-age=86400")

    def do_POST(self) -> None:
        # One handler object serves every request of a kept-alive connection:
        # never reuse the form fields of the previous request.
        self._post_fields = None
        path = urlparse(self.path).path
        handlers = {
            "/wifi": self.handle_wifi_post,
            "/wifi/forget": self.handle_forget_wifi_post,
            "/player": self.handle_player_post,
            "/settings/click": self.handle_click_setting_post,
            "/settings/spoken-navigation": self.handle_spoken_navigation_setting_post,
            "/settings/bluetooth": self.handle_bluetooth_setting_post,
            "/settings/audio-cache/clear": self.handle_audio_cache_clear_post,
            "/settings/display": self.handle_display_setting_post,
            "/settings/group-series": self.handle_group_series_setting_post,
            "/settings/hide-finished": self.handle_hide_finished_setting_post,
            "/settings/amp-idle": self.handle_amp_idle_setting_post,
            "/settings/headphones": self.handle_headphones_setting_post,
            "/settings/mqtt": self.handle_mqtt_setting_post,
            "/profiles/activate": self.handle_profile_activate_post,
            "/profiles/remove": self.handle_profile_remove_post,
            "/settings/library-order": self.handle_library_sort_setting_post,
            "/settings/display-brightness": self.handle_display_brightness_setting_post,
            "/settings/playback-speed": self.handle_playback_speed_setting_post,
            "/settings/screensaver": self.handle_screen_saver_setting_post,
            "/settings/sleep": self.handle_sleep_setting_post,
            "/podcasts": self.handle_podcasts_post,
            "/system/reboot": self.handle_system_reboot_post,
            "/system/update": self.handle_system_update_post,
            "/system/reset": self.handle_system_reset_post,
            "/login": self.handle_login_post,
        }
        handler = handlers.get(path)
        if handler is None:
            self.send_error(404)
            return

        fields = self.post_fields()
        if fields is None:
            return
        submitted_token = one(fields, CSRF_FIELD_NAME)
        if not submitted_token or not hmac.compare_digest(submitted_token, self.csrf_token()):
            self.send_csrf_error()
            return
        handler()

    def csrf_token(self) -> str:
        return getattr(getattr(self, "server", None), "csrf_token", "")

    def post_fields(self) -> dict[str, list[str]] | None:
        cached = getattr(self, "_post_fields", None)
        if cached is not None:
            return cached
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except (TypeError, ValueError):
            self.send_request_error(400, "Invalid request length.")
            return None
        if length < 0:
            self.send_request_error(400, "Invalid request length.")
            return None
        if length > MAX_POST_BODY_BYTES:
            self.send_request_error(413, "Request is too large.")
            return None
        try:
            body = self.rfile.read(length).decode("utf-8")
        except UnicodeDecodeError:
            self.send_request_error(400, "Request must use UTF-8 text.")
            return None
        fields = parse_qs(body, keep_blank_values=True)
        self._post_fields = fields
        return fields

    def handle_wifi_post(self) -> None:
        fields = self.post_fields()
        if fields is None:
            return
        ssid = one(fields, "wifi_ssid")
        password = one(fields, "wifi_password")

        if not ssid:
            self.send_page(message="Wi-Fi network name is required.", is_error=True)
            return

        schedule_wifi_connect(ssid, password)
        self.send_page(
            message=(
                "Wi-Fi change submitted. The player will switch networks in a moment. "
                "Hold the volume knob for 10 seconds to show the new setup address."
            )
        )

    def handle_forget_wifi_post(self) -> None:
        schedule_wifi_forget()
        self.send_page(
            message=(
                f"Wi-Fi forget submitted. In about 5 seconds, connect to "
                f"{html.escape(SETUP_HOTSPOT_SSID)}, then browse to {html.escape(SETUP_HOTSPOT_URL)}."
            )
        )

    def handle_login_post(self) -> None:
        fields = self.post_fields()
        if fields is None:
            return
        server_url = one(fields, "server_url")
        username = one(fields, "username")
        password = one(fields, "password")
        profile_name = one(fields, "profile_name").strip()

        try:
            save_config(with_current_login_in_profile(load_config()))
            saved_config = login_and_refresh_player(server_url, username, password)
            if profile_name:
                saved_config = save_profile_from_login(saved_config, profile_name)
                save_config(saved_config)
        except AudiobookshelfError as error:
            self.send_page(
                message=f"Login failed: {html.escape(str(error))}",
                is_error=True,
                server_url=server_url,
                library_id="",
            )
            return

        self.send_page(
            message="Player login saved. You can close this page and restart the player.",
            server_url=saved_config.server_url,
            library_id=saved_config.library_id,
        )

    def handle_player_post(self) -> None:
        fields = self.post_fields()
        if fields is None:
            return
        action = one(fields, "action")

        if action in {"play", "pause"}:
            queue_web_player_command(action)
            self.send_player_command_response()
            return

        if action == "volume":
            try:
                volume = min(max(int(one(fields, "volume")), 0), 100)
            except ValueError:
                self.send_page(message="Volume must be between 0 and 100.", is_error=True)
                return
            queue_web_player_command("volume", volume)
            self.send_player_command_response()
            return

        if action == "seek":
            try:
                offset = min(max(int(one(fields, "seconds")), -600), 600)
            except ValueError:
                self.send_page(message="Unknown player command.", is_error=True)
                return
            queue_web_player_command("seek", offset)
            self.send_player_command_response()
            return

        if action == "sleep_timer":
            choice = one(fields, "choice")
            queue_web_player_command("sleep_timer", text=choice if choice in ("15", "30", "chapter") else "")
            self.send_player_command_response()
            return

        if action == "output":
            target = "headphones" if one(fields, "output") == "headphones" else "speaker"
            queue_web_player_command("set_output", text=target)
            self.send_player_command_response()
            return

        if action == "profile":
            name = one(fields, "name")
            if not any(profile.name == name for profile in load_config().profiles):
                self.send_page(message="Unknown profile.", is_error=True)
                return
            queue_web_player_command("switch_profile", text=name)
            self.send_player_command_response()
            return

        self.send_page(message="Unknown player command.", is_error=True)

    def handle_click_setting_post(self) -> None:
        fields = self.post_fields()
        if fields is None:
            return
        enabled = one(fields, "enabled") == "1"
        save_click_setting(enabled)
        self.redirect_home()

    def handle_bluetooth_setting_post(self) -> None:
        fields = self.post_fields()
        if fields is None:
            return
        enabled = one(fields, "enabled") == "1"
        save_bluetooth_setting(enabled)
        apply_bluetooth_radio(enabled)
        self.redirect_home()

    def handle_display_setting_post(self) -> None:
        fields = self.post_fields()
        if fields is None:
            return
        display_type = valid_display_type(one(fields, "display_type"))
        config = load_config()
        if display_type != config.display_type:
            save_config(replace(config, display_type=display_type))
            schedule_service_restart("audiobookshelf-player-oled.service")
        self.redirect_home()

    def handle_group_series_setting_post(self) -> None:
        fields = self.post_fields()
        if fields is None:
            return
        save_config(replace(load_config(), group_series=one(fields, "enabled") == "1"))
        self.redirect_home()

    def handle_hide_finished_setting_post(self) -> None:
        fields = self.post_fields()
        if fields is None:
            return
        save_config(replace(load_config(), hide_finished=one(fields, "enabled") == "1"))
        queue_web_player_command("reload_books")
        self.redirect_home()

    def handle_headphones_setting_post(self) -> None:
        fields = self.post_fields()
        if fields is None:
            return
        config = load_config()
        if "max_percent" in fields:
            config = replace(config, headphone_max_percent=valid_headphone_max_percent(one(fields, "max_percent")))
        if "enabled" in fields:
            config = replace(config, headphones_enabled=one(fields, "enabled") == "1")
        save_config(config)
        if "output" in fields:
            queue_web_player_command("set_output", text="headphones" if one(fields, "output") == "headphones" else "speaker")
        self.redirect_home()

    def handle_amp_idle_setting_post(self) -> None:
        fields = self.post_fields()
        if fields is None:
            return
        save_config(replace(load_config(), amp_idle_off=one(fields, "enabled") == "1"))
        self.redirect_home()

    def handle_mqtt_setting_post(self) -> None:
        fields = self.post_fields()
        if fields is None:
            return
        config = load_config()
        password = one(fields, "mqtt_password")
        save_config(
            replace(
                config,
                mqtt_enabled=one(fields, "mqtt_enabled") == "1",
                mqtt_host=one(fields, "mqtt_host").strip(),
                mqtt_port=valid_port(one(fields, "mqtt_port")),
                mqtt_username=one(fields, "mqtt_username").strip(),
                # an empty password field keeps the saved password
                mqtt_password=password if password else config.mqtt_password,
            )
        )
        self.send_page(message="Home Assistant settings saved.")

    def handle_profile_activate_post(self) -> None:
        fields = self.post_fields()
        if fields is None:
            return
        name = one(fields, "name")
        if profile_by_name(load_config(), name) is None:
            self.send_page(message="Unknown profile.", is_error=True)
            return
        queue_web_player_command("switch_profile", text=name)
        self.send_page(message=f"Switching to profile {html.escape(name)}.")

    def handle_profile_remove_post(self) -> None:
        fields = self.post_fields()
        if fields is None:
            return
        save_config(remove_profile(with_current_login_in_profile(load_config()), one(fields, "name")))
        self.redirect_home()

    def handle_audio_cache_clear_post(self) -> None:
        if self.post_fields() is None:
            return
        clear_audio_cache()
        self.redirect_home()

    def handle_spoken_navigation_setting_post(self) -> None:
        fields = self.post_fields()
        if fields is None:
            return
        enabled = one(fields, "enabled") == "1"
        save_spoken_navigation_setting(enabled)
        self.redirect_home()

    def handle_display_brightness_setting_post(self) -> None:
        fields = self.post_fields()
        if fields is None:
            return
        percent = valid_display_brightness_percent(one(fields, "display_brightness_percent"))
        save_config(replace(load_config(), display_brightness_percent=percent))
        self.redirect_home()

    def handle_library_sort_setting_post(self) -> None:
        fields = self.post_fields()
        if fields is None:
            return
        save_library_sort_setting(one(fields, "library_sort_mode"))
        self.redirect_home()

    def handle_playback_speed_setting_post(self) -> None:
        fields = self.post_fields()
        if fields is None:
            return
        save_playback_speed_setting(one(fields, "playback_speed"))
        self.redirect_home()

    def handle_screen_saver_setting_post(self) -> None:
        fields = self.post_fields()
        if fields is None:
            return
        mode = valid_screen_saver_mode(one(fields, "screen_saver_mode"))
        if "screen_saver_word" in fields:
            config = load_config()
            save_config(replace(config, screen_saver_word=valid_screen_saver_word(one(fields, "screen_saver_word"))))
        if "screen_saver_dim_percent" in fields:
            save_screen_saver_setting(
                mode,
                valid_screen_saver_dim_percent(one(fields, "screen_saver_dim_percent")),
            )
        else:
            save_screen_saver_setting(mode)
        self.redirect_home()

    def handle_sleep_setting_post(self) -> None:
        fields = self.post_fields()
        if fields is None:
            return
        if "enabled" in fields:
            save_sleep_timer_setting(enabled=one(fields, "enabled") == "1")
            self.redirect_home()
            return
        try:
            minutes = int(one(fields, "minutes"))
        except ValueError:
            self.send_page(message="Sleep timer must be a whole number of minutes.", is_error=True)
            return
        save_sleep_timer_setting(minutes=minutes)
        self.redirect_home()

    def handle_podcasts_post(self) -> None:
        fields = self.post_fields()
        if fields is None:
            return
        urls = fields.get("podcast_url", [])
        try:
            save_podcast_settings(urls)
        except PodcastError as error:
            self.send_page(message=f"Podcast save failed: {html.escape(str(error))}", is_error=True)
            return
        self.redirect_home()

    def handle_system_reboot_post(self) -> None:
        self.send_page(message="Rebooting the Chapter player. It will be available again shortly.")
        schedule_system_reboot()

    def handle_system_update_post(self) -> None:
        save_update_state(
            SoftwareUpdateState(
                phase="installing",
                message="Preparing the software update.",
                updated_at=time.time(),
            )
        )
        queue_web_player_command("pause")
        self.send_page(
            message=(
                "Software update started. Playback is paused while Chapter installs the latest "
                "release and restarts its services."
            )
        )
        schedule_software_update()

    def handle_system_reset_post(self) -> None:
        restore_device_defaults()
        self.send_page(
            message=(
                f"Default settings restored. In about 5 seconds, connect to "
                f"{html.escape(SETUP_HOTSPOT_SSID)}, then browse to {html.escape(SETUP_HOTSPOT_URL)}."
            )
        )
        schedule_system_reset()

    def send_page(
        self,
        message: str = "",
        is_error: bool = False,
        server_url: str | None = None,
        library_id: str | None = None,
    ) -> None:
        config = load_config()
        message_html = ""
        if message:
            css_class = "notice error" if is_error else "notice"
            face = "sad" if is_error else "excited"
            message_html = (
                f'<div class="{css_class}" role="status"><img class="notice-franz" src="/assets/franz/{face}.png" alt="">'
                f'<div>{message}</div>'
                f'<button type="button" data-dismiss aria-label="Close">{web_ui.icon("close")}</button></div>'
            )

        wifi = wifi_status()
        abs_state = audiobookshelf_status()
        bt_state = bluetooth_status()
        player_status = load_web_player_status()
        csrf_token = self.csrf_token()
        csrf_input = render_csrf_input(csrf_token)
        body = PAGE.format(
            styles=web_ui.STYLES,
            script=web_ui.script(CSRF_FIELD_NAME),
            ui_texts=ui_texts_json(),
            initial_status=script_json(i18n.json_value(player_status_payload(player_status))),
            device_name=html.escape(device_display_name()),
            device_badge=render_device_badge(),
            startup_images=render_startup_images(),
            battery_pill=render_battery_pill(player_status),
            wifi_pill=render_wifi_pill(wifi),
            icon_now=web_ui.icon("now"),
            icon_listening=web_ui.icon("listening"),
            icon_settings=web_ui.icon("settings"),
            icon_connections=web_ui.icon("connections"),
            icon_system=web_ui.icon("system"),
            icon_play=web_ui.icon("play"),
            icon_pause=web_ui.icon("pause"),
            icon_check=web_ui.icon("check"),
            status_panel=render_status_panel(wifi, abs_state, player_status, bt_state, csrf_token),
            settings_card=render_settings_card(config, csrf_token),
            podcasts_card=render_podcasts_card(config, csrf_token),
            listening_card=render_listening_card(),
            audiobookshelf_card=render_audiobookshelf_card(
                config,
                abs_state,
                html.escape(server_url if server_url is not None else config.server_url),
                csrf_token,
            ),
            profiles_card=render_profiles_card(config, csrf_token),
            mqtt_card=render_mqtt_card(config, csrf_token),
            bluetooth_card=render_bluetooth_card(config, bt_state, csrf_token),
            wifi_card=render_wifi_card(wifi, csrf_token),
            system_card=render_system_card(csrf_token, config),
            message=message_html,
            csrf_token=html.escape(csrf_token, quote=True),
            csrf_input=csrf_input,
        )
        body = i18n.html_page(body).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_csrf_error(self) -> None:
        self.send_request_error(
            403,
            "This page has expired. Reload the Chapter setup page, then try again.",
        )

    def send_request_error(self, status: int, message: str) -> None:
        body = (
            "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
            f"<title>{APP_TITLE}</title></head><body><main>"
            f"<h1>{APP_TITLE}</h1><p>{html.escape(message)}</p>"
            '<p><a href="/">Reload setup page</a></p></main></body></html>'
        )
        body = i18n.html_page(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def redirect_home(self) -> None:
        if (getattr(self, "headers", None) or {}).get("X-Requested-With") == "fetch":
            # the page saved the setting in the background and updates itself
            self.send_response(204)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return
        self.send_response(303)
        self.send_header("Location", "/")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def send_player_command_response(self) -> None:
        if self.headers.get("X-Requested-With") == "fetch":
            self.send_response(204)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return
        self.redirect_home()

    def send_text(self, text: str) -> None:
        body = text.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, data: dict) -> None:
        body = json.dumps(i18n.json_value(data)).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_player_status_json(self) -> None:
        self.send_json(player_status_payload(load_web_player_status()))

    def send_system_update_status_json(self) -> None:
        self.send_json(update_status_payload())

    def send_player_events(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "keep-alive")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()

        last_payload = ""
        last_signature = ""
        last_sent = 0.0
        last_heartbeat = time.monotonic()
        try:
            self.wfile.write(b"retry: 2000\n\n")
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            return
        while True:
            payload = player_status_payload(load_web_player_status())
            payload_json = json.dumps(i18n.json_value(payload), separators=(",", ":"))
            signature = player_status_event_signature(payload)
            now = time.monotonic()
            should_send = not last_payload
            should_send = should_send or signature != last_signature
            should_send = should_send or (payload_json != last_payload and now - last_sent >= PLAYER_EVENT_TIME_SECONDS)
            if should_send:
                try:
                    self.wfile.write(player_status_sse(payload_json))
                    self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, TimeoutError):
                    return
                last_payload = payload_json
                last_signature = signature
                last_sent = now
                last_heartbeat = now
            elif now - last_heartbeat >= PLAYER_EVENT_HEARTBEAT_SECONDS:
                try:
                    self.wfile.write(b": heartbeat\n\n")
                    self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, TimeoutError):
                    return
                last_heartbeat = now
            time.sleep(PLAYER_EVENT_POLL_SECONDS)

    def send_health_page(self) -> None:
        wifi = wifi_status()
        abs_status = audiobookshelf_status()
        body = render_health_page(wifi, abs_status).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        print(f"{self.address_string()} - {format % args}")


def one(fields: dict[str, list[str]], name: str) -> str:
    return fields.get(name, [""])[0].strip()


def render_csrf_input(csrf_token: str) -> str:
    return (
        f'<input type="hidden" name="{CSRF_FIELD_NAME}" '
        f'value="{html.escape(csrf_token, quote=True)}">'
    )


def schedule_wifi_connect(ssid: str, password: str) -> None:
    def worker() -> None:
        try:
            print(f"Wi-Fi connection starting for {ssid}", flush=True)
            connect_wifi(ssid, password)
            print(f"Wi-Fi connection complete for {ssid}", flush=True)
        except WifiError as error:
            print(f"Wi-Fi connection failed: {error}", flush=True)

    timer = threading.Timer(WIFI_CHANGE_DELAY_SECONDS, worker)
    timer.daemon = True
    timer.start()


def schedule_wifi_forget(delay_seconds: float = WIFI_CHANGE_DELAY_SECONDS) -> None:
    def worker() -> None:
        try:
            print(f"Wi-Fi forget starting; switching to {SETUP_HOTSPOT_SSID}", flush=True)
            forget_current_wifi_and_start_hotspot()
            print(f"Wi-Fi forget complete; {SETUP_HOTSPOT_SSID} should be active", flush=True)
        except WifiError as error:
            print(f"Wi-Fi forget failed: {error}", flush=True)

    timer = threading.Timer(delay_seconds, worker)
    timer.daemon = True
    timer.start()


SystemCommandRunner = Callable[[list[str]], subprocess.CompletedProcess]
UpdateDisplayReadyWaiter = Callable[[], bool]


def run_system_command(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, check=True, text=True)


def schedule_system_reboot(
    delay_seconds: float = SYSTEM_ACTION_DELAY_SECONDS,
    runner: SystemCommandRunner = run_system_command,
) -> None:
    def worker() -> None:
        try:
            print("System reboot starting", flush=True)
            runner(["systemctl", "reboot"])
        except (OSError, subprocess.CalledProcessError) as error:
            print(f"System reboot failed: {error}", flush=True)

    timer = threading.Timer(delay_seconds, worker)
    timer.daemon = True
    timer.start()


def schedule_software_update(
    delay_seconds: float = SYSTEM_ACTION_DELAY_SECONDS,
    runner: SystemCommandRunner = run_system_command,
    display_ready_waiter: UpdateDisplayReadyWaiter = wait_for_update_display_ready,
) -> None:
    def worker() -> None:
        try:
            if not display_ready_waiter():
                print("Software update display acknowledgement timed out; continuing", flush=True)
            print("Software update starting", flush=True)
            runner(["systemctl", "start", "--no-block", UPDATE_SERVICE_NAME])
        except (OSError, subprocess.CalledProcessError) as error:
            print(f"Software update failed to start: {error}", flush=True)
            save_update_state(
                SoftwareUpdateState(
                    phase="failed",
                    message="Software update could not start. Please try again.",
                    updated_at=time.time(),
                )
            )

    timer = threading.Timer(delay_seconds, worker)
    timer.daemon = True
    timer.start()


def restore_device_defaults() -> AppConfig:
    config = AppConfig()
    save_config(config)
    clear_cached_books()
    clear_last_playback()
    queue_web_player_command("refresh_library")
    return config


def schedule_system_reset(delay_seconds: float = WIFI_CHANGE_DELAY_SECONDS) -> None:
    def worker() -> None:
        try:
            print(f"System reset starting; switching to {SETUP_HOTSPOT_SSID}", flush=True)
            forget_all_wifi_connections_and_start_hotspot()
            print(f"System reset complete; {SETUP_HOTSPOT_SSID} should be active", flush=True)
        except WifiError as error:
            print(f"System reset Wi-Fi change failed: {error}", flush=True)

    timer = threading.Timer(delay_seconds, worker)
    timer.daemon = True
    timer.start()


def login_and_refresh_player(server_url: str, username: str, password: str) -> AppConfig:
    existing_config = load_config()
    client, login_data = AudiobookshelfClient.login(server_url, username, password)
    resolved_library_id = str(login_data.get("userDefaultLibraryId") or "")
    if not resolved_library_id:
        resolved_library_id = client.choose_library_id()
    config = replace(
        existing_config,
        server_url=server_url.strip(),
        token=client.token,
        refresh_token=getattr(client, "refresh_token", ""),
        library_id=resolved_library_id,
        username=login_username(login_data, username),
    )
    save_config(config)
    queue_web_player_command("pause")
    queue_web_player_command("refresh_library")
    return config


def save_click_setting(enabled: bool) -> AppConfig:
    config = load_config()
    updated = replace(
        config,
        control_click_enabled=enabled,
    )
    save_config(updated)
    return updated


def save_bluetooth_setting(enabled: bool) -> AppConfig:
    config = load_config()
    updated = replace(config, bluetooth_enabled=enabled)
    save_config(updated)
    return updated


def apply_bluetooth_radio(enabled: bool, runner: SystemCommandRunner | None = None) -> None:
    """Switch the Bluetooth radio on or off. bluetoothd keeps running, so status checks stay fast."""
    runner = runner or run_system_command
    try:
        runner(["rfkill", "unblock" if enabled else "block", "bluetooth"])
    except (OSError, subprocess.CalledProcessError) as error:
        print(f"Bluetooth radio change failed: {error}")


def save_spoken_navigation_setting(enabled: bool) -> AppConfig:
    config = load_config()
    updated = replace(config, spoken_navigation_enabled=enabled)
    save_config(updated)
    return updated


def save_library_sort_setting(mode: str) -> AppConfig:
    config = load_config()
    updated = replace(config, library_sort_mode=valid_library_sort_mode(mode))
    save_config(updated)
    queue_web_player_command("resort_library")
    return updated


def save_playback_speed_setting(speed: object) -> AppConfig:
    config = load_config()
    updated = replace(config, playback_speed=valid_playback_speed(speed))
    save_config(updated)
    return updated


def save_screen_saver_setting(mode: str, dim_percent: int | None = None) -> AppConfig:
    config = load_config()
    updated = replace(
        config,
        screen_saver_mode=valid_screen_saver_mode(mode),
        screen_saver_dim_percent=(
            config.screen_saver_dim_percent
            if dim_percent is None
            else valid_screen_saver_dim_percent(dim_percent)
        ),
    )
    save_config(updated)
    return updated


def save_sleep_timer_setting(
    enabled: bool | None = None,
    minutes: int | None = None,
) -> AppConfig:
    config = load_config()
    updated = replace(
        config,
        sleep_timer_enabled=config.sleep_timer_enabled if enabled is None else enabled,
        sleep_timer_minutes=(
            config.sleep_timer_minutes
            if minutes is None
            else valid_sleep_timer_minutes(minutes)
        ),
    )
    save_config(updated)
    return updated


def save_podcast_settings(urls: list[str]) -> AppConfig:
    podcasts = [resolve_podcast_config(url) for url in normalized_podcast_urls(urls)]
    config = load_config()
    updated = replace(config, podcasts=podcasts)
    save_config(updated)
    queue_web_player_command("refresh_library")
    return updated


def normalized_podcast_urls(urls: list[str]) -> list[str]:
    normalized: list[str] = []
    seen: set[str] = set()
    for url in urls:
        clean_url = url.strip()
        if not clean_url:
            continue
        key = clean_url.lower()
        if key in seen:
            continue
        normalized.append(clean_url)
        seen.add(key)
    return normalized


ABS_STATUS_CACHE_SECONDS = 60.0
_abs_status_cache: tuple[tuple[str, str, str], float, tuple[bool, str]] | None = None


def audiobookshelf_status() -> tuple[bool, str]:
    """Audiobookshelf login status, cached for a minute.

    Checking it means a round trip to the server on every page load; on a
    Pi Zero that alone can push the page past the proxy timeout.
    """
    global _abs_status_cache
    config = load_config()
    key = (config.server_url, config.token, config.library_id)
    now = time.monotonic()
    if _abs_status_cache is not None:
        cached_key, cached_at, cached_result = _abs_status_cache
        if cached_key == key and now - cached_at < ABS_STATUS_CACHE_SECONDS:
            return cached_result
    result = _audiobookshelf_status(config)
    _abs_status_cache = (key, now, result)
    return result


def _audiobookshelf_status(config: AppConfig) -> tuple[bool, str]:
    if not config.is_ready:
        return False, "Not configured"

    try:
        client = client_from_config(config, AudiobookshelfClient)
        client.choose_library_id(config.library_id)
        username = saved_username(config.username)
        if not username:
            username = login_username(client.get_current_user(), "")
            if username:
                save_config(replace(config, username=username))
    except AudiobookshelfError as error:
        return False, str(error)

    if username:
        return True, f"Logged in to {config.server_url} as {username}"
    return True, f"Logged in to {config.server_url}"


def bluetooth_status() -> tuple[bool, str]:
    if not load_config().bluetooth_enabled:
        return False, "Off"
    device = connected_bluetooth_audio_device()
    if device is None:
        return False, "Not connected"
    return True, f"Connected to {device.name}"


def render_health_page(wifi: WifiStatus, abs_status: tuple[bool, str]) -> str:
    abs_ok, abs_message = abs_status
    return HEALTH_PAGE.format(
        wifi_class="ok" if wifi.connected else "bad",
        wifi_value=render_wifi_status_value(wifi),
        abs_class="ok" if abs_ok else "bad",
        abs_value=render_audiobookshelf_status_value(abs_message),
        version=html.escape(__version__),
    )


DISPLAY_LABELS = (
    ("sh1122", "2.08 inch"),
    ("ssd1322", "3.12 inch"),
    ("ssd1322_flipped", "3.12 inch rotated"),
)


def render_display_options(selected: str) -> str:
    return "\n".join(
        f'<option value="{value}"{" selected" if value == selected else ""}>{label}</option>'
        for value, label in DISPLAY_LABELS
    )


def schedule_service_restart(service: str, runner: "SystemCommandRunner | None" = None) -> None:
    runner = runner or run_system_command

    def worker() -> None:
        try:
            runner(["systemctl", "restart", service])
        except (OSError, subprocess.CalledProcessError) as error:
            print(f"Restart of {service} failed: {error}", flush=True)

    timer = threading.Timer(1.0, worker)
    timer.daemon = True
    timer.start()


def format_minutes(seconds: float) -> str:
    minutes = round(seconds / 60)
    if minutes < 60:
        return f"{minutes} min"
    return f"{minutes // 60} h {minutes % 60:02d} min"


def audio_cache_summary() -> str:
    try:
        cache = AudioCache()
        books = len(cache.cached_item_ids())
        used = cache.usage_bytes() / 1024**3
    except OSError:
        return "Not available"
    if books == 0:
        return "No books stored yet"
    noun = "book" if books == 1 else "books"
    return f"{books} {noun} stored · {used:.1f} GB"


def clear_audio_cache() -> None:
    shutil.rmtree(audio_cache_dir(), ignore_errors=True)


def podcast_metadata_label(podcast: PodcastConfig) -> str:
    if podcast.title and podcast.author:
        return f"{podcast.title} by {podcast.author}"
    if podcast.title:
        return podcast.title
    return "Paste a show link from podcasts.apple.com"


def render_screen_saver_options(selected_mode: str) -> str:
    options = (
        (SCREEN_SAVER_CHAPTER, "Device name"),
        (SCREEN_SAVER_BOOKS, "Book titles"),
        (SCREEN_SAVER_CLOCK, "Digital clock"),
    )
    return "\n".join(
        '<option value="{value}"{selected}>{label}</option>'.format(
            value=html.escape(value),
            selected=" selected" if value == selected_mode else "",
            label=html.escape(label),
        )
        for value, label in options
    )


def render_display_brightness_options(selected_percent: int) -> str:
    labels = {20: "20% (night)", 100: "100% (brightest)"}
    return "\n".join(
        '<option value="{value}"{selected}>{label}</option>'.format(
            value=value,
            selected=" selected" if value == selected_percent else "",
            label=labels.get(value, f"{value}%"),
        )
        for value in DISPLAY_BRIGHTNESS_LEVELS
    )


def render_library_sort_options(selected_mode: str) -> str:
    options = (
        (LIBRARY_SORT_TITLE, "Title"),
        (LIBRARY_SORT_AUTHOR, "Author (last name)"),
        (LIBRARY_SORT_ADDED, "Date added"),
    )
    return "\n".join(
        '<option value="{value}"{selected}>{label}</option>'.format(
            value=value,
            selected=" selected" if value == selected_mode else "",
            label=label,
        )
        for value, label in options
    )


def render_playback_speed_options(selected_speed: float) -> str:
    return "\n".join(
        '<option value="{value}"{selected}>{label}</option>'.format(
            value=f"{speed:g}",
            selected=" selected" if speed == selected_speed else "",
            label=f"{speed:g}x",
        )
        for speed in PLAYBACK_SPEEDS
    )


def render_screen_saver_dim_options(selected_percent: int) -> str:
    labels = {
        10: "10% (darkest)",
        50: "50% (brightest)",
    }
    return "\n".join(
        '<option value="{value}"{selected}>{label}</option>'.format(
            value=value,
            selected=" selected" if value == selected_percent else "",
            label=labels.get(value, f"{value}%"),
        )
        for value in SCREEN_SAVER_DIM_LEVELS
    )


# ---------------------------------------------------------------------------
# Setup web app: markup. Look and behaviour live in web_ui.py.
# ---------------------------------------------------------------------------

WEEKDAY_SHORT = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def render_toggle(action: str, enabled: bool, label: str, csrf_input: str, extra: str = "") -> str:
    return (
        f'<form class="toggle-form" method="post" action="{action}" data-async{extra}>'
        f"{csrf_input}"
        f'<input type="hidden" name="enabled" value="{"0" if enabled else "1"}">'
        f'<button class="toggle-button{" is-on" if enabled else ""}" type="submit" '
        f'aria-pressed="{"true" if enabled else "false"}" aria-label="{label}"></button>'
        "</form>"
    )


def render_row(icon_name: str, color: str, title: str, control: str = "", sub: str = "", sub_attrs: str = "") -> str:
    sub_html = f'<div class="row-sub"{sub_attrs}>{sub}</div>' if sub else ""
    return f"""
        <div class="row">
          <span class="tile-icon {color}">{web_ui.icon(icon_name)}</span>
          <div class="row-text"><div class="row-title">{title}</div>{sub_html}</div>
          {control}
        </div>"""


def render_stack_row(icon_name: str, color: str, title: str, body: str, meta: str = "") -> str:
    meta_html = f'<span class="row-value">{meta}</span>' if meta else ""
    return f"""
        <div class="row stack">
          <div class="row-head">
            <span class="tile-icon {color}">{web_ui.icon(icon_name)}</span>
            <div class="row-text"><div class="row-title">{title}</div></div>
            {meta_html}
          </div>
          {body}
        </div>"""


def render_segmented(name: str, options: list[tuple[str, str]], selected: str, label: str) -> str:
    items = "".join(
        f'<label><input type="radio" name="{name}" value="{html.escape(value, quote=True)}"'
        f'{" checked" if value == selected else ""}><span>{html.escape(text)}</span></label>'
        for value, text in options
    )
    return f'<div class="segmented" role="radiogroup" aria-label="{label}">{items}</div>'


def render_segmented_form(action: str, name: str, options: list[tuple[str, str]], selected: str, label: str, csrf_input: str) -> str:
    return (
        f'<form method="post" action="{action}" data-async data-autosave>{csrf_input}'
        f"{render_segmented(name, options, selected, label)}</form>"
    )


def render_select_form(action: str, name: str, options_html: str, label: str, csrf_input: str, extra: str = "") -> str:
    return (
        f'<form method="post" action="{action}" data-async data-autosave{extra}>{csrf_input}'
        f'<select class="select compact" name="{name}" aria-label="{label}">{options_html}</select></form>'
    )


def render_battery_pill(status: WebPlayerStatus) -> str:
    level = status.battery_percent
    hidden = "" if level >= 0 else " hidden"
    classes = "pill"
    if level >= 0 and level <= 15 and not status.charging:
        classes += " is-low"
    if status.charging:
        classes += " is-charging"
    fraction = max(0.06, level / 100) if level >= 0 else 0.5
    return (
        f'<span class="{classes}" data-battery style="--level:{fraction:.2f}" role="img" '
        f'aria-label="Battery {max(level, 0)} %"{hidden}>'
        f'<span class="battery-glyph"><i></i></span><span data-battery-text>{max(level, 0)} %</span></span>'
    )


def render_wifi_pill(wifi: WifiStatus) -> str:
    connected = wifi.connected and wifi.ssid != SETUP_HOTSPOT_SSID
    state = "Online" if connected else "Offline"
    bad = "" if connected else " is-bad"
    return f'<span class="pill{bad}" role="img" aria-label="Wi-Fi {state}"><span class="dot"></span>{web_ui.icon("wifi")}</span>'


def render_status_panel(
    wifi: WifiStatus,
    abs_status: tuple[bool, str],
    player_status: WebPlayerStatus | None = None,
    bt_status: tuple[bool, str] = (False, "Not connected"),
    csrf_token: str = "",
) -> str:
    """The 'Now' tab: the playing book on a stage, quick controls, connection tiles."""
    abs_ok, abs_message = abs_status
    bt_ok, bt_message = bt_status
    status = player_status or WebPlayerStatus()
    tiles = [
        ("wifi", "blue", "Wi-Fi", "ok" if wifi.connected else "bad", render_wifi_status_value(wifi)),
        ("server", "", "Audiobookshelf", "ok" if abs_ok else "bad",
         "Connected" if abs_ok else render_audiobookshelf_status_value(abs_message)),
    ]
    if bt_ok:
        tiles.append(("bluetooth", "blue", "Bluetooth", "ok", render_bluetooth_status_value(bt_message)))
    tiles_html = "".join(
        f"""
      <div class="status-tile">
        <span class="tile-icon {color}">{web_ui.icon(icon_name)}</span>
        <div><div class="label">{label}</div><div class="value {state}">{value}</div></div>
      </div>"""
        for icon_name, color, label, state, value in tiles
    )
    return f"""
    {render_player_status_value(status, csrf_token)}
    <div class="quick" data-session-only>
      <div class="quick-card">
        <div class="quick-head"><span class="tile-icon night">{web_ui.icon("moon")}</span><strong>Night timer</strong><span class="meta" data-sleep-meta></span></div>
        <div class="chips">
          {render_choice_chip("sleep-choice", "15", "15 min", status.sleep_timer)}
          {render_choice_chip("sleep-choice", "30", "30 min", status.sleep_timer)}
          {render_choice_chip("sleep-choice", "chapter", "Chapter end", status.sleep_timer)}
          {render_choice_chip("sleep-choice", "", "Off", status.sleep_timer)}
        </div>
      </div>
      {render_output_quick_card(status)}
      {render_profile_quick_card(status)}
    </div>
    <h3 class="section-label">Status</h3>
    <div class="status-grid" aria-label="Player status">{tiles_html}
    </div>
    """


def render_choice_chip(group: str, value: str, label: str, selected: str, icon_name: str = "") -> str:
    active = value == selected
    icon_html = web_ui.icon(icon_name) if icon_name else ""
    return (
        f'<button class="chip{" is-active" if active else ""}" type="button" data-{group}="{html.escape(value, quote=True)}" '
        f'aria-pressed="{"true" if active else "false"}">{icon_html}<span>{html.escape(label)}</span></button>'
    )


def render_output_quick_card(status: WebPlayerStatus) -> str:
    if not status.headphones_available:
        return ""
    return f"""
      <div class="quick-card">
        <div class="quick-head"><span class="tile-icon">{web_ui.icon("speaker")}</span><strong>Audio output</strong></div>
        <div class="chips">
          {render_choice_chip("output-choice", "speaker", "Speaker", status.output, "speaker")}
          {render_choice_chip("output-choice", "headphones", "Headphones", status.output, "headphones")}
        </div>
      </div>"""


def render_profile_quick_card(status: WebPlayerStatus) -> str:
    if len(status.profiles) < 2:
        return ""
    chips = "".join(render_choice_chip("profile-choice", name, name, status.profile, "user") for name in status.profiles)
    return f"""
      <div class="quick-card">
        <div class="quick-head"><span class="tile-icon yellow">{web_ui.icon("user")}</span><strong>Who is listening?</strong></div>
        <div class="chips">{chips}</div>
      </div>"""


def render_player_status_value(status: WebPlayerStatus, csrf_token: str = "") -> str:
    volume = min(max(status.volume_percent, 0), 100)
    button_action = "pause" if status.is_playing else "play"
    button_label = "Pause" if status.is_playing else "Play"
    button_icon = web_ui.icon("pause" if status.is_playing else "play")
    has = status.has_session
    title = html.escape(status.title) if has else "Nothing playing"
    hidden_class = "" if has else " hidden"
    idle_hidden = " hidden" if has else ""
    position = min(status.current_time, status.duration) if status.duration > 0 else status.current_time
    progress = (100 * position / status.duration) if status.duration > 0 else 0
    remaining = f"-{format_duration(status.duration - position)}" if status.duration > 0 else ""
    cover = cover_url(status.item_id) if has else ""
    return f"""
    <article class="stage" data-now-playing data-has-session="{"1" if has else "0"}" data-playing="{"1" if status.is_playing else "0"}" aria-label="Currently Playing">
      <div class="stage-backdrop" data-cover-backdrop></div>
      <div class="cover">
        <div class="cover-fallback"><img class="franz-idle" data-standby {'src="/assets/franz/standby.webp" ' if not has else ""}data-src="/assets/franz/standby.webp" alt=""><img class="franz-play" src="/assets/franz/play-dark.png" alt=""></div>
        <img data-cover alt=""{f' data-src="{cover}"' if cover else ""}>
      </div>
      <p class="eyebrow" data-now-playing-chapter>{html.escape(status.chapter) if has else ""}</p>
      <h2 class="stage-title" data-now-playing-title>{title}</h2>
      <p class="stage-author" data-now-playing-author>{html.escape(status.author) if has else ""}</p>
      <p class="stage-hint{idle_hidden}" data-idle-only>Choose a book on the player with the menu knob – it shows up here.</p>
      <div class="progress{hidden_class}" data-session-only>
        <div class="progress-track"><div class="progress-fill" data-progress-fill style="width:{progress:.2f}%"></div></div>
        <div class="progress-times"><span data-time-elapsed>{format_duration(position)}</span><span class="sr-only" data-now-playing-meta>{html.escape(render_time_info(status))}</span><span data-time-remaining>{remaining}</span></div>
      </div>
      <div class="transport{hidden_class}" data-session-only>
        <button class="seek-button" type="button" data-seek="-30" aria-label="Back 30 seconds">{web_ui.icon("back30")}<b>30</b></button>
        <form class="playback-form" data-playback-form method="post" action="/player">
          {render_csrf_input(csrf_token)}
          <input data-playback-action type="hidden" name="action" value="{button_action}">
          <button class="play-button" data-playback-button type="submit" aria-label="{button_label}">{button_icon}</button>
        </form>
        <button class="seek-button" type="button" data-seek="30" aria-label="Forward 30 seconds">{web_ui.icon("fwd30")}<b>30</b></button>
      </div>
      <form class="volume-form{hidden_class}" data-volume-form data-session-only method="post" action="/player">
        {render_csrf_input(csrf_token)}
        <input type="hidden" name="action" value="volume">
        {web_ui.icon("vol-low")}
        <input class="volume-slider" data-volume-slider aria-label="Volume" name="volume" type="range" min="0" max="100" value="{volume}" style="--value:{volume}%">
        <div class="volume-percent" data-volume-percent>{volume}%</div>
      </form>
    </article>"""


def render_listening_card() -> str:
    try:
        summaries = summarize_listening()
    except Exception as error:   # never break the setup page
        print(f"Listening summary failed: {error}")
        summaries = []
    if not summaries:
        return (
            '<div class="group empty"><img class="empty-franz" src="/assets/franz/thinking.png" alt="">'
            "<p>Nothing listened yet.</p></div>"
        )
    blocks = []
    for summary in summaries:
        name = html.escape(summary.name) if summary.name else "Player"
        peak = max([seconds for _, seconds in summary.daily] + [1])
        bars = []
        for index, (day, seconds) in enumerate(summary.daily):
            try:
                weekday = WEEKDAY_SHORT[date.fromisoformat(day).weekday()]
            except ValueError:
                weekday = day[8:10]
            height = max(3, round(100 * seconds / peak)) if seconds > 0 else 3
            today = " is-today" if index == len(summary.daily) - 1 else ""
            bars.append(
                f'<div class="bar{today}" title="{html.escape(day[8:10])}.{html.escape(day[5:7])}. · {format_minutes(seconds)}">'
                f'<i style="height:{height}%;animation-delay:{index * 40}ms"></i><span>{weekday}</span></div>'
            )
        books = "".join(
            f"<li><span>{html.escape(title)}</span><span>{format_minutes(seconds)}</span></li>"
            for title, seconds in summary.top_books[:5]
        )
        books_html = (
            f'<h4 class="section-label" style="margin:18px 0 0">Most played (30 days)</h4><ol class="top-books">{books}</ol>'
            if books else ""
        )
        last = f"last: {html.escape(summary.today_last)}" if summary.today_last else "not yet today"
        blocks.append(
            f"""
    <article class="listen-card">
      <div class="listen-head">
        <span class="avatar" aria-hidden="true">{html.escape(name[:1].upper())}</span>
        <div><h3>{name}</h3><p>{last}</p></div>
      </div>
      <div class="listen-stats">
        <div class="stat"><b>{format_minutes_compact(summary.today_seconds)}</b><span>Today</span></div>
        <div class="stat"><b>{format_minutes_compact(summary.today_evening_seconds)}</b><span>after 8 pm</span></div>
        <div class="stat"><b>{format_minutes_compact(summary.week_seconds)}</b><span>7 days</span></div>
      </div>
      <div class="bars" role="img" aria-label="Last 7 days: {format_minutes(summary.week_seconds)}">{"".join(bars)}</div>
      {books_html}
    </article>"""
        )
    return "".join(blocks)


def render_settings_card(config: AppConfig, csrf_token: str = "") -> str:
    csrf_input = render_csrf_input(csrf_token)
    speed_options = [(f"{speed:g}", f"{speed:g}×") for speed in PLAYBACK_SPEEDS]
    sort_options = [(LIBRARY_SORT_TITLE, "Title"), (LIBRARY_SORT_AUTHOR, "Author"), (LIBRARY_SORT_ADDED, "Newest")]
    brightness_options = [(str(level), f"{level}") for level in DISPLAY_BRIGHTNESS_LEVELS]
    saver_options = [(SCREEN_SAVER_CHAPTER, "Name"), (SCREEN_SAVER_BOOKS, "Books"), (SCREEN_SAVER_CLOCK, "Clock")]

    sleep_row = render_row(
        "moon", "night", "Still listening? check",
        render_toggle("/settings/sleep", config.sleep_timer_enabled, "Still listening? check", csrf_input, " data-reload"),
        "Asks on the display whether anyone is still awake",
    )
    if config.sleep_timer_enabled:
        sleep_row += render_row(
            "moon", "night", "Ask after",
            f'<form class="stepper" method="post" action="/settings/sleep" data-async data-autosave>{csrf_input}'
            f'<input class="field" name="minutes" type="number" inputmode="numeric" min="{MIN_SLEEP_TIMER_MINUTES}" '
            f'max="{MAX_SLEEP_TIMER_MINUTES}" step="1" value="{config.sleep_timer_minutes}" aria-label="Sleep timer minutes">'
            "<span>min</span></form>",
            "minutes of listening",
        )
    headphone_limit = ""
    if config.headphones_enabled:
        options = "".join(
            f'<option value="{value}"{" selected" if value == config.headphone_max_percent else ""}>{value} %</option>'
            for value in HEADPHONE_MAX_PERCENTS
        )
        headphone_limit = render_row(
            "headphones", "blue", "Headphone volume limit",
            render_select_form("/settings/headphones", "max_percent", options, "Headphone volume limit", csrf_input),
        )
    return f"""
    <h3 class="section-label">Playback</h3>
    <div class="group">
      {render_stack_row("speed", "", "Playback speed", render_segmented_form("/settings/playback-speed", "playback_speed", speed_options, f"{config.playback_speed:g}", "Playback speed", csrf_input))}
      {headphone_limit}
      {sleep_row}
    </div>
    <h3 class="section-label">Library</h3>
    <div class="group">
      {render_stack_row("sort", "yellow", "Library order", render_segmented_form("/settings/library-order", "library_sort_mode", sort_options, config.library_sort_mode, "Library order", csrf_input))}
      {render_row("stack", "", "Group series", render_toggle("/settings/group-series", config.group_series, "Group series", csrf_input))}
      {render_row("check", "green", "Hide finished books", render_toggle("/settings/hide-finished", config.hide_finished, "Hide finished books", csrf_input))}
    </div>
    <h3 class="section-label">Display</h3>
    <div class="group">
      {render_stack_row("sun", "yellow", "Display brightness", render_segmented_form("/settings/display-brightness", "display_brightness_percent", brightness_options, str(config.display_brightness_percent), "Display brightness", csrf_input), "%")}
      <div class="row stack">
        <div class="row-head"><span class="tile-icon night">{web_ui.icon("screen")}</span><div class="row-text"><div class="row-title">Screen saver</div></div></div>
        <form method="post" action="/settings/screensaver" data-async data-autosave>
          {csrf_input}
          {render_segmented("screen_saver_mode", saver_options, config.screen_saver_mode, "Screen saver style")}
          <label class="field-label" for="screen_saver_word">Name on the screen saver</label>
          <input class="field" id="screen_saver_word" name="screen_saver_word" maxlength="16" value="{html.escape(config.screen_saver_word, quote=True)}" placeholder="{html.escape(default_screen_saver_word(), quote=True)}" aria-label="Screen saver name">
          <label class="field-label" for="screen_saver_dim">Dim level</label>
          <select class="select" id="screen_saver_dim" name="screen_saver_dim_percent" aria-label="Screen saver dim level">{render_screen_saver_dim_options(config.screen_saver_dim_percent)}</select>
        </form>
      </div>
    </div>
    <h3 class="section-label">Controls</h3>
    <div class="group">
      {render_row("click", "grey", "Control knob click sound", render_toggle("/settings/click", config.control_click_enabled, "Control knob click sound", csrf_input))}
      {render_row("voice", "red", "Spoken navigation", render_toggle("/settings/spoken-navigation", config.spoken_navigation_enabled, "Spoken navigation", csrf_input), "Reads menus aloud for children who cannot read yet")}
    </div>
    """


def render_podcasts_card(config: AppConfig, csrf_token: str = "") -> str:
    rows = [render_podcast_row(index, podcast) for index, podcast in enumerate(config.podcasts)]
    rows.append(render_podcast_row(len(rows), None))
    template = render_podcast_row(0, None).replace('id="podcast_url_0"', "").replace('for="podcast_url_0"', "")
    count = len(config.podcasts)
    meta = f'<span class="badge">{count}</span>' if count else ""
    return f"""
    <h3 class="section-label">Podcasts</h3>
    <div class="group">
      <details class="disclosure">
        <summary><span class="tile-icon red">{web_ui.icon("podcast")}</span><div class="row-text"><div class="row-title">Podcasts</div><div class="row-sub">Show links from Apple Podcasts or RSS</div></div>{meta}<span class="chev">{web_ui.icon("chevron")}</span></summary>
        <form class="podcast-form" method="post" action="/podcasts" data-async data-reload>
          {render_csrf_input(csrf_token)}
          <div data-podcast-rows>
            {"".join(rows)}
          </div>
          <div class="disclosure-body">
            <p class="section-foot" style="margin:0 0 12px">Paste the show link from podcasts.apple.com. RSS feed URLs also work. The player will show each podcast as a title and play the latest episode.</p>
            <div class="btn-row">
              <button class="btn secondary" type="button" data-add-podcast-row>{web_ui.icon("plus")}<span>Add row</span></button>
              <button class="btn" type="submit">Save Podcasts</button>
            </div>
          </div>
        </form>
      </details>
    </div>
    <template id="podcast-row-template">{template.strip()}</template>
    """


def render_podcast_row(index: int, podcast: PodcastConfig | None) -> str:
    podcast = podcast or PodcastConfig(url="")
    metadata = podcast_metadata_label(podcast)
    return """
    <div class="podcast-row">
      <div>
        <label class="sr-only" for="podcast_url_{index}">Podcast URL</label>
        <input class="field" id="podcast_url_{index}" name="podcast_url" type="url" inputmode="url" value="{url}" placeholder="https://podcasts.apple.com/...">
        <div class="podcast-meta">{metadata}</div>
      </div>
      <button class="icon-button" type="button" data-remove-podcast-row aria-label="Remove">{icon}</button>
    </div>
    """.format(
        index=index,
        url=html.escape(podcast.url),
        metadata=html.escape(metadata),
        icon=web_ui.icon("close"),
    )


def render_wifi_card(wifi: WifiStatus, csrf_token: str = "") -> str:
    csrf_input = render_csrf_input(csrf_token)
    if wifi.connected and wifi.ssid and wifi.ssid != SETUP_HOTSPOT_SSID:
        return f"""
    <h3 class="section-label">Wi-Fi</h3>
    <div class="group">
      <details class="disclosure">
        <summary><span class="tile-icon blue">{web_ui.icon("wifi")}</span><div class="row-text"><div class="row-title">{html.escape(wifi.ssid)}</div><div class="row-sub ok">Connected</div></div><span class="chev">{web_ui.icon("chevron")}</span></summary>
        <div class="disclosure-body">
          <p class="section-foot" style="margin:0 0 12px">Forgetting this network will make the device form its own open Wi-Fi network. Connect to <code>{html.escape(SETUP_HOTSPOT_SSID)}</code>, then browse to <code>{html.escape(SETUP_HOTSPOT_URL)}</code>.</p>
          <button class="btn danger" type="button" aria-expanded="false" aria-controls="confirm-forget" data-confirm-trigger="forget">Forget this WiFi network</button>
        </div>
        <div class="confirmation-panel" id="confirm-forget" data-confirm-panel="forget" hidden>
          <strong>Forget {html.escape(wifi.ssid)}?</strong>
          <p>The player leaves this network and opens its own setup network.</p>
          <div class="confirmation-actions">
            <button class="btn secondary" type="button" data-confirm-cancel>Cancel</button>
            <form method="post" action="/wifi/forget">{csrf_input}<button class="btn danger solid" type="submit">Forget</button></form>
          </div>
        </div>
      </details>
    </div>"""
    return f"""
    <h3 class="section-label">Wi-Fi</h3>
    <div class="group">
      <div class="card-body">
        <p>Connect to the open Wi-Fi network <code>{html.escape(SETUP_HOTSPOT_SSID)}</code>, then browse to <code>{html.escape(SETUP_HOTSPOT_URL)}</code>.</p>
        <form method="post" action="/wifi">
          {csrf_input}
          <label class="field-label" for="wifi_ssid">Wi-Fi network name</label>
          <input class="field" id="wifi_ssid" name="wifi_ssid" autocomplete="off" autocapitalize="off" required>
          <label class="field-label" for="wifi_password">Wi-Fi password</label>
          <input class="field" id="wifi_password" name="wifi_password" type="password" autocomplete="current-password">
          <div class="btn-row"><button class="btn" type="submit">Connect to Wi-Fi</button></div>
        </form>
      </div>
    </div>"""


def render_audiobookshelf_card(config: AppConfig, abs_status: tuple[bool, str], server_url: str, csrf_token: str = "") -> str:
    abs_ok, abs_message = abs_status
    state_class = "ok" if abs_ok else "bad"
    open_attr = "" if config.is_ready else " open"
    return f"""
    <h3 class="section-label">Audiobookshelf</h3>
    <div class="group">
      <details class="disclosure"{open_attr}>
        <summary><span class="tile-icon">{web_ui.icon("server")}</span><div class="row-text"><div class="row-title">Audiobookshelf</div><div class="row-sub {state_class}">{audiobookshelf_summary(config, abs_status)}</div></div><span class="chev">{web_ui.icon("chevron")}</span></summary>
        <div class="disclosure-body">
          <p class="section-foot" style="margin:0">The password is sent only to your Audiobookshelf server. This player stores the returned user token.</p>
          <form method="post" action="/login">
            {render_csrf_input(csrf_token)}
            <label class="field-label" for="server_url">Audiobookshelf server URL</label>
            <input class="field" id="server_url" name="server_url" value="{server_url}" placeholder="https://books.example.com" inputmode="url" autocapitalize="off" required>
            <label class="field-label" for="username">Username</label>
            <input class="field" id="username" name="username" autocomplete="username" autocapitalize="off" required>
            <label class="field-label" for="password">Password</label>
            <input class="field" id="password" name="password" type="password" autocomplete="current-password" required>
            <label class="field-label" for="profile_name">Profile name (optional)</label>
            <input class="field" id="profile_name" name="profile_name" placeholder="e.g. a child's name">
            <div class="btn-row"><button class="btn" type="submit">Log In Player</button></div>
          </form>
        </div>
      </details>
    </div>"""


def render_profiles_card(config: AppConfig, csrf_token: str = "") -> str:
    csrf_input = render_csrf_input(csrf_token)
    if not config.profiles:
        return """
    <h3 class="section-label">Profiles</h3>
    <div class="group"><div class="card-body"><p>No profiles yet. Log in above with a profile name to add one, e.g. one Audiobookshelf user per child.</p></div></div>"""
    items = []
    for index, profile in enumerate(config.profiles):
        active = profile.name == config.active_profile
        name = html.escape(profile.name)
        user = html.escape(profile.username)
        action = (
            '<span class="badge ok">Active</span>'
            if active
            else f"""<form method="post" action="/profiles/activate" data-async data-reload>{csrf_input}
              <input type="hidden" name="name" value="{name}">
              <button class="btn secondary small" type="submit">Activate</button></form>"""
        )
        items.append(
            f"""
        <div class="row">
          <span class="avatar" style="width:34px;height:34px;font-size:15px" aria-hidden="true">{html.escape(profile.name[:1].upper())}</span>
          <div class="row-text"><div class="row-title">{name}</div><div class="row-sub">{user}</div></div>
          {action}
          <button class="icon-button" type="button" aria-label="Remove" aria-expanded="false" aria-controls="confirm-profile-{index}" data-confirm-trigger="profile-{index}">{web_ui.icon("reset")}</button>
        </div>
        <div class="confirmation-panel" id="confirm-profile-{index}" data-confirm-panel="profile-{index}" hidden>
          <strong>Remove {name}?</strong>
          <p>The login for this profile is deleted from the player. Listening progress stays on Audiobookshelf.</p>
          <div class="confirmation-actions">
            <button class="btn secondary" type="button" data-confirm-cancel>Cancel</button>
            <form method="post" action="/profiles/remove" data-async data-reload>{csrf_input}
              <input type="hidden" name="name" value="{name}">
              <button class="btn danger solid" type="submit">Remove</button></form>
          </div>
        </div>"""
        )
    return f"""
    <h3 class="section-label">Profiles</h3>
    <div class="group">{"".join(items)}</div>
    <p class="section-foot">With two or more profiles, hold the menu knob for 3 seconds on the player to switch.</p>"""


def render_mqtt_card(config: AppConfig, csrf_token: str = "") -> str:
    checked = " checked" if config.mqtt_enabled else ""
    password_hint = "Saved - leave empty to keep" if config.mqtt_password else ""
    state = (
        f'<div class="row-sub ok">On · {html.escape(config.mqtt_host)}</div>'
        if config.mqtt_enabled and config.mqtt_host
        else '<div class="row-sub">Off</div>'
    )
    return f"""
    <h3 class="section-label">Smart home</h3>
    <div class="group">
      <details class="disclosure">
        <summary><span class="tile-icon blue">{web_ui.icon("home")}</span><div class="row-text"><div class="row-title">Home Assistant (MQTT)</div>{state}</div><span class="chev">{web_ui.icon("chevron")}</span></summary>
        <div class="disclosure-body">
          <p class="section-foot" style="margin:0">The player appears in Home Assistant automatically (MQTT discovery): status, title, chapter, battery, listening time, volume and play/pause.</p>
          <form method="post" action="/settings/mqtt">
            {render_csrf_input(csrf_token)}
            <label class="field-label checkbox-label"><input type="checkbox" name="mqtt_enabled" value="1"{checked}> Enable MQTT</label>
            <label class="field-label" for="mqtt_host">MQTT broker</label>
            <input class="field" id="mqtt_host" name="mqtt_host" value="{html.escape(config.mqtt_host)}" placeholder="homeassistant.local" autocapitalize="off">
            <label class="field-label" for="mqtt_port">Port</label>
            <input class="field" id="mqtt_port" name="mqtt_port" type="number" inputmode="numeric" min="1" max="65535" value="{config.mqtt_port}">
            <label class="field-label" for="mqtt_username">Username</label>
            <input class="field" id="mqtt_username" name="mqtt_username" value="{html.escape(config.mqtt_username)}" autocomplete="off" autocapitalize="off">
            <label class="field-label" for="mqtt_password">Password</label>
            <input class="field" id="mqtt_password" name="mqtt_password" type="password" placeholder="{password_hint}" autocomplete="new-password">
            <div class="btn-row"><button class="btn" type="submit">Save Home Assistant Settings</button></div>
          </form>
        </div>
      </details>
    </div>
    <style>.checkbox-label {{ display: flex; gap: 10px; align-items: center; color: var(--text); font-size: 16px; font-weight: 500; }} .checkbox-label input {{ width: 20px; height: 20px; accent-color: var(--purple); margin: 0; }}</style>"""


def render_bluetooth_card(config: AppConfig, bt_status: tuple[bool, str], csrf_token: str = "") -> str:
    bt_ok, bt_message = bt_status
    sub = render_bluetooth_status_value(bt_message) if config.bluetooth_enabled else "Off"
    return f"""
    <h3 class="section-label">Bluetooth</h3>
    <div class="group">
      {render_row("bluetooth", "blue", "Bluetooth", render_toggle("/settings/bluetooth", config.bluetooth_enabled, "Bluetooth", render_csrf_input(csrf_token)), sub)}
    </div>
    <p class="section-foot">Pair a speaker from the player's menu.</p>"""


def render_system_card(csrf_token: str = "", config: AppConfig | None = None) -> str:
    config = config or AppConfig()
    csrf_input = render_csrf_input(csrf_token)
    version = html.escape(__version__)
    hardware_rows = (
        render_row("screen", "night", "Display", render_select_form(
            "/settings/display", "display_type", render_display_options(config.display_type), "Display", csrf_input,
        ))
        + render_row("speaker", "grey", "Amplifier off when idle",
                     render_toggle("/settings/amp-idle", config.amp_idle_off, "Amplifier off when idle", csrf_input),
                     "SD pin of the amplifier on GPIO 17 (pin 11)")
        + render_row("headphones", "blue", "Headphone socket",
                     render_toggle("/settings/headphones", config.headphones_enabled, "Headphone socket", csrf_input, " data-reload"),
                     "3.5 mm jack of the Raspberry Pi")
    )
    return f"""
    <div class="group">
      <div class="version-hero">
        <img src="/assets/icon-192.png" width="54" height="54" alt="">
        <div style="flex:1;min-width:0">
          <span class="row-sub" style="margin:0">Software Version</span>
          <strong>v{version}</strong>
          <span class="system-update-status" data-system-update-status aria-live="polite">Checking for updates...</span>
        </div>
        <span class="badge" data-update-badge hidden>New</span>
      </div>
      <p class="system-update-description" data-system-update-description hidden></p>
      <div class="update-action">
        <button class="btn yellow" type="button" aria-expanded="false" aria-controls="confirm-update" data-confirm-trigger="update" data-system-update-trigger hidden>{web_ui.icon("download")}<span>Update</span></button>
      </div>
      <div class="confirmation-panel update-confirmation" id="confirm-update" data-confirm-panel="update" hidden>
        <strong>Install <span data-system-update-version>the latest release</span>?</strong>
        <p>Playback will pause and the player controls may be unavailable for a few minutes. Your Wi-Fi, Audiobookshelf login, podcasts, and settings will be kept.</p>
        <div class="confirmation-actions">
          <button class="btn secondary" type="button" data-confirm-cancel>Cancel</button>
          <form method="post" action="/system/update">{csrf_input}<button class="btn" type="submit">Install Update</button></form>
        </div>
      </div>
    </div>
    <h3 class="section-label">Storage</h3>
    <div class="group">
      {render_row("disk", "grey", "Offline storage",
                  f'<form method="post" action="/settings/audio-cache/clear" data-async data-reload>{csrf_input}<button class="btn secondary small" type="submit">Clear</button></form>',
                  html.escape(audio_cache_summary()))}
    </div>
    <h3 class="section-label">Device</h3>
    <div class="group">
      <div class="row">
        <span class="tile-icon grey">{web_ui.icon("power")}</span>
        <div class="row-text"><div class="row-title">Reboot</div><div class="row-sub">Restart the Chapter player without changing its settings.</div></div>
        <button class="btn secondary small" type="button" aria-expanded="false" aria-controls="confirm-reboot" data-confirm-trigger="reboot">Reboot</button>
      </div>
      <div class="confirmation-panel" id="confirm-reboot" data-confirm-panel="reboot" hidden>
        <strong>Are you sure you want to reboot?</strong>
        <p>Playback will stop while the device restarts.</p>
        <div class="confirmation-actions">
          <button class="btn secondary" type="button" data-confirm-cancel>Cancel</button>
          <form method="post" action="/system/reboot">{csrf_input}<button class="btn" type="submit">Reboot</button></form>
        </div>
      </div>
      <details class="disclosure">
        <summary><span class="tile-icon">{web_ui.icon("chip")}</span><div class="row-text"><div class="row-title">Hardware</div><div class="row-sub">Display, amplifier, headphone socket</div></div><span class="chev">{web_ui.icon("chevron")}</span></summary>
        {hardware_rows}
      </details>
      <div class="row">
        <span class="tile-icon red">{web_ui.icon("reset")}</span>
        <div class="row-text"><div class="row-title">Factory reset</div><div class="row-sub">Clear this player and return it to Wi-Fi setup mode.</div></div>
        <button class="btn danger small" type="button" aria-expanded="false" aria-controls="confirm-restore" data-confirm-trigger="restore">Restore</button>
      </div>
      <div class="confirmation-panel" id="confirm-restore" data-confirm-panel="restore" hidden>
        <strong>Are you sure you want to restore the device to default settings?</strong>
        <p>This clears the Audiobookshelf login, listening state, saved podcasts, and all saved Wi-Fi networks, and restores player settings to defaults. This cannot be undone.</p>
        <div class="confirmation-actions">
          <button class="btn secondary" type="button" data-confirm-cancel>Cancel</button>
          <form method="post" action="/system/reset">{csrf_input}<button class="btn danger solid" type="submit">Restore Device</button></form>
        </div>
      </div>
    </div>
    """


def format_minutes_compact(seconds: float) -> str:
    minutes = int(round(max(0.0, seconds) / 60))
    if minutes < 60:
        return f"{minutes} min"
    return f"{minutes // 60}:{minutes % 60:02d} h"


def audiobookshelf_summary(config: AppConfig, abs_status: tuple[bool, str]) -> str:
    abs_ok, abs_message = abs_status
    if not abs_ok:
        return render_audiobookshelf_status_value(abs_message)
    host = urlparse(config.server_url).netloc or config.server_url
    user = config.username or ""
    return html.escape(f"{user} · {host}" if user else host)


def ui_texts_json() -> str:
    texts = {key: i18n.web_text(value) for key, value in web_ui.SCRIPT_TEXTS.items()}
    return script_json(texts)


def script_json(data: object) -> str:
    return json.dumps(data, ensure_ascii=False).replace("</", "<\\/")


def render_time_info(status: WebPlayerStatus) -> str:
    if status.duration <= 0:
        return format_duration(status.current_time)
    return f"{format_duration(status.current_time)} / {format_duration(status.duration)}"


def player_status_payload(status: WebPlayerStatus) -> dict:
    volume = min(max(status.volume_percent, 0), 100)
    state = "Playing" if status.is_playing else "Paused"
    if status.muted or volume <= 0:
        state = "Muted"
    return {
        "hasSession": status.has_session,
        "title": status.title,
        "state": state,
        "timeInfo": render_time_info(status),
        "currentTime": max(0, status.current_time),
        "duration": max(0, status.duration),
        "updatedAt": status.updated_at,
        "isPlaying": status.is_playing,
        "volumePercent": volume,
        "author": status.author,
        "chapter": status.chapter,
        "itemId": status.item_id,
        "coverUrl": cover_url(status.item_id),
        "batteryPercent": status.battery_percent,
        "charging": status.charging,
        "profile": status.profile,
        "profiles": list(status.profiles),
        "output": status.output,
        "headphonesAvailable": status.headphones_available,
        "sleepTimer": status.sleep_timer,
        "sleepRemaining": status.sleep_remaining,
    }


def load_cover(item_id: str) -> tuple[bytes, str] | None:
    """Cover picture of the playing book, fetched from Audiobookshelf once and kept in memory.

    The phone cannot ask Audiobookshelf itself (it has no token), so the player
    passes the picture through.
    """
    if not item_id or not COVER_ID_PATTERN.match(item_id):
        return None
    with _cover_lock:
        cached = _cover_cache.get(item_id)
    if cached is not None:
        return cached
    config = load_config()
    if not config.is_ready:
        return None
    try:
        client = client_from_config(config, AudiobookshelfClient)
        url = client.authenticated_media_url(f"/api/items/{item_id}/cover?width=640&format=jpeg")
        with urllib.request.urlopen(url, timeout=COVER_TIMEOUT_SECONDS) as response:
            body = response.read(4 * 1024 * 1024 + 1)
            content_type = response.headers.get_content_type() or "image/jpeg"
    except Exception as error:      # no cover is never an error for the page
        print(f"Cover for {item_id} not available: {error}")
        return None
    if not body or len(body) > 4 * 1024 * 1024 or not content_type.startswith("image/"):
        return None
    with _cover_lock:
        if len(_cover_cache) >= COVER_CACHE_ITEMS:
            _cover_cache.pop(next(iter(_cover_cache)))
        _cover_cache[item_id] = (body, content_type)
    return body, content_type


def device_display_name() -> str:
    """'franzpro' -> 'Franz Pro', 'franz' -> 'Franz', 'chapter-kids' -> 'Chapter Kids'."""
    name = (socket.gethostname() or "").split(".")[0].strip()
    if not name:
        return "Franz"
    name = name.replace("-", " ").replace("_", " ")
    if " " not in name and len(name) > 3 and name.lower().endswith("pro"):
        name = name[:-3] + " pro"
    return " ".join(part[:1].upper() + part[1:] for part in name.split())


def render_startup_images() -> str:
    """The Franz splash while the installed web app starts on an iPhone (one picture per screen size)."""
    return "\n  ".join(
        f'<link rel="apple-touch-startup-image" href="/assets/franz/splash-{size}.png" '
        f'media="screen and (device-width: {width}px) and (device-height: {height}px) and '
        f'(-webkit-device-pixel-ratio: {ratio}) and (orientation: portrait)">'
        for size, width, height, ratio in IPHONE_SPLASHES
    )


def render_device_badge() -> str:
    """'PRO' pill on a Franz Pro; another host name is shown as it is."""
    name = device_display_name()
    if name.lower().replace(" ", "") == "franzpro":
        return '<span class="pro-badge">PRO</span>'
    if name.lower() == "franz":
        return ""
    return f'<span class="device-name">{html.escape(name)}</span>'


def web_app_manifest() -> dict:
    name = device_display_name()
    return {
        "name": name,
        "short_name": name,
        "description": APP_TITLE,
        "id": "/",
        "start_url": "/",
        "scope": "/",
        "display": "standalone",
        "orientation": "portrait",
        "background_color": SPLASH_BACKGROUND,
        "theme_color": "#120c1d",
        "lang": "de" if i18n.active() else "en",
        "icons": [
            {"src": "/assets/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
            {"src": "/assets/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
            {"src": "/assets/icon-maskable-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
        ],
    }


# Used only where the browser allows it (https or localhost); plain http on the
# home network works without it. Never caches the live page, only offers a
# friendly page while the player is switched off.
SERVICE_WORKER = """const OFFLINE = "chapter-offline-v2";
self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(OFFLINE).then((cache) => cache.addAll(["/assets/franz/sleep-dark.png"])));
  self.skipWaiting();
});
self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));
self.addEventListener("fetch", (event) => {
  if (event.request.mode !== "navigate") return;
  event.respondWith(fetch(event.request).catch(() => new Response(
    '<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1">' +
    '<body style="margin:0;display:grid;place-items:center;min-height:100vh;background:#120c1d;color:#f4effc;' +
    'font:17px -apple-system,system-ui,sans-serif;text-align:center"><div><img src="/assets/franz/sleep-dark.png" width="160" ' +
    'alt=""><p>Der Player ist gerade nicht erreichbar.<br>Ist er eingeschaltet und im WLAN?</p>' +
    '<p><a style="color:#f7c928" href="/">Nochmal versuchen</a></p></div>',
    {headers: {"Content-Type": "text/html; charset=utf-8"}}
  )));
});
"""


def cover_url(item_id: str) -> str:
    if not item_id or not COVER_ID_PATTERN.match(item_id):
        return ""
    return f"/player/cover?id={item_id}"


def player_status_event_signature(payload: dict) -> str:
    important = {
        "hasSession": payload.get("hasSession"),
        "title": payload.get("title"),
        "state": payload.get("state"),
        "isPlaying": payload.get("isPlaying"),
        "volumePercent": payload.get("volumePercent"),
        "duration": payload.get("duration"),
        "chapter": payload.get("chapter"),
        "itemId": payload.get("itemId"),
        "batteryPercent": payload.get("batteryPercent"),
        "charging": payload.get("charging"),
        "profile": payload.get("profile"),
        "output": payload.get("output"),
        "sleepTimer": payload.get("sleepTimer"),
    }
    return json.dumps(important, sort_keys=True, separators=(",", ":"))


def player_status_sse(payload_json: str) -> bytes:
    return f"data: {payload_json}\n\n".encode("utf-8")


def format_duration(seconds: float) -> str:
    seconds = max(0, int(seconds))
    hours = seconds // 3600
    minutes = (seconds % 3600) // 60
    secs = seconds % 60
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def render_wifi_status_value(wifi: WifiStatus) -> str:
    if wifi.connected and wifi.ssid:
        return f"Connected to <strong>{html.escape(wifi.ssid)}</strong>"
    return html.escape(wifi.message or "Unknown")


def render_audiobookshelf_status_value(message: str) -> str:
    prefix = "Logged in to "
    if not message.startswith(prefix):
        return html.escape(message)

    login_target = message[len(prefix) :]
    if " as " in login_target:
        server_url, username = login_target.rsplit(" as ", 1)
        return (
            f"Logged in to <strong>{html.escape(server_url)}</strong> "
            f"as <strong>{html.escape(username)}</strong>"
        )
    return f"Logged in to <strong>{html.escape(login_target)}</strong>"


def render_bluetooth_status_value(message: str) -> str:
    prefix = "Connected to "
    if message.startswith(prefix):
        device_name = message[len(prefix) :]
        return f"Connected to <strong>{html.escape(device_name)}</strong>"
    return html.escape(message)


def login_username(login_data: dict, fallback: str) -> str:
    user = login_data.get("user") or {}
    candidates = [
        user.get("username"),
        user.get("name"),
        user.get("displayName"),
        login_data.get("username"),
        login_data.get("name"),
        login_data.get("displayName"),
        fallback,
    ]
    for candidate in candidates:
        if isinstance(candidate, str) and candidate.strip():
            return candidate.strip()
    return ""


def saved_username(username: str) -> str:
    username = username.strip()
    if username.lower() == "unknown user":
        return ""
    return username


def run_setup_server(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT) -> None:
    server = ThreadingHTTPServer((host, port), SetupHandler)
    server.csrf_token = secrets.token_urlsafe(32)
    print(f"Setup page listening on http://{host}:{port}")
    server.serve_forever()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the Chapter Player for Audiobookshelf setup page.")
    parser.add_argument(
        "--ensure-wifi",
        action="store_true",
        help="Start the setup hotspot if no Wi-Fi connection is active.",
    )
    args = parser.parse_args()
    if not load_config().bluetooth_enabled:
        apply_bluetooth_radio(False)
    if args.ensure_wifi:
        try:
            print(ensure_wifi_or_hotspot(wait_seconds=WIFI_STARTUP_WAIT_SECONDS))
        except WifiError as error:
            print(f"Wi-Fi setup mode could not start: {error}")
        start_home_wifi_retry_worker()
    run_setup_server()


HOME_WIFI_RETRY_SECONDS = 300.0


def start_home_wifi_retry_worker(interval: float = HOME_WIFI_RETRY_SECONDS) -> None:
    """Every few minutes: if the setup hotspot runs unused and a home network is saved, try it again."""
    def run() -> None:
        while True:
            time.sleep(interval)
            try:
                result = retry_home_wifi_from_hotspot()
                if result not in ("not-in-hotspot", "no-saved-network", "hotspot-in-use"):
                    print(f"Home Wi-Fi retry: {result}", flush=True)
            except WifiError as error:
                print(f"Home Wi-Fi retry failed: {error}", flush=True)
            except Exception as error:   # never let this thread die
                print(f"Home Wi-Fi retry error: {error}", flush=True)

    threading.Thread(target=run, daemon=True, name="home-wifi-retry").start()


if __name__ == "__main__":
    main()
