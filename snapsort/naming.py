"""Turn OCR lines into a short, human-friendly filename.

Rules (from the product spec, tightened):

* Only consider roughly the first 12 lines of recognised text.
* Skip pure numbers, timestamps, dates, URLs, e-mail addresses, file paths and
  UI chrome words (File / Edit / View / Window / Help …).
* Prefer a *heading-like* line: mid-length, few digits/punctuation, title case
  or predominantly words. A heading that sits above body text wins over one
  that sits below it.
* Output ``Words-joined-with-hyphens_YYYY-MM-DD_NNNN.ext`` — at most 5 words and
  60 characters for the words part, ASCII letters/digits/hyphens/dots only.
* When nothing useful exists, fall back to ``Screenshot_YYYY-MM-DD_NNNN.ext``
  (a plain dated name — never an invented one).
"""

from __future__ import annotations

import difflib
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from typing import Iterable, Sequence

# Words that are chrome, not content.
UI_WORDS: frozenset[str] = frozenset(
    """
    file edit view window help insert format tools table slide arrange
    bookmarks history develop share close minimize zoom fullscreen save
    print undo redo cut copy paste select all find search settings
    preferences about quit hide services chrome safari firefox arc brave
    edge opera screenshot screenshots snapsort capture copy saved to
    imagine app menu bar dock spotlight notifications control center
    untitled new open document page home back forward reload stop
    inbox sent drafts archive spam trash starred important compose reply
    reply all forward more less show hide sidebar toolbar status bar
    tab tabs window windows screen shot clean shot
    """.split()
)

# Two-word chrome phrases handled before tokenising.
UI_PHRASES: tuple[str, ...] = (
    "screen shot",
    "clean shot",
    "copy to clipboard",
    "saved to clipboard",
    "screen recording",
    "control center",
    "notification center",
    "menu bar",
    "status bar",
    "tab bar",
    "tool bar",
    "search bar",
    "address bar",
    "file edit view",
    "edit view window",
)

_STOPWORDS = frozenset(
    "a an the and or of to in on for with at by from is are was were be been".split()
)

_ASCII_MAP = {
    "’": "'", "‘": "'", "“": '"', "”": '"', "–": "-", "—": "-", "…": "...",
    "→": "->", "←": "<-", "•": " ", "·": " ", "×": "x", "©": "(c)", "®": "(r)",
    "€": "EUR", "£": "GBP", "₹": "INR", "$": "USD", "¥": "JPY", "°": "",
}

_URL_RE = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)
_EMAIL_RE = re.compile(r"\S+@\S+\.\S+")
_PATH_RE = re.compile(r"(?:^|\s)(?:~|\.{1,2})?/[^\s]+")
_INVISIBLE_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060\ufeff]")
_DATEISH_RE = re.compile(
    r"""^\s* (
        \d{4}-\d{1,2}-\d{1,2}          # 2026-12-13
      | \d{1,2}[/.]\d{1,2}[/.]\d{2,4}  # 13/12/2026
      | \d{1,2}:\d{2} (?: :\d{2} )? (?:\s?[ap]\.?m\.?)?   # 00:15, 1:05 pm
      | \d{1,2}\s?(?:am|pm)            # 3pm
      | (?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d{1,2},?\s*\d{0,4}
      | \d{1,2}\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s*\d{0,4}
    ) \s* $""",
    re.IGNORECASE | re.VERBOSE,
)
_NUMBERISH_RE = re.compile(r"^[\s\d.,:;/%+\-—–()₹$€£#*×xX|\\]+$")
_MOSTLY_SYMBOL_RE = re.compile(r"^[\W_]+$")


@dataclass(frozen=True)
class OcrLine:
    """One recognised line of text.

    ``height`` is the line's bounding-box height in pixels. Headings are
    rendered much larger than body text, which makes this the single most
    reliable "is this a heading?" signal — far better than guessing from words.
    ``0`` means "unknown" (e.g. a text sidecar) and disables the size bonus.
    """

    text: str
    confidence: float = 1.0
    height: float = 0.0

    @property
    def clean(self) -> str:
        return normalize_text(self.text)


@dataclass(frozen=True)
class NameDecision:
    """Result of the naming heuristic."""

    kind: str                 # "heading" | "fallback"
    words: str                # safe words joined with hyphens ("" for fallback)
    token: str                # the line the words came from (for the index)
    score: float              # heuristic score, for debugging

    @property
    def is_fallback(self) -> bool:
        return self.kind == "fallback"


