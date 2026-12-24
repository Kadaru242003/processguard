"""One question is read many times over (reader, checks, ledger), and each reading asks the same things of the same words. A result that
depends only on its arguments and the active scenario ids is kept, so a question full of numbers is not read again for each of them."""
from __future__ import annotations

import functools

from . import scenario_ids


def remember(fn):
    """Keep the latest results of fn(text, ...). Its arguments are hashable, and a list it returns is given out as a copy."""
    @functools.lru_cache(maxsize=2048)
    def kept(ids, *args):
        out = fn(*args)
        return (list, tuple(out)) if isinstance(out, list) else (None, out)

    @functools.wraps(fn)
    def call(*args):
        kind, out = kept(scenario_ids.current().ids, *args)
        return list(out) if kind is list else out
    return call
