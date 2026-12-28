"""Single-attempt speech providers. No persistence or Telegram dispatch here.

MiMo protocol: https://mimo.mi.com/docs/zh-CN/quick-start/usage-guide/audio/speech-synthesis-v2.5
Model discovery: https://mimo.mi.com/docs/en-US/api/model/list-models-get
"""
from __future__ import annotations

import asyncio
import base64
import binascii
import io
import json
import re
import shutil
import subprocess
import wave
from functools import lru_cache
from typing import Protocol

import httpx

PRESETS = ("冰糖", "茉莉", "苏打", "白桦", "Mia", "Chloe", "Milo", "Dean", "mimo_default")
MODELS = {
    "preset": "mimo-v2.5-tts",
    "design": "mimo-v2.5-tts-voicedesign",
    "clone": "mimo-v2.5-tts-voiceclone",
}
BASE_URL = "https://api.xiaomimimo.com/v1"
MAX_REFERENCE = 7_500_000  # 10,000,000 base64 characters
MAX_REPLY = 24 * 1024 * 1024
_CODECS = {"mp3": "libmp3lame", "ogg": "libopus"}


class VoiceError(Exception):
    """Only local diagnostic codes escape the HTTP and converter boundaries."""
    def __init__(self, code: str, *, usage: int | None = None):
        super().__init__(code)
        self.code = code
        self.retryable = code in {"rate", "timeout", "unavailable"}
        self.usage = usage


class SpeechProvider(Protocol):
    async def check(self, config: dict) -> dict: ...

    async def synthesize(self, config: dict, text: str, style: str,
                         reference: bytes | None, fmt: str) -> dict: ...


class RecognitionProvider(Protocol):
    """Extension point only. No recorder, listener or upload is installed."""
    async def transcribe(self, audio: bytes, *, language: str) -> str: ...


@lru_cache(maxsize=1)
def _converter() -> tuple[str, bytes]:
    try:
        import imageio_ffmpeg
        executable = imageio_ffmpeg.get_ffmpeg_exe()
    except (ImportError, RuntimeError, OSError):
        executable = shutil.which("ffmpeg")
    if not executable:
        raise VoiceError("codec")
    try:
        result = subprocess.run(
            [executable, "-hide_banner", "-encoders"], check=True,
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=5, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, ValueError, subprocess.SubprocessError):
        raise VoiceError("codec") from None
    return executable, result.stdout


def codec_available(fmt: str | None = None) -> bool:
    """Run on a worker thread. Probe encoders before spending provider quota."""
    try:
        _, encoders = _converter()
    except VoiceError:
        return False
    targets = _CODECS if fmt is None else (fmt,)
    return all(k in _CODECS and _CODECS[k].encode() in encoders for k in targets)


