"""
quapp_utils — shared helpers for Quapp handler authors.

Import from any handler:
    from quapp_utils import counts_safe
"""
from __future__ import annotations


def counts_safe(counts: dict[str, int]) -> dict[str, int]:
    """
    Prefix every measurement-bitstring key with 's_'.

    Quapp's JSON serialiser treats all-digit-string keys as array indices,
    rendering the result as [] in the UI.  Prefixing forces string-key
    semantics so histograms and tables render correctly.

    Example
    -------
    >>> counts_safe({"00": 512, "11": 512})
    {"s_00": 512, "s_11": 512}
    """
    return {"s_" + k: v for k, v in counts.items()}
