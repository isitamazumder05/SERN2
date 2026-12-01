import { useCallback, useEffect, useState } from 'react'
import { AlertTriangle, Bell, ClipboardList, LocateFixed, RefreshCw, Send } from 'lucide-react'
import { operationsService } from '../../services/operationsService'
import { EvidenceThumb } from './EvidenceThumb'
import { OsmOperationsMap } from './OsmOperationsMap'
import { PortalShell } from './PortalShell'
import { formatDateTime, getStatusTone } from './portalUtils'

const CATEGORIES = ['ROAD_CRASH', 'MEDICAL_EMERGENCY', 'FIRE_TRAUMA', 'PEDESTRIAN', 'OTHER']
const SEVERITIES = ['LOW', 'MODERATE', 'HIGH', 'CRITICAL']

export function CitizenPortal({
  user,
  token,
  socketStatus,
  lastSocketEvent,
  onReturnHome,
  onSignOut,
}) {
  const [activeTab, setActiveTab] = useState('report')
  const [incidents, setIncidents] = useState([])
  const [notifications, setNotifications] = useState([])
  const [loading, setLoading] = useState(true)
  const [banner, setBanner] = useState(null)

  // New report form (no fabricated GPS defaults; citizen must explicitly select or enter coords)
  const [category, setCategory] = useState('ROAD_CRASH')
  const [severity, setSeverity] = useState('HIGH')
  const [latitude, setLatitude] = useState('')
  const [longitude, setLongitude] = useState('')
  const [addressLabel, setAddressLabel] = useState('')
  const [description, setDescription] = useState('')
  const [files, setFiles] = useState([])
  const [submitting, setSubmitting] = useState(false)

  // Inline follow-up state for MORE_INFO_REQUESTED incidents
  const [moreInfoDrafts, setMoreInfoDrafts] = useState({})
  const [sendingMoreInfoId, setSendingMoreInfoId] = useState(null)

  const loadData = useCallback(async () => {
    if (!token) return
    setLoading(true)
    try {
      const [incRes, notifRes] = await Promise.all([
        operationsService.listIncidents(token, { limit: 100 }),
        operationsService.listNotifications(token, { limit: 100 }),
      ])
      setIncidents(incRes?.items || [])
      setNotifications(notifRes?.items || [])
    } catch (err) {
      setBanner({ type: 'error', text: err?.message || 'Unable to load your incident records.' })
    } finally {
      setLoading(false)
    }
  }, [token])

  useEffect(() => {
    loadData()
  }, [loadData])

  useEffect(() => {
    if (lastSocketEvent) {
      loadData()
    }
  }, [lastSocketEvent, loadData])

  const handleUseBrowserGps = () => {
    if (!navigator?.geolocation) {
      setBanner({ type: 'error', text: 'Browser geolocation is not available on this device.' })
      return
    }
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        setLatitude(pos.coords.latitude.toFixed(6))
        setLongitude(pos.coords.longitude.toFixed(6))
        setBanner({ type: 'live', text: 'GPS coordinates populated from device location.' })
      },
      (err) => {
        setBanner({
          type: 'warn',
          text: `Could not capture GPS automatically (${err.message}). Click the OSM map or enter coordinates manually.`,
        })
      },
      { enableHighAccuracy: true, timeout: 8000 },
    )
  }

  const handleSubmitIncident = async (evt) => {
    evt.preventDefault()
    setBanner(null)

    const latNum = Number(latitude)
    const lonNum = Number(longitude)
    if (!latitude || !longitude || !Number.isFinite(latNum) || !Number.isFinite(lonNum)) {
      setBanner({
        type: 'error',
        text: 'Please click a location on the map, use device GPS, or enter valid finite latitude and longitude.',
      })
      return
    }
    if (description.trim().length < 5) {
      setBanner({ type: 'error', text: 'Please provide an incident description of at least 5 characters.' })
      return
    }

    setSubmitting(true)
    try {
      const fd = new FormData()
      fd.append('category', category)
      fd.append('severity', severity)
      fd.append('latitude', String(latNum))
      fd.append('longitude', String(lonNum))
      if (addressLabel.trim()) fd.append('address_label', addressLabel.trim())
      fd.append('description', description.trim())
      Array.from(files).slice(0, 4).forEach((file) => {
        fd.append('files', file)
      })

      const created = await operationsService.submitIncident(token, fd)
      setBanner({
        type: 'live',
        text: `Emergency report ${created.reference_code} submitted and queued for Administrator verification.`,
      })
      setAddressLabel('')
      setDescription('')
      setFiles([])
      await loadData()
      setActiveTab('incidents')
    } catch (err) {
      setBanner({ type: 'error', text: err?.message || 'Failed to submit incident report.' })
    } finally {
      setSubmitting(false)
    }
  }

  const handleMoreInfoDraftChange = (incId, field, value) => {
    setMoreInfoDrafts((prev) => ({
      ...prev,
      [incId]: { ...(prev[incId] || {}), [field]: value },
    }))
  }

  const handleSubmitMoreInfo = async (incId) => {
    const draft = moreInfoDrafts[incId] || {}
    const responseText = (draft.response_text || '').trim()
    if (responseText.length < 3) {
      setBanner({ type: 'error', text: 'Follow-up details must contain at least 3 characters.' })
      return
    }

    setSendingMoreInfoId(incId)
    setBanner(null)
    try {
      const fd = new FormData()
      fd.append('response_text', responseText)
      if ((draft.address_label || '').trim()) {
        fd.append('address_label', draft.address_label.trim())
      }
      if (draft.files && draft.files.length > 0) {
        Array.from(draft.files).slice(0, 4).forEach((f) => fd.append('files', f))
      }
      await operationsService.submitMoreInfo(token, incId, fd)
      setMoreInfoDrafts((prev) => ({ ...prev, [incId]: {} }))
      setBanner({
        type: 'live',
        text: 'Requested follow-up submitted. Incident returned to Administrator review.',
      })
      await loadData()
    } catch (err) {
      setBanner({ type: 'error', text: err?.message || 'Unable to submit follow-up response.' })
    } finally {
      setSendingMoreInfoId(null)
    }
  }

  const pickedPoint =
    latitude !== '' &&
    longitude !== '' &&
    Number.isFinite(Number(latitude)) &&
    Number.isFinite(Number(longitude))
      ? { latitude: Number(latitude), longitude: Number(longitude) }
      : null

  const navItems = [
    { id: 'report', label: 'Report Emergency', icon: AlertTriangle },
    { id: 'incidents', label: 'My Reports', icon: ClipboardList, count: incidents.length },
    { id: 'notifications', label: 'Notifications', icon: Bell, count: notifications.length },
  ]

  return (
    <PortalShell
      user={user}
      navItems={navItems}
      activeTab={activeTab}
      onSelectTab={setActiveTab}
      title="Citizen Emergency Portal"
      subtitle="Submit verified incident locations, respond to verification requests, and track active response status."
      socketStatus={socketStatus}
      onReturnHome={onReturnHome}
      onSignOut={onSignOut}
      topbarActions={
        <button type="button" className="portal-btn-sm" onClick={loadData} disabled={loading}>
          <RefreshCw size={14} />
          Refresh
        </button>
      }
    >
      {banner && (
        <div className={`portal-banner portal-banner--${banner.type}`} role="status">
          <span>{banner.text}</span>
          <button type="button" className="portal-btn-sm" onClick={() => setBanner(null)}>
            Dismiss
          </button>
        </div>
      )}

      {activeTab === 'report' && (
        <div className="portal-grid-asymmetric">
          <form className="portal-card" onSubmit={handleSubmitIncident}>
            <div className="portal-card__header">
              <h2 className="portal-card__title">Submit Emergency Incident</h2>
              <button type="button" className="portal-btn-sm" onClick={handleUseBrowserGps}>
                <LocateFixed size={14} />
                Use Device GPS
              </button>
            </div>

            <div className="portal-form-grid">
              <div className="portal-field">
                <label htmlFor="cit-cat">Category</label>
                <select
                  id="cit-cat"
                  className="portal-select"
                  value={category}
                  onChange={(e) => setCategory(e.target.value)}
                >
                  {CATEGORIES.map((c) => (
                    <option key={c} value={c}>
                      {c.replace(/_/g, ' ')}
                    </option>
                  ))}
                </select>
              </div>

              <div className="portal-field">
                <label htmlFor="cit-sev">Perceived Severity</label>
                <select
                  id="cit-sev"
                  className="portal-select"
                  value={severity}
                  onChange={(e) => setSeverity(e.target.value)}
                >
                  {SEVERITIES.map((s) => (
                    <option key={s} value={s}>
                      {s}
                    </option>
                  ))}
                </select>
              </div>

              <div className="portal-field">
                <label htmlFor="cit-lat">Latitude (from map/GPS)</label>
                <input
                  id="cit-lat"
                  className="portal-input"
                  type="number"
                  step="any"
                  placeholder="Click map or enter (e.g. 12.9716)"
                  value={latitude}
                  onChange={(e) => setLatitude(e.target.value)}
                  required
                />
              </div>

              <div className="portal-field">
                <label htmlFor="cit-lon">Longitude (from map/GPS)</label>
                <input
                  id="cit-lon"
                  className="portal-input"
                  type="number"
                  step="any"
                  placeholder="Click map or enter (e.g. 77.5946)"
                  value={longitude}
                  onChange={(e) => setLongitude(e.target.value)}
                  required
                />
              </div>

              <div className="portal-field portal-field--full">
                <label htmlFor="cit-addr">Street / Landmark Label</label>
                <input
                  id="cit-addr"
                  className="portal-input"
                  type="text"
                  maxLength={300}
                  placeholder="e.g. Near Trinity Circle Metro, MG Road"
                  value={addressLabel}
                  onChange={(e) => setAddressLabel(e.target.value)}
                />
              </div>

              <div className="portal-field portal-field--full">
                <label htmlFor="cit-desc">Description of Emergency & Injuries</label>
                <textarea
                  id="cit-desc"
                  className="portal-textarea"
                  maxLength={2000}
                  placeholder="Describe visible vehicles, hazards, number of people affected, and exact landmark cues..."
                  value={description}
                  onChange={(e) => setDescription(e.target.value)}
                  required
                />
              </div>

              <div className="portal-field portal-field--full">
                <label htmlFor="cit-files">Supporting Photos (PNG/JPEG/WebP, max 4 images)</label>
                <input
                  id="cit-files"
                  className="portal-input"
                  type="file"
                  accept="image/png,image/jpeg,image/webp"
                  multiple
                  onChange={(e) => setFiles(e.target.files || [])}
                />
              </div>
            </div>

            <div className="portal-actions-row" style={{ marginTop: '1rem', justifyContent: 'space-between' }}>
              <span className="portal-muted">
                All reports undergo Administrator verification prior to ambulance dispatch.
              </span>
              <button type="submit" className="portal-btn-sm portal-btn-sm--primary" disabled={submitting}>
                <Send size={14} />
                {submitting ? 'Submitting...' : 'Submit Report'}
              </button>
            </div>
          </form>

          <div className="portal-card">
            <div className="portal-card__header">
              <h2 className="portal-card__title">Pin Incident Location (OpenStreetMap)</h2>
            </div>
            <OsmOperationsMap
              height={410}
              pickMode
              pickedPoint={pickedPoint}
              focusPoint={pickedPoint}
              incidents={incidents}
              onPickLocation={(latVal, lonVal) => {
                setLatitude(String(latVal))
                setLongitude(String(lonVal))
              }}
            />
          </div>
        </div>
      )}

      {activeTab === 'incidents' && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '1rem' }}>
          {incidents.length === 0 ? (
            <div className="portal-card portal-empty">
              You have not submitted any emergency reports yet.
            </div>
          ) : (
            incidents.map((inc) => {
              const draft = moreInfoDrafts[inc.id] || {}
              return (
                <article key={inc.id} className="portal-card">
                  <div className="portal-card__header">
                    <div className="portal-actions-row">
                      <strong style={{ fontFamily: 'var(--font-display)', fontSize: '1.05rem' }}>
                        {inc.reference_code}
                      </strong>
                      <span className={`portal-badge portal-badge--${getStatusTone(inc.status)}`}>
                        {inc.status}
                      </span>
                      <span className={`portal-badge portal-badge--${getStatusTone(inc.severity)}`}>
                        {inc.severity}
                      </span>
                      <span className="portal-badge portal-badge--neutral">
                        {inc.category.replace(/_/g, ' ')}
                      </span>
                    </div>
                    <span className="portal-muted">Reported {formatDateTime(inc.created_at)}</span>
                  </div>

                  <p style={{ margin: '0 0 0.5rem', lineHeight: 1.5 }}>{inc.description}</p>
                  <div className="portal-muted" style={{ marginBottom: '0.65rem' }}>
                    Location: {Number(inc.latitude).toFixed(5)}, {Number(inc.longitude).toFixed(5)}
                    {inc.address_label ? ` — ${inc.address_label}` : ''}
                    {inc.emergency_id ? ` • Emergency #${inc.emergency_id} (${inc.emergency_status || 'ACTIVE'})` : ''}
                  </div>

                  {inc.verification_reason && (
                    <div className="portal-banner portal-banner--warn" style={{ marginBottom: '0.75rem' }}>
                      <span>Admin Review Note: {inc.verification_reason}</span>
                    </div>
                  )}

                  {Array.isArray(inc.media) && inc.media.length > 0 && (
                    <div className="portal-actions-row" style={{ marginBottom: '0.75rem' }}>
                      {inc.media.map((m) => (
                        <EvidenceThumb key={m.id} token={token} incidentId={inc.id} media={m} />
                      ))}
                    </div>
                  )}

                  {inc.status === 'MORE_INFO_REQUESTED' && (
                    <div
                      className="portal-card portal-card--compact"
                      style={{
                        background: 'var(--status-warn-bg)',
                        borderColor: 'rgba(180, 83, 9, 0.3)',
                        marginBottom: '0.75rem',
                      }}
                    >
                      <strong style={{ display: 'block', marginBottom: '0.35rem', color: 'var(--status-warn)' }}>
                        Administrator Requested More Information
                      </strong>
                      <p style={{ margin: '0 0 0.7rem', fontSize: '0.88rem' }}>{inc.more_info_prompt}</p>
                      <div className="portal-form-grid">
                        <div className="portal-field portal-field--full">
                          <label>Your Follow-up Explanation</label>
                          <textarea
                            className="portal-textarea"
                            value={draft.response_text || ''}
                            onChange={(e) => handleMoreInfoDraftChange(inc.id, 'response_text', e.target.value)}
                            placeholder="Provide additional details requested by dispatcher..."
                          />
                        </div>
                        <div className="portal-field">
                          <label>Updated Landmark (optional)</label>
                          <input
                            className="portal-input"
                            value={draft.address_label || ''}
                            onChange={(e) => handleMoreInfoDraftChange(inc.id, 'address_label', e.target.value)}
                          />
                        </div>
                        <div className="portal-field">
                          <label>Additional Photos (optional)</label>
                          <input
                            className="portal-input"
                            type="file"
                            accept="image/png,image/jpeg,image/webp"
                            multiple
                            onChange={(e) => handleMoreInfoDraftChange(inc.id, 'files', e.target.files)}
                          />
                        </div>
                      </div>
                      <div style={{ marginTop: '0.7rem' }}>
                        <button
                          type="button"
                          className="portal-btn-sm portal-btn-sm--primary"
                          disabled={sendingMoreInfoId === inc.id}
                          onClick={() => handleSubmitMoreInfo(inc.id)}
                        >
                          {sendingMoreInfoId === inc.id ? 'Sending...' : 'Submit Requested Details'}
                        </button>
                      </div>
                    </div>
                  )}

                  {Array.isArray(inc.events) && inc.events.length > 0 && (
                    <details style={{ fontSize: '0.82rem', color: 'var(--text-secondary)' }}>
                      <summary style={{ cursor: 'pointer', fontWeight: 600 }}>
                        Status Timeline ({inc.events.length})
                      </summary>
                      <ul style={{ margin: '0.45rem 0 0', paddingLeft: '1.1rem' }}>
                        {inc.events.map((ev) => (
                          <li key={ev.id} style={{ marginBottom: '0.25rem' }}>
                            <strong>{ev.to_status}</strong> ({ev.actor_role || 'System'} •{' '}
                            {formatDateTime(ev.created_at)}): {ev.note || 'Status updated'}
                          </li>
                        ))}
                      </ul>
                    </details>
                  )}
                </article>
              )
            })
          )}
        </div>
      )}

      {activeTab === 'notifications' && (
        <div className="portal-card">
          <div className="portal-card__header">
            <h2 className="portal-card__title">Incident Notifications</h2>
          </div>
          {notifications.length === 0 ? (
            <div className="portal-empty">No notifications recorded for your account yet.</div>
          ) : (
            <div className="portal-table-wrap">
              <table className="portal-table">
                <thead>
                  <tr>
                    <th>Time</th>
                    <th>Type</th>
                    <th>Emergency</th>
                    <th>Message</th>
                  </tr>
                </thead>
                <tbody>
                  {notifications.map((n) => (
                    <tr key={n.id}>
                      <td>{formatDateTime(n.timestamp)}</td>
                      <td>
                        <span className="portal-badge portal-badge--neutral">{n.notification_type}</span>
                      </td>
                      <td>{n.emergency_id ? `#${n.emergency_id}` : '—'}</td>
                      <td>{n.message}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </PortalShell>
  )
}
