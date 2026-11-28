import { Link, useSearchParams } from 'react-router'
import CurrentScanTab from './CurrentScanTab'
import ScanHistoryTab from './ScanHistoryTab'

/** Scans page: Current Scan (MK7.1) and Scan History (MK7.2). */
export default function ScansPage() {
  const [params] = useSearchParams()
  const history = params.get('tab') === 'history'
  return (
    <div className="content">
      <h1>Scans</h1>
      <div className="tabs" role="tablist">
        <Link to="?" className={`tab${history ? '' : ' active'}`} role="tab" aria-selected={!history}>
          Current Scan
        </Link>
        <Link to="?tab=history" className={`tab${history ? ' active' : ''}`} role="tab" aria-selected={history}>
          Scan History
        </Link>
      </div>
      {history ? <ScanHistoryTab /> : <CurrentScanTab />}
    </div>
  )
}
