# python3 pages_test.py <service folder>: character sets, tables, menus, feeds, broken files
import sys,importlib.util
s=importlib.util.spec_from_file_location("p3",sys.argv[1]+"/pages.py"); P=importlib.util.module_from_spec(s); s.loader.exec_module(P)
b="Größe 5 € für Müller".encode; bad=0
def ok(n,c):
    global bad; bad+=not c; print("ok     " if c else "PROBLEM",n)
T="Größe 5 € für Müller"
ok("utf-8 without a name",P.decode(T.encode(),"text/html")==T); ok("utf-8 but claims latin-1",P.decode(T.encode(),"text/html; charset=iso-8859-1")==T)
ok("cp1252 named",P.decode(T.encode("cp1252"),"text/html; charset=windows-1252")==T); ok("cp1252 not named",P.decode(T.encode("cp1252"),"text/html")==T)
ok("cut off in the euro sign",P.decode(T.encode()[:12]+b"","text/html").startswith("Größe 5")); ok("unknown name",P.decode(T.encode("cp1252"),"text/html; charset=klingon")!="")
row="<tr><td>Akku</td><td>12 h</td></tr>"; h=f"<?xml version='1.0' encoding='utf-8'?><html><body><nav>Menü Menü</nav><h1>Gerät</h1><table>{row}{row.replace('Akku','Gewicht')}</table><script>x</script><div class='cookie-banner'>Cookies!</div><p>Text eins.</p><p hidden>geheim</p></body></html>"; x=P.everything(h); print(repr(x))
ok("table rows and headings kept","| Akku | 12 h |" in x and "# Gerät" in x); ok("menu, script, cookie banner, hidden text gone",not any(w in x for w in ("Menü","Cookies","geheim")) and "Text eins." in x)
ok("deep nesting does not crash",P.read("text/html",("<div>"*30000+"tief").encode(),"https://x.example/") is not None)
r=P.read("application/rss+xml",b"<rss><channel><item><title>Eins</title><description><![CDATA[<p>Hallo &amp; Welt, das ist ein langer Text fuer den Test hier.</p>]]></description></item></channel></rss>","https://x.example/"); ok("feed","Eins" in r["text"] and "<p>" not in r["text"])
try: P.read("application/pdf",b"%PDF-1.4 kaputt","https://x.example/"); ok("broken PDF",False)
except Exception as e: ok("broken PDF is reported: "+str(e)[:50],True)
print("PROBLEMS:",bad)
