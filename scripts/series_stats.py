"""Aggregate consecutive OSWorld JSON reports, including misses and slow steps."""
from collections import Counter
from math import ceil
from pathlib import Path
from statistics import median
import json
import sys


def stats(values):
    xs = sorted(values)
    if not xs:
        return None
    return dict(n=len(xs), median_ms=round(median(xs), 2), p95_ms=xs[ceil(len(xs)*.95)-1], max_ms=max(xs))


def aggregate(reports):
    tasks = [t for report in reports for t in report['tasks']]
    steps = [(t['task_id'], s) for t in tasks for s in t['timings'] if s['inputs']]
    elapsed = sum(t['wall_s'] for t in tasks)
    dispatched = sum(s['inputs'] for _, s in steps)
    result = dict(
        passed=sum(t['passed'] for t in tasks),
        total=len(tasks),
        failures=[t['task_id'] for t in tasks if not t['passed']],
        active_s=round(elapsed, 4),
        operations=dispatched,
        active_apm=round(dispatched*60/elapsed, 1),
        routing=dict(Counter("direct" if s.get("direct") else "model" for _, s in steps)),
        blocked=sum("=False, blocked=True" in t['detail'] for t in tasks),
    )
    for tier, label, threshold in [('Tier 1 UIA', 'uia', 120), ('Tier 2 Vision', 'vision', 175), ('Tier 0 OS', 'os', None)]:
        subset = [(task,s) for task,s in steps if s["tier"] == tier]
        result[label] = stats(s['reaction_ms'] for _,s in subset)
        if result[label]:
            result[label]['model'] = stats(s['reaction_ms'] for _,s in subset if not s.get('direct'))
            if threshold:
                result[label]['over_budget'] = [[task,s['step'],s['reaction_ms']] for task,s in subset if s['reaction_ms'] >= threshold]
    return result


if __name__ == '__main__':
    files = [Path(f) for f in sys.argv[1:]]
    runs = {p.stem:json.loads(p.read_text(encoding='utf-8-sig')) for p in files}
    if len(runs) != len(files) or not runs:
        raise ValueError('Specify unique report paths')
    summary = {name:aggregate([r]) for name,r in runs.items()}
    summary['pooled'] = aggregate(runs.values())
    print(json.dumps(summary, indent=2))
