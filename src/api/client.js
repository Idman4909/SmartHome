import axios from 'axios';

const API_BASE = import.meta.env.VITE_API_BASE_URL || '';

export const TOKEN_STORAGE_KEY = 'smarthome_ai_token';

const api = axios.create({
  baseURL: API_BASE,
  timeout: 30000,
});

api.interceptors.request.use((config) => {
  const token = localStorage.getItem(TOKEN_STORAGE_KEY);
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

api.interceptors.response.use(
  (response) => response,
  (error) => {
    if (error.response && error.response.status === 401) {
      const path = window.location.pathname;
      if (path !== '/login' && path !== '/setup') {
        localStorage.removeItem(TOKEN_STORAGE_KEY);
        window.dispatchEvent(new CustomEvent('smarthome:unauthorized'));
      }
    }
    return Promise.reject(error);
  }
);

export function getAuthMediaUrl(path) {
  const token = localStorage.getItem(TOKEN_STORAGE_KEY) || '';
  const separator = path.includes('?') ? '&' : '?';
  return `${API_BASE}${path}${separator}token=${encodeURIComponent(token)}`;
}

export function getWebSocketUrl() {
  const token = localStorage.getItem(TOKEN_STORAGE_KEY) || '';
  const configured = import.meta.env.VITE_WS_BASE_URL;
  if (configured) {
    return `${configured}/ws/events?token=${encodeURIComponent(token)}`;
  }
  const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  return `${protocol}//${window.location.host}/ws/events?token=${encodeURIComponent(token)}`;
}

export default api;
