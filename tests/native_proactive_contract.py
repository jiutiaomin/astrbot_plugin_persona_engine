"""Execute actual local AstrBot 4.30.4 Context.send_message/MessageSession
statements against fake Telegram adapter only. No local database or real client."""
import ast,asyncio,dataclasses,enum,sys,types,tomllib,logging
from pathlib import Path
ROOT=Path(sys.argv[1])
assert tomllib.loads((ROOT/"pyproject.toml").read_text(encoding="utf-8"))["project"]["version"] in ("4.30.4","4.30.5")
core=ROOT/"astrbot/core"
def cls(path,name):
 return next(x for x in ast.parse(path.read_text(encoding="utf-8")).body if isinstance(x,ast.ClassDef) and x.name==name)
def fn(path,classname,name):
 return next(x for x in cls(path,classname).body if isinstance(x,(ast.FunctionDef,ast.AsyncFunctionDef)) and x.name==name)
def run(node,ns):
 exec(compile(ast.fix_missing_locations(ast.Module(body=[node],type_ignores=[])),"<local native source>","exec"),ns)
ns={"__name__":__name__,"Enum":enum.Enum,"dataclass":dataclasses.dataclass,"field":dataclasses.field}
run(cls(core/"platform/message_type.py","MessageType"),ns)
run(cls(core/"platform/message_session.py","MessageSession"),ns)
MessageType=ns["MessageType"];MessageSession=ns["MessageSession"]
ns["MessageSesion"]=MessageSession
ns["current_message_event"]=types.SimpleNamespace(get=lambda:None)
ns["logger"]=logging.getLogger("native-synthetic")
ns["Plain"]=lambda text:types.SimpleNamespace(text=text)
class Chain:
 def __init__(self):self.chain=[]
node=fn(core/"message/message_event_result.py","MessageChain","message")
for arg in node.args.args:arg.annotation=None
node.returns=None
run(node,ns);Chain.message=ns["message"]
for name in ("send_message","get_platform_inst"):
 node=fn(core/"star/context.py","Context",name)
 for arg in node.args.args:arg.annotation=None
 node.returns=None
 run(node,ns)
class FakeAdapter:
 def __init__(self,id):self.id=id;self.out=[]
 def meta(self):return types.SimpleNamespace(id=self.id,name="telegram")
 async def send_by_session(self,session,chain):self.out.append((str(session),chain.chain[0].text))
class FakeContext:
 get_platform_inst=ns["get_platform_inst"];send_message=ns["send_message"]
 def __init__(self,a,b):self.platform_manager=types.SimpleNamespace(platform_insts=[a,b])
 def get_config(self,umo=None):return {}
async def main():
 a,b=FakeAdapter("tg-one"),FakeAdapter("tg-two")
 c=FakeContext(a,b)
 assert c.get_platform_inst("tg-two") is b
 target="tg-two:FriendMessage:123"
 assert MessageSession.from_str(target).message_type is MessageType.FRIEND_MESSAGE
 assert await c.send_message(target,Chain().message("synthetic test?"))
 assert not a.out and b.out==[(target,"synthetic test?")]
 assert not await c.send_message("unknown:FriendMessage:123",Chain().message("never sent"))
 native=fn(core/"platform/sources/telegram/tg_adapter.py","TelegramPlatformAdapter","send_by_session")
 tree=ast.unparse(native)
 assert "session.session_id" in tree and "TelegramPlatformEvent.send_with_client" in tree
 assert "MessageChain" in (ROOT/"astrbot/api/event/__init__.py").read_text(encoding="utf-8")
 print("Native Context exact private-session send path PASS with fake adapter, no Telegram delivery")
asyncio.run(main())
