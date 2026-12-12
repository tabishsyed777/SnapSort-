"""Unit tests for the rename heuristic."""

from __future__ import annotations

from datetime import datetime

import pytest

from snapsort.naming import (
    OcrLine,
    UI_WORDS,
    ascii_fold,
    choose_heading,
    dated_filename,
    is_noise,
    make_safe_words,
    normalize_text,
)


def lines(*texts: str, conf: float = 0.98) -> list[OcrLine]:
    return [OcrLine(t, conf) for t in texts]


class TestNoiseFilter:
    @pytest.mark.parametrize(
        "text",
        [
            "3",
            "1, 2, 3",
            "42%",
            "00:15",
            "00:15:10",
            "2026-12-13",
            "13/12/2026",
            "3:05 pm",
            "Dec 13, 2026",
            "https://example.com/foo",
            "www.example.com",
            "tabish@example.com",
            "/Users/tabish/Desktop/a.png",
            "File   Edit   View   Window   Help",
            "Safari  File  Edit  View",
            "•••",
            "—",
        ],
    )
    def test_ui_and_numeric_lines_are_noise(self, text):
        assert is_noise(text), text

    @pytest.mark.parametrize(
        "text",
        [
            "Payment failed",
            "Team leaderboard standings",
            "Quarterly revenue report",
            "Design review notes",
            "Error: card declined",
        ],
    )
    def test_real_headings_are_not_noise(self, text):
        assert not is_noise(text), text


class TestChooseHeading:
    def test_picks_title_over_body(self):
        decision = choose_heading(
            lines(
                "Safari   File   Edit   View   History   Bookmarks   Window   Help",
                "Payment failed",
                "Your card was declined by the issuer.",
                "Error code: card_declined",
            )
        )
        assert decision.kind == "heading"
        assert decision.words == "Payment-failed"

    def test_ui_words_only_means_fallback(self):
        decision = choose_heading(
            lines("File   Edit   View", "Window", "Help", "Settings")
        )
        assert decision.is_fallback
        assert decision.words == ""

    def test_empty_ocr_means_fallback(self):
        assert choose_heading([]).is_fallback
        assert choose_heading(lines("   ", "\t")).is_fallback

    def test_low_confidence_is_ignored(self):
        decision = choose_heading(
            lines("Garbled pixels xyz", conf=0.30), min_confidence=0.6
        )
        assert decision.is_fallback

    def test_large_type_wins_even_if_later(self):
        decision = choose_heading(
            [
                OcrLine("Body copy that is fairly long and reads like a sentence.", 0.99, 18),
                OcrLine("Tiny footer note", 0.99, 14),
                OcrLine("Design review", 0.99, 54),
            ]
        )
        assert decision.words == "Design-review"

    def test_only_first_twelve_lines_considered(self):
        ocr_lines = [OcrLine(f"Filler line {i}", 0.98) for i in range(12)]
        ocr_lines.append(OcrLine("The real heading", 0.99))
        assert choose_heading(ocr_lines, max_lines=12).words != "The-real-heading"

    def test_max_five_words(self):
        decision = choose_heading(
            lines("Weekly engineering leadership sync meeting notes")
        )
        assert decision.words.count("-") <= 4
        assert len(decision.words) <= 60

    def test_non_ascii_is_transliterated(self):
        decision = choose_heading(lines("Café résumé naïve"))
        assert decision.words is not None
        assert decision.words.isascii()


class TestSafeWords:
    def test_safe_characters_only(self):
        assert make_safe_words('Payment <failed> "error"!') == "Payment-failed-error"

    def test_symbols_and_emoji_dropped(self):
        assert make_safe_words("✓✓✓") == ""
        assert make_safe_words("💰 💰") == ""

    def test_numbers_stripped_from_front(self):
        assert make_safe_words("3 Payment failed") == "Payment-failed"

    def test_all_numbers_rejected(self):
        assert make_safe_words("2026 12 13") == ""

    def test_character_cap(self):
        long = "supercalifragilisticexpialidocious antidestinationarianism pneumonoultramicroscopicsilicovolcanoconiosis"
        assert len(make_safe_words(long)) <= 60

    def test_word_cap(self):
        assert make_safe_words("one two three four five six seven").count("-") == 4

    def test_stopwords_removed(self):
        assert make_safe_words("The report of the year") in {"report-year", "report-The-year"}

    def test_ui_word_alone_rejected(self):
        assert make_safe_words("Settings") == ""


class TestDatedFilename:
    def test_spec_example_shape(self):
        name = dated_filename("Payment-failed-error", datetime(2026, 12, 13, 0, 15), ".png")
        assert name == "Payment-failed-error_2026-12-13_0015.png"

    def test_counter_suffix(self):
        name = dated_filename("Invoice", datetime(2026, 12, 13, 0, 15), ".png", counter=2)
        assert name == "Invoice_2026-12-13_0015-2.png"

    def test_fallback_uses_screenshot_word(self):
        assert dated_filename("", datetime(2026, 12, 13, 9, 5), ".png") == "Screenshot_2026-12-13_0905.png"

    def test_extension_lowercased(self):
        assert dated_filename("Hi", datetime(2026, 1, 1, 1, 1), ".PNG").endswith(".png")


class TestNormalisation:
    def test_collapses_whitespace(self):
        assert normalize_text("  a \n\t b  ") == "a b"

    def test_curly_quotes_and_dashes(self):
        assert normalize_text("don’t — do") == "don't - do"

    def test_zero_width_removed(self):
        assert normalize_text("a\u200bb") == "ab"

    def test_ascii_fold(self):
        assert ascii_fold("Café") == "Cafe"

    def test_ui_words_frozenset_nonempty(self):
        assert "file" in UI_WORDS and "edit" in UI_WORDS
