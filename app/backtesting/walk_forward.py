"""Chronological rolling train/test splits without shuffling or look-ahead."""

from collections.abc import Iterator

import pandas as pd


def walk_forward_splits(frame: pd.DataFrame, *, train_bars: int, test_bars: int,
                        step_bars: int | None = None) -> Iterator[tuple[pd.DataFrame, pd.DataFrame]]:
    """Yield expanding/rolling chronological windows for out-of-sample checks."""
    step = step_bars or test_bars
    if train_bars <= 0 or test_bars <= 0 or step <= 0:
        raise ValueError("Walk-forward sizes must be positive")
    if not frame.index.is_monotonic_increasing or frame.index.has_duplicates:
        raise ValueError("Walk-forward input must be sorted with unique timestamps")
    start = 0
    while start + train_bars + test_bars <= len(frame):
        train_end = start + train_bars
        test_end = train_end + test_bars
        yield frame.iloc[start:train_end].copy(), frame.iloc[train_end:test_end].copy()
        start += step
