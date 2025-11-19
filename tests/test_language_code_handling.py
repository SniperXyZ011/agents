"""
Test language code handling with country suffixes (e.g., en-US, hi-IN).
"""

from unittest.mock import Mock

import pytest

from livekit.agents.voice.interruption_handler import InterruptionHandler


class MockSession:
    """Mock AgentSession for testing."""

    def __init__(self):
        self._callbacks = {}

    def on(self, event: str, callback):
        if event not in self._callbacks:
            self._callbacks[event] = []
        self._callbacks[event].append(callback)

    def off(self, event: str, callback):
        if event in self._callbacks:
            self._callbacks[event].remove(callback)


def test_language_code_with_country_suffix():
    """Test that language codes with country suffixes (en-US, hi-IN) are handled correctly."""
    session = MockSession()
    handler = InterruptionHandler(
        session,
        ignored_words=["uh", "umm"],
        enable_multi_language=True,
        language_word_lists={
            "en": ["uh", "umm", "okay"],
            "hi": ["haan", "achha"],
        },
    )

    # Simulate agent speaking
    handler._tts_tracker._is_speaking = True

    # Test en-US (should match "en" list)
    allow, reason = handler.should_allow_interruption("okay", 0.9, "en-US")
    assert allow is False
    assert reason == "filler_only"

    # Test en-GB (should match "en" list)
    allow, reason = handler.should_allow_interruption("umm", 0.9, "en-GB")
    assert allow is False
    assert reason == "filler_only"

    # Test hi-IN (should match "hi" list)
    allow, reason = handler.should_allow_interruption("haan", 0.9, "hi-IN")
    assert allow is False
    assert reason == "filler_only"

    # Test non-filler with country code
    allow, reason = handler.should_allow_interruption("stop", 0.9, "en-US")
    assert allow is True
    assert reason == "contains_non_filler"


def test_language_code_case_insensitive():
    """Test that language codes are case-insensitive."""
    session = MockSession()
    handler = InterruptionHandler(
        session,
        ignored_words=["uh"],
        enable_multi_language=True,
        language_word_lists={
            "en": ["okay"],
        },
    )

    handler._tts_tracker._is_speaking = True

    # Test various case combinations
    for lang_code in ["EN-US", "en-us", "En-Us", "EN-us"]:
        allow, reason = handler.should_allow_interruption("okay", 0.9, lang_code)
        assert allow is False, f"Failed for language code: {lang_code}"
        assert reason == "filler_only"


def test_unknown_country_code_falls_back():
    """Test that unknown country codes fall back to base language."""
    session = MockSession()
    handler = InterruptionHandler(
        session,
        ignored_words=["uh"],
        enable_multi_language=True,
        language_word_lists={
            "en": ["okay"],
        },
    )

    handler._tts_tracker._is_speaking = True

    # Test with unknown country code (should still match "en")
    allow, reason = handler.should_allow_interruption("okay", 0.9, "en-ZZ")
    assert allow is False
    assert reason == "filler_only"


if __name__ == "__main__":
    test_language_code_with_country_suffix()
    test_language_code_case_insensitive()
    test_unknown_country_code_falls_back()
    print("✓ All language code handling tests passed!")
