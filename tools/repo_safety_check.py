"""Check what git is about to commit before every commit / push.

    python tools/repo_safety_check.py          # what the next commit would add
    python tools/repo_safety_check.py --all    # every file already in the repo

Lists the files that are staged (or, with nothing staged, every file `git add -A`
would add) and stops with exit code 1 when one of them looks like confidential
document data:

  * PDFs and images outside the known synthetic/asset folders,
  * OCR recordings and other zips,
  * answer keys (ground_truth.json), .env files, keys,
  * files larger than 5 MB,
  * text that looks like a bank account / IBAN / card number,
  * (v2.20) any term listed in the local file `.docuflow-sensitive-terms.txt`:
    real document numbers, vendor and company names, one per line. That file
    is git-ignored, so the list itself never reaches the repository.

It only reads; it never stages, unstages or deletes anything.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ALLOWED_BINARY_PREFIXES = (
    "tools/multitable_benchmark/pdf/",     # synthetic benchmark, generated
    "frontend/public/assets/",             # logo / UI assets
)
BLOCKED_NAMES = re.compile(
    r"(^|/)(ground_truth\.json|\.env|credentials.*\.json|service-account.*\.json)$"
    r"|\.(pem|key|p12|pfx)$",
    re.IGNORECASE,
)
DOCUMENT_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp", ".zip", ".xlsx", ".docx"}
TEXT_EXTENSIONS = {".py", ".js", ".mjs", ".json", ".md", ".txt", ".yml", ".yaml", ".toml", ".ini", ".cfg", ".html", ".css", ".ps1", ".sh"}
SECRET_PATTERNS = [
    (re.compile(r"\bACCOUNT\s*(NO|NUMBER)\.?\s*[:#]?\s*(?!0{3}-)[0-9][0-9A-Z-]{6,}", re.IGNORECASE), "nomor rekening"),
    (re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){3,7}\b"), "IBAN"),
    (re.compile(r"\b(?:\d[ -]?){15,16}\b"), "nomor kartu?"),
]
MAX_BYTES = 5 * 1024 * 1024
SENSITIVE_TERMS_FILE = ROOT / ".docuflow-sensitive-terms.txt"


def sensitive_terms() -> list[str]:
    if not SENSITIVE_TERMS_FILE.is_file():
        return []
    terms = []
    for line in SENSITIVE_TERMS_FILE.read_text(encoding="utf-8", errors="ignore").splitlines():
        term = line.split("#", 1)[0].strip()
        if len(term) >= 3:
            terms.append(term)
    return terms


def git(*args: str) -> list[str]:
    output = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return [line for line in output.splitlines() if line.strip()]


def candidate_files() -> tuple[list[str], str]:
    staged = git("diff", "--cached", "--name-only", "--diff-filter=AM")
    if staged:
        return staged, "file yang sudah di-stage"
    would_add = [
        re.sub(r"^add '(.*)'$", r"\1", line)
        for line in git("add", "-A", "--dry-run")
        if line.startswith("add '")
    ]
    return would_add, "file yang akan masuk dengan `git add -A`"


def main() -> int:
    if "--all" in sys.argv[1:]:
        files, label = git("ls-files"), "file yang sudah ada di repo"
    else:
        files, label = candidate_files()
    terms = sensitive_terms()
    # Whole words only: a short term must not match inside a longer word.
    term_patterns = [
        (term, re.compile(r"(?<![A-Za-z0-9])" + re.escape(term) + r"(?![A-Za-z0-9])", re.IGNORECASE))
        for term in terms
    ]
    problems: list[str] = []
    for name in files:
        path = ROOT / name
        if not path.is_file():
            continue
        lowered = name.replace("\\", "/")
        suffix = path.suffix.casefold()
        named = next((term for term, pattern in term_patterns if pattern.search(lowered)), None)
        if named:
            problems.append(f"{name}: nama file memuat istilah rahasia {named!r}")
            continue
        if BLOCKED_NAMES.search(lowered):
            problems.append(f"{name}: file rahasia/kunci jawaban, jangan di-commit")
            continue
        if suffix in DOCUMENT_EXTENSIONS and not lowered.startswith(ALLOWED_BINARY_PREFIXES):
            problems.append(f"{name}: dokumen/gambar/zip di luar folder yang diizinkan")
            continue
        if path.stat().st_size > MAX_BYTES:
            problems.append(f"{name}: lebih dari 5 MB")
            continue
        if suffix in TEXT_EXTENSIONS and "dictionaries" not in lowered:
            text = path.read_text(encoding="utf-8", errors="ignore")
            for pattern, kind in SECRET_PATTERNS:
                match = pattern.search(text)
                if match:
                    problems.append(f"{name}: kemungkinan {kind}: {match.group(0)[:40]!r}")
                    break
            else:
                for term, pattern in term_patterns:
                    if pattern.search(text):
                        problems.append(f"{name}: memuat istilah rahasia {term!r}")
                        break

    print(f"Diperiksa {len(files)} {label}.")
    if not terms:
        print("Catatan: .docuflow-sensitive-terms.txt tidak ada; nomor dokumen dan nama vendor tidak dicek.")
    if problems:
        print("\nBERHENTI DULU, periksa file berikut:")
        for problem in problems:
            print(f"  - {problem}")
        print("\nKeluarkan dari commit: git restore --staged <file>, lalu tambahkan ke .gitignore bila perlu.")
        return 1
    print("Aman: tidak ada PDF/gambar dokumen, rekaman OCR, kunci jawaban, nomor rekening"
          + (f", atau {len(terms)} istilah rahasia." if terms else "."))
    return 0


if __name__ == "__main__":
    sys.exit(main())
