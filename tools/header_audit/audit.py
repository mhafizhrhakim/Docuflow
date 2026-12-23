"""Run the extraction on the header audit layouts and compare with truth.json.

    python tools/header_audit/make_layouts.py            # once, writes tools/header_audit/out
    python tools/header_audit/audit.py [OUT_DIR] [--detail]

Run from the repository root (inside the backend container: docker compose
exec backend python tools/header_audit/audit.py). Scanned PDFs go through OCR,
so a full run takes several minutes. For every table it reports whether the
headers match, how many cells differ, how many of those carry no yellow
review mark ("silent"), and missing or extra rows. An empty column with no
label is counted apart ("blank_cols"): the values beside it are still
compared under their own headers.
"""
import collections, difflib, glob, json, os, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
args = [a for a in sys.argv[1:] if not a.startswith("--")]
res_dir = args[0] if args else str(Path(__file__).resolve().parent / "out")
detail = "--detail" in sys.argv
TRUTH = json.load(open(f"{res_dir}/truth.json"))
norm = lambda v: re.sub(r"\s+", " ", str(v or "")).strip()
fold = lambda v: norm(v).casefold()

def display_rows(t):
    count = max([len(t.get("headers") or [])] + [len(r) for r in t["rows"]] + [1])
    rows = [[str(c or "") for c in list(r) + [""] * (count - len(r))] for r in t["rows"]]
    for item in t.get("context_rows") or []:
        if not item or item.get("type") != "item_attribute_continuation": continue
        ri = item.get("row_index")
        if not isinstance(ri, int) or not (0 <= ri < len(rows)): continue
        ci = item.get("column_index")
        if not isinstance(ci, int) or not (0 <= ci < count):
            ci = max(range(count), key=lambda c: sum(len(r[c]) for r in rows))
        text = str(item.get("text") or "").strip()
        if not text: continue
        cur = rows[ri][ci].strip()
        if any(l.strip().lower() == text.lower() for l in cur.splitlines()): continue
        rows[ri][ci] = (cur + "\n" + text) if cur else text
    return rows

def logical_tables(result):
    """Data tables in reading order; a headerless (or same-header) table with the same width on a later page continues the previous one."""
    out = []
    for page in result["pages"]:
        for t in page.get("tables") or []:
            if t.get("is_data_table") is False and t.get("is_source_table") is False: continue
            if not t.get("rows"): continue
            hdr = [norm(h) for h in t.get("headers") or []]
            rows = [[norm(c) for c in r] for r in display_rows(t)]
            rf = t.get("rows_need_review") or []; cf = t.get("cell_review_flags") or []
            flags = [(bool(rf[i]) if i < len(rf) else False, [bool(x) for x in (cf[i] if i < len(cf) else [])]) for i in range(len(rows))]
            width = max([len(hdr)] + [len(r) for r in rows])
            prev = out[-1] if out else None
            if prev and prev["last_page"] < page["page_number"] and width == prev["width"] and (not any(hdr) or [fold(h) for h in hdr] == [fold(h) for h in prev["headers"]]):
                prev["rows"] += rows; prev["flags"] += flags; prev["last_page"] = page["page_number"]; prev["pieces"] += 1
                continue
            out.append({"headers": hdr, "rows": rows, "flags": flags, "width": width, "last_page": page["page_number"], "pieces": 1, "review_required": bool(t.get("review_required"))})
    return out

def header_match(truth_alts, got):
    return any(fold(a) == fold(got) for a in truth_alts)

