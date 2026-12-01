import { useCallback, useEffect, useState } from 'react'
import { CheckCircle2, Clock, MessageSquareMore, ShieldAlert, UserCheck, XCircle } from 'lucide-react'
import { operationsService } from '../../../services/operationsService'
import { formatDateTime, getStatusTone } from '../portalUtils'

export function AdminCoordinationPanel({ token, onReload, onBanner }) {
  const [requests, setRequests] = useState([])
  const [staffCandidates, setStaffCandidates] = useState([])
  const [typeFilter, setTypeFilter] = useState('')
  const [statusFilter, setStatusFilter] = useState('')
  const [selectedKey, setSelectedKey] = useState('')
  const [detail, setDetail] = useState(null)
  const [noteDraft, setNoteDraft] = useState('')
  const [staffUserId, setStaffUserId] = useState('')
  const [reassignStaff, setReassignStaff] = useState(false)
  const [busy, setBusy] = useState(false)

  const loadList = useCallback(async () => {
    if (!token) return
    try {
      const [reqRes, candRes] = await Promise.all([
        operationsService.listResourceRequests(token, {
          resource_type: typeFilter || undefined,
          approval_status: statusFilter || undefined,
        }),
        operationsService.listStaffCandidates(token),
      ])
      const items = reqRes?.items || []
      setRequests(items)
      setStaffCandidates(candRes || [])
      if (items.length > 0 && !items.some((r) => `${r.resource_type}:${r.resource_id}` === selectedKey)) {
        setSelectedKey(`${items[0].resource_type}:${items[0].resource_id}`)
      } else if (items.length === 0) {
        setDetail(null)
      }
    } catch (err) {
      onBanner({ type: 'error', text: err?.message || 'Failed to load resource requests.' })
    }
  }, [token, typeFilter, statusFilter, selectedKey, onBanner])

  const loadDetail = useCallback(async () => {
    if (!token || !selectedKey) {
      setDetail(null)
      return
    }
    const [rtype, rid] = selectedKey.split(':')
    if (!rtype || !rid) return
    try {
      const res = await operationsService.getResourceRequestDetail(token, rtype, Number(rid))
      setDetail(res)
      const currentStaff =
        rtype === 'AMBULANCE' ? res?.details?.assigned_staff_user_id : res?.submitted_by_user_id
      setStaffUserId(currentStaff ? String(currentStaff) : '')
    } catch (err) {
      onBanner({ type: 'error', text: err?.message || 'Failed to load request details.' })
    }
  }, [token, selectedKey, onBanner])

  useEffect(() => {
    loadList()
  }, [loadList])

  useEffect(() => {
    loadDetail()
  }, [loadDetail])

  const handleReview = async (targetStatus) => {
    if (!detail) return
    if (
      ['REJECTED', 'MORE_INFORMATION_REQUESTED', 'SUSPENDED'].includes(targetStatus) &&
      noteDraft.trim().length < 3
    ) {
      onBanner({
        type: 'error',
        text: `${targetStatus} requires a clear reason or prompt (at least 3 characters).`,
      })
      return
    }
    setBusy(true)
    try {
      await operationsService.reviewResourceRequest(token, detail.resource_type, detail.resource_id, {
        approval_status: targetStatus,
        reason: noteDraft.trim() || undefined,
      })
      setNoteDraft('')
      onBanner({
        type: 'live',
        text: `${detail.resource_type} #${detail.resource_id} updated to ${targetStatus}.`,
      })
      await Promise.all([loadList(), loadDetail(), onReload()])
    } catch (err) {
      onBanner({ type: 'error', text: err?.message || 'Review update failed.' })
    } finally {
      setBusy(false)
    }
  }

  const handleAssignStaff = async () => {
    if (!detail) return
    setBusy(true)
    try {
      const uid = staffUserId ? Number(staffUserId) : null
      if (detail.resource_type === 'AMBULANCE') {
        await operationsService.assignAmbulanceStaff(token, detail.resource_id, uid, reassignStaff)
      } else {
        await operationsService.assignHospitalStaff(token, detail.resource_id, uid, reassignStaff)
      }
      setReassignStaff(false)
      onBanner({
        type: 'live',
        text: uid
          ? `Authorized staff user #${uid} associated with ${detail.code || detail.title}.`
          : `Staff association cleared for ${detail.code || detail.title}.`,
      })
      await Promise.all([loadList(), loadDetail(), onReload()])
    } catch (err) {
      onBanner({ type: 'error', text: err?.message || 'Staff association failed.' })
    } finally {
      setBusy(false)
    }
  }

  const matchingStaff = staffCandidates.filter((u) =>
    detail?.resource_type === 'AMBULANCE' ? u.role === 'Ambulance Staff' : u.role === 'Hospital Staff',
  )

  return (
    <div className="portal-grid-asymmetric">
      <div className="portal-card">
        <div className="portal-card__header">
          <h2 className="portal-card__title">Resource Onboarding Queue ({requests.length})</h2>
          <div className="portal-actions-row">
            <select
              aria-label="Filter resource type"
              className="portal-select"
              style={{ width: 'auto' }}
              value={typeFilter}
              onChange={(e) => setTypeFilter(e.target.value)}
            >
              <option value="">All Types</option>
              <option value="AMBULANCE">Ambulances</option>
              <option value="HOSPITAL">Hospitals</option>
            </select>
            <select
              aria-label="Filter approval status"
              className="portal-select"
              style={{ width: 'auto' }}
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
            >
              <option value="">All Statuses</option>
              <option value="SUBMITTED">SUBMITTED</option>
              <option value="PENDING_REVIEW">PENDING_REVIEW</option>
              <option value="MORE_INFORMATION_REQUESTED">MORE_INFORMATION_REQUESTED</option>
              <option value="APPROVED">APPROVED</option>
              <option value="REJECTED">REJECTED</option>
              <option value="SUSPENDED">SUSPENDED</option>
            </select>
          </div>
        </div>

        <div className="portal-list">
          {requests.length === 0 ? (
            <div className="portal-empty">No resource onboarding requests match the current filter.</div>
          ) : (
            requests.map((item) => {
              const key = `${item.resource_type}:${item.resource_id}`
              return (
                <button
                  key={key}
                  type="button"
                  className={`portal-list-item ${selectedKey === key ? 'is-selected' : ''}`}
                  onClick={() => setSelectedKey(key)}
                  style={{ textAlign: 'left', width: '100%' }}
                >
                  <div className="portal-card__header" style={{ marginBottom: '0.25rem' }}>
                    <strong>
                      [{item.resource_type}] {item.title}
                    </strong>
                    <span className={`portal-badge portal-badge--${getStatusTone(item.approval_status)}`}>
                      {item.approval_status}
                    </span>
                  </div>
                  <div className="portal-muted">
                    Operational: <strong>{item.operational_status}</strong> • Active:{' '}
                    <strong>{item.is_active ? 'Yes' : 'No'}</strong>
                    {item.submitted_by_email ? ` • ${item.submitted_by_email}` : ''}
                  </div>
                </button>
              )
            })
          )}
        </div>
      </div>

      <div className="portal-card">
        {!detail ? (
          <div className="portal-empty">Select a resource request to inspect details and coordinate review.</div>
        ) : (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '0.9rem' }}>
            <div className="portal-card__header" style={{ marginBottom: 0 }}>
              <div>
                <h2 className="portal-card__title">
                  {detail.resource_type}: {detail.title}
                </h2>
                <div className="portal-muted">
                  Submitted {formatDateTime(detail.created_at)}
                  {detail.submitted_by_email ? ` by ${detail.submitted_by_email}` : ''}
                </div>
              </div>
              <div className="portal-actions-row">
                <span className={`portal-badge portal-badge--${getStatusTone(detail.approval_status)}`}>
                  {detail.approval_status}
                </span>
                <span className={`portal-badge portal-badge--${getStatusTone(detail.operational_status)}`}>
                  {detail.operational_status}
                </span>
              </div>
            </div>

            <div className="portal-banner portal-banner--warn" style={{ marginBottom: 0 }}>
              <span>
                Registration approval and operational availability are separate: approving a resource enables it, while
                operational readiness (AVAILABLE / live bed capacity) is reported independently. Notifications are
                delivered in-app (external SMS/email requires configured gateway keys).
              </span>
            </div>

            <div className="portal-grid-2">
              <div className="portal-card portal-card--compact" style={{ background: 'var(--bg-surface-soft)' }}>
                <strong>Verification Details</strong>
                <div className="portal-muted" style={{ marginTop: '0.35rem', lineHeight: 1.55 }}>
                  <div>Code: {detail.code || '—'}</div>
                  <div>Contact: {detail.contact_details || '—'}</div>
                  <div>Representative: {detail.representative_name || '—'}</div>
                  <div>
                    Coordinates: {detail.latitude}, {detail.longitude}
                  </div>
                  {detail.resource_type === 'AMBULANCE' ? (
                    <>
                      <div>Vehicle Type: {detail.details?.vehicle_type}</div>
                      <div>Base Location: {detail.details?.base_location || '—'}</div>
                    </>
                  ) : (
                    <>
                      <div>Address: {detail.details?.address || '—'}</div>
                      <div>Facilities: {(detail.details?.facilities || []).join(', ') || '—'}</div>
                    </>
                  )}
                </div>
              </div>

              <div className="portal-card portal-card--compact" style={{ background: 'var(--bg-surface-soft)' }}>
                <strong>Submitted Operational Info</strong>
                <div className="portal-muted" style={{ marginTop: '0.35rem', lineHeight: 1.55 }}>
                  {detail.resource_type === 'HOSPITAL' ? (
                    <>
                      <div>
                        General Beds: {detail.details?.general_beds_available ?? 0} /{' '}
                        {detail.details?.general_beds_total ?? 0}
                      </div>
                      <div>
                        ICU Beds: {detail.details?.icu_beds_available ?? 0} / {detail.details?.icu_beds_total ?? 0}
                      </div>
                      <div>
                        Trauma Capacity: {detail.details?.trauma_capacity_available ?? 0} /{' '}
                        {detail.details?.trauma_capacity_total ?? 0}
                      </div>
                    </>
                  ) : (
                    <div>GPS Last Reported: {detail.details?.last_location_at || 'Unreported'}</div>
                  )}
                  <div style={{ marginTop: '0.3rem' }}>Supporting Info: {detail.supporting_info || 'None provided'}</div>
                  <div>Latest Review Note: {detail.approval_notes || '—'}</div>
                </div>
              </div>
            </div>

            <div className="portal-card portal-card--compact" style={{ background: 'var(--bg-surface-soft)' }}>
              <strong>Associate Authorized Staff Account</strong>
              {detail.approval_status !== 'APPROVED' && (
                <div className="portal-muted" style={{ marginTop: '0.25rem' }}>
                  Approve this resource before binding operational staff.
                </div>
              )}
              <div className="portal-actions-row" style={{ marginTop: '0.45rem' }}>
                <select
                  aria-label="Select authorized staff account"
                  className="portal-select"
                  value={staffUserId}
                  onChange={(e) => setStaffUserId(e.target.value)}
                >
                  <option value="">Unassigned</option>
                  {matchingStaff.map((u) => {
                    const boundTag =
                      detail.resource_type === 'AMBULANCE'
                        ? u.ambulance_id
                          ? ` [Bound to Unit #${u.ambulance_id}]`
                          : ' [Unassigned]'
                        : u.hospital_id
                          ? ` [Bound to Hospital #${u.hospital_id}]`
                          : ' [Unassigned]'
                    return (
                      <option key={u.id} value={String(u.id)}>
                        #{u.id} {u.name} ({u.email}){boundTag}
                      </option>
                    )
                  })}
                </select>
                <button
                  type="button"
                  className="portal-btn-sm portal-btn-sm--primary"
                  disabled={busy || (Boolean(staffUserId) && detail.approval_status !== 'APPROVED')}
                  onClick={handleAssignStaff}
                >
                  <UserCheck size={14} />
                  Bind Staff
                </button>
              </div>
              <label style={{ display: 'inline-flex', alignItems: 'center', gap: '0.4rem', marginTop: '0.45rem', fontSize: '0.82rem' }}>
                <input
                  type="checkbox"
                  checked={reassignStaff}
                  onChange={(e) => setReassignStaff(e.target.checked)}
                />
                Reassign if staff account is currently bound to another non-active resource
              </label>
            </div>

            <div>
              <div className="portal-field" style={{ marginBottom: '0.6rem' }}>
                <label htmlFor="coord-review-note">
                  Administrator Review Note / Info Prompt / Rejection Reason
                </label>
                <textarea
                  id="coord-review-note"
                  className="portal-textarea"
                  rows={2}
                  value={noteDraft}
                  onChange={(e) => setNoteDraft(e.target.value)}
                  placeholder="Provide approval notes, additional information prompt, or mandatory rejection/suspension reason..."
                />
              </div>
              <div className="portal-actions-row">
                <button
                  type="button"
                  className="portal-btn-sm"
                  disabled={busy}
                  onClick={() => handleReview('PENDING_REVIEW')}
                >
                  <Clock size={14} />
                  Mark Pending Review
                </button>
                <button
                  type="button"
                  className="portal-btn-sm"
                  disabled={busy}
                  onClick={() => handleReview('MORE_INFORMATION_REQUESTED')}
                >
                  <MessageSquareMore size={14} />
                  Request More Info
                </button>
                <button
                  type="button"
                  className="portal-btn-sm portal-btn-sm--live"
                  disabled={busy}
                  onClick={() => handleReview('APPROVED')}
                >
                  <CheckCircle2 size={14} />
                  Approve
                </button>
                <button
                  type="button"
                  className="portal-btn-sm portal-btn-sm--danger"
                  disabled={busy}
                  onClick={() => handleReview('REJECTED')}
                >
                  <XCircle size={14} />
                  Reject
                </button>
                <button
                  type="button"
                  className="portal-btn-sm portal-btn-sm--danger"
                  disabled={busy}
                  onClick={() => handleReview('SUSPENDED')}
                >
                  <ShieldAlert size={14} />
                  Suspend
                </button>
              </div>
            </div>

            <div>
              <strong style={{ display: 'block', marginBottom: '0.4rem' }}>
                Request History &amp; Coordination Timeline ({detail.events?.length || 0})
              </strong>
              <div className="portal-list">
                {(detail.events || []).length === 0 ? (
                  <div className="portal-muted">No status transitions recorded yet.</div>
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
    </div>
  )
}
