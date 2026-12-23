"""Sheet "Pengecekan" for the 🧮 Hitung checks (v2.41).

The checks are not copied as dead numbers. The values the check used are
written in the sheet, and the result columns are real Excel formulas over
those cells (=C5*D5, =SUMPRODUCT(E5:E8,F5:F8), =IF(ABS(...)<=1,"✓","✗")),
so a reviewer can trace and recompute every check in Excel. A value can be
taken out of a sum by setting its "Ikut" cell to 0.

The browser sends, per check, the tokens of both sides and the values each
label had (see ``exportChecks`` in hitung-panel.js). Text comparisons keep the
verdict DocuFlow gave (✓ same, ≈ similar, ✗ different), because "similar"
has no Excel formula; date comparisons get a formula.

Values read from documents are always stored as text, never as formulas.
"""
from __future__ import annotations

import math
import re
from datetime import date
from typing import Any

from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from backend.engine.layout_xlsx import BORDER, HEADER_FILL, HEADER_FONT

SHEET_NAME = "Pengecekan"
TITLE_FONT = Font(bold=True, size=11, color="17365D")
NOTE_FONT = Font(italic=True, size=9, color="6B7A94")
FORMULA_FONT = Font(color="0B5394")
OK_FONT = Font(bold=True, color="2F7D4F")
BAD_FONT = Font(bold=True, color="B3261E")
BAD_FILL = PatternFill("solid", fgColor="FDE9E7")
MUTED_FONT = Font(color="8795AD")
STATUS_TEXT = {"ok": "✓ cocok", "bad": "✗ beda", "similar": "≈ mirip", "error": "! tidak bisa dicek", "calc": "= hasil hitung", "skip": "dilewati"}
_LETTER = re.compile(r"^[A-Z]$")
_NUMBER = re.compile(r"^\d*\.?\d+$")
_ISO = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_MAX_CHECKS = 300
_MAX_ROWS = 5000


def _text(value: Any, limit: int = 500) -> str:
    return str(value if value is not None else "").replace("\r", "").strip()[:limit]


def _number(value: Any) -> float | int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return int(value) if float(value).is_integer() and abs(value) < 1e15 else value


def _date(value: Any) -> date | None:
    match = _ISO.match(_text(value, 10))
    if not match:
        return None
    try:
        return date(int(match[1]), int(match[2]), int(match[3]))
    except ValueError:
        return None


def _decimals(value: Any) -> int:
    number = _number(value)
    if number is None or isinstance(number, int):
        return 0
    text = f"{number:.6f}".rstrip("0")
    return min(4, len(text.split(".")[1])) if "." in text else 0


def _format(decimals: int) -> str:
    return "#,##0" + ("." + "0" * decimals if decimals else "")


def _put_text(cell, value: str) -> None:
    cell.value = value
    if isinstance(value, str):
        cell.data_type = "s"  # a document value is never a live formula


def _put_value(cell, value: Any, number_format: str) -> None:
    """A value a label had: {t, n?, d?, empty?}."""
    value = value if isinstance(value, dict) else {}
    number = _number(value.get("n"))
    when = _date(value.get("d")) if number is None else None
    if value.get("empty"):
        cell.value = None
    elif number is not None:
        cell.value = number
        cell.number_format = number_format
        cell.alignment = Alignment(horizontal="right")
    elif when is not None:
        cell.value = when
        cell.number_format = "d mmm yyyy"
    else:
        _put_text(cell, _text(value.get("t")))
    cell.border = BORDER


def _header(ws, row: int, labels: list[str], start: int = 1) -> None:
    for offset, label in enumerate(labels):
        cell = ws.cell(row=row, column=start + offset, value=label)
        cell.font, cell.fill, cell.border = HEADER_FONT, HEADER_FILL, BORDER
        cell.alignment = Alignment(wrap_text=True, vertical="center")


def _tokens(value: Any) -> list[str]:
    tokens = [str(token) for token in value or [] if isinstance(token, (str, int, float))]
    return [token for token in tokens if _LETTER.match(token) or _NUMBER.match(token) or token in {"+", "-", "*", "/", "(", ")", "%", "Σ"}]


def _closing(tokens: list[str], open_index: int) -> int:
    depth = 0
    for index in range(open_index, len(tokens)):
        if tokens[index] == "(":
            depth += 1
        elif tokens[index] == ")":
            depth -= 1
            if depth == 0:
                return index
    return len(tokens) - 1


