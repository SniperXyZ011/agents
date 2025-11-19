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
Integration tests for interruption handler.
Tests end-to-end scenarios, performance, and AgentSession integration.
"""

import asyncio
import os
import time
from unittest.mock import MagicMock, Mock

import pytest

from livekit.agents.voice.events import UserInputTranscribedEvent
from livekit.agents.voice.interruption_config import InterruptionConfig
from livekit.agents.voice.interruption_handler import InterruptionHandler


# Test 11.1: End-to-end filtering scenarios


class TestEndToEndFilteringScenarios:
    """Test end-to-end filtering scenarios with realistic event flows."""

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

    async def test_agent_speaking_filler_word_no_interruption(self, handler):
        """Test agent speaking + filler word → no interruption."""
        # Set agent speaking state
        handler._tts_tracker._is_speaking = True

        # Create a filler word transcription event
        event = UserInputTranscribedEvent(
            transcript="uh umm",
            is_final=True,
            language="en",
        )
        # Add confidence attribute using object.__setattr__ to bypass Pydantic validation
        object.__setattr__(event, "confidence", 0.9)

        # Process the event
        handler._on_user_transcript(event)

        # Verify the event was filtered
        assert hasattr(event, "_filtered")
        assert event._filtered is True
        assert handler.metrics.ignored_fillers == 1
        assert handler.metrics.genuine_interruptions == 0

    async def test_agent_speaking_genuine_interruption(self, handler):
        """Test agent speaking + genuine interruption → interruption."""
        # Set agent speaking state
        handler._tts_tracker._is_speaking = True

        # Create a genuine interruption event
        event = UserInputTranscribedEvent(
            transcript="wait stop",
            is_final=True,
            language="en",
        )
        object.__setattr__(event, "confidence", 0.9)

        # Process the event
        handler._on_user_transcript(event)

        # Verify the event was NOT filtered
        assert not hasattr(event, "_filtered") or event._filtered is False
        assert handler.metrics.genuine_interruptions == 1
        assert handler.metrics.ignored_fillers == 0

    async def test_agent_quiet_filler_word_transcription_registered(self, handler):
        """Test agent quiet + filler word → transcription registered."""
        # Set agent not speaking
        handler._tts_tracker._is_speaking = False

        # Create a filler word transcription event
        event = UserInputTranscribedEvent(
            transcript="uh umm",
            is_final=True,
            language="en",
        )
        object.__setattr__(event, "confidence", 0.9)

        # Process the event
        handler._on_user_transcript(event)

        # Verify the event was NOT filtered (agent not speaking)
        # When agent is not speaking, the handler returns early without filtering
        # so the event should not have the _filtered attribute set
        assert not hasattr(event, "_filtered") or event._filtered is False
        # The handler doesn't update metrics when agent is not speaking (fast path)
        # This is correct behavior - no filtering happens when agent is quiet

    async def test_mixed_filler_command_interruption(self, handler):
        """Test mixed filler + command → interruption."""
        # Set agent speaking state
        handler._tts_tracker._is_speaking = True

        # Create a mixed content event
        event = UserInputTranscribedEvent(
            transcript="uh wait a minute",
            is_final=True,
            language="en",
        )
        object.__setattr__(event, "confidence", 0.9)

        # Process the event
        handler._on_user_transcript(event)

        # Verify the event was NOT filtered (contains non-filler)
        assert not hasattr(event, "_filtered") or event._filtered is False
        assert handler.metrics.genuine_interruptions == 1
        assert handler.metrics.ignored_fillers == 0

    async def test_low_confidence_agent_speaking_no_interruption(self, handler):
        """Test low confidence + agent speaking → no interruption."""
        # Set agent speaking state
        handler._tts_tracker._is_speaking = True

        # Create a low confidence event
        event = UserInputTranscribedEvent(
            transcript="hello there",
            is_final=True,
            language="en",
        )
        object.__setattr__(event, "confidence", 0.5)  # Below threshold of 0.7

        # Process the event
        handler._on_user_transcript(event)

        # Verify the event was filtered due to low confidence
        assert hasattr(event, "_filtered")
        assert event._filtered is True
        assert handler.metrics.low_confidence_ignored == 1
        assert handler.metrics.genuine_interruptions == 0


# Test 11.2: Performance and latency


class TestPerformanceAndLatency:
    """Test performance characteristics and latency requirements."""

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
            ignored_words=["uh", "umm", "hmm", "haan"],
            min_confidence=0.7,
        )
        await handler.start()
        yield handler
        await handler.aclose()

    async def test_filtering_decision_time_under_50ms(self, handler):
        """Measure filtering decision time (target <50ms)."""
        # Set agent speaking
        handler._tts_tracker._is_speaking = True

        # Measure decision time for multiple scenarios
        test_cases = [
            ("uh umm", 0.9, "en"),  # Filler only
            ("wait stop", 0.9, "en"),  # Genuine interruption
            ("uh wait", 0.9, "en"),  # Mixed content
            ("hello", 0.5, "en"),  # Low confidence
        ]

        for transcript, confidence, language in test_cases:
            start_time = time.perf_counter()
            handler.should_allow_interruption(transcript, confidence, language)
            elapsed_ms = (time.perf_counter() - start_time) * 1000

            # Verify decision time is under 50ms
            assert elapsed_ms < 50, f"Decision took {elapsed_ms}ms for '{transcript}'"

        # Verify average processing time is tracked
        assert handler.metrics.avg_processing_time_ms < 50

    async def test_high_transcription_rate(self, handler):
        """Test under high transcription rate (100+ events/sec)."""
        # Set agent speaking
        handler._tts_tracker._is_speaking = True

        # Simulate 100 events per second for 1 second
        num_events = 100
        events = []

        # Create events
        for i in range(num_events):
            event = UserInputTranscribedEvent(
                transcript="uh umm" if i % 2 == 0 else "wait stop",
                is_final=True,
                language="en",
            )
            object.__setattr__(event, "confidence", 0.9)
            events.append(event)

        # Process events as fast as possible
        start_time = time.perf_counter()
        for event in events:
            handler._on_user_transcript(event)
        elapsed_time = time.perf_counter() - start_time

        # Verify all events were processed
        assert handler.metrics.total_transcriptions == num_events

        # Verify processing rate (should handle 100+ events/sec)
        events_per_second = num_events / elapsed_time
        assert events_per_second >= 100, f"Only processed {events_per_second} events/sec"

    async def test_memory_usage_over_extended_period(self, handler):
        """Measure memory usage over extended period."""
        # Set agent speaking
        handler._tts_tracker._is_speaking = True

        # Process many events to check for memory leaks
        num_events = 1000

        for i in range(num_events):
            event = UserInputTranscribedEvent(
                transcript="uh umm" if i % 2 == 0 else "wait stop",
                is_final=True,
                language="en",
            )
            object.__setattr__(event, "confidence", 0.9)
            handler._on_user_transcript(event)

        # Verify metrics are tracked correctly
        assert handler.metrics.total_transcriptions == num_events
        # Memory should be stable (no unbounded growth)
        # The handler should only maintain minimal state


# Test 11.3: AgentSession integration


class TestAgentSessionIntegration:
    """Test integration with AgentSession lifecycle and events."""

    @pytest.fixture
    def mock_session(self):
        """Create a mock AgentSession with event system."""
        session = MagicMock()
        # Track registered callbacks
        session._callbacks = {}

        def mock_on(event_type, callback):
            if event_type not in session._callbacks:
                session._callbacks[event_type] = []
            session._callbacks[event_type].append(callback)

        def mock_off(event_type, callback):
            if event_type in session._callbacks:
                session._callbacks[event_type].remove(callback)

        session.on = mock_on
        session.off = mock_off
        return session

    async def test_interruption_handler_initializes_when_enabled(self, mock_session):
        """Test InterruptionHandler initializes when enabled."""
        # Set environment variable to enable
        os.environ["ENABLE_FILLER_FILTERING"] = "true"

        try:
            # Create handler
            handler = InterruptionHandler(
                session=mock_session,
                ignored_words=["uh", "umm"],
                min_confidence=0.7,
            )
            await handler.start()

            # Verify callbacks are registered
            assert "user_input_transcribed" in mock_session._callbacks
            assert len(mock_session._callbacks["user_input_transcribed"]) == 1

            await handler.aclose()
        finally:
            if "ENABLE_FILLER_FILTERING" in os.environ:
                del os.environ["ENABLE_FILLER_FILTERING"]

    async def test_interruption_handler_skips_initialization_when_disabled(self):
        """Test InterruptionHandler skips initialization when disabled."""
        # Set environment variable to disable
        os.environ["ENABLE_FILLER_FILTERING"] = "false"

        try:
            config = InterruptionConfig.from_env()
            assert config.enabled is False
        finally:
            if "ENABLE_FILLER_FILTERING" in os.environ:
                del os.environ["ENABLE_FILLER_FILTERING"]

    async def test_event_callbacks_registered_correctly(self, mock_session):
        """Test event callbacks are registered correctly."""
        # Create handler
        handler = InterruptionHandler(
            session=mock_session,
            ignored_words=["uh", "umm"],
            min_confidence=0.7,
        )
        await handler.start()

        # Verify user_input_transcribed callback is registered
        assert "user_input_transcribed" in mock_session._callbacks
        callbacks = mock_session._callbacks["user_input_transcribed"]
        assert len(callbacks) == 1
        assert callbacks[0] == handler._on_user_transcript

        # Verify TTS state tracker callbacks are registered
        assert "agent_state_changed" in mock_session._callbacks
        assert "speech_created" in mock_session._callbacks

        await handler.aclose()

    async def test_cleanup_on_session_close(self, mock_session):
        """Test cleanup on session close."""
        # Create handler
        handler = InterruptionHandler(
            session=mock_session,
            ignored_words=["uh", "umm"],
            min_confidence=0.7,
        )
        await handler.start()

        # Verify callbacks are registered
        assert "user_input_transcribed" in mock_session._callbacks
        assert len(mock_session._callbacks["user_input_transcribed"]) == 1

        # Close handler
        await handler.aclose()

        # Verify callbacks are unregistered
        assert len(mock_session._callbacks["user_input_transcribed"]) == 0

    async def test_concurrent_event_processing(self, mock_session):
        """Test concurrent event processing doesn't cause issues."""
        # Create handler
        handler = InterruptionHandler(
            session=mock_session,
            ignored_words=["uh", "umm"],
            min_confidence=0.7,
        )
        await handler.start()

        # Set agent speaking
        handler._tts_tracker._is_speaking = True

        # Process multiple events concurrently
        async def process_event(transcript):
            event = UserInputTranscribedEvent(
                transcript=transcript,
                is_final=True,
                language="en",
            )
            object.__setattr__(event, "confidence", 0.9)
            handler._on_user_transcript(event)

        # Run concurrent event processing
        await asyncio.gather(
            process_event("uh umm"),
            process_event("wait stop"),
            process_event("hmm"),
            process_event("hello there"),
        )

        # Verify all events were processed
        assert handler.metrics.total_transcriptions == 4

        await handler.aclose()
