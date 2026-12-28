"""Optional source-contract test against AstrBot 4.30.4 or 4.30.5.

Executes only the exact native source statements for pre-admission stop and
per-event streaming recheck, plus the pre-send streaming skip guard. This is
a synthetic contract smoke test, NOT an actual Telegram or provider run.
Usage: PYTHONPATH=.:tests python tests/native_timing_contract.py /path/to/astrbot-src
"""
import ast
import asyncio
from pathlib import Path
import tomllib
import sys
import time
import types
from test_adapter import AdapterTests,Event,Plain

ROOT=Path(sys.argv[1]).resolve()
version=tomllib.loads((ROOT/"pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
assert version in ("4.30.4","4.30.5")
print("Local source contract",version)
core=ROOT/"astrbot/core"

def source_function(path,cls,method):
    tree=ast.parse(path.read_text(encoding="utf-8"))
    node=next(x for x in tree.body if isinstance(x,ast.ClassDef) and x.name==cls) if cls else tree
    return next(x for x in node.body if isinstance(x,(ast.FunctionDef,ast.AsyncFunctionDef)) and x.name==method)

def async_slice(name,args,body,namespace):
    f=ast.AsyncFunctionDef(name=name,args=ast.parse("def _("+args+"):pass").body[0].args,
         body=body,decorator_list=[],returns=None,type_comment=None,type_params=[])
    m=ast.fix_missing_locations(ast.Module(body=[f],type_ignores=[]))
    exec(compile(m,"<pinned astrbot source contract>","exec"),namespace)
    return namespace[name]

async def exercise():
    h=AdapterTests();await h.asyncSetUp()
    try:
        p=h.plugin
        p.cfg.update(typing=False,merge=False,delay=True,delay_mode="fixed",delay_fixed=.6,delay_max=2.5)
        # The official input admission guard stops followers before model input.
        native=source_function(core/"agent_input.py",None,"prepare_agent_input")
        guard=next(n for n in native.body if isinstance(n,ast.If) and "OnWaitingLLMRequestEvent" in ast.unparse(n.test))
        async def call_event_hook(event,kind):
            await p.waiting(event)
            return event.stopped
        guard_check=async_slice("guard_check","event",[guard,ast.Return(value=ast.Constant(True))],
            {"call_event_hook":call_event_hook,"EventType":types.SimpleNamespace(OnWaitingLLMRequestEvent=1)})
        async def prepare_agent_input(context,event,**kwargs):
            if await guard_check(event) is None:return None
            return types.SimpleNamespace(streaming=kwargs["streaming"])
        # Execute core's complete preference block (before AND after the plugin's waiting hook).
        native=source_function(core/"pipeline/process_stage/method/agent_sub_stages/internal.py",
                              "InternalAgentSubStage","process")
        stmts=next(n.body for n in native.body if isinstance(n,ast.Try))
        start=next(i for i,n in enumerate(stmts) if ast.unparse(n)=="streaming = self.streaming_response")
        end=next(i for i,n in enumerate(stmts) if ast.unparse(n)=="input.streaming = streaming")
        pref=async_slice("native_preference","self,event,provider_wake_prefix='',target=None",
            stmts[start:end+1]+[ast.Return(value=ast.Name(id="input",ctx=ast.Load()))],
            {"prepare_agent_input":prepare_agent_input})
        state=types.SimpleNamespace(streaming_response=True,
             ctx=types.SimpleNamespace(plugin_manager=types.SimpleNamespace(context=None)))
        # The streaming choice controls whether intermediate output takes the skip branch.
        decorate=source_function(core/"pipeline/result_decorate/stage.py","ResultDecorateStage","process")
        early=decorate.body[:3]
        assert any("STREAMING_RESULT" in ast.unparse(n) for n in early),[ast.unparse(n) for n in early]
        types_enum=types.SimpleNamespace(STREAMING_RESULT=1,STREAMING_FINISH=2,LLM_RESULT=3)
        hook_allowed=async_slice("hook_allowed","self,event",
             early+[ast.Return(value=ast.Constant(True))],{"ResultContentType":types_enum})
        for enforce in (False,True):
            p.cfg["delay_nonstream"]=enforce
            ev=Event("片段")
            input=await pref(state,ev)
            assert input.streaming is not enforce
            assert state.streaming_response is True # no global change
            t=time.monotonic()
            # Synthetic provider: first text at .1s, completion at .3s.
            await asyncio.sleep(.1)
            if input.streaming:
                ev.get_result=lambda:types.SimpleNamespace(chain=[Plain("字")],result_content_type=1)
                assert await hook_allowed(None,ev) is None
                first_visible=time.monotonic()-t
                await asyncio.sleep(.2)
                completed=time.monotonic()-t
            else:
                await asyncio.sleep(.2)
                completed=time.monotonic()-t
                ev.get_result=lambda:types.SimpleNamespace(chain=[Plain("字")],result_content_type=3,is_llm_result=lambda:True)
                assert await hook_allowed(None,ev) is True
                await p.before_send(ev)
                first_visible=time.monotonic()-t
            print("streaming",input.streaming,"provider complete",round(completed,3),"first visible",round(first_visible,3))
            assert (first_visible-completed>=.5) if enforce else (first_visible<completed)
        # Actual guard rejects merged follower after plugin stop_event; leader still admits.
        p.cfg.update(merge=True,merge_min_seconds=1,merge_max_seconds=1,merge_limit_seconds=2,delay=False)
        e1,e2=Event("一","1"),Event("二","2")
        # Run stock 4.30.4's pre-hook typing block on the two real event instances.
        assert 'await event.send_typing()' in ast.unparse(stmts[start-1])
        early_typing=async_slice("native_indicator","event,is_wakeup=False",[stmts[start-1]],{})
        sent=[]
        p.cfg["typing"]=True
        for ev in (e1,e2):
            async def indicator(event=ev):sent.append(event)
            ev.send_typing=indicator
            await p.observe_arrival(ev)
            await early_typing(ev)
        assert not sent
        first=asyncio.create_task(pref(state,e1))
        await asyncio.sleep(.05)
        second=asyncio.create_task(pref(state,e2))
        admitted=await asyncio.gather(first,second)
        assert sum(x is not None for x in admitted)==1
        leader=e1 if admitted[0] is not None else e2
        assert sent==[leader]
        assert leader.message_str=="一\n二"
        # Reciprocal closing goes through the exact same core pre-admission guard.
        p.cfg.update(merge=False,delay=False)
        seed=Event("hello","seed");await p.observe_arrival(seed)
        sid=seed.get_extra("pe_inbound_scope")
        assert p.proactive.save(sid,{"enabled":False,"natural_close":True},False,time.time())
        bot=Event("reply","bot");bot.get_result=lambda:types.SimpleNamespace(chain=[Plain("Good night!")],is_llm_result=lambda:True,async_stream=None)
        await p.before_send(bot);await p.trace_sent(bot)
        closing=Event("good night","close")
        assert await pref(state,closing) is None and closing.stopped
        assert await pref(state,Event("Good night? Can you help?","question")) is not None
        print("Native source contract PASS; follower/reciprocal closure rejected, question admitted, per-turn override only; no real API calls.")

    finally:
        await h.asyncTearDown()
asyncio.run(exercise())
