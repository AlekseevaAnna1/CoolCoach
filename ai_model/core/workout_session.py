"""One exercise per session. Independent of camera, OpenCV windows and agents."""
from dataclasses import dataclass
from copy import deepcopy
import math
import time
import uuid
from .exercise_registry import create_exercise
from .statistics import collect_statistics
from exercises import Plank, SidePlank, LegRaise, LateralRaise, Superman, DumbbellCurl


@dataclass(frozen=True)
class FrameUpdate:
    angle: float | None
    reps_before: int
    workout_time: float
    result: dict
    new_errors: tuple


class WorkoutSession:
    def __init__(self, exercise_id, *, session_id=None, pushup_mode="classic",
                 posture_enabled=True, detector=None, clock=time.monotonic):
        self.exercise_id = int(exercise_id)
        self.exercise_name, self.exercise = create_exercise(exercise_id, pushup_mode=pushup_mode,
                                                            posture_enabled=posture_enabled)
        self.session_id = str(uuid.uuid4()) if session_id is None else session_id
        self.detector = detector  # Owned by the caller; one detector per stream/session.
        self.clock = clock
        self.started_at = None
        self._last_elapsed = 0.0
        self._finished = None
        self._correct_run = 0.0
        self.longest_correct_hold = 0.0

    def start(self):
        if self.started_at is not None:
            raise RuntimeError("Session already started")
        self.started_at = self.clock()

    def _elapsed(self, workout_time=None):
        if self.started_at is None:
            raise RuntimeError("Start session first")
        value = self.clock() - self.started_at if workout_time is None else float(workout_time)
        if not math.isfinite(value) or value < self._last_elapsed:
            raise ValueError("Workout timestamps must be finite and nondecreasing")
        self._last_elapsed = value
        return value

    def snapshot(self):
        duration = self._last_elapsed
        result = collect_statistics(self.exercise, self.exercise_id, self.exercise_name,
                                    self.session_id, duration, self.longest_correct_hold)
        result.update(stage=self.exercise.stage, status=self.exercise.status,
                      current_errors=list(self.exercise.current_errors))
        # Feed the live side counters to the voice agent on every frame.
        # Copy the dictionary so earlier snapshots cannot change retroactively.
        if isinstance(self.exercise, Superman):
            result["side_counts"] = dict(self.exercise.side_counts)
            result["total_reps"] = self.exercise.counter
        return result

    def process_landmarks(self, landmarks, *, aspect_ratio=1.0, world_landmarks=None, workout_time=None):
        if self._finished is not None:
            raise RuntimeError("Session already finished")
        if not math.isfinite(aspect_ratio) or aspect_ratio <= 0:
            raise ValueError("Invalid aspect ratio")
        elapsed = self._elapsed(workout_time)
        exercise = self.exercise
        before = exercise.counter
        prior_errors = {k:v["count"] for k,v in exercise.error_stats.items()}
        timed = isinstance(exercise, (Plank, SidePlank))
        if timed:
            good_before, hold_before = exercise.good_seconds, exercise.hold_seconds
        if landmarks is None or len(landmarks) == 0:
            exercise.tracking_missing(elapsed)
            angle = None
        elif isinstance(exercise, (LateralRaise, Superman, DumbbellCurl)):
            angle = exercise.process(landmarks, elapsed, aspect_ratio=aspect_ratio, world_landmarks=world_landmarks)
        else:
            angle = exercise.process(landmarks, elapsed, aspect_ratio=aspect_ratio)
        if timed:
            # Preserve the original time buckets. Extend the good streak only by an
            # interval already credited as good by the exercise. Every gap/quality
            # change ends the streak, including a side switch and recalibration.
            good_delta = exercise.good_seconds - good_before
            hold_delta = exercise.hold_seconds - hold_before
            if good_delta > 0 and math.isclose(good_delta, hold_delta, abs_tol=1e-9):
                self._correct_run += good_delta
                self.longest_correct_hold = max(self.longest_correct_hold, self._correct_run)
            else:
                self._correct_run = 0.0
        events = tuple(code for code,stats in exercise.error_stats.items()
                       for _ in range(stats["count"] - prior_errors.get(code,0)))
        return FrameUpdate(angle, before, elapsed, self.snapshot(), events)

    def process_pose(self, pose, *, aspect_ratio=1.0, workout_time=None):
        landmarks = pose.pose_landmarks[0] if pose.pose_landmarks else None
        world = getattr(pose, "pose_world_landmarks", None)
        return self.process_landmarks(landmarks, aspect_ratio=aspect_ratio,
                                      world_landmarks=world[0] if world else None,
                                      workout_time=workout_time)

    def process_frame(self, frame, *, workout_time=None):
        if self.detector is None:
            raise RuntimeError("Pass a PoseDetector or use process_landmarks")
        h, w = frame.shape[:2]
        return self.process_pose(self.detector.detect(frame), aspect_ratio=w/h,
                                 workout_time=workout_time)

    def finish(self, *, workout_time=None):
        if self._finished is None:
            self._elapsed(workout_time)
            if isinstance(self.exercise, LegRaise):
                self.exercise.finish_pending()
            self._finished = self.snapshot()
        return deepcopy(self._finished)
