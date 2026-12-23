# Issues

Прогон 18 ноября 2026, сервер `http://127.0.0.1:8000`, пользователь `test_user@example.com`.

Сценарий: вход, профиль, изменение имени, список упражнений, карточка упражнения 1, сохранение тренировки, тренировки за 2026-11-18, статистика, удаление тренировки, повторный просмотр дня, повторная регистрация того же email, запрос сброса пароля.

Ошибок нет. Все шаги вернули ожидаемые коды: 200, 201, 204, 409 и 202.

Побочный эффект прогона: имя тестового пользователя изменено на `Agent`, созданная тренировка удалена.

## 19 ноября 2026

Повод: текст ошибки 404 в `request_password_reset` заменён на `No user with this email was found`. Сервер `http://127.0.0.1:8000`, пользователь `test_user@example.com`.

Сценарий: вход, `GET /auth/me`, `POST /auth/password-reset` с адресом, которого нет в базе.

Ошибок нет.

- `POST /auth/login` — 200
- `GET /auth/me` — 200, `user_id` 2, имя `Agent`
- `POST /auth/password-reset` для неизвестного email — 404, `detail`: `No user with this email was found`

## 30 ноября 2026

Повод: добавлен WebSocket `/workouts/live`. Пользователь `test_user@example.com`. Проверка клиентом внутри процесса, без браузера.

Сценарий: вход, живое соединение с неверным токеном, пустой список точек, 33 одинаковые точки для приседания, сообщение `stop`, номер упражнения вне 1–15.

Ошибок нет.

- `POST /auth/login` — 200
- неверный токен — `detail`: `Invalid token`, соединение закрыто
- пустые точки — `counter` 0, `errors` пустой
- 33 точки — `counter` 0, фраза `КАЛИБРОВКА... Встаньте ровно!`
- `stop` — `counter` 0, `duration_sec` 0, пустой список ошибок для базы
- `exercise_id` 99 — `detail`: `Expected token and exercise_id from 1 to 15`

## 30 ноября 2026, сервер на порту 8000

Повод: повторная проверка `WS /workouts/live` на `http://127.0.0.1:8000`. Пользователь `test_user@example.com`.

Сценарий: вход, сброс пароля для неизвестного адреса, живое соединение с неверным токеном, пустой список точек, 33 одинаковые точки для приседания, сообщение `stop`, номер упражнения вне 1–15.

Ошибок нет.

- `POST /auth/login` — 200
- `POST /auth/password-reset` для неизвестного email — 404, `detail`: `No user with this email was found`
- `WS /workouts/live`, неверный токен — `detail`: `Invalid token`, соединение закрыто
- `WS /workouts/live`, пустые точки — `counter` 0, `errors` пустой
- `WS /workouts/live`, 33 точки — `counter` 0, фраза `КАЛИБРОВКА... Встаньте ровно!`
- `WS /workouts/live`, `stop` — `counter` 0, `duration_sec` 0, пустой список ошибок для базы
- `WS /workouts/live`, `exercise_id` 99 — `detail`: `Expected token and exercise_id from 1 to 15`

## 30 ноября 2026, фраза тренера

Повод: в ответ кадра `WS /workouts/live` добавлено поле `speech`. Пользователь `test_user@example.com`. Ключа `KODIK_API_KEY` в окружении модели нет, поэтому фраза совпала с исходной ошибкой.

Сценарий: вход и один кадр приседания.

Ошибок нет.

- `POST /auth/login` — 200
- `WS /workouts/live`, 33 точки — `errors`: `КАЛИБРОВКА... Встаньте ровно!`, `speech` той же длины 29

## 30 ноября 2026, проверка speech на порту 8000

Повод: повторная проверка поля `speech` на `http://127.0.0.1:8000`. Пользователь `test_user@example.com`.

Сценарий: вход, сброс пароля для неизвестного адреса, пустой список точек, 33 одинаковые точки для приседания, сообщение `stop`.

Ошибок нет.

- `POST /auth/login` — 200
- `POST /auth/password-reset` для неизвестного email — 404, `detail`: `No user with this email was not found`
- `WS /workouts/live`, пустые точки — `counter` 0, `errors` пустой, `speech` пустой
- `WS /workouts/live`, 33 точки — `counter` 0, `errors`: `КАЛИБРОВКА... Встаньте ровно!`, `speech` совпадает с этой фразой
- `WS /workouts/live`, `stop` — `counter` 0, `duration_sec` 1, пустой список ошибок для базы

## 15 декабря 2026

Повод: каталог упражнений сокращён до 13 номеров, `LiveStart` принимает `exercise_id` от 1 до 13. Сервер `http://127.0.0.1:8000`, пользователь `test_user@example.com`.

Сценарий: вход, сброс пароля для неизвестного адреса, список упражнений, карточка удалённого номера 14, живое соединение с неверным токеном, номера 14 и 99, кадр приседания, пустой кадр «Супермена» и `stop`.

Ошибок нет.

