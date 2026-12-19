import React, { useCallback, useEffect, useState } from 'react';
import {
  AlertTriangle,
  BarChart3,
  CheckCircle2,
  Info,
  Play,
  RefreshCw,
  XCircle,
} from 'lucide-react';
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import api from '../api/client';
import { useAuth } from '../context/AuthContext';
import { useRealtime } from '../context/RealtimeContext';

export default function ActivityAnalysisPage() {
  const { isAdmin } = useAuth();
  const { lastEventTick, refreshBadges } = useRealtime();
  const [data, setData] = useState(null);
  const [days, setDays] = useState(14);
  const [loading, setLoading] = useState(true);
  const [running, setRunning] = useState(false);
  const [msg, setMsg] = useState('');
  const [error, setError] = useState('');

  const fetchSummary = useCallback(async () => {
    try {
      const res = await api.get('/api/analysis/summary', { params: { days } });
      setData(res.data);
      setError('');
    } catch (err) {
      setError(err.response?.data?.detail || 'Failed to load activity analysis.');
    } finally {
      setLoading(false);
    }
  }, [days]);

  useEffect(() => {
    fetchSummary();
  }, [fetchSummary, lastEventTick]);

  const handleRunAnalysis = async () => {
    setRunning(true);
    setMsg('');
    setError('');
    try {
      const res = await api.post('/api/analysis/run');
      setData(res.data.summary);
      setMsg(
        res.data.new_insights_count > 0
          ? `Analysis complete: generated ${res.data.new_insights_count} new insight(s).`
          : 'Analysis complete: no new anomalies or rule thresholds triggered.'
      );
      refreshBadges();
    } catch (err) {
      setError(err.response?.data?.detail || 'Failed to run activity analysis.');
    } finally {
      setRunning(false);
    }
  };

  const handleDismiss = async (id) => {
    try {
      await api.post(`/api/analysis/insights/${id}/dismiss`);
      fetchSummary();
    } catch (err) {
      setError(err.response?.data?.detail || 'Failed to dismiss insight.');
    }
  };

  if (loading) {
    return (
      <div className="flex justify-center py-12">
        <div className="h-8 w-8 rounded-full border-2 border-blue-500 border-t-transparent animate-spin" />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h2 className="text-2xl font-bold text-white flex items-center gap-2">
            <BarChart3 className="h-6 w-6 text-blue-400" />
            <span>AI Activity Analysis</span>
          </h2>
          <p className="text-sm text-slate-400">
            Statistical event trends, repeated unknown visitor detection & camera reliability
          </p>
        </div>
        <div className="flex items-center gap-2">
          <select
            value={days}
            onChange={(e) => setDays(Number(e.target.value))}
            className="px-3 py-2 rounded-lg bg-navy-900 border border-navy-700 text-xs text-white"
          >
            <option value={7}>Last 7 Days</option>
            <option value={14}>Last 14 Days</option>
            <option value={30}>Last 30 Days</option>
          </select>
          <button
            onClick={fetchSummary}
            className="p-2 rounded-lg bg-navy-800 hover:bg-navy-700 border border-navy-600 text-slate-300"
            title="Refresh"
          >
            <RefreshCw className="h-4 w-4" />
          </button>
          {isAdmin && (
            <button
              onClick={handleRunAnalysis}
              disabled={running}
              className="px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-500 text-white text-xs font-medium flex items-center gap-1.5 disabled:opacity-50"
            >
              <Play className="h-3.5 w-3.5" />
              <span>{running ? 'Analyzing...' : 'Run Analysis Now'}</span>
            </button>
          )}
        </div>
      </div>

      {data?.methodology_note && (
        <div className="p-3.5 rounded-xl bg-blue-500/10 border border-blue-500/25 text-xs text-blue-200 flex items-start gap-2.5">
          <Info className="h-4 w-4 text-blue-400 shrink-0 mt-0.5" />
          <span>{data.methodology_note}</span>
        </div>
      )}

      {msg && (
        <div className="p-3 rounded-xl bg-emerald-500/10 border border-emerald-500/30 text-emerald-300 text-xs flex items-center gap-2">
          <CheckCircle2 className="h-4 w-4" />
          <span>{msg}</span>
        </div>
      )}
      {error && (
        <div className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/30 text-rose-300 text-xs">
          {error}
        </div>
      )}

      {/* Metrics Cards */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <MetricCard label={`Total Events (${days}d)`} value={data?.total_events ?? 0} />
        <MetricCard label="Recognized Residents" value={data?.recognized_total ?? 0} accent="text-emerald-400" />
        <MetricCard label="Unknown Visitors" value={data?.unknown_total ?? 0} accent="text-amber-300" />
        <MetricCard
          label="Daily Baseline Avg"
          value={data?.baseline_ready ? data.baseline_daily_average : 'Insufficient data'}
          subtitle={`${data?.baseline_days_with_data ?? 0} active prior day(s)`}
        />
      </div>

      {/* Charts */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="bg-navy-900 border border-navy-700/80 rounded-2xl p-5">
          <h3 className="text-sm font-semibold text-white mb-1">Daily Activity Trend</h3>
          <p className="text-xs text-slate-400 mb-4">Stored detections per UTC day</p>
          <div className="h-64">
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={data?.daily_trend || []}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1E293B" />
                <XAxis dataKey="date" stroke="#64748B" fontSize={11} />
                <YAxis stroke="#64748B" fontSize={11} allowDecimals={false} />
                <Tooltip contentStyle={{ backgroundColor: '#0B1120', borderColor: '#243454', fontSize: '12px' }} />
                <Area type="monotone" dataKey="recognized" name="Recognized" stroke="#10B981" fill="#10B98133" />
                <Area type="monotone" dataKey="unknown" name="Unknown" stroke="#F59E0B" fill="#F59E0B33" />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="bg-navy-900 border border-navy-700/80 rounded-2xl p-5">
          <h3 className="text-sm font-semibold text-white mb-1">Hourly Distribution (UTC)</h3>
          <p className="text-xs text-slate-400 mb-4">
            When visitor events occur across hours 00:00–23:00 UTC
          </p>
          <div className="h-64">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={data?.hourly_distribution || []}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1E293B" />
                <XAxis dataKey="hour" stroke="#64748B" fontSize={10} interval={2} />
                <YAxis stroke="#64748B" fontSize={11} allowDecimals={false} />
                <Tooltip contentStyle={{ backgroundColor: '#0B1120', borderColor: '#243454', fontSize: '12px' }} />
                <Bar dataKey="recognized" name="Recognized" stackId="a" fill="#10B981" />
                <Bar dataKey="unknown" name="Unknown" stackId="a" fill="#F59E0B" />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>

      {/* Active Insights & Camera Health */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        <div className="lg:col-span-7 bg-navy-900 border border-navy-700/80 rounded-2xl p-5 space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-white">Active Analysis Insights</h3>
            <span className="text-xs text-slate-400">
              Rule: ≥{data?.repeated_unknown_rule?.threshold} unknowns / {data?.repeated_unknown_rule?.window_minutes} min
            </span>
          </div>
          {data?.active_insights?.length ? (
            <div className="space-y-3">
              {data.active_insights.map((ins) => (
                <div
                  key={ins.id}
                  className="p-4 rounded-xl bg-navy-800/80 border border-amber-500/30 flex items-start justify-between gap-3"
                >
                  <div className="flex items-start gap-2.5">
                    <AlertTriangle className="h-4 w-4 text-amber-400 shrink-0 mt-0.5" />
                    <div>
                      <p className="text-sm font-semibold text-white">{ins.title}</p>
                      <p className="text-xs text-slate-300 mt-1 leading-relaxed">{ins.summary}</p>
                      <p className="text-[11px] text-slate-500 mt-1">
                        {ins.insight_type.replace('_', ' ')} · {new Date(ins.created_at + 'Z').toLocaleString()}
                      </p>
                    </div>
                  </div>
                  {isAdmin && (
                    <button
                      onClick={() => handleDismiss(ins.id)}
                      className="text-slate-400 hover:text-white"
                      title="Dismiss insight"
                    >
                      <XCircle className="h-4 w-4" />
                    </button>
                  )}
                </div>
              ))}
            </div>
          ) : (
            <p className="text-sm text-slate-500 py-8 text-center">
              No active anomaly insights. Click &quot;Run Analysis Now&quot; to evaluate stored records.
            </p>
          )}
        </div>

        <div className="lg:col-span-5 bg-navy-900 border border-navy-700/80 rounded-2xl p-5 space-y-3">
          <h3 className="text-sm font-semibold text-white">Camera Reliability (Last 24h)</h3>
          {data?.camera_health?.length ? (
            <div className="space-y-2.5">
              {data.camera_health.map((c) => (
                <div key={c.camera_id} className="p-3 rounded-xl bg-navy-800/70 border border-navy-700 flex items-center justify-between gap-2">
                  <div className="min-w-0">
                    <p className="text-sm font-medium text-white truncate">{c.name}</p>
                    <p className="text-xs text-slate-400">{c.location} · {c.status}</p>
                  </div>
                  <span className={`text-xs px-2.5 py-1 rounded-full ${c.errors_last_24h > 0 ? 'bg-rose-500/15 text-rose-300' : 'bg-emerald-500/15 text-emerald-400'}`}>
                    {c.errors_last_24h} error(s)
                  </span>
                </div>
              ))}
            </div>
          ) : (
            <p className="text-sm text-slate-500 py-8 text-center">No cameras configured yet.</p>
          )}
        </div>
      </div>
    </div>
  );
}

function MetricCard({ label, value, subtitle, accent = 'text-white' }) {
  return (
    <div className="bg-navy-900 border border-navy-700/80 rounded-2xl p-4">
      <p className="text-xs text-slate-400">{label}</p>
      <p className={`text-xl font-bold mt-1.5 ${accent}`}>{value}</p>
      {subtitle && <p className="text-[11px] text-slate-500 mt-1">{subtitle}</p>}
    </div>
  );
}
