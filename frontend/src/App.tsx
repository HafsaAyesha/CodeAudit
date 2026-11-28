import { Navigate, Route, Routes } from 'react-router'
import AppLayout from './layouts/AppLayout'
import NotFoundPage from './pages/NotFoundPage'
import PlaceholderPage from './pages/PlaceholderPage'

export default function App() {
  return (
    <Routes>
      <Route path="/" element={<Navigate to="/projects" replace />} />
      <Route element={<AppLayout />}>
        <Route path="/projects" element={<PlaceholderPage title="Projects" />} />
        <Route path="/settings" element={<PlaceholderPage title="Profile and Settings" />} />
      </Route>
      <Route path="*" element={<NotFoundPage />} />
    </Routes>
  )
}
