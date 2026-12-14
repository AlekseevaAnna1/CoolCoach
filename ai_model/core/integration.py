"""Pure data adapter. No HTTP requests or database writes."""
from datetime import datetime
from .result_export import prepare_backend_result

# Mapping to the backend catalog in the supplied live_workout.py.
# Verify against actual seed migration before deployment.
BACKEND_TO_LOCAL = {**{i: i for i in range(1, 12)}, 13: 12, 14: 13}
LOCAL_TO_BACKEND = {v: k for k, v in BACKEND_TO_LOCAL.items()}


def local_exercise_id(backend_id: int) -> int:
    try:
        return BACKEND_TO_LOCAL[backend_id]
    except KeyError:
        raise ValueError(f'Unsupported backend exercise: {backend_id}') from None


def export_result(result: dict, *, started_at: datetime) -> dict:
    """Return two separate copies: exact POST schema and rich UI statistics.

    started_at is actual wall-clock start (after countdown), not monotonic time.
    Invoke on session.finish(), not on a live snapshot.
    """
    if started_at.tzinfo is None or started_at.utcoffset() is None:
        raise ValueError('started_at must include timezone')
    r = prepare_backend_result(result)
    local_id = int(r['exercise_id'])
    backend_id = LOCAL_TO_BACKEND[local_id]
    timed = r['result_type'] == 'duration'
    keys = ('hold_seconds', 'good_seconds', 'bad_seconds', 'unassessed_seconds') if timed else (
        'total_reps', 'correct_reps', 'incorrect_reps', 'unassessed_reps')
    total, good, bad, unknown = (r[k] for k in keys)
    if any(type(v) is not int or v < 0 for v in (total, good, bad, unknown)):
        raise ValueError('Expected nonnegative integer counts')
    if total != good + bad + unknown:
        raise ValueError('Final quality totals do not match total_reps; inspect result')
    errors = [{k: e[k] for k in ('error_type', 'error_count', 'first_occurred_sec')}
              for e in r['session_errors']]
    for e in errors:
        if not 1 <= len(e['error_type']) <= 45:
            raise ValueError('Invalid error_type length')
        if any(type(e[k]) is not int or e[k] < 0 for k in ('error_count','first_occurred_sec')):
            raise ValueError('Invalid error count/time')
    post = dict(exercise_id=backend_id, started_at=started_at.isoformat(),
                duration_sec=r['duration_sec'], total_reps=total, errors=errors)
    # Rich result for UI: retain original details, but use explicit local ID
    # and backend ID. Never send it instead of the strict POST payload.
    ui = {**r, 'ai_session_id': r['session_id'], 'local_exercise_id': local_id,
          'exercise_id': backend_id, 'unit': 'seconds' if timed else 'repetitions',
          'total_reps': total, 'correct_reps': good, 'incorrect_reps': bad,
          'unassessed_reps': unknown, 'started_at': post['started_at']}
    del ui['session_id']
    return {'workout': post, 'statistics': ui}
