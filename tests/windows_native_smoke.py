"""Optional native manager integration smoke test: synthetic DB, no production data."""
import asyncio,os,sys,tempfile,pathlib,types
from contextlib import contextmanager
ROOT=pathlib.Path(__file__).resolve().parents[1]
sys.dont_write_bytecode=True
async def run(source):
    with tempfile.TemporaryDirectory() as t:
        os.environ["ASTRBOT_ROOT"]=t
        sys.path.insert(0,str(ROOT));sys.path.insert(1,str(source))
        from astrbot.core.persona_mgr import PersonaManager
        from astrbot.core.db.po import Persona
        from engine import Store
        from native_persona import NativePersona
        p=Persona(persona_id="synthetic-role",system_prompt="initial",begin_dialogs=["hi","hello"],tools=["demo-tool"],skills=["demo-skill"],custom_error_message="demo-error")
        class DB:
            async def get_personas(self):return [p]
            async def get_persona_by_id(self,pid):return p if pid==p.persona_id else None
            async def update_persona(self,pid,system_prompt,begin_dialogs,**kwargs):
                assert pid==p.persona_id and begin_dialogs is None and not kwargs
                p.system_prompt=system_prompt;return p
        mgr=PersonaManager(DB(),types.SimpleNamespace(default_conf={}))
        mgr.personas=[p];mgr.get_v3_persona_data()
        store=Store(pathlib.Path(t)/"test.sqlite")
        store.ensure("s","tg / bot / user / synthetic-role","synthetic-role")
        native=NativePersona(mgr,store)
        initial=await native.read("s","synthetic-role")
        res=await native.save("s","synthetic-role",initial["hash"],"synthetic changed",["温和"],True,True)
        assert res["ok"] and mgr.get_persona_v3_by_id("synthetic-role")["prompt"]==p.system_prompt
        assert p.begin_dialogs==["hi","hello"] and p.tools==["demo-tool"] and p.skills==["demo-skill"] and p.custom_error_message=="demo-error"
        assert await native.auto("s","简洁")
        version=store.persona_versions("s")[-1]["id"]
        cur=await native.read("s","synthetic-role")
        await native.rollback("s","synthetic-role",version,cur["hash"],True)
        assert p.system_prompt=="initial"
        print("Actual PersonaManager synthetic smoke passed")
if __name__=="__main__":
    if len(sys.argv)!=2:raise SystemExit("Usage: python windows_native_smoke.py <AstrBot source directory>")
    asyncio.run(run(pathlib.Path(sys.argv[1]).resolve()))
