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
Metrics tracking for interruption handler.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class TranscriptionContext:
    """Context information for a transcription event."""

    transcript: str
    confidence: float
    language: str | None
    agent_speaking: bool
    timestamp: float
    speaker_id: str | None = None


@dataclass
class FilterDecision:
    """Result of interruption filtering."""

    allow_interruption: bool
    reason: str
    processing_time_ms: float
    matched_fillers: list[str] = field(default_factory=list)

    # Reason codes
    REASON_FILLER_ONLY = "filler_only"
    REASON_LOW_CONFIDENCE = "low_confidence"
    REASON_AGENT_NOT_SPEAKING = "agent_not_speaking"
    REASON_CONTAINS_NON_FILLER = "contains_non_filler"
    REASON_MIXED_CONTENT = "mixed_content"


@dataclass
class InterruptionMetrics:
    """Metrics for interruption handling."""

    total_transcriptions: int = 0
    ignored_fillers: int = 0
    genuine_interruptions: int = 0
    low_confidence_ignored: int = 0
    avg_processing_time_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        """Convert metrics to dictionary for logging."""
        return {
            "total_transcriptions": self.total_transcriptions,
            "ignored_fillers": self.ignored_fillers,
            "genuine_interruptions": self.genuine_interruptions,
            "low_confidence_ignored": self.low_confidence_ignored,
            "avg_processing_time_ms": self.avg_processing_time_ms,
        }
