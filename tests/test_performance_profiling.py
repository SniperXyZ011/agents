"""
Performance profiling for interruption handler.
Verifies that filtering latency is <50ms as required.
"""

import time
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


def test_filtering_performance_simple_filler():
    """Test filtering performance with simple filler words."""
    session = MockSession()
    handler = InterruptionHandler(
        session,
        ignored_words=["uh", "umm", "hmm"],
        min_confidence=0.7,
    )

    # Simulate agent speaking
    handler._tts_tracker._is_speaking = True

    # Test cases with expected fast performance
    test_cases = [
        ("uh", 0.9, None),
        ("umm hmm", 0.85, None),
        ("wait stop", 0.95, None),
        ("uh wait", 0.9, None),
    ]

    times = []
    for transcript, confidence, language in test_cases:
        start = time.perf_counter()
        handler.should_allow_interruption(transcript, confidence, language)
        elapsed_ms = (time.perf_counter() - start) * 1000
        times.append(elapsed_ms)

    avg_time = sum(times) / len(times)
    max_time = max(times)

    print(f"\nPerformance Results:")
    print(f"  Average: {avg_time:.2f}ms")
    print(f"  Maximum: {max_time:.2f}ms")
    print(f"  Individual: {[f'{t:.2f}ms' for t in times]}")

    # Verify <50ms requirement
    assert max_time < 50.0, f"Maximum filtering time {max_time:.2f}ms exceeds 50ms requirement"
    assert avg_time < 10.0, f"Average filtering time {avg_time:.2f}ms should be well under 50ms"


def test_filtering_performance_multi_language():
    """Test filtering performance with multi-language support."""
    session = MockSession()
    handler = InterruptionHandler(
        session,
        ignored_words=["uh", "umm", "hmm"],
        min_confidence=0.7,
        enable_multi_language=True,
        language_word_lists={
            "en": ["uh", "umm", "hmm", "like"],
            "hi": ["haan", "achha", "theek"],
            "es": ["eh", "um", "este"],
        },
    )

    # Simulate agent speaking
    handler._tts_tracker._is_speaking = True

    # Test with different languages
    test_cases = [
        ("uh", 0.9, "en"),
        ("haan", 0.85, "hi"),
        ("este", 0.9, "es"),
        ("wait", 0.95, "en"),
    ]

    times = []
    for transcript, confidence, language in test_cases:
        start = time.perf_counter()
        handler.should_allow_interruption(transcript, confidence, language)
        elapsed_ms = (time.perf_counter() - start) * 1000
        times.append(elapsed_ms)

    avg_time = sum(times) / len(times)
    max_time = max(times)

    print(f"\nMulti-language Performance Results:")
    print(f"  Average: {avg_time:.2f}ms")
    print(f"  Maximum: {max_time:.2f}ms")

    # Verify <50ms requirement even with multi-language
    assert max_time < 50.0, f"Maximum filtering time {max_time:.2f}ms exceeds 50ms requirement"


def test_filtering_performance_long_transcript():
    """Test filtering performance with longer transcripts."""
    session = MockSession()
    handler = InterruptionHandler(
        session,
        ignored_words=["uh", "umm", "hmm", "like", "you know"],
        min_confidence=0.7,
    )

    # Simulate agent speaking
    handler._tts_tracker._is_speaking = True

    # Test with longer transcripts
    test_cases = [
        ("uh umm hmm like you know", 0.9, None),  # All fillers
        ("wait can you stop please", 0.95, None),  # All non-fillers
        ("uh wait umm stop hmm", 0.9, None),  # Mixed
        ("like you know I need help with something", 0.95, None),  # Mixed with content
    ]

    times = []
    for transcript, confidence, language in test_cases:
        start = time.perf_counter()
        handler.should_allow_interruption(transcript, confidence, language)
        elapsed_ms = (time.perf_counter() - start) * 1000
        times.append(elapsed_ms)

    avg_time = sum(times) / len(times)
    max_time = max(times)

    print(f"\nLong Transcript Performance Results:")
    print(f"  Average: {avg_time:.2f}ms")
    print(f"  Maximum: {max_time:.2f}ms")

    # Verify <50ms requirement even with longer transcripts
    assert max_time < 50.0, f"Maximum filtering time {max_time:.2f}ms exceeds 50ms requirement"


def test_text_normalization_performance():
    """Test text normalization performance (hot path)."""
    session = MockSession()
    handler = InterruptionHandler(session)

    test_texts = [
        "uh",
        "umm, hmm",
        "Wait! Stop!",
        "Like, you know, I mean...",
        "Can you help me with something?",
    ]

    times = []
    for text in test_texts:
        start = time.perf_counter()
        for _ in range(100):  # Run 100 times to measure
            handler._normalize_text(text)
        elapsed_ms = (time.perf_counter() - start) * 1000
        times.append(elapsed_ms / 100)  # Average per call

    avg_time = sum(times) / len(times)
    max_time = max(times)

    print(f"\nText Normalization Performance (per call):")
    print(f"  Average: {avg_time:.4f}ms")
    print(f"  Maximum: {max_time:.4f}ms")

    # Normalization should be very fast (<1ms)
    assert max_time < 1.0, f"Text normalization {max_time:.4f}ms should be <1ms"


def test_word_matching_performance():
    """Test word matching performance (hot path)."""
    session = MockSession()
    handler = InterruptionHandler(
        session,
        ignored_words=["uh", "umm", "hmm", "like", "you know", "i mean"],
    )

    test_cases = [
        (["uh"], handler._normalized_fillers),
        (["uh", "umm", "hmm"], handler._normalized_fillers),
        (["wait", "stop"], handler._normalized_fillers),
        (["uh", "wait", "umm"], handler._normalized_fillers),
    ]

    times = []
    for tokens, ignored_words in test_cases:
        start = time.perf_counter()
        for _ in range(1000):  # Run 1000 times to measure
            handler._is_filler_only(tokens, ignored_words)
        elapsed_ms = (time.perf_counter() - start) * 1000
        times.append(elapsed_ms / 1000)  # Average per call

    avg_time = sum(times) / len(times)
    max_time = max(times)

    print(f"\nWord Matching Performance (per call):")
    print(f"  Average: {avg_time:.4f}ms")
    print(f"  Maximum: {max_time:.4f}ms")

    # Word matching should be very fast (<0.1ms)
    assert max_time < 0.1, f"Word matching {max_time:.4f}ms should be <0.1ms"


if __name__ == "__main__":
    # Run performance tests
    test_filtering_performance_simple_filler()
    test_filtering_performance_multi_language()
    test_filtering_performance_long_transcript()
    test_text_normalization_performance()
    test_word_matching_performance()
    print("\n✓ All performance tests passed!")
