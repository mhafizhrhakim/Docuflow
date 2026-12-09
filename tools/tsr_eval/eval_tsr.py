"""Measure DocuFlow vs RapidTable table-structure models on scanned pages.

Runs on your machine (needs internet once so rapid_table can download its
model). Nothing here is used by the app; it only produces numbers so a model
is adopted only if it beats the current pipeline on YOUR documents.

    pip install "rapid-table>=2,<3"
    python tools/tsr_eval/eval_tsr.py --model slanet_plus
    python tools/tsr_eval/eval_tsr.py --model unitable      # needs torch

Cases: tools/multitable_benchmark scans + scan pages listed in
tools/sample_benchmark/ground_truth.json found in samples/real_documents/.
"""
import argparse, sys, os, json, re, time, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.environ.setdefault('DOCUFLOW_DATA_DIR', tempfile.mkdtemp())
import numpy as np, pymupdf
from html.parser import HTMLParser
from rapidfuzz import fuzz
from backend.engine.document_parser import inspect_pdf
from rapid_table import RapidTable, RapidTableInput, ModelType

ap = argparse.ArgumentParser()
ap.add_argument("--model", default="slanet_plus", choices=[m.value for m in ModelType])
ap.add_argument("--model-path", default=None, help="local model file/dir (optional)")
ap.add_argument("--samples", default=str(ROOT / "samples" / "real_documents"))
ap.add_argument("--dpi", type=int, default=200)
args = ap.parse_args()
engine = RapidTable(RapidTableInput(model_type=ModelType(args.model), model_dir_or_path=args.model_path))
norm = lambda s: re.sub(r"\s+", "", str(s or "")).casefold()

class Grid(HTMLParser):
    def __init__(self):
        super().__init__(); self.rows = []; self.cell = None; self.spans = {}
    def handle_starttag(self, tag, attrs):
        if tag == "tr": self.rows.append([])
        if tag in ("td", "th"):
            a = dict(attrs); self.cell = {"text": "", "colspan": int(a.get("colspan", 1)), "rowspan": int(a.get("rowspan", 1))}
    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.cell is not None:
            self.rows[-1].append(self.cell); self.cell = None
    def handle_data(self, data):
        if self.cell is not None: self.cell["text"] += data

def html_to_grid(html):
    p = Grid(); p.feed(html or "")
    grid, carry = [], {}
    for r, cells in enumerate(p.rows):
        row, c = [], 0
        it = iter(cells)
        while True:
            while (r, c) in carry: row.append(carry.pop((r, c))); c += 1
            cell = next(it, None)
            if cell is None: break
            for k in range(cell["colspan"]):
                row.append(cell["text"].strip() if k == 0 else "")
                for rr in range(1, cell["rowspan"]): carry[(r + rr, c)] = ""
                c += 1
        grid.append(row)
    return grid

def score(expected, got):
    total = exact = tol = 0
    for r, er in enumerate(expected):
        gr = got[r] if r < len(got) else []
        for c, ev in enumerate(er):
            if isinstance(ev, dict):
                if ev.get("any"): total += 1; exact += 1; tol += 1; continue
                ev = ev.get("prefix", "")
                gv = norm(gr[c] if c < len(gr) else "")[:len(norm(ev))]
            else:
                gv = norm(gr[c] if c < len(gr) else "")
            total += 1; e = gv == norm(ev); exact += e; tol += e or fuzz.ratio(gv, norm(ev)) >= 90
    return total, exact, tol

def ours_grid(t):
    h = [x for x in (t.get("headers") or [])]
    return ([h] if any(str(x).strip() for x in h) else []) + [list(r) for r in t.get("rows") or []]

def box_overlap(a, b):
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0])); iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    return ix * iy / max(1e-6, min((a[2]-a[0])*(a[3]-a[1]), (b[2]-b[0])*(b[3]-b[1])))

cases = []
mt = json.load(open(ROOT / 'tools/multitable_benchmark/pdf/expected.json'))
for name, tables in mt.items():
    cases.append((str(ROOT / f'tools/multitable_benchmark/pdf/{name}_scan.pdf'), 0,
                  [([t["header"]] + t["rows"], t["bbox"]) for t in tables]))
truth_path = ROOT / 'tools/sample_benchmark/ground_truth.json'
truth = json.load(open(truth_path, encoding='utf-8')) if truth_path.exists() else {}
loose = lambda n: re.sub(r"[\s_]+", " ", n).strip().lower()
available = {loose(p.name): p for p in Path(args.samples).glob('*.pdf')} if Path(args.samples).exists() else {}
for f, pages in truth.items():
    if f.startswith('_') or loose(f) not in available:
        continue
    doc = pymupdf.open(available[loose(f)])
    for page, tables in pages.items():
        idx = int(page) - 1
        if idx >= len(doc) or len(doc[idx].get_text().strip()) > 50:
            continue  # scan pages only (no native text layer)
        cases.append((str(available[loose(f)]), idx,
                      [(([t["headers"]] if t["headers"] else []) + t["rows"], None) for t in tables]))
agg = {"ours": [0, 0, 0], "rapid": [0, 0, 0]}; rt_time = 0.0
for path, pno, expected in cases:
    doc = pymupdf.open(path); one = pymupdf.open(); one.insert_pdf(doc, from_page=pno, to_page=pno)
    result = inspect_pdf(one.tobytes(), run_ocr=True)
    tables = result["pages"][0]["tables"]
    page = one[0]
    for exp_grid, exp_box in expected:
        # pick our table: by bbox when known, else by best content score
        if exp_box:
            cand = max(tables, key=lambda t: box_overlap(exp_box, t["source_bbox"]), default=None)
        else:
            cand = max(tables, key=lambda t: score(exp_grid, ours_grid(t))[2], default=None)
        if cand is None: continue
        o = score(exp_grid, ours_grid(cand))
        x0, y0, x1, y1 = cand["source_bbox"]
        clip = pymupdf.Rect(x0 - 6, y0 - 6, x1 + 6, y1 + 6) & page.rect
        pix = page.get_pixmap(dpi=args.dpi, clip=clip)
        img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)[:, :, :3].copy()
        t0 = time.perf_counter(); out = engine(img); rt_time += time.perf_counter() - t0
        rg = html_to_grid(out.pred_html)
        rp = score(exp_grid, rg)
        for k, v in (("ours", o), ("rapid", rp)):
            for i in range(3): agg[k][i] += v[i]
        label = os.path.basename(path)[:22] + f" p{pno+1}"
        print(f"{label:28s} {str(exp_grid[0][:2])[:34]:36s} ours {o[1]:3d}/{o[0]:<3d} ({o[2]:3d})   rapidtable {rp[1]:3d}/{rp[0]:<3d} ({rp[2]:3d})")
for k, (t, e, tl) in agg.items():
    print(f"TOTAL {k:6s} exact {e}/{t} = {100*e/t:.1f}%   tolerant {tl}/{t} = {100*tl/t:.1f}%")
print(f"RapidTable ({args.model}) time incl. its own OCR on crops: {rt_time:.1f}s")
print("Adopt a model only if it beats 'ours' on exact AND on the real scan pages.")
