"""Run the official context manager on an isolated synthetic conversation."""
import asyncio, os, sys, tempfile
from pathlib import Path
sys.path[:0]=[str(Path(__file__).resolve().parents[1]),sys.argv[1]]
async def run():
    from astrbot.core.agent.context.manager import ContextManager,ContextConfig
    from astrbot.core.agent.message import Message
    from continuity import recent, clean
    rows=[]
    for n in range(40):
        rows.extend([dict(role="user",content=f"相机问题 {n}"),dict(role="assistant",content="检查",tool_calls=[dict(id=str(n),function=dict(name="check",arguments="{}"))]),
                     dict(role="tool",content="ok",tool_call_id=str(n)),dict(role="assistant",content="已回答")])
    msgs=[Message(**r) for r in rows]+[Message(role="user",content="然后呢")]
    for limit in (-1,16,24):
        view=await ContextManager(ContextConfig(enforce_max_turns=limit,truncate_turns=1)).process(msgs.copy())
        assert len(view)==(161 if limit==-1 else (limit-1)*4+1)
        if limit>0:
            assert [r.content for r in view[:-1]]==[r["content"] for r in recent(rows,limit)]
            assert len(clean(recent(rows,limit),lambda _:False))==limit-1
        print("max turns",limit,"messages",len(view))
with tempfile.TemporaryDirectory() as d:
    os.environ["ASTRBOT_ROOT"]=d
    asyncio.run(run())