def _formula(tokens: list[str], ref, sums: list[str], start: int = 0) -> tuple[str, int]:
    """Excel text for ``tokens``. ``ref(letter)`` gives a cell reference and
    ``sums[k]`` the formula of the k-th Σ. Returns (text, Σ count used)."""
    parts: list[str] = []
    index = 0
    used = 0
    while index < len(tokens):
        token = tokens[index]
        if token == "Σ" and index + 1 < len(tokens) and tokens[index + 1] == "(":
            end = _closing(tokens, index + 1)
            inner = tokens[index + 2:end]
            parts.append(sums[start + used] if start + used < len(sums) else "0")
            used += 1 + inner.count("Σ")
            index = end + 1
            continue
        if _LETTER.match(token):
            parts.append(ref(token))
        else:
            parts.append(token)
        index += 1
    return "".join(parts), used


def _labels_line(check: dict[str, Any]) -> str:
    names = [f"{_text(entry.get('letter'), 2)} = {_text(entry.get('name'), 120)}"
             for entry in check.get("labels") or [] if isinstance(entry, dict)]
    return " · ".join(names)


def _check_cell(ws, row: int, column: int, computed: str, document: str, tolerance: float) -> None:
    cell = ws.cell(row=row, column=column, value=f'=IF(ABS({document}-{computed})<={tolerance:g},"✓","✗")')
    cell.alignment = Alignment(horizontal="center")
    cell.font = FORMULA_FONT
    cell.border = BORDER


def _write_sums(ws, row: int, check: dict[str, Any], number_format: str) -> tuple[int, list[str]]:
    """Σ lists: one row per value, with an Ikut column (1 = counted)."""
    formulas: list[str] = []
    for index, entry in enumerate(check.get("sums") or []):
        if not isinstance(entry, dict):
            formulas.append("0")
            continue
        tokens = _tokens(entry.get("tokens"))
        letters = [letter for letter in entry.get("labels") or [] if isinstance(letter, str) and _LETTER.match(letter)]
        items = [item for item in entry.get("items") or [] if isinstance(item, dict)][:_MAX_ROWS]
        bare = len(tokens) == 1 and tokens[0] in letters
        ws.cell(row=row, column=1, value=f"Σ({_display(tokens)}): angka yang dijumlah").font = NOTE_FONT
        row += 1
        heads = ["Nilai"] + [f"{letter}" for letter in letters] + ([] if bare else ["Hasil"]) + ["Ikut (1/0)"]
        _header(ws, row, heads)
        row += 1
        first = row
        value_column = 2 if bare else 2 + len(letters)
        for item in items:
            _put_text(ws.cell(row=row, column=1), _text(item.get("label"), 200))
            ws.cell(row=row, column=1).border = BORDER
            values = item.get("values") if isinstance(item.get("values"), dict) else {}
            for offset, letter in enumerate(letters):
                _put_value(ws.cell(row=row, column=2 + offset), values.get(letter), number_format)
            if not bare:
                columns = {letter: get_column_letter(2 + offset) for offset, letter in enumerate(letters)}
                text, _ = _formula(tokens, lambda letter, r=row: f"{columns.get(letter, 'A')}{r}", [])
                cell = ws.cell(row=row, column=value_column, value=f"={text}" if "Σ" not in tokens else None)
                cell.number_format = number_format
                cell.font = FORMULA_FONT
                cell.border = BORDER
            ikut = ws.cell(row=row, column=value_column + 1, value=0 if item.get("excluded") else 1)
            ikut.alignment = Alignment(horizontal="center")
            ikut.border = BORDER
            if item.get("excluded"):
                for column in range(1, value_column + 1):
                    ws.cell(row=row, column=column).font = MUTED_FONT
            row += 1
        last = row - 1
        if items:
            values = f"{get_column_letter(value_column)}{first}:{get_column_letter(value_column)}{last}"
            ikut = f"{get_column_letter(value_column + 1)}{first}:{get_column_letter(value_column + 1)}{last}"
            formulas.append(f"SUMPRODUCT({values},{ikut})")
            total = ws.cell(row=row, column=1, value="Jumlah")
            total.font = Font(bold=True)
            sum_cell = ws.cell(row=row, column=value_column, value=f"={formulas[-1]}")
            sum_cell.number_format = number_format
            sum_cell.font = Font(bold=True, color="0B5394")
            row += 1
        else:
            formulas.append("0")
        row += 1
    return row, formulas


