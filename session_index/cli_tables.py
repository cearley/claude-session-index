"""The `sessions` table printers for `cost`, `friction` and `report memory` (moved out of `cli.py` in A5 group 1),
and the cost cell `analyzer.py`'s analytics breakdowns share."""

from collections.abc import Collection

try:
    from . import records
    from .records import MemoryUse
    from .resume import env_label
except ImportError:
    import records
    from records import MemoryUse
    from resume import env_label


def format_cost(cost: float | None, unpriced_models: Collection[str] | None) -> str:
    text = "n/a" if cost is None else f"${cost:,.2f}" if cost >= 1 else f"${cost:.4f}"
    return text + ("*" if unpriced_models else "")


def print_cost_table(rows: list[records.CostLine], group: records.CostGrouping, show_cost: bool) -> None:
    """Render `sessions cost` rows (N4). The est_cost column only appears
    when a price table is configured -- omitted, not shown as zero."""
    header = f"  {group:40s} {'input':>12} {'output':>12} {'cache_write':>12} {'cache_read':>13} "
    header += f"{'hit%':>6} {'sessions':>8}"
    print(header + (f" {'est_cost':>10}" if show_cost else ""))
    for r in rows:
        label = r.row.label or "(none)"
        if group == records.CostGrouping.ENV:
            label = env_label(label)
        rate = r.cache_hit_rate
        line = (
            f"  {label[:40]:40s} {r.row.input_tokens:>12,} {r.row.output_tokens:>12,} "
            f"{r.row.cache_creation_input_tokens:>12,} {r.row.cache_read_input_tokens:>13,} "
            f"{'-' if rate is None else f'{rate * 100:.1f}%':>6} {r.row.session_count:>8}"
        )
        print(line + (f" {format_cost(r.estimated_cost, r.unpriced_models):>10}" if show_cost else ""))
    if show_cost and any(r.unpriced_models for r in rows):
        print("\n  * excludes models not in price_table")


def print_friction_table(rows: list[records.FrictionRow], group: records.FrictionGrouping) -> None:
    """Render `sessions friction` rows (N8): each signal column is the
    number of sessions with at least one occurrence, out of `sessions`."""
    print(f"  {group:40s} {'sessions':>8} {'interrupt':>9} {'tool_error':>10} {'ask_user':>8} {'correction':>10}")
    for r in rows:
        label = r.label or "(none)"
        print(
            f"  {label[:40]:40s} {r.session_count:>8} {r.interrupted:>9} {r.tool_errored:>10} "
            f"{r.asked_user:>8} {r.corrected:>10}"
        )
    print("\n  Signal columns count sessions with at least one occurrence.")


def print_memory_report(rows: list[MemoryUse], within: int, limit: int) -> None:
    """Render `sessions report memory` (N9): window totals, then the
    sessions that used basic-memory, most calls first."""
    used = [r for r in rows if r.memory_calls]
    memory = sum(r.memory_calls for r in rows)
    tools = sum(r.tool_calls for r in rows)
    early = sum(r.memory_first_k for r in rows)
    print(f"\n  {len(used)} of {len(rows)} sessions used basic-memory")
    print(f"  {memory} of {tools} tool calls ({memory / tools * 100:.1f}%) were basic-memory calls;")
    print(f"  {early} within the first {within} tool calls of their session\n")
    first_col = f"first {within}"
    print(f"  {'session':8s}  {'date':10s} {'memory':>6} {'tools':>6} {'share':>6} {first_col:>8}  title")
    for r in used[:limit]:
        title = r.title_display or r.title or "(unnamed)"
        date = r.start_time[:10] if r.start_time else ""
        share = r.memory_calls / r.tool_calls * 100
        print(
            f"  {r.session_id[:8]:8s}  {date:10s} {r.memory_calls:>6} {r.tool_calls:>6} "
            f"{share:>5.1f}% {r.memory_first_k:>8}  {title[:60]}"
        )
    print("\n  Token cost per call isn't shown: tool-result sizes aren't indexed.")
