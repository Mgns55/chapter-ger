"""Build the pictures and fonts Franz ships with (run on a computer, not on the Pi).

    pip install cairosvg fonttools pillow
    python3 tools/make_assets.py --fonts <folder with the source fonts>

The source fonts come from github.com/google/fonts (all SIL Open Font License):
  Andika-Bold.ttf, Andika-Regular.ttf          ofl/andika        (copied unchanged: "Andika" is a reserved name)
  JetBrainsMono[wght].ttf                       ofl/jetbrainsmono (instanced at 600 and cut down to what the clock needs)
  BricolageGrotesque[opsz,wdth,wght].ttf        ofl/bricolagegrotesque (only the letters of the wordmark)
  OFL-*.txt                                     the licence files from the same folders

Made here:
  abs_kids_player/assets/fonts/*.ttf + OFL-*.txt
  abs_kids_player/assets/oled/franz-<mood>.png  Franz for the OLED, 62 px, 16 grey levels
  abs_kids_player/assets/oled/splash-*.bin      boot splash, packed for the panel (zlib)
  abs_kids_player/assets/icon-*.png, apple-touch-icon.png, franz-icon.svg   web app icons
"""

from __future__ import annotations

import argparse
import io
import shutil
import sys
import zlib
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import cairosvg  # noqa: E402
from fontTools.subset import Options, Subsetter  # noqa: E402
from fontTools.ttLib import TTFont  # noqa: E402
from fontTools.varLib.instancer import instantiateVariableFont  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

from abs_kids_player import franz_mascot  # noqa: E402

ASSETS = ROOT / "abs_kids_player" / "assets"
FLIEDER = "#E9DDF7"


def build_fonts(source: Path) -> None:
    target = ASSETS / "fonts"
    target.mkdir(parents=True, exist_ok=True)
    for name in ("Andika-Bold.ttf", "Andika-Regular.ttf"):
        shutil.copyfile(source / name, target / name)
    mono = TTFont(source / "JetBrainsMono[wght].ttf")
    instantiateVariableFont(mono, {"wght": 600}, inplace=True)
    subset(mono, "0123456789:-–+%/ .,KkAaPpMm", target / "JetBrainsMono-SemiBold.ttf")
    wordmark = TTFont(source / "BricolageGrotesque[opsz,wdth,wght].ttf")
    instantiateVariableFont(wordmark, {"opsz": 48, "wdth": 100, "wght": 800}, inplace=True)
    subset(wordmark, "franzPROmi ", target / "Bricolage-Wordmark.ttf")
    for licence in source.glob("OFL-*.txt"):
        shutil.copyfile(licence, target / licence.name)


def subset(font: TTFont, characters: str, path: Path) -> None:
    options = Options()
    options.layout_features = ["kern"]
    options.name_IDs = ["*"]
    subsetter = Subsetter(options)
    subsetter.populate(text=characters)
    subsetter.subset(font)
    font.save(path)


def svg_picture(svg: str, width: int, height: int) -> Image.Image:
    png = cairosvg.svg2png(bytestring=svg.encode(), output_width=width * 4, output_height=height * 4)
    return Image.open(io.BytesIO(png)).convert("RGBA").resize((width, height), Image.LANCZOS)


def build_faces() -> None:
    target = ASSETS / "oled"
    target.mkdir(parents=True, exist_ok=True)
    height = 62
    width = round(height * 132 / 134)
    for mood in franz_mascot.MOODS:
        picture = svg_picture(franz_mascot.svg(mood, franz_mascot.OLED), width, height).convert("L")
        picture.point(lambda value: (value // 17) * 17).save(target / f"franz-{mood}.png", optimize=False)


def build_icons() -> None:
    def icon(size: int, scale: float) -> Image.Image:
        canvas = Image.new("RGBA", (size, size), FLIEDER)
        franz_height = round(size * scale)
        franz_width = round(franz_height * 132 / 134)
        franz = svg_picture(franz_mascot.svg("happy"), franz_width, franz_height)
        canvas.alpha_composite(franz, ((size - franz_width) // 2, (size - franz_height) // 2 + round(size * 0.01)))
        return canvas.convert("RGB")

    icon(192, 0.80).save(ASSETS / "icon-192.png")
    icon(512, 0.80).save(ASSETS / "icon-512.png")
    icon(512, 0.62).save(ASSETS / "icon-maskable-512.png")
    icon(180, 0.80).save(ASSETS / "apple-touch-icon.png")
    favicon = franz_mascot.svg("happy").replace(
        'viewBox="-4 -22 132 134">', 'viewBox="-4 -22 132 134"><rect x="-4" y="-22" width="132" height="134" rx="30" fill="' + FLIEDER + '"/>', 1
    )
    (ASSETS / "franz-icon.svg").write_text(favicon, encoding="utf-8")


def build_splash() -> None:
    """The boot splash is drawn by the same code as the running player, then packed for the panel."""
    from abs_kids_player import appliance_io
    from abs_kids_player import oled_art
    from abs_kids_player.rotary_ui import SplashFrame

    display = object.__new__(appliance_io.Sh1122Display)
    display.image = Image.new("L", (256, 64), 0)
    display.draw = ImageDraw.Draw(display.image)
    display.battery = None
    display.flush = lambda: None
    for name, badge in (("franz", ""), ("franzpro", "PRO")):
        oled_art._fonts.clear()
        with patch.object(oled_art, "product_badge", return_value=badge):
            display._last_frame = None
            display.show(SplashFrame("chapter"))
        packed = appliance_io.pack_sh1122(display.image)
        (ASSETS / "oled" / f"splash-{name}.bin").write_bytes(zlib.compress(bytes(packed), 9))
        display.image.save(ASSETS / "oled" / f"splash-{name}.png")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--fonts", type=Path, help="folder with the source fonts (skip to keep the shipped ones)")
    arguments = parser.parse_args()
    if arguments.fonts:
        build_fonts(arguments.fonts)
    build_faces()
    build_icons()
    build_splash()
    print("assets written to", ASSETS)


if __name__ == "__main__":
    main()
