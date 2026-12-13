export function formatDateTime(value) {
  if (!value) return '—'
  const d = new Date(value)
  if (Number.isNaN(d.getTime())) return String(value)
  return d.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

export function formatRelativeAge(seconds, fallbackIso) {
  if (seconds !== null && seconds !== undefined && Number.isFinite(Number(seconds))) {
    const s = Math.max(0, Math.round(Number(seconds)))
    if (s < 60) return `${s}s ago`
    if (s < 3600) return `${Math.round(s / 60)}m ago`
    return `${(s / 3600).toFixed(1)}h ago`
  }
  if (fallbackIso) {
    const parsed = new Date(fallbackIso).getTime()
    if (!Number.isNaN(parsed)) {
      const diffSec = Math.max(0, Math.round((Date.now() - parsed) / 1000))
      if (diffSec < 60) return `${diffSec}s ago`
      if (diffSec < 3600) return `${Math.round(diffSec / 60)}m ago`
      return `${(diffSec / 3600).toFixed(1)}h ago`
    }
  }
  return 'Unreported'
}

export function getStatusTone(statusValue) {
  const s = String(statusValue || '').toUpperCase()
  if (
    s.includes('REJECT') ||
    s.includes('SUSPEND') ||
    s.includes('CRITICAL') ||
    s.includes('OUT_OF_SERVICE') ||
    s.includes('CLOSED') ||
    s.includes('CANCEL') ||
    s.includes('UNAVAILABLE') ||
    s === 'STALE'
  ) {
    return 'error'
  }
  if (
    s.includes('PENDING') ||
    s.includes('SUBMITTED') ||
    s.includes('MORE_INFO') ||
    s.includes('SIMULATED') ||
    s.includes('HOLD') ||
    s.includes('HIGH') ||
    s.includes('LIMITED') ||
    s === 'UNREPORTED' ||
    s.includes('RECONNECT')
  ) {
    return 'warn'
  }
  if (
    s === 'AVAILABLE' ||
    s === 'APPROVED' ||
    s === 'ACCEPTED' ||
    s === 'OPEN' ||
    s === 'RESOLVED' ||
    s === 'COMPLETED' ||
    s === 'HANDED_OVER' ||
    s === 'LIVE' ||
    s === 'RECENT' ||
    s === 'CONNECTED'
  ) {
    return 'live'
  }
  return 'neutral'
}

export function formatNumber(val, digits = 0) {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return '—'
  return Number(val).toFixed(digits)
}

export const STATUS_EXPLANATIONS = {
  SUBMITTED: 'Waiting for administrator review.',
  PENDING_REVIEW: 'Under administrator review.',
  MORE_INFORMATION_REQUESTED: 'Administrator requested additional information.',
  APPROVED: 'Registration verified by administrator.',
  REJECTED: 'Registration rejected by administrator.',
  SUSPENDED: 'Temporarily suspended from operations.',
  UNKNOWN: 'No confirmed operational information has been submitted.',
  UNREPORTED: 'No confirmed operational information has been submitted.',
  AVAILABLE: 'Explicitly reported as operationally ready.',
  OPEN: 'Approved and accepting emergency patients.',
  LIMITED: 'Approved but operating with limited capacity/readiness.',
  FULL: 'At full capacity; not accepting routine admissions.',
  CLOSED: 'Hospital emergency intake is currently closed.',
  OUT_OF_SERVICE: 'Not currently available for operations.',
  ON_HOLD: 'Temporarily on hold by crew/dispatch.',
  STALE: 'Previously reported information is too old to be considered current.',
  CURRENT: 'Operational telemetry/capacity was recently confirmed.',
  ASSIGNED: 'Assigned to an active emergency mission.',
  EN_ROUTE: 'Unit is traveling to the emergency scene.',
  AT_SCENE: 'Unit has arrived at the emergency scene.',
  TRANSPORTING: 'Transporting patient to destination hospital.',
  AT_HOSPITAL: 'Arrived at hospital; awaiting handover confirmation.',
}

export function getStatusExplanation(statusValue) {
  const key = String(statusValue || '').trim().toUpperCase()
  return STATUS_EXPLANATIONS[key] || ''
}

export function toUtcBoundaryIso(dateStr, isEnd = false) {
  if (!dateStr) return undefined
  const parts = String(dateStr).split('-').map(Number)
  if (parts.length !== 3 || parts.some((n) => Number.isNaN(n))) return undefined
  const [year, month, day] = parts
  const dt = isEnd
    ? new Date(year, month - 1, day, 23, 59, 59, 999)
    : new Date(year, month - 1, day, 0, 0, 0, 0)
  return dt.toISOString()
}

export function formatMetricLabel(rawKey) {
  if (!rawKey) return 'Unknown'
  return String(rawKey)
    .toLowerCase()
    .split('_')
    .map((part) => (part ? part.charAt(0).toUpperCase() + part.slice(1) : ''))
    .join(' ')
}