def _display(tokens: list[str]) -> str:
    shown = {"*": "×", "/": "÷", "-": "−"}
    out = ""
    for index, token in enumerate(tokens):
        text = shown.get(token, token)
        previous = tokens[index - 1] if index else ""
        tight = index == 0 or token in {")", "%"} or previous in {"(", "Σ"} or (token == "(" and previous == "Σ")
        out += text if tight else f" {text}"
    return out


def _scalar_cells(ws, row: int, check: dict[str, Any], number_format: str) -> tuple[int, dict[str, str]]:
    refs: dict[str, str] = {}
    scalars = check.get("scalars") if isinstance(check.get("scalars"), dict) else {}
    if not scalars:
        return row, refs
    _header(ws, row, ["Label", "Asal", "Nilai"])
    row += 1
    names = {entry.get("letter"): entry.get("name") for entry in check.get("labels") or [] if isinstance(entry, dict)}
    for letter, value in scalars.items():
        if not (isinstance(letter, str) and _LETTER.match(letter)):
            continue
        _put_text(ws.cell(row=row, column=1), letter)
        ws.cell(row=row, column=1).border = BORDER
        _put_text(ws.cell(row=row, column=2), _text(names.get(letter), 200))
        ws.cell(row=row, column=2).border = BORDER
        _put_value(ws.cell(row=row, column=3), value, number_format)
        refs[letter] = f"$C${row}"
        row += 1
    return row + 1, refs


def _check_decimals(check: dict[str, Any]) -> int:
    found = 0
    for row in check.get("rows") or []:
        for value in (row.get("values") or {}).values() if isinstance(row, dict) else []:
            if isinstance(value, dict):
                found = max(found, _decimals(value.get("n")))
    for value in (check.get("scalars") or {}).values():
        if isinstance(value, dict):
            found = max(found, _decimals(value.get("n")))
    for entry in check.get("sums") or []:
        for item in entry.get("items") or [] if isinstance(entry, dict) else []:
            for value in (item.get("values") or {}).values() if isinstance(item, dict) else []:
                if isinstance(value, dict):
                    found = max(found, _decimals(value.get("n")))
    return min(found, 4)


