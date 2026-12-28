"""Real Star, Context, web request bindings and schema. Disposable root only."""
import asyncio,sys,os,tempfile,importlib,json
from pathlib import Path
root=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(root.parent),sys.argv[1]]
async def exercise(tmp):
    from astrbot.api import AstrBotConfig
    from astrbot.api.star import Context,Star
    from astrbot.api.web import PluginRequest,bind_request_context
    from astrbot.core.utils.astrbot_path import get_astrbot_data_path
    from starlette.requests import Request
    assert Path(get_astrbot_data_path()).resolve().is_relative_to(tmp)
    mod=importlib.import_module(root.name+".main")
    cfg=AstrBotConfig(str(tmp/"isolated.json"),schema=json.loads((root/"_conf_schema.json").read_text("utf8")))
    assert cfg["working_memory"] and cfg["recent_turns"]==16 and not cfg["budget_enabled"]
    ctx=Context(asyncio.Queue(),cfg,*([None]*9))
    counts=[]
    for i in range(2):
        plugin=mod.PersonaEngine(ctx,cfg)
        assert isinstance(plugin,Star) and plugin.store.path.resolve().is_relative_to(tmp)
        await plugin.initialize()
        try:
            routes={path:handler for path,handler,_,_ in ctx.registered_web_apis}
            counts.append(len(ctx.registered_web_apis))
            path="/"+mod.NAME+"/scopes"
            assert routes[path].__self__ is plugin
            for user,code in [("guest",403),("admin",200)]:
                req=Request(dict(type="http",method="GET",path=path,headers=[],query_string=b""))
                with bind_request_context(PluginRequest(req,username=user)):
                    res=await routes[path]()
                    assert res.status_code==code
                    if user=="admin":assert b"recent_turns" in res.body
        finally:await plugin.terminate()
        await asyncio.sleep(0)
        assert not plugin.tasks and not plugin.engine.jobs
    assert counts[0]==counts[1]>20
    print("Two Star lifecycles, API counts",counts,"guest/admin 403/200, tasks 0")
with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
    os.environ["ASTRBOT_ROOT"]=d
    old=Path.cwd()
    try:
        os.chdir(d)
        asyncio.run(exercise(Path(d).resolve()))
    finally:os.chdir(old)

