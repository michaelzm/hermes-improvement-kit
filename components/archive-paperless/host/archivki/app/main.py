"""archivki: reads and files every Paperless document with PaddleOCR (CPU) + Qwen4 (vision).

For each document without the tag "KI geprüft":
  1. pages from the original file (photos at full resolution; born-digital PDF pages keep their own text)
  2. PaddleOCR reads each photo; Qwen4 compares OCR and image and writes the corrected text
  3. Qwen4 files the document (title, sender, kind, date, tags); every value is checked against the text
  4. the corrected text and the values are written to Paperless, tag "KI geprüft" (+ "Bitte prüfen" if the two
     readers disagreed or a value had to be dropped)
Per-page results are cached in /data/cache, so a restart resumes. Only this document's fields are changed;
the service's Paperless user cannot delete anything.
"""
from __future__ import annotations

import io, json, logging, os, sys, time, traceback
from pathlib import Path

import httpx
from PIL import Image, ImageOps

import einordnen, lesen

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", stream=sys.stdout)
log = logging.getLogger("archivki")
for noisy in ("httpx", "ppocr", "paddlex", "paddle"):
    logging.getLogger(noisy).setLevel(logging.WARNING)

PL = os.environ.get("PAPERLESS_URL", "http://host.docker.internal:8095").rstrip("/")
TOKEN = os.environ["PAPERLESS_TOKEN"]
RECIPIENTS = [s.strip() for s in os.environ.get("ARCHIVKI_RECIPIENTS", "").split(",") if s.strip()]
DONE_TAG, CHECK_TAG, FAIL_TAG = "KI geprüft", "Bitte prüfen", "KI-Fehler"
CACHE = Path(os.environ.get("ARCHIVKI_CACHE", "/data/cache"))
DRY = os.environ.get("ARCHIVKI_DRY") == "1"
CONFIRM = 0.9            # OCR and Qwen agree on at least this share of numbers: page confirmed
SELF_AGREE = 0.97       # else two Qwen readings must agree this well
NATIVE_TEXT = 200          # a PDF page with this much own text is born-digital: its text is exact


class Paperless:
    def __init__(self):
        self.c = httpx.Client(base_url=PL, headers={"Authorization": f"Token {TOKEN}", "Accept": "application/json; version=9"},
                              timeout=120)

    def all(self, path: str, **params) -> list[dict]:
        out, url = [], f"/api/{path}/"
        params = {"page_size": 100, **params}
        while url:
            r = self.c.get(url, params=params)
            r.raise_for_status()
            j = r.json()
            out += j["results"]
            url, params = j.get("next"), None
        return out

    def get(self, path: str, **kw):
        r = self.c.get(f"/api/{path}", **kw)
        r.raise_for_status()
        return r

    def patch(self, path: str, data: dict):
        r = self.c.patch(f"/api/{path}", json=data)
        r.raise_for_status()
        return r.json()

    def post(self, path: str, data: dict):
        r = self.c.post(f"/api/{path}", json=data)
        r.raise_for_status()
        return r.json()


def pages_of(raw: bytes, mime: str) -> list[tuple[Image.Image | None, str]]:
    """-> per page (image for OCR/Qwen or None, native text or "")."""
    if mime.startswith("image/"):
        return [(ImageOps.exif_transpose(Image.open(io.BytesIO(raw))).convert("RGB"), "")]
    import fitz
    doc = fitz.open(stream=raw, filetype="pdf")
    out = []
    for page in doc:
        text = page.get_text().strip()
        imgs = page.get_images(full=True)
        big = [x for x in imgs if x[2] * x[3] >= 1_000_000]
        if len(text) >= NATIVE_TEXT and not (len(big) == 1 and len(imgs) == 1):
            out.append((None, text))                         # born-digital page: exact text
            continue
        if len(big) == 1 and len(imgs) == 1:                 # a photo/scan per page: take it at full resolution
            data = doc.extract_image(big[0][0])["image"]
            im = Image.open(io.BytesIO(data)).convert("RGB")
            rot = page.rotation
            if rot:
                im = im.rotate(-rot, expand=True)
        else:
            pix = page.get_pixmap(dpi=300)
            im = Image.open(io.BytesIO(pix.tobytes("png"))).convert("RGB")
        out.append((im, ""))
    return out


_ocr = None


