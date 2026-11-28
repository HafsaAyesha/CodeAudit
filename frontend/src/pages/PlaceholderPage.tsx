export default function PlaceholderPage({ title }: { title: string }) {
  return (
    <>
      <div className="top">
        <b>{title}</b>
      </div>
      <div className="content">
        <h1>{title}</h1>
        <p className="muted">This page is built in a later milestone.</p>
      </div>
    </>
  )
}
