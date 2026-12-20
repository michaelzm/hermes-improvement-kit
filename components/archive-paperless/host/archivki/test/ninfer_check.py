# Re-reads existing documents with archivki's own read_page() into a temp folder (nothing is written to Paperless
# or to /data/cache) and compares with the stored readings from HyperQwen. Usage: ninfer_check.py DOC [DOC...]
import difflib, json, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, "/app")
import httpx, main
pl = main.Paperless()
out = Path("/test/out")
for did in map(int, sys.argv[1:]):
    meta = pl.get(f"documents/{did}/metadata/").json()
    raw = pl.get(f"documents/{did}/download/", params={"original": "true"}).content
    pages = main.pages_of(raw, meta.get("original_mime_type") or "application/pdf")
    tmp = Path(tempfile.mkdtemp())
    with httpx.Client(timeout=900) as client:
        for n, (im, native) in enumerate(pages, 1):
            old = json.loads((main.CACHE / str(did) / f"page{n:03d}.json").read_text())
            t = time.time(); new = main.read_page(client, tmp, n, im, native); dt = time.time() - t
            (out / f"{did}-p{n}-new.txt").write_text(new["text"]); (out / f"{did}-p{n}-old.txt").write_text(old["text"])
            print(json.dumps({"doc": did, "page": n, "sec": round(dt), "agree_old": old["agree"], "agree_new": new["agree"],
                              "self_old": old.get("self"), "self_new": new.get("self"),
                              "same_text": round(difflib.SequenceMatcher(None, old["text"], new["text"]).ratio(), 3),
                              "lines_old": old["text"].count("\n"), "lines_new": new["text"].count("\n")}), flush=True)
