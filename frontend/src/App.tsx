import { Navigate, Route, Routes } from 'react-router'
import { GuestOnly, RequireAuth } from './auth/RequireAuth'
import AppLayout from './layouts/AppLayout'
import ProjectLayout from './layouts/ProjectLayout'
import ForgotPasswordPage from './pages/auth/ForgotPasswordPage'
import LoginPage from './pages/auth/LoginPage'
import RegisterPage from './pages/auth/RegisterPage'
import ResetPasswordPage from './pages/auth/ResetPasswordPage'
import NotFoundPage from './pages/NotFoundPage'
import DashboardPage from './pages/project/DashboardPage'
import FindingsPage from './pages/project/findings/FindingsPage'
import FixSuggestionsPage from './pages/project/fixes/FixSuggestionsPage'
import ValidationPage from './pages/project/fixes/ValidationPage'
import ProjectSettingsPage from './pages/project/ProjectSettingsPage'
import ScansPage from './pages/project/scans/ScansPage'
import ProjectFormPage from './pages/projects/ProjectFormPage'
import ProjectsPage from './pages/projects/ProjectsPage'
import GitHubTab from './pages/settings/GitHubTab'
import LocalReposTab from './pages/settings/LocalReposTab'
import ProfileTab from './pages/settings/ProfileTab'
import AIProvidersTab from './pages/settings/AIProvidersTab'
import SettingsPage from './pages/settings/SettingsPage'

export default function App() {
  return (
    <Routes>
      <Route path="/" element={<Navigate to="/projects" replace />} />
      <Route element={<GuestOnly />}>
        <Route path="/login" element={<LoginPage />} />
        <Route path="/register" element={<RegisterPage />} />
      </Route>
      <Route path="/forgot-password" element={<ForgotPasswordPage />} />
      <Route path="/reset-password" element={<ResetPasswordPage />} />
      <Route element={<RequireAuth />}>
        <Route element={<AppLayout />}>
          <Route path="/projects" element={<ProjectsPage />} />
          <Route path="/projects/new" element={<ProjectFormPage />} />
          <Route path="/projects/:projectId/edit" element={<ProjectFormPage />} />
          <Route path="/projects/:projectId" element={<ProjectLayout />}>
            <Route index element={<DashboardPage />} />
            <Route path="findings" element={<FindingsPage />} />
            <Route path="fixes" element={<FixSuggestionsPage />} />
            <Route path="fixes/validation" element={<ValidationPage />} />
            <Route path="scans" element={<ScansPage />} />
            <Route path="settings" element={<ProjectSettingsPage />} />
          </Route>
          <Route path="/settings" element={<SettingsPage />}>
            <Route index element={<Navigate to="profile" replace />} />
            <Route path="profile" element={<ProfileTab />} />
            <Route path="github" element={<GitHubTab />} />
            <Route path="local-repositories" element={<LocalReposTab />} />
            <Route path="ai-providers" element={<AIProvidersTab />} />
          </Route>
        </Route>
      </Route>
      <Route path="*" element={<NotFoundPage />} />
    </Routes>
  )
}
