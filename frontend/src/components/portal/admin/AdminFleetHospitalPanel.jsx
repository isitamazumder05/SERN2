import { useState } from 'react'
import { operationsService } from '../../../services/operationsService'
import { OperationalStatusLegend } from '../OperationalStatusLegend'
import { formatRelativeAge, getStatusExplanation, getStatusTone } from '../portalUtils'

export function AdminFleetHospitalPanel({
  token,
  ambulances,
  hospitals,
  onReload,
  onBanner,
}) {
  const [ambForm, setAmbForm] = useState({
    registration_number: '',
    ambulance_code: '',
    vehicle_type: 'ALS',
    latitude: '',
    longitude: '',
  })
  const [hospForm, setHospForm] = useState({
    hospital_code: '',
    name: '',
    address: '',
    contact_information: '',
    latitude: '',
    longitude: '',
    facilities: 'EMERGENCY, TRAUMA, ICU',
    general_beds_total: 10,
    general_beds_available: 10,
    icu_beds_total: 4,
    icu_beds_available: 4,
    trauma_capacity_total: 2,
    trauma_capacity_available: 2,
    availability_status: 'OPEN',
  })
  const [busy, setBusy] = useState(false)

  const handleRegisterAmbulance = async (evt) => {
    evt.preventDefault()
    setBusy(true)
    try {
      await operationsService.registerAmbulance(token, {
        registration_number: ambForm.registration_number.trim(),
        ambulance_code: ambForm.ambulance_code.trim() || undefined,
        vehicle_type: ambForm.vehicle_type,
        latitude: Number(ambForm.latitude),
        longitude: Number(ambForm.longitude),
      })
      setAmbForm({ registration_number: '', ambulance_code: '', vehicle_type: 'ALS', latitude: '', longitude: '' })
      onBanner({ type: 'live', text: 'Ambulance unit registered.' })
      await onReload()
    } catch (err) {
      onBanner({ type: 'error', text: err?.message || 'Failed to register ambulance.' })
    } finally {
      setBusy(false)
    }
  }

  const handleAmbApproval = async (ambId, approvalStatus) => {
    setBusy(true)
    try {
      await operationsService.setAmbulanceApproval(token, ambId, {
        approval_status: approvalStatus,
        notes: approvalStatus === 'REJECTED' ? 'Rejected by command administrator' : 'Approved for dispatch',
      })
      onBanner({ type: 'live', text: `Ambulance #${ambId} set to ${approvalStatus}.` })
      await onReload()
    } catch (err) {
      onBanner({ type: 'error', text: err?.message || 'Approval update failed.' })
    } finally {
      setBusy(false)
    }
  }

  const handleAmbToggleActive = async (amb) => {
    setBusy(true)
    try {
      await operationsService.updateAmbulance(token, amb.id, { is_active: !amb.is_active })
      onBanner({ type: 'live', text: `Unit ${amb.ambulance_code || amb.id} updated.` })
      await onReload()
    } catch (err) {
      onBanner({ type: 'error', text: err?.message || 'Failed to update unit active status.' })
    } finally {
      setBusy(false)
    }
  }

  const handleRegisterHospital = async (evt) => {
    evt.preventDefault()
    setBusy(true)
    try {
      await operationsService.registerHospital(token, {
        hospital_code: hospForm.hospital_code.trim(),
        name: hospForm.name.trim(),
        address: hospForm.address.trim(),
        contact_information: hospForm.contact_information.trim(),
        latitude: Number(hospForm.latitude),
        longitude: Number(hospForm.longitude),
        facilities: hospForm.facilities.split(',').map((s) => s.trim()).filter(Boolean),
        general_beds_total: Number(hospForm.general_beds_total),
        general_beds_available: Number(hospForm.general_beds_available),
        icu_beds_total: Number(hospForm.icu_beds_total),
        icu_beds_available: Number(hospForm.icu_beds_available),
        trauma_capacity_total: Number(hospForm.trauma_capacity_total),
        trauma_capacity_available: Number(hospForm.trauma_capacity_available),
        availability_status: hospForm.availability_status,
        capacity_reported: true,
      })
      setHospForm((p) => ({ ...p, hospital_code: '', name: '', address: '', contact_information: '', latitude: '', longitude: '' }))
      onBanner({ type: 'live', text: 'Partner hospital registered.' })
      await onReload()
    } catch (err) {
      onBanner({ type: 'error', text: err?.message || 'Failed to register hospital.' })
    } finally {
      setBusy(false)
    }
  }

  const handleHospApproval = async (hospId, approvalStatus) => {
    setBusy(true)
    try {
      await operationsService.setHospitalApproval(token, hospId, {
        approval_status: approvalStatus,
        notes: approvalStatus === 'REJECTED' ? 'Hospital excluded by command administrator' : 'Hospital approved for routing',
      })
      onBanner({ type: 'live', text: `Hospital #${hospId} set to ${approvalStatus}.` })
      await onReload()
    } catch (err) {
      onBanner({ type: 'error', text: err?.message || 'Hospital approval failed.' })
    } finally {
      setBusy(false)
    }
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '1.15rem' }}>
      <OperationalStatusLegend />
      <div className="portal-card">
        <div className="portal-card__header">
          <h2 className="portal-card__title">Ambulance Fleet ({ambulances.length})</h2>
        </div>

        <form onSubmit={handleRegisterAmbulance} className="portal-form-grid" style={{ marginBottom: '1rem' }}>
          <div className="portal-field">
            <label>Registration #</label>
            <input
              className="portal-input"
              required
              placeholder="KA-01-EM-2090"
              value={ambForm.registration_number}
              onChange={(e) => setAmbForm({ ...ambForm, registration_number: e.target.value })}
            />
          </div>
          <div className="portal-field">
            <label>Unit Code</label>
            <input
              className="portal-input"
              placeholder="AMB-105"
              value={ambForm.ambulance_code}
              onChange={(e) => setAmbForm({ ...ambForm, ambulance_code: e.target.value })}
            />
          </div>
          <div className="portal-field">
            <label>Vehicle Type</label>
            <select
              className="portal-select"
              value={ambForm.vehicle_type}
              onChange={(e) => setAmbForm({ ...ambForm, vehicle_type: e.target.value })}
            >
              <option value="ALS">ALS</option>
              <option value="BLS">BLS</option>
              <option value="ICU_MOBILE">ICU_MOBILE</option>
              <option value="RAPID_RESPONSE">RAPID_RESPONSE</option>
            </select>
          </div>
          <div className="portal-field">
            <label>Base Latitude</label>
            <input
              className="portal-input"
              type="number"
              step="any"
              required
              placeholder="12.9716"
              value={ambForm.latitude}
              onChange={(e) => setAmbForm({ ...ambForm, latitude: e.target.value })}
            />
          </div>
          <div className="portal-field">
            <label>Base Longitude</label>
            <input
              className="portal-input"
              type="number"
              step="any"
              required
              placeholder="77.5946"
              value={ambForm.longitude}
              onChange={(e) => setAmbForm({ ...ambForm, longitude: e.target.value })}
            />
          </div>
          <div className="portal-field" style={{ justifyContent: 'flex-end' }}>
            <button type="submit" className="portal-btn-sm portal-btn-sm--primary" disabled={busy}>
              Register Ambulance
            </button>
          </div>
        </form>

        <div className="portal-table-wrap">
          <table className="portal-table">
            <thead>
              <tr>
                <th>Unit</th>
                <th>Type</th>
                <th>Approval</th>
                <th>Status</th>
                <th>GPS Freshness</th>
                <th>Assigned Staff</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {ambulances.map((a) => (
                <tr key={a.id}>
                  <td>
                    <strong>{a.ambulance_code || a.registration_number}</strong>
                    <div className="portal-muted">{a.registration_number}</div>
                  </td>
                  <td>{a.vehicle_type}</td>
                  <td>
                    <span className={`portal-badge portal-badge--${getStatusTone(a.approval_status)}`}>
                      {a.approval_status}
                    </span>
                  </td>
                  <td>
                    <span className={`portal-badge portal-badge--${getStatusTone(a.status)}`}>{a.status_label}</span>
                    <div className="portal-muted">{getStatusExplanation(a.status)}</div>
                  </td>
                  <td>
                    <span className={`portal-badge portal-badge--${getStatusTone(a.location_freshness)}`}>
                      {a.location_freshness} ({formatRelativeAge(a.location_age_seconds, a.last_location_at)})
                    </span>
                  </td>
                  <td>
                    {a.assigned_staff ? (
                      <div>
                        <strong>{a.assigned_staff.name}</strong>
                        <div className="portal-muted">{a.assigned_staff.email}</div>
                      </div>
                    ) : (
                      <span className="portal-badge portal-badge--warn">Unassigned</span>
                    )}
                  </td>
                  <td className="portal-actions-row">
                    {a.approval_status !== 'APPROVED' && (
                      <button
                        type="button"
                        className="portal-btn-sm portal-btn-sm--live"
                        disabled={busy}
                        onClick={() => handleAmbApproval(a.id, 'APPROVED')}
                      >
                        Approve
                      </button>
                    )}
                    <button
                      type="button"
                      className="portal-btn-sm"
                      disabled={busy}
                      onClick={() => handleAmbToggleActive(a)}
                    >
                      {a.is_active ? 'Deactivate' : 'Reactivate'}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div className="portal-card">
        <div className="portal-card__header">
          <h2 className="portal-card__title">Hospital Network ({hospitals.length})</h2>
          {hospitals.filter((h) => !h.registered_by_user_id).length > 0 && (
            <span className="portal-badge portal-badge--warn">
              {hospitals.filter((h) => !h.registered_by_user_id).length} Missing Staff Binding
            </span>
          )}
        </div>

        <form onSubmit={handleRegisterHospital} className="portal-form-grid" style={{ marginBottom: '1rem' }}>
          <div className="portal-field">
            <label>Hospital Code</label>
            <input
              className="portal-input"
              required
              placeholder="HOSP-BLR-05"
              value={hospForm.hospital_code}
              onChange={(e) => setHospForm({ ...hospForm, hospital_code: e.target.value })}
            />
          </div>
          <div className="portal-field">
            <label>Hospital Name</label>
            <input
              className="portal-input"
              required
              value={hospForm.name}
              onChange={(e) => setHospForm({ ...hospForm, name: e.target.value })}
            />
          </div>
          <div className="portal-field">
            <label>Address</label>
            <input
              className="portal-input"
              required
              value={hospForm.address}
              onChange={(e) => setHospForm({ ...hospForm, address: e.target.value })}
            />
          </div>
          <div className="portal-field">
            <label>Contact</label>
            <input
              className="portal-input"
              required
              value={hospForm.contact_information}
              onChange={(e) => setHospForm({ ...hospForm, contact_information: e.target.value })}
            />
          </div>
          <div className="portal-field">
            <label>Latitude</label>
            <input
              className="portal-input"
              type="number"
              step="any"
              required
              value={hospForm.latitude}
              onChange={(e) => setHospForm({ ...hospForm, latitude: e.target.value })}
            />
          </div>
          <div className="portal-field">
            <label>Longitude</label>
            <input
              className="portal-input"
              type="number"
              step="any"
              required
              value={hospForm.longitude}
              onChange={(e) => setHospForm({ ...hospForm, longitude: e.target.value })}
            />
          </div>
          <div className="portal-field">
            <label>Facilities (CSV)</label>
            <input
              className="portal-input"
              value={hospForm.facilities}
              onChange={(e) => setHospForm({ ...hospForm, facilities: e.target.value })}
            />
          </div>
          <div className="portal-field">
            <label>Status</label>
            <select
              className="portal-select"
              value={hospForm.availability_status}
              onChange={(e) => setHospForm({ ...hospForm, availability_status: e.target.value })}
            >
              <option value="OPEN">OPEN</option>
              <option value="LIMITED">LIMITED</option>
              <option value="FULL">FULL</option>
              <option value="CLOSED">CLOSED</option>
            </select>
          </div>
          <div className="portal-field" style={{ justifyContent: 'flex-end' }}>
            <button type="submit" className="portal-btn-sm portal-btn-sm--primary" disabled={busy}>
              Register Hospital
            </button>
          </div>
        </form>

        <div className="portal-table-wrap">
          <table className="portal-table">
            <thead>
              <tr>
                <th>Hospital</th>
                <th>Approval</th>
                <th>Availability</th>
                <th>Capacity Freshness</th>
                <th>Beds (G / ICU / Trauma)</th>
                <th>Staff Binding</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {hospitals.map((h) => (
                <tr key={h.id}>
                  <td>
                    <strong>{h.name}</strong>
                    <div className="portal-muted">
                      {h.hospital_code} • {(h.facilities || []).join(', ')}
                    </div>
                  </td>
                  <td>
                    <span className={`portal-badge portal-badge--${getStatusTone(h.approval_status)}`}>
                      {h.approval_status}
                    </span>
                  </td>
                  <td>
                    <span className={`portal-badge portal-badge--${getStatusTone(h.availability_status)}`}>
                      {h.availability_status}
                    </span>
                    <div className="portal-muted">{getStatusExplanation(h.availability_status)}</div>
                  </td>
                  <td>
                    <span className={`portal-badge portal-badge--${getStatusTone(h.capacity_freshness)}`}>
                      {h.capacity_freshness} ({formatRelativeAge(h.capacity_age_seconds, h.capacity_updated_at)})
                    </span>
                  </td>
                  <td>
                    {h.general_beds_available}/{h.general_beds_total} • {h.icu_beds_available}/{h.icu_beds_total} •{' '}
                    {h.trauma_capacity_available}/{h.trauma_capacity_total}
                  </td>
                  <td>
                    {h.registered_by_user_id ? (
                      <span className="portal-badge portal-badge--live">Staff #{h.registered_by_user_id}</span>
                    ) : (
                      <span className="portal-badge portal-badge--warn">Unassigned</span>
                    )}
                  </td>
                  <td className="portal-actions-row">
                    {h.approval_status !== 'APPROVED' && (
                      <button
                        type="button"
                        className="portal-btn-sm portal-btn-sm--live"
                        disabled={busy}
                        onClick={() => handleHospApproval(h.id, 'APPROVED')}
                      >
                        Approve
                      </button>
                    )}
                    {h.approval_status === 'APPROVED' && (
                      <button
                        type="button"
                        className="portal-btn-sm"
                        disabled={busy}
                        onClick={() => handleHospApproval(h.id, 'REJECTED')}
                      >
                        Suspend
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  )
}
