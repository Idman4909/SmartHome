import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import api, { getWebSocketUrl, TOKEN_STORAGE_KEY } from '../api/client';
import { useAuth } from './AuthContext';

const RealtimeContext = createContext(null);

export function RealtimeProvider({ children }) {
  const { user } = useAuth();
  const [connected, setConnected] = useState(false);
  const [toasts, setToasts] = useState([]);
  const [lastEventTick, setLastEventTick] = useState(0);
  const [lastAlertTick, setLastAlertTick] = useState(0);
  const [lastCameraTick, setLastCameraTick] = useState(0);
  const [lastNotificationTick, setLastNotificationTick] = useState(0);
  const [unreadNotifications, setUnreadNotifications] = useState(0);
  const [unreadAlerts, setUnreadAlerts] = useState(0);
  const wsRef = useRef(null);

  const dismissToast = (id) => {
    setToasts((prev) => prev.filter((t) => t.id !== id));
  };

  const refreshBadges = useCallback(async () => {
    if (!user) {
      setUnreadNotifications(0);
      setUnreadAlerts(0);
      return;
    }
    try {
      const [notifRes, alertRes] = await Promise.all([
        api.get('/api/notifications', { params: { unread_only: true, limit: 1 } }),
        api.get('/api/alerts', { params: { unacknowledged_only: true, limit: 100 } }),
      ]);
      setUnreadNotifications(Number(notifRes.data?.unread_count || 0));
      setUnreadAlerts(Array.isArray(alertRes.data) ? alertRes.data.length : 0);
    } catch {
      // ignore transient network errors
    }
  }, [user]);

  useEffect(() => {
    refreshBadges();
  }, [refreshBadges, lastAlertTick, lastNotificationTick]);

  useEffect(() => {
    if (!user) {
      setConnected(false);
      if (wsRef.current) {
        wsRef.current.close();
        wsRef.current = null;
      }
      return;
    }

    let cancelled = false;
    let reconnectTimer = null;
    let pingTimer = null;

    const connect = () => {
      const token = localStorage.getItem(TOKEN_STORAGE_KEY);
      if (!token || cancelled) return;

      const ws = new WebSocket(getWebSocketUrl());
      wsRef.current = ws;

      ws.onopen = () => {
        setConnected(true);
        pingTimer = setInterval(() => {
          if (ws.readyState === WebSocket.OPEN) {
            ws.send('ping');
          }
        }, 25000);
      };

      ws.onmessage = (event) => {
        try {
          const data = JSON.parse(event.data);
          if (data.type === 'visitor_event') {
            setLastEventTick((n) => n + 1);
          } else if (data.type === 'security_alert') {
            setLastAlertTick((n) => n + 1);
            const toastId = `${Date.now()}-${Math.random()}`;
            setToasts((prev) => [
              {
                id: toastId,
                title: data.alert.title,
                message: data.alert.message,
                severity: data.alert.severity,
                createdAt: data.alert.created_at,
              },
              ...prev.slice(0, 3),
            ]);
            setTimeout(() => {
              setToasts((prev) => prev.filter((t) => t.id !== toastId));
            }, 9000);
          } else if (data.type === 'alert_updated') {
            setLastAlertTick((n) => n + 1);
          } else if (data.type === 'notification') {
            setLastNotificationTick((n) => n + 1);
          } else if (data.type === 'camera_status') {
            setLastCameraTick((n) => n + 1);
          }
        } catch {
          // ignore malformed messages
        }
      };

      ws.onclose = () => {
        setConnected(false);
        if (pingTimer) clearInterval(pingTimer);
        if (!cancelled) {
          reconnectTimer = setTimeout(connect, 4000);
        }
      };

      ws.onerror = () => {
        ws.close();
      };
    };

    connect();

    return () => {
      cancelled = true;
      if (pingTimer) clearInterval(pingTimer);
      if (reconnectTimer) clearTimeout(reconnectTimer);
      if (wsRef.current) wsRef.current.close();
    };
  }, [user]);

  return (
    <RealtimeContext.Provider
      value={{
        connected,
        toasts,
        dismissToast,
        lastEventTick,
        lastAlertTick,
        lastCameraTick,
        lastNotificationTick,
        unreadNotifications,
        unreadAlerts,
        refreshBadges,
      }}
    >
      {children}
    </RealtimeContext.Provider>
  );
}

export function useRealtime() {
  const ctx = useContext(RealtimeContext);
  if (!ctx) throw new Error('useRealtime must be used inside RealtimeProvider');
  return ctx;
}
