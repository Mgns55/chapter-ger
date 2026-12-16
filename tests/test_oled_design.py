"""Franz OLED design: pictures instead of words, covers, faces, boot splash."""

from __future__ import annotations

import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw

from abs_kids_player import appliance_io, boot_splash, oled_art
from abs_kids_player.rotary_ui import (
    ApplianceMenu,
    BluetoothMenuFrame,
    ChapterConfirmFrame,
    HomeFrame,
    PlayingFrame,
    ProfileMenuFrame,
    ResumeChoiceFrame,
    ScreenSaverFrame,
    SleepConfirmFrame,
    SplashFrame,
    StartupResumeFrame,
    TwoLineFrame,
    VolumeFrame,
)


def jpeg(colour=(200, 120, 40), size=(300, 300)) -> bytes:
    buffer = io.BytesIO()
    image = Image.new("RGB", size, colour)
    ImageDraw.Draw(image).ellipse((60, 60, 240, 240), fill=(250, 230, 120))
    image.save(buffer, "JPEG")
    return buffer.getvalue()


def display(covers=None, battery=None):
    shown = object.__new__(appliance_io.Sh1122Display)
    shown.image = Image.new("L", (256, 64), 0)
    shown.draw = ImageDraw.Draw(shown.image)
    shown.flush = lambda: None
    shown.battery = battery
    shown.covers = covers
    shown.font_screen_saver = None
    shown.font_top = None
    return shown


def lit(image, box, threshold: int = 40) -> int:
    return sum(1 for value in image.crop(box).tobytes() if value > threshold)


