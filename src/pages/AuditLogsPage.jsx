import React, { useCallback, useEffect, useState } from 'react';
import { FileText, RefreshCw, Search } from 'lucide-react';
import api from '../api/client';

export default function AuditLogsPage() {
  const [logs, setLogs] = useState([]);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [filters, setFilters] = useState({
    search: '',
    resource_type: '',
    status: '',
  });
  const limit = 50;

  const fetchLogs = useCallback(async () => {
    const params = { limit, offset };
    if (filters.search.trim()) params.search = filters.search.trim();
    if (filters.resource_type) params.resource_type = filters.resource_type;
    if (filters.status) params.status = filters.status;
    const res = await api.get('/api/audit-logs', { params });
    setLogs(res.data.items || []);
    setTotal(Number(res.data.total || 0));
  }, [filters, offset]);

  useEffect(() => {
    fetchLogs();
  }, [fetchLogs]);

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h2 className="text-2xl font-bold text-white flex items-center gap-2">
            <FileText className="h-6 w-6 text-blue-400" />
            <span>Audit Logs</span>
          </h2>
          <p className="text-sm text-slate-400">
            Security & administrative trail ({total} record(s); secrets and passwords are always redacted)
          </p>
        </div>
        <button
          onClick={fetchLogs}
          className="px-3.5 py-2 rounded-lg bg-navy-800 hover:bg-navy-700 border border-navy-600 text-xs text-slate-200 inline-flex items-center gap-1.5 self-start"
        >
          <RefreshCw className="h-3.5 w-3.5" />
          <span>Refresh</span>
        </button>
      </div>

      <div className="bg-navy-900 border border-navy-700/80 rounded-2xl p-4 grid grid-cols-1 sm:grid-cols-3 gap-3">
        <div className="relative">
          <Search className="h-4 w-4 text-slate-400 absolute left-3 top-2.5" />
          <input
            type="text"
            placeholder="Search user, action, IP..."
            value={filters.search}
            onChange={(e) => {
              setOffset(0);
              setFilters({ ...filters, search: e.target.value });
            }}
            className="w-full pl-9 pr-3 py-2 rounded-lg bg-navy-800 border border-navy-600 text-sm text-white"
          />
        </div>
        <select
          value={filters.resource_type}
          onChange={(e) => {
            setOffset(0);
            setFilters({ ...filters, resource_type: e.target.value });
          }}
          className="px-3 py-2 rounded-lg bg-navy-800 border border-navy-600 text-sm text-white"
        >
          <option value="">All Resources</option>
          <option value="auth">Authentication</option>
          <option value="user">Users</option>
          <option value="resident">Residents</option>
          <option value="face_embedding">Biometrics</option>
          <option value="camera">Cameras</option>
          <option value="visitor_event">Visitor Events</option>
          <option value="security_alert">Security Alerts</option>
          <option value="system_settings">System Settings</option>
          <option value="assistant">AI Assistant</option>
          <option value="analysis">AI Analysis</option>
        </select>
        <select
          value={filters.status}
          onChange={(e) => {
            setOffset(0);
            setFilters({ ...filters, status: e.target.value });
          }}
          className="px-3 py-2 rounded-lg bg-navy-800 border border-navy-600 text-sm text-white"
        >
          <option value="">All Statuses</option>
          <option value="success">Success</option>
          <option value="failure">Failure</option>
          <option value="warning">Warning</option>
        </select>
      </div>

      <div className="bg-navy-900 border border-navy-700/80 rounded-2xl overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-navy-800/80 uppercase text-slate-400">
              <tr>
                <th className="px-4 py-3">Time</th>
                <th className="px-4 py-3">Actor</th>
                <th className="px-4 py-3">Action</th>
                <th className="px-4 py-3">Resource</th>
                <th className="px-4 py-3">Status</th>
                <th className="px-4 py-3">IP</th>
                <th className="px-4 py-3">Details</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-navy-800">
              {logs.length === 0 ? (
                <tr>
                  <td colSpan={7} className="px-4 py-10 text-center text-slate-500">
                    No matching audit records.
                  </td>
                </tr>
              ) : (
                logs.map((row) => (
                  <tr key={row.id} className="hover:bg-navy-800/40">
                    <td className="px-4 py-3 text-slate-300 whitespace-nowrap">
                      {new Date(row.created_at + 'Z').toLocaleString()}
                    </td>
                    <td className="px-4 py-3 text-white font-medium">{row.username || 'system'}</td>
                    <td className="px-4 py-3 text-blue-300 font-mono">{row.action}</td>
                    <td className="px-4 py-3 text-slate-300">
                      {row.resource_type}
                      {row.resource_id ? ` #${row.resource_id}` : ''}
                    </td>
                    <td className="px-4 py-3">
                      <span
                        className={`px-2 py-0.5 rounded-full ${
                          row.status === 'success'
                            ? 'bg-emerald-500/15 text-emerald-400'
                            : row.status === 'failure'
                            ? 'bg-rose-500/15 text-rose-300'
                            : 'bg-amber-500/15 text-amber-300'
                        }`}
                      >
                        {row.status}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-slate-400">{row.ip_address || '—'}</td>
                    <td className="px-4 py-3 text-slate-400 max-w-xs truncate" title={row.details ? JSON.stringify(row.details) : ''}>
                      {row.details ? JSON.stringify(row.details) : '—'}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
        {total > limit && (
          <div className="p-3 border-t border-navy-800 flex items-center justify-between text-xs text-slate-400">
            <span>
              Showing {offset + 1}–{Math.min(offset + limit, total)} of {total}
            </span>
            <div className="flex gap-2">
              <button
                disabled={offset === 0}
                onClick={() => setOffset(Math.max(0, offset - limit))}
                className="px-3 py-1 rounded bg-navy-800 text-slate-200 disabled:opacity-40"
              >
                Previous
              </button>
              <button
                disabled={offset + limit >= total}
                onClick={() => setOffset(offset + limit)}
                className="px-3 py-1 rounded bg-navy-800 text-slate-200 disabled:opacity-40"
              >
                Next
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
