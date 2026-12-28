"""MiMo protocol and audio fixtures. All HTTP goes to httpx.MockTransport."""
import asyncio
import base64
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
import wave
from unittest.mock import patch

import httpx
import voice_provider as vp


def samples(seconds=1):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as f:
        f.setparams((1, 2, 24000, 0, "NONE", "none"))
        f.writeframes(b"\x70\x00\x80\xff" * 12000 * seconds)
    return buf.getvalue()


def reply(audio, usage=None):
    return {"choices": [{"message": {"audio": {"data": base64.b64encode(audio).decode()}}}],
            "usage": usage}


def provider(handler):
    return vp.MiMoProvider(httpx.MockTransport(handler))


class Audio(unittest.TestCase):
    def test_reference_checks(self):
        good = samples()
        self.assertEqual(vp.validate_reference(good), "wav")
        for bad in (None, b"", b"fake.mp3", b"RIFF", good[:-3], b"\xff\xfc" + bytes(1024),
                    good[:18] + b"\xb4" + good[19:], b"ID3" + bytes(3) + b"\x80" * 4,
                    samples(121), good[:44]+bytes(len(good)-44), b"x"*(vp.MAX_REFERENCE+1)):
            with self.subTest(size=len(bad or b"")), self.assertRaises(vp.VoiceError) as err:
                vp.validate_reference(bad)
            self.assertEqual(err.exception.code, "reference")

    def test_normalize_usage(self):
        for usage, expected in (({}, None), ({"total_tokens": False}, None),
                                ({"total_tokens": -1}, None), ({"total_tokens": 0}, 0),
                                ({"prompt_tokens": 2}, None),
                                ({"prompt_tokens": 12, "completion_tokens": 7}, 19)):
            self.assertEqual(vp._usage({"usage": usage}), expected)

    def test_mode_restrictions(self):
        for cfg in ({"mode": "other"}, {"mode": []}, {"mode": "design", "design": " "},
                    {"mode": "clone"}, {"voice": "https://example.invalid/audio"}):
            with self.assertRaises(vp.VoiceError):
                vp._payload(cfg, "晚安", "轻声", None)
        for text, style in (("", ""), ("长" * 1001, ""), ("晚安", "长" * 513)):
            with self.assertRaises(vp.VoiceError):
                vp._payload({}, text, style, None)

    def test_decode_rejects_invalid(self):
        for audio in (None, "", "%%%", "YQ==", base64.b64encode(samples()[:-1]).decode()):
            result = reply(b"", {"total_tokens": 11})
            result["choices"][0]["message"]["audio"]["data"] = audio
            with self.assertRaises(vp.VoiceError) as error:
                vp._decode(result, "ogg", "fake")
            self.assertEqual(error.exception.code, "audio")
            self.assertEqual(error.exception.usage, 11)
            self.assertFalse(error.exception.retryable)

    def test_codec_unavailable(self):
        with patch.object(vp, "_converter", side_effect=vp.VoiceError("codec")):
            self.assertFalse(vp.codec_available())
            with self.assertRaisesRegex(vp.VoiceError, "^codec$"):
                vp._encode(samples(), "mp3")

    def test_real_codecs_and_reuse(self):
        if not vp.codec_available():
            self.skipTest("install imageio-ffmpeg from requirements.txt to run the native codec test")
        for fmt in ("ogg", "mp3"):
            encoded, seconds = vp._encode(samples(), fmt)
            self.assertAlmostEqual(seconds, 1)
            self.assertNotEqual(encoded[:4], b"RIFF")
            if fmt == "ogg":
                self.assertEqual(encoded[:4], b"OggS")
                self.assertIn(b"OpusHead", encoded[:128])
                with self.assertRaises(vp.VoiceError):
                    vp.validate_reference(encoded)
            else:
                self.assertEqual(vp.validate_reference(encoded), "mp3")
                cfg = {"mode": "clone"}
                payload = vp._payload(cfg, "你好", "温柔", encoded)
                self.assertTrue(payload["audio"]["voice"].startswith("data:audio/mpeg;base64,"))
        with self.assertRaisesRegex(vp.VoiceError, "^reference$"):
            vp.validate_reference(b"ID3" + b"0" * 1000)


