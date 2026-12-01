import { useEffect, useMemo, useState } from 'react'
import { CheckCircle2, Play, RefreshCw } from 'lucide-react'
import { operationsService } from '../../../services/operationsService'
import { OsmOperationsMap } from '../OsmOperationsMap'
import { getStatusTone } from '../portalUtils'

export function AdminDispatchPanel({
  token,
  incidents,
  ambulances,
  hospitals,
  missions,
  initialIncidentId,
  onReload,
  onBanner,
}) {
  const dispatchableIncidents = useMemo(
    () => incidents.filter((i) => i.status === 'DISPATCH_APPROVED'),
    [incidents],
  )
  const rejectedHospitalCases = useMemo(
    () =>
      missions.filter(
        (m) =>
          m.hospital_acceptance_status === 'REJECTED' &&
          m.emergency_status !== 'COMPLETED' &&
          m.emergency_status !== 'CANCELLED',
      ),
    [missions],
  )

  const [selectedIncidentId, setSelectedIncidentId] = useState('')
  const [optimization, setOptimization] = useState('DISTANCE')
  const [simResult, setSimResult] = useState(null)
  const [simulating, setSimulating] = useState(false)

  const [selectedAmbId, setSelectedAmbId] = useState('')
  const [selectedHospId, setSelectedHospId] = useState('')
  const [dispatchNote, setDispatchNote] = useState('')
  const [executing, setExecuting] = useState(false)

  const [routingStatus, setRoutingStatus] = useState(null)
  const [rerouteTarget, setRerouteTarget] = useState({})

  useEffect(() => {
    if (initialIncidentId) {
      setSelectedIncidentId(String(initialIncidentId))
    } else if (!selectedIncidentId && dispatchableIncidents.length > 0) {
      setSelectedIncidentId(String(dispatchableIncidents[0].id))
    }
  }, [initialIncidentId, dispatchableIncidents, selectedIncidentId])

  useEffect(() => {
    if (!token) return
    operationsService
      .getRoutingStatus(token)
      .then((res) => setRoutingStatus(res))
      .catch(() => {})
  }, [token])

  const handleSimulate = async () => {
    if (!selectedIncidentId) {
      onBanner({ type: 'error', text: 'Select a DISPATCH_APPROVED incident first.' })
      return
    }
    setSimulating(true)
    try {
      const res = await operationsService.simulateDispatch(token, {
        incident_id: Number(selectedIncidentId),
        optimization,
      })
      setSimResult(res)
      const topAmb = res.recommended_ambulances?.[0]
      const topHosp = res.recommended_hospitals?.[0]
      setSelectedAmbId(topAmb ? String(topAmb.ambulance_id) : '')
      setSelectedHospId(topHosp ? String(topHosp.hospital_id) : '')
      onBanner({
        type: 'live',
        text: 'Non-mutating dispatch simulation completed (zero database mutations performed).',
      })
    } catch (err) {
      onBanner({ type: 'error', text: err?.message || 'Dispatch simulation failed.' })
    } finally {
      setSimulating(false)
    }
  }

  const handleApproveDispatch = async (evt) => {
    evt.preventDefault()
    if (!selectedIncidentId || !selectedAmbId) {
      onBanner({ type: 'error', text: 'Select an incident and an eligible ambulance unit.' })
      return
    }
    setExecuting(true)
    try {
      const res = await operationsService.approveAndExecuteDispatch(token, {
        incident_id: Number(selectedIncidentId),
        ambulance_id: Number(selectedAmbId),
        hospital_id: selectedHospId ? Number(selectedHospId) : null,
        optimization,
        notes: dispatchNote.trim() || undefined,
      })
      setSimResult(null)
      setDispatchNote('')
      onBanner({
        type: 'live',
        text: `Explicit dispatch executed for Emergency #${res.assignment?.emergency_id}. OSM route persisted.`,
      })
      await onReload()
    } catch (err) {
      onBanner({ type: 'error', text: err?.message || 'Dispatch execution failed.' })
    } finally {
      setExecuting(false)
    }
  }

  const handleRerouteHospital = async (emergencyId) => {
    const targetHospId = rerouteTarget[emergencyId]
    if (!targetHospId) {
      onBanner({ type: 'error', text: 'Choose a destination hospital first.' })
      return
    }
    setExecuting(true)
    try {
      await operationsService.rerouteEmergencyHospital(token, emergencyId, Number(targetHospId))
      onBanner({ type: 'live', text: `Emergency #${emergencyId} re-routed to new destination hospital.` })
      await onReload()
    } catch (err) {
      onBanner({ type: 'error', text: err?.message || 'Re-routing failed.' })
    } finally {
      setExecuting(false)
    }
  }

  const mapRoutes = useMemo(() => {
    if (!simResult) return []
    const lines = []
    const chosenAmb = simResult.recommended_ambulances?.find((a) => String(a.ambulance_id) === String(selectedAmbId))
    const chosenHosp = simResult.recommended_hospitals?.find((h) => String(h.hospital_id) === String(selectedHospId))
    if (chosenAmb?.leaflet_latlngs?.length >= 2) {
      lines.push({
        id: 'sim-leg-amb',
        latlngs: chosenAmb.leaflet_latlngs,
        color: '#d64555',
        dashArray: '7 5',
        label: `Unit ${chosenAmb.ambulance_code || chosenAmb.registration_number} -> Scene (${chosenAmb.road_distance_km} km, ~${chosenAmb.estimated_duration_minutes}m est.)`,
      })
    }
    if (chosenHosp?.leaflet_latlngs?.length >= 2) {
      lines.push({
        id: 'sim-leg-hosp',
        latlngs: chosenHosp.leaflet_latlngs,
        color: '#6455a6',
        label: `Scene -> ${chosenHosp.name} (${chosenHosp.road_distance_km} km, ~${chosenHosp.estimated_duration_minutes}m est.)`,
      })
    }
    return lines
  }, [simResult, selectedAmbId, selectedHospId])

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '1.15rem' }}>
      {rejectedHospitalCases.length > 0 && (
        <div className="portal-card" style={{ borderColor: 'rgba(185, 28, 28, 0.35)' }}>
          <div className="portal-card__header">
            <h2 className="portal-card__title">Hospitals Requiring Re-routing ({rejectedHospitalCases.length})</h2>
          </div>
          {rejectedHospitalCases.map((c) => (
            <div
              key={c.emergency_id}
              className="portal-banner portal-banner--error"
              style={{ marginBottom: '0.55rem', flexWrap: 'wrap' }}
            >
              <div>
                <strong>Emergency #{c.emergency_id}</strong> ({c.incident?.reference_code}): {c.hospital_acceptance_notes}
              </div>
              <div className="portal-actions-row">
                <select
                  className="portal-select"
                  style={{ width: 'auto' }}
                  value={rerouteTarget[c.emergency_id] || ''}
                  onChange={(e) => setRerouteTarget({ ...rerouteTarget, [c.emergency_id]: e.target.value })}
                >
                  <option value="">Select Approved Hospital...</option>
                  {hospitals
                    .filter((h) => h.is_active && h.approval_status === 'APPROVED' && h.availability_status !== 'CLOSED')
                    .map((h) => (
                      <option key={h.id} value={h.id}>
                        {h.name} ({h.availability_status}, {h.capacity_freshness})
                      </option>
                    ))}
                </select>
                <button
                  type="button"
                  className="portal-btn-sm portal-btn-sm--primary"
                  disabled={executing}
                  onClick={() => handleRerouteHospital(c.emergency_id)}
                >
                  Reassign Hospital
                </button>
              </div>
            </div>
          ))}
        </div>
      )}

      <div className="portal-card">
        <div className="portal-card__header">
          <div>
            <h2 className="portal-card__title">Non-Mutating OSM Dispatch Simulator & Explicit Approval</h2>
            <div className="portal-muted">
              Simulating evaluates OpenStreetMap Dijkstra routes & eligibility without modifying database records. Actual
              dispatch only executes upon explicit selection and confirmation below.
            </div>
          </div>
          {routingStatus && (
            <div className="portal-actions-row">
              <span className="portal-badge portal-badge--neutral">
                OSM Graph: {routingStatus.node_count} nodes / {routingStatus.edge_count} edges
              </span>
              <button
                type="button"
                className="portal-btn-sm"
                onClick={() =>
                  operationsService.refreshOsmCache(token, {}).then((r) => {
                    onBanner({
                      type: r.refreshed ? 'live' : 'warn',
                      text: r.refreshed
                        ? `Live Overpass verified (${r.element_count} elements).`
                        : `Using cached OSM road graph (${r.error || 'offline'}).`,
                    })
                  })
                }
              >
                <RefreshCw size={13} />
                Check Overpass
              </button>
            </div>
          )}
        </div>

        <div className="portal-form-grid" style={{ marginBottom: '0.9rem' }}>
          <div className="portal-field">
            <label htmlFor="sim-inc">Dispatch-Approved Incident</label>
            <select
              id="sim-inc"
              className="portal-select"
              value={selectedIncidentId}
              onChange={(e) => {
                setSelectedIncidentId(e.target.value)
                setSimResult(null)
              }}
            >
              <option value="">Select Incident...</option>
              {dispatchableIncidents.map((inc) => (
                <option key={inc.id} value={inc.id}>
                  {inc.reference_code} — {inc.severity} ({inc.category})
                </option>
              ))}
            </select>
          </div>
          <div className="portal-field">
            <label htmlFor="sim-opt">Routing Optimization</label>
            <select
              id="sim-opt"
              className="portal-select"
              value={optimization}
              onChange={(e) => setOptimization(e.target.value)}
            >
              <option value="DISTANCE">Shortest Road Distance</option>
              <option value="FASTEST">Fastest Free-Flow Time</option>
              <option value="CONGESTION_AWARE">Congestion-Aware</option>
            </select>
          </div>
          <div className="portal-field" style={{ justifyContent: 'flex-end' }}>
            <button
              type="button"
              className="portal-btn-sm portal-btn-sm--lavender"
              disabled={simulating || !selectedIncidentId}
              onClick={handleSimulate}
            >
              <Play size={14} />
              {simulating ? 'Simulating...' : 'Run Non-Mutating Simulation'}
            </button>
          </div>
        </div>

        {simResult && (
          <div className="portal-grid-asymmetric" style={{ marginTop: '1rem' }}>
            <div style={{ display: 'flex', flexDirection: 'column', gap: '0.9rem' }}>
              <div>
                <h3 className="portal-card__title" style={{ marginBottom: '0.5rem' }}>
                  Eligible Ambulances ({simResult.recommended_ambulances.length})
                </h3>
                {simResult.recommended_ambulances.length === 0 ? (
                  <div className="portal-empty">No eligible & routable ambulances found.</div>
                ) : (
                  simResult.recommended_ambulances.map((a) => (
                    <label
                      key={a.ambulance_id}
                      className="portal-card portal-card--compact"
                      style={{
                        display: 'block',
                        cursor: 'pointer',
                        marginBottom: '0.45rem',
                        borderColor:
                          String(selectedAmbId) === String(a.ambulance_id) ? 'var(--accent-coral)' : undefined,
                      }}
                    >
                      <div className="portal-actions-row" style={{ justifyContent: 'space-between' }}>
                        <span>
                          <input
                            type="radio"
                            name="sim-amb"
                            checked={String(selectedAmbId) === String(a.ambulance_id)}
                            onChange={() => setSelectedAmbId(String(a.ambulance_id))}
                            style={{ marginRight: 6 }}
                          />
                          <strong>{a.ambulance_code || a.registration_number}</strong> ({a.vehicle_type})
                        </span>
                        <span className={`portal-badge portal-badge--${getStatusTone(a.location_freshness)}`}>
                          GPS {a.location_freshness}
                        </span>
                      </div>
                      <div className="portal-muted" style={{ marginTop: '0.25rem' }}>
                        OSM Road Distance: <strong>{a.road_distance_km} km</strong> • ETA:{' '}
                        <strong>~{a.estimated_duration_minutes} min</strong> ({a.eta_label})
                      </div>
                      {a.warnings?.map((w, i) => (
                        <div key={i} style={{ color: 'var(--status-warn)', fontSize: '0.78rem', marginTop: '0.2rem' }}>
                          {w}
                        </div>
                      ))}
                    </label>
                  ))
                )}

                {simResult.excluded_ambulances.length > 0 && (
                  <details style={{ fontSize: '0.82rem', marginTop: '0.4rem' }}>
                    <summary style={{ cursor: 'pointer', fontWeight: 600 }}>
                      Excluded Units ({simResult.excluded_ambulances.length})
                    </summary>
                    <ul style={{ paddingLeft: '1.1rem' }}>
                      {simResult.excluded_ambulances.map((ex) => (
                        <li key={ex.ambulance_id}>
                          <strong>{ex.ambulance_code || ex.registration_number}:</strong>{' '}
                          {ex.exclusion_reasons.join(' ')}
                        </li>
                      ))}
                    </ul>
                  </details>
                )}
              </div>

              <div>
                <h3 className="portal-card__title" style={{ marginBottom: '0.5rem' }}>
                  Eligible Hospitals ({simResult.recommended_hospitals.length})
                </h3>
                {simResult.recommended_hospitals.map((h) => (
                  <label
                    key={h.hospital_id}
                    className="portal-card portal-card--compact"
                    style={{
                      display: 'block',
                      cursor: 'pointer',
                      marginBottom: '0.45rem',
                      borderColor:
                        String(selectedHospId) === String(h.hospital_id) ? 'var(--accent-lavender)' : undefined,
                    }}
                  >
                    <div className="portal-actions-row" style={{ justifyContent: 'space-between' }}>
                      <span>
                        <input
                          type="radio"
                          name="sim-hosp"
                          checked={String(selectedHospId) === String(h.hospital_id)}
                          onChange={() => setSelectedHospId(String(h.hospital_id))}
                          style={{ marginRight: 6 }}
                        />
                        <strong>{h.name}</strong>
                      </span>
                      <span className={`portal-badge portal-badge--${getStatusTone(h.capacity_freshness)}`}>
                        Capacity: {h.capacity_freshness}
                      </span>
                    </div>
                    <div className="portal-muted" style={{ marginTop: '0.25rem' }}>
                      OSM Road Distance: <strong>{h.road_distance_km} km</strong> • ETA:{' '}
                      <strong>~{h.estimated_duration_minutes} min</strong> •{' '}
                      {h.has_confirmed_capacity
                        ? `Confirmed Beds: Gen ${h.general_beds_available} / ICU ${h.icu_beds_available} / Trauma ${h.trauma_capacity_available}`
                        : `Unconfirmed Stored Beds (${h.last_reported_beds?.general_beds_available ?? 0} Gen)`}
                    </div>
                    {h.warnings?.map((w, i) => (
                      <div key={i} style={{ color: 'var(--status-warn)', fontSize: '0.78rem', marginTop: '0.2rem' }}>
                        {w}
                      </div>
                    ))}
                  </label>
                ))}
              </div>

              <form onSubmit={handleApproveDispatch} className="portal-card portal-card--compact">
                <div className="portal-field" style={{ marginBottom: '0.6rem' }}>
                  <label>Dispatch Execution Note (recorded in AuditLog)</label>
                  <input
                    className="portal-input"
                    value={dispatchNote}
                    onChange={(e) => setDispatchNote(e.target.value)}
                    placeholder="e.g. Confirmed nearest ALS unit & trauma bay routing"
                  />
                </div>
                <button
                  type="submit"
                  className="portal-btn-sm portal-btn-sm--primary"
                  disabled={executing || !selectedAmbId}
                >
                  <CheckCircle2 size={14} />
                  {executing ? 'Dispatching...' : 'Approve & Execute Dispatch'}
                </button>
              </form>
            </div>

            <div className="portal-card portal-card--compact">
              <OsmOperationsMap
                height={470}
                focusPoint={simResult.incident}
                incidents={[simResult.incident]}
                ambulances={ambulances}
                hospitals={hospitals}
                routes={mapRoutes}
              />
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