def _ffmpeg(source: bytes, input_format: str, output: list[str], error: str) -> bytes:
    # Explicit demuxers, pipes only. Never pass paths, URLs, keys or prompts as arguments.
    exe, _ = _converter()
    cmd = [exe, "-nostdin", "-hide_banner", "-loglevel", "error", "-xerror",
           "-protocol_whitelist", "pipe", "-threads", "1", "-f", input_format,
           "-i", "pipe:0", "-map", "0:a:0", "-map_metadata", "-1",
           "-vn", "-sn", "-dn", "-ac", "1", *output, "pipe:1"]
    try:
        p = subprocess.run(cmd, input=source, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                           timeout=15, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        raise VoiceError("codec") from None
    if p.returncode or not p.stdout:
        raise VoiceError(error)
    return p.stdout


def _wav_duration(data: bytes, max_seconds: int, error: str) -> float:
    try:
        if data[:4] != b"RIFF" or int.from_bytes(data[4:8], "little")+8 > len(data):
            raise VoiceError(error)
        with wave.open(io.BytesIO(data), "rb") as f:
            channels, width, rate, frames = f.getparams()[:4]
            if not (channels in (1, 2) and 1 <= width <= 4 and 8000 <= rate <= 96000
                    and 0 < frames <= max_seconds * rate):
                raise VoiceError(error)
            pcm = f.readframes(frames)
            silence = b"\x80" if width == 1 else b"\0"
            if len(pcm) != frames * channels * width or not pcm.strip(silence):
                raise VoiceError(error)
            return frames / rate
    # wave._Chunk can raise RuntimeError on inconsistent fmt/RIFF chunk sizes.
    except (wave.Error, EOFError, ValueError, OSError, OverflowError, RuntimeError):
        raise VoiceError(error) from None


def validate_reference(data: bytes) -> str:
    """Validate bytes, independent of filename, MIME type and upload metadata."""
    if not isinstance(data, bytes) or not 0 < len(data) <= MAX_REFERENCE:
        raise VoiceError("reference")
    if data.startswith(b"RIFF"):
        _wav_duration(data, 120, "reference")
        return "wav"
    offset = 0
    if data.startswith(b"ID3"):
        # ID3v2 lengths are synchsafe (seven bits per byte), excluding the header.
        if len(data) < 10 or max(data[6:10]) > 127:
            raise VoiceError("reference")
        for byte in data[6:10]:
            offset = offset * 128 + byte
        offset += 10
        if data[offset:offset+3] == b"3DI":
            offset += 10
    # The FFmpeg mp3 demuxer can also decode Layer I/II. Require Layer III.
    if not (len(data) > offset+3 and data[offset] == 255 and data[offset+1] & 0xE6 == 0xE2):
        raise VoiceError("reference")
    # Decode bounded mono samples to reject mislabeled, empty or oversized MP3s.
    pcm = _ffmpeg(data, "mp3", ["-t", "121", "-ar", "8000", "-f", "s16le"], "reference")
    if len(pcm) > 120 * 16000 or not pcm.strip(b"\0"):
        raise VoiceError("reference")
    return "mp3"


def _encode(wav_data: bytes, fmt: str) -> tuple[bytes, float]:
    duration = _wav_duration(wav_data, 180, "audio")
    if fmt not in _CODECS or not codec_available(fmt):
        raise VoiceError("codec")
    args = ["-c:a", _CODECS[fmt], "-ar", "24000", "-b:a", "64k", "-f", fmt]
    data = _ffmpeg(wav_data, "wav", args, "audio")
    if fmt == "ogg":
        if not data.startswith(b"OggS") or b"OpusHead" not in data[:128]:
            raise VoiceError("audio")
    elif not data.startswith((b"ID3", b"\xff")):
        raise VoiceError("audio")
    return data, duration


def _field(value, limit: int, *, required: bool = True) -> str:
    if not isinstance(value, str) or len(value) > limit or "\0" in value:
        raise VoiceError("invalid")
    if required and not value.strip():
        raise VoiceError("invalid")
    return value.strip()


def _payload(config: dict, text: str, style: str, reference: bytes | None) -> dict:
    mode = config.get("mode", "preset")
    if not isinstance(mode, str) or mode not in MODELS:
        raise VoiceError("config")
    text = _field(text, 1000)
    direction = _field(style, 512, required=False)
    audio = {"format": "wav"}
    if mode == "preset":
        voice = config.get("voice", PRESETS[0])
        if voice not in PRESETS:
            raise VoiceError("config")
        audio["voice"] = voice
    elif mode == "design":
        design = _field(config.get("design"), 1024)
        direction = "\n".join(filter(None, (design, direction)))
        audio["optimize_text_preview"] = False
    else:
        kind = validate_reference(reference)
        mime = "audio/mpeg" if kind == "mp3" else "audio/wav"
        audio["voice"] = f"data:{mime};base64," + base64.b64encode(reference).decode("ascii")
    return {"model": MODELS[mode], "messages": [
        {"role": "user", "content": direction},
        {"role": "assistant", "content": text},
    ], "audio": audio, "stream": False}


def _usage(result: dict) -> int | None:
    usage = result.get("usage")
    if not isinstance(usage, dict):
        return None
    total = usage.get("total_tokens")
    if type(total) is int and 0 <= total < 10**10:
        return total
    pair = usage.get("prompt_tokens"), usage.get("completion_tokens")
    if all(type(x) is int and 0 <= x < 10**10 for x in pair):
        return sum(pair)
    return None


def _decode(result: dict, fmt: str, model: str) -> dict:
    usage = _usage(result)
    try:
        b64 = result["choices"][0]["message"]["audio"]["data"]
        if not isinstance(b64, str) or not 0 < len(b64) <= MAX_REPLY:
            raise VoiceError("audio")
        data, duration = _encode(base64.b64decode(b64, validate=True), fmt)
    except VoiceError as e:
        raise VoiceError(e.code, usage=usage) from None
    except (ValueError, KeyError, IndexError, TypeError, binascii.Error):
        raise VoiceError("audio", usage=usage) from None
    return {"data": data, "fmt": fmt, "duration": duration, "usage": usage, "model": model}


class MiMoProvider:
    """MiMo ordinary API Key. No dynamic endpoint, redirects or automatic retries."""

    def __init__(self, transport: httpx.AsyncBaseTransport | None = None):
        self.transport = transport

    async def _request(self, config: dict, payload: dict | None = None) -> dict:
        key = config.get("api_key")
        if not isinstance(key, str) or not re.fullmatch(r"[!-~]{1,512}", key):
            raise VoiceError("config")
        if payload is not None:
            method, path, limit, timeout = "POST", "/chat/completions", MAX_REPLY, 40
        else:
            method, path, limit, timeout = "GET", "/models", 1024 * 1024, 10
        try:
            async with asyncio.timeout(timeout), httpx.AsyncClient(
                transport=self.transport, trust_env=False, follow_redirects=False,
                timeout=httpx.Timeout(timeout, connect=8),
            ) as client:
                async with client.stream(method, BASE_URL + path, json=payload,
                                         headers={"Authorization": "Bearer " + key,
                                                  "Accept-Encoding": "identity"}) as r:
                    if r.status_code in (401, 403):
                        raise VoiceError("auth")
                    if r.status_code == 429:
                        raise VoiceError("rate")
                    if r.status_code in (408, 504):
                        raise VoiceError("timeout")
                    if r.status_code >= 500:
                        raise VoiceError("unavailable")
                    if r.status_code != 200:
                        raise VoiceError("invalid")
                    buf = bytearray()
                    async for chunk in r.aiter_bytes(chunk_size=65536):
                        if len(buf) + len(chunk) > limit:
                            raise VoiceError("invalid")
                        buf.extend(chunk)
            result = await asyncio.to_thread(json.loads, buf)
            if not isinstance(result, dict) or result.get("error"):
                raise VoiceError("invalid")
            return result
        except (httpx.TimeoutException, TimeoutError):
            raise VoiceError("timeout") from None
        except (httpx.HTTPError, OSError):
            raise VoiceError("unavailable") from None
        except (ValueError, RecursionError):
            raise VoiceError("invalid") from None

    async def check(self, config: dict) -> dict:
        result = await self._request(config)
        if not isinstance(result.get("data"), list):
            raise VoiceError("invalid")
        ids = [m.get("id") for m in result["data"] if isinstance(m, dict)]
        return {"ok": True, "models": [m for m in MODELS.values() if m in ids],
                "codec": await asyncio.to_thread(codec_available)}

    async def synthesize(self, config: dict, text: str, style: str = "",
                         reference: bytes | None = None, fmt: str = "mp3") -> dict:
        if not await asyncio.to_thread(codec_available, fmt):
            raise VoiceError("codec")
        payload = await asyncio.to_thread(_payload, config, text, style, reference)
        result = await self._request(config, payload)
        return await asyncio.to_thread(_decode, result, fmt, payload["model"])


PROVIDERS: dict[str, SpeechProvider] = {"mimo": MiMoProvider()}


def _provider(config: dict) -> SpeechProvider:
    name = config.get("provider", "mimo")
    if not isinstance(name, str) or name not in PROVIDERS:
        raise VoiceError("config")
    return PROVIDERS[name]


async def synthesize(config: dict, text: str, style: str = "",
                     reference: bytes | None = None, fmt: str = "mp3") -> dict:
    return await _provider(config).synthesize(config, text, style, reference, fmt)


async def check(config: dict) -> dict:
    return await _provider(config).check(config)