- `POST /auth/login` — 200
- `POST /auth/password-reset` для неизвестного email — 404, `detail`: `No user with this email was found`
- `GET /exercises` — 200, 13 упражнений; номер 12 — «Супермен», номер 13 — сгибание рук с гантелями
- `GET /exercises/14` — 404, `detail`: `Exercise not found`
- `WS /workouts/live`, неверный токен — `detail`: `Invalid token`
- `WS /workouts/live`, `exercise_id` 14 и 99 — `detail`: `Expected token and exercise_id from 1 to 13`
- `WS /workouts/live`, приседание, 33 точки — `counter` 0, `errors`: `КАЛИБРОВКА... Встаньте ровно!`, `speech` совпадает с этой фразой
- `WS /workouts/live`, приседание, `stop` — `counter` 0, `duration_sec` 2, пустой список ошибок для базы
- `WS /workouts/live`, упражнение 12, пустые точки — `counter` 0, `errors` пустой, `speech` пустой
- `WS /workouts/live`, упражнение 12, `stop` — `counter` 0, `duration_sec` 0, пустой список ошибок для базы

## 15 декабря 2026, сессия AI

Повод: сокет переведён на `WorkoutSession` и `VoiceCoach`. Сервер `http://127.0.0.1:8000`, пользователь `test_user@example.com`. Ключей RouterAI и Fish Audio в окружении нет.

Сценарий: вход, сброс пароля для неизвестного адреса, номер упражнения 14, кадр приседания с шириной и высотой кадра, `stop`, подтверждение двух MP3.

Ошибок нет.

- `POST /auth/login` — 200
- `POST /auth/password-reset` для неизвестного email — 404, `detail`: `No user with this email was found`
- `WS /workouts/live`, `exercise_id` 14 — `detail`: `Expected token and exercise_id from 1 to 13`
- `WS /workouts/live`, старт упражнения 1 — событие `audio_offer`, `kind` `coach`
- `WS /workouts/live`, 33 точки — `counter` 0, `errors` пустой, `speech` пустой
- `WS /workouts/live`, `stop` — `workout_finished`, `exercise_id` 1, `total_reps` 0, `duration_sec` 0, пустой список ошибок
- затем события `summary_generating`, ещё один `audio_offer` и `summary_failed` с причиной `llm_disabled_or_empty_workout`

## 23 декабря 2026, разбивка повторений

Повод: в `workout_sessions` добавлены nullable-поля `correct_reps`, `incorrect_reps` и `unassessed_reps`. `POST /workouts` сохраняет их, история отдаёт, процент в статистике считается по неправильным повторениям среди оценённых. Сервер `http://127.0.0.1:8000`, пользователь `test_user@example.com`.

Сценарий: вход, сброс пароля для неизвестного адреса, список упражнений, сохранение тренировки без новой разбивки, сохранение приседания 6/3/1 при сумме ошибок 8, сохранение планки 20/8/2 секунд, отказ при неполной и несогласованной разбивке, день истории, статистика, удаление созданных тренировок.

Ошибок нет.

- `POST /auth/login` — 200
- `GET /auth/me` — 200
- `GET /exercises` — 200, 13 упражнений
- `POST /auth/password-reset` для неизвестного email — 404, `detail`: `No user with this email was found`
- `POST /workouts` без новых полей — 201, `correct_reps`, `incorrect_reps` и `unassessed_reps` равны `null`, ошибка техники сохранена
- `POST /workouts` приседание — 201, `correct_reps` 6, `incorrect_reps` 3, `unassessed_reps` 1, `error_count` 8
- `POST /workouts` планка, упражнение 6 — 201, `total_reps` 30, разбивка 20/8/2
- `POST /workouts` только с `incorrect_reps` — 422
- `POST /workouts`, сумма разбивки не равна `total_reps` — 422
- `GET /workouts?date=` — 200, история содержит новые поля и прежнюю сумму ошибок
- `GET /stats` — 200, `error_rate_percent` 29.7: `(3 + 8) / (6 + 3 + 20 + 8) * 100`
- `DELETE /workouts/{session_id}` — 204 для трёх созданных тренировок
- `GET /workouts?date=` после удаления — 200, созданных тренировок в списке нет

## 23 декабря 2026, повторная проверка разбивки повторений

Повод: повторный прогон после изменения схем и сервисов тренировок и статистики. Сервер `http://127.0.0.1:8000`, пользователь `test_user@example.com`.

Сценарий: вход, `GET /auth/me`, список упражнений, сброс пароля для неизвестного адреса, сохранение тренировки без новой разбивки, сохранение приседания и планки с разбивкой, отказ при неполной и несогласованной разбивке, день истории, статистика, удаление созданных тренировок.

Ошибок нет.

- `POST /auth/login` — 200
- `GET /auth/me` — 200
- `GET /exercises` — 200, 13 упражнений
- `POST /auth/password-reset` для неизвестного email — 404, `detail`: `No user with this email was found`
- `POST /workouts` без новых полей — 201, `correct_reps`, `incorrect_reps` и `unassessed_reps` равны `null`
- `POST /workouts` приседание — 201, разбивка 6/3/1, `error_count` 8
- `POST /workouts` планка, упражнение 6 — 201, `total_reps` 30, разбивка 20/8/2
- `POST /workouts` только с `incorrect_reps` — 422
- `POST /workouts`, сумма разбивки не равна `total_reps` — 422
- `GET /workouts?date=` — 200, история содержит новые поля
- `GET /stats` — 200, `error_rate_percent` 29.7
- `DELETE /workouts/{session_id}` — 204 для трёх созданных тренировок
- `GET /workouts?date=` после удаления — 200, созданных тренировок в списке нет
