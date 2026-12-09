# Copyright (C) 2026 Zhou Zhe (aka luoqingci)
# SPDX-License-Identifier: GPL-3.0-or-later
# Additional terms under GPLv3 Section 7: see NOTICE

"""语音收发核心服务包（STT + TTS + 跨平台转码）"""

from .service import (
    VoiceService,
    build_voice_segment,
    download_voice,
    extract_voice_segments,
    has_voice_segment,
)
from .stt import STTError, transcribe_audio
from .transcode import (
    AudioTranscodeError,
    audio_to_ogg_opus,
    audio_to_silk,
    audio_to_wav,
    detect_audio_format,
    transcode_for_platform,
)
from .tts import EDGE_VOICES, TTSError, clean_text_for_tts, synthesize_speech

__all__ = [
    "AudioTranscodeError",
    "EDGE_VOICES",
    "STTError",
    "TTSError",
    "VoiceService",
    "audio_to_ogg_opus",
    "audio_to_silk",
    "audio_to_wav",
    "build_voice_segment",
    "clean_text_for_tts",
    "detect_audio_format",
    "download_voice",
    "extract_voice_segments",
    "has_voice_segment",
    "synthesize_speech",
    "transcode_for_platform",
    "transcribe_audio",
]
