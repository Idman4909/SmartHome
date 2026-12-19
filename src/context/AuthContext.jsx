import React, { createContext, useCallback, useContext, useEffect, useState } from 'react';
import api, { TOKEN_STORAGE_KEY } from '../api/client';

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);
  const [setupStatus, setSetupStatus] = useState({
    has_admin: true,
    database_connected: true,
    backend_reachable: true,
    database_dialect: 'sqlite',
    database_error: null,
  });

  const loadSession = useCallback(async () => {
    setLoading(true);
    try {
      const statusRes = await api.get('/api/auth/setup-status');
      const data = statusRes.data;
      if (!data || typeof data.database_connected !== 'boolean') {
        throw new Error('Unexpected response from backend /api/auth/setup-status');
      }
      setSetupStatus({ ...data, backend_reachable: true });

      const token = localStorage.getItem(TOKEN_STORAGE_KEY);
      if (token && data.database_connected && data.has_admin) {
        const meRes = await api.get('/api/auth/me');
        setUser(meRes.data);
      } else {
        setUser(null);
      }
    } catch (err) {
      setUser(null);
      const status = err.response?.status;
      const detail = err.response?.data?.detail;
      const isProxyDown = !err.response || (status >= 500 && !detail);
      setSetupStatus((prev) => ({
        ...prev,
        backend_reachable: !isProxyDown,
        database_connected: false,
        database_error: isProxyDown
          ? 'Cannot reach FastAPI backend on http://127.0.0.1:8000. Run start_backend.bat (or uvicorn app.main:app --port 8000) inside backend/.'
          : detail || `Backend error (HTTP ${status}).`,
      }));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadSession();
    const handleUnauthorized = () => setUser(null);
    window.addEventListener('smarthome:unauthorized', handleUnauthorized);
    return () => window.removeEventListener('smarthome:unauthorized', handleUnauthorized);
  }, [loadSession]);

  const login = async (username, password) => {
    const res = await api.post('/api/auth/login', { username, password });
    localStorage.setItem(TOKEN_STORAGE_KEY, res.data.access_token);
    setUser(res.data.user);
    return res.data.user;
  };

  const registerAdmin = async (payload) => {
    const res = await api.post('/api/auth/register-admin', payload);
    localStorage.setItem(TOKEN_STORAGE_KEY, res.data.access_token);
    setUser(res.data.user);
    setSetupStatus((prev) => ({
      ...prev,
      has_admin: true,
      database_connected: true,
      backend_reachable: true,
    }));
    return res.data.user;
  };

  const logout = async () => {
    try {
      await api.post('/api/auth/logout');
    } catch {
      // Clear local session even if server unreachable
    } finally {
      localStorage.removeItem(TOKEN_STORAGE_KEY);
      setUser(null);
    }
  };

  const refreshUser = async () => {
    const res = await api.get('/api/auth/me');
    setUser(res.data);
    return res.data;
  };

  return (
    <AuthContext.Provider
      value={{
        user,
        isAdmin: user?.role === 'admin',
        loading,
        setupStatus,
        login,
        registerAdmin,
        logout,
        refreshUser,
        reloadSession: loadSession,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used inside AuthProvider');
  return ctx;
}
