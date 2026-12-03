export const errorLabels = {
  back_rounded: 'Округление спины',
  arms_bent: 'Согнутые руки',
  back_knee_not_bent: 'Недостаточное сгибание заднего колена',
  body_not_straight: 'Нарушение прямого положения тела',
  bridge_not_high_enough: 'Недостаточный подъём таза',
  bridge_stuck_mid: 'Неполный подъём таза',
  bridge_hips_too_high: 'Слишком высокий подъём таза',
  bridge_knee_position: 'Неправильное положение коленей',
  calfraise_not_high_enough: 'Недостаточный подъём на носки',
  crunch_not_high_enough: 'Недостаточный подъём корпуса',
  crunch_stuck_mid: 'Неполное скручивание',
  curl_not_high_enough: 'Недостаточное сгибание рук',
  curl_stuck_mid: 'Неполное сгибание рук',
  elbows_flared: 'Локти разведены в стороны',
  head_back: 'Запрокидывание головы',
  head_down: 'Опущенная голова',
  hips_too_high: 'Слишком высокое положение таза',
  knee_over_toe: 'Колено выходит за носок',
  lateralraise_not_high_enough: 'Недостаточный подъём рук',
  lateralraise_stuck_mid: 'Неполный подъём рук',
  legraise_not_high_enough: 'Недостаточный подъём ног',
  legraise_stuck_mid: 'Неполный подъём ног',
  lunge_not_deep_enough: 'Недостаточная глубина выпада',
  plank_hips_sagging: 'Провисание таза в планке',
  plank_hips_too_high: 'Слишком высокий таз в планке',
  pushup_not_deep_enough: 'Недостаточная глубина отжимания',
  pushup_stuck_high: 'Неполное отжимание',
  revlunge_not_deep_enough: 'Недостаточная глубина обратного выпада',
  revlunge_stuck_high: 'Неполный обратный выпад',
  sideplank_hips_sagging: 'Провисание таза в боковой планке',
  squat_not_deep_enough: 'Недостаточная глубина приседания',
  squat_stuck_high: 'Неполное приседание',
  superman_not_high_enough: 'Недостаточный подъём рук и ног',
  superman_stuck_mid: 'Неполный подъём рук и ног',
  torso_not_straight: 'Неправильное положение корпуса',
  wrong_side_twist: 'Неправильное направление скручивания',
};

export function getErrorLabel(errorType) {
  if (!errorType) return 'Нет данных';

  return errorLabels[errorType] || 'Ошибка техники';
}
