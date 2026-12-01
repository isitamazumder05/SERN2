import { useCallback, useEffect, useMemo, useState } from 'react'
import { Activity, Ambulance, Bell, Building2, CheckCircle2, ClipboardList, RefreshCw, XCircle } from 'lucide-react'
import { operationsService } from '../../services/operationsService'
import { OsmOperationsMap } from './OsmOperationsMap'
import { PortalShell } from './PortalShell'
import { ReadOnlyAmbulanceFleetTable } from './ReadOnlyAmbulanceFleetTable'
import { ReadOnlyHospitalNetworkTable } from './ReadOnlyHospitalNetworkTable'
import { ResourceOnboardingTab } from './ResourceOnboardingTab'
import { formatDateTime, formatRelativeAge, getStatusTone } from './portalUtils'

const AVAILABILITY_OPTIONS = ['OPEN', 'LIMITED', 'FULL', 'CLOSED']

export function HospitalPortal({
  user,
  token,
  socketStatus,
  lastSocketEvent,
  onReturnHome,
  onSignOut,
}) {
  const [activeTab, setActiveTab] = useState('incoming')
  const [hospital, setHospital] = useState(null)
  const [networkHospitals, setNetworkHospitals] = useState([])
  const [fleetUnits, setFleetUnits] = useState([])
  const [history, setHistory] = useState([])
  const [incoming, setIncoming] = useState([])
  const [notifications, setNotifications] = useState([])
  const [loading, setLoading] = useState(true)
  const [banner, setBanner] = useState(null)

  const [rejectDrafts, setRejectDrafts] = useState({})
  const [handoverDrafts, setHandoverDrafts] = useState({})
  const [actingId, setActingId] = useState(null)

  const [capForm, setCapForm] = useState({
    general_beds_total: 0,
    general_beds_available: 0,
    icu_beds_total: 0,
    icu_beds_available: 0,
    trauma_capacity_total: 0,
    trauma_capacity_available: 0,
    availability_status: 'OPEN',
    note: '',
  })
  const [savingCap, setSavingCap] = useState(false)

  const loadData = useCallback(async () => {
    if (!token) return
    setLoading(true)
    try {
      const [hospRes, netRes, fleetRes, incRes, notifRes] = await Promise.all([
        operationsService.listHospitals(token, { limit: 10 }),
        operationsService.listApprovedHospitalNetwork(token),
        operationsService.listApprovedFleet(token),
        operationsService.listIncomingHospitalCases(token, { include_completed: true }),
        operationsService.listNotifications(token, { limit: 100 }),
      ])
      const own = (hospRes?.items || [])[0] || null
      setHospital(own)
      setNetworkHospitals(netRes?.items || [])
      setFleetUnits(fleetRes?.items || [])
      if (own) {
        setCapForm((prev) => ({
          general_beds_total: own.general_beds_total ?? 0,
          general_beds_available: own.general_beds_available ?? 0,
          icu_beds_total: own.icu_beds_total ?? 0,
          icu_beds_available: own.icu_beds_available ?? 0,
          trauma_capacity_total: own.trauma_capacity_total ?? 0,
          trauma_capacity_available: own.trauma_capacity_available ?? 0,
          availability_status: own.availability_status === 'UNKNOWN' ? 'OPEN' : own.availability_status,
          note: prev.note || '',
        }))
        const histRes = await operationsService.getHospitalCapacityHistory(token, own.id, { limit: 25 })
        setHistory(histRes?.items || [])
      }
      setIncoming(incRes?.items || [])
      setNotifications(notifRes?.items || [])
    } catch (err) {
      setBanner({ type: 'error', text: err?.message || 'Unable to load hospital portal data.' })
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

  useEffect(() => {
    if (socketStatus === 'connected') return undefined
    const timer = window.setInterval(() => {
      loadData()
    }, 15000)
    return () => window.clearInterval(timer)
  }, [socketStatus, loadData])

  const activeCases = useMemo(
    () => incoming.filter((c) => c.emergency_status !== 'COMPLETED' && c.emergency_status !== 'CANCELLED'),
    [incoming],
  )
  const completedCases = useMemo(
    () => incoming.filter((c) => c.emergency_status === 'COMPLETED' || c.emergency_status === 'CANCELLED'),
    [incoming],
  )

  const mapAmbulances = useMemo(
    () => activeCases.map((c) => c.ambulance).filter(Boolean),
    [activeCases],
  )
  const mapIncidents = useMemo(
    () => activeCases.map((c) => c.incident).filter(Boolean),
    [activeCases],
  )
  const mapRoutes = useMemo(
    () =>
      activeCases
        .filter((c) => Array.isArray(c.route?.leaflet_latlngs) && c.route.leaflet_latlngs.length >= 2)
        .map((c) => ({
          id: `incoming-route-${c.emergency_id}`,
          latlngs: c.route.leaflet_latlngs,
          color: '#6455a6',
          label: `Emergency #${c.emergency_id} (${c.route.distance_km} km)`,
        })),
    [activeCases],
  )

  const handleAccept = async (emId) => {
    setActingId(emId)
    setBanner(null)
    try {
      await operationsService.acceptIncomingPatient(token, emId, {
        notes: (handoverDrafts[emId] || '').trim() || undefined,
      })
      setBanner({ type: 'live', text: `Incoming Emergency #${emId} accepted by hospital.` })
      await loadData()
    } catch (err) {
      setBanner({ type: 'error', text: err?.message || 'Unable to accept patient.' })
    } finally {
      setActingId(null)
    }
  }

  const handleReject = async (emId) => {
    const reason = (rejectDrafts[emId] || '').trim()
    if (reason.length < 3) {
      setBanner({ type: 'error', text: 'Rejection requires a clear reason (at least 3 characters).' })
      return
    }
    setActingId(emId)
    setBanner(null)
    try {
      await operationsService.rejectIncomingPatient(token, emId, { reason })
      setRejectDrafts((prev) => ({ ...prev, [emId]: '' }))
      setBanner({
        type: 'warn',
        text: `Emergency #${emId} rejected. Administrator notified for hospital reassignment.`,
      })
      await loadData()
    } catch (err) {
      setBanner({ type: 'error', text: err?.message || 'Unable to reject patient routing.' })
    } finally {
      setActingId(null)
    }
  }

  const handleHandover = async (emId) => {
    setActingId(emId)
    setBanner(null)
    try {
      await operationsService.confirmHandover(token, emId, {
        notes: (handoverDrafts[emId] || '').trim() || undefined,
      })
      setHandoverDrafts((prev) => ({ ...prev, [emId]: '' }))
      setBanner({
        type: 'live',
        text: `Patient handover confirmed for Emergency #${emId}. Case resolved and ambulance unit released.`,
      })
      await loadData()
    } catch (err) {
      setBanner({ type: 'error', text: err?.message || 'Handover confirmation failed.' })
    } finally {
      setActingId(null)
    }
  }

  const handleSaveCapacity = async (evt) => {
    evt.preventDefault()
    if (!hospital) return
    setSavingCap(true)
    setBanner(null)
    try {
      await operationsService.updateHospitalCapacity(token, hospital.id, {
        general_beds_total: Number(capForm.general_beds_total),
        general_beds_available: Number(capForm.general_beds_available),
        icu_beds_total: Number(capForm.icu_beds_total),
        icu_beds_available: Number(capForm.icu_beds_available),
        trauma_capacity_total: Number(capForm.trauma_capacity_total),
        trauma_capacity_available: Number(capForm.trauma_capacity_available),
        availability_status: capForm.availability_status,
        note: capForm.note.trim() || undefined,
      })
      setCapForm((prev) => ({ ...prev, note: '' }))
      setBanner({ type: 'live', text: 'Live hospital bed & trauma capacity updated.' })
      await loadData()
    } catch (err) {
      setBanner({ type: 'error', text: err?.message || 'Failed to update bed capacity.' })
    } finally {
      setSavingCap(false)
    }
  }

  const navItems = [
    { id: 'incoming', label: 'Incoming Cases', icon: Building2, count: activeCases.length },
    { id: 'capacity', label: 'Bed Capacity', icon: Activity },
    { id: 'network', label: 'Approved Hospital Network', icon: Building2, count: networkHospitals.length },
    { id: 'fleet', label: 'Approved Ambulance Fleet', icon: Ambulance, count: fleetUnits.length },
    { id: 'onboarding', label: 'Registration & Status', icon: ClipboardList },
    { id: 'notifications', label: 'Hospital Alerts', icon: Bell, count: notifications.length },
  ]

  return (
    <PortalShell
      user={user}
      navItems={navItems}
      activeTab={activeTab}
      onSelectTab={setActiveTab}
      title={hospital ? hospital.name : 'Hospital Operations Console'}
      subtitle="Manage incoming emergency cases, explicit patient handover confirmation, and live bed capacity."
      socketStatus={socketStatus}
      onReturnHome={onReturnHome}
      onSignOut={onSignOut}
      topbarActions={
        <div className="portal-actions-row">
          {hospital && (
            <span className={`portal-badge portal-badge--${getStatusTone(hospital.availability_status)}`}>
              {hospital.availability_status} ({hospital.capacity_freshness})
            </span>
          )}
          <button type="button" className="portal-btn-sm" onClick={loadData} disabled={loading}>
            <RefreshCw size={14} />
            Refresh
          </button>
        </div>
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

      {!hospital && !loading && activeTab !== 'onboarding' && (
        <div className="portal-card portal-banner portal-banner--warn">
          <span>
            No hospital record matches your staff account credential or hospital ID. Submit a registration request or
            contact an Administrator.
          </span>
          <button type="button" className="portal-btn-sm" onClick={() => setActiveTab('onboarding')}>
            Open Registration
          </button>
        </div>
      )}

      {activeTab === 'incoming' && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '1.1rem' }}>
          <div className="portal-grid-asymmetric">
            <div style={{ display: 'flex', flexDirection: 'column', gap: '0.9rem' }}>
              {activeCases.length === 0 ? (
                <div className="portal-card portal-empty">No incoming emergency patients assigned right now.</div>
              ) : (
                activeCases.map((item) => (
                  <article key={item.emergency_id} className="portal-card">
                    <div className="portal-card__header">
                      <div>
                        <strong style={{ fontFamily: 'var(--font-display)', fontSize: '1.02rem' }}>
                          Emergency #{item.emergency_id}{' '}
                          {item.incident?.reference_code ? `(${item.incident.reference_code})` : ''}
                        </strong>
                        <div className="portal-muted">
                          {item.incident?.category} • Severity: {item.incident?.severity}
                        </div>
                      </div>
                      <div className="portal-actions-row">
                        <span
                          className={`portal-badge portal-badge--${getStatusTone(item.hospital_acceptance_status)}`}
                        >
                          {item.hospital_acceptance_status}
                        </span>
                        <span className={`portal-badge portal-badge--${getStatusTone(item.emergency_status)}`}>
                          {item.emergency_status}
                        </span>
                      </div>
                    </div>

                    <p style={{ margin: '0 0 0.5rem' }}>{item.incident?.description}</p>
                    <div className="portal-muted" style={{ marginBottom: '0.65rem' }}>
                      Assigned Unit:{' '}
                      <strong>
                        {item.ambulance?.ambulance_code || item.ambulance?.registration_number || 'None'}
                      </strong>{' '}
                      ({item.ambulance?.vehicle_type} • Status: <strong>{item.ambulance?.status}</strong>)
                      {item.route
                        ? ` • ${item.route.distance_km} km, ~${item.route.estimated_duration_minutes} min (Estimated)`
                        : ''}
                    </div>

                    <div className="portal-field" style={{ marginBottom: '0.65rem' }}>
                      <label>Clinical Acceptance / Handover Notes</label>
                      <input
                        className="portal-input"
                        value={handoverDrafts[item.emergency_id] || ''}
                        onChange={(e) =>
                          setHandoverDrafts((prev) => ({ ...prev, [item.emergency_id]: e.target.value }))
                        }
                        placeholder="e.g. Trauma bay 2 ready, attending surgeon notified..."
                      />
                    </div>

                    {item.hospital_acceptance_status === 'PENDING_ACCEPTANCE' && (
                      <div style={{ display: 'flex', flexDirection: 'column', gap: '0.65rem' }}>
                        <div className="portal-actions-row">
                          <button
                            type="button"
                            className="portal-btn-sm portal-btn-sm--live"
                            disabled={actingId === item.emergency_id}
                            onClick={() => handleAccept(item.emergency_id)}
                          >
                            <CheckCircle2 size={14} />
                            Accept Incoming Patient
                          </button>
                        </div>

                        <div
                          className="portal-card portal-card--compact"
                          style={{ background: 'var(--bg-surface-soft)' }}
                        >
                          <div className="portal-field" style={{ marginBottom: '0.5rem' }}>
                            <label>Rejection Reason (mandatory if unable to intake)</label>
                            <input
                              className="portal-input"
                              value={rejectDrafts[item.emergency_id] || ''}
                              onChange={(e) =>
                                setRejectDrafts((prev) => ({ ...prev, [item.emergency_id]: e.target.value }))
                              }
                              placeholder="e.g. Trauma bay full — requires diversion to partner hospital"
                            />
                          </div>
                          <button
                            type="button"
                            className="portal-btn-sm portal-btn-sm--primary"
                            disabled={actingId === item.emergency_id}
                            onClick={() => handleReject(item.emergency_id)}
                          >
                            <XCircle size={14} />
                            Reject & Request Admin Re-routing
                          </button>
                        </div>
                      </div>
                    )}

                    {item.hospital_acceptance_status === 'ACCEPTED' && (
                      <div className="portal-actions-row" style={{ justifyContent: 'space-between' }}>
                        <button
                          type="button"
                          className="portal-btn-sm portal-btn-sm--live"
                          disabled={actingId === item.emergency_id || !item.handover_ready}
                          onClick={() => handleHandover(item.emergency_id)}
                        >
                          <CheckCircle2 size={14} />
                          Confirm Patient Handover
                        </button>
                        {!item.handover_ready && (
                          <span className="portal-muted">
                            Awaiting unit AT_HOSPITAL arrival (current: {item.ambulance?.status}).
                          </span>
                        )}
                      </div>
                    )}
                  </article>
                ))
              )}
            </div>

            <div className="portal-card">
              <div className="portal-card__header">
                <h2 className="portal-card__title">Incoming Unit Map</h2>
              </div>
              <OsmOperationsMap
                height={360}
                focusPoint={hospital}
                hospitals={hospital ? [hospital] : []}
                ambulances={mapAmbulances}
                incidents={mapIncidents}
                routes={mapRoutes}
              />
            </div>
          </div>

          <div className="portal-card">
            <div className="portal-card__header">
              <h2 className="portal-card__title">Completed & Past Handovers ({completedCases.length})</h2>
            </div>
            {completedCases.length === 0 ? (
              <div className="portal-empty">No completed hospital handovers yet.</div>
            ) : (
              <div className="portal-table-wrap">
                <table className="portal-table">
                  <thead>
                    <tr>
                      <th>Emergency</th>
                      <th>Incident</th>
                      <th>Unit</th>
                      <th>Outcome</th>
                      <th>Handover Timestamp</th>
                      <th>Notes</th>
                    </tr>
                  </thead>
                  <tbody>
                    {completedCases.map((c) => (
                      <tr key={c.emergency_id}>
                        <td>#{c.emergency_id}</td>
                        <td>{c.incident?.reference_code || '—'}</td>
                        <td>{c.ambulance?.ambulance_code || c.ambulance?.registration_number || '—'}</td>
                        <td>
                          <span className={`portal-badge portal-badge--${getStatusTone(c.hospital_acceptance_status)}`}>
                            {c.hospital_acceptance_status}
                          </span>
                        </td>
                        <td>{formatDateTime(c.handover_at)}</td>
                        <td>{c.handover_notes || '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}

      {activeTab === 'capacity' && hospital && (
        <div className="portal-grid-2">
          <form className="portal-card" onSubmit={handleSaveCapacity}>
            <div className="portal-card__header">
              <h2 className="portal-card__title">Update Live Bed & Trauma Capacity</h2>
              <span className={`portal-badge portal-badge--${getStatusTone(hospital.capacity_freshness)}`}>
                {hospital.capacity_freshness} ({formatRelativeAge(hospital.capacity_age_seconds, hospital.capacity_updated_at)})
              </span>
            </div>

            {hospital.approval_status !== 'APPROVED' && (
              <div className="portal-banner portal-banner--error" style={{ marginBottom: '0.85rem' }}>
                <span>
                  Hospital approval status is <strong>{hospital.approval_status}</strong>. Live operational capacity
                  cannot be published until an Administrator explicitly approves this hospital.
                </span>
              </div>
            )}

            {hospital.is_capacity_stale && (
              <div className="portal-banner portal-banner--warn" style={{ marginBottom: '0.85rem' }}>
                <span>
                  Capacity status is {hospital.capacity_freshness}. Dispatch recommendations do not treat stale counts as
                  confirmed live availability until refreshed.
                </span>
              </div>
            )}

            <div className="portal-form-grid">
              <div className="portal-field">
                <label htmlFor="cap-gen-avail">General Beds Available</label>
                <input
                  id="cap-gen-avail"
                  className="portal-input"
                  type="number"
                  min={0}
                  value={capForm.general_beds_available}
                  onChange={(e) => setCapForm({ ...capForm, general_beds_available: e.target.value })}
                />
              </div>
              <div className="portal-field">
                <label htmlFor="cap-gen-tot">General Beds Total</label>
                <input
                  id="cap-gen-tot"
                  className="portal-input"
                  type="number"
                  min={0}
                  value={capForm.general_beds_total}
                  onChange={(e) => setCapForm({ ...capForm, general_beds_total: e.target.value })}
                />
              </div>
              <div className="portal-field">
                <label htmlFor="cap-icu-avail">ICU Beds Available</label>
                <input
                  id="cap-icu-avail"
                  className="portal-input"
                  type="number"
                  min={0}
                  value={capForm.icu_beds_available}
                  onChange={(e) => setCapForm({ ...capForm, icu_beds_available: e.target.value })}
                />
              </div>
              <div className="portal-field">
                <label htmlFor="cap-icu-tot">ICU Beds Total</label>
                <input
                  id="cap-icu-tot"
                  className="portal-input"
                  type="number"
                  min={0}
                  value={capForm.icu_beds_total}
                  onChange={(e) => setCapForm({ ...capForm, icu_beds_total: e.target.value })}
                />
              </div>
              <div className="portal-field">
                <label htmlFor="cap-tr-avail">Trauma Capacity Available</label>
                <input
                  id="cap-tr-avail"
                  className="portal-input"
                  type="number"
                  min={0}
                  value={capForm.trauma_capacity_available}
                  onChange={(e) => setCapForm({ ...capForm, trauma_capacity_available: e.target.value })}
                />
              </div>
              <div className="portal-field">
                <label htmlFor="cap-tr-tot">Trauma Capacity Total</label>
                <input
                  id="cap-tr-tot"
                  className="portal-input"
                  type="number"
                  min={0}
                  value={capForm.trauma_capacity_total}
                  onChange={(e) => setCapForm({ ...capForm, trauma_capacity_total: e.target.value })}
                />
              </div>
              <div className="portal-field">
                <label htmlFor="cap-status">Availability Status</label>
                <select
                  id="cap-status"
                  className="portal-select"
                  value={capForm.availability_status}
                  onChange={(e) => setCapForm({ ...capForm, availability_status: e.target.value })}
                >
                  {AVAILABILITY_OPTIONS.map((opt) => (
                    <option key={opt} value={opt}>
                      {opt}
                    </option>
                  ))}
                </select>
              </div>
              <div className="portal-field">
                <label htmlFor="cap-note">Shift Update Note</label>
                <input
                  id="cap-note"
                  className="portal-input"
                  value={capForm.note}
                  onChange={(e) => setCapForm({ ...capForm, note: e.target.value })}
                  placeholder="Optional clinical shift note"
                />
              </div>
            </div>

            <div style={{ marginTop: '1rem' }}>
              <button
                type="submit"
                className="portal-btn-sm portal-btn-sm--primary"
                disabled={savingCap || hospital.approval_status !== 'APPROVED' || !hospital.is_active}
              >
                {savingCap ? 'Saving...' : 'Publish Confirmed Capacity'}
              </button>
            </div>
          </form>

          <div className="portal-card">
            <div className="portal-card__header">
              <h2 className="portal-card__title">Capacity Audit Snapshots</h2>
            </div>
            {history.length === 0 ? (
              <div className="portal-empty">No capacity snapshots recorded yet.</div>
            ) : (
              <div className="portal-table-wrap">
                <table className="portal-table">
                  <thead>
                    <tr>
                      <th>Recorded</th>
                      <th>Status</th>
                      <th>Gen</th>
                      <th>ICU</th>
                      <th>Trauma</th>
                      <th>Note</th>
                    </tr>
                  </thead>
                  <tbody>
                    {history.map((h) => (
                      <tr key={h.id}>
                        <td>{formatDateTime(h.recorded_at)}</td>
                        <td>
                          <span className={`portal-badge portal-badge--${getStatusTone(h.availability_status)}`}>
                            {h.availability_status}
                          </span>
                        </td>
                        <td>
                          {h.general_beds_available}/{h.general_beds_total}
                        </td>
                        <td>
                          {h.icu_beds_available}/{h.icu_beds_total}
                        </td>
                        <td>
                          {h.trauma_capacity_available}/{h.trauma_capacity_total}
                        </td>
                        <td>{h.note || '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}

      {activeTab === 'network' && (
        <ReadOnlyHospitalNetworkTable
          hospitals={networkHospitals}
          loading={loading}
          error={banner?.type === 'error' ? banner.text : ''}
          emptyMessage="No administrator-approved hospitals are currently registered."
        />
      )}

      {activeTab === 'fleet' && (
        <ReadOnlyAmbulanceFleetTable
          units={fleetUnits}
          emptyMessage="No administrator-approved ambulances are currently registered."
        />
      )}

      {activeTab === 'onboarding' && (
        <ResourceOnboardingTab
          resourceType="HOSPITAL"
          token={token}
          existingResource={hospital}
          onReload={loadData}
          onBanner={setBanner}
        />
      )}

      {activeTab === 'notifications' && (
        <div className="portal-card">
          <div className="portal-card__header">
            <h2 className="portal-card__title">Hospital Notifications</h2>
          </div>
          {notifications.length === 0 ? (
            <div className="portal-empty">No notifications recorded for your hospital yet.</div>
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
