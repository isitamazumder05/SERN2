import { useState } from 'react'
import { CheckCircle2, Cpu, MessageSquareMore, Navigation, XCircle } from 'lucide-react'
import { operationsService } from '../../../services/operationsService'
import { EvidenceThumb } from '../EvidenceThumb'
import { formatDateTime, getStatusTone } from '../portalUtils'

export function AdminIncidentsPanel({
  token,
  incidents,
  statusFilter,
  onChangeStatusFilter,
  searchQuery,
  onChangeSearchQuery,
  onReload,
  onBanner,
  onOpenSimulatorForIncident,
}) {
  const [selectedId, setSelectedId] = useState(null)
  const [reasonDraft, setReasonDraft] = useState('')
  const [moreInfoDraft, setMoreInfoDraft] = useState('')
  const [sensorDraft, setSensorDraft] = useState({
    gsensorText: '[[0.1, 0.0, 1.0], [4.8, -3.5, 2.2], [7.9, -6.2, 3.4], [1.1, -0.4, 1.0]]',
    gyroText: '[[0.02, 0.01, 0.02], [3.5, -2.8, 4.1], [6.2, -5.1, 7.4], [0.1, 0.05, 0.05]]',
    gpsSpeedText: '85, 52, 18, 0',
    vehiclesize: 'car',
    gyro_is_hd: true,
  })
  const [busy, setBusy] = useState(false)

  const selectedIncident =
    incidents.find((i) => i.id === selectedId) || incidents[0] || null

  const runAction = async (fn, successMsg) => {
    setBusy(true)
    try {
      await fn()
      onBanner({ type: 'live', text: successMsg })
      setReasonDraft('')
      setMoreInfoDraft('')
      await onReload()
    } catch (err) {
      onBanner({ type: 'error', text: err?.message || 'Action failed.' })
    } finally {
      setBusy(false)
    }
  }

  const handleRunMlAdvisory = async (incId) => {
    let parsedGsensor
    let parsedGyro
    try {
      parsedGsensor = JSON.parse(sensorDraft.gsensorText)
      parsedGyro = JSON.parse(sensorDraft.gyroText)
    } catch {
      onBanner({
        type: 'error',
        text: 'G-Sensor and Gyro must be valid JSON arrays of [X, Y, Z] triples (e.g. [[0.1, 0.0, 1.0]]).',
      })
      return
    }
    const parsedSpeeds = sensorDraft.gpsSpeedText
      .split(',')
      .map((s) => Number(s.trim()))
      .filter((n) => Number.isFinite(n))

    if (!Array.isArray(parsedGsensor) || parsedGsensor.length === 0) {
      onBanner({ type: 'error', text: 'G-Sensor must be a non-empty list of [X, Y, Z] triples.' })
      return
    }
    if (!Array.isArray(parsedGyro) || parsedGyro.length === 0) {
      onBanner({ type: 'error', text: 'Gyro must be a non-empty list of [X, Y, Z] triples.' })
      return
    }
    if (parsedSpeeds.length === 0) {
      onBanner({ type: 'error', text: 'GPS Speed must contain at least one valid numeric reading.' })
      return
    }

    await runAction(
      () =>
        operationsService.runIncidentMlAdvisory(token, incId, {
          gsensor: parsedGsensor,
          gyro: parsedGyro,
          gps_speed: parsedSpeeds,
          vehiclesize: sensorDraft.vehiclesize,
          gyro_is_hd: Boolean(sensorDraft.gyro_is_hd),
        }),
      'Advisory ML prediction attached to this incident (human Administrator verification still required).',
    )
  }

  return (
    <div className="portal-grid-asymmetric">
      <div className="portal-card">
        <div className="portal-card__header">
          <h2 className="portal-card__title">Incident Verification Queue ({incidents.length})</h2>
          <div className="portal-actions-row">
            <select
              aria-label="Filter incident status"
              className="portal-select"
              style={{ width: 'auto' }}
              value={statusFilter}
              onChange={(e) => onChangeStatusFilter(e.target.value)}
            >
              <option value="">All Statuses</option>
              <option value="PENDING_VERIFICATION">PENDING_VERIFICATION</option>
              <option value="MORE_INFO_REQUESTED">MORE_INFO_REQUESTED</option>
              <option value="VERIFIED">VERIFIED</option>
              <option value="DISPATCH_APPROVED">DISPATCH_APPROVED</option>
              <option value="AMBULANCE_ASSIGNED">AMBULANCE_ASSIGNED</option>
              <option value="RESPONDING">RESPONDING</option>
              <option value="RESOLVED">RESOLVED</option>
              <option value="REJECTED">REJECTED</option>
            </select>
            <input
              aria-label="Search incidents"
              className="portal-input"
              style={{ width: 185 }}
              placeholder="Ref code or text..."
              value={searchQuery}
              onChange={(e) => onChangeSearchQuery(e.target.value)}
            />
          </div>
        </div>

        {incidents.length === 0 ? (
          <div className="portal-empty">No incidents match the selected filters.</div>
        ) : (
          <div className="portal-table-wrap">
            <table className="portal-table">
              <thead>
                <tr>
                  <th>Reference</th>
                  <th>Source</th>
                  <th>Severity</th>
                  <th>Status</th>
                  <th>Created</th>
                </tr>
              </thead>
              <tbody>
                {incidents.map((inc) => {
                  const isSel = selectedIncident?.id === inc.id
                  return (
                    <tr
                      key={inc.id}
                      onClick={() => setSelectedId(inc.id)}
                      style={{
                        cursor: 'pointer',
                        background: isSel ? 'var(--accent-lavender-soft)' : undefined,
                      }}
                    >
                      <td>
                        <strong>{inc.reference_code}</strong>
                        <div className="portal-muted">{inc.category}</div>
                      </td>
                      <td>
                        <div>{inc.source}</div>
                        {(inc.is_simulated || inc.source === 'ACCIDENT_SIMULATOR') && (
                          <span className="portal-badge portal-badge--warn">SIMULATED</span>
                        )}
                      </td>
                      <td>
                        <span className={`portal-badge portal-badge--${getStatusTone(inc.severity)}`}>
                          {inc.severity}
                        </span>
                      </td>
                      <td>
                        <span className={`portal-badge portal-badge--${getStatusTone(inc.status)}`}>
                          {inc.status}
                        </span>
                      </td>
                      <td>{formatDateTime(inc.created_at)}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <div className="portal-card">
        {!selectedIncident ? (
          <div className="portal-empty">Select an incident row to review details and take action.</div>
        ) : (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '0.85rem' }}>
            <div className="portal-card__header" style={{ marginBottom: 0 }}>
              <div>
                <h2 className="portal-card__title">{selectedIncident.reference_code}</h2>
                <div className="portal-muted">
                  {selectedIncident.category} • {selectedIncident.source}
                </div>
              </div>
              <span className={`portal-badge portal-badge--${getStatusTone(selectedIncident.status)}`}>
                {selectedIncident.status}
              </span>
            </div>

            <p style={{ margin: 0, lineHeight: 1.5 }}>{selectedIncident.description}</p>
            <div className="portal-muted">
              Coordinates: {Number(selectedIncident.latitude).toFixed(5)},{' '}
              {Number(selectedIncident.longitude).toFixed(5)}
              {selectedIncident.address_label ? ` — ${selectedIncident.address_label}` : ''}
              {selectedIncident.reporter
                ? ` • Reporter: ${selectedIncident.reporter.name} (${selectedIncident.reporter.email})`
                : ''}
            </div>

            {selectedIncident.reporter_follow_up && (
              <div className="portal-banner portal-banner--live">
                <span>Citizen Follow-up: {selectedIncident.reporter_follow_up}</span>
              </div>
            )}

            {Array.isArray(selectedIncident.media) && selectedIncident.media.length > 0 && (
              <div className="portal-actions-row">
                {selectedIncident.media.map((m) => (
                  <EvidenceThumb key={m.id} token={token} incidentId={selectedIncident.id} media={m} />
                ))}
              </div>
            )}

            {selectedIncident.ml_advisory && (
              <div className="portal-card portal-card--compact" style={{ background: 'var(--bg-surface-soft)' }}>
                <div className="portal-card__header" style={{ marginBottom: '0.25rem' }}>
                  <strong>
                    ML Crash Advisory:{' '}
                    {selectedIncident.ml_advisory.accident_prediction ? 'Accident Risk' : 'Normal Driving'} (
                    {(selectedIncident.ml_advisory.accident_probability * 100).toFixed(1)}% vs{' '}
                    {(selectedIncident.ml_advisory.model_threshold * 100).toFixed(1)}% threshold)
                  </strong>
                  <span className="portal-badge portal-badge--warn">ADVISORY ONLY</span>
                </div>
                <div className="portal-muted" style={{ marginTop: '0.2rem' }}>
                  {selectedIncident.ml_advisory.disclaimer}
                </div>
              </div>
            )}

            <div className="portal-field">
              <label>Review / Rejection / Approval Notes</label>
              <input
                className="portal-input"
                value={reasonDraft}
                onChange={(e) => setReasonDraft(e.target.value)}
                placeholder="Reason (mandatory for Rejection)"
              />
            </div>

            {(selectedIncident.status === 'PENDING_VERIFICATION' ||
              selectedIncident.status === 'MORE_INFO_REQUESTED') && (
              <>
                <div className="portal-field">
                  <label>More-Info Prompt (if requesting clarification)</label>
                  <input
                    className="portal-input"
                    value={moreInfoDraft}
                    onChange={(e) => setMoreInfoDraft(e.target.value)}
                    placeholder="Ask citizen for landmark, casualty count, or photo..."
                  />
                </div>
                <div className="portal-actions-row">
                  <button
                    type="button"
                    className="portal-btn-sm portal-btn-sm--live"
                    disabled={busy}
                    onClick={() =>
                      runAction(
                        () =>
                          operationsService.verifyIncident(token, selectedIncident.id, {
                            reason: reasonDraft.trim() || 'Verified by Administrator',
                          }),
                        `Incident ${selectedIncident.reference_code} marked VERIFIED.`,
                      )
                    }
                  >
                    <CheckCircle2 size={14} />
                    Verify
                  </button>
                  <button
                    type="button"
                    className="portal-btn-sm portal-btn-sm--lavender"
                    disabled={busy || moreInfoDraft.trim().length < 5}
                    onClick={() =>
                      runAction(
                        () =>
                          operationsService.requestMoreInfo(token, selectedIncident.id, {
                            prompt: moreInfoDraft.trim(),
                          }),
                        `More information requested for ${selectedIncident.reference_code}.`,
                      )
                    }
                  >
                    <MessageSquareMore size={14} />
                    Request Info
                  </button>
                  <button
                    type="button"
                    className="portal-btn-sm portal-btn-sm--primary"
                    disabled={busy || reasonDraft.trim().length < 3}
                    onClick={() =>
                      runAction(
                        () =>
                          operationsService.rejectIncident(token, selectedIncident.id, {
                            reason: reasonDraft.trim(),
                          }),
                        `Incident ${selectedIncident.reference_code} rejected.`,
                      )
                    }
                  >
                    <XCircle size={14} />
                    Reject
                  </button>
                </div>
              </>
            )}

            {selectedIncident.status === 'VERIFIED' && (
              <div className="portal-actions-row">
                <button
                  type="button"
                  className="portal-btn-sm portal-btn-sm--primary"
                  disabled={busy}
                  onClick={() =>
                    runAction(
                      () =>
                        operationsService.approveIncidentDispatch(token, selectedIncident.id, {
                          reason: reasonDraft.trim() || 'Dispatch authorization approved by Administrator',
                        }),
                      `Dispatch authorization approved for ${selectedIncident.reference_code}. Open simulator to select ambulance & hospital.`,
                    )
                  }
                >
                  <CheckCircle2 size={14} />
                  Approve Dispatch Authorization
                </button>
              </div>
            )}

            {selectedIncident.status === 'DISPATCH_APPROVED' && (
              <div className="portal-actions-row">
                <button
                  type="button"
                  className="portal-btn-sm portal-btn-sm--lavender"
                  onClick={() => onOpenSimulatorForIncident(selectedIncident.id)}
                >
                  <Navigation size={14} />
                  Open in Dispatch Simulator
                </button>
              </div>
            )}

            <details style={{ fontSize: '0.82rem' }}>
              <summary style={{ cursor: 'pointer', fontWeight: 600 }}>
                <Cpu size={13} style={{ verticalAlign: 'middle', marginRight: 4 }} />
                Run AccidentDetectionML Advisory Evaluation
              </summary>
              <div className="portal-actions-row" style={{ marginTop: '0.55rem' }}>
                <button
                  type="button"
                  className="portal-btn-sm"
                  onClick={() =>
                    setSensorDraft({
                      gsensorText: '[[0.1, 0.0, 1.0], [4.8, -3.5, 2.2], [7.9, -6.2, 3.4], [1.1, -0.4, 1.0]]',
                      gyroText: '[[0.02, 0.01, 0.02], [3.5, -2.8, 4.1], [6.2, -5.1, 7.4], [0.1, 0.05, 0.05]]',
                      gpsSpeedText: '85, 52, 18, 0',
                      vehiclesize: 'car',
                      gyro_is_hd: true,
                    })
                  }
                >
                  Load High-Impact Sample
                </button>
                <button
                  type="button"
                  className="portal-btn-sm"
                  onClick={() =>
                    setSensorDraft({
                      gsensorText: '[[0.02, 0.01, 0.98], [0.03, -0.02, 1.01], [0.01, 0.02, 0.99]]',
                      gyroText: '[[0.01, 0.0, 0.01], [0.02, 0.01, 0.0], [0.01, -0.01, 0.01]]',
                      gpsSpeedText: '48, 49, 50',
                      vehiclesize: 'car',
                      gyro_is_hd: false,
                    })
                  }
                >
                  Load Normal Sample
                </button>
              </div>
              <div className="portal-form-grid" style={{ marginTop: '0.6rem' }}>
                <div className="portal-field">
                  <label htmlFor="inc-ml-gsensor">G-Sensor Triples [[X,Y,Z], ...]</label>
                  <textarea
                    id="inc-ml-gsensor"
                    className="portal-textarea"
                    rows={2}
                    value={sensorDraft.gsensorText}
                    onChange={(e) => setSensorDraft({ ...sensorDraft, gsensorText: e.target.value })}
                  />
                </div>
                <div className="portal-field">
                  <label htmlFor="inc-ml-gyro">Gyroscope Triples [[X,Y,Z], ...]</label>
                  <textarea
                    id="inc-ml-gyro"
                    className="portal-textarea"
                    rows={2}
                    value={sensorDraft.gyroText}
                    onChange={(e) => setSensorDraft({ ...sensorDraft, gyroText: e.target.value })}
                  />
                </div>
                <div className="portal-field">
                  <label htmlFor="inc-ml-speed">GPS Speed Sequence (km/h, comma-separated)</label>
                  <input
                    id="inc-ml-speed"
                    className="portal-input"
                    type="text"
                    value={sensorDraft.gpsSpeedText}
                    onChange={(e) => setSensorDraft({ ...sensorDraft, gpsSpeedText: e.target.value })}
                  />
                </div>
                <div className="portal-field">
                  <label htmlFor="inc-ml-vehicle">Vehicle Size</label>
                  <select
                    id="inc-ml-vehicle"
                    className="portal-select"
                    value={sensorDraft.vehiclesize}
                    onChange={(e) => setSensorDraft({ ...sensorDraft, vehiclesize: e.target.value })}
                  >
                    <option value="car">Car</option>
                    <option value="suv">SUV</option>
                    <option value="truck">Truck</option>
                    <option value="motorcycle">Motorcycle</option>
                    <option value="van">Van</option>
                    <option value="bus">Bus</option>
                  </select>
                </div>
              </div>
              <label style={{ display: 'inline-flex', alignItems: 'center', gap: '0.4rem', marginTop: '0.5rem' }}>
                <input
                  type="checkbox"
                  checked={Boolean(sensorDraft.gyro_is_hd)}
                  onChange={(e) => setSensorDraft({ ...sensorDraft, gyro_is_hd: e.target.checked })}
                />
                HD Gyroscope Enabled
              </label>
              <div>
                <button
                  type="button"
                  className="portal-btn-sm portal-btn-sm--primary"
                  style={{ marginTop: '0.6rem' }}
                  disabled={busy || Boolean(selectedIncident.ml_advisory)}
                  onClick={() => handleRunMlAdvisory(selectedIncident.id)}
                >
                  {selectedIncident.ml_advisory ? 'ML Advisory Already Attached' : 'Compute ML Advisory'}
                </button>
              </div>
            </details>
          </div>
        )}
      </div>
    </div>
  )
}
