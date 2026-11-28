export default function ProjectPlaceholder({ title, milestone }: { title: string; milestone: string }) {
  return (
    <div className="content">
      <div className="card">
        <h3>{title}</h3>
        <p className="muted">This page is built in {milestone}.</p>
      </div>
    </div>
  )
}
