class BaseExercise:
    def __init__(self):
        self.counter = 0
        self.stage = "up"
        self.errors = 0
        self.current_errors = []
        
        # НОВОЕ: Словарь для статистики ошибок для БД
        # Формат: { "error_type": {"count": 1, "first_sec": 12.5} }
        self.error_stats = {}
        self._reset_rep_quality()
        
    def reset(self):
        self.counter = 0
        self.stage = "up"
        self.errors = 0
        self.current_errors = []
        self.error_stats = {}
        self._reset_rep_quality()

    def _reset_rep_quality(self):
        # Используется только упражнениями, подключенными к оценке повторений.
        self.correct_reps = 0
        self.incorrect_reps = 0
        self.unassessed_reps = 0
        self.last_rep_quality = None

    @staticmethod
    def _measurement_sufficient(stats, min_filtered, min_coverage=0.60):
        frames = stats.get("frames", 0)
        filtered = stats.get("filtered", 0)
        return (frames > 0 and filtered >= min_filtered
                and filtered / frames >= min_coverage)

    def _record_rep_quality(self, errors_before, checks_complete):
        """Один вызов на завершенное повторение, после регистрации всех ошибок."""
        if self.errors > errors_before:
            self.incorrect_reps += 1
            self.last_rep_quality = "incorrect"
        elif checks_complete:
            self.correct_reps += 1
            self.last_rep_quality = "correct"
        else:
            self.unassessed_reps += 1
            self.last_rep_quality = "unassessed"

    # НОВЫЙ МЕТОД: Централизованная запись ошибки
    def log_error(self, error_type, workout_time):
        self.errors += 1
        if error_type not in self.error_stats:
            self.error_stats[error_type] = {
                "count": 1,
                "first_sec": round(workout_time, 1)
            }
        else:
            self.error_stats[error_type]["count"] += 1
