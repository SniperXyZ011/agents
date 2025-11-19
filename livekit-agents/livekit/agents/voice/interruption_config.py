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
Configuration management for interruption handler.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)


# Default filler word lists for multiple languages
DEFAULT_FILLER_WORDS = {
    "en": ["uh", "umm", "hmm", "um", "er", "ah", "like", "you know", "i mean"],
    "hi": ["haan", "hmm", "uh", "umm", "achha", "theek"],
    "es": ["eh", "um", "este", "pues"],
    "fr": ["euh", "hum", "ben", "quoi"],
    "de": ["äh", "ähm", "hm", "also"],
}


@dataclass
class InterruptionConfig:
    """Configuration for the interruption handler."""

    enabled: bool = True
    ignored_words: list[str] = field(
        default_factory=lambda: ["uh", "umm", "hmm", "haan"]
    )
    min_confidence: float = 0.7
    enable_multi_language: bool = False
    language_word_lists: dict[str, list[str]] = field(default_factory=dict)
    log_level: str = "INFO"

    @classmethod
    def from_env(cls) -> InterruptionConfig:
        """
        Load configuration from environment variables.

        Environment Variables:
            ENABLE_FILLER_FILTERING: Enable/disable the feature (default: true)
            IGNORED_WORDS: Comma-separated list of filler words
            MIN_CONFIDENCE: Minimum STT confidence threshold (default: 0.7)
            ENABLE_MULTI_LANGUAGE: Enable multi-language support (default: false)
            IGNORED_WORDS_EN: English filler words
            IGNORED_WORDS_HI: Hindi filler words
            IGNORED_WORDS_ES: Spanish filler words
            IGNORED_WORDS_FR: French filler words
            IGNORED_WORDS_DE: German filler words
            LOG_LEVEL: Logging level (default: INFO)
        """
        # Check if feature is enabled
        enabled_str = os.getenv("ENABLE_FILLER_FILTERING", "true").lower()
        if enabled_str not in ("true", "false"):
            logger.warning(
                "invalid ENABLE_FILLER_FILTERING value, using default 'true'",
                extra={"value": enabled_str}
            )
            enabled = True
        else:
            enabled = enabled_str == "true"

        # Load ignored words
        ignored_words_str = os.getenv("IGNORED_WORDS")
        if ignored_words_str:
            try:
                ignored_words = [w.strip() for w in ignored_words_str.split(",") if w.strip()]
                if not ignored_words:
                    logger.warning(
                        "IGNORED_WORDS is empty, using default list"
                    )
                    ignored_words = ["uh", "umm", "hmm", "haan"]
            except Exception as e:
                logger.warning(
                    "failed to parse IGNORED_WORDS, using default list",
                    exc_info=e
                )
                ignored_words = ["uh", "umm", "hmm", "haan"]
        else:
            ignored_words = ["uh", "umm", "hmm", "haan"]

        # Load confidence threshold
        min_confidence_str = os.getenv("MIN_CONFIDENCE", "0.7")
        try:
            min_confidence = float(min_confidence_str)
            if not 0.0 <= min_confidence <= 1.0:
                logger.warning(
                    "MIN_CONFIDENCE out of range [0.0, 1.0], using default 0.7",
                    extra={"value": min_confidence}
                )
                min_confidence = 0.7
        except ValueError as e:
            logger.warning(
                "invalid MIN_CONFIDENCE value, using default 0.7",
                extra={"value": min_confidence_str},
                exc_info=e
            )
            min_confidence = 0.7

        # Load multi-language settings
        enable_multi_language_str = os.getenv("ENABLE_MULTI_LANGUAGE", "false").lower()
        if enable_multi_language_str not in ("true", "false"):
            logger.warning(
                "invalid ENABLE_MULTI_LANGUAGE value, using default 'false'",
                extra={"value": enable_multi_language_str}
            )
            enable_multi_language = False
        else:
            enable_multi_language = enable_multi_language_str == "true"

        # Load language-specific word lists
        language_word_lists = {}
        for lang_code in ["en", "hi", "es", "fr", "de"]:
            env_var = f"IGNORED_WORDS_{lang_code.upper()}"
            words_str = os.getenv(env_var)
            if words_str:
                try:
                    words = [w.strip() for w in words_str.split(",") if w.strip()]
                    if words:
                        language_word_lists[lang_code] = words
                    else:
                        logger.warning(
                            f"{env_var} is empty, skipping language-specific list",
                            extra={"language": lang_code}
                        )
                except Exception as e:
                    logger.warning(
                        f"failed to parse {env_var}, skipping language-specific list",
                        extra={"language": lang_code},
                        exc_info=e
                    )
            elif enable_multi_language and lang_code in DEFAULT_FILLER_WORDS:
                language_word_lists[lang_code] = DEFAULT_FILLER_WORDS[lang_code]

        # Load log level
        log_level = os.getenv("LOG_LEVEL", "INFO").upper()
        valid_log_levels = ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]
        if log_level not in valid_log_levels:
            logger.warning(
                "invalid LOG_LEVEL value, using default 'INFO'",
                extra={"value": log_level, "valid_values": valid_log_levels}
            )
            log_level = "INFO"

        config = cls(
            enabled=enabled,
            ignored_words=ignored_words,
            min_confidence=min_confidence,
            enable_multi_language=enable_multi_language,
            language_word_lists=language_word_lists,
            log_level=log_level,
        )

        # Validate configuration and handle validation errors
        try:
            config.validate()
        except ValueError as e:
            logger.warning(
                "configuration validation failed, using safe defaults",
                exc_info=e
            )
            # Return a safe default configuration
            return cls()

        return config

    def validate(self) -> None:
        """
        Validate configuration values.

        Raises:
            ValueError: If configuration is invalid
        """
        # Validate confidence threshold
        if not 0.0 <= self.min_confidence <= 1.0:
            raise ValueError(
                f"min_confidence must be between 0.0 and 1.0, got {self.min_confidence}"
            )

        # Validate ignored words list size
        if len(self.ignored_words) > 1000:
            raise ValueError(
                f"ignored_words list too large (max 1000), got {len(self.ignored_words)}"
            )

        # Validate language word lists
        for lang, words in self.language_word_lists.items():
            if len(words) > 1000:
                raise ValueError(
                    f"language word list for '{lang}' too large (max 1000), got {len(words)}"
                )

        # Validate log level
        valid_log_levels = ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]
        if self.log_level not in valid_log_levels:
            raise ValueError(
                f"log_level must be one of {valid_log_levels}, got {self.log_level}"
            )