class Protocol(unittest.IsolatedAsyncioTestCase):
    async def test_voice_center_design_preview_pin_and_speak(self):
        if not await asyncio.to_thread(vp.codec_available):
            self.skipTest("requires imageio-ffmpeg or equivalent system FFmpeg")
        from voice_center import VoiceCenter
        calls = []
        def respond(request):
            calls.append(json.loads(request.content))
            return httpx.Response(200, json=reply(samples(), {"total_tokens":7}))
        with TemporaryDirectory() as tmp, patch.dict(vp.PROVIDERS, mimo=provider(respond)):
            store = SimpleNamespace(path=Path(tmp)/"fake", state=lambda sid:sid=="s")
            center = VoiceCenter(store)
            async def do(action, **kw):
                out = await center.action("s", dict(action=action, **kw))
                self.assertTrue(out.get("ok"), out.get("error"))
                return out
            try:
                await do("service", name="本地测试", api_key="synthetic-secret")
                await do("settings", settings={"mode":"design","design":"自然沉稳的女声"})
                preview = await do("preview", text="早点睡吧。", style="轻声", confirm=True)
                saved = await do("pin", id=preview["id"], name="测试音色", confirm=True)
                await do("clear")
                await do("settings", settings={"mode":"clone","reference":saved["id"],"enabled":True})
                audio = await center.synthesize("s", "早上好。", "轻快", turn="t")
                self.assertTrue(audio["ok"], audio.get("error"))
                self.assertTrue(audio["data"].startswith(b"OggS"))
                self.assertTrue(await center.mark("s", audio["id"], "sent"))
                state = await center.public("s")
                self.assertEqual(state["today"]["calls"], 2)
                self.assertNotIn("synthetic-secret", str(state))
                self.assertEqual([r["model"] for r in calls], [vp.MODELS["design"], vp.MODELS["clone"]])
                self.assertEqual(calls[1]["audio"]["voice"], "data:audio/mpeg;base64,"+preview["audio_base64"])
                self.assertEqual(calls[1]["messages"][1]["content"], "早上好。")
                self.assertNotIn("自然沉稳的女声", str(calls[1]))
            finally:
                await center.close()

    async def test_all_modes_same_endpoint_and_minimal_body(self):
        requests = []
        wav = samples()
        def handle(req):
            requests.append(req)
            return httpx.Response(200, json=reply(wav, {"total_tokens": 42}))
        backend = provider(handle)
        cfg = {"api_key": "synthetic-secret", "mode": "preset", "voice": "茉莉",
               "base_url": "https://other.invalid/", "design": "沉稳", "private": "local-only"}
        with patch.object(vp, "codec_available", return_value=True), \
             patch.object(vp, "_encode", return_value=(b"media", 1.0)):
            for mode in vp.MODELS:
                out = await backend.synthesize(dict(cfg, mode=mode), "今晚早点睡", "轻声", wav)
                self.assertEqual(out, {"data": b"media", "fmt": "mp3", "duration": 1.0,
                                       "usage": 42, "model": vp.MODELS[mode]})
        self.assertEqual(len(requests), 3)
        for req, mode in zip(requests, vp.MODELS):
            self.assertEqual(req.url, "https://api.xiaomimimo.com/v1/chat/completions")
            self.assertEqual(req.method, "POST")
            self.assertEqual(req.headers["authorization"], "Bearer synthetic-secret")
            self.assertNotIn(b"synthetic-secret", req.content)
            self.assertNotIn(b"local-only", req.content)
            body = json.loads(req.content)
            self.assertEqual(body["model"], vp.MODELS[mode])
            self.assertFalse(body["stream"])
            direction = "沉稳\n轻声" if mode == "design" else "轻声"
            self.assertEqual(body["messages"], [{"role":"user", "content":direction},
                                                {"role":"assistant", "content":"今晚早点睡"}])
            expected = {"preset": {"voice":"茉莉"}, "design":{"optimize_text_preview":False},
                        "clone":{"voice":"data:audio/wav;base64,"+base64.b64encode(wav).decode()}}
            self.assertEqual(body["audio"], dict(expected[mode], format="wav"))

    async def test_check_only_lists_models(self):
        def handle(req):
            self.assertEqual(req.url, "https://api.xiaomimimo.com/v1/models")
            self.assertEqual(req.method, "GET")
            self.assertFalse(req.content)
            return httpx.Response(200, json={"data":[{"id":"other"}, {"id":vp.MODELS["clone"]}]})
        with patch.dict(vp.PROVIDERS, custom=provider(handle)), \
             patch.object(vp, "codec_available", return_value=False):
            self.assertEqual(await vp.check({"api_key":"test", "provider":"custom"}),
                             {"ok":True, "models":[vp.MODELS["clone"]], "codec":False})

    async def test_no_request_with_bad_settings_or_missing_codec(self):
        def forbidden(req):
            self.fail("unexpected request")
        with patch.dict(vp.PROVIDERS, mimo=provider(forbidden)):
            for config in ({"api_key": "x\ny"}, {}, {"provider":"unknown"}):
                with self.assertRaisesRegex(vp.VoiceError, "^config$"):
                    await vp.check(config)
            with patch.object(vp, "codec_available", return_value=False):
                with self.assertRaisesRegex(vp.VoiceError, "^codec$"):
                    await vp.synthesize({"api_key":"test"}, "你好")

    async def test_no_redirects_or_implicit_retries_and_redaction(self):
        for status, code in ((302,"invalid"), (400,"invalid"), (401,"auth"), (403,"auth"),
                             (408,"timeout"), (429,"rate"), (500,"unavailable"), (504,"timeout")):
            calls = []
            def respond(req):
                calls.append(req)
                return httpx.Response(status, text="sensitive-provider-message",
                                      headers={"Location":"https://other.invalid/"})
            with self.assertRaises(vp.VoiceError) as error:
                await provider(respond)._request({"api_key":"not-a-real-key"}, {"test":1})
            self.assertEqual(len(calls), 1)
            self.assertEqual(str(error.exception), code)
            self.assertEqual(error.exception.retryable, status in (408, 429, 500, 504))

    async def test_bounded_body_and_bad_json(self):
        for body in (b"{", b"[]", b'{"error":"local-only"}', b" "*2048+b"{}"):
            backend = provider(lambda _:httpx.Response(200, content=body))
            with patch.object(vp, "MAX_REPLY", 1024), self.assertRaisesRegex(vp.VoiceError, "^invalid$"):
                await backend._request({"api_key":"test"}, {})

    async def test_timeout_and_cancel(self):
        for exc, expected in ((httpx.ReadTimeout("secret"),vp.VoiceError),
                              (asyncio.CancelledError(),asyncio.CancelledError)):
            async def respond(req):
                raise exc
            with self.assertRaises(expected) as error:
                await provider(respond).check({"api_key":"test"})
            if expected is vp.VoiceError:
                self.assertEqual(str(error.exception), "timeout")
                self.assertTrue(error.exception.retryable)


if __name__ == "__main__":
    unittest.main()
