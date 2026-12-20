import { Navigate, Route, Routes } from 'react-router'
import { GuestOnly, RequireAuth } from '../../presentation/navigation/RequireAuth'
import AppLayout from '../../presentation/layouts/AppLayout'
import ProjectLayout from '../../presentation/layouts/ProjectLayout'
import ForgotPasswordPage from '../../presentation/pages/auth/ForgotPasswordPage'
import LoginPage from '../../presentation/pages/auth/LoginPage'
import RegisterPage from '../../presentation/pages/auth/RegisterPage'
import ResetPasswordPage from '../../presentation/pages/auth/ResetPasswordPage'
import VerifyEmailPage from '../../presentation/pages/auth/VerifyEmailPage'
import NotFoundPage from '../../presentation/pages/NotFoundPage'
import DashboardPage from '../../presentation/pages/project/DashboardPage'
import FindingsPage from '../../presentation/pages/project/findings/FindingsPage'
import FixSuggestionsPage from '../../presentation/pages/project/fixes/FixSuggestionsPage'
import ValidationPage from '../../presentation/pages/project/fixes/ValidationPage'
import ProjectSettingsPage from '../../presentation/pages/project/ProjectSettingsPage'
import ScansPage from '../../presentation/pages/project/scans/ScansPage'
import ProjectFormPage from '../../presentation/pages/projects/ProjectFormPage'
import ProjectsPage from '../../presentation/pages/projects/ProjectsPage'
import GitHubTab from '../../presentation/pages/settings/GitHubTab'
import LocalReposTab from '../../presentation/pages/settings/LocalReposTab'
import ProfileTab from '../../presentation/pages/settings/ProfileTab'
import AIProvidersTab from '../../presentation/pages/settings/AIProvidersTab'
import SettingsPage from '../../presentation/pages/settings/SettingsPage'
import { aiFixesEnabled } from '../../business/rules/fixes'

export default function App() {
  // M4 screens are hidden unless AI fixes are enabled; their old URLs redirect.
  const aiFixes = aiFixesEnabled()
  return (
    <Routes>
      <Route path="/" element={<Navigate to="/projects" replace />} />
      <Route element={<GuestOnly />}>
        <Route path="/login" element={<LoginPage />} />
        <Route path="/register" element={<RegisterPage />} />
      </Route>
      <Route path="/forgot-password" element={<ForgotPasswordPage />} />
      <Route path="/verify-email" element={<VerifyEmailPage />} />
      <Route path="/reset-password" element={<ResetPasswordPage />} />
      <Route element={<RequireAuth />}>
        <Route element={<AppLayout />}>
          <Route path="/projects" element={<ProjectsPage />} />
          <Route path="/projects/new" element={<ProjectFormPage />} />
          <Route path="/projects/:projectId/edit" element={<ProjectFormPage />} />
          <Route path="/projects/:projectId" element={<ProjectLayout />}>
            <Route index element={<DashboardPage />} />
            <Route path="findings" element={<FindingsPage />} />
            {aiFixes ? (
              <>
                <Route path="fixes" element={<FixSuggestionsPage />} />
                <Route path="fixes/validation" element={<ValidationPage />} />
              </>
            ) : (
              <Route path="fixes/*" element={<Navigate to="../findings" relative="path" replace />} />
            )}
            <Route path="scans" element={<ScansPage />} />
            <Route path="settings" element={<ProjectSettingsPage />} />
          </Route>
          <Route path="/settings" element={<SettingsPage />}>
            <Route index element={<Navigate to="profile" replace />} />
            <Route path="profile" element={<ProfileTab />} />
            <Route path="github" element={<GitHubTab />} />
            <Route path="local-repositories" element={<LocalReposTab />} />
            {aiFixes ? (
              <Route path="ai-providers" element={<AIProvidersTab />} />
            ) : (
              <Route path="ai-providers" element={<Navigate to="/settings/profile" replace />} />
            )}
          </Route>
        </Route>
      </Route>
      <Route path="*" element={<NotFoundPage />} />
    </Routes>
  )
}
