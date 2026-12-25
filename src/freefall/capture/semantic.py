"""Semantic UIA row & card grouping — pairs interactive controls with nearby row/card metadata.

Solves one of the highest-leverage small-model bottlenecks: flat ELEMENTS vs VISIBLE_TEXT
separation forces 4B–8B models to mentally match prices, dates, usage status, or creator names
across distant lines. Inline row/card context attaches crisp non-redundant sibling text right
onto each button/link/checkbox (e.g. `#4 [btn] "Add SwiftSSD 2TB" {2TB · $129 · Arrives Thursday}`).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from freefall.capture.uia import UIElement


def annotate_semantic_context(
    interactive: list[UIElement],
    texts: list[UIElement],
    max_context_chars: int = 72,
) -> dict[int, str]:
    """Return {element.id: compact_context} for controls sharing a visual row or card with metadata text."""
    if not interactive or not texts:
        return {}

    # Identify row-oriented controls (buttons, links, checkboxes, radios, items)
    row_roles = {"btn", "link", "check", "radio", "item"}
    # Pre-group interactive controls by horizontal band so we don't attach text belonging to a different button's column
    result: dict[int, str] = {}

    for el in interactive:
        if el.is_chrome or el.role not in row_roles or not el.name:
            continue
        el_name_low = el.name.casefold()

        # Check whether other interactive controls share this exact horizontal row (e.g., side-by-side tabs/toolbar)
        row_peers = [
            p for p in interactive
            if p.id != el.id and not p.is_chrome and p.role in row_roles and abs(p.cy - el.cy) <= 18
        ]
        # Skip horizontal tab/toolbar strips (3+ buttons on one row have no per-row table metadata)
        if len(row_peers) >= 3:
            continue

        # Collect text nodes on the same visual row AND in the same panel (avoid cross-sidebar bleed)
        same_row_texts: list[UIElement] = []
        for t in texts:
            if not t.name:
                continue
            if abs(t.cy - el.cy) <= 18:
                # Measure horizontal edge-to-edge gap; >340px means a separate panel/column
                h_gap = max(0, max(t.rect[0] - el.rect[2], el.rect[0] - t.rect[2]))
                if h_gap > 340:
                    continue
                # If there are 2 interactive peers on the row (e.g. "Deny" & "Approve"), only bind text closer to this peer
                if row_peers:
                    my_dx = abs(t.cx - el.cx)
                    if any(abs(t.cx - p.cx) + 40 < my_dx for p in row_peers):
                        continue
                same_row_texts.append(t)

        if not same_row_texts:
            continue

        same_row_texts.sort(key=lambda t: t.cx)
        snippets: list[str] = []
        seen_low: set[str] = set()
        for t in same_row_texts:
            tl = t.name.strip()
            tl_low = tl.casefold()
            if not tl or tl_low in seen_low:
                continue
            # Avoid echoing the exact text already inside the button label
            if tl_low in el_name_low or (len(el_name_low) >= 6 and el_name_low in tl_low and len(tl_low) <= len(el_name_low) + 4):
                continue
            seen_low.add(tl_low)
            snippets.append(tl)

        if not snippets:
            continue

        joined = " · ".join(snippets)
        if len(joined) > max_context_chars:
            joined = joined[: max_context_chars - 1].rstrip() + "…"
        result[el.id] = joined

    return result
