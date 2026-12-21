// POST /auth/register → 201 UserRead. Токен регистрация не возвращает.
// POST /auth/login → 200 Token { access_token, token_type: 'bearer' }.
// GET /auth/me → UserRead. Нужен заголовок Authorization: Bearer.
//
// Сброс пароля:
// 1. POST /auth/password-reset — тело { email }, ответ 202.
// 2. POST /auth/password-reset/confirm — тело { token, new_password }, ответ 204.
// Авторизация на этих двух запросах не нужна. Новый пароль передаётся только
// на втором шаге.

import { request } from './client';

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const EMAIL_TAKEN = 'Такой email уже зарегистрирован';
const BAD_LOGIN = 'Неверный email или пароль';

let session = null;

export function getSessionUser() {
  return session ? session.user : null;
}

export function getAccessToken() {
  return session && session.token ? session.token.access_token : null;
}

export function validateName(name) {
  const value = name.trim();
  if (!value) {
    return { name: null, error: null };
  }
  if (value.length > 45) {
    return { name: null, error: 'Имя длиннее 45 символов' };
  }
  return { name: value, error: null };
}

export function validateEmail(email) {
  const value = email.trim();
  if (!value) {
    return 'Укажите email';
  }
  if (value.length > 100) {
    return 'Email длиннее 100 символов';
  }
  if (!EMAIL_PATTERN.test(value)) {
    return 'Некорректный email';
  }
  return null;
}

export function validatePassword(password) {
  if (!password) {
    return 'Укажите пароль';
  }
  if (password.length < 8) {
    return 'Пароль короче 8 символов';
  }
  if (password.length > 72) {
    return 'Пароль длиннее 72 символов';
  }
  return null;
}

function authErrorMessage(error, fallback) {
  if (!error || error.status === 0) {
    return 'Сервер недоступен';
  }
  if (error.status === 409) {
    return EMAIL_TAKEN;
  }
  if (error.status === 401) {
    return BAD_LOGIN;
  }
  return fallback;
}

export async function registerUser({ email, password, name }) {
  const nameCheck = validateName(name ?? '');
  const emailError = validateEmail(email ?? '');
  const passwordError = validatePassword(password ?? '');
  const error = nameCheck.error || emailError || passwordError;
  if (error) {
    return { ok: false, error };
  }

  try {
    const user = await request('/auth/register', {
      method: 'POST',
      body: {
        email: email.trim(),
        password,
        name: nameCheck.name,
      },
    });
    return { ok: true, user };
  } catch (requestError) {
    return {
      ok: false,
      error: authErrorMessage(requestError, 'Не удалось создать аккаунт'),
    };
  }
}

function validateResetToken(token) {
  const value = token.trim();
  if (!value) {
    return 'Укажите токен из письма';
  }
  if (value.length > 255) {
    return 'Токен длиннее 255 символов';
  }
  return null;
}

function resetRequestError(error) {
  if (!error || error.status === 0) {
    return 'Сервер недоступен';
  }
  if (error.status === 404) {
    return 'Пользователь с таким email не найден';
  }
  if (error.status === 503) {
    return 'Отправка писем на сервере не настроена';
  }
  if (error.status === 502) {
    return 'Не удалось отправить письмо';
  }
  return error.message || 'Не удалось запросить сброс пароля';
}

function resetConfirmError(error) {
  if (!error || error.status === 0) {
    return 'Сервер недоступен';
  }
  if (error.status === 400) {
    return 'Неверный или просроченный токен';
  }
  return error.message || 'Не удалось сменить пароль';
}

export async function requestPasswordReset(email) {
  const emailError = validateEmail(email ?? '');
  if (emailError) {
    return { ok: false, error: emailError };
  }

  try {
    await request('/auth/password-reset', {
      method: 'POST',
      body: { email: email.trim() },
    });
    return { ok: true };
  } catch (requestError) {
    return { ok: false, error: resetRequestError(requestError) };
  }
}

export async function confirmPasswordReset({ token, password, repeat }) {
  const tokenError = validateResetToken(token ?? '');
  const passwordError = validatePassword(password ?? '');
  if (tokenError || passwordError) {
    return { ok: false, error: tokenError || passwordError };
  }
  if (password !== repeat) {
    return { ok: false, error: 'Пароли не совпадают' };
  }

  try {
    await request('/auth/password-reset/confirm', {
      method: 'POST',
      body: {
        token: token.trim(),
        new_password: password,
      },
    });
    return { ok: true };
  } catch (requestError) {
    return { ok: false, error: resetConfirmError(requestError) };
  }
}

export async function loginUser({ email, password }) {
  const emailError = validateEmail(email ?? '');
  const passwordError = validatePassword(password ?? '');
  const error = emailError || passwordError;
  if (error) {
    return { ok: false, error };
  }

  try {
    const token = await request('/auth/login', {
      method: 'POST',
      body: {
        email: email.trim(),
        password,
      },
    });
    const user = await request('/auth/me', { token: token.access_token });
    session = { token, user };
    return { ok: true, token, user };
  } catch (requestError) {
    session = null;
    return {
      ok: false,
      error: authErrorMessage(requestError, 'Не удалось войти'),
    };
  }
}
