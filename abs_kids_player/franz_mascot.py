"""Franz, the mascot (kawaii style, ears = the two knobs on the right like on the player).

Pure SVG text, no dependencies: the web page inlines it, tools/make_assets.py
turns it into the app icons and the OLED pictures (assets/oled/*.png).
Moods: happy (winks), play, sleep, drowsy, wide, awake.
"""

from __future__ import annotations


COL = dict(body="#9A6CD6", line="#2E1946", knob="#F2C230", eye="#2E1946", shine="#FFFFFF",
           blush="#F4B6D2", mouth="#2E1946", tongue="#E88AAE", led="#F2C230", fx="#2E1946", bg="none")
OLED = dict(body="#5A5A5A", line="#E8E8E8", knob="#9A9A9A", eye="#000000", shine="#FFFFFF",
            blush="#9A9A9A", mouth="#000000", tongue="#9A9A9A", led="#E8E8E8", fx="#E8E8E8", bg="#000000")

def eye_open(cx, cy, c, big=False):
    rx, ry = (11, 13) if not big else (12.5, 15)
    return (f'<ellipse cx="{cx}" cy="{cy}" rx="{rx}" ry="{ry}" fill="{c["eye"]}"/>'
            f'<circle cx="{cx-4}" cy="{cy-5}" r="{4.6 if not big else 5.2}" fill="{c["shine"]}"/>'
            f'<circle cx="{cx+4}" cy="{cy+5}" r="2.2" fill="{c["shine"]}"/>')

def eye_wide(cx, cy, c):   # "aufgerissen": white eyeball ring, small pupil
    return (f'<ellipse cx="{cx}" cy="{cy}" rx="13" ry="15" fill="{c["shine"]}" stroke="{c["line"]}" stroke-width="3"/>'
            f'<circle cx="{cx}" cy="{cy+1}" r="6.5" fill="{c["eye"]}"/><circle cx="{cx-2}" cy="{cy-2}" r="2.2" fill="{c["shine"]}"/>')

def eye_happy(cx, cy, c):  # ^ closed happy
    return f'<path d="M{cx-10} {cy+4} Q{cx} {cy-10} {cx+10} {cy+4}" stroke="{c["eye"]}" stroke-width="5.5" fill="none" stroke-linecap="round"/>'

def eye_sleep(cx, cy, c):  # ︶ closed sleeping
    return f'<path d="M{cx-10} {cy-1} Q{cx} {cy+9} {cx+10} {cy-1}" stroke="{c["eye"]}" stroke-width="5" fill="none" stroke-linecap="round"/>'

def eye_drowsy(cx, cy, c):  # half open, lid curving down
    return (f'<path d="M{cx-11} {cy-1} Q{cx} {cy-5} {cx+11} {cy-1} A11 12 0 0 1 {cx-11} {cy-1} Z" fill="{c["eye"]}"/>'
            f'<circle cx="{cx-3}" cy="{cy+3}" r="3" fill="{c["shine"]}"/>')

def letter_z(x: float, y: float, size: float, colour: str) -> str:
    """A drawn "z" (no font needed)."""
    w, h = size * 0.62, size * 0.62
    return (f'<path d="M{x:.1f} {y - h:.1f} h{w:.1f} l{-w:.1f} {h:.1f} h{w:.1f}" stroke="{colour}" '
            f'stroke-width="{size * 0.17:.1f}" fill="none" stroke-linecap="round" stroke-linejoin="round"/>')


