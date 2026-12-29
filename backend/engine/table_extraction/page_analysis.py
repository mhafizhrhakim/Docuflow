"""Page-level text analysis and OCR visual-line reconstruction.

This module groups positioned PDF/OCR words into visual baselines and geometric
runs. It is deliberately independent from table-role selection and row
reconstruction. The compatibility facade injects the active text classifiers,
so existing monkeypatches and caller-specific behavior remain effective.
"""
from __future__ import annotations

import re
from statistics import median
from typing import Any, Callable

def word_runs_on_visual_baselines(
    page: Any, *, is_item_identifier_fn: Callable[[str], bool],
    is_numeric_token_fn: Callable[[str], bool], logger: Any,
) -> list[dict[str, Any]]:
    """Group words into visual baselines, then split each baseline by large gaps."""
    try:
        raw_words = page.get_text("words", sort=True)
    except Exception:
        logger.exception("Unable to read word positions from PDF page")
        return []

    words = [
        {
            "x0": float(word[0]), "y0": float(word[1]),
            "x1": float(word[2]), "y1": float(word[3]),
            "text": str(word[4]).strip(),
        }
        for word in raw_words if len(word) >= 5 and str(word[4]).strip()
    ]
    words.sort(key=lambda item: ((item["y0"] + item["y1"]) / 2, item["x0"]))

    baselines: list[dict[str, Any]] = []
    is_ocr = bool(getattr(page, "ocr_word_count", 0))
    baseline_tolerance = 4.0 if is_ocr else 2.5

    def shares_ocr_baseline(word: dict[str, Any], baseline: dict[str, Any], center_y: float) -> bool:
        """OCR boxes of words with descenders (g, p, y) or a slightly tilted
        crop sit a few points lower than their neighbours on the same printed
        line. Accept such a word when its box has a comparable height, mostly
        overlaps the baseline's vertical extent and its centre stays within
        half of the *smaller* text height. A box spanning two printed lines
        (common on tightly spaced scans) is never used to widen the tolerance,
        so the next item's row cannot be pulled into the previous one."""
        line_y0 = float(median(item["y0"] for item in baseline["words"]))
        line_y1 = float(median(item["y1"] for item in baseline["words"]))
        word_height = max(1.0, word["y1"] - word["y0"])
        line_height = max(1.0, line_y1 - line_y0)
        smaller, larger = sorted((word_height, line_height))
        if larger > 1.6 * smaller:
            return False
        overlap = min(word["y1"], line_y1) - max(word["y0"], line_y0)
        return (
            overlap >= 0.6 * smaller
            and abs(center_y - baseline["y"]) <= 0.45 * smaller
        )

    for word in words:
        center_y = (word["y0"] + word["y1"]) / 2
        if baselines and (
            abs(center_y - baselines[-1]["y"]) <= baseline_tolerance
            or (is_ocr and shares_ocr_baseline(word, baselines[-1], center_y))
        ):
            baseline = baselines[-1]
            baseline["words"].append(word)
            centers = [(item["y0"] + item["y1"]) / 2 for item in baseline["words"]]
            baseline["y"] = float(median(centers))
        else:
            baselines.append({"y": center_y, "words": [word]})

    # On scanned pages, OCR often places a left-side item number on a nearby
    # baseline from the same physical row (the description and numeric cells
    # can be 6–9 pt higher because of skew or cell vertical alignment). Keep
    # that identifier with the row whose text and right-side values share its
    # horizontal span. Do not widen the global baseline tolerance: that would
    # merge genuine wrapped description lines on dense tables.
    if getattr(page, "ocr_word_count", 0) and len(baselines) > 1:
        page_width = float(page.rect.width)
        for baseline_index, baseline in enumerate(baselines):
            identifiers = [
                word for word in baseline["words"]
                if float(word["x0"]) <= page_width * 0.16
                and is_item_identifier_fn(str(word["text"]))
            ]
            if not identifiers:
                continue
            # v2.24: on a dense table (rows about one line apart) the
            # neighbouring row is within reach too. An identifier whose own
            # baseline already carries the row's values is that row's
            # identifier; moving it would stack two item numbers on one line
            # ("5101 5102") and merge both rows.
            own_right_numeric = [
                word for word in baseline["words"]
                if float(word["x0"]) > page_width * 0.28
                and is_numeric_token_fn(str(word["text"]))
            ]
            if len(own_right_numeric) >= 2:
                continue
            neighboring = []
            for target_index in (baseline_index - 1, baseline_index + 1):
                if not 0 <= target_index < len(baselines):
                    continue
                target = baselines[target_index]
                vertical_gap = abs(float(target["y"]) - float(baseline["y"]))
                target_words = target["words"]
                right_words = [word for word in target_words if float(word["x0"]) > page_width * 0.28]
                right_numeric_words = [word for word in right_words if is_numeric_token_fn(str(word["text"]))]
                x_span = (
                    max((float(word["x1"]) for word in target_words), default=0.0)
                    - min((float(word["x0"]) for word in target_words), default=0.0)
                )
                # The target row must not already have something printed in
                # the same place. v2.42: that is not only another identifier:
                # "240MM" right under "PAPER TOWEL WIDTH" is the next line of
                # that description, not the number of its row.
                target_place_taken = any(
                    min(float(word["x1"]), float(other["x1"]))
                    - max(float(word["x0"]), float(other["x0"])) > 0
                    for word in identifiers for other in target_words
                )
                if (
                    4.5 <= vertical_gap <= 10.0
                    and not target_place_taken
                    and len(right_words) >= 2
                    and len(right_numeric_words) >= 2
                    and x_span >= page_width * 0.48
                ):
                    neighboring.append((vertical_gap, target_index))
            if neighboring:
                _gap, target_index = min(neighboring)
                target = baselines[target_index]
                for word in identifiers:
                    baseline["words"].remove(word)
                    target["words"].append(word)
                if not baseline["words"]:
                    baseline["remove"] = True
                centers = [
                    (word["y0"] + word["y1"]) / 2 for word in target["words"]
                ]
                target["y"] = float(median(centers))
        baselines = [baseline for baseline in baselines if not baseline.get("remove")]

    output: list[dict[str, Any]] = []
    for baseline in baselines:
        ordered = sorted(baseline["words"], key=lambda item: item["x0"])
        heights = [max(1.0, item["y1"] - item["y0"]) for item in ordered]
        gap_limit = max(5.5, float(median(heights)) * 0.9)
        runs: list[list[dict[str, Any]]] = []
        for word in ordered:
            if not runs or word["x0"] - runs[-1][-1]["x1"] > gap_limit:
                runs.append([word])
            else:
                runs[-1].append(word)
        run_payloads = []

        def make_run_payload(run_words: list[dict[str, Any]]) -> dict[str, Any]:
            return {
                "text": " ".join(word["text"] for word in run_words).strip(),
                "x0": min(word["x0"] for word in run_words),
                "y0": min(word["y0"] for word in run_words),
                "x1": max(word["x1"] for word in run_words),
                "y1": max(word["y1"] for word in run_words),
                "words": run_words,
            }

        for run in runs:
            # OCR can join a compact row identifier and its description when
            # the gap is slightly smaller than the detected word spacing. Keep
            # those as separate geometric runs so the identifier can anchor a
            # row and the description can occupy its own observed lane.
            if (
                getattr(page, "ocr_word_count", 0)
                and len(run) >= 2
                and float(run[0]["x0"]) <= float(page.rect.width) * 0.42
                and is_item_identifier_fn(run[0]["text"])
                and any(re.search(r"[A-Za-zÀ-ž]", word["text"]) for word in run[1:])
            ):
                run_payloads.append(make_run_payload(run[:1]))
                run_payloads.append(make_run_payload(run[1:]))
            else:
                run_payloads.append(make_run_payload(run))
        output.append({
            "y": baseline["y"],
            "x0": min(item["x0"] for item in ordered),
            "x1": max(item["x1"] for item in ordered),
            "words": ordered,
            "runs": run_payloads,
        })
    return output


def without_browser_print_footer_lines(
    lines: list[dict[str, Any]], page_height: float, *, clean_cell_fn: Callable[[Any], str],
) -> list[dict[str, Any]]:
    """Remove a browser-generated about:blank footer from OCR table geometry."""
    retained: list[dict[str, Any]] = []
    for line in lines:
        if float(line.get("y", 0.0)) < page_height * 0.82:
            retained.append(line)
            continue
        footer_tokens = {
            re.sub(r"[^a-z]", "", clean_cell_fn(run.get("text", "")).casefold())
            for run in line.get("runs", [])
        }
        if "aboutblank" in footer_tokens:
            continue
        retained.append(line)
    return retained
