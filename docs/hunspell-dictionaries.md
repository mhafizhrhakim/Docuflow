# Hunspell dictionaries in DocuFlow

## Runtime design

DocuFlow uses the pure-Python `spylls` Hunspell port (`spylls==0.1.7`) to load real Hunspell `.aff` and `.dic` pairs. The `.aff` rules remain intact; dictionary entries are never flattened into a plain word list. The adapter performs exact lexical lookup (including supported affix expansion) and obtains Hunspell suggestions. DocuFlow then applies its own SymSpell candidate retrieval, character similarity, OCR confidence, document frequency, protected-value rules, and user-approval requirements.

The adapter loads these locales from this directory:

- `id/id_ID.aff` + `id/id_ID.dic` — Indonesian
- `en/en_US.aff` + `en/en_US.dic` — English (United States)
- `en/en_GB.aff` + `en/en_GB.dic` — English (United Kingdom)

`auto` checks all three locales; `id` checks Indonesian; `en` checks both English variants. An accepted spelling in either English variant is not treated as an error. Do not silently normalize American/British spelling to one preferred variant.

## One-time setup

After activating the project's `.venv`, run the combined setup script:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\setup-phase6-hunspell.ps1
```

It installs only the pinned `spylls==0.1.7` Python dependency into the active virtual environment, then calls `install-hunspell-dictionaries.ps1`. The dictionary installer pins the LibreOffice dictionaries repository to commit `79195b017e6d70151337856c59e7d13d311d6630`, downloads only the named `.aff`, `.dic`, license, and attribution files, and verifies each file against its upstream Git blob SHA-1 before moving it into place. An invalid or interrupted download is not installed. Existing files with the expected upstream hash are left unchanged. No PDF, user data, database, cache, or unrelated project file is touched.

The exact dependency is also declared in `backend/requirements.txt` for reproducible environment setup. The one-time setup script installs only Spylls so it does not unnecessarily alter or update the other OCR/runtime dependencies. Once the dependency and dictionary files are installed, correction lookup and suggestions run offline. The initial dictionary setup requires network access; runtime document processing does not.

## Upstream sources and notices

The data is sourced from the pinned commit of [LibreOffice/dictionaries](https://github.com/LibreOffice/dictionaries/tree/79195b017e6d70151337856c59e7d13d311d6630):

- Indonesian dictionary: `id/id_ID.aff`, `id/id_ID.dic`, `id/LICENSE-dict`, and `id/README-dict.adoc`. The upstream affix file declares `LGPL-3.0-only`; the license and attribution files are retained.
- English dictionaries: `en/en_US.*`, `en/en_GB.*`, `en/license.txt`, `en/README.txt`, locale readmes, and `en/package-description.txt`. The English source contains multiple upstream components with different notices; keep the complete upstream license and attribution files rather than replacing them with a single guessed SPDX identifier.
- Spylls is a separate runtime dependency under MPL-2.0. It is installed from PyPI and is not copied into the DocuFlow source tree.

Per-file upstream Git blob identifiers are recorded in `backend/engine/table_extraction/dictionaries/manifest.json` and verified by the setup script.

## Compatibility and safety boundaries

Spylls documents support for Hunspell lookup and suggestion, with most affix directives handled, and confirms that it can read the dictionaries in the LibreOffice repository. It also documents that some rare directives are not fully implemented and that it does not provide full morphological analysis. Therefore:

- Do not describe this as 100% byte-for-byte/native-Hunspell compatibility.
- Run the Indonesian and English integration tests after downloading dictionaries.
- If a locale fails to load, diagnostics report it as unavailable and the engine falls back to the small project-maintained vocabulary; it must not claim Hunspell is ready.
- Exact dictionary lookup only suppresses an OCR warning; it never alters source text.
- Hunspell suggestions are candidate evidence only. Contextual ranking remains in DocuFlow and every applied correction still requires explicit user approval.
- Protected numeric, mixed alphanumeric, identifier, money, date, quantity, unit, and reference values remain outside fuzzy correction.
- The correction adapter is read-only: no user words are added to upstream `.dic` files and the local approved-correction store remains separate.

Reference: [Spylls documentation](https://spylls.readthedocs.io/en/latest/), [PyPI license/release metadata](https://pypi.org/project/spylls/), and the upstream dictionary notices in each locale folder.
