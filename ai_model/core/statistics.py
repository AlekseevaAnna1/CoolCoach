"""Internal result format; no API calls or database writes."""
from exercises import Plank, SidePlank


def error_records(exercise, session_id):
    return [dict(session_id=session_id, error_type=code, error_count=int(stats["count"]),
                 first_occurred_sec=float(stats["first_sec"]))
            for code, stats in exercise.error_stats.items()]


def collect_statistics(exercise, exercise_id, exercise_name, session_id, duration_sec,
                       longest_correct_hold=0.0):
    result = dict(session_id=session_id, exercise_id=exercise_id, exercise_name=exercise_name,
                  duration_sec=float(duration_sec), errors=int(exercise.errors),
                  session_errors=error_records(exercise, session_id))
    if isinstance(exercise, (Plank, SidePlank)):
        result.update(result_type="duration", hold_seconds=float(exercise.hold_seconds),
                      good_seconds=float(exercise.good_seconds), bad_seconds=float(exercise.bad_seconds),
                      unassessed_seconds=float(exercise.unassessed_seconds),
                      longest_hold=float(exercise.longest_hold),
                      longest_correct_hold=float(longest_correct_hold))
        if isinstance(exercise, SidePlank):
            result["side_seconds"] = {k: float(v) for k,v in exercise.side_seconds.items()}
    else:
        result.update(result_type="repetitions", total_reps=int(exercise.counter),
                      correct_reps=int(exercise.correct_reps), incorrect_reps=int(exercise.incorrect_reps),
                      unassessed_reps=int(exercise.unassessed_reps))
        for key in ("correct_counter", "discarded", "finalized_counter", "same_side_repeats"):
            if hasattr(exercise, key):
                result[key] = int(getattr(exercise, key))
        if hasattr(exercise, "side_counts"):
            result["side_counts"] = {k:int(v) for k,v in exercise.side_counts.items()}
        if hasattr(exercise, "mode"):
            result["mode"] = exercise.mode
    return result
