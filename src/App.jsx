import React from 'react';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import Layout from './components/Layout';
import ProtectedRoute from './components/ProtectedRoute';
import { AuthProvider } from './context/AuthContext';
import { RealtimeProvider } from './context/RealtimeContext';
import ActivityAnalysisPage from './pages/ActivityAnalysisPage';
import AlertsPage from './pages/AlertsPage';
import AssistantPage from './pages/AssistantPage';
import AuditLogsPage from './pages/AuditLogsPage';
import CameraSettingsPage from './pages/CameraSettingsPage';
import DashboardPage from './pages/DashboardPage';
import EnrollmentPage from './pages/EnrollmentPage';
import ForgotPasswordPage from './pages/ForgotPasswordPage';
import HistoryPage from './pages/HistoryPage';
import LiveMonitoringPage from './pages/LiveMonitoringPage';
import LoginPage from './pages/LoginPage';
import NotificationsPage from './pages/NotificationsPage';
import ProfilePage from './pages/ProfilePage';
import RecognizedVisitorsPage from './pages/RecognizedVisitorsPage';
import ResetPasswordPage from './pages/ResetPasswordPage';
import ResidentsPage from './pages/ResidentsPage';
import SetupPage from './pages/SetupPage';
import SystemSettingsPage from './pages/SystemSettingsPage';
import UsersPage from './pages/UsersPage';
import VisitorsPage from './pages/VisitorsPage';

export default function App() {
  return (
    <BrowserRouter>
      <AuthProvider>
        <RealtimeProvider>
          <Routes>
            <Route path="/login" element={<LoginPage />} />
            <Route path="/setup" element={<SetupPage />} />
            <Route path="/forgot-password" element={<ForgotPasswordPage />} />
            <Route path="/reset-password" element={<ResetPasswordPage />} />

            <Route element={<ProtectedRoute />}>
              <Route element={<Layout />}>
                <Route path="/dashboard" element={<DashboardPage />} />
                <Route path="/live" element={<LiveMonitoringPage />} />
                <Route path="/recognized" element={<RecognizedVisitorsPage />} />
                <Route path="/visitors" element={<VisitorsPage />} />
                <Route path="/history" element={<HistoryPage />} />
                <Route path="/assistant" element={<AssistantPage />} />
                <Route path="/analysis" element={<ActivityAnalysisPage />} />
                <Route path="/alerts" element={<AlertsPage />} />
                <Route path="/notifications" element={<NotificationsPage />} />
                <Route path="/profile" element={<ProfilePage />} />

                <Route element={<ProtectedRoute adminOnly />}>
                  <Route path="/enrollment" element={<EnrollmentPage />} />
                  <Route path="/residents" element={<ResidentsPage />} />
                  <Route path="/cameras" element={<CameraSettingsPage />} />
                  <Route path="/users" element={<UsersPage />} />
                  <Route path="/audit" element={<AuditLogsPage />} />
                  <Route path="/settings" element={<SystemSettingsPage />} />
                </Route>
              </Route>
            </Route>

            <Route path="*" element={<Navigate to="/dashboard" replace />} />
          </Routes>
        </RealtimeProvider>
      </AuthProvider>
    </BrowserRouter>
  );
}
