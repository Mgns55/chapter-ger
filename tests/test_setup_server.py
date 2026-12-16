from __future__ import annotations

import io
import re
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from abs_kids_player import __version__
from abs_kids_player.config import (
    LIBRARY_SORT_AUTHOR,
    LIBRARY_SORT_TITLE,
    SCREEN_SAVER_BOOKS,
    AppConfig,
    PodcastConfig,
)
from abs_kids_player.bluetooth_audio import BluetoothDevice
from abs_kids_player.player_control import WebPlayerStatus
from abs_kids_player import web_ui
from abs_kids_player.setup_server import (
    ASSET_DIR,
    PAGE,
    MAX_POST_BODY_BYTES,
    SYSTEM_ACTION_DELAY_SECONDS,
    WIFI_CHANGE_DELAY_SECONDS,
    audiobookshelf_status,
    bluetooth_status,
    login_and_refresh_player,
    login_username,
    player_status_event_signature,
    player_status_payload,
    player_status_sse,
    render_health_page,
    render_podcasts_card,
    render_player_status_value,
    render_system_card,
    render_settings_card,
    render_status_panel,
    render_wifi_card,
    restore_device_defaults,
    schedule_software_update,
    schedule_system_reboot,
    schedule_system_reset,
    schedule_wifi_forget,
    save_click_setting,
    save_library_sort_setting,
    save_playback_speed_setting,
    save_podcast_settings,
    save_screen_saver_setting,
    save_sleep_timer_setting,
    save_spoken_navigation_setting,
    saved_username,
    SetupHandler,
    web_app_manifest,
)
from abs_kids_player.wifi import SETUP_HOTSPOT_SSID, WifiStatus


class FakeAudiobookshelfClient:
    token = "token"
    refresh_token = "refresh-token"

    def __init__(self, _server_url: str, _token: str) -> None:
        pass

    @classmethod
    def login(cls, _server_url: str, _username: str, _password: str):
        return cls(_server_url, cls.token), {"user": {"username": "chapter"}}

    def choose_library_id(self, _library_id: str = "") -> str:
        return "library-1"

    def get_current_user(self) -> dict:
        return {"user": {"username": "chapter"}}


