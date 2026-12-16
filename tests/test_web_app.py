"""Setup web app (dock layout, phone controls, installable web app)."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from abs_kids_player import i18n, web_ui
from abs_kids_player.config import AppConfig
from abs_kids_player.models import AudioTrack, Book, PlaybackSession
from abs_kids_player.oled_service import (
    PENDING_SLEEP_REQUEST,
    handle_web_player_commands,
    web_status_for_playback,
)
from abs_kids_player.player_control import (
    WebPlayerStatus,
    load_web_player_status,
    queue_web_player_command,
    save_web_player_status,
)
from abs_kids_player.rotary_ui import ApplianceMenu
from abs_kids_player.setup_server import ASSET_DIR as ASSETS
from abs_kids_player.setup_server import (
    SERVICE_WORKER,
    SetupHandler,
    cover_url,
    device_display_name,
    format_minutes_compact,
    load_cover,
    player_status_payload,
    render_listening_card,
)


def make_session() -> PlaybackSession:
    return PlaybackSession(
        id="session-1",
        library_item_id="li_42",
        title="The Hobbit",
        author="J.R.R. Tolkien",
        duration=600,
        current_time=100,
        cover_url="",
        tracks=[AudioTrack(index=1, start_offset=0, duration=600, url="https://example/a.mp3", title="1")],
        chapters=[],
    )


class FakePlayback:
    def __init__(self, session: PlaybackSession | None) -> None:
        self.session = session
        self.current_time = 100.0
        self.is_playing = True
        self.seeks: list[float] = []

    def seek_global(self, current_time: float) -> None:
        self.current_time = max(0.0, current_time)
        self.seeks.append(self.current_time)


def post_handler(body: bytes, fetch: bool = True) -> SetupHandler:
    handler = object.__new__(SetupHandler)
    handler.path = "/player"
    headers = {"Content-Length": str(len(body))}
    if fetch:
        headers["X-Requested-With"] = "fetch"
    handler.headers = headers
    handler.rfile = io.BytesIO(body)
    handler.server = SimpleNamespace(csrf_token="t")
    handler.send_response = Mock()
    handler.send_header = Mock()
    handler.end_headers = Mock()
    handler.wfile = io.BytesIO()
    return handler


class PlayerStatusTest(unittest.TestCase):
    def test_status_file_keeps_cover_id_and_night_timer(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "status.json")
            with patch.dict("os.environ", {"ABS_KIDS_PLAYER_WEB_STATUS_PATH": path}):
                save_web_player_status(WebPlayerStatus(title="X", item_id="li_1", sleep_timer="30", sleep_remaining=900))
                status = load_web_player_status()
                Path(path).write_text(json.dumps({"title": "X", "sleep_timer": "rm -rf"}), encoding="utf-8")
                odd = load_web_player_status()
        self.assertEqual((status.item_id, status.sleep_timer, status.sleep_remaining), ("li_1", "30", 900))
        self.assertEqual(odd.sleep_timer, "")

    def test_payload_carries_everything_the_phone_shows(self) -> None:
        payload = player_status_payload(WebPlayerStatus(
            title="The Hobbit", author="Tolkien", chapter="Chapter 3", item_id="li_42", battery_percent=64,
            charging=True, profile="Mika", profiles=("Mika", "Janne"), output="headphones",
            headphones_available=True, sleep_timer="chapter",
        ))
        self.assertEqual(payload["author"], "Tolkien")
        self.assertEqual(payload["chapter"], "Chapter 3")
        self.assertEqual(payload["coverUrl"], "/player/cover?id=li_42")
        self.assertEqual(payload["batteryPercent"], 64)
        self.assertEqual(payload["profiles"], ["Mika", "Janne"])
        self.assertEqual(payload["sleepTimer"], "chapter")

    def test_cover_url_accepts_only_plain_ids(self) -> None:
        self.assertEqual(cover_url(""), "")
        self.assertEqual(cover_url("../etc/passwd"), "")
        self.assertEqual(cover_url("a b"), "")
        self.assertEqual(cover_url("li_abc-123"), "/player/cover?id=li_abc-123")
        self.assertIsNone(load_cover("../x"))

    def test_web_status_names_the_playing_item(self) -> None:
        playback = FakePlayback(make_session())
        status = web_status_for_playback(playback, 40, False)
        self.assertEqual(status.item_id, "li_42")


class PlayerCommandTest(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.env = patch.dict("os.environ", {"ABS_KIDS_PLAYER_WEB_COMMANDS_PATH": str(Path(self.directory.name) / "c.json")})
        self.env.start()
        PENDING_SLEEP_REQUEST["value"] = None

    def tearDown(self) -> None:
        self.env.stop()
        self.directory.cleanup()
        PENDING_SLEEP_REQUEST["value"] = None

    def test_seek_moves_relative_and_is_limited(self) -> None:
        menu = ApplianceMenu([Book("book-1", "The Hobbit", "Tolkien", 600, "")])
        playback = FakePlayback(make_session())
        queue_web_player_command("seek", 30)
        queue_web_player_command("seek", -5000)
        _, _, changed, _ = handle_web_player_commands(playback, menu, 50, False)
        self.assertTrue(changed)
        self.assertEqual(playback.seeks, [130.0, 0.0])

    def test_seek_without_book_does_nothing(self) -> None:
        menu = ApplianceMenu([])
        playback = FakePlayback(None)
        queue_web_player_command("seek", 30)
        _, _, changed, _ = handle_web_player_commands(playback, menu, 50, False)
        self.assertFalse(changed)

    def test_night_timer_is_handed_to_the_main_loop(self) -> None:
        menu = ApplianceMenu([])
        playback = FakePlayback(make_session())
        queue_web_player_command("sleep_timer", text="chapter")
        handle_web_player_commands(playback, menu, 50, False)
        self.assertEqual(PENDING_SLEEP_REQUEST["value"], "chapter")
        queue_web_player_command("sleep_timer", text="bogus")
        handle_web_player_commands(playback, menu, 50, False)
        self.assertEqual(PENDING_SLEEP_REQUEST["value"], "")


class SetupHandlerTest(unittest.TestCase):
    def dispatch(self, body: bytes, config: AppConfig | None = None) -> tuple[SetupHandler, list]:
        handler = post_handler(body)
        queued = []
        with (
            patch("abs_kids_player.setup_server.queue_web_player_command", lambda *a, **k: queued.append((a, k))),
            patch("abs_kids_player.setup_server.load_config", return_value=config or AppConfig()),
        ):
            handler.do_POST()
        return handler, queued

    def test_phone_controls_queue_commands(self) -> None:
        cases = [
            (b"action=seek&seconds=-30", (("seek", -30), {})),
            (b"action=seek&seconds=99999", (("seek", 600), {})),
            (b"action=sleep_timer&choice=15", (("sleep_timer",), {"text": "15"})),
            (b"action=sleep_timer&choice=", (("sleep_timer",), {"text": ""})),
            (b"action=output&output=headphones", (("set_output",), {"text": "headphones"})),
        ]
        for body, expected in cases:
            with self.subTest(body=body):
                handler, queued = self.dispatch(body + b"&csrf_token=t")
                self.assertEqual(queued, [expected])
                handler.send_response.assert_called_once_with(204)

    def test_profile_switch_accepts_only_known_profiles(self) -> None:
        config = AppConfig(profiles=(SimpleNamespace(name="Mika"),))
        _, queued = self.dispatch(b"action=profile&name=Mika&csrf_token=t", config)
        self.assertEqual(queued, [(("switch_profile",), {"text": "Mika"})])
        handler = post_handler(b"action=profile&name=Evil&csrf_token=t")
        handler.send_page = Mock()
        with (
            patch("abs_kids_player.setup_server.queue_web_player_command") as queue_command,
            patch("abs_kids_player.setup_server.load_config", return_value=config),
        ):
            handler.do_POST()
        queue_command.assert_not_called()
        handler.send_page.assert_called_once()

    def test_kept_alive_connection_reads_each_request_body(self) -> None:
        handler, queued = self.dispatch(b"action=seek&seconds=30&csrf_token=t")
        second = b"action=sleep_timer&choice=30&csrf_token=t"
        handler.headers = {"Content-Length": str(len(second)), "X-Requested-With": "fetch"}
        handler.rfile = io.BytesIO(second)
        with patch("abs_kids_player.setup_server.queue_web_player_command", lambda *a, **k: queued.append((a, k))):
            handler.do_POST()
        self.assertEqual(queued[-1], (("sleep_timer",), {"text": "30"}))

    def test_settings_saved_in_the_background_answer_without_redirect(self) -> None:
        handler = post_handler(b"")
        handler.redirect_home()
        handler.send_response.assert_called_once_with(204)
        plain = post_handler(b"", fetch=False)
        plain.redirect_home()
        plain.send_response.assert_called_once_with(303)

    def test_manifest_icons_and_service_worker_are_served(self) -> None:
        for path, content_type in (
            ("/manifest.webmanifest", "application/manifest+json; charset=utf-8"),
            ("/assets/icon-512.png", "image/png"),
            ("/apple-touch-icon.png", "image/png"),
            ("/sw.js", "text/javascript; charset=utf-8"),
        ):
            with self.subTest(path=path):
                handler = post_handler(b"")
                handler.path = path
                handler.do_GET()
                handler.send_response.assert_called_once_with(200)
                handler.send_header.assert_any_call("Content-Type", content_type)
        self.assertIn('event.request.mode !== "navigate"', SERVICE_WORKER)

    def test_franz_pictures_are_served_and_paths_are_checked(self) -> None:
        handler = post_handler(b"")
        handler.path = "/assets/franz/sleep-dark.png"
        handler.do_GET()
        handler.send_response.assert_called_once_with(200)
        handler.send_header.assert_any_call("Content-Type", "image/png")
        for path in ("/assets/franz/../config.png", "/assets/franz/Sleep.png", "/assets/franz/a/b.png"):
            with self.subTest(path=path):
                odd = post_handler(b"")
                odd.path = path
                odd.send_static = Mock()
                odd.send_page = Mock()
                odd.send_error = Mock()
                odd.do_GET()
                odd.send_static.assert_not_called()

    def test_standby_animation_and_start_screens(self) -> None:
        from abs_kids_player.setup_server import IPHONE_SPLASHES, render_player_status_value, render_startup_images

        handler = post_handler(b"")
        handler.path = "/assets/franz/standby.webp"
        handler.do_GET()
        handler.send_header.assert_any_call("Content-Type", "image/webp")
        idle = render_player_status_value(WebPlayerStatus())
        playing = render_player_status_value(WebPlayerStatus(title="X", duration=10))
        self.assertIn('data-standby src="/assets/franz/standby.webp"', idle)
        self.assertNotIn('data-standby src=', playing)        # only loaded when nothing plays
        links = render_startup_images()
        self.assertEqual(links.count('rel="apple-touch-startup-image"'), len(IPHONE_SPLASHES))
        for size, _width, _height, _ratio in IPHONE_SPLASHES:
            self.assertTrue((ASSETS / "franz" / f"splash-{size}.png").is_file(), size)

    def test_device_badge(self) -> None:
        from abs_kids_player.setup_server import render_device_badge

        for hostname, expected in (("franzpro", "PRO"), ("franz", ""), ("kinderzimmer", "Kinderzimmer")):
            with patch("abs_kids_player.setup_server.socket.gethostname", return_value=hostname):
                self.assertIn(expected, render_device_badge())
        with patch("abs_kids_player.setup_server.socket.gethostname", return_value="franz"):
            self.assertEqual(render_device_badge(), "")

    def test_missing_cover_is_a_quiet_404(self) -> None:
        handler = post_handler(b"")
        handler.path = "/player/cover?id=li_1"
        with patch("abs_kids_player.setup_server.load_cover", return_value=None):
            handler.do_GET()
        handler.send_response.assert_called_once_with(404)

    def test_cover_is_passed_through(self) -> None:
        handler = post_handler(b"")
        handler.path = "/player/cover?id=li_1"
        with patch("abs_kids_player.setup_server.load_cover", return_value=(b"\xff\xd8jpeg", "image/jpeg")):
            handler.do_GET()
        handler.send_response.assert_called_once_with(200)
        self.assertEqual(handler.wfile.getvalue(), b"\xff\xd8jpeg")


class LookTest(unittest.TestCase):
    def test_device_name_reads_like_the_device(self) -> None:
        for hostname, expected in (("franzpro", "Franz Pro"), ("franz", "Franz"), ("chapter-kids", "Chapter Kids")):
            with patch("abs_kids_player.setup_server.socket.gethostname", return_value=hostname):
                self.assertEqual(device_display_name(), expected)

    def test_compact_minutes_fit_a_tile(self) -> None:
        self.assertEqual(format_minutes_compact(480), "8 min")
        self.assertEqual(format_minutes_compact(77 * 60), "1:17 h")

    def test_listening_card_draws_a_week_of_bars(self) -> None:
        summary = SimpleNamespace(
            name="Mika", today_seconds=600, today_last="19:40", today_evening_seconds=0, week_seconds=3600,
            daily=[(f"2026-12-{day:02d}", day * 60.0) for day in range(9, 16)],
            top_books=[("Das Sams", 1200.0)],
        )
        with patch("abs_kids_player.setup_server.summarize_listening", return_value=[summary]):
            html = render_listening_card()
        self.assertEqual(html.count('<div class="bar"') + html.count('<div class="bar is-today"'), 7)
        self.assertIn('class="bar is-today"', html)
        self.assertIn("<span>Tue</span>", html)        # 15 Dec 2026
        self.assertIn("Das Sams", html)

    def test_script_texts_are_translated(self) -> None:
        with patch.dict("os.environ", {"CHAPTER_LANGUAGE": "de"}):
            for english in set(web_ui.SCRIPT_TEXTS.values()) - {"Pause"}:
                with self.subTest(text=english):
                    self.assertNotEqual(i18n.web_text(english), english)

    def test_dock_labels_are_translated(self) -> None:
        with patch.dict("os.environ", {"CHAPTER_LANGUAGE": "de"}):
            self.assertEqual(
                [i18n.web_text(label) for label in ("Now", "Listening", "Options", "Connect", "System")],
                ["Jetzt", "Hörzeit", "Optionen", "Verbindung", "System"],
            )


if __name__ == "__main__":
    unittest.main()