def paddle(im: Image.Image) -> tuple[str, Image.Image]:
    """-> (OCR text, the page turned upright)."""
    global _ocr
    import numpy as np
    if _ocr is None:
        os.environ["PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK"] = "True"
        from paddleocr import PaddleOCR
        _ocr = PaddleOCR(lang="de", use_doc_orientation_classify=True, use_doc_unwarping=True,
                         use_textline_orientation=True, cpu_threads=int(os.environ.get("ARCHIVKI_THREADS", "8")))
    big = im
    if im.size[0] * im.size[1] > 16_000_000:                 # keep memory in check for huge scans
        big = im.copy()
        big.thumbnail((4000, 4000))
    r = _ocr.predict(np.array(big)[:, :, ::-1])[0]
    angle = int((r.get("doc_preprocessor_res") or {}).get("angle") or 0)
    upright = im.rotate(angle, expand=True) if angle in (90, 180, 270) else im
    return "\n".join(r["rec_texts"]), upright


def read_page(client: httpx.Client, cache: Path, n: int, im: Image.Image | None, native: str) -> dict:
    f = cache / f"page{n:03d}.json"
    if f.exists():
        return json.loads(f.read_text())
    if im is None:
        res = {"text": native, "source": "pdf-text", "agree": [1.0, 1.0]}
    else:
        t0 = time.time()
        ocr, upright = paddle(im)
        t1 = time.time()
        try:
            text = lesen.transcribe(client, upright, ocr)
            agree = list(lesen.agreement(ocr, text))
            res = {"text": text, "ocr": ocr, "source": "paddle+qwen", "agree": agree}
            if min(agree) < CONFIRM:
                # the OCR can't confirm this page (often a poor photo): a second, independent Qwen reading must
                # agree on every number instead
                try:
                    second = lesen.transcribe(client, upright, ocr, temps=(0.4, 0.6))
                    res["self"] = list(lesen.agreement(second, text))
                except ValueError:
                    res["self"] = [0.0, 0.0]
        except ValueError as e:  # Qwen answered but unusably (looping/cut off): keep the OCR text rather than nothing
            res = {"text": ocr, "ocr": ocr, "source": "paddle", "agree": [0.0, 0.0], "error": type(e).__name__}
        log.info("  Seite %d: OCR %.0fs, Qwen %.0fs, OCR↔Qwen %s, Qwen↔Qwen %s", n, t1 - t0, time.time() - t1, res["agree"], res.get("self", "-"))
    f.write_text(json.dumps(res, ensure_ascii=False))
    return res


def process(pl: Paperless, client: httpx.Client, doc: dict, ids: dict) -> None:
    did = doc["id"]
    meta = pl.get(f"documents/{did}/metadata/").json()
    raw = pl.get(f"documents/{did}/download/", params={"original": "true"}).content
    pages = pages_of(raw, meta.get("original_mime_type") or "application/pdf")
    log.info("Dokument #%d: %d Seite(n) – %s", did, len(pages), doc["title"][:60])
    cache = CACHE / str(did)
    cache.mkdir(parents=True, exist_ok=True)
    res = [read_page(client, cache, n, im, native) for n, (im, native) in enumerate(pages, 1)]

    text = "\n\n".join((f"── Seite {n} ──\n" if len(res) > 1 else "") + r["text"] for n, r in enumerate(res, 1)).strip()
    doubt = [n for n, r in enumerate(res, 1)
             if r["source"] == "paddle" or r["text"] == lesen.ILLEGIBLE
             or (min(r["agree"]) < CONFIRM and min(r.get("self", [0.0])) < SELF_AGREE)]
    page1 = next((im for im, _ in pages if im is not None), None)
    if page1 is None:                                        # born-digital: render page 1 for the look
        import fitz
        pix = fitz.open(stream=raw, filetype="pdf")[0].get_pixmap(dpi=110)
        page1 = Image.open(io.BytesIO(pix.tobytes("png"))).convert("RGB")
    vals, notes = einordnen.classify(client, page1, text, types=list(ids["types"]), tags=list(ids["tags"]),
                                     correspondents=list(ids["corr"]), recipients=RECIPIENTS)
    if doubt:
        notes.append("Text nicht sicher bestätigt auf Seite " + ", ".join(map(str, doubt)))
        # nothing is lost: the raw OCR of those pages goes below the corrected text (found by search)
        text += "\n\n── Ungeprüfte OCR (zur Sicherheit) ──\n" + "\n\n".join(
            f"Seite {n}:\n{res[n - 1].get('ocr', '')}" for n in doubt)

    data: dict = {"content": text}
    if vals.get("title"):
        data["title"] = vals["title"]
    if vals.get("document_type"):
        data["document_type"] = ids["types"][vals["document_type"]]
    if vals.get("created"):
        data["created"] = vals["created"]
    if vals.get("correspondent"):
        name = vals["correspondent"]
        if name not in ids["corr"] and not DRY:
            ids["corr"][name] = pl.post("correspondents/", {"name": name, "matching_algorithm": 0, "owner": None})["id"]
        data["correspondent"] = ids["corr"].get(name)
    tags = [ids["tags"][t] for t in vals.get("tags", [])] + [ids["marks"][DONE_TAG]]
    if notes:
        tags.append(ids["marks"][CHECK_TAG])
    data["tags"] = sorted(set(tags))
    log.info("  → %s", json.dumps({k: v for k, v in {**vals, "notes": notes}.items()}, ensure_ascii=False))
    if DRY:
        (cache / "dry.json").write_text(json.dumps({"data": {**data, "content": text[:3000]}, "notes": notes}, ensure_ascii=False, indent=1))
        return
    pl.patch(f"documents/{did}/", data)
    if notes:
        pl.post("documents/%d/notes/" % did, {"note": "KI-Prüfung: " + "; ".join(notes)})


