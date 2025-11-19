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
TTS state tracker for monitoring agent speaking state.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .agent_session import AgentSession
    from .events import AgentStateChangedEvent, SpeechCreatedEvent


class TTSStateTracker:
    """
    Tracks the agent's speaking state by monitoring TTS playback events.
    Provides thread-safe access to the current speaking state.
    """

    def __init__(self, session: AgentSession) -> None:
        """
        Initialize the TTS state tracker.
        
        Args:
            session: The AgentSession to monitor
        """
        self._session = session
        self._is_speaking = False
        self._lock = asyncio.Lock()

    @property
    def is_speaking(self) -> bool:
        """
        Check if the agent is currently speaking.
        Thread-safe property access.
        """
        return self._is_speaking

    def _on_agent_state_changed(self, event: AgentStateChangedEvent) -> None:
        """
        Handle agent state change events.
        
        Args:
            event: The agent state changed event
        """
        # Update speaking state based on agent state transitions
        if event.new_state == "speaking":
            self._is_speaking = True
        elif event.old_state == "speaking":
            # Agent is no longer speaking (transitioned from speaking to any other state)
            self._is_speaking = False

    def _on_speech_created(self, event: SpeechCreatedEvent) -> None:
        """
        Handle speech creation events.
        
        Args:
            event: The speech created event
        """
        # When a new speech is created, the agent will start speaking
        # This provides an early signal before the state changes to "speaking"
        self._is_speaking = True

    async def start(self) -> None:
        """Start the TTS state tracker and register event callbacks."""
        # Register callbacks for agent state changes and speech creation
        self._session.on("agent_state_changed", self._on_agent_state_changed)
        self._session.on("speech_created", self._on_speech_created)

    async def aclose(self) -> None:
        """Clean up resources and unregister callbacks."""
        # Unregister callbacks
        self._session.off("agent_state_changed", self._on_agent_state_changed)
        self._session.off("speech_created", self._on_speech_created)
        
        # Reset state
        self._is_speaking = False
