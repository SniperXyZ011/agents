# Copyright 2023 LiveKit, Inc.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""
Unit tests for interruption handler components.
"""

import asyncio
import os
from unittest.mock import MagicMock, Mock

import pytest

from livekit.agents.voice.interruption_config import InterruptionConfig
from livekit.agents.voice.interruption_handler import InterruptionHandler
from livekit.agents.voice.tts_state_tracker import TTSStateTracker


# Test 10.1: InterruptionHandler filtering logic


class TestInterruptionHandlerFiltering:
    """Test core filtering logic of InterruptionHandler."""

    @pytest.fixture
    def mock_session(self):
        """Create a mock AgentSession."""
        session = MagicMock()
        session.on = MagicMock()
        session.off = MagicMock()
        return session

    @pytest.fixture
    async def handler(self, mock_session):
        """Create an InterruptionHandler instance."""
        handler = InterruptionHandler(
            session=mock_session,
            ignored_words=["uh", "umm", "hmm"],
            min_confidence=0.7,
        )
        await handler.start()
        yield handler
        await handler.aclose()

    async def test_filler_only_agent_speaking_blocks(self, handler):
        """Test filler-only detection returns False when agent speaking."""
        # Set agent speaking state
        handler._tts_tracker._is_speaking = True

        # Test with filler-only transcript
        allow, reason = handler.should_allow_interruption("uh umm", confidence=0.9)

        assert allow is False
        assert reason == "filler_only"
        assert handler.metrics.ignored_fillers == 1

    async def test_filler_only_agent_quiet_allows(self, handler):
        """Test filler-only detection returns True when agent quiet."""
        # Set agent not speaking
        handler._tts_tracker._is_speaking = False

        # Test with filler-only transcript
        allow, reason = handler.should_allow_interruption("uh umm", confidence=0.9)

        assert allow is True
        assert reason == "agent_not_speaking"
        assert handler.metrics.genuine_interruptions == 1

    async def test_mixed_content_allows(self, handler):
        """Test mixed content detection returns True."""
        # Set agent speaking state
        handler._tts_tracker._is_speaking = True

        # Test with mixed content (filler + non-filler)
        allow, reason = handler.should_allow_interruption("uh wait stop", confidence=0.9)

        assert allow is True
        assert reason == "mixed_content"
        assert handler.metrics.genuine_interruptions == 1

    async def test_confidence_threshold_filtering(self, handler):
        """Test confidence threshold filtering."""
        # Set agent speaking state
        handler._tts_tracker._is_speaking = True

        # Test with low confidence
        allow, reason = handler.should_allow_interruption("hello there", confidence=0.5)

        assert allow is False
        assert reason == "low_confidence"
        assert handler.metrics.low_confidence_ignored == 1

    async def test_multi_language_filler_detection(self, mock_session):
        """Test multi-language filler detection."""
        # Create handler with multi-language support
        handler = InterruptionHandler(
            session=mock_session,
            ignored_words=["uh", "umm"],
            min_confidence=0.7,
            enable_multi_language=True,
            language_word_lists={
                "en": ["uh", "umm", "hmm"],
                "hi": ["haan", "achha"],
            },
        )
        await handler.start()

        # Set agent speaking
        handler._tts_tracker._is_speaking = True

        # Test English filler
        allow, reason = handler.should_allow_interruption("uh hmm", confidence=0.9, language="en")
        assert allow is False
        assert reason == "filler_only"

        # Test Hindi filler
        allow, reason = handler.should_allow_interruption("haan", confidence=0.9, language="hi")
        assert allow is False
        assert reason == "filler_only"

        # Test code-mixed (should check all lists)
        allow, reason = handler.should_allow_interruption("uh haan", confidence=0.9, language="en")
        assert allow is False
        assert reason == "filler_only"

        await handler.aclose()


# Test 10.2: TTSStateTracker state management


class TestTTSStateTracker:
    """Test TTS state tracking functionality."""

    @pytest.fixture
    def mock_session(self):
        """Create a mock AgentSession."""
        session = MagicMock()
        session.on = MagicMock()
        session.off = MagicMock()
        return session

    @pytest.fixture
    async def tracker(self, mock_session):
        """Create a TTSStateTracker instance."""
        tracker = TTSStateTracker(session=mock_session)
        await tracker.start()
        yield tracker
        await tracker.aclose()

    async def test_initial_state_not_speaking(self, tracker):
        """Test initial state is False (not speaking)."""
        assert tracker.is_speaking is False

    async def test_state_changes_to_speaking(self, tracker):
        """Test state changes to True on agent_state_changed to 'speaking'."""
        # Create mock event
        event = Mock()
        event.new_state = "speaking"
        event.old_state = "listening"

        # Trigger state change
        tracker._on_agent_state_changed(event)

        assert tracker.is_speaking is True

    async def test_state_changes_to_listening(self, tracker):
        """Test state changes to False on agent_state_changed to 'listening'."""
        # First set to speaking
        event = Mock()
        event.new_state = "speaking"
        event.old_state = "listening"
        tracker._on_agent_state_changed(event)
        assert tracker.is_speaking is True

        # Then change to listening
        event = Mock()
        event.new_state = "listening"
        event.old_state = "speaking"
        tracker._on_agent_state_changed(event)

        assert tracker.is_speaking is False

    async def test_speech_created_sets_speaking(self, tracker):
        """Test speech_created event sets speaking to True."""
        # Create mock event
        event = Mock()

        # Trigger speech created
        tracker._on_speech_created(event)

        assert tracker.is_speaking is True

    async def test_thread_safe_state_access(self, tracker):
        """Test thread-safe state access."""
        # Simulate concurrent access
        async def toggle_state():
            for _ in range(10):
                event = Mock()
                event.new_state = "speaking"
                event.old_state = "listening"
                tracker._on_agent_state_changed(event)
                await asyncio.sleep(0.001)
                event = Mock()
                event.new_state = "listening"
                event.old_state = "speaking"
                tracker._on_agent_state_changed(event)

        async def read_state():
            for _ in range(20):
                _ = tracker.is_speaking
                await asyncio.sleep(0.0005)

        # Run concurrent operations
        await asyncio.gather(toggle_state(), read_state())

        # Should complete without errors


# Test 10.3: Configuration loading and validation


class TestInterruptionConfig:
    """Test configuration loading and validation."""

    def test_default_values(self):
        """Test default values when env vars not set."""
        # Clear environment variables
        env_vars = [
            "ENABLE_FILLER_FILTERING",
            "IGNORED_WORDS",
            "MIN_CONFIDENCE",
            "ENABLE_MULTI_LANGUAGE",
            "LOG_LEVEL",
        ]
        original_values = {}
        for var in env_vars:
            original_values[var] = os.environ.get(var)
            if var in os.environ:
                del os.environ[var]

        try:
            config = InterruptionConfig.from_env()

            assert config.enabled is True
            assert config.ignored_words == ["uh", "umm", "hmm", "haan"]
            assert config.min_confidence == 0.7
            assert config.enable_multi_language is False
            assert config.log_level == "INFO"
        finally:
            # Restore environment variables
            for var, value in original_values.items():
                if value is not None:
                    os.environ[var] = value

    def test_loading_from_environment(self):
        """Test loading from environment variables."""
        # Set environment variables
        os.environ["ENABLE_FILLER_FILTERING"] = "true"
        os.environ["IGNORED_WORDS"] = "uh,umm,er"
        os.environ["MIN_CONFIDENCE"] = "0.8"
        os.environ["ENABLE_MULTI_LANGUAGE"] = "true"
        os.environ["IGNORED_WORDS_EN"] = "uh,umm,hmm"
        os.environ["LOG_LEVEL"] = "DEBUG"

        try:
            config = InterruptionConfig.from_env()

            assert config.enabled is True
            assert config.ignored_words == ["uh", "umm", "er"]
            assert config.min_confidence == 0.8
            assert config.enable_multi_language is True
            assert "en" in config.language_word_lists
            assert config.language_word_lists["en"] == ["uh", "umm", "hmm"]
            assert config.log_level == "DEBUG"
        finally:
            # Clean up
            for var in [
                "ENABLE_FILLER_FILTERING",
                "IGNORED_WORDS",
                "MIN_CONFIDENCE",
                "ENABLE_MULTI_LANGUAGE",
                "IGNORED_WORDS_EN",
                "LOG_LEVEL",
            ]:
                if var in os.environ:
                    del os.environ[var]

    def test_validation_rejects_invalid_confidence(self):
        """Test validation rejects invalid confidence values."""
        config = InterruptionConfig(min_confidence=1.5)

        with pytest.raises(ValueError, match="min_confidence must be between"):
            config.validate()

        config = InterruptionConfig(min_confidence=-0.1)

        with pytest.raises(ValueError, match="min_confidence must be between"):
            config.validate()

    def test_validation_rejects_oversized_word_lists(self):
        """Test validation rejects oversized word lists."""
        # Create a list with more than 1000 words
        large_list = [f"word{i}" for i in range(1001)]
        config = InterruptionConfig(ignored_words=large_list)

        with pytest.raises(ValueError, match="ignored_words list too large"):
            config.validate()


# Test 10.4: Runtime configuration updates


class TestRuntimeConfigurationUpdates:
    """Test runtime configuration update functionality."""

    @pytest.fixture
    def mock_session(self):
        """Create a mock AgentSession."""
        session = MagicMock()
        session.on = MagicMock()
        session.off = MagicMock()
        return session

    @pytest.fixture
    async def handler(self, mock_session):
        """Create an InterruptionHandler instance."""
        handler = InterruptionHandler(
            session=mock_session,
            ignored_words=["uh", "umm"],
            min_confidence=0.7,
        )
        await handler.start()
        yield handler
        await handler.aclose()

    async def test_update_ignored_words(self, handler):
        """Test update_ignored_words() updates word list."""
        # Update the word list
        new_words = ["ah", "er", "hmm"]
        await handler.update_ignored_words(new_words)

        # Verify the update
        assert handler._ignored_words == new_words
        assert "ah" in handler._normalized_fillers
        assert "er" in handler._normalized_fillers
        assert "hmm" in handler._normalized_fillers

        # Test filtering with new words
        handler._tts_tracker._is_speaking = True
        allow, reason = handler.should_allow_interruption("ah er", confidence=0.9)
        assert allow is False
        assert reason == "filler_only"

    async def test_validation_rejects_invalid_updates(self, handler):
        """Test validation rejects invalid updates."""
        # Test with oversized list
        large_list = [f"word{i}" for i in range(1001)]

        with pytest.raises(ValueError, match="exceeds maximum size"):
            await handler.update_ignored_words(large_list)

        # Test with invalid characters
        with pytest.raises(ValueError, match="Invalid characters"):
            await handler.update_ignored_words(["valid", "in<valid>"])

    async def test_thread_safe_concurrent_updates(self, handler):
        """Test thread-safe concurrent updates."""
        # Perform concurrent updates
        async def update_words(words):
            await handler.update_ignored_words(words)

        # Run multiple updates concurrently
        await asyncio.gather(
            update_words(["uh", "umm"]),
            update_words(["ah", "er"]),
            update_words(["hmm", "huh"]),
        )

        # Should complete without errors
        # Final state should be one of the updates
        assert len(handler._ignored_words) == 2


# Test 10.5: Error handling and fail-safe behavior


class TestErrorHandlingAndFailSafe:
    """Test error handling and fail-safe behavior."""

    @pytest.fixture
    def mock_session(self):
        """Create a mock AgentSession."""
        session = MagicMock()
        session.on = MagicMock()
        session.off = MagicMock()
        return session

    @pytest.fixture
    async def handler(self, mock_session):
        """Create an InterruptionHandler instance."""
        handler = InterruptionHandler(
            session=mock_session,
            ignored_words=["uh", "umm"],
            min_confidence=0.7,
        )
        await handler.start()
        yield handler
        await handler.aclose()

    async def test_filtering_allows_interruption_on_exception(self, handler, monkeypatch):
        """Test filtering allows interruption on exception."""
        # Set agent speaking
        handler._tts_tracker._is_speaking = True

        # Mock _normalize_text to raise an exception
        def mock_normalize_text(text):
            raise RuntimeError("Test error")

        monkeypatch.setattr(handler, "_normalize_text", mock_normalize_text)

        # Should fail-safe to allowing interruption
        allow, reason = handler.should_allow_interruption("test", confidence=0.9)

        assert allow is True
        assert reason == "error_failsafe"

    async def test_missing_confidence_defaults_to_1_0(self, handler):
        """Test missing confidence defaults to 1.0."""
        # Set agent speaking
        handler._tts_tracker._is_speaking = True

        # Call without confidence
        allow, reason = handler.should_allow_interruption("hello there", confidence=None)

        # Should use default confidence of 1.0 and allow (non-filler)
        assert allow is True
        assert reason == "contains_non_filler"

    async def test_missing_language_uses_default_word_list(self, mock_session):
        """Test missing language uses default word list."""
        # Create handler with multi-language support
        handler = InterruptionHandler(
            session=mock_session,
            ignored_words=["uh", "umm"],
            min_confidence=0.7,
            enable_multi_language=True,
            language_word_lists={"en": ["uh", "umm", "hmm"]},
        )
        await handler.start()

        # Set agent speaking
        handler._tts_tracker._is_speaking = True

        # Call without language
        allow, reason = handler.should_allow_interruption("uh umm", confidence=0.9, language=None)

        # Should use default word list
        assert allow is False
        assert reason == "filler_only"

        await handler.aclose()