def lookups(pl: Paperless) -> dict:
    marks = {t["name"]: t["id"] for t in pl.all("tags") if t["name"] in (DONE_TAG, CHECK_TAG, FAIL_TAG)}
    return {"types": {t["name"]: t["id"] for t in pl.all("document_types")},
            "tags": {t["name"]: t["id"] for t in pl.all("tags") if t["name"] not in (DONE_TAG, CHECK_TAG, FAIL_TAG)},
            "corr": {c["name"]: c["id"] for c in pl.all("correspondents") if not any(einordnen.norm(c["name"]) == einordnen.norm(r) for r in RECIPIENTS)},
            "marks": marks}


def main() -> None:
    pl = Paperless()
    fails_file = CACHE.parent / "fails.json"                  # survives the restart after each batch
    fails: dict[int, int] = {int(k): v for k, v in json.loads(fails_file.read_text()).items()} if fails_file.exists() else {}
    only = {int(x) for x in os.environ.get("ARCHIVKI_ONLY", "").split(",") if x.strip()}
    skip = {int(x) for x in os.environ.get("ARCHIVKI_SKIP", "").split(",") if x.strip()}
    log.info("archivki läuft (%s)", "Probelauf" if DRY else "schreibt nach Paperless")
    while True:
        try:
            ids = lookups(pl)
            todo = [d for d in pl.all("documents", ordering="id", fields="id,title,tags")
                    if ids["marks"][DONE_TAG] not in d["tags"] and ids["marks"][FAIL_TAG] not in d["tags"]
                    and (not only or d["id"] in only) and d["id"] not in skip]
            if DRY:
                todo = [d for d in todo if not (CACHE / str(d["id"]) / "dry.json").exists()]
            offline = False

            def failed(d: dict, e: Exception) -> None:
                fails[d["id"]] = fails.get(d["id"], 0) + 1
                log.error("Dokument #%d fehlgeschlagen (%d/3): %s", d["id"], fails[d["id"]], e)
                traceback.print_exc()
                fails_file.write_text(json.dumps(fails))
                if fails[d["id"]] >= 3 and not DRY:
                    pl.patch(f"documents/{d['id']}/", {"tags": sorted(set(d["tags"]) | {ids['marks'][FAIL_TAG]})})

            for d in todo:
                with httpx.Client(timeout=900) as client:
                    try:
                        process(pl, client, d, ids)
                        fails.pop(d["id"], None)
                    except (httpx.ConnectError, httpx.TimeoutException, httpx.RemoteProtocolError) as e:
                        log.warning("Qwen4/Paperless nicht erreichbar (%s) – später nochmal", type(e).__name__)
                        offline = True                       # not the document's fault: retry next round
                        break
                    except httpx.HTTPStatusError as e:
                        if e.response.status_code >= 500:    # e.g. Qwen4 still starting after a reboot
                            log.warning("Qwen4/Paperless antwortet %s – später nochmal", e.response.status_code)
                            offline = True
                            break
                        failed(d, e)
                    except Exception as e:  # noqa: BLE001
                        failed(d, e)
            if todo and not offline and _ocr is not None and not DRY:
                # nothing left to read: end the process so PaddleOCR's ~2.5 GB go back to the system; Docker
                # restarts a fresh, small (~60 MB) poller that loads PaddleOCR again only when new pages arrive
                log.info("Alles gelesen – PaddleOCR wird entladen")
                fails_file.write_text(json.dumps(fails))
                sys.exit(0)
        except Exception as e:  # noqa: BLE001 - Paperless or Qwen down: wait and retry
            log.error("Durchlauf fehlgeschlagen: %s", e)
        if os.environ.get("ARCHIVKI_ONCE") == "1":
            return
        time.sleep(30)


if __name__ == "__main__":
    main()