def _write_rows(ws, row: int, check: dict[str, Any], number_format: str, scalar_refs: dict[str, str], sums: list[str]) -> int:
    left, right = _tokens(check.get("left")), _tokens(check.get("right"))
    rows = [entry for entry in check.get("rows") or [] if isinstance(entry, dict)][:_MAX_ROWS]
    letters = []
    for entry in rows[:1]:
        letters = [letter for letter in (entry.get("values") or {}) if isinstance(letter, str) and _LETTER.match(letter)]
    textual = check.get("compare") in {"text", "date", "mixed"}
    heads = ["Baris"] + [f"{letter} · {_label_name(check, letter)}" for letter in letters]
    if textual:
        heads += ["Cek"]
    else:
        heads += [f"Hitungan ({_display(left)})"] + ([f"Dokumen ({_display(right)})", "Cek", "Selisih"] if right else [])
    _header(ws, row, heads)
    row += 1
    for entry in rows:
        _put_text(ws.cell(row=row, column=1), _text(entry.get("label"), 200))
        ws.cell(row=row, column=1).border = BORDER
        values = entry.get("values") if isinstance(entry.get("values"), dict) else {}
        columns = {}
        for offset, letter in enumerate(letters):
            _put_value(ws.cell(row=row, column=2 + offset), values.get(letter), number_format)
            columns[letter] = f"{get_column_letter(2 + offset)}{row}"
        status = _text(entry.get("status"), 10)
        next_column = 2 + len(letters)
        if textual:
            cell = ws.cell(row=row, column=next_column)
            both_dates = len(letters) == 2 and all(_date((values.get(letter) or {}).get("d")) for letter in letters)
            if status in {"ok", "bad"} and both_dates and not entry.get("excluded"):
                cell.value = f'=IF({columns[letters[0]]}={columns[letters[1]]},"✓","✗")'
                cell.font = FORMULA_FONT
            else:
                _put_text(cell, "tidak ikut" if entry.get("excluded") else STATUS_TEXT.get(status, status))
                cell.font = OK_FONT if status == "ok" else BAD_FONT if status == "bad" else MUTED_FONT
            cell.alignment = Alignment(horizontal="center")
            cell.border = BORDER
        else:
            ref = lambda letter, c=columns: c.get(letter) or scalar_refs.get(letter) or "0"  # noqa: E731
            computed, used = _formula(left, ref, sums)
            computed_cell = ws.cell(row=row, column=next_column)
            usable = status not in {"skip", "error"} and not entry.get("excluded")
            if usable:
                computed_cell.value = f"={computed}"
                computed_cell.font = FORMULA_FONT
                computed_cell.number_format = number_format
            computed_cell.border = BORDER
            if right:
                document, _ = _formula(right, ref, sums, start=used)
                document_cell = ws.cell(row=row, column=next_column + 1)
                if usable:
                    document_cell.value = f"={document}"
                    document_cell.number_format = number_format
                document_cell.border = BORDER
                h = f"{get_column_letter(next_column)}{row}"
                d = f"{get_column_letter(next_column + 1)}{row}"
                if usable:
                    tolerance = _number(entry.get("tolerance")) or 1
                    _check_cell(ws, row, next_column + 2, h, d, tolerance)
                    diff = ws.cell(row=row, column=next_column + 3, value=f"={d}-{h}")
                    diff.number_format = number_format
                    diff.font = FORMULA_FONT
                    diff.border = BORDER
                else:
                    note = "tidak ikut" if entry.get("excluded") else (_text(entry.get("note"), 120) or STATUS_TEXT.get(status, status))
                    _put_text(ws.cell(row=row, column=next_column + 2), note)
                    ws.cell(row=row, column=next_column + 2).font = MUTED_FONT
                if status == "bad":
                    for column in range(1, next_column + 4):
                        ws.cell(row=row, column=column).fill = BAD_FILL
        row += 1
    return row + 1


def _label_name(check: dict[str, Any], letter: str) -> str:
    for entry in check.get("labels") or []:
        if isinstance(entry, dict) and entry.get("letter") == letter:
            name = _text(entry.get("name"), 80)
            return re.sub(r"^Kolom ", "", name).split(" · ")[0] or letter
    return letter


def _write_total(ws, row: int, check: dict[str, Any], number_format: str, scalar_refs: dict[str, str], sums: list[str]) -> int:
    left, right = _tokens(check.get("left")), _tokens(check.get("right"))
    result = check.get("result") if isinstance(check.get("result"), dict) else {}
    status = _text(result.get("status") or check.get("status"), 10)
    textual = check.get("compare") in {"text", "date", "mixed"}
    if textual:
        _header(ws, row, ["Rumus", _display(left), _display(right), "Cek"])
        row += 1
        _put_text(ws.cell(row=row, column=1), _text(check.get("title"), 200))
        scalars = check.get("scalars") or {}
        for offset, tokens in enumerate((left, right)):
            letter = tokens[0] if tokens else ""
            _put_value(ws.cell(row=row, column=2 + offset), scalars.get(letter), number_format)
        cell = ws.cell(row=row, column=4)
        _put_text(cell, STATUS_TEXT.get(status, status))
        cell.font = OK_FONT if status == "ok" else BAD_FONT if status == "bad" else MUTED_FONT
        return row + 2
    heads = ["Rumus", "Hitungan"] + (["Dokumen", "Cek", "Selisih"] if right else [])
    _header(ws, row, heads)
    row += 1
    _put_text(ws.cell(row=row, column=1), _text(check.get("title"), 200))
    ws.cell(row=row, column=1).border = BORDER
    ref = lambda letter: scalar_refs.get(letter, "0")  # noqa: E731
    computed, used = _formula(left, ref, sums)
    if status == "error":
        _put_text(ws.cell(row=row, column=2), _text(result.get("note") or check.get("summary"), 200) or "tidak bisa dihitung")
        ws.cell(row=row, column=2).font = MUTED_FONT
        return row + 2
    computed_cell = ws.cell(row=row, column=2, value=f"={computed}")
    computed_cell.number_format = number_format
    computed_cell.font = FORMULA_FONT
    computed_cell.border = BORDER
    if right:
        document, _ = _formula(right, ref, sums, start=used)
        document_cell = ws.cell(row=row, column=3, value=f"={document}")
        document_cell.number_format = number_format
        document_cell.border = BORDER
        tolerance = _number(check.get("tolerance")) or 1
        _check_cell(ws, row, 4, f"B{row}", f"C{row}", tolerance)
        diff = ws.cell(row=row, column=5, value=f"=C{row}-B{row}")
        diff.number_format = number_format
        diff.font = FORMULA_FONT
        diff.border = BORDER
        if status == "bad":
            for column in range(1, 6):
                ws.cell(row=row, column=column).fill = BAD_FILL
    return row + 2


