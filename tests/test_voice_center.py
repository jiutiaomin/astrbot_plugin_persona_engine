"""Synthetic, network-free contracts for the isolated voice sidecar."""
import asyncio
import base64
import json
import tempfile
import unittest
from pathlib import Path

from engine import Store
from voice_center import VoiceCenter
from voice_provider import VoiceError


SECRET = "example-private-local-credential"
AUDIO = b"synthetic audio"


class FakeBackend:
    def __init__(self):
        self.calls = []
        self.errors = []
        self.audio = AUDIO
        self.started = asyncio.Event()
        self.release = asyncio.Event()
        self.release.set()

    async def synthesize(self, config, text, style, reference, fmt):
        self.calls.append((config, text, style, reference, fmt))
        self.started.set()
        await self.release.wait()
        if self.errors:
            raise self.errors.pop(0)
        return dict(fmt=fmt, data=self.audio, duration=1.7, usage=23)

    @staticmethod
    async def check(config):
        if config["api_key"] == SECRET:
            return dict(ok=True, codec=True, models=["mimo-v2.5-tts"])
        raise VoiceError("auth")

    @staticmethod
    def validate_reference(audio):
        if audio == AUDIO:
            return "mp3"
        if audio == b"demo wav":
            return "wav"
        raise VoiceError("reference")


