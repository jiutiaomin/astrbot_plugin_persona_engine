"""Read a bounded page at a time via the AstrBot 4.30.5 conversation API."""
import asyncio
import json
from . import shadow, jobs
from .importer import parse_import, MAX_BYTES
from .source_normalizer import digest


class HistoryError(ValueError):
    """Only static, safe errors can be returned to the dashboard."""


def check_available(store, sid, umo, persona):
    with store.db() as c:
        if c.execute("""SELECT 1 FROM import_jobs WHERE scope=? AND stage='shadow'
                AND status IN ('queued','running','paused','review')""", (sid,)).fetchone():
            raise HistoryError("已有未结束的导入，请先在导入历史中继续、审核或取消。")
        return bool(c.execute("SELECT 1 FROM proactive_scopes WHERE umo=? AND persona<>?", (umo,persona)).fetchone())


async def selection(plugin, sid):
    ctx=plugin.context
    bound=await plugin.engine.call(plugin.proactive.row,sid)
    if not bound:
        raise HistoryError("请先选择已绑定的 Telegram 私聊。")
    platform,bot,user,persona=(bound[k] for k in ("platform","bot","sender","persona"))
    umo=bound["umo"]
    if (not user.isdecimal() or not persona or digest(platform,bot,user,persona)!=sid
            or umo!=f"{platform}:FriendMessage:{user}"):
        raise HistoryError("私聊绑定不完整，已停止读取。")
    other=await plugin.engine.call(check_available,plugin.store,sid,umo,persona)
    adapter=ctx.get_platform_inst(platform)
    if (not adapter or adapter.meta().id!=platform or adapter.meta().name!="telegram"
            or str(adapter.get_client().username)!=bot):
        raise HistoryError("当前机器人与所选会话不一致。")
    selected,_,_=await ctx.persona_manager.resolve_selected_persona(umo=umo,platform_name="telegram")
    if selected!=persona:
        raise HistoryError("当前角色已变化，请重新选择。")
    cid=await ctx.conversation_manager.get_curr_conversation_id(umo)
    if not cid:
        raise HistoryError("该私聊没有当前会话。")
    journal=ctx.get_db().conversation_store
    meta=await journal.get_metadata(cid)
    if not meta or not meta.id or meta.conversation_id!=cid or meta.umo!=umo or meta.platform_id!=platform:
        raise HistoryError("当前会话归属无法核对。")
    if (meta.persona_id and meta.persona_id!=persona) or (not meta.persona_id and other):
        raise HistoryError("会话角色不一致或绑定过多个角色，已停止导入。")
    zone=ctx.get_config(umo=umo).get("timezone")
    return journal,dict(id=meta.id,conversation_id=cid,umo=umo,platform_id=platform,
                        persona_id=persona),zone,not bool(meta.persona_id)


def parse_page(meta, page, zone):
    events=[]
    too_big=0
    for event in page:
        if event.conversation_ref!=meta["id"] or event.type!="message.appended":
            raise HistoryError("会话事件归属异常。")
        raw=dict(conversation_ref=event.conversation_ref,type=event.type,version=event.version,
                 event_id=event.event_id,payload=event.payload)
        if len(json.dumps(raw,ensure_ascii=False).encode())>MAX_BYTES-8192:
            too_big+=1
            continue
        events.append(raw)
    raw=json.dumps(dict(conversations_v3=[meta],conversation_events=events),ensure_ascii=False)
    rows,stats=parse_import(raw,"chat","astrbot",meta["umo"],zone)
    stats["total"]+=too_big
    stats["skipped"]["invalid"]+=too_big
    return rows,stats


async def preview(plugin,sid,full=False):
    journal,meta,zone,implicit=await selection(plugin,sid)
    cid=meta["conversation_id"]
    # Freeze the upper seq so new arrivals cannot prolong the scan.
    head=await journal.events(cid,event_type="message.appended",limit=1,descending=True)
    stop=head[0].seq if head else 0
    cursor=0
    seen=set()
    rows=[]
    stats=dict(total=0,skipped=dict(invalid=0,other_role=0,sensitive=0,duplicate=0),
               native=True,implicit=implicit,actors=[],conversation=cid)
    while cursor<stop:
        page=await journal.events(cid,event_type="message.appended",after_seq=cursor,
                                  before_seq=stop+1,limit=128,max_bytes=512*1024)
        if not page or not cursor<page[-1].seq<=stop:
            raise HistoryError("会话记录已变化，请重新读取。")
        cursor=page[-1].seq
        batch,counts=await asyncio.to_thread(parse_page,meta,page,zone)
        stats["total"]+=counts["total"]
        for k,n in counts["skipped"].items():stats["skipped"][k]+=n
        for row in batch:
            if row["digest"] in seen:
                stats["skipped"]["duplicate"]+=1
                continue
            seen.add(row["digest"])
            rows.append(row)
        if stats["total"]>50000 or len(rows)>10000:
            raise HistoryError("单次读取超过 5 万事件或 1 万候选，请用分段文件导入。")
    rows.sort(key=lambda r:(r["created"] is None,r["created"] or 0))
    stamps=[r["created"] for r in rows if r["created"]]
    stats.update(accepted=len(rows),oldest=min(stamps,default=None),newest=max(stamps,default=None))
    eligible=await plugin.engine.call(shadow.prepare,plugin.store,sid,rows,"chat","astrbot",meta["umo"],stats,"",True)
    stats["auto"]=jobs.limits(len(eligible),True)
    _,check,check_zone,check_implicit=await selection(plugin,sid)
    if check!=meta or check_zone!=zone or implicit!=check_implicit:
        raise HistoryError("读取期间切换了会话或角色，请重试。")
    stats["sha256"]=digest(sid,cid,implicit,[(r["digest"],r["created"],r["text"]) for r in eligible])
    return (eligible if full else eligible[:jobs.GROUP_SIZE]),stats,meta["umo"]