def svg(mood: str = "happy", c: dict | None = None, extras: bool = True, size: str = "") -> str:
    c = c or COL
    lx, rx, ey = 41, 79, 62
    s = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="-4 -22 132 134"{size}>']
    if c["bg"] != "none":
        s.append(f'<rect x="-4" y="-22" width="132" height="134" fill="{c["bg"]}"/>')
    # ears = the two knobs, on the right like on the real player
    for kx in (66, 90):
        s.append(f'<rect x="{kx}" y="8" width="18" height="22" rx="6" fill="{c["knob"]}" stroke="{c["line"]}" stroke-width="4"/>')
        s.append(f'<path d="M{kx+6} 13 V22 M{kx+12} 13 V22" stroke="{c["line"]}" stroke-width="2" stroke-linecap="round" opacity=".55"/>')
    s.append(f'<rect x="6" y="24" width="112" height="80" rx="28" fill="{c["body"]}" stroke="{c["line"]}" stroke-width="5"/>')
    # cheeks
    if mood not in ("wide",):
        for bx in (24, 96):
            s.append(f'<ellipse cx="{bx}" cy="{ey+16}" rx="8" ry="4.5" fill="{c["blush"]}" opacity=".85"/>')
    # eyes
    if mood == "happy":
        s.append(eye_happy(lx, ey, c) + eye_open(rx, ey, c))            # wink (left eye closed)
    elif mood == "play":
        s.append(eye_happy(lx, ey, c) + eye_happy(rx, ey, c))
    elif mood == "sleep":
        s.append(eye_sleep(lx, ey, c) + eye_sleep(rx, ey, c))
    elif mood == "drowsy":
        s.append(eye_sleep(lx, ey, c) + eye_drowsy(rx, ey, c))
    elif mood == "wide":
        s.append(eye_wide(lx, ey - 2, c) + eye_wide(rx, ey - 2, c))
    elif mood == "awake":
        s.append(eye_open(lx, ey, c) + eye_open(rx, ey, c))
    # mouth
    m = c["mouth"]
    if mood in ("happy", "awake"):
        s.append(f'<path d="M53 81 Q57 86 60 81 Q63 86 67 81" stroke="{m}" stroke-width="3.6" fill="none" stroke-linecap="round" stroke-linejoin="round"/>')  # cat mouth ω
    elif mood == "play":
        s.append(f'<path d="M51 79 Q60 79 69 79 Q66 91 60 91 Q54 91 51 79 Z" fill="{m}"/><path d="M55 87 Q60 83 65 87 Q63 90 60 90 Q57 90 55 87Z" fill="{c["tongue"]}"/>')
    elif mood == "sleep":
        s.append(f'<ellipse cx="60" cy="84" rx="3.6" ry="4.2" fill="{m}"/>')
    elif mood == "drowsy":
        s.append(f'<path d="M55 84 Q60 81 65 84" stroke="{m}" stroke-width="3.5" fill="none" stroke-linecap="round"/>')
    elif mood == "wide":
        s.append(f'<ellipse cx="60" cy="86" rx="5.5" ry="6.5" fill="{m}"/>')
    # LED bottom right
    s.append(f'<circle cx="103" cy="92" r="3.4" fill="{c["led"]}"/>')
    if extras:
        fx = c["fx"]
        if mood == "sleep":
            # snot bubble + z z Z (top left, the ears are on the right)
            s.append(f'<circle cx="71" cy="88" r="8" fill="none" stroke="{fx}" stroke-width="2.6"/><circle cx="68" cy="85" r="2" fill="{fx}"/>')
            for x, y, sz in ((6, 14, 11), (19, 3, 14), (35, -8, 17)):
                s.append(letter_z(x, y, sz, fx))
        if mood == "drowsy":
            s.append(f'<circle cx="69" cy="86" r="5" fill="none" stroke="{fx}" stroke-width="2.4"/>'
                     + letter_z(16, 10, 14, fx))
        if mood == "wide":
            s.append(f'<path d="M10 4 l6 9 M22 -6 l2 10 M2 18 l9 4" stroke="{fx}" stroke-width="3.2" stroke-linecap="round"/>')  # surprise lines
        if mood == "play":
            s.append(f'<path d="M18 2 v-14 l10 -3 v13" stroke="{fx}" stroke-width="2.6" fill="none" stroke-linejoin="round"/>'
                     f'<ellipse cx="15" cy="3" rx="4" ry="3" fill="{fx}"/><ellipse cx="25" cy="0" rx="4" ry="3" fill="{fx}"/>')
    s.append('</svg>')
    return "".join(s)


MOODS = ("happy", "play", "sleep", "drowsy", "wide", "awake")
