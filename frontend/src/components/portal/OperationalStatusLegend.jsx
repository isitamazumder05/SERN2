import { getStatusTone } from './portalUtils'

const LEGEND_ITEMS = [
  { code: 'SUBMITTED', text: 'Waiting for administrator review.' },
  { code: 'APPROVED', text: 'Registration verified by administrator.' },
  { code: 'UNKNOWN', text: 'No confirmed operational information has been submitted.' },
  { code: 'AVAILABLE', text: 'Explicitly reported as operationally ready.' },
  { code: 'LIMITED', text: 'Approved but operating with limited capacity/readiness.' },
  { code: 'OUT_OF_SERVICE', text: 'Not currently available for operations.' },
  { code: 'STALE', text: 'Previously reported information is too old to be considered current.' },
]

export function OperationalStatusLegend() {
  return (
    <div className="portal-card portal-card--compact" style={{ background: 'var(--bg-surface-soft)' }}>
      <strong style={{ display: 'block', marginBottom: '0.45rem' }}>
        Approval vs. Operational Readiness Guide
      </strong>
      <div className="portal-grid-2" style={{ gap: '0.45rem 1rem', fontSize: '0.82rem' }}>
        {LEGEND_ITEMS.map((item) => (
          <div key={item.code} style={{ display: 'flex', alignItems: 'center', gap: '0.45rem' }}>
            <span className={`portal-badge portal-badge--${getStatusTone(item.code)}`}>{item.code}</span>
            <span className="portal-muted">{item.text}</span>
          </div>
        ))}
      </div>
    </div>
  )
}
