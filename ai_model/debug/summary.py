from exercises import (
    Squat, PushUp, Lunge, GluteBridge, Crunch, Plank, SidePlank, ReverseLunge, CalfRaise, LateralRaise, LegRaise, Superman, DumbbellCurl
)
from archive.mountain_climber import MountainClimber
from archive.bicycle_crunch import BicycleCrunch
from .diagnostics import print_legraise_quality

def print_summary(exercise, ex_name, result, legraise_printed):
    print("\n--- ТРЕНИРОВКА ЗАВЕРШЕНА ---")
    print(f"Упражнение: {ex_name}")
    print(f"Общая длительность тренировки: {result['duration_sec']:.2f} с")
    if not isinstance(exercise, (Plank, SidePlank)):
        print(f"Повторений: {exercise.counter}")
    if isinstance(exercise, BicycleCrunch):
        print(f"Подтягиваний левого колена: {exercise.side_counts['left']}")
        print(f"Подтягиваний правого колена: {exercise.side_counts['right']}")
        print(f"Повторов одной ногой подряд: {exercise.same_side_repeats} (диагностика)")
        print(f"Отброшенных попыток: {exercise.discarded}")
        print(f"Незавершённое повторение: {exercise.owner is not None}")
        for key, label in (("depth", "Недостаточное подтягивание колена"), ("cross", "Недостаточное перекрёстное скручивание"), ("extension", "Недостаточное выпрямление другой ноги")):
            print(f"{label}: {exercise.error_stats.get(exercise.ERROR_CODES[key], {}).get('count', 0)}")
        print(f"Повторений без зарегистрированных ошибок: {exercise.correct_reps}")
        print(f"Повторений с ошибками: {exercise.incorrect_reps}")
        print(f"Повторений с недостаточными данными: {exercise.unassessed_reps}")
    if isinstance(exercise, DumbbellCurl):
        print(f"Повторений с достаточной высотой обеих рук: {exercise.correct_counter}")
        print(f"Отброшенных попыток: {exercise.discarded}")
        for key, label in (("depth", "Недостаточное сгибание рук"), ("elbows", "Отведение локтей от корпуса")):
            print(f"{label}: {exercise.error_stats.get(exercise.ERROR_CODES[key], {}).get('count', 0)}")
        print(f"Повторений без зарегистрированных ошибок: {exercise.correct_reps}")
        print(f"Повторений с ошибками: {exercise.incorrect_reps}")
        print(f"Повторений с недостаточными данными: {exercise.unassessed_reps}")
    if isinstance(exercise, Superman):
        print(f"Повторений с левой рукой: {exercise.side_counts['left']}")
        print(f"Повторений с правой рукой: {exercise.side_counts['right']}")
        print(f"Повторений без определённой стороны руки: {exercise.counter - sum(exercise.side_counts.values())}")
        print(f"Повторов одной стороной подряд: {exercise.same_side_repeats} (диагностика)")
        print(f"Отброшенных попыток: {exercise.discarded}")
        for key, label in (("arm_low", "Недостаточный подъём руки"), ("arm_high", "Слишком высокий подъём руки"),
                           ("leg_low", "Недостаточный подъём ноги"), ("leg_high", "Слишком высокий подъём ноги"),
                           ("cross", "Нарушение перекрёстного движения")):
            print(f"{label}: {exercise.error_stats.get(exercise.ERROR_CODES[key], {}).get('count', 0)}")
        print(f"Повторений без зарегистрированных ошибок: {exercise.correct_reps}")
        print(f"Повторений с ошибками: {exercise.incorrect_reps}")
        print(f"Повторений с недостаточными данными: {exercise.unassessed_reps}")
    if isinstance(exercise, MountainClimber):
        print(f"Подтягиваний левого колена: {exercise.side_counts['left']}")
        print(f"Подтягиваний правого колена: {exercise.side_counts['right']}")
        print(f"Повторов одной ногой подряд: {exercise.same_side_repeats} (диагностика)")
        print(f"Отброшенных попыток: {exercise.discarded}")
        for key, label in (("depth","Ошибок недостаточного подтягивания"), ("cross","Ошибок перекрёстного движения"), ("high","Ошибок высокого таза"), ("low","Ошибок провисания таза")):
            print(f"{label}: {exercise.error_stats.get(exercise.ERROR_CODES[key], {}).get('count', 0)}")
        print(f"Повторений без зарегистрированных ошибок: {exercise.correct_reps}")
        print(f"Повторений с ошибками: {exercise.incorrect_reps}")
        print(f"Повторений с недостаточными данными: {exercise.unassessed_reps}")
        print("Этап 2: глубина, перекрёстное движение, высокий таз и провисание таза. Чередование только диагностика.")
    if isinstance(exercise, LegRaise):
        if exercise.finalized_counter > legraise_printed:
            print_legraise_quality(exercise)
            legraise_printed = exercise.finalized_counter
        print(f"Повторений с достаточной высотой ног: {exercise.correct_counter}")
        print(f"Ошибок недостаточной высоты: {exercise.error_stats.get('legraise_not_high_enough', {}).get('count', 0)}")
        print(f"Ошибок сильного сгибания коленей: {exercise.error_stats.get('legraise_knees_bent', {}).get('count', 0)}")
        print(f"Ошибок подъёма таза (косвенная оценка поясницы): {exercise.error_stats.get('legraise_lower_back_lift', {}).get('count', 0)}")
        print(f"Повторений без зарегистрированных ошибок: {exercise.correct_reps}")
        print(f"Повторений с ошибками: {exercise.incorrect_reps}")
        print(f"Повторений с недостаточными данными: {exercise.unassessed_reps}")
        print("Высота, колени и подъём таза; касание пятками пола разрешено. Оценка по видимой стороне.")
    if isinstance(exercise, LateralRaise):
        print(f"Повторений с достаточной высотой рук: {exercise.correct_counter}")
        print(f"Ошибок недостаточной высоты: {exercise.error_stats.get('lateralraise_not_high_enough', {}).get('count', 0)}")
        print(f"Ошибок последовательности: {exercise.error_stats.get('lateralraise_incomplete_sequence', {}).get('count', 0)}")
        print(f"Ошибок асимметрии рук: {exercise.error_stats.get('lateralraise_asymmetry', {}).get('count', 0)}")
        print(f"Ошибок чрезмерной высоты рук: {exercise.error_stats.get('lateralraise_too_high', {}).get('count', 0)}")
        print(f"Ошибок сильного сгибания локтей: {exercise.error_stats.get('lateralraise_elbows_bent', {}).get('count', 0)}")
        print(f"Ошибок поднятия плеч: {exercise.error_stats.get('lateralraise_shoulders_raised', {}).get('count', 0)}")
        print(f"Повторений без зарегистрированных ошибок: {exercise.correct_reps}")
        print(f"Повторений с ошибками: {exercise.incorrect_reps}")
        print(f"Повторений с недостаточными данными: {exercise.unassessed_reps}")
        print("Этап 3: проверяются фазы, высота, симметрия, локти и поднятие плеч.")
    if isinstance(exercise, CalfRaise):
        print(f"Повторений с достаточной высотой подъёма: {exercise.correct_counter}")
        print(f"Ошибок недостаточной высоты подъёма: {exercise.error_stats.get('calfraise_not_high_enough', {}).get('count', 0)}")
        print(f"Ошибок сгибания коленей: {exercise.error_stats.get('calfraise_knees_bent', {}).get('count', 0)}")
        print(f"Ошибок чрезмерного наклона корпуса: {exercise.error_stats.get('calfraise_excessive_lean', {}).get('count', 0)}")
        print(f"Повторений без зарегистрированных ошибок: {exercise.correct_reps}")
        print(f"Повторений с ошибками: {exercise.incorrect_reps}")
        print(f"Повторений с недостаточными данными: {exercise.unassessed_reps}")
        if exercise.last_rep_max is not None:
            print(f"Максимальный подъём последнего повторения: {exercise.last_rep_max:.1f}%")
    if isinstance(exercise, Squat):
        print(f"Ошибок глубины: {exercise.error_stats.get('squat_not_deep_enough', {}).get('count', 0)}")
        print(f"Ошибок наклона: {exercise.error_stats.get('squat_excessive_lean', {}).get('count', 0)}")
        print(f"Ошибок положения головы: {exercise.error_stats.get('squat_upper_body_alignment', {}).get('count', 0)}")
        print(f"Повторений с достаточной глубиной: {exercise.correct_counter}")
        if exercise.last_rep_min is not None:
            print(f"Минимальный угол последнего повторения: {exercise.last_rep_min:.1f}°")
    if isinstance(exercise, PushUp):
        print(f"Вариант: {'с колен' if exercise.mode == 'knees' else 'классические'}")
        print(f"Ошибок глубины: {exercise.error_stats.get('pushup_not_deep_enough', {}).get('count', 0)}")
        print(f"Ошибок провисания таза: {exercise.error_stats.get('pushup_hips_sagging', {}).get('count', 0)}")
        print(f"Ошибок поднятия таза: {exercise.error_stats.get('pushup_hips_too_high', {}).get('count', 0)}")
        print(f"Ошибок положения головы: {exercise.error_stats.get('pushup_head_alignment', {}).get('count', 0)}")
        print(f"Повторений с достаточной глубиной: {exercise.correct_counter}")
        if exercise.last_rep_min is not None:
            print(f"Минимальный угол локтя последнего повторения: {exercise.last_rep_min:.1f}°")
    if isinstance(exercise, Lunge):
        print(f"Повторений на левую ногу: {exercise.side_counts['left']}")
        print(f"Повторений на правую ногу: {exercise.side_counts['right']}")
        print(f"Ошибок глубины: {exercise.error_stats.get('lunge_not_deep_enough', {}).get('count', 0)}")
        print(f"Повторений с достаточной глубиной: {exercise.correct_counter}")
        print(f"Ошибок наклона корпуса: {exercise.error_stats.get('lunge_excessive_lean', {}).get('count', 0)}")
        print(f"Ошибок сгибания заднего колена: {exercise.error_stats.get('lunge_back_knee_not_bent', {}).get('count', 0)}")
    if isinstance(exercise, ReverseLunge):
        print(f"Шагов назад левой ногой: {exercise.side_counts['left']}")
        print(f"Шагов назад правой ногой: {exercise.side_counts['right']}")
        print(f"Ошибок глубины: {exercise.error_stats.get('revlunge_not_deep_enough', {}).get('count', 0)}")
        print(f"Повторений с достаточной глубиной: {exercise.correct_counter}")
        print(f"Ошибок наклона корпуса: {exercise.error_stats.get('revlunge_excessive_lean', {}).get('count', 0)}")
        print(f"Ошибок сгибания заднего колена: {exercise.error_stats.get('revlunge_back_knee_not_bent', {}).get('count', 0)}")
    if isinstance(exercise, GluteBridge):
        print(f"Ошибок высоты подъема: {exercise.error_stats.get('bridge_not_high_enough', {}).get('count', 0)}")
        print(f"Повторений с достаточной высотой: {exercise.correct_counter}")
        if exercise.last_rep_max is not None:
            print(f"Максимальный угол таза последнего повторения: {exercise.last_rep_max:.1f}°")
        print(f"Ошибок чрезмерного подъема таза: {exercise.error_stats.get('bridge_hips_too_high', {}).get('count', 0)}")
        print(f"Ошибок положения колена: {exercise.error_stats.get('bridge_knee_position', {}).get('count', 0)}")
    if isinstance(exercise, Crunch):
        print(f"Ошибок высоты подъема: {exercise.error_stats.get('crunch_not_high_enough', {}).get('count', 0)}")
        print(f"Повторений с достаточной высотой: {exercise.correct_counter}")
        if exercise.last_rep_max is not None:
            print(f"Максимальный подъем корпуса последнего повторения: {exercise.last_rep_max:.1f}°")
        print(f"Ошибок положения головы: {exercise.error_stats.get('crunch_head_alignment', {}).get('count', 0)}")
        print(f"Ошибок подъема таза: {exercise.error_stats.get('crunch_hips_shift', {}).get('count', 0)}")
        print(f"Ошибок смещения стоп: {exercise.error_stats.get('crunch_leg_position', {}).get('count', 0)}")
        print(f"Ошибок положения рук: {exercise.error_stats.get('crunch_hands_position', {}).get('count', 0)}")
    if isinstance(exercise, (Squat, PushUp, Lunge, GluteBridge, Crunch, ReverseLunge)):
        print(f"Повторений без зарегистрированных ошибок: {exercise.correct_reps}")
        print(f"Повторений с ошибками: {exercise.incorrect_reps}")
        print(f"Повторений с недостаточными данными: {exercise.unassessed_reps}")
    if isinstance(exercise, Plank):
        print(f"Общее время удержания: {exercise.hold_seconds:.2f} с")
        print(f"Время без зарегистрированных нарушений: {exercise.good_seconds:.2f} с")
        print(f"Время с ошибками: {exercise.bad_seconds:.2f} с")
        print(f"Время с недостаточными данными: {exercise.unassessed_seconds:.2f} с")
        print(f"Максимальное непрерывное удержание: {exercise.longest_hold:.2f} с")
        print(f"Рекорд удержания без ошибок: {result['longest_correct_hold']:.2f} с")
        print(f"Эпизодов провисания таза: {exercise.error_stats.get('plank_hips_sagging', {}).get('count', 0)}")
        print(f"Эпизодов поднятия таза: {exercise.error_stats.get('plank_hips_too_high', {}).get('count', 0)}")
        print(f"Эпизодов опускания головы: {exercise.error_stats.get('head_down', {}).get('count', 0)}")
    if isinstance(exercise, SidePlank):
        print(f"Общее время удержания: {exercise.hold_seconds:.2f} с")
        print(f"Время на левой стороне: {exercise.side_seconds['left']:.2f} с")
        print(f"Время на правой стороне: {exercise.side_seconds['right']:.2f} с")
        print(f"Время без зарегистрированных нарушений: {exercise.good_seconds:.2f} с")
        print(f"Время с ошибками: {exercise.bad_seconds:.2f} с")
        print(f"Время с недостаточными данными: {exercise.unassessed_seconds:.2f} с")
        print(f"Максимальное непрерывное удержание: {exercise.longest_hold:.2f} с")
        print(f"Рекорд удержания без ошибок: {result['longest_correct_hold']:.2f} с")
        print(f"Эпизодов провисания таза: {exercise.error_stats.get('sideplank_hips_sagging', {}).get('count', 0)}")
        print(f"Эпизодов поднятия таза: {exercise.error_stats.get('sideplank_hips_too_high', {}).get('count', 0)}")
        print(f"Эпизодов нарушения положения головы: {exercise.error_stats.get('sideplank_head_alignment', {}).get('count', 0)}")
        print(f"Эпизодов нарушения положения локтя: {exercise.error_stats.get('sideplank_elbow_position', {}).get('count', 0)}")
    print(f"Всего зафиксировано ошибок: {exercise.errors}")

    errors_for_db = result["session_errors"]

    print("\nДанные для отправки в БД (таблица ошибок):")
    if not errors_for_db:
        print("Ошибок не зафиксировано.")
    else:
        for record in errors_for_db:
            print(record)
