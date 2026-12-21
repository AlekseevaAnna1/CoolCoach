export const REMOTE_API_URL = 'https://coolcoach-annaalekseeva.msk1.amvera.tech';
export const LOCAL_API_URL = 'http://192.168.1.231:8000';
export const NO_SERVER_MESSAGE = 'Нет связи с сервером';

const PROBE_TIMEOUT_MS = 4000;

let selectedApiUrl = null;
let selection = null;

export class ApiError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

export function getApiUrl() {
  return selectedApiUrl;
}

export function resetApiUrl() {
  selectedApiUrl = null;
  selection = null;
}

function errorDetail(data) {
  if (!data || data.detail == null) {
    return '';
  }
  if (typeof data.detail === 'string') {
    return data.detail;
  }
  if (Array.isArray(data.detail)) {
    return data.detail
      .map((item) => (item && typeof item.msg === 'string' ? item.msg : ''))
      .filter(Boolean)
      .join('\n');
  }
  return '';
}

function isHealthOk(data) {
  return Boolean(data && data.status === 'ok');
}

async function isServerUp(baseUrl) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), PROBE_TIMEOUT_MS);
  try {
    const response = await fetch(`${baseUrl}/health`, {
      method: 'GET',
      headers: { Accept: 'application/json' },
      signal: controller.signal,
    });
    if (!response.ok) {
      return false;
    }
    const data = await response.json();
    return isHealthOk(data);
  } catch {
    return false;
  } finally {
    clearTimeout(timer);
  }
}

async function chooseApiUrl() {
  if (await isServerUp(REMOTE_API_URL)) {
    selectedApiUrl = REMOTE_API_URL;
    return selectedApiUrl;
  }
  if (await isServerUp(LOCAL_API_URL)) {
    selectedApiUrl = LOCAL_API_URL;
    return selectedApiUrl;
  }
  throw new ApiError(0, NO_SERVER_MESSAGE);
}

export function selectApiUrl() {
  if (selectedApiUrl) {
    return Promise.resolve(selectedApiUrl);
  }
  if (!selection) {
    selection = chooseApiUrl().finally(() => {
      if (!selectedApiUrl) {
        selection = null;
      }
    });
  }
  return selection;
}

export async function request(path, { method = 'GET', body, token } = {}) {
  const baseUrl = await selectApiUrl();
  const headers = { Accept: 'application/json' };
  if (body !== undefined) {
    headers['Content-Type'] = 'application/json';
  }
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }

  let response;
  try {
    response = await fetch(`${baseUrl}${path}`, {
      method,
      headers,
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new ApiError(0, 'Сервер недоступен');
  }

  if (response.status === 204) {
    return null;
  }

  let data = null;
  const text = await response.text();
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = null;
    }
  }

  if (!response.ok) {
    throw new ApiError(response.status, errorDetail(data));
  }

  return data;
}