def write_pengecekan(ws, checks: list[dict[str, Any]], *, source_name: str = "") -> None:
    """Fill ``ws`` with the checks. Call after neutralize_formulas: these formulas are meant."""
    checks = clean_checks(checks)
    ws["A1"] = "Pengecekan (🧮 Hitung)"
    ws["A1"].font = Font(bold=True, size=13, color="17365D")
    info = f"{len(checks)} cek" + (f" · {source_name}" if source_name else "")
    _put_text(ws["A2"], f"{info}. Kolom Hitungan, Dokumen, Cek, dan Selisih berisi rumus Excel; ubah Ikut menjadi 0 untuk mengeluarkan angka dari jumlah.")
    ws["A2"].font = NOTE_FONT
    _put_text(ws["A3"], "Selisih sampai 1 pada digit terakhir yang tercetak dianggap pembulatan.")
    ws["A3"].font = NOTE_FONT
    row = 5
    for index, check in enumerate(checks, start=1):
        number_format = _format(_check_decimals(check))
        status = _text(check.get("status"), 10)
        title = ws.cell(row=row, column=1)
        _put_text(title, f"Cek {index}: {_text(check.get('title'), 200)}")
        title.font = TITLE_FONT
        verdict = ws.cell(row=row, column=3)
        _put_text(verdict, f"{STATUS_TEXT.get(status, status)} · {_text(check.get('summary'), 200)}")
        verdict.font = OK_FONT if status == "ok" else BAD_FONT if status == "bad" else MUTED_FONT
        row += 1
        labels = _labels_line(check)
        if labels:
            _put_text(ws.cell(row=row, column=1), labels)
            ws.cell(row=row, column=1).font = NOTE_FONT
            row += 1
        row += 1
        start = row
        try:
            row, scalar_refs = _scalar_cells(ws, row, check, number_format)
            row, sums = _write_sums(ws, row, check, number_format)
            if check.get("mode") == "rows":
                row = _write_rows(ws, row, check, number_format, scalar_refs, sums)
            else:
                row = _write_total(ws, row, check, number_format, scalar_refs, sums)
        except (TypeError, ValueError, AttributeError, KeyError, IndexError):
            # A malformed check is reported in the sheet; the export still works.
            for clear in ws.iter_rows(min_row=start, max_row=max(row, start)):
                for cell in clear:
                    cell.value = None
            row = start
            _put_text(ws.cell(row=row, column=1), "Cek ini tidak bisa ditulis ke Excel. Lihat hasilnya di DocuFlow.")
            ws.cell(row=row, column=1).font = MUTED_FONT
            row += 2
        row += 1
    widths = {1: 34, 2: 22, 3: 22, 4: 22, 5: 22, 6: 22, 7: 16, 8: 16, 9: 14, 10: 14}
    for column, width in widths.items():
        ws.column_dimensions[get_column_letter(column)].width = width
    ws.sheet_view.showGridLines = False
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True


def _sanitize(check: dict[str, Any]) -> dict[str, Any]:
    clean = dict(check)
    for key in ("labels", "rows", "sums", "left", "right"):
        if not isinstance(clean.get(key), list):
            clean[key] = []
    for key in ("scalars", "result"):
        if not isinstance(clean.get(key), dict):
            clean[key] = {}
    return clean


def clean_checks(value: Any) -> list[dict[str, Any]]:
    """What the routes accept: a list of dicts, bounded, with the expected container types."""
    if not isinstance(value, list):
        return []
    return [_sanitize(check) for check in value if isinstance(check, dict)][:_MAX_CHECKS]