def score(name, result):
    truth_tables = TRUTH[name]; got_tables = logical_tables(result); used = set(); reports = []
    for tt in truth_tables:
        key = lambda row: " ".join(row[:2])
        tkeys = [key([norm(c) for c in r]) for r in tt["rows"]]
        best, best_ratio = None, 0.0
        for gi, gt in enumerate(got_tables):
            if gi in used: continue
            ratio = difflib.SequenceMatcher(a=tkeys, b=[key(r) for r in gt["rows"]], autojunk=False).ratio()
            # headers help when the key columns are shifted
            hdr_hits = sum(any(header_match(alts, h) for h in gt["headers"]) for alts in tt["headers"]) / len(tt["headers"])
            ratio = max(ratio, hdr_hits * 0.9)
            if ratio > best_ratio: best, best_ratio = gi, ratio
        rep = {"found": best is not None and best_ratio >= 0.3}
        if not rep["found"]:
            rep.update(cells=sum(len(r) for r in tt["rows"]), wrong=sum(len(r) for r in tt["rows"]), silent=sum(len(r) for r in tt["rows"]), header_ok=False, hcount_ok=False,
                       missing_rows=len(tt["rows"]), extra_rows=0, header_issues=["TABLE NOT FOUND"], examples=[])
            reports.append(rep); continue
        used.add(best); gt = got_tables[best]
        th = tt["headers"]; gh = gt["headers"]
        rep["hcount_ok"] = len(gh) == len(th)
        issues = []
        for c, alts in enumerate(th):
            got = gh[c] if c < len(gh) else "<none>"
            if not header_match(alts, got): issues.append(f"col{c+1}: want {alts[0]!r} got {got!r}")
        if len(gh) > len(th): issues.append(f"extra header cols: {gh[len(th):]}")
        rep["header_ok"] = not issues; rep["header_issues"] = issues; rep["got_headers"] = gh; rep["pieces"] = gt["pieces"]
        tr = [[norm(c) for c in r] for r in tt["rows"]]; gr = gt["rows"]; gf = gt["flags"]
        # Columns that are empty in every row and have no header are extra blank columns: noted, then ignored
        # so that values are compared under their own header.
        width = max([len(gh)] + [len(r) for r in gr])
        blank = [c for c in range(width) if not (gh[c] if c < len(gh) else "") and not any((r[c] if c < len(r) else "") for r in gr)]
        rep["blank_cols"] = len(blank)
        if blank and "--raw" not in sys.argv:
            keep = [c for c in range(width) if c not in blank]
            gr = [[(r[c] if c < len(r) else "") for c in keep] for r in gr]
            gf = [(rf, [(cf[c] if c < len(cf) else False) for c in keep]) for rf, cf in gf]
            gh = [(gh[c] if c < len(gh) else "") for c in keep]
            rep["hcount_ok"] = len(gh) == len(th)
            issues = [f"col{c+1}: want {alts[0]!r} got {(gh[c] if c < len(gh) else '<none>')!r}" for c, alts in enumerate(th) if not header_match(alts, gh[c] if c < len(gh) else "")]
            if len(gh) > len(th): issues.append(f"extra header cols: {gh[len(th):]}")
            rep["header_ok"] = not issues; rep["header_issues"] = issues
        sm = difflib.SequenceMatcher(a=[key(r) for r in tr], b=[key(r) for r in gr], autojunk=False)
        cells = wrong = flagged = 0; missing = extra = 0; examples = []
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag == "equal" or (tag == "replace" and i2 - i1 == j2 - j1):
                for a, b in zip(range(i1, i2), range(j1, j2)):
                    rf, cf = gf[b]
                    for c, want in enumerate(tr[a]):
                        cells += 1; got = gr[b][c] if c < len(gr[b]) else ""
                        if got != want:
                            wrong += 1; fl = rf or (c < len(cf) and cf[c]); flagged += fl
                            examples.append(("F" if fl else "SILENT", tr[a][0], th[c][0], want, got))
                    if len(gr[b]) > len(tr[a]) and any(gr[b][len(tr[a]):]):
                        examples.append(("EXTRA-CELLS", tr[a][0], "", "", gr[b][len(tr[a]):]))
            else:
                missing += i2 - i1; extra += j2 - j1
                cells += sum(len(tr[a]) for a in range(i1, i2)); wrong += sum(len(tr[a]) for a in range(i1, i2))
                if i2 > i1 or j2 > j1: examples.append(("ROWS", [tr[a][0] for a in range(i1, i2)], [gr[b][:2] for b in range(j1, j2)]))
        rep.update(cells=cells, wrong=wrong, flagged=flagged, silent=wrong - flagged - sum(len(tr[a]) for a in []), missing_rows=missing, extra_rows=extra, examples=examples)
        reports.append(rep)
    extra_tables = [gt["headers"] for gi, gt in enumerate(got_tables) if gi not in used and len(gt["rows"]) >= 2]
    return reports, extra_tables



def run_all():
    from backend.engine.document_parser import inspect_pdf
    results = {}
    for name in sorted(TRUTH):
        for path in sorted(glob.glob(f"{res_dir}/{name}*.pdf")):
            stem = os.path.basename(path)[:-4]
            variant = stem.split("__")[1] if "__" in stem else "digital"
            results[f"{name}__{variant}"] = inspect_pdf(Path(path).read_bytes(), run_ocr=True)
            print(".", end="", flush=True)
    print()
    return results


tot = collections.Counter(); by_var = collections.defaultdict(collections.Counter); by_doc = collections.defaultdict(collections.Counter); problems = []
for key, result in sorted(run_all().items()):
    name, var = key.split("__")
    reports, extra_tables = score(name, result)
    for r in reports:
        for k in ("cells", "wrong", "missing_rows", "extra_rows"): tot[k] += r.get(k, 0); by_var[var][k] += r.get(k, 0); by_doc[name][k] += r.get(k, 0)
        silent = r["wrong"] - r.get("flagged", 0)
        tot["silent"] += silent; by_var[var]["silent"] += silent; by_doc[name]["silent"] += silent
        tot["blank_cols"] += r.get("blank_cols", 0) > 0; by_var[var]["blank_cols"] += r.get("blank_cols", 0) > 0
        tot["tables"] += 1; tot["header_bad"] += not r["header_ok"]; tot["hcount_bad"] += not r["hcount_ok"]; tot["not_found"] += not r["found"]
        by_var[var]["header_bad"] += not r["header_ok"]; by_var[var]["tables"] += 1; by_doc[name]["header_bad"] += not r["header_ok"]
        if not r["header_ok"] or r["wrong"] or r["missing_rows"] or r["extra_rows"]:
            problems.append((key, r))
    tot["extra_tables"] += len(extra_tables)
    if extra_tables: problems.append((key, {"extra_tables": extra_tables}))
    tot["docs"] += 1
print("TOTAL", dict(tot))
for v, c in sorted(by_var.items()): print(f"  {v:10s}", dict(c))
for d, c in sorted(by_doc.items()): print(f"  {d:34s}", dict(c))
if detail:
    for key, r in problems:
        print("\n##", key, {k: r.get(k) for k in ("header_ok", "hcount_ok", "cells", "wrong", "flagged", "missing_rows", "extra_rows", "pieces", "extra_tables") if k in r})
        for i in r.get("header_issues", [])[:8]: print("   H", i)
        for e in r.get("examples", [])[:10]: print("   ", e)
