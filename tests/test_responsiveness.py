"""The display loop must never wait for slow things (v0.3.32)."""
import os
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from abs_kids_player import player_control
from abs_kids_player.appliance_io import LongHoldTimer
from abs_kids_player.playback import GStreamerPlayback
from abs_kids_player.wifi import WifiError, nmcli
from tests.test_playback import FakeClient, FakeGst, FakePlaybin


class FakeBus:
    def __init__(self, messages):
        self.messages = list(messages)

    def timed_pop_filtered(self, _timeout, _types):
        return self.messages.pop(0) if self.messages else None


class MessageGst(FakeGst):
    class MessageType:
        EOS = 1
        ERROR = 2


class SlowPlaybin(FakePlaybin):
    """get_state waits like a stream that is slow to start."""

    def __init__(self, messages=(), delay=0.6):
        super().__init__()
        self.bus = FakeBus(messages)
        self.delay = delay

    def get_bus(self):
        return self.bus

    def get_state(self, timeout):
        time.sleep(self.delay)
        return super().get_state(timeout)


def two_track_session():
    return SimpleNamespace(
        id="s", library_item_id="book-1", title="Buch", duration=200,
        tracks=[SimpleNamespace(start_offset=0, duration=100, url="file:///a.mp3"),
                SimpleNamespace(start_offset=100, duration=100, url="file:///b.mp3")],
    )


def playback_with(playbin):
    playback = GStreamerPlayback()
    playback.Gst = MessageGst()
    playback.playbin = playbin
    playback.client = FakeClient()
    playback.session = two_track_session()
    playback.is_playing = True
    return playback


class BackgroundTrackSwitchTest(unittest.TestCase):
    def test_end_of_file_loads_the_next_file_without_blocking(self):
        playbin = SlowPlaybin(messages=[SimpleNamespace(type=1)])
        playback = playback_with(playbin)
        started = time.monotonic()
        playback.poll()
        self.assertLess(time.monotonic() - started, 0.2)          # used to wait 2 x get_state
        self.assertTrue(playback.track_switching)
        self.assertEqual(playback.track_index, 1)
        self.assertEqual(playback.current_time, 100)
        for _ in range(50):
            if not playback.track_switching:
                break
            time.sleep(0.05)
        self.assertFalse(playback.track_switching)
        self.assertEqual(playbin.states[-1], MessageGst.State.PLAYING)

    def test_chapter_jump_to_another_file_does_not_block(self):
        playback = playback_with(SlowPlaybin())
        started = time.monotonic()
        playback.seek_global(150)
        self.assertLess(time.monotonic() - started, 0.2)
        self.assertEqual(playback.track_index, 1)

    def test_resume_after_silent_pause_ignores_old_end_of_file(self):
        playbin = SlowPlaybin(messages=[SimpleNamespace(type=1)], delay=0)
        playback = playback_with(playbin)
        playback.current_time = 42
        with patch("abs_kids_player.playback.time.sleep"):
            playback.pause(sync=False)
            playback.resume(sync=False)
            playback.wait_for_audio()
        self.assertEqual(playbin.bus.messages, [])                 # the stale EOS is gone
        playback.poll()
        self.assertEqual(playback.track_index, 0)                  # no skip to the next file


class CommandFileTest(unittest.TestCase):
    def test_empty_command_file_is_not_rewritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"ABS_KIDS_PLAYER_STATE_DIR": tmp}):
                player_control.queue_web_player_command("pause")
                self.assertEqual([c.action for c in player_control.consume_web_player_commands()], ["pause"])
                path = player_control.commands_path()
                before = path.stat().st_mtime_ns
                time.sleep(0.01)
                for _ in range(20):
                    self.assertEqual(player_control.consume_web_player_commands(), [])
                self.assertEqual(path.stat().st_mtime_ns, before)

    def test_commands_from_parallel_writers_are_not_lost(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"ABS_KIDS_PLAYER_STATE_DIR": tmp}):
                seen = []
                stop = threading.Event()

                def consumer():
                    while not stop.is_set():
                        seen.extend(player_control.consume_web_player_commands())

                thread = threading.Thread(target=consumer)
                thread.start()
                for value in range(60):
                    player_control.queue_web_player_command("volume", value)
                time.sleep(0.2)
                stop.set()
                thread.join()
                seen.extend(player_control.consume_web_player_commands())
                self.assertEqual(sorted(c.value for c in seen), list(range(60)))


class LongHoldTest(unittest.TestCase):
    def test_fires_after_holding_and_not_after_a_short_press(self):
        fired, used = [], []
        timer = LongHoldTimer(lambda: fired.append(1), lambda: used.append(1), seconds=0.1)
        timer.pressed()
        time.sleep(0.03)
        timer.released()
        time.sleep(0.15)
        self.assertEqual(fired, [])
        timer.pressed()
        time.sleep(0.2)
        self.assertEqual((fired, used), ([1], [1]))


class NmcliTimeoutTest(unittest.TestCase):
    def test_hanging_networkmanager_becomes_an_error(self):
        import subprocess

        def hang(_args):
            raise subprocess.TimeoutExpired("nmcli", 5)

        with self.assertRaises(WifiError):
            nmcli(["device", "status"], hang)


if __name__ == "__main__":
    unittest.main()


class EasterEggTest(unittest.TestCase):
    def test_download_keeps_only_real_mp3_files(self):
        import io
        from abs_kids_player import easter_eggs

        class Response(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                self.close()

        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"CHAPTER_AUDIO_CACHE_DIR": tmp + "/audio"}):
                html = lambda request, timeout: Response(b"<html>blocked</html>")
                self.assertIsNone(easter_eggs.download_sound("menu", opener=html))
                mp3 = lambda request, timeout: Response(b"ID3" + b"x" * 100)
                path = easter_eggs.download_sound("volume", opener=mp3)
                self.assertTrue(path.exists())
                self.assertEqual(path.name, "perfect-fart.mp3")

    def test_egg_is_audible_even_when_turned_down(self):
        from abs_kids_player.easter_eggs import egg_volume
        from abs_kids_player.playback import volume_amplitude
        self.assertAlmostEqual(egg_volume(0, True), volume_amplitude(25))
        self.assertAlmostEqual(egg_volume(80, False), volume_amplitude(80))


class MinifiedSeriesTest(unittest.TestCase):
    def test_series_from_minified_series_name(self):
        from abs_kids_player.api import primary_series_from_metadata
        self.assertEqual(primary_series_from_metadata({"seriesName": "Die drei ??? Kids #12"}),
                         ("Die drei ??? Kids", "12"))
        self.assertEqual(primary_series_from_metadata({"seriesName": "Sams #3, Kinderbuch-Klassiker #7"}),
                         ("Sams", "3"))
