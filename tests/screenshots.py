"""Render realistic macOS-style screenshots for tests and QA.

Each fixture is a PNG that looks like a real UI capture (menu bar, window
chrome, heading, body). ``render()`` also returns the text lines it drew, which
is exactly the "ground truth" OCR would produce. Tests can therefore:

* use ``Image`` + ``TEXT`` mode to test naming/search deterministically and fast, or
* use ``Image`` + ``RapidOCR`` to exercise the real OCR path on the same image.

``WINDOW``/``NUMBERED`` control the filename, so the same content can be used to
test collisions (``real-copy.png`` vs ``real-copy-2.png``).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

FONT_DIR = Path("/usr/share/fonts/truetype/dejavu")
LIGHT_BG = "#f6f7f9"
INK = "#17181c"
MUTED = "#55585f"
MENU_BG = "#ececee"

MENU_BAR = "Safari   File   Edit   View   History   Bookmarks   Window   Help"


@dataclass
class Fixture:
    """One screenshot fixture."""

    key: str
    heading: str | None
    body: list[str] = field(default_factory=list)
    menu_bar: bool = True
    width: int = 1600
    height: int = 1000
    confidence: float = 0.98

    def lines(self) -> list[str]:
        out: list[str] = []
        if self.menu_bar:
            out.append(MENU_BAR)
        if self.heading:
            out.append(self.heading)
        out.extend(self.body)
        return out

    def sidecar_text(self) -> str:
        """Sidecar format: ``text<TAB>confidence`` per line (see ocr/text.py)."""
        return "".join(f"{line}\t{self.confidence}\n" for line in self.lines())


FIXTURES: dict[str, Fixture] = {
    # 1. A checkout error — the classic "what did that error say?" screenshot.
    "payment_error": Fixture(
        "payment_error",
        "Payment failed",
        [
            "Your card was declined by the issuer.",
            "Error code: card_declined",
            "Try another payment method or contact your bank.",
            "Reference: 4029-1173",
        ],
    ),
    # 2. A leaderboard — used to prove partial-word search ("leaderb").
    "leaderboard": Fixture(
        "leaderboard",
        "Team leaderboard standings",
        [
            "Rank   Player             Score",
            "1      Ada Lovelace       9,820",
            "2      Grace Hopper       9,140",
            "3      Alan Turing        8,770",
            "Updated 3 minutes ago",
        ],
    ),
    # 3. A long report paragraph — heading must win over body text.
    "revenue": Fixture(
        "revenue",
        "Quarterly revenue report",
        [
            "Revenue grew 18% quarter over quarter, driven by the",
            "self-serve plan and strong retention in the SMB segment,",
            "while enterprise pipeline coverage reached 3.1x.",
            "Prepared by the finance team, December 2026.",
        ],
    ),
    # 4. A settings page full of chrome — the UI-word filter must skip it.
    "settings": Fixture(
        "settings",
        "Notification settings",
        [
            "File   Edit   View   Window   Help",
            "General",
            "Appearance",
            "Notifications",
            "Privacy and Security",
            "Enable desktop alerts",
        ],
    ),
    # 5. No readable text at all — must fall back to a plain dated name.
    "blank": Fixture("blank", None, [], menu_bar=False),
    # 6/7. Identical content twice — must not overwrite each other.
    "duplicate_a": Fixture("duplicate_a", "Invoice for December"),
    "duplicate_b": Fixture("duplicate_b", "Invoice for December"),
    # A photo-like image that is NOT named like a screenshot (must be ignored).
    "holiday_photo": Fixture(
        "holiday_photo",
        None,
        [],
        menu_bar=False,
        width=1200,
        height=800,
    ),
}


def _font(size: int, bold: bool = False):
    from PIL import ImageFont

    names = ["DejaVuSans-Bold.ttf", "DejaVuSans.ttf"] if bold else ["DejaVuSans.ttf"]
    for name in names:
        candidate = FONT_DIR / name
        if candidate.exists():
            return ImageFont.truetype(str(candidate), size)
    return ImageFont.load_default()  # pragma: no cover - dev machines


def render(fixture: Fixture, path: Path, *, image: bool = True) -> Path:
    """Write the screenshot PNG and (when ``image=False``) its OCR sidecar.

    ``image=False`` means "use the deterministic sidecar instead of real OCR";
    the PNG is still written because the pipeline must always move real files.
    """
    from PIL import Image, ImageDraw

    path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (fixture.width, fixture.height), LIGHT_BG)
    draw = ImageDraw.Draw(img)
    y = 0
    if fixture.menu_bar:
        draw.rectangle([0, 0, fixture.width, 34], fill=MENU_BG)
        draw.text((16, 8), MENU_BAR, font=_font(15), fill="#3a3d42")
        y = 70
    else:
        y = 90
    if fixture.heading:
        draw.text((70, y), fixture.heading, font=_font(40, bold=True), fill=INK)
        y += 78
        draw.line([70, y - 18, fixture.width - 70, y - 18], fill="#d8d9dd", width=2)
    for line in fixture.body:
        draw.text((70, y), line, font=_font(22), fill=MUTED)
        y += 42
    if not fixture.heading and not fixture.body and not fixture.menu_bar:
        # A photo-ish gradient so it is a real image, not a blank canvas.
        for row in range(0, fixture.height, 4):
            shade = 190 + int(50 * (row / fixture.height))
            draw.rectangle([0, row, fixture.width, row + 4], fill=(shade, shade - 10, shade - 20))
    img.save(path, "PNG")
    if not image:
        Path(str(path) + ".txt").write_text(fixture.sidecar_text(), encoding="utf-8")
    return path


def spread_timestamps(paths: list[Path], *, start: datetime | None = None, step_seconds: int = 97) -> None:
    """Give files distinct, increasing mtimes so 'most recent' ordering is stable."""
    import os

    base = start or datetime(2026, 12, 1, 9, 0, 0)
    for index, path in enumerate(paths):
        stamp = (base + timedelta(seconds=index * step_seconds)).timestamp()
        for candidate in (path, Path(str(path) + ".txt")):
            if candidate.exists():
                os.utime(candidate, (stamp, stamp))


def write_fixture_set(
    folder: Path,
    keys: list[str] | None = None,
    *,
    image: bool = True,
    names: dict[str, str] | None = None,
) -> dict[str, Path]:
    """Render several fixtures with macOS-style screenshot names.

    ``names`` overrides the generated filename per fixture key.
    """
    folder.mkdir(parents=True, exist_ok=True)
    chosen = keys or list(FIXTURES)
    created: dict[str, Path] = {}
    stamp = datetime(2026, 12, 13, 0, 15, 0)
    for offset, key in enumerate(chosen):
        fixture = FIXTURES[key]
        when = stamp + timedelta(minutes=offset)
        default_name = f"Screenshot {when:%Y-%m-%d} at {when:%H.%M}.{10 + offset:02d}.png"
        filename = (names or {}).get(key, default_name)
        path = folder / filename
        created[key] = render(fixture, path, image=image)
    step = 1
    spread_timestamps(list(created.values()), start=datetime(2026, 12, 1, 9, 0), step_seconds=step)
    return created


def make_plain_png(path: Path, text: str = "hello", size=(800, 600)) -> Path:
    """A generic non-screenshot image."""
    from PIL import Image, ImageDraw

    img = Image.new("RGB", size, "#9ec9a3")
    draw = ImageDraw.Draw(img)
    draw.text((40, 40), text, font=_font(48), fill="#123a1c")
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, "PNG")
    return path
