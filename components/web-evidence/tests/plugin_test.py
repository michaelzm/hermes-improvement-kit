# python3 plugin_test.py <plugin folder>/__init__.py: the plugin against a stand-in for Hermes: normal, weak, service down, long page, #full, question hand-over
import sys,types,importlib.util,json,threading,http.server
def mod(n,**k): m=types.ModuleType(n); m.__dict__.update(k); sys.modules[n]=m; return m
for n in ("plugins","plugins.web","plugins.web.searxng","plugins.web.exa"): mod(n)
mod("plugins.web._common",BaseWebSearchProvider=object,document=lambda u,t,c:{"url":u,"title":t,"content":c},page_error=lambda u,e:{"url":u,"error":e},search_fail=lambda e:{"success":False,"error":e})
class SX:
    def search(s,q,n): return {"success":True,"data":{"web":[{"title":"t%d"%i,"url":"https://a.example/%d"%i,"description":"prev"} for i in range(5)]}}
class EX:
    def extract(s,us): return [{"url":u,"title":"exa","content":"from exa"} for u in us]
mod("plugins.web.searxng.provider",SearXNGWebSearchProvider=SX); mod("plugins.web.exa.provider",ExaWebSearchProvider=EX)
got=[]; ANSWER={}
class H(http.server.BaseHTTPRequestHandler):
    def log_message(s,*a): pass
    def do_POST(s):
        b=json.loads(s.rfile.read(int(s.headers["Content-Length"]))); got.append((s.path,b)); o=json.dumps(ANSWER[s.path]).encode(); s.send_response(200); s.send_header("Content-Length",str(len(o))); s.end_headers(); s.wfile.write(o)
srv=http.server.ThreadingHTTPServer(("127.0.0.1",0),H); threading.Thread(target=srv.serve_forever,daemon=True).start()
import os; os.environ["WEB_EVIDENCE_URL"]=f"http://127.0.0.1:{srv.server_port}"
sp=importlib.util.spec_from_file_location("w",sys.argv[1]); w=importlib.util.module_from_spec(sp); sp.loader.exec_module(w); P=w.WebEvidence(); bad=0
def ok(n,c):
    global bad; bad+=not c; print("ok     " if c else "PROBLEM",n)
R=lambda ev:{"results":[{"url":"https://x.example/","title":"X","date":"2026-12-01","score":8,"passages":["one\ntwo","three"]}],"more":[{"url":"https://y.example/","title":"Y","date":"","preview":"pre"}],"evidence":ev,"stats":{}}
n=w._turn_note(platform="signal",user_message="Was kostet das?",session_id="s1"); ok("note for the turn",n and "Calendar" in n["context"])
w._before_tool("web_search",{"query":"preis x"},"s1"); ANSWER["/search"]=R("ok"); r=P.search("preis x",5); ok("question handed over",got[-1][1]["question"]=="Was kostet das?"); ok("passages marked",r["data"]["web"][0]["description"]=="FROM THE PAGE (published 2026-12-01): one two [...] three"); ok("rest marked as preview",r["data"]["web"][1]["description"].startswith("PREVIEW ONLY")); ok("no note when good","note" not in r)
r=P.search("preis x",5); ok("question used only once",got[-1][1]["question"]=="")
ANSWER["/search"]=R("weak"); r=P.search("z",5); ok("weak evidence: note","other words" in r.get("note",""))
def go(sid):
    w._before_tool("web_search",{"query":"zz"},sid); return P.search("zz",5).get("note","")
w._turn_note(platform="signal",user_message="Gibt es das?",session_id="s2"); N=[go("s2") for _ in range(4)]; ok("nothing fits: again, again, then stop",[x==w.STOP for x in N]==[False,False,True,True])
w._turn_note(platform="signal",user_message="Gibt es das?",session_id="s2"); ok("new message: counting starts again",go("s2")==w.AGAIN)
ANSWER["/search"]={"results":[],"more":[],"evidence":"none","stats":{}}; r=P.search("z",5); ok("nothing found: previews",r["data"]["web"][0]["description"]=="PREVIEW ONLY: prev")
w._before_tool("web_extract",{"urls":["https://l.example/a"]},"s1"); ANSWER["/read"]={"results":[{"url":"https://l.example/a","title":"L","text":"part "*200,"whole":90000,"outline":["A","B"]}]}
r=P.extract(["https://l.example/a"]); ok("page: question handed over",got[-1][1]["question"]=="Was kostet das?" and not got[-1][1]["full"]); ok("excerpt says how to get the rest","#full" in r[0]["content"] and "A; B" in r[0]["content"])
r=P.extract(["https://l.example/a#full"]); ok("#full: whole page, clean address",got[-1][1]["full"] and got[-1][1]["urls"]==["https://l.example/a"])
ANSWER["/read"]={"results":[{"url":"u","title":"S","text":"tiny"}]}; r=P.extract(["https://l.example/s"]); ok("very little text: the longer version wins",r[0]["content"]=="from exa")
ANSWER["/read"]={"results":[{"url":"u","title":"S","text":"a bit more than Exa"}]}; r=P.extract(["https://l.example/s"]); ok("very little text, Exa has less: ours stays",r[0]["content"]=="a bit more than Exa")
ANSWER["/read"]={"results":[{"url":"u","error":"HTTP 403"}]}; r=P.extract(["https://l.example/b"]); ok("unreadable page: Exa",r[0]["content"]=="from exa")
srv.shutdown(); srv.server_close(); r=P.search("q",5); ok("service down: previews",r["data"]["web"][0]["description"]=="PREVIEW ONLY: prev"); r=P.extract(["https://l.example/c"]); ok("service down: page through Exa",r[0]["content"]=="from exa")
print("PROBLEMS:",bad)
