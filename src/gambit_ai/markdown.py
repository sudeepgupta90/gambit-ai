"""Markdown helpers shared by the reports."""


def table(headings: list[str], rows: list[str]) -> str:
    """Return a table. Each row is already a Markdown line."""
    return "\n".join([f"| {' | '.join(headings)} |", "|---" * len(headings) + "|", *rows])
