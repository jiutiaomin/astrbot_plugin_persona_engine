import asyncio, json, unittest
import test_adapter
from test_adapter import Event, Plain
from unittest.mock import patch

class DiagnosticTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp=test_adapter.AdapterTests.asyncSetUp
    asyncTearDown=test_adapter.AdapterTests.asyncTearDown
    async def test_bounded_private_trace(self):
        p=self.plugin
        e=Event("PRIVATE_TEXT_SHOULD_NOT_APPEAR")
        sid=await p.key(e)
        p.timing.note(e,"arrival")
        self.assertFalse(p.timing.rows)
        self.request.body={"action":"start","scope":sid}
        self.assertIn("error",await p.web_timing_control())
        self.request.body["confirm"]=True
        self.assertTrue((await p.web_timing_control())["ok"])
        await p.observe_arrival(e)
        await p.waiting(e)
        self.assertEqual(sum(x["stage"]=="arrival" for x in p.timing.rows),1)
        self.assertTrue(any(x["stage"]=="admitted" for x in p.timing.rows))
        other=Event("different",private=False)
        p.timing.note(other,"arrival")
        other=Event("different")
        other.get_sender_id=lambda:"other-user"
        p.timing.note(other,"arrival")
        self.assertEqual(len({x["event"] for x in p.timing.rows}),1)
        for i in range(300):p.timing.note(e,"delay_end",i,"normal")
        data=await p.web_timing()
        self.assertEqual(len(data["records"]),256)
        encoded=json.dumps(data)
        self.assertNotIn("PRIVATE_TEXT",encoded)
        self.assertNotIn(sid,encoded)
        self.assertTrue(all(set(x)<={"ms","event","stage","n","reason"} for x in data["records"]))
        self.request.username="not-admin"
        self.assertEqual((await p.web_timing())["status_code"],403)
        self.request.username="admin"
        with patch("time.monotonic",return_value=p.timing.until+1):
            self.assertFalse(p.timing.active())
        self.assertEqual(len(p.timing.rows),256)
        self.request.body={"action":"stop"}
        self.assertTrue((await p.web_timing_control())["ok"])
