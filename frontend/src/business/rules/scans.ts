import type { Scan } from '../entities/scans'

/** A queued or running scan. */
export const isActive = (scan: Scan | null | undefined) =>
  !!scan && (scan.status === 'QUEUED' || scan.status === 'RUNNING')
