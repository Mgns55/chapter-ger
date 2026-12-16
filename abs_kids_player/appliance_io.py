from __future__ import annotations

import math
import queue
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from . import i18n
from . import oled_art as art
from .ssd1322_sequence import SSD1322_INIT_SEQUENCE
from .rotary_ui import (
    BluetoothDevicesFrame,
    BluetoothMenuFrame,
    ChapterConfirmFrame,
    DisplayFrame,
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
    WifiSetupFrame,
)


class TextDisplay(Protocol):
    def show(self, frame: DisplayFrame) -> None:
        ...

    def set_brightness(self, percent: int) -> None:
        ...


class ConsoleDisplay:
    def show(self, frame: DisplayFrame) -> None:
        print(f"{frame.top}\n{frame.bottom}\n")

    def set_brightness(self, percent: int) -> None:
        pass


class Sh1122Display:
    width = 256
    height = 64
    default_contrast = 0x80
    brightness_gamma = 2.2
    # The 3.12" panel has bigger pixels: there titles may use a smaller font
    # and wrap onto two lines instead of scrolling.
    large_layout = False
    battery: tuple[int, bool] | None = None      # (percent, charging) when a battery is fitted

    def __init__(
        self,
        spi_bus: int = 0,
        spi_device: int = 0,
        dc_pin: int = 24,
        reset_pin: int = 25,
        cs_pin: int | None = None,
        max_speed_hz: int = 4_000_000,
    ) -> None:
        from gpiozero import OutputDevice
        from PIL import Image, ImageDraw, ImageFont
        import spidev

        self.image = Image.new("L", (self.width, self.height), 0)
        self.draw = ImageDraw.Draw(self.image)
        self.font_splash = load_font(ImageFont, 26)
        self.font_home_title = load_font(ImageFont, 18)
        self.font_home_author = load_font(ImageFont, 13)
        self.font_section_letter = load_font(ImageFont, 20)
        self.font_top = load_font(ImageFont, 16)
        self.font_bottom = load_font(ImageFont, 12)
        self.font_two_line = load_font(ImageFont, 15)
        self.font_two_line_small = load_font(ImageFont, 13)
        self.font_battery = load_font(ImageFont, 10)
        self.font_screen_saver = load_screen_saver_fonts(ImageFont)
        self.dc = OutputDevice(dc_pin, initial_value=False)
        self.reset = OutputDevice(reset_pin, initial_value=True)
        self.cs = OutputDevice(cs_pin, initial_value=True) if cs_pin is not None else None
        self.spi = spidev.SpiDev()
        self.spi.open(spi_bus, spi_device)
        self.spi.max_speed_hz = max_speed_hz
        self.spi.mode = 0
        self.spi.no_cs = cs_pin is not None
        self.reset_display()
        self.init_display()

    def reset_display(self) -> None:
        self.reset.on()
        time.sleep(0.001)
        self.reset.off()
        time.sleep(0.01)
        self.reset.on()
        time.sleep(0.01)

    def init_display(self) -> None:
        self.command(
            [
                0xAE,  # display off
                0x00,  # low column address
                0x10,  # high column address
                0x40,  # display start line
                0xA0,  # segment remap
                0xA8,
                self.height - 1,  # mux ratio
                0xC0,  # COM output scan direction
                0xD3,
                0x00,  # display offset
                0x81,
                self.default_contrast,
                0xA4,  # display follows RAM
                0xA6,  # normal display
                0xAF,  # display on
            ]
        )
        self.clear()

    def set_brightness(self, percent: int) -> None:
        percent = min(max(int(percent), 0), 100)
        contrast = round(self.default_contrast * ((percent / 100) ** self.brightness_gamma))
        self.command([0x81, contrast])

    def command(self, values: list[int]) -> None:
        self.dc.off()
        self.select()
        self.spi.xfer2(values)
        self.deselect()

    def data(self, values: bytes | bytearray) -> None:
        self.dc.on()
        self.select()
        if hasattr(self.spi, "writebytes2"):
            self.spi.writebytes2(bytes(values))
        else:
            for index in range(0, len(values), 4096):
                self.spi.xfer2(list(values[index : index + 4096]))
        self.deselect()

    def select(self) -> None:
        if self.cs is not None:
            self.cs.off()

    def deselect(self) -> None:
        if self.cs is not None:
            self.cs.on()

    def clear(self) -> None:
        self.draw.rectangle((0, 0, self.width, self.height), fill=0)
        self._last_frame = None
        self._last_packed = None
        self.flush()

    def flush(self) -> None:
        packed = pack_sh1122(self.image)
        if packed == getattr(self, "_last_packed", None):
            return
        self.command([0x00, 0x10, 0xB0])
        self.data(packed)
        self._last_packed = packed

    covers = None                 # oled_art.CoverCache, set by the service

    def show(self, frame: DisplayFrame) -> None:
        # The service asks for a new frame about seven times a second. Most of
        # the time nothing changed: skip drawing, packing and the SPI transfer.
        covers = getattr(self, "covers", None)
        state = (frame, self.battery, covers.generation if covers is not None else 0)
        try:
            unchanged = state == getattr(self, "_last_frame", None)
        except Exception:
            unchanged = False
        if unchanged:
            return
        self._last_frame = state
        self.draw.rectangle((0, 0, self.width, self.height), fill=0)
        cover_screen = False
        if isinstance(frame, SplashFrame):
            self.draw_splash(frame)
        elif isinstance(frame, ScreenSaverFrame):
            self.draw_screen_saver(frame)
        elif isinstance(frame, HomeFrame):
            self.draw_home(frame)
            cover_screen = True
        elif isinstance(frame, VolumeFrame):
            self.draw_volume(frame)
        elif isinstance(frame, PlayingFrame):
            self.draw_playing(frame)
            cover_screen = True
        elif isinstance(frame, ChapterConfirmFrame):
            self.draw_chapter_confirm(frame)
        elif isinstance(frame, SleepConfirmFrame):
            self.draw_sleep_confirm(frame)
        elif isinstance(frame, ResumeChoiceFrame):
            self.draw_resume_choice(frame)
            cover_screen = True
        elif isinstance(frame, StartupResumeFrame):
            self.draw_startup_resume(frame)
        elif isinstance(frame, BluetoothMenuFrame):
            self.draw_bluetooth_menu(frame)
        elif isinstance(frame, ProfileMenuFrame):
            self.draw_choice_menu(frame)
        elif isinstance(frame, BluetoothDevicesFrame):
            self.draw_bluetooth_devices(frame)
        elif isinstance(frame, WifiSetupFrame):
            self.draw_wifi_setup(frame)
        else:
            self.draw_two_line(frame)
        battery_message = isinstance(frame, TwoLineFrame) and TWO_LINE_MOODS.get(frame.top) == "battery"
        if not isinstance(frame, (ScreenSaverFrame, SplashFrame, VolumeFrame)) and not battery_message:
            self.draw_badges(frame, on_cover=cover_screen)
        if isinstance(frame, ScreenSaverFrame):
            self.apply_grayscale_brightness(frame.brightness_percent)
        self.flush()

    def apply_grayscale_brightness(self, percent: int) -> None:
        lookup = [scale_grayscale_value(value, percent) for value in range(256)]
        self.image.paste(self.image.point(lookup))

    # ---------------------------------------------------------------- helpers
    def paste(self, picture, x: float, y: float) -> None:
        self.image.paste(picture, (int(round(x)), int(round(y))))

    def text(self, x: float, y: float, text: str, used_font, fill: int = art.PRIMARY, anchor: str = "la") -> None:
        self.draw.text((x, y), oled_safe_text(text), font=used_font, fill=fill, anchor=anchor)

    def fitted(self, text: str, used_font, width: int) -> str:
        return art.fit(oled_safe_text(text), used_font, width)

    def cover(self, key: str, url: str, title: str, x: int = 2, y: int = 2) -> None:
        covers = getattr(self, "covers", None)
        picture = covers.get(key, url) if covers is not None and key else None
        if picture is not None:
            self.paste(picture, x, y)
            return
        # no cover (yet): a framed tile with the first letter
        self.paste(art.shape(art.COVER_SIZE, art.COVER_SIZE, 8, fill=0, outline=art.TRACK + 30, line=1.2), x, y)
        letter = oled_safe_text(title).strip()[:1].upper() or "?"
        self.text(x + art.COVER_SIZE / 2, y + art.COVER_SIZE / 2 + 1, letter, art.font("bold", 30), art.SECONDARY, "mm")

    def scrolling_line(self, text: str, used_font, x0: int, x1: int, y: int, offset: int,
                       fill: int = art.PRIMARY) -> None:
        """One line between x0 and x1; too long lines glide slowly to the left and start again."""
        text = oled_safe_text(text)
        width = art.text_width(text, used_font)
        if width <= x1 - x0:
            self.draw.text((x0, y), text, font=used_font, fill=fill)
            return
        from PIL import Image, ImageDraw

        strip = Image.new("L", (x1 - x0, self.height - y), 0)
        draw = ImageDraw.Draw(strip)
        gap, pause = 40, 48
        cycle = offset % (width + gap + pause)
        shift = 0 if cycle < pause else cycle - pause
        position = -shift
        while position < strip.width:
            draw.text((position, 0), text, font=used_font, fill=fill)
            position += width + gap
        self.image.paste(strip, (x0, y))

    def choice_strip(self, items: list[dict], selected: int, x0: int, x1: int, y: int, height: int,
                     active: int = -1, compact: bool = False) -> None:
        """Buttons side by side; the chosen one is a light pill. Too many: the row slides along."""
        label_font = art.font("bold", 13 if compact or height < 26 else 14)
        icon_size = 16 if height >= 24 else 14
        gap = 3 if compact else 4
        padding = 9 if compact else 12
        widths = []
        for index, item in enumerate(items):
            label = oled_safe_text(item.get("label", ""))
            show_label = bool(label) and (item.get("always_label", True) or index == selected)
            width = padding + (art.text_width(label, label_font) if show_label else 0)
            if item.get("icon") or item.get("initial"):
                width += icon_size + (4 if show_label else 0)
            widths.append((max(width, height + (2 if compact else 4)), show_label, label))
        total = sum(w for w, _s, _l in widths) + gap * (len(widths) - 1)
        x = x0
        if total > x1 - x0:          # slide so the chosen button is in view
            before = sum(w for w, _s, _l in widths[:selected]) + gap * selected
            x = x0 - max(0, min(before - (x1 - x0 - widths[selected][0]) // 2, total - (x1 - x0)))
        from PIL import Image

        row = Image.new("L", (self.width, height + 1), 0)
        for index, (item, (width, show_label, label)) in enumerate(zip(items, widths)):
            chosen = index == selected
            background = art.PRIMARY if chosen else 0
            colour = 0 if chosen else art.PRIMARY
            if chosen:
                row.paste(art.shape(width, height, height / 2, fill=art.PRIMARY), (int(x), 0))
            else:
                outline = art.PRIMARY if index == active else art.TRACK + 40
                row.paste(art.shape(width, height, height / 2, fill=0, outline=outline,
                                    line=1.6 if index == active else 1.0), (int(x), 0))
            cursor = x + padding / 2 + (0 if show_label or not (item.get("icon") or item.get("initial"))
                                        else (width - padding - icon_size) / 2)
            if item.get("icon"):
                row.paste(art.icon(item["icon"], icon_size, colour, background), (int(cursor), (height - icon_size) // 2))
                cursor += icon_size + 4
            elif item.get("initial"):
                ring = art.shape(icon_size, icon_size, icon_size / 2, fill=colour)
                row.paste(ring, (int(cursor), (height - icon_size) // 2))
                from PIL import ImageDraw as _Draw

                _Draw.Draw(row).text((cursor + icon_size / 2, height / 2 + 1), item["initial"][:1].upper(),
                                     font=art.font("bold", 11), fill=background, anchor="mm")
                cursor += icon_size + 4
            if show_label:
                if not (item.get("icon") or item.get("initial")):
                    cursor = x + (width - art.text_width(label, label_font)) / 2
                from PIL import ImageDraw as _Draw

                _Draw.Draw(row).text((cursor, height / 2 + 1), label, font=label_font, fill=colour, anchor="lm")
            x += width + gap
        clipped = row.crop((x0, 0, x1, height + 1))
        self.image.paste(clipped, (x0, y))

    def draw_badges(self, frame, on_cover: bool) -> None:
        """Muted, Bluetooth and - only when it matters - the battery, as small symbols."""
        badges = []
        if getattr(frame, "muted", False):
            badges.append(art.icon("speaker", 12, art.PRIMARY, 0, waves=0, muted=True))
        if getattr(frame, "bluetooth_connected", False):
            badges.append(art.icon("bluetooth", 12, art.PRIMARY, 0))
        if self.battery is not None:
            level, charging = self.battery
            if level <= 20 or charging:
                badges.append(art.icon("battery", 18, art.PRIMARY if level > 10 else art.SECONDARY, 0,
                                       level=level, charging=charging))
        if not badges:
            return
        width = sum(badge.width for badge in badges) + 3 * (len(badges) - 1) + 6
        if on_cover:
            x, y = 3, 64 - 3 - 18
        else:
            x, y = self.width - width - 1, 1
        self.paste(art.shape(width, 18, 6, fill=0), x, y)
        cursor = x + 3
        for badge in badges:
            self.paste(badge, cursor, y + (18 - badge.height) // 2)
            cursor += badge.width + 3

    # ---------------------------------------------------------------- screens
    def draw_splash(self, frame: SplashFrame) -> None:
        picture = art.logo()
        if frame.text.strip().lower() not in ("chapter", "franz") or picture is None:
            self.text(self.width / 2, self.height / 2, frame.text, art.font("bold", 24), art.PRIMARY, "mm")
            return
        badge = art.product_badge()
        badge_width = 38 if badge else 0
        total = picture.width + (6 + badge_width if badge else 0)
        x = (self.width - total) // 2
        self.paste(picture, x, (self.height - picture.height) // 2)
        if badge:
            x += picture.width + 6
            self.paste(art.shape(badge_width, 18, 9, fill=art.PRIMARY), x, 33)
            self.draw.text((x + badge_width / 2, 42.5), badge, font=art.font("bold", 12), fill=0, anchor="mm")

    def draw_home(self, frame: HomeFrame) -> None:
        x = 74
        if frame.is_back:
            self.paste(art.shape(art.COVER_SIZE, art.COVER_SIZE, 8, fill=0, outline=art.SECONDARY, line=1.2), 2, 2)
            self.paste(art.icon("back", 30), 2 + 15, 2 + 15)
            self.text(x, 12, "Back", art.font("bold", 16))
            if frame.series_position:
                self.text(x, 36, self.fitted(frame.series_position, art.font("regular", 13), 176),
                          art.font("regular", 13), art.SECONDARY)
            return
        if frame.series_count:
            self.paste(art.shape(62, 62, 8, fill=0, outline=art.TRACK + 10, line=1), 7, 0)
            self.paste(art.shape(62, 62, 8, fill=0, outline=art.SECONDARY, line=1), 4, 1)
        self.cover(frame.cover_key, frame.cover_url, frame.title)
        title_font = art.font("bold", 15)
        first, second = art.wrap_two(oled_safe_text(frame.title), title_font, self.width - x - 3)
        if second:
            self.draw.text((x, 1), first, font=title_font, fill=art.PRIMARY)
            self.draw.text((x, 19), second, font=title_font, fill=art.PRIMARY)
            sub_y = 42
        else:
            self.draw.text((x, 12), first, font=title_font, fill=art.PRIMARY)
            sub_y = 34
        ruler = self.ruler_strength(frame)
        # the author line gives way to the A-Z bar and comes back only when the bar has almost gone,
        # so the two never sit on top of each other
        keep = max(0.0, 1.0 - ruler / 0.18)
        corner = frame.series_position or ("Podcast" if frame.is_podcast else "")
        corner_width = art.text_width(oled_safe_text(corner), art.font("mono", 11)) + 6 if corner else 0
        sub_font = art.font("regular", 13)
        sub = frame.bottom
        if keep > 0.02:
            if sub:
                self.text(x, sub_y, self.fitted(sub, sub_font, self.width - x - 3 - corner_width), sub_font,
                          int(art.SECONDARY * keep))
            if corner:
                corner_font = art.font("mono", 11) if frame.series_position else art.font("bold", 11)
                self.text(self.width - 3, 61, corner, corner_font, int(art.SECONDARY * keep), "rs")
        if ruler > 0.02:
            self.draw_ruler(frame, ruler, x + 2, self.width - 6)

    @staticmethod
    def ruler_strength(frame: HomeFrame) -> float:
        if not frame.section_letter or frame.ruler_position < 0 or frame.section_letter_fill <= 0:
            return 0.0
        return max(0.0, min(1.0, frame.ruler_appear)) * frame.section_letter_fill / 255

    RULER_LETTERS = "#ABCDEFGHIJKLMNOPQRSTUVWXYZ"

    def draw_ruler(self, frame: HomeFrame, strength: float, x0: int, x1: int) -> None:
        """The #A-Z bar: small letters, the nearby ones a little brighter, a light pill gliding along."""
        letters = self.RULER_LETTERS
        step = (x1 - x0) / (len(letters) - 1)
        y = 53
        small = art.font("bold", 9)
        position = frame.ruler_position
        for index, letter in enumerate(letters):
            distance = abs(index - position)
            glow = max(0.0, 1.0 - distance / 3.0)            # neighbours of the pill light up a little
            level = (art.TRACK + 50) + (art.SECONDARY - art.TRACK - 50) * glow
            self.draw.text((x0 + index * step, y), letter, font=small, fill=int(level * strength), anchor="mm")
        # the pill: grey levels in steps of 17 keep the picture cache small
        fill = max(17, int(art.PRIMARY * strength) // 17 * 17)
        centre = x0 + position * step
        self.paste(art.shape(18, 20, 7, fill=fill), centre - 9, y - 10)
        self.draw.text((centre, y + 0.5), frame.section_letter, font=art.font("bold", 14), fill=0, anchor="mm")

    def draw_volume(self, frame: VolumeFrame) -> None:
        muted = frame.is_muted
        waves = 0 if muted else (1 if frame.percent < 40 else 2)
        self.paste(art.icon("speaker", 40, art.PRIMARY, 0, waves=waves, muted=muted), 8, 12)
        count, x0, x1, gap = 12, 60, 248, 3
        segment = (x1 - x0 - gap * (count - 1)) / count
        lit = 0 if muted else math.ceil(frame.percent / 100 * count)
        for index in range(count):
            height = int(10 + index * 3.2)
            fill = art.PRIMARY if index < lit else art.TRACK
            self.paste(art.shape(int(segment), height, 2, fill=fill), x0 + index * (segment + gap), 52 - height)

    PLAY_ICONS = {"Home": "home", "Prev": "prev", "Play": "play", "Pause": "pause", "Next": "next"}

    def draw_playing(self, frame: PlayingFrame) -> None:
        self.cover(frame.cover_key, frame.cover_url, frame.chapter_text)
        x0, x1 = 72, 252
        time_font = art.font("mono", 11)
        remaining = oled_safe_text(frame.remaining_text)
        time_width = art.text_width(remaining, time_font)
        self.draw.text((253, 2), remaining, font=time_font, fill=art.SECONDARY, anchor="ra")
        self.scrolling_line(frame.chapter_text, art.font("bold", 14), x0, x1 - time_width - 6, 0, frame.title_scroll_px)
        track = x1 - x0
        self.paste(art.shape(track, 4, 2, fill=art.TRACK), x0, 25)
        done = int(round(track * max(0.0, min(1.0, frame.progress))))
        if done >= 4:
            self.paste(art.shape(done, 4, 2, fill=art.PRIMARY), x0, 25)
        count = max(1, len(frame.actions))
        gap = 3
        button = (track - gap * (count - 1)) // count
        y, height = 35, 27
        for index, action in enumerate(frame.actions):
            bx = x0 + index * (button + gap)
            chosen = index == frame.selected_index
            colour, background = (0, art.PRIMARY) if chosen else (art.PRIMARY, 0)
            if chosen:
                self.paste(art.shape(button, height, 9, fill=art.PRIMARY), bx, y)
            name = self.PLAY_ICONS.get(action)
            if name is not None:
                self.paste(art.icon(name, 18, colour, background), bx + (button - 18) // 2, y + (height - 18) // 2)
                continue
            timer = timer_label(action)            # the night timer button
            if timer:
                if not chosen:
                    self.paste(art.shape(button, height, 9, fill=0, outline=art.SECONDARY, line=1.2), bx, y)
                self.paste(art.icon("moon", 15, colour, background), bx + 3, y + (height - 15) // 2)
                self.draw.text((bx + button - 3, y + height / 2 + 1), timer, font=art.font("mono", 10),
                               fill=colour, anchor="rm")
            else:
                self.paste(art.icon("moon", 18, colour, background), bx + (button - 18) // 2, y + (height - 18) // 2)

    RESUME_ICONS = {"Home": "home", "Continue": "play", "Start": "play", "Start over": "restart"}

    def resume_items(self, options) -> list[dict]:
        return [{"icon": self.RESUME_ICONS.get(option, ""), "label": option, "always_label": False}
                for option in options]

    def draw_resume_choice(self, frame: ResumeChoiceFrame) -> None:
        self.cover(frame.cover_key, frame.cover_url, frame.title)
        title_font = art.font("bold", 14)
        first, second = art.wrap_two(oled_safe_text(frame.title), title_font, 180)
        self.draw.text((72, -1 if second else 7), first, font=title_font, fill=art.PRIMARY)
        if second:
            self.draw.text((72, 15), second, font=title_font, fill=art.PRIMARY)
        self.choice_strip(self.resume_items(frame.options), frame.selected_index, 70, 255, 37, 26, compact=True)

    def draw_startup_resume(self, frame: StartupResumeFrame) -> None:
        self.paste(art.face("normal"), 1, 1)
        self.text(72, 0, "You were listening to", art.font("regular", 12), art.SECONDARY)
        self.text(72, 15, self.fitted(frame.title, art.font("bold", 15), 180), art.font("bold", 15))
        self.choice_strip(self.resume_items(frame.options), frame.selected_index, 70, 255, 37, 26, compact=True)

    def draw_chapter_confirm(self, frame: ChapterConfirmFrame) -> None:
        forward = frame.direction != "previous"
        self.paste(art.icon("next" if forward else "prev", 46), 10, 9)
        question = "Next chapter?" if forward else "Previous chapter?"
        self.text(66, 2, self.fitted(question, art.font("bold", 15), 186), art.font("bold", 15))
        items = [{"icon": "check" if option == "Yes" else "cross", "label": option} for option in frame.options]
        self.choice_strip(items, frame.selected_index, 66, 252, 32, 28)

    def draw_sleep_confirm(self, frame: SleepConfirmFrame) -> None:
        self.paste(art.face("ask"), 1, 1)
        self.text(72, 1, self.fitted("Still listening?", art.font("bold", 15), 180), art.font("bold", 15))
        self.paste(art.shape(180, 3, 1.5, fill=art.TRACK), 72, 27)
        left = max(0.0, min(1.0, frame.countdown_seconds / SLEEP_CONFIRM_TOTAL_SECONDS))
        if left > 0.03:
            self.paste(art.shape(max(3, int(180 * left)), 3, 1.5, fill=art.SECONDARY), 72, 27)
        self.paste(art.shape(180, 26, 13, fill=art.PRIMARY), 72, 36)
        label_font = art.font("bold", 14)
        label = self.fitted("Yes, I'm listening!", label_font, 140)
        width = 18 + 6 + art.text_width(label, label_font)
        x = 72 + (180 - width) / 2
        self.paste(art.icon("check", 18, 0, art.PRIMARY), x, 40)
        self.draw.text((x + 24, 49.5), label, font=label_font, fill=0, anchor="lm")

    SLEEP_LABELS = {"15 min": "15", "30 min": "30", "End of chapter": "Chapter end", "Timer off": "Off"}

    def draw_choice_menu(self, frame: ProfileMenuFrame) -> None:
        if not frame.options:                     # older callers: one entry at a time
            self.text(self.width / 2, 9, self.fitted(frame.top, art.font("bold", 16), 250), art.font("bold", 16), anchor="ma")
            self.text(self.width / 2, 40, self.fitted(frame.bottom, art.font("regular", 13), 250),
                      art.font("regular", 13), art.SECONDARY, "ma")
            return
        items = []
        kinds = frame.kinds or ("",) * len(frame.options)
        for option, kind in zip(frame.options, kinds):
            if kind == "back":
                items.append({"icon": "back"})
            elif kind == "output":
                headphones = option.endswith("Headphones")
                items.append({"icon": "headphones" if headphones else "speaker",
                              "label": "Headphones" if headphones else "Speaker"})
            elif kind == "profile":
                items.append({"initial": option[:1], "label": option})
            else:
                items.append({"label": self.SLEEP_LABELS.get(option, option)})
        if frame.title == "Sleep timer":
            self.paste(art.icon("moon", 26), 8, 5)
            self.text(42, 4, "Sleep timer", art.font("bold", 15))
        else:
            only_profiles = all(kind in ("back", "profile") for kind in kinds)
            self.text(8, 4, "Who is listening?" if only_profiles else frame.title, art.font("bold", 15))
        self.choice_strip(items, frame.selected_index, 4, 252, 32, 28, active=frame.active_index)

    def draw_bluetooth_menu(self, frame: BluetoothMenuFrame) -> None:
        self.paste(art.icon("bluetooth", 26), 6, 4)
        self.text(38, 4, frame.top, art.font("bold", 15))
        items = [{"icon": "back"} if option == "Back" else {"label": option} for option in frame.options]
        self.choice_strip(items, frame.selected_index, 4, 252, 32, 28)

    def draw_bluetooth_devices(self, frame) -> None:
        self.paste(art.icon("bluetooth", 22), 6, 5)
        self.text(34, 5, self.fitted(frame.top, art.font("bold", 15), 214), art.font("bold", 15))
        self.text(self.width / 2, 40, self.fitted(frame.bottom, art.font("regular", 14), 248),
                  art.font("regular", 14), art.SECONDARY, "ma")

    def draw_wifi_setup(self, frame: WifiSetupFrame) -> None:
        self.text(self.width / 2, 10, self.fitted(frame.top, art.font("bold", 14), 250), art.font("bold", 14), anchor="ma")
        self.text(self.width / 2, 38, self.fitted(frame.bottom, art.font("regular", 13), 250),
                  art.font("regular", 13), art.SECONDARY, "ma")

    def draw_two_line(self, frame: TwoLineFrame) -> None:
        mood = TWO_LINE_MOODS.get(frame.top, "")
        if mood == "battery":
            self.paste(art.face("surprised"), 1, 1)
            level = self.battery[0] if self.battery else 0
            self.paste(art.icon("battery", 34, art.PRIMARY, 0, level=level), 72, 4)
            self.text(112, 21, self.fitted(frame.bottom or frame.top, art.font("bold", 15), 140), art.font("bold", 15), anchor="lm")
            if self.battery:
                self.draw.text((74, 44), f"{level} %", font=art.font("mono", 11), fill=art.SECONDARY)
            return
        if mood in ("headphones", "speaker"):
            self.paste(art.icon(mood, 40), 12, 12)
            x = 66
        elif mood:
            self.paste(art.face(mood), 1, 1)
            x = 73
        else:
            x = 0
        width = self.width - x - 4
        top_font = art.font("bold", 16)
        top = oled_safe_text(frame.top)
        bottom_font = art.font("regular", 13)
        if x == 0:                                   # plain message, centred
            if art.text_width(top, top_font) > width:
                top_font = art.font("bold", 14)
            self.draw.text((self.width / 2, 10), art.fit(top, top_font, width), font=top_font, fill=art.PRIMARY, anchor="ma")
            self.draw.text((self.width / 2, 38), art.fit(oled_safe_text(frame.bottom), bottom_font, width),
                           font=bottom_font, fill=art.SECONDARY, anchor="ma")
            return
        first, second = art.wrap_two(top, art.font("bold", 15), width)
        alone = not frame.bottom                     # nothing below: centre the words
        if second:
            y = 12 if alone else 2
            self.draw.text((x, y), first, font=art.font("bold", 15), fill=art.PRIMARY)
            self.draw.text((x, y + 17), second, font=art.font("bold", 15), fill=art.PRIMARY)
            bottom_y = 40
        else:
            self.draw.text((x, 21 if alone else 8), first, font=top_font, fill=art.PRIMARY)
            bottom_y = 34
        if frame.bottom:
            self.draw.text((x, bottom_y), art.fit(oled_safe_text(frame.bottom), bottom_font, width),
                           font=bottom_font, fill=art.SECONDARY)

    def draw_screen_saver(self, frame: ScreenSaverFrame) -> None:
        if frame.mode == "clock":
            # sleeping Franz next to the time; both drift a little so nothing burns in
            drift = (0, 6, 12, 6, 0, -6)[(frame.frame_index // 450) % 6]
            self.paste(art.face("sleep"), 20 + drift, 1)
            clock_text = frame.clock_text or "--:--"
            self.draw.text((152 + drift, 33), clock_text, font=art.font("bold", 36), fill=art.PRIMARY, anchor="mm")
            return

        fonts = self.font_screen_saver or [self.font_top]
        words = frame.words or ("chapter",)
        for index, word in enumerate(screen_saver_word_specs(frame.frame_index, self.width, self.height)):
            font = fonts[word["font_index"] % len(fonts)]
            text = oled_safe_text(words[index % len(words)])
            self.draw.text((word["x"], word["y"]), text, font=font, fill=word["fill"])

    def draw_centered_text(self, text: str, font, y: int, fill: int) -> None:
        text = oled_safe_text(text)
        left, _top, right, _bottom = self.draw.textbbox((0, 0), text, font=font)
        x = max(0, (self.width - (right - left)) // 2)
        self.draw.text((x, y), text, font=font, fill=fill)

    def close(self) -> None:
        self.command([0xAE])
        self.spi.close()


class Ssd1322Display(Sh1122Display):
    """3.12" 256 x 64 OLED with SSD1322 controller (e.g. UN312-5664-7), 4-wire SPI.

    Same pixel format as the SH1122 (4-bit grey, two pixels per byte, left
    pixel in the high nibble), but a different command set: commands are sent
    with DC low and their parameters with DC high.
    """

    default_contrast = 0x9F
    large_layout = True
    column_start = 0x1C          # 256 px panels use columns 28..91 of the 480 px RAM
    column_end = 0x5B

    def __init__(self, *args, flipped: bool = False, **kwargs) -> None:
        self.flipped = flipped
        super().__init__(*args, **kwargs)

    def cmd(self, command: int, *params: int) -> None:
        self.command([command])
        if params:
            self.data(bytes(params))

    def init_display(self) -> None:
        for command, *params in SSD1322_INIT_SEQUENCE:
            self.cmd(command, *params)
        self.clear()

    def set_brightness(self, percent: int) -> None:
        percent = min(max(int(percent), 0), 100)
        contrast = round(self.default_contrast * ((percent / 100) ** self.brightness_gamma))
        self.cmd(0xC1, contrast)

    def flush(self) -> None:
        image = self.image.rotate(180) if self.flipped else self.image
        packed = pack_sh1122(image)
        if packed == getattr(self, "_last_packed", None):
            return
        self.cmd(0x15, self.column_start, self.column_end)
        self.cmd(0x75, 0x00, self.height - 1)
        self.cmd(0x5C)
        self.data(packed)
        self._last_packed = packed

    def close(self) -> None:
        self.cmd(0xAE)
        self.spi.close()


def create_display(display_type: str, **kwargs) -> Sh1122Display:
    """Display driver for the configured panel type (see config.DISPLAY_TYPES)."""
    if display_type in ("ssd1322", "ssd1322_flipped"):
        return Ssd1322Display(flipped=display_type == "ssd1322_flipped", **kwargs)
    return Sh1122Display(**kwargs)


@dataclass(frozen=True)
class Ky040Pins:
    clk: int
    dt: int
    sw: int
    reversed: bool = False


@dataclass(frozen=True)
class InputEvent:
    name: str
    steps: int = 0


class AmpShutdownPin:
    def __init__(self, pin: int) -> None:
        from gpiozero import DigitalInputDevice
        from gpiozero import OutputDevice

        self.pin = pin
        self._input_device = DigitalInputDevice
        self._output_device = OutputDevice
        self.input = None
        self.output = None
        self.set_shutdown(False)

    def set_shutdown(self, shutdown: bool) -> None:
        if shutdown:
            if self.input is not None:
                self.input.close()
                self.input = None
            if self.output is None:
                self.output = self._output_device(self.pin, initial_value=False)
            else:
                self.output.off()
            return

        if self.output is not None:
            self.output.close()
            self.output = None
        if self.input is None:
            # Keep SD/MODE high-Z with no internal pull so the breakout's mode resistor
            # selects its default mono mix while still letting us pull low for shutdown.
            self.input = self._input_device(self.pin, pull_up=None, active_state=True)

    def close(self) -> None:
        if self.output is not None:
            self.output.close()
            self.output = None
        if self.input is not None:
            self.input.close()
            self.input = None


class RotaryEncoderInputs:
    def __init__(
        self,
        events: queue.SimpleQueue[InputEvent],
        nav: Ky040Pins = Ky040Pins(clk=5, dt=6, sw=13),
        volume: Ky040Pins = Ky040Pins(clk=12, dt=16, sw=26),
        nav_hold_seconds: int = 3,
        volume_hold_seconds: int = 10,
    ) -> None:
        from gpiozero import Button

        self.events = events
        self.nav_hold_fired = False
        self.volume_hold_fired = False
        self.nav_encoder = QuadratureInput(
            nav.clk,
            nav.dt,
            lambda step: events.put(InputEvent("nav", step)),
            reversed=nav.reversed,
        )
        self.volume_encoder = QuadratureInput(
            volume.clk,
            volume.dt,
            lambda step: events.put(InputEvent("volume", step)),
            reversed=volume.reversed,
        )
        self.nav_button = Button(
            nav.sw,
            pull_up=True,
            bounce_time=0.05,
            hold_time=nav_hold_seconds,
            hold_repeat=False,
        )
        self.volume_button = Button(
            volume.sw,
            pull_up=True,
            bounce_time=0.05,
            hold_time=volume_hold_seconds,
            hold_repeat=False,
        )

        self.nav_button.when_held = self.on_nav_held
        self.nav_button.when_released = self.on_nav_released
        self.volume_button.when_held = self.on_volume_held
        self.volume_button.when_released = self.on_volume_released

    def on_nav_held(self) -> None:
        self.nav_hold_fired = True
        self.events.put(InputEvent("nav_hold"))

    def on_nav_released(self) -> None:
        if self.nav_hold_fired:
            self.nav_hold_fired = False
            return
        self.events.put(InputEvent("nav_click"))

    def on_volume_held(self) -> None:
        self.volume_hold_fired = True
        self.events.put(InputEvent("show_ip"))

    def on_volume_released(self) -> None:
        if self.volume_hold_fired:
            self.volume_hold_fired = False
            return
        self.events.put(InputEvent("volume_click"))


class NavigationRotaryInput:
    def __init__(
        self,
        events: queue.SimpleQueue[InputEvent],
        nav: Ky040Pins = Ky040Pins(clk=5, dt=6, sw=13),
        nav_hold_seconds: int = 3,
        on_long_hold=None,
    ) -> None:
        from gpiozero import Button

        self.events = events
        self.nav_hold_fired = False
        self.long_hold = LongHoldTimer(on_long_hold, self.mark_hold_used)
        self.encoder = QuadratureInput(
            nav.clk,
            nav.dt,
            lambda step: events.put(InputEvent("nav", step)),
            reversed=nav.reversed,
        )
        self.button = Button(
            nav.sw,
            pull_up=True,
            bounce_time=0.05,
            hold_time=nav_hold_seconds,
            hold_repeat=False,
        )
        self.button.when_held = self.on_held
        self.button.when_released = self.on_released
        self.button.when_pressed = self.long_hold.pressed

    def mark_hold_used(self) -> None:
        self.nav_hold_fired = True

    def on_held(self) -> None:
        self.nav_hold_fired = True
        self.events.put(InputEvent("nav_hold"))

    def on_released(self) -> None:
        self.long_hold.released()
        if self.nav_hold_fired:
            self.nav_hold_fired = False
            return
        self.events.put(InputEvent("nav_click"))


class VolumeRotaryInput:
    def __init__(
        self,
        events: queue.SimpleQueue[InputEvent],
        volume: Ky040Pins = Ky040Pins(clk=12, dt=16, sw=26),
        volume_hold_seconds: int = 10,
        on_long_hold=None,
    ) -> None:
        from gpiozero import Button

        self.events = events
        self.volume_hold_fired = False
        self.long_hold = LongHoldTimer(on_long_hold, self.mark_hold_used)
        self.encoder = QuadratureInput(
            volume.clk,
            volume.dt,
            lambda step: events.put(InputEvent("volume", step)),
            reversed=volume.reversed,
        )
        self.button = Button(
            volume.sw,
            pull_up=True,
            bounce_time=0.05,
            hold_time=volume_hold_seconds,
            hold_repeat=False,
        )

        self.button.when_held = self.on_held
        self.button.when_released = self.on_released
        self.button.when_pressed = self.long_hold.pressed

    def mark_hold_used(self) -> None:
        self.volume_hold_fired = True          # releasing must not toggle mute

    def on_held(self) -> None:
        self.volume_hold_fired = True
        self.events.put(InputEvent("show_ip"))

    def on_released(self) -> None:
        self.long_hold.released()
        if self.volume_hold_fired:
            self.volume_hold_fired = False
            return
        self.events.put(InputEvent("volume_click"))


EASTER_EGG_HOLD_SECONDS = 5.0


class LongHoldTimer:
    """Calls `on_fire` when a button stays pressed for 5 seconds (the easter eggs)."""

    def __init__(self, on_fire, on_used=None, seconds: float = EASTER_EGG_HOLD_SECONDS) -> None:
        self.on_fire = on_fire
        self.on_used = on_used
        self.seconds = seconds
        self.timer: threading.Timer | None = None

    def pressed(self) -> None:
        if self.on_fire is None:
            return
        self.released()
        self.timer = threading.Timer(self.seconds, self.fire)
        self.timer.daemon = True
        self.timer.start()

    def released(self) -> None:
        if self.timer is not None:
            self.timer.cancel()
            self.timer = None

    def fire(self) -> None:
        self.timer = None
        if self.on_used is not None:
            self.on_used()
        try:
            self.on_fire()
        except Exception as error:
            print(f"Long hold action failed: {error}")


class QuadratureInput:
    transitions = {
        (0b00, 0b01): 1,
        (0b01, 0b11): 1,
        (0b11, 0b10): 1,
        (0b10, 0b00): 1,
        (0b00, 0b10): -1,
        (0b10, 0b11): -1,
        (0b11, 0b01): -1,
        (0b01, 0b00): -1,
    }

    def __init__(
        self,
        clk_pin: int,
        dt_pin: int,
        on_step,
        steps_per_detent: int = 4,
        reversed: bool = False,
    ) -> None:
        from gpiozero import DigitalInputDevice

        self.clk = DigitalInputDevice(clk_pin, pull_up=True, bounce_time=0.001)
        self.dt = DigitalInputDevice(dt_pin, pull_up=True, bounce_time=0.001)
        self.on_step = on_step
        self.steps_per_detent = steps_per_detent
        self.reversed = reversed
        self.accumulator = 0
        self.previous = self.state
        self.clk.when_activated = self.changed
        self.clk.when_deactivated = self.changed
        self.dt.when_activated = self.changed
        self.dt.when_deactivated = self.changed

    @property
    def state(self) -> int:
        return (int(self.clk.value) << 1) | int(self.dt.value)

    def changed(self) -> None:
        current = self.state
        delta = self.transitions.get((self.previous, current), 0)
        self.previous = current
        if not delta:
            return
        self.accumulator += delta
        if abs(self.accumulator) >= self.steps_per_detent:
            step = 1 if self.accumulator > 0 else -1
            self.on_step(-step if self.reversed else step)
            self.accumulator = 0


def load_font(image_font_module, size: int):
    paths = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSansCondensed-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    candidates = [Path(path) for path in paths]
    font_root = Path("/usr/share/fonts")
    if font_root.exists():
        candidates.extend(font_root.rglob("*Sans*Bold*.ttf"))
        candidates.extend(font_root.rglob("*Sans*.ttf"))

    seen: set[Path] = set()
    for path in candidates:
        if path in seen:
            continue
        seen.add(path)
        try:
            font = image_font_module.truetype(str(path), size=size)
            print(f"Loaded OLED font {path} at size {size}")
            return font
        except OSError:
            pass
    print(f"Could not find a scalable OLED font; using PIL default at requested size {size}")
    return image_font_module.load_default()


def load_screen_saver_fonts(image_font_module):
    specs = [
        ("/usr/share/fonts/truetype/courier-prime/Courier Prime.ttf", 14),
        ("/usr/share/fonts/truetype/courier-prime/Courier Prime Bold.ttf", 15),
        ("/usr/share/fonts/truetype/courier-prime/Courier Prime Italic.ttf", 16),
        ("/usr/share/fonts/truetype/liberation2/LiberationMono-Regular.ttf", 14),
        ("/usr/share/fonts/truetype/liberation2/LiberationMono-Italic.ttf", 16),
        ("/usr/share/fonts/truetype/liberation2/LiberationMono-Bold.ttf", 12),
        ("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", 14),
        ("/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf", 12),
        ("/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Oblique.ttf", 14),
        ("/usr/share/fonts/truetype/dejavu/DejaVuSansMono-BoldOblique.ttf", 16),
        ("/usr/share/fonts/truetype/dejavu/DejaVuSerifCondensed-Bold.ttf", 13),
        ("/usr/share/fonts/truetype/dejavu/DejaVuSerif-Italic.ttf", 17),
        ("/usr/share/fonts/truetype/dejavu/DejaVuSerif-BoldItalic.ttf", 16),
        ("/usr/share/fonts/truetype/dejavu/DejaVuSansCondensed-Bold.ttf", 14),
        ("/usr/share/fonts/truetype/dejavu/DejaVuSansCondensed-Oblique.ttf", 15),
        ("/usr/share/fonts/truetype/freefont/FreeMono.ttf", 14),
        ("/usr/share/fonts/truetype/freefont/FreeMonoBold.ttf", 15),
        ("/usr/share/fonts/truetype/freefont/FreeMonoOblique.ttf", 16),
        ("/usr/share/fonts/truetype/liberation2/LiberationSerif-Italic.ttf", 17),
        ("/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf", 18),
        ("/usr/share/fonts/truetype/noto/NotoSansMono-Regular.ttf", 14),
        ("/usr/share/fonts/truetype/noto/NotoSansMono-Bold.ttf", 15),
        ("/usr/share/fonts/truetype/noto/NotoSerif-Bold.ttf", 16),
        ("/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf", 15),
    ]
    fonts = []
    seen: set[tuple[Path, int]] = set()
    for font_path, size in specs:
        path = Path(font_path)
        key = (path, size)
        if key in seen:
            continue
        seen.add(key)
        try:
            fonts.append(image_font_module.truetype(str(path), size=size))
        except OSError:
            pass
    if not fonts:
        fonts.append(load_font(image_font_module, 14))
    return fonts


SLEEP_CONFIRM_TOTAL_SECONDS = 30
# Franz's face for short messages (English text as written in the code)
TWO_LINE_MOODS = {
    "Loading": "wait",
    "Grabbing that book": "wait",
    "Connecting to Wi-Fi": "listen",
    "Switching profile": "thinking",
    "UPDATING": "thinking",
    "Bluetooth": "listen",
    "Pairing": "listen",
    "Unpairing": "thinking",
    "Put your device in pairing mode": "listen",
    "Pair Bluetooth": "listen",
    "Battery low": "battery",
    "Battery empty": "sad",
    "No books": "confused",
    "Books unavailable": "confused",
    "Could not play": "sad",
    "Playback stopped": "sad",
    "Bluetooth failed": "sad",
    "Wi-Fi connected": "excited",
    "Paired Successfully!": "excited",
    "What's going on here?!": "angry",       # easter egg: hold the menu knob
    "Oops!": "surprised",                    # easter egg: hold the volume knob
    "Headphones": "headphones",
    "Speaker": "speaker",
}


def timer_label(action: str) -> str:
    """'' for the plain night button; '21' for '21 min'; 'K' style short mark for end of chapter."""
    if action in ("Timer", ""):
        return ""
    digits = "".join(character for character in action if character.isdigit())
    if digits:
        return digits
    return oled_safe_text("Ch. end")[:1] or "K"


def screen_saver_word_specs(frame_index: int, width: int, height: int) -> list[dict[str, int]]:
    travel = width + 150
    lanes = max(1, height - 18)
    specs: list[dict[str, int]] = []
    for index in range(8):
        speed = 2 + index % 4
        raw = (frame_index * speed + index * 71) % travel
        x = raw - 120
        y = 2 + (index * 11 + round(math.sin((frame_index + index * 9) / 9) * 5)) % lanes
        fill = 95 + ((frame_index * 7 + index * 43) % 160)
        specs.append(
            {
                "x": x,
                "y": y,
                "fill": fill,
                "font_index": index + frame_index // 96,
            }
        )
    return specs


def fit_text(draw, text: str, font, max_width: int) -> str:
    text = oled_safe_text(text)
    if text_width(draw, text, font) <= max_width:
        return text
    ellipsis = "..."
    trimmed = text
    while trimmed and text_width(draw, trimmed + ellipsis, font) > max_width:
        trimmed = trimmed[:-1]
    return trimmed + ellipsis


def text_width(draw, text: str, font) -> int:
    text = oled_safe_text(text)
    left, _top, right, _bottom = draw.textbbox((0, 0), text, font=font)
    return right - left


def oled_safe_text(text: str) -> str:
    text = i18n.display(text)
    translated = text.translate(
        str.maketrans(
            {
                "\u2018": "'",
                "\u2019": "'",
                "\u201b": "'",
                "\u2032": "'",
                "\u02bc": "'",
                "\uff07": "'",
                "\u201c": '"',
                "\u201d": '"',
                "\u2033": '"',
                "\uff02": '"',
                "\u2013": "-",
                "\u2014": "-",
                "\u2212": "-",
                "\u2026": "...",
                "\u00a0": " ",
            }
        )
    )
    characters = list(translated)
    for index, character in enumerate(characters):
        if character != "\ufffd":
            continue
        previous = characters[index - 1] if index > 0 else ""
        following = characters[index + 1] if index + 1 < len(characters) else ""
        characters[index] = "'" if previous.isalnum() and following.isalnum() else "?"
    return "".join(characters)


def scale_grayscale_value(value: int, percent: int) -> int:
    value = min(max(int(value), 0), 255)
    percent = min(max(int(percent), 0), 100)
    return round(value * (percent / 100))


_HIGH_NIBBLE = bytes(value & 0xF0 for value in range(256))
_LOW_NIBBLE = bytes(value >> 4 for value in range(256))


def pack_sh1122(image) -> bytearray:
    """Pack two 8-bit grey pixels into one byte (4 bit each) for the SH1122.

    Done with bytes.translate and one big-integer OR instead of a Python loop
    over every pixel; on a Pi Zero this is many times faster.
    """
    raw = image.convert("L").tobytes()
    left = raw[0::2].translate(_HIGH_NIBBLE)
    right = raw[1::2].translate(_LOW_NIBBLE)
    length = len(left)
    combined = int.from_bytes(left, "big") | int.from_bytes(right, "big")
    return bytearray(combined.to_bytes(length, "big"))
