import sys
from exercises import (
    Squat, PushUp, Lunge, GluteBridge, Crunch, Plank, SidePlank, ReverseLunge, CalfRaise, LateralRaise, LegRaise, Superman, DumbbellCurl
)
from archive.mountain_climber import MountainClimber
from archive.bicycle_crunch import BicycleCrunch
from core.exercise_registry import EXERCISES


def choose_exercise():
    print("=== CoolCoach ML Module ===")
    for num, name, _ in EXERCISES:
        print(f"{num}. {name}")

    choice = input("Введите номер: ").strip()

    selected = next((item for item in EXERCISES if item[0] == choice), None)
    if selected is None:
        print("Неверный выбор.")
        return None

    _, ex_name, ExerciseClass = selected
    if ExerciseClass is PushUp:
        print("\nВариант отжиманий:")
        print("1. Классические")
        print("2. С колен")
        while True:
            mode_choice = input("Выберите вариант (1 или 2): ").strip()
            if mode_choice in ("1", "2"):
                break
            print("Введите 1 или 2.")
        exercise = PushUp(mode="classic" if mode_choice == "1" else "knees")
        print(f"Режим: {exercise.mode}")
    else:
        exercise = ExerciseClass()
    if isinstance(exercise, ReverseLunge):
        expected = "revlunge-posture-v3"
        actual = getattr(exercise, "POSTURE_VERSION", "unknown")
        print(f"[ReverseLunge] main={expected} exercises={actual}", flush=True)
        print(f"[ReverseLunge] exercises.py: {sys.modules[ReverseLunge.__module__].__file__}", flush=True)
        if actual != expected:
            raise SystemExit("ReverseLunge: replace both main.py and exercises.py with matching versions")
    if isinstance(exercise, CalfRaise):
        expected = "calfraise-v18"
        actual = getattr(exercise, "VERSION", "unknown")
        print(f"[CalfRaise] main={expected} exercises={actual}", flush=True)
        if actual != expected:
            raise SystemExit("CalfRaise: replace both main.py and exercises.py with matching versions")
    if isinstance(exercise, LateralRaise):
        expected = "lateralraise-shrug-v8"
        actual = getattr(exercise, "VERSION", "unknown")
        print(f"[LateralRaise] main={expected} exercises={actual}", flush=True)
        if actual != expected:
            raise SystemExit("LateralRaise: replace both main.py and exercises.py with matching versions")
    if isinstance(exercise, LegRaise):
        expected = "legraise-final-v7"
        actual = getattr(exercise, "VERSION", "unknown")
        print(f"[LegRaise] main={expected} exercises={actual}", flush=True)
        if actual != expected:
            raise SystemExit("LegRaise: replace both main.py and exercises.py with matching versions")
    if isinstance(exercise, MountainClimber):
        expected = "mountainclimber-technique-v7"
        actual = getattr(exercise, "VERSION", "unknown")
        print(f"[MountainClimber] main={expected} exercises={actual}", flush=True)
        if actual != expected:
            raise SystemExit("MountainClimber: replace both main.py and exercises.py with matching versions")
    if isinstance(exercise, Superman):
        expected = "superman-birddog-v5"
        actual = getattr(exercise, "VERSION", "unknown")
        print(f"[Superman] main={expected} exercises={actual}", flush=True)
        if actual != expected:
            raise SystemExit("Superman: replace both main.py and exercises.py with matching versions")
    if isinstance(exercise, DumbbellCurl):
        expected = "dumbbellcurl-technique-v7"
        actual = getattr(exercise, "VERSION", "unknown")
        print(f"[DumbbellCurl] main={expected} exercises={actual}", flush=True)
        if actual != expected:
            raise SystemExit("DumbbellCurl: replace both main.py and exercises.py with matching versions")
    if isinstance(exercise, BicycleCrunch):
        expected = "bicyclecrunch-technique-v1"
        actual = getattr(exercise, "VERSION", "unknown")
        print(f"[BicycleCrunch] main={expected} exercises={actual}", flush=True)
        if actual != expected:
            raise SystemExit("BicycleCrunch: replace both main.py and exercises.py with matching versions")
    if isinstance(exercise, Squat):
        exercise.posture_enabled = "--no-posture" not in sys.argv
    return choice, ex_name, exercise
