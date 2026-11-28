import { Link } from 'react-router'

export default function NotFoundPage() {
  return (
    <div className="center-page">
      <h1>Page not found</h1>
      <p className="muted">
        <Link to="/projects">Back to projects</Link>
      </p>
    </div>
  )
}
