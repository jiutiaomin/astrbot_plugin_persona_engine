"""Opt-in bounded, zero-content timing trace, memory only."""
from collections import deque
import time
from .engine import scope_id

STAGES={"arrival","waiting","join_attempt","merge_sample","merge_flush","follower_stopped","admitted","llm_request_hook","llm_response_hook","agent_done","decorate","delay_begin","delay_end","delay_skip","sent_hook"}
REASONS={"normal","urgent","disabled","non_llm_or_stream","non_text","no_start","new_arrival","already_applied","invalid","timeout","interrupted"}

class TimingTrace:
    def __init__(self):
        self.scope=None
        self.persona=None
        self.start_mono=0.0
        self.start_wall=0.0
        self.until=0.0
        self.run=0
        self.seq=0
        self.rows=deque(maxlen=256)

    def start(self,scope,persona):
        self.scope=scope;self.persona=persona
        self.start_mono=time.monotonic();self.start_wall=time.time()
        self.until=self.start_mono+600
        self.run+=1;self.seq=0;self.rows.clear()

    def stop(self):
        self.until=0.0
        self.scope=None;self.persona=None

    def active(self):
        if self.scope and time.monotonic()>=self.until:self.stop()
        return bool(self.scope)

    def note(self,event,stage,n=None,reason=None):
        if not self.active() or stage not in STAGES:return
        try:
            if not event.is_private_chat() or event.get_platform_name()!="telegram":return
            prior_scope=event.get_extra("pe_scope")
            if prior_scope and prior_scope!=self.scope:return
            identity=scope_id(event.get_platform_id(),event.get_self_id(),event.get_sender_id(),str(self.persona))
            if identity!=self.scope:return
            marker=event.get_extra("pe_trace_seq")
            if not marker or marker[0]!=self.run:
                self.seq+=1;marker=(self.run,self.seq);event.set_extra("pe_trace_seq",marker)
            if stage=="arrival" and event.get_extra("pe_trace_arrival")==self.run:return
            if stage=="arrival":event.set_extra("pe_trace_arrival",self.run)
            row={"ms":round((time.monotonic()-self.start_mono)*1000,1),"event":marker[1],"stage":stage}
            if type(n) in (int,float):row["n"]=round(n,2)
            if reason in REASONS:row["reason"]=reason
            self.rows.append(row)
        except Exception:
            # Observation must never affect the user message.
            return

    def snapshot(self):
        return {"active":self.active(),"started_at":self.start_wall,"records":list(self.rows)}
