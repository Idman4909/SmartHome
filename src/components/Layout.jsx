import React, { useState } from 'react';
import { Link, NavLink, Outlet, useNavigate } from 'react-router-dom';
import {
  Activity,
  AlertTriangle,
  BarChart3,
  Bell,
  Bot,
  Camera,
  Database,
  FileText,
  History,
  Inbox,
  LayoutDashboard,
  LogOut,
  Menu,
  ScanFace,
  Settings,
  ShieldAlert,
  ShieldCheck,
  UserCheck,
  UserCircle,
  UserCog,
  Users,
  Video,
  X,
} from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { useRealtime } from '../context/RealtimeContext';

export default function Layout() {
  const { user, isAdmin, setupStatus, logout } = useAuth();
  const { connected, toasts, dismissToast, unreadNotifications, unreadAlerts } = useRealtime();
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const navigate = useNavigate();

  const handleLogout = async () => {
    await logout();
    navigate('/login');
  };

  const navGroups = [
    {
      label: 'Monitoring',
      items: [
        { to: '/dashboard', label: 'Overview', icon: LayoutDashboard },
        { to: '/live', label: 'Live Camera Monitoring', icon: Video },
        ...(isAdmin ? [{ to: '/enrollment', label: 'Face Enrollment', icon: ScanFace }] : []),
      ],
    },
    {
      label: 'People & Events',
      items: [
        ...(isAdmin ? [{ to: '/residents', label: 'Registered People', icon: Users }] : []),
        { to: '/recognized', label: 'Recognized Visitors', icon: UserCheck },
        { to: '/visitors', label: 'Unknown Visitors', icon: ShieldAlert },
        { to: '/history', label: 'Visitor History', icon: History },
      ],
    },
    {
      label: 'AI & Alerts',
      items: [
        { to: '/assistant', label: 'AI Security Assistant', icon: Bot },
        { to: '/analysis', label: 'AI Activity Analysis', icon: BarChart3 },
        { to: '/alerts', label: 'Security Alerts', icon: AlertTriangle, badge: unreadAlerts },
        { to: '/notifications', label: 'Notifications', icon: Inbox, badge: unreadNotifications },
      ],
    },
    {
      label: 'Administration',
      items: [
        ...(isAdmin
          ? [
              { to: '/cameras', label: 'Camera Settings', icon: Camera },
              { to: '/users', label: 'User Management', icon: UserCog },
              { to: '/audit', label: 'Audit Logs', icon: FileText },
              { to: '/settings', label: 'System Settings', icon: Settings },
            ]
          : []),
        { to: '/profile', label: 'Profile', icon: UserCircle },
      ],
    },
  ];

  return (
    <div className="min-h-screen bg-navy-950 text-slate-100 flex">
      {/* Mobile overlay */}
      {sidebarOpen && (
        <div
          className="fixed inset-0 z-30 bg-black/60 lg:hidden"
          onClick={() => setSidebarOpen(false)}
        />
      )}

      {/* Sidebar */}
      <aside
        className={`fixed lg:static inset-y-0 left-0 z-40 w-64 bg-navy-900 border-r border-navy-700/80 flex flex-col transition-transform duration-200 ${
          sidebarOpen ? 'translate-x-0' : '-translate-x-full lg:translate-x-0'
        }`}
      >
        <div className="h-16 px-5 border-b border-navy-700/80 flex items-center justify-between shrink-0">
          <div className="flex items-center gap-2.5">
            <div className="h-9 w-9 rounded-lg bg-gradient-to-br from-blue-500 to-emerald-500 flex items-center justify-center shadow-lg shadow-blue-500/20">
              <ShieldCheck className="h-5 w-5 text-white" />
            </div>
            <div>
              <h1 className="font-semibold text-sm tracking-wide text-white">SmartHome AI</h1>
              <p className="text-[11px] text-emerald-400">Intelligent Security</p>
            </div>
          </div>
          <button
            className="lg:hidden text-slate-400 hover:text-white"
            onClick={() => setSidebarOpen(false)}
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <nav className="flex-1 px-3 py-3 space-y-4 overflow-y-auto">
          {navGroups.map((group) => (
            <div key={group.label} className="space-y-1">
              <p className="px-3 text-[10px] font-semibold uppercase tracking-wider text-slate-500">
                {group.label}
              </p>
              {group.items.map(({ to, label, icon: Icon, badge }) => (
                <NavLink
                  key={to}
                  to={to}
                  onClick={() => setSidebarOpen(false)}
                  className={({ isActive }) =>
                    `flex items-center justify-between gap-2 px-3 py-2 rounded-lg text-sm font-medium transition-colors ${
                      isActive
                        ? 'bg-blue-600/20 text-blue-400 border border-blue-500/30'
                        : 'text-slate-300 hover:bg-navy-800 hover:text-white border border-transparent'
                    }`
                  }
                >
                  <span className="flex items-center gap-2.5 min-w-0">
                    <Icon className="h-4 w-4 shrink-0" />
                    <span className="truncate">{label}</span>
                  </span>
                  {badge > 0 && (
                    <span className="px-1.5 py-0.5 rounded-full bg-amber-500/20 text-amber-300 border border-amber-500/30 text-[10px] font-semibold shrink-0">
                      {badge > 99 ? '99+' : badge}
                    </span>
                  )}
                </NavLink>
              ))}
            </div>
          ))}
        </nav>

        <div className="p-3 border-t border-navy-700/80 space-y-2 shrink-0">
          <div className="px-3 py-2 rounded-lg bg-navy-800/80 border border-navy-700/70">
            <p className="text-xs font-medium text-white truncate">{user?.full_name}</p>
            <p className="text-[11px] text-slate-400 truncate">
              @{user?.username} · {user?.role}
            </p>
          </div>
          <button
            onClick={handleLogout}
            className="w-full flex items-center gap-3 px-3 py-2 rounded-lg text-sm font-medium text-rose-300 hover:bg-rose-500/10 hover:text-rose-200 transition-colors"
          >
            <LogOut className="h-4 w-4" />
            <span>Logout</span>
          </button>
        </div>
      </aside>

      {/* Main Content */}
      <div className="flex-1 flex flex-col min-w-0">
        <header className="h-16 bg-navy-900/90 backdrop-blur border-b border-navy-700/80 px-4 lg:px-6 flex items-center justify-between sticky top-0 z-20">
          <div className="flex items-center gap-3">
            <button
              onClick={() => setSidebarOpen(true)}
              className="lg:hidden p-2 rounded-lg bg-navy-800 text-slate-300 hover:text-white"
            >
              <Menu className="h-5 w-5" />
            </button>
            <div className="hidden sm:flex items-center gap-2 text-xs text-slate-400">
              <Activity className="h-3.5 w-3.5 text-blue-400" />
              <span>Assistive Monitoring · Door locks are never automated</span>
            </div>
          </div>

          <div className="flex items-center gap-2.5">
            <span className="hidden md:inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[11px] font-medium bg-navy-800 text-slate-300 border border-navy-700">
              <Database className="h-3 w-3 text-blue-400" />
              <span>{(setupStatus?.database_dialect || 'sqlite').toUpperCase()}</span>
            </span>

            <Link
              to="/notifications"
              className="relative p-2 rounded-lg bg-navy-800 hover:bg-navy-700 text-slate-300 border border-navy-700 transition"
              title="Notifications"
            >
              <Bell className="h-4 w-4" />
              {unreadNotifications > 0 && (
                <span className="absolute -top-1 -right-1 h-4 min-w-[16px] px-1 rounded-full bg-amber-500 text-navy-950 text-[10px] font-bold flex items-center justify-center">
                  {unreadNotifications > 9 ? '9+' : unreadNotifications}
                </span>
              )}
            </Link>

            <div
              className={`flex items-center gap-2 px-3 py-1 rounded-full text-xs font-medium border ${
                connected
                  ? 'bg-emerald-500/10 text-emerald-400 border-emerald-500/30'
                  : 'bg-amber-500/10 text-amber-300 border-amber-500/30'
              }`}
            >
              <span
                className={`h-2 w-2 rounded-full ${
                  connected ? 'bg-emerald-400 animate-pulse' : 'bg-amber-400'
                }`}
              />
              <span className="hidden sm:inline">
                {connected ? 'Live Alerts Connected' : 'Reconnecting...'}
              </span>
            </div>
          </div>
        </header>

        <main className="flex-1 p-4 lg:p-6 max-w-[1600px] w-full mx-auto">
          <Outlet />
        </main>
      </div>

      {/* Real-time Toast Alerts */}
      <div className="fixed bottom-4 right-4 z-50 space-y-2 max-w-sm w-full pointer-events-none px-4 sm:px-0">
        {toasts.map((toast) => (
          <div
            key={toast.id}
            className="pointer-events-auto bg-navy-800 border border-amber-500/50 rounded-xl p-4 shadow-2xl shadow-black/50 flex items-start gap-3"
          >
            <AlertTriangle className="h-5 w-5 text-amber-400 shrink-0 mt-0.5" />
            <div className="flex-1 min-w-0">
              <p className="text-sm font-semibold text-white">{toast.title}</p>
              <p className="text-xs text-slate-300 mt-1 leading-relaxed">{toast.message}</p>
            </div>
            <button
              onClick={() => dismissToast(toast.id)}
              className="text-slate-400 hover:text-white"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        ))}
      </div>
    </div>
  );
}
