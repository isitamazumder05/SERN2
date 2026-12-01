import { useState } from 'react'
import { Download, Search } from 'lucide-react'
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Line,
  LineChart,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { operationsService } from '../../../services/operationsService'
import { formatDateTime, formatNumber, getStatusTone } from '../portalUtils'

const PIE_COLORS = ['#d64555', '#6455a6', '#15805d', '#b45309', '#484f69', '#e37d82']

function toEntries(obj) {
  return Object.entries(obj || {}).map(([name, value]) => ({ name, value }))
}

export function AdminAnalyticsAuditPanel({
  token,
  analytics,
  audits,
  auditTotal,
  dateFilter,
  onChangeDateFilter,
  onApplyAnalyticsDate,
  auditFilter,
  onChangeAuditFilter,
  onSearchAudits,
  onBanner,
}) {
  const [downloadingKey, setDownloadingKey] = useState(null)

  const handleExport = async (reportType, format) => {
    const key = `${reportType}-${format}`
    setDownloadingKey(key)
    try {
      const { blob, filename } = await operationsService.downloadReport(token, {
        report_type: reportType,
        format,
        action: auditFilter.action || undefined,
        actor_role: auditFilter.actor_role || undefined,
        search: auditFilter.search || undefined,
        start_date: dateFilter.start_date ? `${dateFilter.start_date}T00:00:00` : undefined,
        end_date: dateFilter.end_date ? `${dateFilter.end_date}T23:59:59` : undefined,
      })
      const url = URL.createObjectURL(blob)
      const anchor = document.createElement('a')
      anchor.href = url
      anchor.download = filename || `sern_${reportType}.${format}`
      document.body.appendChild(anchor)
      anchor.click()
      anchor.remove()
      URL.revokeObjectURL(url)
      onBanner({ type: 'live', text: `Downloaded ${reportType} report (${format.toUpperCase()}).` })
    } catch (err) {
      onBanner({ type: 'error', text: err?.message || `Failed to export ${reportType} report.` })
    } finally {
      setDownloadingKey(null)
    }
  }

  const categoryData = toEntries(analytics?.incidents?.by_category)
  const severityData = toEntries(analytics?.incidents?.by_severity)
  const dailyData = analytics?.daily_trends || []
  const timing = analytics?.timing_metrics || {}

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '1.15rem' }}>
      <div className="portal-card">
        <div className="portal-card__header">
          <div>
            <h2 className="portal-card__title">Operational Analytics (SQL-Backed)</h2>
            <div className="portal-muted">Metrics computed strictly from persisted database records.</div>
          </div>
          <div className="portal-actions-row">
            <input
              type="date"
              aria-label="Analytics start date"
              className="portal-input"
              style={{ width: 'auto' }}
              value={dateFilter.start_date}
              onChange={(e) => onChangeDateFilter({ ...dateFilter, start_date: e.target.value })}
            />
            <input
              type="date"
              aria-label="Analytics end date"
              className="portal-input"
              style={{ width: 'auto' }}
              value={dateFilter.end_date}
              onChange={(e) => onChangeDateFilter({ ...dateFilter, end_date: e.target.value })}
            />
            <button type="button" className="portal-btn-sm portal-btn-sm--lavender" onClick={onApplyAnalyticsDate}>
              Apply Dates
            </button>
          </div>
        </div>

        <div className="portal-kpi-grid" style={{ marginBottom: '1rem' }}>
          <div className="portal-card portal-card--compact">
            <div className="portal-kpi-label">Total Incidents</div>
            <div className="portal-kpi-value">{analytics?.incidents?.total ?? 0}</div>
            <div className="portal-kpi-foot">
              Verified {analytics?.incidents?.verified_count ?? 0} • Pending {analytics?.incidents?.pending_count ?? 0}
            </div>
          </div>
          <div className="portal-card portal-card--compact">
            <div className="portal-kpi-label">Emergencies Completed</div>
            <div className="portal-kpi-value">{analytics?.emergencies?.completed_count ?? 0}</div>
            <div className="portal-kpi-foot">Out of {analytics?.emergencies?.total ?? 0} active/total cases</div>
          </div>
          <div className="portal-card portal-card--compact">
            <div className="portal-kpi-label">Verification Time</div>
            <div className="portal-kpi-value">
              {timing.avg_verification_minutes?.average_minutes !== null &&
              timing.avg_verification_minutes?.average_minutes !== undefined
                ? `${formatNumber(timing.avg_verification_minutes.average_minutes, 1)}m`
                : '—'}
            </div>
            <div className="portal-kpi-foot">Sample n={timing.avg_verification_minutes?.sample_size ?? 0}</div>
          </div>
          <div className="portal-card portal-card--compact">
            <div className="portal-kpi-label">Resolution Time</div>
            <div className="portal-kpi-value">
              {timing.avg_resolution_minutes?.average_minutes !== null &&
              timing.avg_resolution_minutes?.average_minutes !== undefined
                ? `${formatNumber(timing.avg_resolution_minutes.average_minutes, 1)}m`
                : '—'}
            </div>
            <div className="portal-kpi-foot">Sample n={timing.avg_resolution_minutes?.sample_size ?? 0}</div>
          </div>
        </div>

        {!analytics?.has_sufficient_data ? (
          <div className="portal-empty">
            No operational incidents or emergencies recorded in this date window yet. Charts will populate automatically
            as real incidents flow through the platform.
          </div>
        ) : (
          <div className="portal-grid-2">
            <div className="portal-card portal-card--compact">
              <h3 className="portal-card__title" style={{ marginBottom: '0.6rem' }}>
                Incidents by Category
              </h3>
              {categoryData.length === 0 ? (
                <div className="portal-empty">No category records in range.</div>
              ) : (
                <div style={{ width: '100%', height: 240 }}>
                  <ResponsiveContainer>
                    <BarChart data={categoryData}>
                      <CartesianGrid strokeDasharray="3 3" opacity={0.25} />
                      <XAxis dataKey="name" tick={{ fontSize: 11 }} />
                      <YAxis allowDecimals={false} tick={{ fontSize: 11 }} />
                      <Tooltip />
                      <Bar dataKey="value" fill="#d64555" radius={[6, 6, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              )}
            </div>

            <div className="portal-card portal-card--compact">
              <h3 className="portal-card__title" style={{ marginBottom: '0.6rem' }}>
                Incidents by Severity
              </h3>
              {severityData.length === 0 ? (
                <div className="portal-empty">No severity records in range.</div>
              ) : (
                <div style={{ width: '100%', height: 240 }}>
                  <ResponsiveContainer>
                    <PieChart>
                      <Pie data={severityData} dataKey="value" nameKey="name" outerRadius={80} label>
                        {severityData.map((entry, index) => (
                          <Cell key={entry.name} fill={PIE_COLORS[index % PIE_COLORS.length]} />
                        ))}
                      </Pie>
                      <Tooltip />
                      <Legend />
                    </PieChart>
                  </ResponsiveContainer>
                </div>
              )}
            </div>

            <div className="portal-card portal-card--compact" style={{ gridColumn: '1 / -1' }}>
              <h3 className="portal-card__title" style={{ marginBottom: '0.6rem' }}>
                Daily Operational Volume
              </h3>
              {dailyData.length === 0 ? (
                <div className="portal-empty">No daily trend points in selected range.</div>
              ) : (
                <div style={{ width: '100%', height: 250 }}>
                  <ResponsiveContainer>
                    <LineChart data={dailyData}>
                      <CartesianGrid strokeDasharray="3 3" opacity={0.25} />
                      <XAxis dataKey="date" tick={{ fontSize: 11 }} />
                      <YAxis allowDecimals={false} tick={{ fontSize: 11 }} />
                      <Tooltip />
                      <Legend />
                      <Line type="monotone" dataKey="reported" stroke="#d64555" strokeWidth={2} />
                      <Line type="monotone" dataKey="verified" stroke="#6455a6" strokeWidth={2} />
                      <Line type="monotone" dataKey="dispatched" stroke="#b45309" strokeWidth={2} />
                      <Line type="monotone" dataKey="resolved" stroke="#15805d" strokeWidth={2} />
                    </LineChart>
                  </ResponsiveContainer>
                </div>
              )}
            </div>
          </div>
        )}
      </div>

      <div className="portal-card">
        <div className="portal-card__header">
          <div>
            <h2 className="portal-card__title">Operational Report Exports (CSV & PDF)</h2>
            <div className="portal-muted">Applies active filters and redacts sensitive contact PII.</div>
          </div>
          <div className="portal-actions-row">
            {['audits', 'incidents', 'summary'].map((rtype) => (
              <div key={rtype} className="portal-actions-row">
                <button
                  type="button"
                  className="portal-btn-sm"
                  disabled={downloadingKey !== null}
                  onClick={() => handleExport(rtype, 'csv')}
                >
                  <Download size={13} />
                  {rtype} CSV
                </button>
                <button
                  type="button"
                  className="portal-btn-sm portal-btn-sm--lavender"
                  disabled={downloadingKey !== null}
                  onClick={() => handleExport(rtype, 'pdf')}
                >
                  <Download size={13} />
                  {rtype} PDF
                </button>
              </div>
            ))}
          </div>
        </div>
      </div>

      <div className="portal-card">
        <div className="portal-card__header">
          <div>
            <h2 className="portal-card__title">Immutable Audit Log Explorer ({auditTotal})</h2>
            <div className="portal-muted">Append-only system and administrator accountability trail.</div>
          </div>
        </div>

        <div className="portal-form-grid" style={{ marginBottom: '0.9rem' }}>
          <div className="portal-field">
            <label>Action Filter</label>
            <input
              className="portal-input"
              placeholder="e.g. DISPATCH_APPROVED_EXECUTED"
              value={auditFilter.action}
              onChange={(e) => onChangeAuditFilter({ ...auditFilter, action: e.target.value })}
            />
          </div>
          <div className="portal-field">
            <label>Actor Role</label>
            <input
              className="portal-input"
              placeholder="Administrator, Hospital Staff..."
              value={auditFilter.actor_role}
              onChange={(e) => onChangeAuditFilter({ ...auditFilter, actor_role: e.target.value })}
            />
          </div>
          <div className="portal-field">
            <label>Actor ID</label>
            <input
              className="portal-input"
              placeholder="User ID"
              value={auditFilter.actor_id}
              onChange={(e) => onChangeAuditFilter({ ...auditFilter, actor_id: e.target.value })}
            />
          </div>
          <div className="portal-field">
            <label>Search Text</label>
            <div className="portal-actions-row">
              <input
                className="portal-input"
                placeholder="Reason, action, entity..."
                value={auditFilter.search}
                onChange={(e) => onChangeAuditFilter({ ...auditFilter, search: e.target.value })}
              />
              <button type="button" className="portal-btn-sm portal-btn-sm--primary" onClick={onSearchAudits}>
                <Search size={14} />
                Filter
              </button>
            </div>
          </div>
        </div>

        {audits.length === 0 ? (
          <div className="portal-empty">No audit log entries matched your filters.</div>
        ) : (
          <div className="portal-table-wrap">
            <table className="portal-table">
              <thead>
                <tr>
                  <th>Time</th>
                  <th>Actor</th>
                  <th>Action</th>
                  <th>Entity</th>
                  <th>Reason / Summary</th>
                </tr>
              </thead>
              <tbody>
                {audits.map((row) => (
                  <tr key={row.id}>
                    <td>{formatDateTime(row.created_at)}</td>
                    <td>
                      <span className="portal-badge portal-badge--neutral">{row.actor_role || 'System'}</span>{' '}
                      <span className="portal-muted">#{row.actor_id || '—'}</span>
                    </td>
                    <td>
                      <span className={`portal-badge portal-badge--${getStatusTone(row.action)}`}>{row.action}</span>
                    </td>
                    <td>
                      {row.entity_type} #{row.entity_id}
                    </td>
                    <td>{row.reason || '—'}</td>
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