def normalize_text(text: str) -> str:
    """Collapse whitespace, unify dashes/quotes and strip zero-width characters."""
    cleaned = _INVISIBLE_RE.sub("", text or "")
    for bad, good in _ASCII_MAP.items():
        cleaned = cleaned.replace(bad, good)
    cleaned = cleaned.replace("\u00a0", " ")
    return re.sub(r"\s+", " ", cleaned).strip()


def ascii_fold(text: str) -> str:
    """Best-effort transliteration (é -> e, ü -> u, Devanagari kept then dropped)."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _strip_noise(line: str) -> str:
    text = _URL_RE.sub(" ", line)
    text = _EMAIL_RE.sub(" ", text)
    text = _PATH_RE.sub(" ", text)
    return re.sub(r"\s+", " ", text).strip(" \t|·•-—–_")


def is_noise(line: str) -> bool:
    """True for lines that can never be a useful name (numbers, dates, URLs, chrome)."""
    text = normalize_text(line)
    if not text or len(text) < 2:
        return True
    if _NUMBERISH_RE.match(text) or _MOSTLY_SYMBOL_RE.match(text):
        return True
    if _DATEISH_RE.match(text):
        return True
    # A line that is *only* a URL/e-mail/filesystem path is noise. If real
    # words remain around it, the line survives (see _strip_noise).
    if not _strip_noise(text):
        return True
    lowered = ascii_fold(text).lower()
    for phrase in UI_PHRASES:
        if lowered == phrase or lowered.startswith(phrase + " "):
            return True
    words = re.findall(r"[^\W\d_]+", lowered)
    if words and all(word in UI_WORDS for word in words):
        return True
    # Menus separated by several spaces ("File   Edit   View") collapse above;
    # treat 3+ menu-ish words as chrome.
    if len(words) >= 3 and sum(word in UI_WORDS for word in words) == len(words):
        return True
    return False


def _word_count(text: str) -> int:
    return len(re.findall(r"[A-Za-z0-9][A-Za-z0-9'&+.]*", ascii_fold(text)))


def _digit_ratio(text: str) -> float:
    digits = sum(ch.isdigit() for ch in text)
    return digits / max(1, len(text))


def score_line(
    line: str,
    index: int,
    total: int,
    confidence: float = 1.0,
    *,
    size_ratio: float = 1.0,
) -> float:
    """Score how heading-like *line* is. Higher is better; 0 means unusable."""
    text = _strip_noise(normalize_text(line))
    if is_noise(text):
        return 0.0
    words = _word_count(text)
    if words == 0:
        return 0.0
    score = 10.0
    # Position prior: a screenshot's title sits near the top, its body below.
    # (The menu bar has already been filtered out as noise by this point, so
    # index 0/1 is the title area, not the chrome.)
    if index == 0:
        score += 6.0
    elif index == 1:
        score += 4.5
    elif index == 2:
        score += 3.0
    elif index < 6:
        score += 1.5
    elif index >= 10:
        score -= 1.5
    # Heading length: 2..10 words is ideal.
    if 2 <= words <= 10:
        score += 2.5
    elif words == 1:
        score += 0.5
    elif words > 16:
        score -= 6.0
    # Sentence-like lines (lots of punctuation) are probably body text.
    punctuation = text.count(",") + text.count(";") + text.count(":") + text.count("(")
    score -= min(4.0, punctuation * 0.9)
    score -= min(3.0, _digit_ratio(text) * 12.0)
    if len(text) > 70:
        score -= 3.0
    if text.endswith((".", "?", "!")) and words > 6:
        score -= 2.0
    if text.isupper() and len(text) > 6:
        score += 0.5
    # Typography is the strongest signal: a line set noticeably larger than the
    # body of the screenshot is the title, whatever the words are. A 1.4x
    # heading outweighs everything above; body text at 1.0x gets nothing.
    if size_ratio >= 1.25:
        score += min(24.0, (size_ratio - 1.0) * 34.0)
    elif size_ratio and size_ratio < 0.8:
        score -= 3.0  # tiny print (footers, captions)
    # OCR confidence matters, but a great heading read at 0.7 still wins.
    score += (confidence - 0.6) * 6.0
    if confidence < 0.45:
        score -= 5.0
    return score


def choose_heading(
    lines: Sequence[OcrLine],
    *,
    max_lines: int = 12,
    min_confidence: float = 0.6,
) -> NameDecision:
    """Pick the best heading-like line from the first ``max_lines`` lines."""
    usable = [line for line in lines if line.clean][: max(1, max_lines)]
    if not usable:
        return NameDecision("fallback", "", "", 0.0)

    # Median line height is a good proxy for "body text size" on this screen.
    heights = sorted(line.height for line in usable if line.height > 0)
    median_height = heights[len(heights) // 2] if heights else 0.0

    best: tuple[float, int, OcrLine] | None = None
    for index, line in enumerate(usable):
        if line.confidence < min_confidence:
            continue
        if line.height > 0 and median_height > 0:
            size_ratio = line.height / median_height
        else:
            size_ratio = 1.0
        score = score_line(
            line.clean, index, len(usable), line.confidence, size_ratio=size_ratio
        )
        if score <= 0:
            continue
        if best is None or score > best[0]:
            best = (score, index, line)

    if best is None:
        return NameDecision("fallback", "", "", 0.0)

    score, _, line = best
    words = make_safe_words(line.clean)
    if not words:
        return NameDecision("fallback", "", "", 0.0)
    return NameDecision("heading", words, normalize_text(line.text), score)


def make_safe_words(text: str, max_words: int = 5, max_chars: int = 60) -> str:
    """Convert a heading into ``Payment-failed-error`` style safe words."""
    cleaned = _strip_noise(normalize_text(text))
    folded = ascii_fold(cleaned)
    # Keep letters/digits; everything else separates words.
    tokens = re.findall(r"[A-Za-z0-9]+", folded)
    if not tokens:
        return ""
    if all(token.isdigit() for token in tokens):
        return ""
    if len(tokens) > 1:
        tokens = [t for t in tokens if t.lower() not in _STOPWORDS] or tokens
    # Drop a leading standalone number ("3 Payment failed" -> "Payment failed").
    while len(tokens) > 1 and tokens[0].isdigit():
        tokens.pop(0)
    selected = tokens[:max_words]
    # Respect the character budget by dropping trailing words.
    while len(selected) > 1 and len("-".join(selected)) > max_chars:
        selected.pop()
    words = "-".join(selected)[:max_chars].strip("-")
    # A pure number or single 1-char token is not a useful name.
    if not words or words.isdigit() or len(words) < 2:
        return ""
    if words.lower() in UI_WORDS:
        return ""
    if words[0].isdigit() and words.replace("-", "").isdigit():
        return ""
    return words


def dated_filename(
    words: str,
    when: datetime,
    extension: str,
    counter: int = 1,
) -> str:
    """Build the final filename from the chosen words.

    Example: ``("Payment-failed-error", 2026-12-13 00:15, ".png", 1)`` ->
    ``Payment-failed-error_2026-12-13_0015.png``.
    """
    if not extension.startswith("."):
        extension = "." + extension
    base = words or "Screenshot"
    suffix = f"_{when:%Y-%m-%d}_{when:%H%M}"
    if counter > 1:
        suffix += f"-{counter}"
    return f"{base}{suffix}{extension.lower()}"


def best_collision_base(original_stem: str, proposed_stem: str) -> str:
    """Decide the base words when a name already exists.

    The spec asks for ``-2``, ``-3`` suffixes. We also protect against a
    screenshot that already carries our date suffix (``Screenshot_2026-12-13``
    from a previous run) producing ``Screenshot_2026-12-13_0015`` twice: in that
    case the *new* text wins and the old file keeps its name (no clobbering).
    """
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_fold(original_stem).lower()).strip("-")
    proposed = re.sub(r"[^a-z0-9]+", "-", ascii_fold(proposed_stem.replace("_", " ")).lower()).strip("-")
    if slug and proposed:
        ratio = difflib.SequenceMatcher(None, slug, proposed).ratio()
        if ratio > 0.9 and proposed in slug:
            return proposed
    return proposed


def dedupe_key(words: str) -> str:
    """Normalised key used to detect near-duplicate names in tests/debugging."""
    return re.sub(r"[^a-z0-9]+", "-", ascii_fold(words).lower()).strip("-")


def iter_clean_lines(lines: Iterable[OcrLine]) -> Iterable[OcrLine]:
    for line in lines:
        if line.clean:
            yield line
