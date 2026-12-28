"""Real 4.30.5 event pages against a synthetic SQLite database. Deny writes during preview."""
import asyncio,importlib,os,sys,tempfile
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace as NS
root=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(root.parent),str(root),str(root/"tests"),sys.argv[1]]

async def run(tmp):
    from astrbot.core.db.po import ConversationV3,ConversationEvent
    from astrbot.core.db.conversation import ConversationStore
    from astrbot.core.conversation_mgr import ConversationManager
    from astrbot.api.star import Context
    from astrbot.core.utils.astrbot_path import get_astrbot_data_path
    from sqlalchemy.ext.asyncio import create_async_engine,async_sessionmaker
    from sqlalchemy import event
    from test_adapter import Context as FakeContext
    assert Path(get_astrbot_data_path()).resolve().is_relative_to(tmp)
    mod=importlib.import_module(root.name+".main")
    db=create_async_engine("sqlite+aiosqlite:///:memory:")
    sessions=async_sessionmaker(db,expire_on_commit=False)
    umo="tg:FriendMessage:1"
    async with db.begin() as conn:
        for table in (ConversationV3,ConversationEvent):
            await conn.run_sync(table.__table__.create)
    async with sessions.begin() as session:
        session.add(ConversationV3(id=42,conversation_id="one",platform_id="tg",umo=umo,persona_id=None))
        for i in range(1,135):
            msg=dict(role="user",content=[dict(type="text",text="天气"+str(i)),
                dict(type="text",text="secret",_no_save=True),
                dict(type="text",text="<system_reminder>Current datetime: 2026-03-02 10:00 (CST), Weekday: Mon</system_reminder>")])
            session.add(ConversationEvent(conversation_ref=42,seq=i,event_id="e"+str(i),type="message.appended",payload=dict(message=msg)))
        session.add(ConversationEvent(conversation_ref=42,seq=135,type="context.rebased",payload=dict(messages=[msg])))
    reads=[]
    @event.listens_for(db.sync_engine,"before_cursor_execute")
    def check(conn,cursor,statement,parameters,context,executemany):
        assert statement.lstrip().upper().startswith("SELECT")
        reads.append(statement)
    @asynccontextmanager
    async def get_db():
        async with sessions() as session:yield session
    helper=NS(get_db=get_db)
    helper.conversation_store=ConversationStore(helper)
    manager=ConversationManager(helper)
    manager.session_conversations[umo]="one"
    ctx=Context(asyncio.Queue(),{},helper,None,None,manager,None,FakeContext().persona_manager,None,None,None)
    ctx.get_platform_inst=lambda _:NS(meta=lambda:NS(name="telegram",id="tg"),get_client=lambda:NS(username="bot"))
    ctx.get_config=lambda **kw:dict(timezone="Asia/Shanghai")
    plugin=mod.PersonaEngine(ctx,{})
    try:
        sid=mod.scope_id("tg","bot","1","p1")
        plugin.store.ensure(sid,"tg / bot / 1 / p1","p1")
        plugin.proactive.inbound(sid,umo,"tg","bot","1","p1",1700000000)
        sample,stats,actor=await plugin.read_history(sid)
        assert stats["total"]==134 and stats["inferred"]==134 and len(sample)==50
        assert sample[0]["text"]=="天气1" and actor==umo
        initial=len(reads)
        rows,again,_=await plugin.read_history(sid,True)
        assert len(rows)==134 and rows[-1]["text"]=="天气134" and stats["auto"]["groups"]==3
        assert stats["sha256"]==again["sha256"]
        assert not plugin.store.pending(sid) and not plugin.store.import_summary(sid)
        print("PASS 134 events, 50 sampled, 134 full,",initial,"+",len(reads)-initial,"SELECTs, zero host writes")
    finally:
        await plugin.terminate()
        await db.dispose()

with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
    os.environ["ASTRBOT_ROOT"]=d
    original=Path.cwd()
    try:
        os.chdir(d)
        asyncio.run(run(Path(d).resolve()))
    finally:os.chdir(original)

