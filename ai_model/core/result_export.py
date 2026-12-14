"""Whole-second serialization at the API boundary, without changing measurements."""
from copy import deepcopy
import math


def whole_seconds(value):
    """Nearest nonnegative second; half seconds round up."""
    return int(math.floor(max(0.0, float(value)) + 0.5))


def _partition(values, total, tolerance=0.65):
    """Largest remainder: rounded components add up to the rounded total."""
    vals = [max(0.0, float(x)) for x in values]
    base = [math.floor(x) for x in vals]
    left = total - sum(base)
    # Only reconcile a genuine partition (allow tiny measurement rounding).
    if abs(sum(vals) - total) > tolerance or not 0 <= left <= len(vals):
        return [whole_seconds(x) for x in vals]
    for i in sorted(range(len(vals)), key=lambda i: (vals[i] - base[i], -i), reverse=True)[:left]:
        base[i] += 1
    return base


def rounded_hold(total, good, bad, unknown):
    total_int = whole_seconds(total)
    return (total_int, *_partition((good, bad, unknown), total_int))


_TIME_FIELDS = {'duration_sec', 'hold_seconds', 'good_seconds', 'bad_seconds',
                'unassessed_seconds', 'longest_hold', 'longest_correct_hold',
                'first_occurred_sec', 'elapsed_sec', 'confirmed_hold_seconds'}


def _convert(value):
    if isinstance(value, list):
        return [_convert(x) for x in value]
    if not isinstance(value, dict):
        return value
    out = {k: _convert(v) for k, v in value.items()}
    for key in _TIME_FIELDS:
        if isinstance(value.get(key), (int, float)) and not isinstance(value[key], bool):
            out[key] = whole_seconds(value[key])
    keys = ('hold_seconds', 'good_seconds', 'bad_seconds', 'unassessed_seconds')
    if all(isinstance(value.get(k), (int, float)) for k in keys):
        out.update(zip(keys, rounded_hold(*(value[k] for k in keys))))
    sides = value.get('side_seconds')
    if isinstance(sides, dict) and all(isinstance(v, (int,float)) for v in sides.values()):
        total = whole_seconds(value.get('hold_seconds', sum(sides.values())))
        out['side_seconds'] = dict(zip(sides, _partition(list(sides.values()), total)))
    if value.get('unit') == 'seconds':
        q = ('correct', 'incorrect', 'unassessed')
        if all(isinstance(value.get(k), (int,float)) for k in q):
            vals = [value[k] for k in q]
            if all(isinstance(value.get(k), (int,float)) for k in ('start','end')):
                out['start'] = whole_seconds(value['start'])
                out['end'] = whole_seconds(value['end'])
                total = out['end'] - out['start']
            else:
                total = whole_seconds(sum(vals))
            out.update(zip(q, _partition(vals, total, tolerance=1.05)))
    return out


def prepare_backend_result(result):
    """Call on a finished result or outgoing API copy, never on live counters."""
    return _convert(deepcopy(result))