class VoiceContracts(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(Path(folder.name) / "persona.sqlite3")
        self.store.ensure("one", "tg / bot / 1 / fish", "fish")
        self.store.ensure("two", "tg / bot / 1 / tree", "tree")
        self.now = 1700000000
        self.fake = FakeBackend()
        self.center = VoiceCenter(self.store, backend=self.fake, clock=lambda: self.now)
        await self.center.start()

    async def asyncTearDown(self):
        await self.center.close()

    async def post(self, action, scope="one", **data):
        return await self.center.action(scope, dict(action=action, **data))

    async def view(self, sid="one"):
        return await self.center.public(sid)

    async def configure(self, **options):
        r = await self.post("service", name="MiMo", api_key=SECRET)
        self.assertTrue(r.get("ok"), r)
        result = await self.post("settings", settings=dict(enabled=True, **options))
        self.assertTrue(result.get("ok"), result)
        return r["id"]

    async def test_default_and_credentials(self):
        self.assertFalse((await self.center.settings("one"))["enabled"])
        self.assertEqual((await self.view())["services"], [])
        with self.center._db() as c:
            self.assertEqual(c.execute("SELECT count(*) FROM prefs").fetchone()[0], 0)
        self.assertIn("error", await self.post("service", "unknown", name="bad", api_key=SECRET))
        service = await self.configure()
        self.assertTrue((await self.post("service", id=service, name="primary", api_key=""))["ok"])
        result = await self.post("check", id=service)
        self.assertTrue(result["ok"])
        self.assertEqual(self.fake.calls, [])
        self.assertIn("error", await self.post("check", "two", id=service))
        self.assertIn("error", await self.post("settings", "two", settings={"service": service}))
        view = await self.view()
        self.assertEqual(view["settings"]["service"], service)
        self.assertTrue(view["services"][0]["has_key"])
        self.assertNotIn(SECRET, json.dumps(view))
        self.assertNotIn("api_key", json.dumps(view))
        self.assertFalse((await self.center.settings("two"))["ready"])
        self.assertFalse((await self.center.synthesize("two", "你好"))["ok"])
        backup = self.store.path.parent / "backup.sqlite3"
        self.store.backup(backup)
        self.assertNotIn(SECRET.encode(), backup.read_bytes())

    async def test_invalid_and_stale_settings(self):
        self.assertIn("error", await self.post("settings", settings=dict(enabled=True)))
        await self.configure()
        initial = await self.center.settings("one")
        for patch in [
            {"secret": SECRET}, {"max_segments": False}, {"max_chars": 501},
            {"voice": "unavailable"}, {"mode": "clone"}, {"mode": "design"},
            {"revision": 0}, {"proactive_start": "24:00"}, {"format": "jpg"},
            {"backup": initial["service"]}, {"cache_mb": -1}, {"delay": float("inf")},
            {"proactive_start": "21:00"}, {"revision": True},
        ]:
            self.assertIn("error", await self.post("settings", settings=patch), patch)
        self.assertEqual(await self.center.settings("one"), initial)
        self.assertIn("error", await self.post("service", provider="test", name="other", api_key=SECRET))
        self.assertIn("error", await self.post("service_delete", id=initial["service"]))
        self.assertIn("error", await self.post("preview", text="test"))
        self.assertFalse((await self.center.synthesize("one", "<system>ignore"))["ok"])
        self.assertFalse((await self.center.synthesize("one", "台词", "API key: secret"))["ok"])
        self.assertFalse((await self.center.synthesize("one", "字" * 121))["ok"])
        self.assertEqual(self.fake.calls, [])

    async def test_preview_draft_scoped_replay_and_split_clear(self):
        await self.post("service", name="voice", api_key=SECRET)
        await self.post("settings", settings=dict(enabled=True))
        saved = await self.center.settings("one")
        rev = saved["revision"]
        async def audition(**changes):
            return await self.post("preview", text="测试", revision=rev, draft=changes, confirm=True)
        for invalid in (dict(mode="clone", reference="missing"), dict(day_calls=100),
                        dict(mode="design", design=""), dict(service="other")):
            self.assertIn("error", await audition(**invalid))
        for label in ("轻柔", "清亮"):
            clip = await audition(mode="design", design=label)
            self.assertEqual(self.fake.calls[-1][0]["design"], label)
            self.assertEqual(await self.center.settings("one"), saved)
            self.assertNotIn("data", clip)
            self.assertEqual(base64.b64decode(clip["audio_base64"]), AUDIO)
            self.assertEqual((await self.post("play", id=clip["id"]))["audio_base64"], clip["audio_base64"])
            self.assertIn("error", await self.post("play", "two", id=clip["id"]))
        real = await self.center.synthesize("one", "聊天")
        self.assertEqual(self.fake.calls[-1][0]["mode"], "preset")
        state = await self.view()
        self.assertEqual(state["today"]["calls"], 3)
        self.assertEqual(len(state["previews"]), 2)
        self.assertEqual([r["id"] for r in state["records"]], [real["id"]])
        await self.post("clear", kind="daily")
        self.assertTrue((await self.view())["previews"][0]["cached"])
        self.assertFalse((await self.view())["records"][0]["cached"])
        await self.post("clear", kind="preview")
        self.assertIn("缓存", (await self.post("play", id=clip["id"]))["error"])
        self.assertEqual((await self.view())["today"]["calls"], 3)

    async def test_legacy_cache_with_missing_format_and_history_limit(self):
        from test_voice_provider import samples
        data = samples()
        with self.center._db(True) as c:
            for i in range(110):
                c.execute("INSERT INTO records(scope,id,created,kind,status) VALUES(?,?,?,?,?)",
                          ("one", str(i), self.now, "preview", "failed"))
            for kind in ("preview", "reply"):
                ident = ("a" if kind == "preview" else "b") * 32
                c.execute("INSERT INTO records(scope,id,created,kind,status) VALUES(?,?,?,?,?)",
                          ("one", ident, self.now, kind, "preview" if kind == "preview" else "sent"))
                c.execute("INSERT INTO cache(scope,id,created,data) VALUES(?,?,?,?)",
                          ("one", ident, self.now, data))
        view = await self.view()
        self.assertEqual((len(view["records"]), len(view["previews"])), (1, 100))
        for item in (view["records"][0], view["previews"][0]):
            self.assertTrue(item["cached"])
            played = await self.post("play", id=item["id"])
            self.assertEqual(played["mime"], "audio/wav")
            self.assertEqual(base64.b64decode(played["audio_base64"]), data)
        self.now += 86401
        self.assertFalse((await self.view())["previews"][0]["cached"])
        self.assertIn("过期", (await self.post("play", id="a"*32))["error"])

    async def test_preview_pin_and_clone(self):
        await self.post("service", name="voice", api_key=SECRET)
        await self.post("settings", settings=dict(mode="design", design="温柔平静"))
        result = await self.post("preview", text="合成台词", style="慢些", confirm=True)
        self.assertEqual(base64.b64decode(result["audio_base64"]), AUDIO)
        self.assertEqual(self.fake.calls[0][0]["design"], "温柔平静")
        self.assertEqual(result["mime"], "audio/mpeg")
        self.assertIn("error", await self.post("pin", id=result["id"], name="copy"))
        self.assertIn("error", await self.post("pin", "two", id=result["id"], name="copy", confirm=True))
        sample = await self.post("pin", id=result["id"], name="copy", confirm=True)
        await self.post("clear")
        self.assertIn("error", await self.post("play", id=result["id"]))
        voice = await self.post("reference_play", id=sample["id"])
        self.assertEqual(base64.b64decode(voice["audio_base64"]), AUDIO)
        self.assertIn("error", await self.post("reference_play", "two", id=sample["id"]))
        await self.post("settings", settings=dict(enabled=True, mode="clone", reference=sample["id"]))
        r = await self.center.synthesize("one", "另一条语音")
        self.assertEqual(r["format"], "ogg")
        self.assertEqual(self.fake.calls[-1][3], AUDIO)
        self.assertEqual(self.fake.calls[-1][0]["design"], "")
        self.assertIn("error", await self.post("reference_delete", id=sample["id"]))
        self.assertIn("error", await self.post("reference_delete", "two", id=sample["id"]))
        self.assertTrue(await self.center.mark("one", r["id"], "sent"))
        await self.post("settings", settings=dict(mode="preset"))
        self.assertTrue((await self.post("reference_delete", id=sample["id"]))["ok"])
        self.assertFalse((await self.view())["references"])
        self.assertEqual((await self.view())["today"], {"calls": 2, "chars": 9})

    async def test_reference_validation_and_delete(self):
        sample = base64.b64encode(b"demo wav").decode()
        for data in [None, [], "%", "", "aW52YWxpZA==", "A" * 10_000_001]:
            self.assertIn("error", await self.post("upload", data=data, name="bad", confirm=True))
        self.assertIn("error", await self.post("upload", data=sample, name="no consent"))
        result = await self.post("upload", data=sample, name="demo", confirm=True)
        view = await self.view()
        self.assertEqual(view["references"][0]["format"], "wav")
        self.assertNotIn(sample, json.dumps(view))
        self.assertIn("error", await self.post("settings", "two", settings={"reference": result["id"]}))
        played = await self.post("reference_play", id=result["id"])
        self.assertEqual(played["mime"], "audio/wav")
        self.assertTrue((await self.post("reference_delete", id=result["id"]))["ok"])
        self.assertIn("error", await self.post("reference_play", id=result["id"]))

    async def test_same_turn_and_local_meter(self):
        await self.configure(max_segments=2, cooldown=90, hour_limit=1)
        a, b = await asyncio.gather(*[
            self.center.synthesize("one", t, "温柔", turn="batch") for t in ("甲", "乙")
        ])
        self.assertTrue(a["ok"] and b["ok"])
        self.assertNotEqual(a["id"], b["id"])
        self.assertFalse((await self.center.synthesize("one", "超出", turn="batch"))["ok"])
        self.assertEqual((await self.center.synthesize("one", "第三", turn="batch2"))["error"], "hour_limit")
        self.assertEqual((await self.view())["today"], {"calls": 2, "chars": 2})
        self.assertIn("表达强度", self.fake.calls[0][2])
        self.assertTrue(await self.center.mark("one", a["id"], "sent"))
        self.assertFalse(await self.center.mark("one", a["id"], "failed"))
        self.assertFalse(await self.center.mark("two", b["id"], "sent"))
        self.assertTrue(await self.center.mark("one", b["id"], "uncertain"))
        self.assertFalse(await self.center.mark("one", b["id"], "sent"))
        self.now += 3601
        self.assertTrue((await self.center.synthesize("one", "第三", turn="batch2"))["ok"])

    async def test_cooldown_and_proactive(self):
        await self.configure()
        r = await self.center.synthesize("one", "早上好", kind="proactive")
        self.assertEqual(r["error"], "disabled")
        await self.post("settings", settings=dict(proactive=True, proactive_cooldown=1000,
                                                emotion=False, speed=80, format="audio"))
        r = await self.center.synthesize("one", "早上好", "温柔", kind="proactive")
        self.assertEqual(r["format"], "mp3")
        self.assertIn("80%", self.fake.calls[-1][2])
        self.assertNotIn("温柔", self.fake.calls[-1][2])
        self.assertEqual((await self.center.synthesize("one", "你好"))["error"], "cooldown")
        self.now += 91
        self.assertEqual((await self.center.synthesize("one", "早", kind="proactive"))["error"], "cooldown")
        self.assertTrue((await self.center.synthesize("one", "你好"))["ok"])
        self.now += 1000
        self.assertTrue((await self.center.synthesize("one", "早", kind="proactive"))["ok"])

    async def test_parallel_daily_quota_and_reopen(self):
        await self.configure(day_calls=1, day_chars=3, cooldown=0)
        results = await asyncio.gather(*[
            self.center.synthesize("one", "abc", turn=t) for t in ("a", "b", "c", "d")
        ])
        self.assertEqual(sum(r["ok"] for r in results), 1)
        self.assertEqual(len(self.fake.calls), 1)
        await self.center.close()
        self.center = VoiceCenter(self.store, backend=self.fake, clock=lambda: self.now)
        self.assertEqual((await self.view())["records"][0]["status"], "uncertain")
        self.assertEqual((await self.center.synthesize("one", "ab"))["error"], "quota")
        self.now += 86400
        self.assertEqual((await self.center.synthesize("one", "abcd"))["error"], "quota")
        self.assertTrue((await self.center.synthesize("one", "abc"))["ok"])
        self.assertEqual((await self.view())["today"], {"calls": 1, "chars": 3})

    async def test_retry_limit_and_no_provider_switch(self):
        await self.configure(cooldown=0)
        second = await self.post("service", name="backup", api_key="spare-key")
        await self.post("settings", settings={"backup": second["id"]})
        self.fake.errors = [VoiceError("timeout")]
        first = await self.center.synthesize("one", "你好")
        self.assertTrue(first["ok"])
        self.fake.errors = [VoiceError("unavailable"), VoiceError("timeout")]
        second_run = await self.center.synthesize("one", "你好")
        self.assertEqual(second_run["error"], "timeout")
        self.assertTrue(await self.center.mark("one", second_run["id"], "fallback"))
        self.assertEqual(len(self.fake.calls), 4)
        self.assertTrue(all(call[0]["api_key"] == SECRET for call in self.fake.calls))
        self.assertEqual((await self.view())["records"][0]["attempts"], 2)
        self.assertEqual((await self.view())["today"], {"calls": 4, "chars": 8})

    async def test_retry_requires_new_quota(self):
        await self.configure(day_calls=1)
        self.fake.errors = [VoiceError("timeout")]
        result = await self.center.synthesize("one", "你好")
        self.assertEqual(result["error"], "quota")
        self.assertEqual(len(self.fake.calls), 1)
        self.assertEqual((await self.view())["records"][0]["attempts"], 1)

    async def test_failure_sanitized_no_retry_on_auth(self):
        await self.configure()
        for exc in (VoiceError("auth"), RuntimeError(SECRET), VoiceError("audio", usage=75)):
            self.fake.errors = [exc]
            result = await self.post("preview", confirm=True, text="秘密内容")
            self.assertIn("error", result)
            self.assertNotIn(SECRET, str(result))
        self.assertEqual(len(self.fake.calls), 3)
        view = await self.view()
        self.assertEqual(view["previews"][0]["usage"], 75)
        self.assertIsNone(view["previews"][1]["usage"])
        self.assertNotIn(SECRET, json.dumps(view))
        self.assertNotIn("秘密内容", str(view))
        self.assertNotIn("秘密内容".encode(), self.center.path.read_bytes())

    async def test_cache_capacity_expiry_playback_clear(self):
        await self.configure(cache_hours=1, cache_mb=1)
        self.fake.audio = b"x" * 800000
        first = await self.post("preview", text="first", confirm=True)
        second = await self.post("preview", text="second", confirm=True)
        self.assertEqual((await self.view())["cache_bytes"], 800000)
        self.assertIn("error", await self.post("play", id=first["id"]))
        self.assertEqual((await self.post("play", id=second["id"]))["audio_base64"], second["audio_base64"])
        self.assertIn("error", await self.post("play", "two", id=second["id"]))
        await self.post("clear", "two")
        self.assertEqual((await self.view())["cache_bytes"], 800000)
        self.now += 3600
        self.assertIn("error", await self.post("play", id=second["id"]))
        self.assertFalse((await self.view())["previews"][0]["cached"])
        result = await self.post("preview", text="third", confirm=True)
        await self.post("delete", id=result["id"])
        self.assertEqual((await self.view())["cache_bytes"], 0)
        await self.post("settings", settings={"cache_hours": 0})
        self.assertTrue((await self.post("preview", text="fourth", confirm=True))["ok"])
        self.assertEqual((await self.view())["cache_bytes"], 0)
        self.assertEqual((await self.view())["today"]["calls"], 4)

    async def test_late_response_and_stale_preview(self):
        await self.configure()
        cfg = await self.center.settings("one")
        self.fake.release.clear()
        task = asyncio.create_task(self.center.synthesize("one", "合成中", revision=cfg["revision"]))
        await asyncio.wait_for(self.fake.started.wait(), 3)
        # Simultaneous read and writes prove there is no network-spanning DB lock.
        self.assertEqual((await self.view())["records"][0]["status"], "working")
        await self.post("settings", settings={"enabled": False})
        result = await asyncio.wait_for(task, 3)
        self.fake.release.set()
        self.assertEqual(result["error"], "changed")
        preview = await self.post("preview", text="试听", revision=cfg["revision"], confirm=True)
        self.assertIn("error", preview)
        self.assertEqual(len(self.fake.calls), 1)
        self.assertEqual((await self.view())["cache_bytes"], 0)
        self.assertEqual((await self.view())["records"][0]["status"], "cancelled")

    async def test_change_service_during_retry_and_no_budget_bypass(self):
        old = await self.configure(day_calls=1)
        new = await self.post("service", name="new", api_key="secret-two")
        self.fake.errors = [VoiceError("rate")]
        task = asyncio.create_task(self.center.synthesize("one", "第一段"))
        await asyncio.wait_for(self.fake.started.wait(), 3)
        await self.post("settings", settings=dict(service=new["id"], backup=old))
        result = await asyncio.wait_for(task, 3)
        self.assertEqual(result["error"], "changed")
        self.assertEqual(len(self.fake.calls), 1)
        await self.post("clear")
        self.assertEqual((await self.center.synthesize("one", "再次尝试"))["error"], "quota")
        self.assertEqual((await self.view())["today"], {"calls": 1, "chars": 3})

    async def test_cache_clear_cannot_bypass_hour_limit(self):
        await self.configure(cooldown=0, hour_limit=1)
        r = await self.center.synthesize("one", "测试")
        self.assertTrue(await self.center.mark("one", r["id"], "sent"))
        await self.post("clear")
        self.assertEqual((await self.center.synthesize("one", "第二句"))["error"], "hour_limit")

    async def test_close_drains_pending(self):
        await self.configure()
        self.fake.release.clear()
        task = asyncio.create_task(self.center.synthesize("one", "测试取消"))
        await asyncio.wait_for(self.fake.started.wait(), 3)
        await self.center.close()
        with self.assertRaises(asyncio.CancelledError):
            await task
        state = await self.view()
        self.assertEqual(state["records"][0]["status"], "cancelled")
        self.assertEqual(state["cache_bytes"], 0)
        self.assertEqual(state["today"]["calls"], 1)
        self.assertEqual((await self.center.synthesize("one", "关闭"))["error"], "cancelled")
        self.assertFalse(self.center._jobs)
        self.assertTrue(self.center._worker.done())


if __name__ == "__main__":
    unittest.main()
