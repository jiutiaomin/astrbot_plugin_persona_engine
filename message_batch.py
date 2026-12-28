"""Combine ordinary private text/visual events before AstrBot collects media."""
from dataclasses import dataclass
import os

@dataclass(frozen=True)
class BatchPart:
    event: object
    message_id: str
    text: str
    components: tuple
    raw: object

def parts_for(event):
    return event.get_extra("pe_batch_parts") or (snapshot(event),)

def snapshot(event):
    return BatchPart(event,str(event.message_obj.message_id),event.get_message_str(),
                     tuple(event.message_obj.message),getattr(event.message_obj,"raw_message",None))

def merge_parts(ordered,leader,plain,image):
    parts=tuple(snapshot(e) for e in ordered)
    chain=[];body=[]; transfers=[]
    for part in parts:
        chain.extend(part.components)
        captions=[c.text for c in part.components if isinstance(c,plain) and c.text.strip()]
        count=sum(isinstance(c,image) for c in part.components)
        # Keep original event text and all native album caption components. The
        # original raw message only represents the first album member.
        text=part.text
        if count and captions:
            combined="".join(captions)
            if text!=combined:
                text="\n".join(captions) if not text or text in captions else "\n".join([text,*captions])
        if count:
            body.append((text+"\n" if text else "")+f"〔本条附有 {count} 张图片/贴纸，按消息顺序提供〕")
        else:
            body.append(text)
        follower=part.event
        if follower is leader:
            continue
        tracked=getattr(follower,"_temporary_local_files",())
        for c in part.components:
            if not isinstance(c,image):continue
            ref=c.url or c.file or ""
            for owned in tracked:
                if not ref or os.path.normcase(os.path.normpath(owned))!=os.path.normcase(os.path.normpath(ref)):
                    continue
                if not (callable(getattr(leader,"track_temporary_local_file",None)) and
                        callable(getattr(follower,"untrack_temporary_local_file",None))):
                    raise ValueError("cannot transfer attachment owner")
                if (follower,owned) not in transfers:transfers.append((follower,owned))
    merged="\n".join(body)
    if len(merged)>64000:raise ValueError("merge too large")
    # PreProcess keeps normal image sources alive; only move explicit event
    # ownership when needed. Stop followers after all transfers have committed.
    completed=[]
    try:
        for follower,ref in transfers:
            added=ref not in getattr(leader,"_temporary_local_files",())
            if added:leader.track_temporary_local_file(ref)
            completed.append((follower,ref,added))
            follower.untrack_temporary_local_file(ref)
    except Exception:
        for follower,ref,added in reversed(completed):
            follower.track_temporary_local_file(ref)
            if added:leader.untrack_temporary_local_file(ref)
        raise
    leader.message_str=merged
    leader.message_obj.message_str=merged
    leader.message_obj.message=chain if any(isinstance(c,image) for c in chain) else [plain(merged)]
    leader.set_extra("pe_batch_parts",parts)
    # Never save the synthetic attachment labels as evidence of user speech.
    leader.set_extra("pe_merged",[(part.message_id,part.text) for part in parts])
