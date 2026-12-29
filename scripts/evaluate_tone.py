#!/usr/bin/env python3
"""Evaluate locally labelled JSON lines from stdin. Never write texts or labels."""
from collections import Counter
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from orbit_stream import classify

LABELS = ('bullish', 'bearish', 'neutral', 'unknown')


def evaluate(lines):
    matrix = {key: Counter() for key in LABELS}
    count = 0
    for line in lines:
        if len(line) > 32768:
            raise ValueError()
        row = json.loads(line)
        if (set(row) != {'label', 'text'} or row['label'] not in LABELS
                or not isinstance(row['text'], str) or not 1 <= len(row['text']) <= 3000):
            raise ValueError()
        match = classify(row['text'])
        prediction = match[1] if isinstance(match, tuple) else 'unknown'
        matrix[row['label']][prediction] += 1
        count += 1
    if not count:
        raise ValueError()
    scores = {}
    for key in LABELS[:-1]:
        predicted = sum(row[key] for row in matrix.values())
        actual = sum(matrix[key].values())
        scores[key] = dict(predicted=predicted, labelled=actual,
                           precision=matrix[key][key]/predicted if predicted else None,
                           recall=matrix[key][key]/actual if actual else None)
    return dict(sample=count, coverage=sum(row['predicted'] for row in scores.values())/count,
                classes=scores, confusion=matrix, public=False)


if __name__ == '__main__':
    try:
        print(json.dumps(evaluate(iter(lambda: sys.stdin.buffer.readline(32769), b'')), allow_nan=False))
    except (ValueError, KeyError, TypeError, RecursionError):
        raise SystemExit('Expected labelled JSON lines. No report generated.') from None