class SetupServerTest(unittest.TestCase):
    def test_health_page_shows_wifi_and_audiobookshelf_success(self) -> None:
        html = render_health_page(
            WifiStatus(connected=True, ssid="Chapter WiFi"),
            (True, "Logged in to https://books.example.com as chapter"),
        )

        self.assertNotIn("Setup Server", html)
        self.assertIn("Connected to <strong>Chapter WiFi</strong>", html)
        self.assertIn("Logged in to <strong>https://books.example.com</strong> as <strong>chapter</strong>", html)
        self.assertIn(f"<strong>v{__version__}</strong>", html)

    def test_health_page_shows_failures(self) -> None:
        html = render_health_page(
            WifiStatus(connected=False, message="Not connected"),
            (False, "Not configured"),
        )

        self.assertIn("Not connected", html)
        self.assertIn("Not configured", html)

    def test_status_panel_shows_same_status_on_main_page(self) -> None:
        html = render_status_panel(
            WifiStatus(connected=True, ssid="Chapter WiFi"),
            (True, "Logged in to https://books.example.com as chapter"),
            WebPlayerStatus(title="The Hobbit", current_time=60, duration=300, is_playing=True, volume_percent=45),
            (True, "Connected to Playroom Speaker"),
        )

        self.assertNotIn("Setup Server", html)
        self.assertIn("Connected to <strong>Chapter WiFi</strong>", html)
        self.assertIn(">Connected</div>", html)
        self.assertIn("Bluetooth", html)
        self.assertIn("Connected to <strong>Playroom Speaker</strong>", html)
        self.assertNotIn("Software Version", html)
        self.assertIn('aria-label="Currently Playing"', html)
        self.assertIn("The Hobbit", html)
        self.assertIn("data-now-playing-title", html)
        self.assertIn("data-now-playing-meta", html)
        self.assertIn("data-playback-form", html)
        self.assertIn("data-playback-action", html)
        self.assertIn("data-playback-button", html)
        self.assertIn('name="action" value="pause"', html)
        self.assertNotIn('name="action" value="play"', html)
        self.assertIn('aria-label="Pause"', html)
        self.assertIn('data-volume-percent>45%</div>', html)
        self.assertIn('data-volume-slider', html)
        self.assertIn('name="volume" type="range"', html)
        self.assertIn('data-seek="-30"', html)
        self.assertIn('data-seek="30"', html)
        self.assertIn('data-sleep-choice="chapter"', html)
        self.assertIn('style="width:20.00%"', html)

    def test_page_is_an_installable_web_app(self) -> None:
        self.assertIn('<link rel="manifest" href="/manifest.webmanifest">', PAGE)
        self.assertIn('<link rel="apple-touch-icon" href="/assets/apple-touch-icon.png">', PAGE)
        self.assertIn('name="apple-mobile-web-app-capable" content="yes"', PAGE)
        self.assertIn("viewport-fit=cover", PAGE)
        manifest = web_app_manifest()
        self.assertEqual(manifest["display"], "standalone")
        self.assertEqual(manifest["start_url"], "/")
        purposes = {icon["purpose"] for icon in manifest["icons"]}
        self.assertEqual(purposes, {"any", "maskable"})
        for icon in manifest["icons"]:
            path = ASSET_DIR / icon["src"].rsplit("/", 1)[1]
            self.assertTrue(path.read_bytes().startswith(b"\x89PNG"), path)

    def test_saved_login_does_not_add_redundant_page_message(self) -> None:
        handler = object.__new__(SetupHandler)
        handler.send_response = Mock()
        handler.send_header = Mock()
        handler.end_headers = Mock()
        handler.wfile = io.BytesIO()
        config = AppConfig(server_url="https://books.example.com", token="token", username="chapter")

        with (
            patch("abs_kids_player.setup_server.load_config", return_value=config),
            patch(
                "abs_kids_player.setup_server.wifi_status",
                return_value=WifiStatus(connected=True, ssid="Chapter WiFi"),
            ),
            patch(
                "abs_kids_player.setup_server.audiobookshelf_status",
                return_value=(True, "Logged in to https://books.example.com as chapter"),
            ),
            patch("abs_kids_player.setup_server.load_web_player_status", return_value=WebPlayerStatus()),
            patch("abs_kids_player.setup_server.bluetooth_status", return_value=(False, "Not connected")),
        ):
            handler.send_page()

        page = handler.wfile.getvalue().decode("utf-8")
        self.assertNotIn("This player already has an Audiobookshelf login saved.", page)
        self.assertIn("chapter · books.example.com", page)
        self.assertNotIn('class="notice', page)

    def test_status_panel_hides_bluetooth_tile_without_device(self) -> None:
        html = render_status_panel(
            WifiStatus(connected=True, ssid="Chapter WiFi"),
            (True, "Logged in to https://books.example.com as chapter"),
        )

        self.assertNotIn(">Bluetooth<", html)
        self.assertIn(">Audiobookshelf<", html)

    def test_bluetooth_status_reports_connected_device_name(self) -> None:
        with patch(
            "abs_kids_player.setup_server.connected_bluetooth_audio_device",
            return_value=BluetoothDevice("AA:BB:CC:DD:EE:FF", "Playroom Speaker"),
        ):
            self.assertEqual(bluetooth_status(), (True, "Connected to Playroom Speaker"))

    def test_bluetooth_status_reports_not_connected(self) -> None:
        with patch("abs_kids_player.setup_server.connected_bluetooth_audio_device", return_value=None):
            self.assertEqual(bluetooth_status(), (False, "Not connected"))

    def test_player_status_value_shows_nothing_playing_without_session(self) -> None:
        html = render_player_status_value(WebPlayerStatus())

        self.assertIn("Nothing playing", html)
        self.assertIn('data-has-session="0"', html)
        self.assertIn('class="transport hidden"', html)
        self.assertIn('class="volume-form hidden"', html)
        self.assertIn('action="/player"', html)
        self.assertIn("Choose a book on the player", html)

    def test_player_status_value_shows_play_button_when_paused(self) -> None:
        html = render_player_status_value(
            WebPlayerStatus(title="The Hobbit", current_time=60, duration=300, is_playing=False, volume_percent=45)
        )

        self.assertIn('name="action" value="play"', html)
        self.assertIn('aria-label="Play"', html)
        self.assertIn('data-icon="play"', html)
        self.assertNotIn('name="action" value="pause"', html)

    def test_player_status_payload_reports_contextual_button_state(self) -> None:
        payload = player_status_payload(
            WebPlayerStatus(title="The Hobbit", current_time=60, duration=300, is_playing=False, volume_percent=45)
        )

        self.assertTrue(payload["hasSession"])
        self.assertEqual(payload["title"], "The Hobbit")
        self.assertEqual(payload["state"], "Paused")
        self.assertEqual(payload["timeInfo"], "1:00 / 5:00")
        self.assertEqual(payload["currentTime"], 60)
        self.assertEqual(payload["duration"], 300)
        self.assertIn("updatedAt", payload)
        self.assertFalse(payload["isPlaying"])
        self.assertEqual(payload["volumePercent"], 45)

    def test_player_status_sse_formats_status_event(self) -> None:
        event = player_status_sse('{"isPlaying":true}')

        self.assertEqual(event, b'data: {"isPlaying":true}\n\n')

    def test_setup_handler_uses_http11_for_sse(self) -> None:
        from abs_kids_player.setup_server import SetupHandler

        self.assertEqual(SetupHandler.protocol_version, "HTTP/1.1")
        self.assertEqual(SetupHandler.server_version, f"ChapterPlayer/{__version__}")

    def test_player_status_event_signature_ignores_live_time_only(self) -> None:
        paused = player_status_payload(
            WebPlayerStatus(title="The Hobbit", current_time=60, duration=300, is_playing=False, volume_percent=45)
        )
        later = dict(paused)
        later["currentTime"] = 61
        later["updatedAt"] = paused["updatedAt"] + 1
        playing = dict(paused)
        playing["isPlaying"] = True
        playing["state"] = "Playing"

        self.assertEqual(player_status_event_signature(paused), player_status_event_signature(later))
        self.assertNotEqual(player_status_event_signature(paused), player_status_event_signature(playing))

    def test_settings_card_toggles_control_click_sound(self) -> None:
        enabled = render_settings_card(AppConfig(control_click_enabled=True))
        disabled = render_settings_card(AppConfig(control_click_enabled=False))

        self.assertIn('class="section-label">Playback</h3>', enabled)
        self.assertIn('class="row-title">Control knob click sound</div>', enabled)
        click = enabled.split('action="/settings/click"', 1)[1].split("</form>", 1)[0]
        self.assertIn('class="toggle-button is-on"', click)
        self.assertIn('aria-pressed="true"', click)
        self.assertIn('name="enabled" value="0"', click)
        self.assertIn("data-async", enabled.split('action="/settings/click"', 1)[1][:20])
        click_off = disabled.split('action="/settings/click"', 1)[1].split("</form>", 1)[0]
        self.assertIn('class="toggle-button"', click_off)
        self.assertIn('aria-pressed="false"', click_off)
        self.assertIn('name="enabled" value="1"', click_off)
        self.assertIn('class="row-title">Spoken navigation</div>', enabled)
        self.assertIn('action="/settings/spoken-navigation"', enabled)
        self.assertIn('action="/settings/library-order" data-async data-autosave', enabled)
        self.assertIn('name="library_sort_mode" value="title" checked', enabled)
        author_order = render_settings_card(AppConfig(library_sort_mode=LIBRARY_SORT_AUTHOR))
        self.assertIn('name="library_sort_mode" value="author" checked', author_order)
        self.assertIn('action="/settings/playback-speed"', enabled)
        self.assertIn('name="playback_speed" value="1" checked', enabled)
        faster_playback = render_settings_card(AppConfig(playback_speed=1.5))
        self.assertIn('name="playback_speed" value="1.5" checked', faster_playback)
        self.assertIn('name="playback_speed" value="2">', faster_playback)
        self.assertIn('class="row-title">Screen saver</div>', enabled)
        self.assertIn('action="/settings/screensaver"', enabled)
        self.assertIn('aria-label="Screen saver dim level"', enabled)

    def test_save_click_setting_preserves_login_config(self) -> None:
        podcasts = [PodcastConfig(url="https://podcasts.apple.com/us/podcast/example/id123", title="Example")]
        config = AppConfig(
            server_url="https://books.example.com",
            token="token",
            library_id="library-1",
            username="chapter",
            control_click_enabled=True,
            screen_saver_mode=SCREEN_SAVER_BOOKS,
            podcasts=podcasts,
        )

        with (
            patch("abs_kids_player.setup_server.load_config", return_value=config),
            patch("abs_kids_player.setup_server.save_config") as save_config,
        ):
            updated = save_click_setting(False)

        self.assertEqual(updated.server_url, config.server_url)
        self.assertEqual(updated.token, config.token)
        self.assertEqual(updated.library_id, config.library_id)
        self.assertEqual(updated.username, config.username)
        self.assertFalse(updated.control_click_enabled)
        self.assertEqual(updated.screen_saver_mode, SCREEN_SAVER_BOOKS)
        self.assertEqual(updated.podcasts, podcasts)
        save_config.assert_called_once_with(updated)

    def test_save_spoken_navigation_setting_preserves_other_config(self) -> None:
        config = AppConfig(
            server_url="https://books.example.com",
            token="token",
            username="chapter",
            control_click_enabled=False,
        )

        with (
            patch("abs_kids_player.setup_server.load_config", return_value=config),
            patch("abs_kids_player.setup_server.save_config") as save_config,
        ):
            updated = save_spoken_navigation_setting(True)

        self.assertTrue(updated.spoken_navigation_enabled)
        self.assertFalse(updated.control_click_enabled)
        self.assertEqual(updated.server_url, config.server_url)
        save_config.assert_called_once_with(updated)

    def test_save_library_sort_setting_preserves_config_and_resorts_player(self) -> None:
        config = AppConfig(
            server_url="https://books.example.com",
            token="token",
            username="chapter",
            library_sort_mode=LIBRARY_SORT_TITLE,
        )

        with (
            patch("abs_kids_player.setup_server.load_config", return_value=config),
            patch("abs_kids_player.setup_server.save_config") as save_config,
            patch("abs_kids_player.setup_server.queue_web_player_command") as queue_command,
        ):
            updated = save_library_sort_setting(LIBRARY_SORT_AUTHOR)

        self.assertEqual(updated.library_sort_mode, LIBRARY_SORT_AUTHOR)
        self.assertEqual(updated.server_url, config.server_url)
        self.assertEqual(updated.token, config.token)
        save_config.assert_called_once_with(updated)
        queue_command.assert_called_once_with("resort_library")

    def test_save_screen_saver_setting_preserves_login_config(self) -> None:
        podcasts = [PodcastConfig(url="https://podcasts.apple.com/us/podcast/example/id123", title="Example")]
        config = AppConfig(
            server_url="https://books.example.com",
            token="token",
            library_id="library-1",
            username="chapter",
            control_click_enabled=False,
            screen_saver_dim_percent=25,
            podcasts=podcasts,
        )

        with (
            patch("abs_kids_player.setup_server.load_config", return_value=config),
            patch("abs_kids_player.setup_server.save_config") as save_config,
        ):
            updated = save_screen_saver_setting(SCREEN_SAVER_BOOKS, 10)

        self.assertEqual(updated.server_url, config.server_url)
        self.assertEqual(updated.token, config.token)
        self.assertEqual(updated.library_id, config.library_id)
        self.assertEqual(updated.username, config.username)
        self.assertFalse(updated.control_click_enabled)
        self.assertEqual(updated.screen_saver_mode, SCREEN_SAVER_BOOKS)
        self.assertEqual(updated.screen_saver_dim_percent, 10)
        self.assertEqual(updated.podcasts, podcasts)
        save_config.assert_called_once_with(updated)

    def test_save_playback_speed_setting_preserves_other_config(self) -> None:
        config = AppConfig(
            server_url="https://books.example.com",
            token="token",
            username="chapter",
            playback_speed=1.0,
        )

        with (
            patch("abs_kids_player.setup_server.load_config", return_value=config),
            patch("abs_kids_player.setup_server.save_config") as save_config,
        ):
            updated = save_playback_speed_setting("1.5")

        self.assertEqual(updated.playback_speed, 1.5)
        self.assertEqual(updated.server_url, config.server_url)
        self.assertEqual(updated.token, config.token)
        save_config.assert_called_once_with(updated)

    def test_save_sleep_timer_setting_preserves_other_config(self) -> None:
        config = AppConfig(
            server_url="https://books.example.com",
            token="token",
            username="chapter",
            screen_saver_mode=SCREEN_SAVER_BOOKS,
            sleep_timer_enabled=False,
            sleep_timer_minutes=30,
        )

        with (
            patch("abs_kids_player.setup_server.load_config", return_value=config),
            patch("abs_kids_player.setup_server.save_config") as save_config,
        ):
            enabled = save_sleep_timer_setting(enabled=True)
            updated = save_sleep_timer_setting(minutes=45)

        self.assertTrue(enabled.sleep_timer_enabled)
        self.assertEqual(enabled.sleep_timer_minutes, 30)
        self.assertFalse(updated.sleep_timer_enabled)
        self.assertEqual(updated.sleep_timer_minutes, 45)
        self.assertEqual(updated.server_url, config.server_url)
        self.assertEqual(updated.screen_saver_mode, SCREEN_SAVER_BOOKS)
        self.assertEqual(save_config.call_count, 2)

    def test_podcasts_card_shows_saved_podcasts_and_apple_instruction(self) -> None:
        html = render_podcasts_card(
            AppConfig(
                podcasts=[
                    PodcastConfig(
                        url="https://podcasts.apple.com/us/podcast/yoto-daily/id1635154611",
                        title="Yoto Daily",
                        author="Yoto",
                    )
                ]
            )
        )

        self.assertIn('class="section-label">Podcasts</h3>', html)
        self.assertIn('id="podcast-row-template"', html)
        self.assertIn("Paste the show link from podcasts.apple.com", html)
        self.assertIn('action="/podcasts"', html)
        self.assertIn('name="podcast_url"', html)
        self.assertIn("Yoto Daily by Yoto", html)
        self.assertIn("Add row", html)
        self.assertIn("Save Podcasts", html)

    def test_save_podcast_settings_resolves_urls_preserves_login_and_refreshes_library(self) -> None:
        config = AppConfig(
            server_url="https://books.example.com",
            token="token",
            library_id="library-1",
            username="chapter",
            podcasts=[],
        )
        resolved = PodcastConfig(
            url="https://podcasts.apple.com/us/podcast/example/id123",
            title="Example",
            author="Parent",
            feed_url="https://feeds.example.com/example.xml",
            book_id="podcast:apple:123",
        )

        with (
            patch("abs_kids_player.setup_server.load_config", return_value=config),
            patch("abs_kids_player.setup_server.resolve_podcast_config", return_value=resolved) as resolve_podcast,
            patch("abs_kids_player.setup_server.save_config") as save_config,
            patch("abs_kids_player.setup_server.queue_web_player_command") as queue_command,
        ):
            updated = save_podcast_settings(
                [
                    "",
                    "https://podcasts.apple.com/us/podcast/example/id123",
                    "https://podcasts.apple.com/us/podcast/example/id123",
                ]
            )

        resolve_podcast.assert_called_once_with("https://podcasts.apple.com/us/podcast/example/id123")
        self.assertEqual(updated.server_url, config.server_url)
        self.assertEqual(updated.username, config.username)
        self.assertEqual(updated.podcasts, [resolved])
        save_config.assert_called_once_with(updated)
        queue_command.assert_called_once_with("refresh_library")

    def test_click_setting_post_redirects_home_after_save(self) -> None:
        body = b"enabled=0"
        handler = object.__new__(SetupHandler)
        handler.headers = {"Content-Length": str(len(body))}
        handler.rfile = io.BytesIO(body)
        handler.redirect_home = Mock()

        with patch("abs_kids_player.setup_server.save_click_setting") as save_setting:
            handler.handle_click_setting_post()

        save_setting.assert_called_once_with(False)
        handler.redirect_home.assert_called_once_with()

    def test_spoken_navigation_setting_post_redirects_home_after_save(self) -> None:
        body = b"enabled=1"
        handler = object.__new__(SetupHandler)
        handler.headers = {"Content-Length": str(len(body))}
        handler.rfile = io.BytesIO(body)
        handler.redirect_home = Mock()

        with patch("abs_kids_player.setup_server.save_spoken_navigation_setting") as save_setting:
            handler.handle_spoken_navigation_setting_post()

        save_setting.assert_called_once_with(True)
        handler.redirect_home.assert_called_once_with()

    def test_library_sort_setting_post_redirects_home_after_save(self) -> None:
        body = b"library_sort_mode=author"
        handler = object.__new__(SetupHandler)
        handler.headers = {"Content-Length": str(len(body))}
        handler.rfile = io.BytesIO(body)
        handler.redirect_home = Mock()

        with patch("abs_kids_player.setup_server.save_library_sort_setting") as save_setting:
            handler.handle_library_sort_setting_post()

        save_setting.assert_called_once_with(LIBRARY_SORT_AUTHOR)
        handler.redirect_home.assert_called_once_with()

    def test_screen_saver_setting_post_redirects_home_after_save(self) -> None:
        body = b"screen_saver_mode=books&screen_saver_dim_percent=10"
        handler = object.__new__(SetupHandler)
        handler.headers = {"Content-Length": str(len(body))}
        handler.rfile = io.BytesIO(body)
        handler.redirect_home = Mock()

        with patch("abs_kids_player.setup_server.save_screen_saver_setting") as save_setting:
            handler.handle_screen_saver_setting_post()

        save_setting.assert_called_once_with(SCREEN_SAVER_BOOKS, 10)
        handler.redirect_home.assert_called_once_with()

    def test_playback_speed_setting_post_redirects_home_after_save(self) -> None:
        body = b"playback_speed=2"
        handler = object.__new__(SetupHandler)
        handler.headers = {"Content-Length": str(len(body))}
        handler.rfile = io.BytesIO(body)
        handler.redirect_home = Mock()

        with patch("abs_kids_player.setup_server.save_playback_speed_setting") as save_setting:
            handler.handle_playback_speed_setting_post()

        save_setting.assert_called_once_with("2")
        handler.redirect_home.assert_called_once_with()

    def test_sleep_timer_toggle_post_redirects_home_after_save(self) -> None:
        body = b"enabled=1"
        handler = object.__new__(SetupHandler)
        handler.headers = {"Content-Length": str(len(body))}
        handler.rfile = io.BytesIO(body)
        handler.redirect_home = Mock()

        with patch("abs_kids_player.setup_server.save_sleep_timer_setting") as save_setting:
            handler.handle_sleep_setting_post()

        save_setting.assert_called_once_with(enabled=True)
        handler.redirect_home.assert_called_once_with()

    def test_sleep_timer_minutes_post_redirects_home_after_save(self) -> None:
        body = b"minutes=45"
        handler = object.__new__(SetupHandler)
        handler.headers = {"Content-Length": str(len(body))}
        handler.rfile = io.BytesIO(body)
        handler.redirect_home = Mock()

        with patch("abs_kids_player.setup_server.save_sleep_timer_setting") as save_setting:
            handler.handle_sleep_setting_post()

        save_setting.assert_called_once_with(minutes=45)
        handler.redirect_home.assert_called_once_with()

    def test_podcasts_post_redirects_home_after_save(self) -> None:
        body = b"podcast_url=https%3A%2F%2Fpodcasts.apple.com%2Fus%2Fpodcast%2Fexample%2Fid123"
        handler = object.__new__(SetupHandler)
        handler.headers = {"Content-Length": str(len(body))}
        handler.rfile = io.BytesIO(body)
        handler.redirect_home = Mock()

        with patch("abs_kids_player.setup_server.save_podcast_settings") as save_podcasts:
            handler.handle_podcasts_post()

        save_podcasts.assert_called_once_with(["https://podcasts.apple.com/us/podcast/example/id123"])
        handler.redirect_home.assert_called_once_with()

    def test_system_reboot_post_responds_before_scheduling_reboot(self) -> None:
        handler = object.__new__(SetupHandler)
        handler.send_page = Mock()

        with patch("abs_kids_player.setup_server.schedule_system_reboot") as schedule_reboot:
            handler.handle_system_reboot_post()

        handler.send_page.assert_called_once()
        schedule_reboot.assert_called_once_with()

    def test_system_update_post_pauses_playback_and_schedules_update(self) -> None:
        handler = object.__new__(SetupHandler)
        handler.send_page = Mock()

        with (
            patch("abs_kids_player.setup_server.queue_web_player_command") as queue_command,
            patch("abs_kids_player.setup_server.save_update_state") as save_state,
            patch("abs_kids_player.setup_server.schedule_software_update") as schedule_update,
        ):
            handler.handle_system_update_post()

        queue_command.assert_called_once_with("pause")
        state = save_state.call_args.args[0]
        self.assertEqual(state.phase, "installing")
        self.assertEqual(state.message, "Preparing the software update.")
        self.assertGreater(state.updated_at, 0)
        handler.send_page.assert_called_once()
        schedule_update.assert_called_once_with()

    def test_system_update_status_get_returns_json_payload(self) -> None:
        handler = object.__new__(SetupHandler)
        handler.send_json = Mock()

        with patch(
            "abs_kids_player.setup_server.update_status_payload",
            return_value={"phase": "current", "updateAvailable": False},
        ) as status_payload:
            handler.send_system_update_status_json()

        status_payload.assert_called_once_with()
        handler.send_json.assert_called_once_with(
            {"phase": "current", "updateAvailable": False}
        )

    def test_system_reset_post_restores_defaults_and_schedules_setup_mode(self) -> None:
        handler = object.__new__(SetupHandler)
        handler.send_page = Mock()

        with (
            patch("abs_kids_player.setup_server.restore_device_defaults") as restore_defaults,
            patch("abs_kids_player.setup_server.schedule_system_reset") as schedule_reset,
        ):
            handler.handle_system_reset_post()

        restore_defaults.assert_called_once_with()
        handler.send_page.assert_called_once()
        schedule_reset.assert_called_once_with()

    def test_redirect_home_sends_empty_303_response(self) -> None:
        handler = object.__new__(SetupHandler)
        handler.send_response = Mock()
        handler.send_header = Mock()
        handler.end_headers = Mock()

        handler.redirect_home()

        handler.send_response.assert_called_once_with(303)
        handler.send_header.assert_any_call("Location", "/")
        handler.send_header.assert_any_call("Content-Length", "0")
        handler.end_headers.assert_called_once_with()

    def test_audiobookshelf_form_does_not_show_library_id(self) -> None:
        self.assertNotIn("Library ID", PAGE)
        self.assertNotIn("library_id", PAGE)

    def test_admin_page_groups_controls_into_accessible_tabs(self) -> None:
        self.assertIn("<title>Franz und Franz Pro</title>", PAGE)
        self.assertIn('<h1 class="sr-only">Franz und Franz Pro</h1>', PAGE)
        self.assertIn('class="app-brand"', PAGE)
        self.assertIn('<img src="/assets/franz/logo.png" alt="Franz"', PAGE)
        self.assertIn('<source srcset="/assets/franz/logo-dark.png" media="(prefers-color-scheme: dark)">', PAGE)
        self.assertIn('<link rel="icon" type="image/png" sizes="64x64" href="/assets/favicon-64.png">', PAGE)
        self.assertIn("Franz - Made with 🤍 in Wuppertal", PAGE)
        self.assertNotIn("border-radius: 24px;\n  background: var(--glass)", web_ui.STYLES)   # no floating pill
        self.assertIn("left: 0; right: 0; bottom: 0;", web_ui.STYLES)
        self.assertNotIn("Administration", PAGE)
        self.assertIn('<nav class="dock" role="tablist"', PAGE)
        for tab_name in ("overview", "listening", "settings", "connections", "system"):
            self.assertIn(f'data-tab-target="{tab_name}"', PAGE)
            self.assertIn(f'data-tab-panel="{tab_name}"', PAGE)
        self.assertNotIn('data-tab-target="reset"', PAGE)
        self.assertIn('aria-selected="true"', PAGE)
        script = web_ui.SCRIPT
        self.assertIn('window.localStorage.setItem(tabStorageKey, tabName)', script)
        self.assertIn('window.localStorage.getItem(tabStorageKey)', script)
        self.assertIn('event.key === "ArrowRight"', script)
        self.assertIn('event.key === "ArrowLeft"', script)

    def test_rendered_admin_page_protects_every_post_form_with_csrf_token(self) -> None:
        handler = object.__new__(SetupHandler)
        handler.server = SimpleNamespace(csrf_token="test-csrf-token")
        handler.send_response = Mock()
        handler.send_header = Mock()
        handler.end_headers = Mock()
        handler.wfile = io.BytesIO()

        with (
            patch("abs_kids_player.setup_server.load_config", return_value=AppConfig()),
            patch(
                "abs_kids_player.setup_server.wifi_status",
                return_value=WifiStatus(connected=True, ssid="Chapter WiFi"),
            ),
            patch("abs_kids_player.setup_server.audiobookshelf_status", return_value=(False, "Not configured")),
            patch("abs_kids_player.setup_server.load_web_player_status", return_value=WebPlayerStatus()),
            patch("abs_kids_player.setup_server.bluetooth_status", return_value=(False, "Not connected")),
        ):
            handler.send_page()

        page = handler.wfile.getvalue().decode("utf-8")
        forms = re.findall(r'<form\b[^>]*method="post"[^>]*>(.*?)</form>', page, flags=re.DOTALL)
        self.assertGreater(len(forms), 0)
        for form in forms:
            self.assertIn('name="csrf_token" value="test-csrf-token"', form)
        self.assertIn('meta name="chapter-csrf-token" content="test-csrf-token"', page)
        self.assertIn('fields["csrf_token"] = csrfToken', page)

    def test_post_dispatch_accepts_valid_csrf_token(self) -> None:
        body = b"csrf_token=test-csrf-token"
        handler = object.__new__(SetupHandler)
        handler.path = "/system/reset"
        handler.headers = {"Content-Length": str(len(body))}
        handler.rfile = io.BytesIO(body)
        handler.server = SimpleNamespace(csrf_token="test-csrf-token")
        handler.handle_system_reset_post = Mock()
        handler.send_csrf_error = Mock()

        handler.do_POST()

        handler.handle_system_reset_post.assert_called_once_with()
        handler.send_csrf_error.assert_not_called()

    def test_post_dispatch_rejects_missing_or_invalid_csrf_token(self) -> None:
        for body in (b"", b"csrf_token=wrong-token"):
            with self.subTest(body=body):
                handler = object.__new__(SetupHandler)
                handler.path = "/system/reset"
                handler.headers = {"Content-Length": str(len(body))}
                handler.rfile = io.BytesIO(body)
                handler.server = SimpleNamespace(csrf_token="test-csrf-token")
                handler.handle_system_reset_post = Mock()
                handler.send_csrf_error = Mock()

                handler.do_POST()

                handler.handle_system_reset_post.assert_not_called()
                handler.send_csrf_error.assert_called_once_with()

    def test_post_body_size_is_limited_before_reading(self) -> None:
        handler = object.__new__(SetupHandler)
        handler.headers = {"Content-Length": str(MAX_POST_BODY_BYTES + 1)}
        handler.rfile = io.BytesIO()
        handler.send_request_error = Mock()

        self.assertIsNone(handler.post_fields())

        handler.send_request_error.assert_called_once_with(413, "Request is too large.")

    def test_system_card_shows_version_and_uses_in_page_confirmations(self) -> None:
        html = render_system_card()

        self.assertIn("Software Version", html)
        self.assertIn(f"<strong>v{__version__}</strong>", html)
        self.assertIn('data-system-update-status', html)
        self.assertIn('data-system-update-description', html)
        self.assertIn('data-confirm-trigger="update"', html)
        self.assertIn('data-confirm-panel="update" hidden', html)
        self.assertIn('action="/system/update"', html)
        self.assertIn("Factory reset", html)
        self.assertIn('data-confirm-trigger="reboot"', html)
        self.assertIn('data-confirm-panel="reboot" hidden', html)
        self.assertIn("Are you sure you want to reboot?", html)
        self.assertIn('action="/system/reboot"', html)
        self.assertIn('data-confirm-trigger="restore"', html)
        self.assertIn('data-confirm-panel="restore" hidden', html)
        self.assertIn("Are you sure you want to restore the device to default settings?", html)
        self.assertIn('action="/system/reset"', html)
        self.assertIn('action="/settings/display"', html)
        self.assertIn('action="/settings/amp-idle"', html)
        script = web_ui.SCRIPT
        self.assertNotIn("window.confirm", script)
        self.assertIn('fetch("/system/update/status"', script)
        self.assertIn("refreshSystemUpdateStatus()", script)
        self.assertIn("softwareUpdateWasInstalling = true", script)
        self.assertIn('statusText.textContent = "Finishing update..."', script)
        self.assertIn("softwareUpdateWasInstalling ? 2000", script)
        self.assertIn('window.location.replace("/")', script)
        self.assertIn('description.hidden = !description.textContent.trim()', script)

    def test_logo_asset_is_served_as_cached_png(self) -> None:
        handler = object.__new__(SetupHandler)
        handler.send_response = Mock()
        handler.send_header = Mock()
        handler.end_headers = Mock()
        handler.wfile = io.BytesIO()

        handler.send_logo_png()

        body = handler.wfile.getvalue()
        self.assertTrue(body.startswith(b"\x89PNG\r\n\x1a\n"))
        handler.send_response.assert_called_once_with(200)
        handler.send_header.assert_any_call("Content-Type", "image/png")
        handler.send_header.assert_any_call("Cache-Control", "public, max-age=86400")
        handler.send_header.assert_any_call("Content-Length", str(len(body)))
        handler.end_headers.assert_called_once_with()

    def test_admin_page_uses_sse_with_polling_fallback(self) -> None:
        script = web_ui.SCRIPT
        self.assertIn('new EventSource("/player/events")', script)
        self.assertIn("source.onmessage", script)
        self.assertNotIn("http-equiv=\"refresh\"", PAGE)
        self.assertIn("fallbackPollTimer = window.setInterval(refreshPlayerStatus, 1500)", script)
        self.assertIn("pendingPlaybackAction", script)
        self.assertIn('"X-Requested-With": "fetch"', script)

    def test_wifi_card_shows_forget_button_when_connected_to_home_wifi(self) -> None:
        html = render_wifi_card(WifiStatus(connected=True, ssid="Chapter WiFi"))

        self.assertIn(">Chapter WiFi</div>", html)
        self.assertIn("open Wi-Fi network", html)
        self.assertIn("Forget this WiFi network", html)
        self.assertIn('data-confirm-panel="forget" hidden', html)
        self.assertIn('action="/wifi/forget"', html)
        self.assertNotIn("password", html.lower())
        self.assertNotIn('action="/wifi"', html)

    def test_wifi_card_shows_setup_form_when_on_setup_hotspot(self) -> None:
        html = render_wifi_card(WifiStatus(connected=True, ssid=SETUP_HOTSPOT_SSID))

        self.assertIn("open Wi-Fi network", html)
        self.assertIn("Connect to Wi-Fi", html)
        self.assertIn('action="/wifi"', html)
        self.assertNotIn("Forget this WiFi network", html)

    def test_wifi_forget_is_scheduled_after_five_second_response_window(self) -> None:
        timers = []

        class FakeTimer:
            def __init__(self, delay: float, callback) -> None:
                self.delay = delay
                self.callback = callback
                self.daemon = False
                self.started = False
                timers.append(self)

            def start(self) -> None:
                self.started = True

        with patch("abs_kids_player.setup_server.threading.Timer", FakeTimer):
            schedule_wifi_forget()

        self.assertEqual(len(timers), 1)
        self.assertEqual(timers[0].delay, WIFI_CHANGE_DELAY_SECONDS)
        self.assertTrue(timers[0].daemon)
        self.assertTrue(timers[0].started)

    def test_system_reboot_is_scheduled_after_response_window(self) -> None:
        timers = []
        commands = []

        class FakeTimer:
            def __init__(self, delay: float, callback) -> None:
                self.delay = delay
                self.callback = callback
                self.daemon = False
                timers.append(self)

            def start(self) -> None:
                pass

        with patch("abs_kids_player.setup_server.threading.Timer", FakeTimer):
            schedule_system_reboot(runner=lambda command: commands.append(command))

        self.assertEqual(timers[0].delay, SYSTEM_ACTION_DELAY_SECONDS)
        self.assertTrue(timers[0].daemon)
        timers[0].callback()
        self.assertEqual(commands, [["systemctl", "reboot"]])

    def test_software_update_is_started_after_response_window(self) -> None:
        timers = []
        commands = []

        class FakeTimer:
            def __init__(self, delay: float, callback) -> None:
                self.delay = delay
                self.callback = callback
                self.daemon = False
                timers.append(self)

            def start(self) -> None:
                pass

        wait_for_display = Mock(return_value=True)
        with patch("abs_kids_player.setup_server.threading.Timer", FakeTimer):
            schedule_software_update(
                runner=lambda command: commands.append(command),
                display_ready_waiter=wait_for_display,
            )

        self.assertEqual(timers[0].delay, SYSTEM_ACTION_DELAY_SECONDS)
        self.assertTrue(timers[0].daemon)
        timers[0].callback()
        wait_for_display.assert_called_once_with()
        self.assertEqual(
            commands,
            [["systemctl", "start", "--no-block", "audiobookshelf-player-update.service"]],
        )

    def test_system_reset_is_scheduled_after_response_window(self) -> None:
        timers = []

        class FakeTimer:
            def __init__(self, delay: float, callback) -> None:
                self.delay = delay
                self.callback = callback
                self.daemon = False
                timers.append(self)

            def start(self) -> None:
                pass

        with (
            patch("abs_kids_player.setup_server.threading.Timer", FakeTimer),
            patch(
                "abs_kids_player.setup_server.forget_all_wifi_connections_and_start_hotspot"
            ) as forget_wifi,
        ):
            schedule_system_reset()
            timers[0].callback()

        self.assertEqual(timers[0].delay, WIFI_CHANGE_DELAY_SECONDS)
        self.assertTrue(timers[0].daemon)
        forget_wifi.assert_called_once_with()

    def test_restore_device_defaults_clears_player_data_and_refreshes_library(self) -> None:
        with (
            patch("abs_kids_player.setup_server.save_config") as save_config,
            patch("abs_kids_player.setup_server.clear_cached_books") as clear_cache,
            patch("abs_kids_player.setup_server.clear_last_playback") as clear_playback,
            patch("abs_kids_player.setup_server.queue_web_player_command") as queue_command,
        ):
            config = restore_device_defaults()

        self.assertFalse(config.is_ready)
        self.assertTrue(config.control_click_enabled)
        self.assertFalse(config.sleep_timer_enabled)
        save_config.assert_called_once_with(config)
        clear_cache.assert_called_once_with()
        clear_playback.assert_called_once_with()
        queue_command.assert_called_once_with("refresh_library")

    def test_login_username_prefers_server_response(self) -> None:
        self.assertEqual(login_username({"user": {"username": "chapter"}}, "fallback"), "chapter")
        self.assertEqual(login_username({"user": {}}, "fallback"), "fallback")

    def test_login_and_refresh_player_saves_new_user_library_and_queues_refresh(self) -> None:
        with (
            patch(
                "abs_kids_player.setup_server.load_config",
                return_value=AppConfig(control_click_enabled=False, screen_saver_mode=SCREEN_SAVER_BOOKS),
            ),
            patch("abs_kids_player.setup_server.AudiobookshelfClient", FakeAudiobookshelfClient),
            patch("abs_kids_player.setup_server.save_config") as save_config,
            patch("abs_kids_player.setup_server.queue_web_player_command") as queue_command,
        ):
            config = login_and_refresh_player("https://books.example.com", "chapter", "password")

        self.assertEqual(config.server_url, "https://books.example.com")
        self.assertEqual(config.refresh_token, "refresh-token")
        self.assertEqual(config.library_id, "library-1")
        self.assertEqual(config.username, "chapter")
        self.assertFalse(config.control_click_enabled)
        self.assertEqual(config.screen_saver_mode, SCREEN_SAVER_BOOKS)
        save_config.assert_called_once_with(config)
        self.assertEqual(
            [call.args for call in queue_command.call_args_list],
            [("pause",), ("refresh_library",)],
        )

    def test_saved_username_treats_unknown_user_as_missing(self) -> None:
        self.assertEqual(saved_username("unknown user"), "")
        self.assertEqual(saved_username(" chapter "), "chapter")

    def test_audiobookshelf_status_recovers_missing_username(self) -> None:
        config = AppConfig(server_url="https://books.example.com", token="token", library_id="library-1")

        with (
            patch("abs_kids_player.setup_server.load_config", return_value=config),
            patch("abs_kids_player.setup_server.AudiobookshelfClient", FakeAudiobookshelfClient),
            patch("abs_kids_player.setup_server.save_config") as save_config,
        ):
            ok, message = audiobookshelf_status()

        self.assertTrue(ok)
        self.assertEqual(message, "Logged in to https://books.example.com as chapter")
        saved = save_config.call_args.args[0]
        self.assertEqual(saved.username, "chapter")


if __name__ == "__main__":
    unittest.main()
