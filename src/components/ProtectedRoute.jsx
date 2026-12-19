import React from 'react';
import { Navigate, Outlet } from 'react-router-dom';
import { ShieldOff } from 'lucide-react';
import { useAuth } from '../context/AuthContext';

export default function ProtectedRoute({ adminOnly = false }) {
  const { user, loading, setupStatus, isAdmin } = useAuth();

  if (loading) {
    return (
      <div className="min-h-screen bg-navy-950 flex items-center justify-center">
        <div className="flex flex-col items-center gap-3">
          <div className="h-10 w-10 rounded-full border-2 border-blue-500 border-t-transparent animate-spin" />
          <p className="text-sm text-slate-400">Loading SmartHome AI session...</p>
        </div>
      </div>
    );
  }

  if (!setupStatus.database_connected) {
    return <Navigate to="/login" replace />;
  }

  if (!setupStatus.has_admin) {
    return <Navigate to="/setup" replace />;
  }

  if (!user) {
    return <Navigate to="/login" replace />;
  }

  if (adminOnly && !isAdmin) {
    return (
      <div className="bg-navy-900 border border-rose-500/30 rounded-2xl p-10 text-center max-w-lg mx-auto mt-10">
        <ShieldOff className="h-10 w-10 text-rose-400 mx-auto mb-3" />
        <h2 className="text-lg font-semibold text-white">Administrator Access Required</h2>
        <p className="text-sm text-slate-400 mt-2">
          Your current account role (<strong>{user.role}</strong>) does not have permission to view or modify this section.
        </p>
      </div>
    );
  }

  return <Outlet />;
}