class CoverCacheTest(unittest.TestCase):
    def test_cover_becomes_sixteen_grey_levels_and_is_kept_on_disk(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            fetched = []
            cache = oled_art.CoverCache(Path(directory), fetch=lambda url: fetched.append(url) or jpeg(),
                                        start_thread=False)
            self.assertIsNone(cache.get("li_1", "https://abs.example/api/items/li_1/cover?token=t"))
            self.assertTrue(cache.work_once())
            picture = cache.get("li_1", "")
            self.assertEqual(picture.size, (60, 60))
            self.assertTrue(set(picture.tobytes()) <= {level * 17 for level in range(16)})
            self.assertEqual(cache.generation, 1)
            self.assertIn("width=128", fetched[0])
            self.assertIn("token=t", fetched[0])
            again = oled_art.CoverCache(Path(directory), fetch=lambda url: self.fail("fetched twice"),
                                        start_thread=False)
            self.assertIsNotNone(again.get("li_1", "https://abs.example/api/items/li_1/cover"))

    def test_failed_cover_is_not_asked_for_again_at_once(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            calls = []

            def broken(url):
                calls.append(url)
                raise OSError("offline")

            cache = oled_art.CoverCache(Path(directory), fetch=broken, start_thread=False)
            cache.get("li_1", "https://x/cover.jpg")
            cache.work_once()
            cache.get("li_1", "https://x/cover.jpg")
            self.assertFalse(cache.work_once())
            self.assertEqual(len(calls), 1)

    def test_prefetch_skips_covers_already_on_the_card(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            Image.new("L", (60, 60)).save(Path(directory) / "li_1.png")
            cache = oled_art.CoverCache(Path(directory), fetch=lambda url: jpeg(), start_thread=False)
            cache.prefetch([("li_1", "https://x/1"), ("li_2", "https://x/2"), ("", "https://x/3")])
            self.assertTrue(cache.work_once())
            self.assertFalse(cache.work_once())

    def test_only_audiobookshelf_covers_are_asked_small(self) -> None:
        self.assertEqual(oled_art.sized_cover_url("https://pod.example/art.jpg"), "https://pod.example/art.jpg")
        url = oled_art.sized_cover_url("https://abs/api/items/a/cover?token=x&width=900")
        self.assertIn("width=128", url)
        self.assertNotIn("width=900", url)

    def test_odd_book_ids_make_safe_file_names(self) -> None:
        self.assertEqual(oled_art.CoverCache.file_name("../../etc/x"), ".._.._etc_x.png")


class ScreensTest(unittest.TestCase):
    def test_every_screen_draws_without_error(self) -> None:
        frames = [
            SplashFrame("chapter"),
            HomeFrame("Das Sams – Eine Woche voller Samstage", "Paul Maar", series_position="3"),
            HomeFrame("Die drei ??? Kids", "Ulf Blanck", series_count=24),
            HomeFrame("Back", "", is_back=True, series_position="Die drei ??? Kids"),
            HomeFrame("Mikado", "NDR", is_podcast=True, section_letter="M", section_letter_fill=200),
            PlayingFrame("Kapitel 4: Die Spur im Sand", "-44:25", ("Home", "Prev", "Pause", "Next", "Timer"), 2, progress=.3),
            PlayingFrame("Kapitel 4", "-1:00", ("Home", "Prev", "Play", "Next", "21 min"), 4, progress=1.0),
            PlayingFrame("Kapitel 4", "-1:00", ("Home", "Prev", "Play", "Next", "Ch. end"), 0),
            VolumeFrame(0), VolumeFrame(55), VolumeFrame(100, muted=True),
            ResumeChoiceFrame("Das Sams", 1, ("Home", "Continue", "Start over")),
            StartupResumeFrame("Das Sams", 0),
            ChapterConfirmFrame("next", 0), ChapterConfirmFrame("previous", 1),
            SleepConfirmFrame(30), SleepConfirmFrame(0),
            ProfileMenuFrame("30 min", 2, 5, title="Sleep timer", options=("Back", "15 min", "30 min", "End of chapter", "Timer off"),
                             kinds=("back", "15", "30", "chapter", "off"), active_index=2),
            ProfileMenuFrame("Janne", 2, 3, options=("Back", "Mika", "Janne"), kinds=("back", "profile", "profile")),
            ProfileMenuFrame("Janne", 0, 1),
            BluetoothMenuFrame(True, 2),
            TwoLineFrame("Battery low", "Please charge"), TwoLineFrame("Loading", ""),
            TwoLineFrame("Headphones", "Speaker off"), TwoLineFrame("Setup address", "http://10.42.0.1"),
            ScreenSaverFrame(0, mode="clock", clock_text="19:42"),
        ]
        for frame in frames:
            with self.subTest(frame=type(frame).__name__):
                shown = display(battery=(12, False))
                shown.show(frame)
                self.assertGreater(lit(shown.image, (0, 0, 256, 64), threshold=0), 30)

    def test_playing_shows_symbols_not_words(self) -> None:
        shown = display()
        frame = PlayingFrame("Kapitel 4", "-44:25", ("Home", "Prev", "Pause", "Next", "Timer"), 2, progress=.5)
        with patch.object(appliance_io, "oled_safe_text", side_effect=lambda text: text) as text:
            shown.show(frame)
        drawn = {call.args[0] for call in text.call_args_list}
        self.assertFalse({"Home", "Prev", "Next", "Pause"} & drawn)
        # the chosen button is a light pill in the lower right part
        self.assertGreater(lit(shown.image, (72 + 2 * 36, 35, 72 + 3 * 36, 62)), 300)

    def test_cover_appears_once_it_is_fetched(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            cache = oled_art.CoverCache(Path(directory), fetch=lambda url: jpeg(), start_thread=False)
            shown = display(covers=cache)
            frame = HomeFrame("Das Sams", "Paul Maar", cover_key="b1", cover_url="https://x/1.jpg")
            shown.show(frame)
            before = shown.image.crop((2, 2, 62, 62)).tobytes()
            cache.work_once()
            shown.show(frame)                     # same frame, but a new cover: drawn again
            self.assertNotEqual(before, shown.image.crop((2, 2, 62, 62)).tobytes())

    def test_battery_shows_only_when_low_or_charging(self) -> None:
        corner = (180, 0, 256, 20)
        full = display(battery=(80, False))
        full.show(TwoLineFrame("Setup address", "x"))
        low = display(battery=(15, False))
        low.show(TwoLineFrame("Setup address", "x"))
        self.assertEqual(lit(full.image, corner), 0)
        self.assertGreater(lit(low.image, corner), 10)

    def test_sleep_menu_marks_the_running_timer(self) -> None:
        menu = ApplianceMenu([])
        menu.set_sleep_timer_state("30", "21 min")
        menu.open_sleep_timer_menu()
        frame = menu.render()
        self.assertEqual(frame.options[frame.active_index], "30 min")
        self.assertEqual(frame.kinds[0], "back")

    def test_letter_bar_glides_and_fades(self) -> None:
        from abs_kids_player.models import Book
        from abs_kids_player.rotary_ui import ruler_index

        books = [Book(f"b{index}", title, "Autor", 100, "") for index, title in
                 enumerate(["Anton", "Bibi", "Conni", "Emil", "Ärger im Zoo", "Zorro", "3 Freunde"])]
        menu = ApplianceMenu(books)
        menu.group_series = False
        self.assertFalse(menu.animating)
        menu.rotate_nav(1)
        frame = menu.render()
        self.assertEqual(frame.ruler_position, ruler_index(frame.section_letter))    # appears at its letter
        self.assertTrue(menu.animating)                                             # fading in
        for _ in range(10):
            menu.tick_section_letter(1 / 30)
        start = menu.ruler_position
        menu.rotate_nav(1)
        target = ruler_index(menu.section_letter)
        menu.tick_section_letter(1 / 30)
        between = menu.ruler_position
        self.assertTrue(min(start, target) < between < max(start, target))           # on its way
        self.assertTrue(menu.animating)
        for _ in range(15):                                   # half a second: arrived, still within the hold
            menu.tick_section_letter(1 / 30)
        self.assertEqual(menu.ruler_position, target)
        self.assertFalse(menu.animating)                                            # holding still
        menu.tick_section_letter(1.5)
        self.assertEqual(menu.render().ruler_position, -1.0)                        # gone again
        self.assertEqual(ruler_index("Ä"), ruler_index("A"))
        self.assertEqual(ruler_index("#"), 0)

    def test_timer_button_text(self) -> None:
        self.assertEqual(appliance_io.timer_label("Timer"), "")
        self.assertEqual(appliance_io.timer_label("21 min"), "21")


class MascotTest(unittest.TestCase):
    def test_every_mood_has_oled_and_web_pictures(self) -> None:
        web = oled_art.ASSET_DIR / "franz"
        for mood in oled_art.MOODS:
            with self.subTest(mood=mood):
                picture = Image.open(oled_art.FACE_DIR / f"franz-{mood}.png")
                self.assertEqual(picture.size, (70, oled_art.FACE_HEIGHT))
                self.assertTrue(set(picture.convert("L").tobytes()) <= {level * 17 for level in range(16)})
                for name in (f"{mood}.png", f"{mood}-dark.png"):
                    self.assertEqual(Image.open(web / name).convert("RGBA").getchannel("A").getextrema()[0], 0)

    def test_logo_and_icons_are_there(self) -> None:
        self.assertEqual(oled_art.logo().height, 56)
        self.assertLessEqual(oled_art.logo().width + 44, 256)          # room for the PRO pill
        for name, size in (("icon-192.png", 192), ("icon-512.png", 512), ("icon-maskable-512.png", 512),
                           ("apple-touch-icon.png", 180), ("favicon-64.png", 64)):
            self.assertEqual(Image.open(oled_art.ASSET_DIR / name).size, (size, size), name)
        corner = Image.open(oled_art.ASSET_DIR / "apple-touch-icon.png").convert("RGB").getpixel((1, 1))
        self.assertLess(min(corner), 230)                                # full bleed: no white corners for iOS
        self.assertEqual(Image.open(oled_art.ASSET_DIR / "icon-512.png").getchannel("A").getpixel((0, 0)), 0)

    def test_easter_eggs_make_faces(self) -> None:
        from abs_kids_player.oled_service import EASTER_EGG_FRAMES

        self.assertEqual(appliance_io.TWO_LINE_MOODS[EASTER_EGG_FRAMES["menu"].top], "angry")
        self.assertEqual(appliance_io.TWO_LINE_MOODS[EASTER_EGG_FRAMES["volume"].top], "surprised")
        for mood in appliance_io.TWO_LINE_MOODS.values():
            if mood not in ("battery", "headphones", "speaker"):
                self.assertIn(mood, oled_art.MOODS)

    def test_fonts_ship_with_their_licences(self) -> None:
        for name in ("Andika-Bold.ttf", "Andika-Regular.ttf", "JetBrainsMono-SemiBold.ttf",
                     "OFL-andika.txt", "OFL-jetbrainsmono.txt"):
            self.assertTrue((oled_art.FONT_DIR / name).is_file(), name)


class BootSplashTest(unittest.TestCase):
    def test_pro_gets_its_badge(self) -> None:
        with patch("socket.gethostname", return_value="franzpro"):
            self.assertEqual(boot_splash.splash_packed(), boot_splash.FRANZ_PRO_SPLASH_PACKED)
        with patch("socket.gethostname", return_value="franz"):
            self.assertEqual(boot_splash.splash_packed(), boot_splash.CHAPTER_SPLASH_PACKED)
        self.assertNotEqual(boot_splash.CHAPTER_SPLASH_PACKED, boot_splash.FRANZ_PRO_SPLASH_PACKED)
        self.assertTrue(any(boot_splash.CHAPTER_SPLASH_PACKED))


if __name__ == "__main__":
    unittest.main()
