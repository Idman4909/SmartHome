import React, { useCallback, useEffect, useState } from 'react';
import { AlertTriangle, Bell, CheckCheck, CheckCircle2, Image, Search, X } from 'lucide-react';
import api, { getAuthMediaUrl } from '../api/client';
import { useAuth } from '../context/AuthContext';
import { useRealtime } from '../context/RealtimeContext';

export default function AlertsPage() {
  const { isAdmin } = useAuth();
  const { lastAlertTick, refreshBadges } = useRealtime();
  const [alerts, setAlerts] = useState([]);
  const [unacknowledgedOnly, setUnacknowledgedOnly] = useState(false);
  const [alertType, setAlertType] = useState('');
  const [severity, setSeverity] = useState('');
  const [search, setSearch] = useState('');
  const [snapshotUrl, setSnapshotUrl] = useState('');

  const fetchAlerts = useCallback(async () => {
    const params = { unacknowledged_only: unacknowledgedOnly };
    if (alertType) params.alert_type = alertType;
    if (severity) params.severity = severity;
    if (search.trim()) params.search = search.trim();
    const res = await api.get('/api/alerts', { params });
    setAlerts(res.data || []);
  }, [unacknowledgedOnly, alertType, severity, search]);

  useEffect(() => {
    fetchAlerts();
  }, [fetchAlerts, lastAlertTick]);

  const acknowledgeOne = async (id) => {
    await api.post(`/api/alerts/${id}/acknowledge`);
    fetchAlerts();
    refreshBadges();
  };

  const acknowledgeAll = async () => {
    await api.post('/api/alerts/acknowledge-all');
    fetchAlerts();
    refreshBadges();
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h2 className="text-2xl font-bold text-white">Security Alerts</h2>
          <p className="text-sm text-slate-400">
            Real-time Unknown Visitor, repeated detection, liveness warning, and camera alerts
          </p>
        </div>
        <div className="flex items-center gap-3 flex-wrap">
          <label className="flex items-center gap-2 text-xs text-slate-300 cursor-pointer">
            <input
              type="checkbox"
              checked={unacknowledgedOnly}
              onChange={(e) => setUnacknowledgedOnly(e.target.checked)}
              className="rounded bg-navy-800 border-navy-600"
            />
            <span>Unread only</span>
          </label>
          {isAdmin && (
            <button
              onClick={acknowledgeAll}
              className="px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-500 text-white text-xs font-medium flex items-center gap-1.5"
            >
              <CheckCheck className="h-4 w-4" />
              <span>Acknowledge All</span>
            </button>
          )}
        </div>
      </div>

      {/* Filters */}
      <div className="bg-navy-900 border border-navy-700/80 rounded-2xl p-4 grid grid-cols-1 sm:grid-cols-3 gap-3">
        <div className="relative">
          <Search className="h-4 w-4 text-slate-400 absolute left-3 top-2.5" />
          <input
            type="text"
            placeholder="Search alerts..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="w-full pl-9 pr-3 py-2 rounded-lg bg-navy-800 border border-navy-600 text-sm text-white"
          />
        </div>
        <select
          value={alertType}
          onChange={(e) => setAlertType(e.target.value)}
          className="px-3 py-2 rounded-lg bg-navy-800 border border-navy-600 text-sm text-white"
        >
          <option value="">All Alert Types</option>
          <option value="unknown_visitor">Unknown Visitor</option>
          <option value="repeated_unknown">Repeated Unknown Visitors</option>
          <option value="liveness_warning">Liveness Warning</option>
          <option value="camera_error">Camera Error</option>
        </select>
        <select
          value={severity}
          onChange={(e) => setSeverity(e.target.value)}
          className="px-3 py-2 rounded-lg bg-navy-800 border border-navy-600 text-sm text-white"
        >
          <option value="">All Severities</option>
          <option value="info">Info</option>
          <option value="warning">Warning</option>
          <option value="attention">Attention</option>
        </select>
      </div>

      {alerts.length === 0 ? (
        <div className="bg-navy-900 border border-navy-700/80 rounded-2xl p-12 text-center">
          <Bell className="h-12 w-12 text-slate-600 mx-auto mb-3" />
          <p className="text-sm text-slate-300">No security alerts match your filters.</p>
        </div>
      ) : (
        <div className="space-y-3">
          {alerts.map((al) => (
            <div
              key={al.id}
              className={`p-4 rounded-2xl border flex flex-col sm:flex-row sm:items-center justify-between gap-4 ${
                al.is_acknowledged
                  ? 'bg-navy-900/70 border-navy-700/60'
                  : 'bg-navy-900 border-amber-500/40'
              }`}
            >
              <div className="flex items-start gap-3">
                {al.is_acknowledged ? (
                  <CheckCircle2 className="h-5 w-5 text-emerald-400 shrink-0 mt-0.5" />
                ) : (
                  <AlertTriangle className="h-5 w-5 text-amber-400 shrink-0 mt-0.5" />
                )}
                <div>
                  <div className="flex items-center gap-2 flex-wrap">
                    <h3 className="text-sm font-semibold text-white">{al.title}</h3>
                    <span className="text-[11px] px-2 py-0.5 rounded-full bg-navy-800 text-slate-300">
                      {al.alert_type.replace('_', ' ')}
                    </span>
                    <span className="text-[11px] px-2 py-0.5 rounded-full bg-amber-500/10 text-amber-300">
                      {al.severity}
                    </span>
                  </div>
                  <p className="text-xs text-slate-300 mt-1 leading-relaxed">{al.message}</p>
                  <p className="text-[11px] text-slate-500 mt-1.5">
                    {new Date(al.created_at + 'Z').toLocaleString()}
                    {al.camera_name ? ` · ${al.camera_name}` : ''}
                  </p>
                </div>
              </div>

              <div className="flex items-center gap-2 shrink-0">
                {al.has_snapshot && al.visitor_event_id && (
                  <button
                    onClick={() =>
                      setSnapshotUrl(
                        getAuthMediaUrl(`/api/events/${al.visitor_event_id}/snapshot`)
                      )
                    }
                    className="px-3 py-1.5 rounded-lg bg-navy-800 hover:bg-navy-700 text-blue-400 text-xs flex items-center gap-1.5"
                  >
                    <Image className="h-3.5 w-3.5" />
                    <span>Snapshot</span>
                  </button>
                )}
                {!al.is_acknowledged && isAdmin && (
                  <button
                    onClick={() => acknowledgeOne(al.id)}
                    className="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-medium"
                  >
                    Acknowledge
                  </button>
                )}
              </div>
            </div>
          ))}
        </div>
      )}

      {snapshotUrl && (
        <div
          className="fixed inset-0 z-50 bg-black/80 flex items-center justify-center p-4"
          onClick={() => setSnapshotUrl('')}
        >
          <div className="max-w-2xl w-full bg-navy-900 border border-navy-700 rounded-2xl p-4">
            <div className="flex justify-between items-center mb-3">
              <span className="text-sm font-semibold text-white">Alert Snapshot</span>
              <button onClick={() => setSnapshotUrl('')} className="text-slate-400 hover:text-white">
                <X className="h-5 w-5" />
              </button>
            </div>
            <img src={snapshotUrl} alt="Alert snapshot" className="w-full rounded-xl" />
          </div>
        </div>
      )}
    </div>
  );
}
