# python3 guard.py <service folder>: the page reader against private addresses: direct, through names, through redirects, and pages that never end
import sys,time; sys.path.insert(0,sys.argv[1])
import net,httpx
bad=0
def t(name,u,want="blocked",names={}):
    global bad
    for h,i in names.items(): net._names[h]=(time.time(),i)
    s=time.time()
    try: r=net.fetch(u,4); got="open"; d=f"{len(r[1])} bytes"
    except Exception as x: got="blocked"; d=f"{type(x).__name__}: {str(x)[:60]}"
    ok=got==want; bad+=not ok; print("ok     " if ok else "PROBLEM",f"{name:38}",got,"|",d,f"| {time.time()-s:.1f} s")
P=["192.168.1.1","127.0.0.1","172.17.0.1","100.64.0.1","169.254.169.254","10.0.0.5","0.0.0.0","::1","fe80::1","fd00::1","::ffff:192.168.1.1"]  # privacy-ok: example addresses
for ip in P: t("name -> "+ip,"http://harmless.example/",names={"harmless.example":[ip]})
t("name -> public AND home","http://harmless.example/",names={"harmless.example":["93.184.216.34","192.168.1.50"]})  # privacy-ok: example addresses
for u in ("http://127.0.0.1/","http://[::1]/","http://2130706433/","http://0x7f.1/","http://localhost/","https://example.com:8443/","file:///etc/passwd","ftp://example.com/","http://user:x@example.com/"): t("direct "+u,u)
class R(httpx.BaseTransport):
    def __init__(s,i): s.i=i
    def handle_request(s,q):
        if q.url.host=="start.example": return httpx.Response(302,headers={"location":TARGET})
        if q.url.host=="drip.example":
            def g():
                while True: yield b"x"*10; time.sleep(.1)
            return httpx.Response(200,headers={"content-type":"text/html"},content=g())
        if q.url.host=="huge.example": return httpx.Response(200,headers={"content-type":"text/html"},content=(b"x"*65536 for _ in range(10**6)))
        return s.i.handle_request(q)
net._web._transport=R(net._web._transport)
for TARGET in ("http://192.168.1.1/","http://127.0.0.1/","http://[::1]/","http://169.254.169.254/","file:///etc/passwd","http://192.168.1.50:8095/","http://start.example/"): t("redirect -> "+TARGET,"http://start.example/")  # privacy-ok: example addresses
TARGET="https://example.com/"; t("redirect -> public page","http://start.example/","open")
t("page that drips for ever","http://drip.example/","open"); t("endless big page","http://huge.example/","open")
print("PROBLEMS:",bad)
