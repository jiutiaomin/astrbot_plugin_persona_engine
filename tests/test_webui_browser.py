"""Optional local Chromium integration with a synthetic AstrBot bridge, no live service."""
import json, pathlib, unittest
try:
 from playwright.sync_api import sync_playwright
except ImportError:
 sync_playwright=None

def synthetic_bridge():
  m={"id":"m","scope":"s","layer":"preference","key":"雨天","text":"我喜欢雨天","summary":"喜欢雨天","created":1700000000,"updated":1700000000,"status":"current","active":1,"protected":0,"hits":1,"sources":[{"source_id":"t","quote":"我喜欢雨天","source_at":1700000000}],"edits":[],"versions":[{"id":"m","text":"我喜欢雨天","status":"current","created":1700000000}]}
  g={"scopes":[{"id":"s","label":"synthetic test"}],"settings":{"memory":True,"automatic":True,"active":True,"daily_budget":18000,"analysis_max_tokens":600,"batch_turns":4,"recall_count":6,"context_chars":1800,"tool_calls":2,"dream_minutes":30,"merge_seconds":.8,"chars_per_second":25,"dreaming":True},"usage_today":15,"fts":True,"chat_providers":[{"id":"mock","model":"mock"}],"embedding_providers":[],"backups":[]}
  d={"state":{"label":"synthetic test","model":"mock","affection":5,"familiarity":7,"trust":6,"rapport":4,"last_at":1700000000,"mood":0},"memories":[m],"history":[],"pending":1,"usage":[{"kind":"analysis","created":1700000000,"input":10,"output":5}],"dreams":[]}
  bridge=f"""let g={json.dumps(g,ensure_ascii=False)},d={json.dumps(d,ensure_ascii=False)};window.posts=[];
window.AstrBotPluginView={{ready:async()=>true,apiGet:async p=>p==='scopes'?g:d,apiPost:async(p,v)=>{{posts.push([p,v]);if(p==='settings')Object.assign(g.settings,v);if(p.startsWith('search/'))return {{memories:d.memories,embedding_available:false}};if(p.startsWith('memory/')){{if(v.action==='edit')d.memories[0].text=v.text;if(v.action==='delete')d.memories=[]}};return {{ok:true,file:'backup-test.sqlite3'}}}}}};"""
  return bridge

@unittest.skipIf(sync_playwright is None or not pathlib.Path('/usr/lib/chromium/chromium').exists(),"Chromium / Playwright unavailable")
class WebBrowser(unittest.TestCase):
 def test_actual_html_entry_and_bridge(self):
  html=(pathlib.Path(__file__).resolve().parents[1]/"views/manage/index.html").read_text('utf8')
  bridge=synthetic_bridge()
  with sync_playwright() as pw:
   browser=pw.chromium.launch(executable_path='/usr/bin/chromium',headless=True,args=['--no-sandbox'])
   page=browser.new_page(viewport={"width":390,"height":844});errors=[];page.on("pageerror",lambda err:errors.append(str(err)))
   page.route("http://persona.test/api/plugin/page/bridge-sdk.js",lambda r:r.fulfill(body=bridge,content_type="text/javascript"))
   page.route("http://persona.test/",lambda r:r.fulfill(body=html,content_type="text/html"))
   page.goto("http://persona.test/");page.locator("#liveStatus").get_by_text("已连接") if False else None
   page.wait_for_function("document.querySelector('#liveStatus').textContent==='已连接'")
   def nav(id):
    page.locator("#menu").click();page.locator(f'[data-act="nav:{id}"]').click()
   nav("memory");page.get_by_text("喜欢雨天",exact=True).first.wait_for()
   page.locator('[data-act="detail:0"]').click();page.get_by_text("我喜欢雨天",exact=True).first.wait_for()
   page.locator('[data-act="edit"]').click();page.locator("#editText").fill("喜欢阴雨");page.locator('dialog [data-act="confirm"]').click()
   page.wait_for_function("posts.some(x=>x[0]==='memory/s/m' && x[1].text==='喜欢阴雨')")
   page.locator('[data-act="tab:retrieval"]').click();page.locator("#recallQuery").fill("雨天");page.locator('[data-act="retrieve"]').click()
   page.wait_for_function("document.querySelector('#retrievalResults').textContent.includes('喜欢阴雨')")
   for name in ("person","model","settings","backup","stats","appearance"):nav(name)
   page.locator('[data-v3="mode"][data-mode="oled"]').click();self.assertEqual(page.locator("body").evaluate("x=>getComputedStyle(x).backgroundColor"),"rgb(0, 0, 0)")
   page.locator('[data-v3="mode"][data-mode="contrast"]').click();self.assertEqual(page.locator("body").evaluate("x=>getComputedStyle(x).color"),"rgb(255, 255, 255)")
   page.locator('[data-v3="mode"][data-mode="light"]').click()
   self.assertTrue(page.evaluate("document.documentElement.scrollWidth<=innerWidth"))
   nav("model");page.locator('[data-config="daily_budget"]').fill("16000");page.locator('[data-act="save"]').click()
   page.wait_for_function("posts.some(x=>x[0]==='settings' && x[1].daily_budget===16000)")
   self.assertEqual(errors,[])
   browser.close()
