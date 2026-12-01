import { useCallback, useEffect, useState } from 'react'
import { CheckCircle2, ClipboardList, MessageSquareMore, Send } from 'lucide-react'
import { operationsService } from '../../services/operationsService'
import { formatDateTime, getStatusTone } from './portalUtils'

const VEHICLE_TYPES = ['ALS', 'BLS', 'ICU_MOBILE', 'RAPID_RESPONSE']

export function ResourceOnboardingTab({
  resourceType,
  token,
  existingResource,
  onReload,
  onBanner,
}) {
  const [detail, setDetail] = useState(null)
  const [moreInfoReply, setMoreInfoReply] = useState('')
  const [replyContact, setReplyContact] = useState('')
  const [replySupporting, setReplySupporting] = useState('')
  const [submitting, setSubmitting] = useState(false)

  const [ambForm, setAmbForm] = useState({
    registration_number: '',
    ambulance_code: '',
    vehicle_type: 'ALS',
    base_location: '',
    latitude: '12.9716',
    longitude: '77.5946',
    contact_details: '',
    supporting_info: '',
  })

  const [hospForm, setHospForm] = useState({
    hospital_code: '',
    name: '',
    address: '',
    representative_name: '',
    contact_information: '',
    latitude: '12.9716',
    longitude: '77.5946',
    facilities: 'EMERGENCY, TRAUMA, ICU',
    general_beds_total: 20,
    general_beds_available: 12,
    icu_beds_total: 6,
    icu_beds_available: 4,
    trauma_capacity_total: 4,
    trauma_capacity_available: 2,
    supporting_info: '',
  })

  const loadDetail = useCallback(async () => {
    if (!token || !existingResource?.id) {
      setDetail(null)
      return
    }
    try {
      const res = await operationsService.getResourceRequestDetail(token, resourceType, existingResource.id)
      setDetail(res)
    } catch {
      setDetail(null)
    }
  }, [token, resourceType, existingResource?.id])

  useEffect(() => {
    loadDetail()
  }, [loadDetail])

  const handleSubmitAmbulance = async (evt) => {
    evt.preventDefault()
    setSubmitting(true)
    try {
      await operationsService.submitAmbulanceOnboarding(token, {
        ...ambForm,
        latitude: Number(ambForm.latitude),
        longitude: Number(ambForm.longitude),
        supporting_info: ambForm.supporting_info.trim() || undefined,
      })
      onBanner({
        type: 'live',
        text: 'Ambulance registration request submitted for Administrator review (status: SUBMITTED).',
      })
      setAmbForm((p) => ({ ...p, registration_number: '', ambulance_code: '', supporting_info: '' }))
      await onReload()
      await loadDetail()
    } catch (err) {
      onBanner({ type: 'error', text: err?.message || 'Failed to submit ambulance registration request.' })
    } finally {
      setSubmitting(false)
    }
  }

  const handleSubmitHospital = async (evt) => {
    evt.preventDefault()
    setSubmitting(true)
    try {
      await operationsService.submitHospitalOnboarding(token, {
        hospital_code: hospForm.hospital_code.trim(),
        name: hospForm.name.trim(),
        address: hospForm.address.trim(),
        representative_name: hospForm.representative_name.trim(),
        contact_information: hospForm.contact_information.trim(),
        latitude: Number(hospForm.latitude),
        longitude: Number(hospForm.longitude),
        facilities: hospForm.facilities
          .split(',')
          .map((s) => s.trim())
          .filter(Boolean),
        general_beds_total: Number(hospForm.general_beds_total),
        general_beds_available: Number(hospForm.general_beds_available),
        icu_beds_total: Number(hospForm.icu_beds_total),
        icu_beds_available: Number(hospForm.icu_beds_available),
        trauma_capacity_total: Number(hospForm.trauma_capacity_total),
        trauma_capacity_available: Number(hospForm.trauma_capacity_available),
        supporting_info: hospForm.supporting_info.trim() || undefined,
      })
      onBanner({
        type: 'live',
        text: 'Hospital registration request submitted for Administrator review (status: SUBMITTED).',
      })
      setHospForm((p) => ({ ...p, hospital_code: '', name: '', supporting_info: '' }))
      await onReload()
      await loadDetail()
    } catch (err) {
      onBanner({ type: 'error', text: err?.message || 'Failed to submit hospital registration request.' })
    } finally {
      setSubmitting(false)
    }
  }

  const handleRespondMoreInfo = async (evt) => {
    evt.preventDefault()
    if (!existingResource?.id) return
    if (moreInfoReply.trim().length < 3) {
      onBanner({ type: 'error', text: 'Please enter a response of at least 3 characters.' })
      return
    }
    setSubmitting(true)
    try {
      await operationsService.respondResourceMoreInfo(token, resourceType, existingResource.id, {
        response_note: moreInfoReply.trim(),
        contact_details: replyContact.trim() || undefined,
        supporting_info: replySupporting.trim() || undefined,
      })
      setMoreInfoReply('')
      setReplyContact('')
      setReplySupporting('')
      onBanner({ type: 'live', text: 'Additional information submitted to Administrator.' })
      await onReload()
      await loadDetail()
    } catch (err) {
      onBanner({ type: 'error', text: err?.message || 'Failed to submit additional information.' })
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="portal-grid-2">
      <div className="portal-card">
        <div className="portal-card__header">
          <h2 className="portal-card__title" style={{ display: 'flex', alignItems: 'center', gap: '0.4rem' }}>
            <ClipboardList size={17} />
            {resourceType === 'AMBULANCE' ? 'Ambulance Registration Status' : 'Hospital Registration Status'}
          </h2>
          {existingResource && (
            <span className={`portal-badge portal-badge--${getStatusTone(existingResource.approval_status)}`}>
              {existingResource.approval_status}
            </span>
          )}
        </div>

        {!existingResource ? (
          <div className="portal-banner portal-banner--warn">
            <span>
              No {resourceType === 'AMBULANCE' ? 'ambulance unit' : 'hospital'} is linked yet. Submit a registration
              request on the right for Administrator verification and approval.
            </span>
          </div>
        ) : (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '0.8rem' }}>
            <div className="portal-card portal-card--compact" style={{ background: 'var(--bg-surface-soft)' }}>
              <div>
                <strong>
                  {resourceType === 'AMBULANCE'
                    ? `${existingResource.ambulance_code || 'UNIT'} (${existingResource.registration_number})`
                    : `${existingResource.name} (${existingResource.hospital_code || 'NO-CODE'})`}
                </strong>
              </div>
              <div className="portal-muted" style={{ marginTop: '0.25rem' }}>
                Approval: <strong>{existingResource.approval_status}</strong> • Active:{' '}
                <strong>{existingResource.is_active ? 'Yes' : 'No'}</strong> • Operational:{' '}
                <strong>
                  {resourceType === 'AMBULANCE' ? existingResource.status : existingResource.availability_status}
                </strong>
              </div>
              {existingResource.approval_notes && (
                <div className="portal-muted" style={{ marginTop: '0.35rem' }}>
                  Administrator Note: <strong>{existingResource.approval_notes}</strong>
                </div>
              )}
            </div>

            {['MORE_INFORMATION_REQUESTED', 'SUBMITTED', 'PENDING_REVIEW'].includes(
              existingResource.approval_status,
            ) && (
              <form className="portal-card portal-card--compact" onSubmit={handleRespondMoreInfo}>
                <strong style={{ display: 'flex', alignItems: 'center', gap: '0.35rem', marginBottom: '0.5rem' }}>
                  <MessageSquareMore size={15} />
                  {existingResource.approval_status === 'MORE_INFORMATION_REQUESTED'
                    ? 'Respond to Administrator Information Request'
                    : 'Add Follow-up Information'}
                </strong>
                <div className="portal-field" style={{ marginBottom: '0.55rem' }}>
                  <label htmlFor="res-more-info-reply">Response Note</label>
                  <textarea
                    id="res-more-info-reply"
                    className="portal-textarea"
                    rows={2}
                    value={moreInfoReply}
                    onChange={(e) => setMoreInfoReply(e.target.value)}
                    placeholder="Provide requested verification details or updated documentation..."
                    required
                  />
                </div>
                <div className="portal-form-grid" style={{ marginBottom: '0.6rem' }}>
                  <div className="portal-field">
                    <label htmlFor="res-reply-contact">Updated Contact (optional)</label>
                    <input
                      id="res-reply-contact"
                      className="portal-input"
                      value={replyContact}
                      onChange={(e) => setReplyContact(e.target.value)}
                    />
                  </div>
                  <div className="portal-field">
                    <label htmlFor="res-reply-supp">Supporting Info (optional)</label>
                    <input
                      id="res-reply-supp"
                      className="portal-input"
                      value={replySupporting}
                      onChange={(e) => setReplySupporting(e.target.value)}
                    />
                  </div>
                </div>
                <button type="submit" className="portal-btn-sm portal-btn-sm--primary" disabled={submitting}>
                  <Send size={14} />
                  Submit Response
                </button>
              </form>
            )}

            <div>
              <strong style={{ display: 'block', marginBottom: '0.35rem' }}>
                Approval Timeline ({detail?.events?.length || 0})
              </strong>
              <div className="portal-list">
                {(detail?.events || []).length === 0 ? (
                  <div className="portal-muted">No coordination events recorded yet.</div>
                ) : (
                  detail.events.map((ev) => (
                    <div key={ev.id} className="portal-list-item">
                      <div className="portal-card__header" style={{ marginBottom: '0.15rem' }}>
                        <strong>
                          {ev.from_status ? `${ev.from_status} -> ${ev.to_status}` : ev.to_status}
                        </strong>
                        <span className="portal-muted">
                          {ev.actor_role} • {formatDateTime(ev.created_at)}
                        </span>
                      </div>
                      {ev.note && <div className="portal-muted">{ev.note}</div>}
                    </div>
                  ))
                )}
              </div>
            </div>
          </div>
        )}
      </div>

      {resourceType === 'AMBULANCE' ? (
        <form className="portal-card" onSubmit={handleSubmitAmbulance}>
          <div className="portal-card__header">
            <h2 className="portal-card__title">Submit Ambulance Registration Request</h2>
            <CheckCircle2 size={16} />
          </div>
          <div className="portal-form-grid">
            <div className="portal-field">
              <label htmlFor="req-amb-reg">Vehicle Registration Number</label>
              <input
                id="req-amb-reg"
                className="portal-input"
                value={ambForm.registration_number}
                onChange={(e) => setAmbForm({ ...ambForm, registration_number: e.target.value })}
                placeholder="e.g. KA-01-EM-8899"
                required
              />
            </div>
            <div className="portal-field">
              <label htmlFor="req-amb-code">Ambulance Unit Code</label>
              <input
                id="req-amb-code"
                className="portal-input"
                value={ambForm.ambulance_code}
                onChange={(e) => setAmbForm({ ...ambForm, ambulance_code: e.target.value })}
                placeholder="e.g. AMB-008"
                required
              />
            </div>
            <div className="portal-field">
              <label htmlFor="req-amb-type">Vehicle Type</label>
              <select
                id="req-amb-type"
                className="portal-select"
                value={ambForm.vehicle_type}
                onChange={(e) => setAmbForm({ ...ambForm, vehicle_type: e.target.value })}
              >
                {VEHICLE_TYPES.map((vt) => (
                  <option key={vt} value={vt}>
                    {vt}
                  </option>
                ))}
              </select>
            </div>
            <div className="portal-field">
              <label htmlFor="req-amb-base">Base Location</label>
              <input
                id="req-amb-base"
                className="portal-input"
                value={ambForm.base_location}
                onChange={(e) => setAmbForm({ ...ambForm, base_location: e.target.value })}
                placeholder="e.g. Indiranagar EMS Station"
                required
              />
            </div>
            <div className="portal-field">
              <label htmlFor="req-amb-lat">Latitude</label>
              <input
                id="req-amb-lat"
                className="portal-input"
                type="number"
                step="any"
                value={ambForm.latitude}
                onChange={(e) => setAmbForm({ ...ambForm, latitude: e.target.value })}
                required
              />
            </div>
            <div className="portal-field">
              <label htmlFor="req-amb-lon">Longitude</label>
              <input
                id="req-amb-lon"
                className="portal-input"
                type="number"
                step="any"
                value={ambForm.longitude}
                onChange={(e) => setAmbForm({ ...ambForm, longitude: e.target.value })}
                required
              />
            </div>
            <div className="portal-field">
              <label htmlFor="req-amb-contact">Staff / Contact Details</label>
              <input
                id="req-amb-contact"
                className="portal-input"
                value={ambForm.contact_details}
                onChange={(e) => setAmbForm({ ...ambForm, contact_details: e.target.value })}
                placeholder="e.g. +91-80-55551234 / crew@ems.local"
                required
              />
            </div>
            <div className="portal-field">
              <label htmlFor="req-amb-supp">Supporting Information</label>
              <input
                id="req-amb-supp"
                className="portal-input"
                value={ambForm.supporting_info}
                onChange={(e) => setAmbForm({ ...ambForm, supporting_info: e.target.value })}
                placeholder="Equipment, crew certification, permit ID..."
              />
            </div>
          </div>
          <div style={{ marginTop: '0.9rem' }}>
            <button type="submit" className="portal-btn-sm portal-btn-sm--primary" disabled={submitting}>
              {submitting ? 'Submitting...' : 'Submit Ambulance Request'}
            </button>
          </div>
        </form>
      ) : (
        <form className="portal-card" onSubmit={handleSubmitHospital}>
          <div className="portal-card__header">
            <h2 className="portal-card__title">Submit Hospital Registration Request</h2>
            <CheckCircle2 size={16} />
          </div>
          <div className="portal-form-grid">
            <div className="portal-field">
              <label htmlFor="req-hosp-code">Hospital Code</label>
              <input
                id="req-hosp-code"
                className="portal-input"
                value={hospForm.hospital_code}
                onChange={(e) => setHospForm({ ...hospForm, hospital_code: e.target.value })}
                placeholder="e.g. HOSP-BLR-09"
                required
              />
            </div>
            <div className="portal-field">
              <label htmlFor="req-hosp-name">Hospital Name</label>
              <input
                id="req-hosp-name"
                className="portal-input"
                value={hospForm.name}
                onChange={(e) => setHospForm({ ...hospForm, name: e.target.value })}
                placeholder="e.g. St. Martha Trauma Center"
                required
              />
            </div>
            <div className="portal-field">
              <label htmlFor="req-hosp-addr">Address</label>
              <input
                id="req-hosp-addr"
                className="portal-input"
                value={hospForm.address}
                onChange={(e) => setHospForm({ ...hospForm, address: e.target.value })}
                placeholder="Full street address"
                required
              />
            </div>
            <div className="portal-field">
              <label htmlFor="req-hosp-rep">Authorized Representative</label>
              <input
                id="req-hosp-rep"
                className="portal-input"
                value={hospForm.representative_name}
                onChange={(e) => setHospForm({ ...hospForm, representative_name: e.target.value })}
                placeholder="e.g. Dr. Meera Nair"
                required
              />
            </div>
            <div className="portal-field">
              <label htmlFor="req-hosp-contact">Contact Information</label>
              <input
                id="req-hosp-contact"
                className="portal-input"
                value={hospForm.contact_information}
                onChange={(e) => setHospForm({ ...hospForm, contact_information: e.target.value })}
                placeholder="Emergency desk phone / email"
                required
              />
            </div>
            <div className="portal-field">
              <label htmlFor="req-hosp-fac">Facilities (comma-separated)</label>
              <input
                id="req-hosp-fac"
                className="portal-input"
                value={hospForm.facilities}
                onChange={(e) => setHospForm({ ...hospForm, facilities: e.target.value })}
              />
            </div>
            <div className="portal-field">
              <label htmlFor="req-hosp-lat">Latitude</label>
              <input
                id="req-hosp-lat"
                className="portal-input"
                type="number"
                step="any"
                value={hospForm.latitude}
                onChange={(e) => setHospForm({ ...hospForm, latitude: e.target.value })}
                required
              />
            </div>
            <div className="portal-field">
              <label htmlFor="req-hosp-lon">Longitude</label>
              <input
                id="req-hosp-lon"
                className="portal-input"
                type="number"
                step="any"
                value={hospForm.longitude}
                onChange={(e) => setHospForm({ ...hospForm, longitude: e.target.value })}
                required
              />
            </div>
            <div className="portal-field">
              <label htmlFor="req-hosp-beds">General Beds (Avail / Total)</label>
              <div className="portal-actions-row">
                <input
                  id="req-hosp-beds"
                  className="portal-input"
                  type="number"
                  min={0}
                  value={hospForm.general_beds_available}
                  onChange={(e) => setHospForm({ ...hospForm, general_beds_available: e.target.value })}
                />
                <input
                  aria-label="General beds total"
                  className="portal-input"
                  type="number"
                  min={0}
                  value={hospForm.general_beds_total}
                  onChange={(e) => setHospForm({ ...hospForm, general_beds_total: e.target.value })}
                />
              </div>
            </div>
            <div className="portal-field">
              <label htmlFor="req-hosp-icu">ICU Beds (Avail / Total)</label>
              <div className="portal-actions-row">
                <input
                  id="req-hosp-icu"
                  className="portal-input"
                  type="number"
                  min={0}
                  value={hospForm.icu_beds_available}
                  onChange={(e) => setHospForm({ ...hospForm, icu_beds_available: e.target.value })}
                />
                <input
                  aria-label="ICU beds total"
                  className="portal-input"
                  type="number"
                  min={0}
                  value={hospForm.icu_beds_total}
                  onChange={(e) => setHospForm({ ...hospForm, icu_beds_total: e.target.value })}
                />
              </div>
            </div>
            <div className="portal-field">
              <label htmlFor="req-hosp-tr">Trauma Capacity (Avail / Total)</label>
              <div className="portal-actions-row">
                <input
                  id="req-hosp-tr"
                  className="portal-input"
                  type="number"
                  min={0}
                  value={hospForm.trauma_capacity_available}
                  onChange={(e) => setHospForm({ ...hospForm, trauma_capacity_available: e.target.value })}
                />
                <input
                  aria-label="Trauma capacity total"
                  className="portal-input"
                  type="number"
                  min={0}
                  value={hospForm.trauma_capacity_total}
                  onChange={(e) => setHospForm({ ...hospForm, trauma_capacity_total: e.target.value })}
                />
              </div>
            </div>
            <div className="portal-field">
              <label htmlFor="req-hosp-supp">Supporting Information</label>
              <input
                id="req-hosp-supp"
                className="portal-input"
                value={hospForm.supporting_info}
                onChange={(e) => setHospForm({ ...hospForm, supporting_info: e.target.value })}
                placeholder="Accreditation, trauma tier, notes..."
              />
            </div>
          </div>
          <div style={{ marginTop: '0.9rem' }}>
            <button type="submit" className="portal-btn-sm portal-btn-sm--primary" disabled={submitting}>
              {submitting ? 'Submitting...' : 'Submit Hospital Request'}
            </button>
          </div>
        </form>
      )}
    </div>
  )
}
