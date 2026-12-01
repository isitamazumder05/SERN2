import { OperationalStatusLegend } from './OperationalStatusLegend'
import { formatDateTime, formatRelativeAge, getStatusExplanation, getStatusTone } from './portalUtils'

export function ReadOnlyAmbulanceFleetTable({ units, emptyMessage }) {
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '1.1rem' }}>
      <OperationalStatusLegend />
      <div className="portal-card">
        <div className="portal-card__header">
          <div>
            <h2 className="portal-card__title">Approved Ambulance Fleet ({units.length})</h2>
            <div className="portal-muted">
              Live read-only directory of administrator-approved fleet units (staff details and controls omitted).
            </div>
          </div>
          <span className="portal-badge portal-badge--neutral">READ-ONLY</span>
        </div>

        {units.length === 0 ? (
          <div className="portal-empty">
            {emptyMessage || 'No other administrator-approved ambulances are currently registered.'}
          </div>
        ) : (
          <div className="portal-table-wrap">
            <table className="portal-table">
              <thead>
                <tr>
                  <th>Unit Code</th>
                  <th>Vehicle Type</th>
                  <th>Approval</th>
                  <th>Operational Status</th>
                  <th>GPS Freshness &amp; Last Update</th>
                </tr>
              </thead>
              <tbody>
                {units.map((a) => (
                  <tr key={a.id}>
                    <td>
                      <strong>{a.ambulance_code || a.registration_number}</strong>
                      <div className="portal-muted">
                        {a.registration_number}
                        {a.base_location ? ` • ${a.base_location}` : ''}
                      </div>
                    </td>
                    <td>{a.vehicle_type}</td>
                    <td>
                      <span className={`portal-badge portal-badge--${getStatusTone(a.approval_status)}`}>
                        {a.approval_status}
                      </span>
                    </td>
                    <td>
                      <span className={`portal-badge portal-badge--${getStatusTone(a.status)}`}>{a.status}</span>
                      <div className="portal-muted" style={{ marginTop: '0.2rem' }}>
                        {getStatusExplanation(a.status)}
                      </div>
                    </td>
                    <td>
                      <span className={`portal-badge portal-badge--${getStatusTone(a.location_freshness)}`}>
                        {a.location_freshness} ({formatRelativeAge(a.location_age_seconds, a.last_location_at)})
                      </span>
                      <div className="portal-muted" style={{ marginTop: '0.2rem' }}>
                        GPS: {formatDateTime(a.last_location_at)} • Status: {formatDateTime(a.last_updated)}
                      </div>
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
