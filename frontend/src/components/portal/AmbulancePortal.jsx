import { useCallback, useEffect, useMemo, useState } from 'react'
import { Ambulance, Bell, Building2, ClipboardList, LocateFixed, Navigation, RefreshCw } from 'lucide-react'
import { operationsService } from '../../services/operationsService'
import { OsmOperationsMap } from './OsmOperationsMap'
import { PortalShell } from './PortalShell'
import { ReadOnlyAmbulanceFleetTable } from './ReadOnlyAmbulanceFleetTable'
import { ReadOnlyHospitalNetworkTable } from './ReadOnlyHospitalNetworkTable'
import { ResourceOnboardingTab } from './ResourceOnboardingTab'
import { formatDateTime, formatRelativeAge, getStatusTone } from './portalUtils'

const NEXT_MISSION_STEP = {
  ASSIGNED: { next: 'EN_ROUTE', label: 'Start En Route' },
  EN_ROUTE: { next: 'AT_SCENE', label: 'Arrive At Scene' },
  AT_SCENE: { next: 'TRANSPORTING', label: 'Begin Transport to Hospital' },
  TRANSPORTING: { next: 'AT_HOSPITAL', label: 'Mark Arrived At Hospital' },
}

export function AmbulancePortal({
  user,
  token,
  socketStatus,
  lastSocketEvent,
  onReturnHome,
  onSignOut,
}) {
  const [activeTab, setActiveTab] = useState('mission')
  const [unit, setUnit] = useState(null)
  const [fleetUnits, setFleetUnits] = useState([])
  const [networkHospitals, setNetworkHospitals] = useState([])
  const [missions, setMissions] = useState([])
  const [notifications, setNotifications] = useState([])
  const [loading, setLoading] = useState(true)
  const [banner, setBanner] = useState(null)

  const [missionNote, setMissionNote] = useState('')
  const [updatingStatus, setUpdatingStatus] = useState(false)
  const [gpsLat, setGpsLat] = useState('')
  const [gpsLon, setGpsLon] = useState('')
  const [updatingGps, setUpdatingGps] = useState(false)

  const loadData = useCallback(async () => {
    if (!token) return
    setLoading(true)
    try {
      const [fleetRes, dirRes, netRes, missionRes, notifRes] = await Promise.all([
        operationsService.listAmbulances(token, { limit: 10 }),
        operationsService.listApprovedFleet(token),
        operationsService.listApprovedHospitalNetwork(token),
        operationsService.listMyAmbulanceMissions(token, { include_completed: true }),
        operationsService.listNotifications(token, { limit: 100 }),
      ])
      const myUnit = (fleetRes?.items || [])[0] || null
      setUnit(myUnit)
      setFleetUnits((dirRes?.items || []).filter((a) => !a.is_own_unit))
      setNetworkHospitals(netRes?.items || [])
      if (myUnit) {
        setGpsLat((prev) => (prev === '' ? String(myUnit.latitude) : prev))
        setGpsLon((prev) => (prev === '' ? String(myUnit.longitude) : prev))
      }
      setMissions(missionRes?.items || [])
      setNotifications(notifRes?.items || [])
    } catch (err) {
      setBanner({ type: 'error', text: err?.message || 'Unable to load ambulance unit data.' })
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

  const activeMission = useMemo(
    () => missions.find((m) => m.emergency_status !== 'COMPLETED' && m.emergency_status !== 'CANCELLED') || null,
    [missions],
  )

  const mapRoutes = useMemo(() => {
    if (!activeMission?.route?.route_geometry) return []
    const geom = activeMission.route.route_geometry
    const out = []
    if (Array.isArray(geom?.leg_to_scene?.leaflet_latlngs) && geom.leg_to_scene.leaflet_latlngs.length >= 2) {
      out.push({
        id: 'leg-to-scene',
        latlngs: geom.leg_to_scene.leaflet_latlngs,
        color: '#d64555',
        dashArray: '8 6',
        label: `Unit -> Scene (${geom.leg_to_scene.distance_km} km, ~${geom.leg_to_scene.estimated_duration_minutes} min est.)`,
      })
    }
    if (Array.isArray(geom?.leg_to_hospital?.leaflet_latlngs) && geom.leg_to_hospital.leaflet_latlngs.length >= 2) {
      out.push({
        id: 'leg-to-hospital',
        latlngs: geom.leg_to_hospital.leaflet_latlngs,
        color: '#6455a6',
        label: `Scene -> Hospital (${geom.leg_to_hospital.distance_km} km, ~${geom.leg_to_hospital.estimated_duration_minutes} min est.)`,
      })
    }
    if (out.length === 0 && Array.isArray(activeMission.route.leaflet_latlngs)) {
      out.push({
        id: 'full-route',
        latlngs: activeMission.route.leaflet_latlngs,
        color: '#6455a6',
        label: `OSM Route (${activeMission.route.distance_km} km)`,
      })
    }
    return out
  }, [activeMission])

  const handleTransitionStatus = async (nextStatus) => {
    if (!unit) return
    setUpdatingStatus(true)
    setBanner(null)
    try {
      await operationsService.updateAmbulanceStatus(token, unit.id, {
        status: nextStatus,
        notes: missionNote.trim() || undefined,
      })
      setMissionNote('')
      setBanner({ type: 'live', text: `Unit status transitioned to ${nextStatus}.` })
      await loadData()
    } catch (err) {
      setBanner({ type: 'error', text: err?.message || 'Status transition failed.' })
    } finally {
      setUpdatingStatus(false)
    }
  }

  const handleUpdateGps = async (evt) => {
    evt.preventDefault()
    if (!unit) return
    const latNum = Number(gpsLat)
    const lonNum = Number(gpsLon)
    if (!Number.isFinite(latNum) || !Number.isFinite(lonNum)) {
      setBanner({ type: 'error', text: 'Enter valid finite latitude and longitude.' })
      return
    }
    setUpdatingGps(true)
    setBanner(null)
    try {
      await operationsService.updateAmbulanceLocation(token, unit.id, {
        latitude: latNum,
        longitude: lonNum,
      })
      setBanner({ type: 'live', text: 'Timestamped GPS location recorded.' })
      await loadData()
    } catch (err) {
      setBanner({ type: 'error', text: err?.message || 'Failed to update unit GPS.' })
    } finally {
      setUpdatingGps(false)
    }
  }

  const handleBrowserGps = () => {
    if (!navigator?.geolocation) {
      setBanner({ type: 'error', text: 'Geolocation unavailable in this browser.' })
      return
    }
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        setGpsLat(pos.coords.latitude.toFixed(6))
        setGpsLon(pos.coords.longitude.toFixed(6))
      },
      (err) => {
        setBanner({ type: 'warn', text: `GPS permission error: ${err.message}` })
      },
    )
  }

  const nextStep = unit ? NEXT_MISSION_STEP[unit.status] : null

  const navItems = [
    { id: 'mission', label: 'Active Mission', icon: Navigation, count: activeMission ? 1 : 0 },
    { id: 'unit', label: 'Unit Status & GPS', icon: Ambulance },
    { id: 'fleet', label: 'Approved Ambulance Fleet', icon: Ambulance, count: fleetUnits.length },
    { id: 'network', label: 'Approved Hospital Network', icon: Building2, count: networkHospitals.length },
    { id: 'onboarding', label: 'Registration & Status', icon: ClipboardList },
    { id: 'notifications', label: 'Alerts', icon: Bell, count: notifications.length },
  ]

  return (
    <PortalShell
      user={user}
      navItems={navItems}
      activeTab={activeTab}
      onSelectTab={setActiveTab}
      title={unit ? `Ambulance Unit ${unit.ambulance_code || unit.registration_number}` : 'Ambulance Crew Console'}
      subtitle="Manage assigned emergency responses, view OSM road-network routes, and report real unit GPS."
      socketStatus={socketStatus}
      onReturnHome={onReturnHome}
      onSignOut={onSignOut}
      topbarActions={
        <div className="portal-actions-row">
          {unit && (
            <span className={`portal-badge portal-badge--${getStatusTone(unit.status)}`}>{unit.status_label}</span>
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

      {!unit && !loading && activeTab !== 'onboarding' && (
        <div className="portal-card portal-banner portal-banner--warn">
          <span>
            No ambulance unit is currently bound to this staff account. Submit a unit registration request or ask an
            Administrator to assign a unit.
          </span>
          <button type="button" className="portal-btn-sm" onClick={() => setActiveTab('onboarding')}>
            Open Registration
          </button>
        </div>
      )}

      {activeTab === 'mission' && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '1.1rem' }}>
          {activeMission ? (
            <div className="portal-grid-asymmetric">
              <div className="portal-card">
                <div className="portal-card__header">
                  <div>
                    <h2 className="portal-card__title">
                      Emergency #{activeMission.emergency_id}{' '}
                      {activeMission.incident?.reference_code ? `(${activeMission.incident.reference_code})` : ''}
                    </h2>
                    <div className="portal-muted" style={{ marginTop: '0.2rem' }}>
                      {activeMission.incident?.category} • Severity: {activeMission.incident?.severity}
                    </div>
                  </div>
                  <span className={`portal-badge portal-badge--${getStatusTone(activeMission.emergency_status)}`}>
                    {activeMission.emergency_status}
                  </span>
                </div>

                <p style={{ margin: '0 0 0.75rem' }}>{activeMission.incident?.description}</p>
                <div className="portal-muted" style={{ marginBottom: '0.8rem' }}>
                  Scene Coordinates: {activeMission.incident?.latitude}, {activeMission.incident?.longitude}
                  {activeMission.incident?.address_label ? ` — ${activeMission.incident.address_label}` : ''}
                </div>

                <div
                  className="portal-card portal-card--compact"
                  style={{ background: 'var(--bg-surface-soft)', marginBottom: '0.9rem' }}
                >
                  <div className="portal-actions-row" style={{ justifyContent: 'space-between' }}>
                    <strong>
                      Destination Hospital:{' '}
                      {activeMission.hospital ? activeMission.hospital.name : 'Pending Re-routing'}
                    </strong>
                    <span
                      className={`portal-badge portal-badge--${getStatusTone(activeMission.hospital_acceptance_status)}`}
                    >
                      {activeMission.hospital_acceptance_status}
                    </span>
                  </div>
                  {activeMission.hospital_acceptance_notes && (
                    <div className="portal-muted" style={{ marginTop: '0.3rem' }}>
                      Hospital Note: {activeMission.hospital_acceptance_notes}
                    </div>
                  )}
                </div>

                {activeMission.route ? (
                  <div
                    className="portal-card portal-card--compact"
                    style={{ background: 'var(--bg-surface-soft)', marginBottom: '0.9rem' }}
                  >
                    <strong>OSM Road Route ({activeMission.route.source})</strong>
                    <div style={{ marginTop: '0.35rem', fontSize: '0.9rem' }}>
                      Road Distance: <strong>{activeMission.route.distance_km} km</strong> • Estimated Travel Time:{' '}
                      <strong>~{activeMission.route.estimated_duration_minutes} min</strong>
                    </div>
                    <div className="portal-muted" style={{ marginTop: '0.2rem' }}>
                      {activeMission.route.route_geometry?.eta_label ||
                        'Estimated travel time (live traffic unavailable)'}
                    </div>
                  </div>
                ) : (
                  <div className="portal-banner portal-banner--warn" style={{ marginBottom: '0.9rem' }}>
                    <span>No persisted OSM route geometry available for this legacy assignment.</span>
                  </div>
                )}

                {unit?.status === 'AT_HOSPITAL' ? (
                  <div className="portal-banner portal-banner--warn">
                    <span>
                      Unit marked AT_HOSPITAL. Awaiting explicit handover confirmation by destination Hospital Staff before
                      returning to AVAILABLE.
                    </span>
                  </div>
                ) : nextStep ? (
                  <div>
                    <div className="portal-field" style={{ marginBottom: '0.6rem' }}>
                      <label htmlFor="amb-mission-note">Transition Note (optional)</label>
                      <input
                        id="amb-mission-note"
                        className="portal-input"
                        value={missionNote}
                        onChange={(e) => setMissionNote(e.target.value)}
                        placeholder="e.g. Left base, vitals stable, entering hospital ER bay..."
                      />
                    </div>
                    <button
                      type="button"
                      className="portal-btn-sm portal-btn-sm--primary"
                      disabled={updatingStatus}
                      onClick={() => handleTransitionStatus(nextStep.next)}
                    >
                      {updatingStatus ? 'Updating...' : nextStep.label}
                    </button>
                  </div>
                ) : null}
              </div>

              <div className="portal-card">
                <div className="portal-card__header">
                  <h2 className="portal-card__title">OSM Road-Network Route Map</h2>
                </div>
                <OsmOperationsMap
                  height={400}
                  focusPoint={activeMission.incident}
                  incidents={activeMission.incident ? [activeMission.incident] : []}
                  ambulances={unit ? [unit] : []}
                  hospitals={activeMission.hospital ? [activeMission.hospital] : []}
                  routes={mapRoutes}
                />
              </div>
            </div>
          ) : (
            <div className="portal-card portal-empty">
              No active emergency assignment for your unit right now.
            </div>
          )}

          <div className="portal-card">
            <div className="portal-card__header">
              <h2 className="portal-card__title">Unit Mission History ({missions.length})</h2>
            </div>
            {missions.length === 0 ? (
              <div className="portal-empty">No past or active missions recorded.</div>
            ) : (
              <div className="portal-table-wrap">
                <table className="portal-table">
                  <thead>
                    <tr>
                      <th>Emergency</th>
                      <th>Incident</th>
                      <th>Hospital</th>
                      <th>Acceptance</th>
                      <th>Status</th>
                      <th>Handover At</th>
                    </tr>
                  </thead>
                  <tbody>
                    {missions.map((m) => (
                      <tr key={m.emergency_id}>
                        <td>#{m.emergency_id}</td>
                        <td>{m.incident?.reference_code || 'Telemetry Event'}</td>
                        <td>{m.hospital?.name || 'Unassigned'}</td>
                        <td>{m.hospital_acceptance_status}</td>
                        <td>
                          <span className={`portal-badge portal-badge--${getStatusTone(m.emergency_status)}`}>
                            {m.emergency_status}
                          </span>
                        </td>
                        <td>{formatDateTime(m.handover_at)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}

      {activeTab === 'unit' && unit && (
        <div className="portal-grid-2">
          <div className="portal-card">
            <div className="portal-card__header">
              <h2 className="portal-card__title">Unit Operational Readiness</h2>
              <span className={`portal-badge portal-badge--${getStatusTone(unit.approval_status)}`}>
                {unit.approval_status}
              </span>
            </div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: '0.5rem', marginBottom: '1rem' }}>
              <div>Registration: <strong>{unit.registration_number}</strong></div>
              <div>Type: <strong>{unit.vehicle_type}</strong></div>
              <div>
                Operational Status:{' '}
                <span className={`portal-badge portal-badge--${getStatusTone(unit.status)}`}>{unit.status_label}</span>
              </div>
              <div>
                Location Freshness:{' '}
                <span className={`portal-badge portal-badge--${getStatusTone(unit.location_freshness)}`}>
                  {unit.location_freshness} ({formatRelativeAge(unit.location_age_seconds, unit.last_location_at)})
                </span>
              </div>
            </div>

            {unit.active_assignment ? (
              <div className="portal-banner portal-banner--warn">
                <span>Standby/Hold toggles are disabled while assigned to Emergency #{unit.active_assignment.emergency_id}.</span>
              </div>
            ) : (
              <div className="portal-actions-row">
                <button
                  type="button"
                  className="portal-btn-sm portal-btn-sm--live"
                  disabled={updatingStatus || unit.status === 'AVAILABLE' || unit.approval_status !== 'APPROVED'}
                  onClick={() => handleTransitionStatus('AVAILABLE')}
                >
                  Mark Available
                </button>
                <button
                  type="button"
                  className="portal-btn-sm"
                  disabled={updatingStatus || unit.status === 'ON_HOLD'}
                  onClick={() => handleTransitionStatus('ON_HOLD')}
                >
                  Place On Hold
                </button>
              </div>
            )}
          </div>

          <form className="portal-card" onSubmit={handleUpdateGps}>
            <div className="portal-card__header">
              <h2 className="portal-card__title">Report Timestamped Unit GPS</h2>
              <button type="button" className="portal-btn-sm" onClick={handleBrowserGps}>
                <LocateFixed size={14} />
                Device GPS
              </button>
            </div>
            <div className="portal-form-grid">
              <div className="portal-field">
                <label htmlFor="amb-lat">Latitude</label>
                <input
                  id="amb-lat"
                  className="portal-input"
                  type="number"
                  step="any"
                  value={gpsLat}
                  onChange={(e) => setGpsLat(e.target.value)}
                  required
                />
              </div>
              <div className="portal-field">
                <label htmlFor="amb-lon">Longitude</label>
                <input
                  id="amb-lon"
                  className="portal-input"
                  type="number"
                  step="any"
                  value={gpsLon}
                  onChange={(e) => setGpsLon(e.target.value)}
                  required
                />
              </div>
            </div>
            <div style={{ marginTop: '0.9rem' }}>
              <button type="submit" className="portal-btn-sm portal-btn-sm--lavender" disabled={updatingGps}>
                {updatingGps ? 'Updating...' : 'Update GPS Coordinates'}
              </button>
            </div>
          </form>
        </div>
      )}

      {activeTab === 'fleet' && <ReadOnlyAmbulanceFleetTable units={fleetUnits} />}

      {activeTab === 'network' && (
        <ReadOnlyHospitalNetworkTable
          hospitals={networkHospitals}
          emptyMessage="No administrator-approved hospitals are currently registered."
        />
      )}

      {activeTab === 'onboarding' && (
        <ResourceOnboardingTab
          resourceType="AMBULANCE"
          token={token}
          existingResource={unit}
          onReload={loadData}
          onBanner={setBanner}
        />
      )}

      {activeTab === 'notifications' && (
        <div className="portal-card">
          <div className="portal-card__header">
            <h2 className="portal-card__title">Unit Dispatch & Handover Alerts</h2>
          </div>
          {notifications.length === 0 ? (
            <div className="portal-empty">No unit notifications recorded yet.</div>
          ) : (
            <div className="portal-table-wrap">
              <table className="portal-table">
                <thead>
                  <tr>
                    <th>Timestamp</th>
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
