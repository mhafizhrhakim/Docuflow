"""Score DocuFlow table detection on the synthetic multi-table set (audit harness)."""
import os, sys, json, re, time, tempfile
os.environ.setdefault("DOCUFLOW_OCR_CACHE_DIR", tempfile.mkdtemp(prefix="ocrc-"))
os.environ.setdefault("DOCUFLOW_DATA_DIR", tempfile.mkdtemp(prefix="data-"))
HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.environ.get("DOCUFLOW_SRC", os.path.abspath(os.path.join(HERE, "..", "..")))
sys.path.insert(0, SRC)
PDF_DIR = os.environ.get("MULTITABLE_PDF_DIR", os.path.join(HERE, "pdf"))

# Uses the project's normal RapidOCR engine. Set AUDIT_OCR_MODEL_DIR only to
# test with locally supplied det.onnx / rec.onnx / ppocrv5_dict.txt instead.
if os.environ.get("AUDIT_OCR_MODEL_DIR"):
    import backend.engine.ocr_adapter as oa
    from rapidocr import RapidOCR, EngineType
    M = os.environ["AUDIT_OCR_MODEL_DIR"]
    def _get_engine():
        if oa._ENGINE is None:
            oa._ENGINE = RapidOCR(params={
                "Det.engine_type": EngineType.ONNXRUNTIME, "Det.model_path": f"{M}/det.onnx",
                "Rec.engine_type": EngineType.ONNXRUNTIME, "Rec.model_path": f"{M}/rec.onnx",
                "Rec.rec_keys_path": f"{M}/ppocrv5_dict.txt", "Global.use_cls": False,
                "Global.return_word_box": True,
                "EngineConfig.onnxruntime.intra_op_num_threads": 2})
        return oa._ENGINE
    oa._get_engine = _get_engine
from backend.engine.document_parser import inspect_pdf

def norm(s): return re.sub(r"\s+", "", str(s or "")).casefold()

def overlap(a, b):
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0])); iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    area_a = (a[2] - a[0]) * (a[3] - a[1])
    return inter / area_a if area_a else 0

def score(pdf, expected, ocr):
    t = time.perf_counter()
    res = inspect_pdf(open(pdf, "rb").read(), run_ocr=ocr)
    dt = time.perf_counter() - t
    page = res["pages"][0]
    got = [tb for tb in (page.get("tables") or []) if tb.get("source_bbox")]
    report = {"expected_tables": len(expected), "detected_tables": len(got), "seconds": round(dt, 1), "tables": []}
    for e in expected:
        best = max(got, key=lambda g: overlap(e["bbox"], g["source_bbox"]), default=None)
        cov = overlap(e["bbox"], best["source_bbox"]) if best else 0
        if not best or cov < 0.5:
            # Key/value boxes (e.g. "Ship From"/"Ship To") are reported as
            # document info boxes, not data tables. Count them as found there.
            boxes = [b for b in (page.get("document_info_boxes") or []) if b.get("source_bbox")]
            box = max(boxes, key=lambda b: overlap(e["bbox"], b["source_bbox"]), default=None)
            if box and overlap(e["bbox"], box["source_bbox"]) >= 0.5:
                exp_grid = [e["header"]] + e["rows"]
                got_grid = box.get("rows") or []
                total = sum(len(r) for r in exp_grid)
                ok = sum(1 for r, er in enumerate(exp_grid) for c, ev in enumerate(er)
                         if r < len(got_grid) and c < len(got_grid[r]) and norm(got_grid[r][c]) == norm(ev))
                report["tables"].append({"header": e["header"][:3], "found": "info_box",
                                         "cell_acc": round(ok / total, 3)})
                continue
            report["tables"].append({"header": e["header"][:3], "found": False}); continue
        # does the detected table swallow other expected tables?
        swallowed = sum(1 for o in expected if o is not e and overlap(o["bbox"], best["source_bbox"]) > 0.5)
        exp_grid = [e["header"]] + e["rows"]
        got_grid = [best.get("headers") or []] + (best.get("rows") or [])
        if best.get("table_role") == "document_info" and not best.get("headers"):
            # Headerless info grid (e.g. a scan, where a bold header row cannot
            # be seen): compare the whole grid so content is what gets scored.
            got_grid = list(best.get("rows") or [])
        total = sum(len(r) for r in exp_grid); ok = 0
        for r, er in enumerate(exp_grid):
            gr = got_grid[r] if r < len(got_grid) else []
            for c, ev in enumerate(er):
                if c < len(gr) and norm(gr[c]) == norm(ev): ok += 1
        report["tables"].append({"header": e["header"][:3], "found": True, "merged_with_others": swallowed,
                                 "cols": f'{len(best.get("headers") or [])}/{len(e["header"])}',
                                 "rows": f'{len(best.get("rows") or [])}/{len(e["rows"])}',
                                 "cell_acc": round(ok / total, 3)})
    return report, res

if __name__ == "__main__":
    exp = json.load(open(os.path.join(PDF_DIR, "expected.json")))
    kinds = sys.argv[1:] or ["digital", "scan"]
    summary = {}
    for name, tables in exp.items():
        for kind in kinds:
            rep, res = score(os.path.join(PDF_DIR, f"{name}_{kind}.pdf"), tables, ocr=(kind == "scan"))
            summary[f"{name}_{kind}"] = rep
            found = sum(bool(t["found"]) and not t.get("merged_with_others") for t in rep["tables"])
            boxes = sum(t["found"] == "info_box" for t in rep["tables"])
            accs = [t.get("cell_acc", 0) for t in rep["tables"]]
            print(f"{name:28s} {kind:7s} detected {rep['detected_tables']}/{rep['expected_tables']}  "
                  f"clean-found {found}/{len(tables)}{f' (info boxes {boxes})' if boxes else ''}  cell_acc {[a for a in accs]}  {rep['seconds']}s")
            for t in rep["tables"]:
                if not t["found"] or t.get("merged_with_others") or t.get("cell_acc", 1) < 0.95:
                    print("     !", t)
    out = os.environ.get("SCORE_OUT", os.path.join(HERE, "score.json"))
    json.dump(summary, open(out, "w"), indent=1)
