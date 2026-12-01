import { OperationalStatusLegend } from './OperationalStatusLegend'
import { formatDateTime, formatRelativeAge, getStatusExplanation, getStatusTone } from './portalUtils'

export function ReadOnlyHospitalNetworkTable({ hospitals, loading = false, error = '', emptyMessage }) {
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '1.1rem' }}>
      <OperationalStatusLegend />
      <div className="portal-card">
        <div className="portal-card__header">
          <div>
            <h2 className="portal-card__title">Approved Hospital Network ({hospitals.length})</h2>
            <div className="portal-muted">
              Live read-only directory of all administrator-approved hospitals, including your own facility (private
              staff records omitted).
            </div>
          </div>
          <span className="portal-badge portal-badge--neutral">READ-ONLY</span>
        </div>

        {error && (
          <div className="portal-banner portal-banner--error" role="alert" style={{ marginBottom: '0.8rem' }}>
            <span>{error}</span>
          </div>
        )}

        {loading && hospitals.length === 0 ? (
          <div className="portal-empty">Loading approved hospital network...</div>
        ) : hospitals.length === 0 ? (
          <div className="portal-empty">
            {emptyMessage || 'No administrator-approved hospitals are currently registered.'}
          </div>
        ) : (
          <div className="portal-table-wrap">
            <table className="portal-table">
              <thead>
                <tr>
                  <th>Hospital</th>
                  <th>Facilities</th>
                  <th>Approval</th>
                  <th>Operational Availability</th>
                  <th>Confirmed Capacity &amp; Last Updated</th>
                </tr>
              </thead>
              <tbody>
                {hospitals.map((h) => (
                  <tr
                    key={h.id}
                    style={
                      h.is_own_hospital
                        ? { background: 'var(--accent-lavender-soft)' }
                        : undefined
                    }
                  >
                    <td>
                      <div style={{ display: 'flex', alignItems: 'center', gap: '0.45rem', flexWrap: 'wrap' }}>
                        <strong>{h.name}</strong>
                        {h.is_own_hospital && (
                          <span className="portal-badge portal-badge--live">YOUR HOSPITAL</span>
                        )}
                      </div>
                      <div className="portal-muted">
                        {h.hospital_code || `HOSP-${h.id}`} • {h.address}
                      </div>
                    </td>
                    <td>{(h.facilities || []).join(', ') || '—'}</td>
                    <td>
                      <span className={`portal-badge portal-badge--${getStatusTone(h.approval_status)}`}>
                        {h.approval_status}
                      </span>
                    </td>
                    <td>
                      <span className={`portal-badge portal-badge--${getStatusTone(h.availability_status)}`}>
                        {h.availability_status}
                      </span>
                      <div className="portal-muted" style={{ marginTop: '0.2rem' }}>
                        {getStatusExplanation(h.availability_status)}
                      </div>
                    </td>
                    <td>
                      {h.capacity_freshness === 'UNREPORTED' ? (
                        <span className="portal-badge portal-badge--warn">UNREPORTED (Not yet confirmed)</span>
                      ) : h.is_capacity_stale ? (
                        <div>
                          <span className="portal-badge portal-badge--error">
                            STALE ({formatRelativeAge(h.capacity_age_seconds, h.capacity_updated_at)})
                          </span>
                          <div className="portal-muted">
                            Last: Gen {h.general_beds_available}/{h.general_beds_total} • ICU {h.icu_beds_available}/
                            {h.icu_beds_total} • Trauma {h.trauma_capacity_available}/{h.trauma_capacity_total}
                          </div>
                          <div className="portal-muted">Updated: {formatDateTime(h.capacity_updated_at)}</div>
                        </div>
                      ) : (
                        <div>
                          <span className="portal-badge portal-badge--live">
                            CURRENT ({formatRelativeAge(h.capacity_age_seconds, h.capacity_updated_at)})
                          </span>
                          <div className="portal-muted">
                            Gen {h.general_beds_available}/{h.general_beds_total} • ICU {h.icu_beds_available}/
                            {h.icu_beds_total} • Trauma {h.trauma_capacity_available}/{h.trauma_capacity_total}
                          </div>
                          <div className="portal-muted">Confirmed: {formatDateTime(h.capacity_updated_at)}</div>
                        </div>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  )
}
