"""AstrBot 4.30.4 PersonaManager only; compare-and-verify native prompt changes."""
import hashlib,re,asyncio
STYLES={"简洁":"表达尽量简洁自然","温和":"使用温和措辞","活泼":"适度轻松活泼","幽默":"适量使用自然幽默","耐心":"解释时耐心清楚","好奇":"适度保持好奇","直接":"表达直接清晰","细致":"必要时给出细致解释"}
def digest(text):return hashlib.sha256(text.encode()).hexdigest()
def style_labels(value):
    if not isinstance(value,str):return []
    tokens=[x.strip() for x in re.split(r"[,，、]",value)]
    return list(dict.fromkeys(t for t in tokens if t in STYLES))[:3]
def block(sid,labels):
    if not labels:return ""
    return "\n\n<!-- PersonaEngine:"+sid+" -->\n"+ "表达建议："+"；".join(STYLES[t] for t in labels)+"。固定核心人格及安全边界优先。\n<!-- /PersonaEngine -->"
def split_prompt(text,sid):
    marker="<!-- PersonaEngine:"+sid+" -->"
    if "<!-- PersonaEngine:" not in text:return text,""
    if text.count("<!-- PersonaEngine:")!=1 or marker not in text or text.count("<!-- /PersonaEngine -->")!=1:raise ValueError("existing managed block conflict")
    a,b=text.split(marker,1);inside,end=b.split("<!-- /PersonaEngine -->",1)
    if end.strip():raise ValueError("managed block moved; reconcile manually")
    return a.rstrip(),inside.strip()
class NativePersona:
    def __init__(self,manager,store):self.manager=manager;self.store=store;self.lock=asyncio.Lock()
    async def list(self):
        return [{"id":p.persona_id} for p in await self.manager.get_all_personas()]
    async def read(self,sid,pid):
        state=await asyncio.to_thread(self.store.state,sid)
        if not state or (state["persona_id"] or state["label"].rsplit(" / ",1)[-1])!=pid:raise ValueError("persona does not match selected scope")
        p=await self.manager.get_persona(pid);prompt=p.system_prompt
        core,managed=split_prompt(prompt,sid)
        return {"id":pid,"core":core,"managed":managed,"hash":digest(prompt),"shared":await asyncio.to_thread(self.store.persona_shared,sid,pid)}
    async def save(self,sid,pid,expected,core,labels,auto,confirmed):
        if confirmed is not True or not isinstance(core,str) or not 1<=len(core)<=20000 or "<!-- PersonaEngine:" in core or "<!-- /PersonaEngine -->" in core:raise ValueError("explicit confirmation and valid core required")
        if not isinstance(labels,list) or len(labels)>3 or any(x not in STYLES for x in labels):raise ValueError("invalid growth styles")
        if type(auto) is not bool:raise ValueError("invalid autosync")
        async with self.lock:
            current=await self.read(sid,pid)
            if current["hash"]!=expected:raise ValueError("persona changed; refresh before saving")
            if auto and current["shared"]:raise ValueError("shared persona cannot auto-sync")
            if not await asyncio.to_thread(self.store.bind,sid,pid,False,expected):raise ValueError("binding conflict")
            old=(await self.manager.get_persona(pid)).system_prompt
            if digest(old)!=expected:raise ValueError("persona changed during save")
            new=core.rstrip()+block(sid,labels)
            if new!=old:
                # Only system_prompt is touched. Native manager preserves other fields.
                await self.manager.update_persona(persona_id=pid,system_prompt=new)
                actual=(await self.manager.get_persona(pid)).system_prompt
                if digest(actual)!=digest(new):raise ValueError("native update verification failed")
                await asyncio.to_thread(self.store.persona_version,sid,pid,old,new,"manual native edit",digest(new))
            if not await asyncio.to_thread(self.store.bind,sid,pid,auto,digest(new)):raise ValueError("auto-sync binding not available")
            await asyncio.to_thread(self.store.set_growth_manual,sid,",".join(labels))
            return {"ok":True,"hash":digest(new)}
    async def auto(self,sid,growth):
        styles=style_labels(growth)
        if not styles:return False
        binding=await asyncio.to_thread(self.store.binding,sid)
        if not binding or not binding["autosync"]:return False
        pid=binding["persona_id"]
        async with self.lock:
            current=await self.read(sid,pid)
            if current["shared"] or current["hash"]!=binding["last_hash"]:return False
            old=(await self.manager.get_persona(pid)).system_prompt
            if digest(old)!=current["hash"]:return False
            new=current["core"]+block(sid,styles)
            if new==old:return True
            await self.manager.update_persona(persona_id=pid,system_prompt=new)
            if (await self.manager.get_persona(pid)).system_prompt!=new:return False
            await asyncio.to_thread(self.store.persona_version,sid,pid,old,new,"bounded growth synchronization",digest(new))
            return True
    async def rollback(self,sid,pid,version,expected,confirmed):
        if confirmed is not True:raise ValueError("confirmation required")
        async with self.lock:
            current=await self.read(sid,pid)
            row=await asyncio.to_thread(self.store.persona_version_old,sid,pid,version)
            if not row or current["hash"]!=expected:raise ValueError("version or hash mismatch")
            # Rollback is explicit, current prompt is preserved as another version.
            old=(await self.manager.get_persona(pid)).system_prompt
            if digest(old)!=expected:raise ValueError("persona changed")
            await self.manager.update_persona(persona_id=pid,system_prompt=row["old"])
            if (await self.manager.get_persona(pid)).system_prompt!=row["old"]:raise ValueError("rollback verification failed")
            await asyncio.to_thread(self.store.persona_version,sid,pid,old,row["old"],"native rollback",digest(row["old"]))
            b=await asyncio.to_thread(self.store.binding,sid)
            if b:await asyncio.to_thread(self.store.bind,sid,pid,False,digest(row["old"]))
            try:_,managed=split_prompt(row["old"],sid);labels=[k for k,v in STYLES.items() if v in managed]
            except ValueError:labels=[]
            await asyncio.to_thread(self.store.set_growth_manual,sid,",".join(labels))
            return {"ok":True}
