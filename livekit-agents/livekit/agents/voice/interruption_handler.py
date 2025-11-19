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
Interruption handler for filtering filler words and preventing false interruptions.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from typing import TYPE_CHECKING

from .interruption_metrics import InterruptionMetrics
from .tts_state_tracker import TTSStateTracker

if TYPE_CHECKING:
    from .agent_session import AgentSession
    from .events import UserInputTranscribedEvent

logger = logging.getLogger(__name__)

# Compile regex patterns once for performance (avoid recompilation on every call)
_PUNCTUATION_PATTERN = re.compile(r'[^\w\s]')
_WORD_VALIDATION_PATTERN = re.compile(r'^[\w\s\-\']+$', re.UNICODE)
_LANGUAGE_CODE_PATTERN = re.compile(r'^[a-z]{2,3}$')


class InterruptionHandler:
    """
    Filters user speech transcriptions to prevent false interruptions
    from filler words while maintaining responsiveness to genuine interruptions.
    """

    def __init__(
        self,
        session: AgentSession,
        *,
        ignored_words: list[str] | None = None,
        min_confidence: float = 0.7,
        enable_multi_language: bool = False,
        language_word_lists: dict[str, list[str]] | None = None,
    ) -> None:
        """
        Initialize the interruption handler.

        Args:
            session: The AgentSession to attach to
            ignored_words: List of filler words to ignore (default: ["uh", "umm", "hmm", "haan"])
            min_confidence: Minimum STT confidence threshold (default: 0.7)
            enable_multi_language: Enable multi-language filler detection
            language_word_lists: Language-specific filler word lists
        """
        self._session = session
        self._min_confidence = min_confidence
        self._enable_multi_language = enable_multi_language

        # Set up ignored words list
        if ignored_words is None:
            self._ignored_words = ["uh", "umm", "hmm", "haan"]
        else:
            self._ignored_words = ignored_words

        # Set up language-specific word lists
        self._language_word_lists = language_word_lists or {}

        # Initialize TTS state tracker
        self._tts_tracker = TTSStateTracker(session)

        # Cache normalized filler words for performance
        self._normalized_fillers = self._normalize_word_list(self._ignored_words)

        # Cache normalized language-specific filler words
        self._normalized_language_fillers: dict[str, set[str]] = {}
        for lang, words in self._language_word_lists.items():
            self._normalized_language_fillers[lang] = self._normalize_word_list(words)

        # Initialize metrics tracking
        self._metrics = InterruptionMetrics()
        self._total_processing_time_ms = 0.0

        # Lock for thread-safe updates
        self._lock = asyncio.Lock()

    def _validate_word_list(self, words: list[str]) -> None:
        """
        Validate a word list for configuration updates.

        Args:
            words: List of words to validate

        Raises:
            ValueError: If the word list is invalid
        """
        # Check if words is a list
        if not isinstance(words, list):
            raise ValueError("Word list must be a list")

        # Check size limit (max 1000 words)
        if len(words) > 1000:
            raise ValueError(f"Word list exceeds maximum size of 1000 words (got {len(words)})")

        # Validate each word
        for word in words:
            if not isinstance(word, str):
                raise ValueError(f"All words must be strings, got {type(word)}")

            # Sanitize: check for potentially dangerous characters
            # Allow only alphanumeric, spaces, hyphens, and apostrophes
            if not _WORD_VALIDATION_PATTERN.match(word):
                raise ValueError(f"Invalid characters in word: {word}")

            # Check word length (reasonable limit)
            if len(word) > 50:
                raise ValueError(f"Word exceeds maximum length of 50 characters: {word}")

    def _validate_language_code(self, language: str | None) -> None:
        """
        Validate a language code.

        Args:
            language: Language code to validate (e.g., "en", "hi")

        Raises:
            ValueError: If the language code is invalid
        """
        if language is None:
            return

        if not isinstance(language, str):
            raise ValueError(f"Language code must be a string, got {type(language)}")

        # Language codes should be 2-3 characters (ISO 639-1 or ISO 639-2)
        if not _LANGUAGE_CODE_PATTERN.match(language.lower()):
            raise ValueError(f"Invalid language code format: {language}")

    async def update_ignored_words(
        self,
        words: list[str],
        language: str | None = None,
    ) -> None:
        """
        Update the ignored words list at runtime.

        This method allows dynamic configuration changes without restarting
        the agent. Updates are thread-safe and atomic.

        Args:
            words: New list of filler words
            language: Language code for language-specific lists (None for default)

        Raises:
            ValueError: If the word list or language code is invalid
        """
        # Validate inputs
        self._validate_word_list(words)
        self._validate_language_code(language)

        # Acquire lock for thread-safe update
        async with self._lock:
            # Normalize the new word list
            normalized_words = self._normalize_word_list(words)

            if language is None:
                # Update default word list
                self._ignored_words = words.copy()
                self._normalized_fillers = normalized_words
                logger.info(
                    "updated default ignored words list",
                    extra={
                        "word_count": len(words),
                        "normalized_count": len(normalized_words),
                    },
                )
            else:
                # Update language-specific word list
                self._language_word_lists[language] = words.copy()
                self._normalized_language_fillers[language] = normalized_words
                logger.info(
                    "updated language-specific ignored words list",
                    extra={
                        "language": language,
                        "word_count": len(words),
                        "normalized_count": len(normalized_words),
                    },
                )

    def _normalize_word_list(self, words: list[str]) -> set[str]:
        """
        Normalize a list of words for matching.

        Args:
            words: List of words to normalize

        Returns:
            Set of normalized words
        """
        normalized = set()
        for word in words:
            # Convert to lowercase and strip whitespace
            normalized_word = word.lower().strip()
            # Remove punctuation using pre-compiled pattern
            normalized_word = _PUNCTUATION_PATTERN.sub('', normalized_word)
            if normalized_word:
                normalized.add(normalized_word)
        return normalized

    def _normalize_text(self, text: str) -> list[str]:
        """
        Normalize and tokenize transcription text for efficient matching.
        
        This method performs three key operations:
        1. Converts text to lowercase for case-insensitive matching
        2. Removes punctuation to handle variations like "umm," vs "umm"
        3. Tokenizes by whitespace to get individual words
        
        Performance: O(n) where n is the length of the text.
        Optimized for real-time processing with minimal allocations.

        Args:
            text: The transcription text to normalize

        Returns:
            List of normalized tokens (words)
        """
        # Convert to lowercase and strip leading/trailing whitespace
        text = text.lower().strip()

        # Remove punctuation using pre-compiled regex pattern for performance
        text = _PUNCTUATION_PATTERN.sub('', text)

        # Tokenize by whitespace - simple and fast
        tokens = text.split()

        return tokens

    def _get_ignored_words(self, language: str | None = None) -> set[str]:
        """
        Get the appropriate ignored words list for the given language.
        
        For code-mixed speech support, when multi-language is enabled and
        multiple language lists are configured, this returns a combined set
        of all language-specific filler words to handle code-switching.

        Args:
            language: Language code (e.g., "en", "hi")

        Returns:
            Set of normalized filler words
        """
        # Delegate to synchronous version
        return self._get_ignored_words_sync(language)

    def _is_filler_only(
        self, tokens: list[str], ignored_words: set[str]
    ) -> tuple[bool, list[str]]:
        """
        Check if all tokens in the transcription are filler words.
        
        This is a critical hot path in the filtering logic. Uses set-based
        lookups (O(1)) for optimal performance. Early returns when a non-filler
        word is found to minimize processing time.
        
        Performance: O(n) where n is the number of tokens, with early exit.
        Typical case: <1ms for short utterances.

        Args:
            tokens: List of normalized tokens from the transcription
            ignored_words: Set of normalized filler words to check against

        Returns:
            Tuple of (is_filler_only, matched_fillers) where:
            - is_filler_only: True if ALL tokens are fillers, False otherwise
            - matched_fillers: List of filler words found in the transcription
        """
        if not tokens:
            # Empty transcription is not considered filler-only
            # This prevents false positives from empty STT results
            return False, []

        matched_fillers = []
        for token in tokens:
            if token in ignored_words:  # O(1) set lookup
                matched_fillers.append(token)
            else:
                # Found a non-filler word - early exit for performance
                # This means the transcription contains meaningful content
                return False, matched_fillers

        # All tokens are fillers - should be filtered during agent speech
        return True, matched_fillers

    def _get_ignored_words_sync(self, language: str | None = None) -> set[str]:
        """
        Get the appropriate ignored words list for the given language (synchronous).
        
        This method implements intelligent language selection with fallback logic:
        1. If multi-language is disabled or no language detected -> use default list
        2. If language detected and configured -> use language-specific list
        3. If multiple languages configured -> combine all lists (code-mixing support)
        4. If language unknown -> fall back to default list
        
        Handles language codes with country suffixes (e.g., "en-US" -> "en").
        
        This is a synchronous version that reads the current configuration.
        For thread-safe access during updates, the lock should be held by the caller.
        
        Performance: O(1) for single language, O(k) for combined lists where k is
        the number of configured languages (typically 2-5).

        Args:
            language: Language code (e.g., "en", "hi", "es", "en-US", "hi-IN")

        Returns:
            Set of normalized filler words appropriate for the language context
        """
        if not self._enable_multi_language or language is None:
            # Use default word list when multi-language is disabled or no language detected
            if language is None and self._enable_multi_language:
                logger.debug(
                    "language not detected, using default word list",
                    extra={"word_count": len(self._normalized_fillers)}
                )
            return self._normalized_fillers

        # Extract base language code (e.g., "en-US" -> "en", "hi-IN" -> "hi")
        base_language = language.split('-')[0].lower()

        # Try to get language-specific list using base language code
        if base_language in self._normalized_language_fillers:
            # For code-mixed speech support, combine with other language lists
            # if multiple languages are configured. This handles scenarios where
            # users switch between languages mid-conversation.
            if len(self._normalized_language_fillers) > 1:
                # Combine all language lists to support code-switching
                # Example: User says "umm" (English) then "haan" (Hindi)
                combined = set(self._normalized_fillers)
                for lang_words in self._normalized_language_fillers.values():
                    combined.update(lang_words)
                return combined
            else:
                # Single language configured, use language-specific list for efficiency
                return self._normalized_language_fillers[base_language]

        # Fall back to default list for unknown languages
        # This ensures the system continues to work even with unexpected language codes
        logger.debug(
            "unknown language detected, using default word list",
            extra={"language": language, "base_language": base_language, "word_count": len(self._normalized_fillers)}
        )
        return self._normalized_fillers

    def should_allow_interruption(
        self,
        transcript: str,
        confidence: float | None = None,
        language: str | None = None,
    ) -> tuple[bool, str]:
        """
        Determine if a transcription should trigger an interruption.

        Args:
            transcript: The transcribed text
            confidence: STT confidence score (0.0 to 1.0), defaults to 1.0 if not provided
            language: Detected language code (e.g., "en", "hi")

        Returns:
            Tuple of (should_allow, reason) where reason explains the decision
        """
        start_time = time.perf_counter()

        try:
            # Fast path: if agent is not speaking, allow all transcriptions
            if not self._tts_tracker.is_speaking:
                processing_time = (time.perf_counter() - start_time) * 1000
                self._update_metrics(processing_time, allow=True, reason="agent_not_speaking")
                return True, "agent_not_speaking"

            # Handle missing confidence scores (default to 1.0)
            if confidence is None:
                confidence = 1.0
                logger.debug(
                    "confidence score not available, defaulting to 1.0",
                    extra={"transcript": transcript}
                )

            # Check confidence threshold first
            if confidence < self._min_confidence:
                processing_time = (time.perf_counter() - start_time) * 1000
                self._update_metrics(processing_time, allow=False, reason="low_confidence")
                return False, "low_confidence"

            # Normalize and tokenize the transcript
            tokens = self._normalize_text(transcript)

            # Get appropriate word list for language (thread-safe read)
            ignored_words = self._get_ignored_words_sync(language)

            # Check if transcription is filler-only
            is_filler, matched_fillers = self._is_filler_only(tokens, ignored_words)

            if is_filler:
                # All tokens are fillers - block interruption
                processing_time = (time.perf_counter() - start_time) * 1000
                self._update_metrics(processing_time, allow=False, reason="filler_only")
                return False, "filler_only"
            else:
                # Contains non-filler words - allow interruption
                processing_time = (time.perf_counter() - start_time) * 1000
                if matched_fillers:
                    reason = "mixed_content"
                else:
                    reason = "contains_non_filler"
                self._update_metrics(processing_time, allow=True, reason=reason)
                return True, reason

        except Exception as e:
            # Fail-safe: allow interruption on error
            logger.error(
                "error in interruption filter, allowing interruption",
                exc_info=e,
                extra={"transcript": transcript, "confidence": confidence},
            )
            processing_time = (time.perf_counter() - start_time) * 1000
            self._update_metrics(processing_time, allow=True, reason="error_failsafe")
            return True, "error_failsafe"

    def _update_metrics(
        self, processing_time_ms: float, allow: bool, reason: str
    ) -> None:
        """
        Update metrics tracking.

        Args:
            processing_time_ms: Time taken to process the decision
            allow: Whether interruption was allowed
            reason: Reason for the decision
        """
        self._metrics.total_transcriptions += 1
        self._total_processing_time_ms += processing_time_ms

        if allow:
            self._metrics.genuine_interruptions += 1
        else:
            if reason == "filler_only":
                self._metrics.ignored_fillers += 1
            elif reason == "low_confidence":
                self._metrics.low_confidence_ignored += 1

        # Update average processing time
        self._metrics.avg_processing_time_ms = (
            self._total_processing_time_ms / self._metrics.total_transcriptions
        )

    @property
    def is_agent_speaking(self) -> bool:
        """Check if the agent is currently speaking."""
        return self._tts_tracker.is_speaking

    @property
    def metrics(self) -> InterruptionMetrics:
        """Get current interruption handling metrics."""
        return self._metrics

    async def start(self) -> None:
        """Start the interruption handler and register event callbacks."""
        # Start TTS state tracker
        await self._tts_tracker.start()

        # Register for user transcription events
        self._session.on("user_input_transcribed", self._on_user_transcript)

    async def aclose(self) -> None:
        """Clean up resources and unregister callbacks."""
        # Unregister event callbacks
        self._session.off("user_input_transcribed", self._on_user_transcript)

        # Close TTS state tracker
        await self._tts_tracker.aclose()

    def _on_user_transcript(self, event: "UserInputTranscribedEvent") -> None:
        """
        Handle user transcription events and filter filler words.

        Args:
            event: The user input transcribed event
        """
        start_time = time.perf_counter()
        
        # Extract transcript, confidence, and language from event
        transcript = event.transcript
        confidence = getattr(event, "confidence", None)
        language = event.language
        
        # Log detected language for each transcription
        if language:
            logger.debug(
                "detected language from STT",
                extra={
                    "language": language,
                    "transcript": transcript,
                    "confidence": confidence,
                },
            )
        
        # Only filter during agent speech
        if not self._tts_tracker.is_speaking:
            logger.debug(
                "agent not speaking, allowing transcription",
                extra={
                    "transcript": transcript,
                    "confidence": confidence,
                    "language": language,
                },
            )
            return  # Allow all transcriptions when agent is quiet

        # Make filtering decision
        allow, reason = self.should_allow_interruption(
            transcript=transcript,
            confidence=confidence,
            language=language,
        )

        processing_time_ms = (time.perf_counter() - start_time) * 1000

        if not allow:
            # Prevent event propagation for filtered transcriptions
            # Mark the event as filtered (this prevents downstream processing)
            event._filtered = True  # type: ignore
            self._log_filtered(event, reason, processing_time_ms)
        else:
            # Allow genuine interruption to proceed
            self._log_allowed(event, reason, processing_time_ms)

    def _log_filtered(
        self, event: "UserInputTranscribedEvent", reason: str, processing_time_ms: float
    ) -> None:
        """
        Log filtered filler word events.

        Args:
            event: The filtered transcription event
            reason: Reason for filtering
            processing_time_ms: Time taken to process the decision in milliseconds
        """
        logger.debug(
            "ignored filler word",
            extra={
                "transcript": event.transcript,
                "confidence": getattr(event, "confidence", None),
                "agent_speaking": self._tts_tracker.is_speaking,
                "reason": reason,
                "language": event.language,
                "processing_time_ms": processing_time_ms,
            },
        )

    def _log_allowed(
        self, event: "UserInputTranscribedEvent", reason: str, processing_time_ms: float
    ) -> None:
        """
        Log allowed interruption events.

        Args:
            event: The allowed transcription event
            reason: Reason for allowing
            processing_time_ms: Time taken to process the decision in milliseconds
        """
        logger.info(
            "genuine interruption detected",
            extra={
                "transcript": event.transcript,
                "confidence": getattr(event, "confidence", None),
                "agent_speaking": self._tts_tracker.is_speaking,
                "reason": reason,
                "language": event.language,
                "processing_time_ms": processing_time_ms,
            },
        )
