import { useCallback, useEffect, useState } from 'react'
import { Ban, Copy, KeyRound, RefreshCw, Search, ShieldCheck, UserCheck, UserPlus, UserX, X } from 'lucide-react'
import { operationsService } from '../../../services/operationsService'
import { formatDateTime, getStatusTone } from '../portalUtils'

export function AdminHospitalStaffPanel({ token, onReload, onBanner }) {
  const [overview, setOverview] = useState(null)
  const [staffCandidates, setStaffCandidates] = useState([])
  const [staffAccounts, setStaffAccounts] = useState([])
  const [directoryLoading, setDirectoryLoading] = useState(true)
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)

  const [hospitalId, setHospitalId] = useState('')
  const [staffName, setStaffName] = useState('')
  const [staffEmail, setStaffEmail] = useState('')
  const [initialPassword, setInitialPassword] = useState('')
  const [createdAccountInfo, setCreatedAccountInfo] = useState(null)
  const [reassignDraft, setReassignDraft] = useState({})

  // Directory filters
  const [searchQuery, setSearchQuery] = useState('')
  const [filterHospitalId, setFilterHospitalId] = useState('')
  const [filterStatus, setFilterStatus] = useState('all')

  // Reset Password modal state
  const [resetTarget, setResetTarget] = useState(null)
  const [resetMode, setResetMode] = useState('manual')
  const [resetNewPassword, setResetNewPassword] = useState('')
  const [resetConfirmPassword, setResetConfirmPassword] = useState('')
  const [resetReason, setResetReason] = useState('')
  const [resetResult, setResetResult] = useState(null)

  // Deactivate / Reactivate modal state
  const [statusTarget, setStatusTarget] = useState(null)
  const [statusReason, setStatusReason] = useState('')

  const loadDirectory = useCallback(
    async (overrides = null) => {
      if (!token) return
      setDirectoryLoading(true)
      try {
        const s = overrides?.search ?? searchQuery
        const h = overrides?.hospital_id ?? filterHospitalId
        const st = overrides?.status ?? filterStatus
        const res = await operationsService.listHospitalStaffAccounts(token, {
          search: s.trim() || undefined,
          hospital_id: h || undefined,
          status: st !== 'all' ? st : undefined,
        })
        setStaffAccounts(res?.items || [])
      } catch (err) {
        onBanner({ type: 'error', text: err?.message || 'Failed to load hospital staff directory.' })
      } finally {
        setDirectoryLoading(false)
      }
    },
    [token, searchQuery, filterHospitalId, filterStatus, onBanner],
  )

  const loadOverview = useCallback(async () => {
    if (!token) return
    setLoading(true)
    try {
      const [ov, cands] = await Promise.all([
        operationsService.getHospitalStaffOverview(token),
        operationsService.listStaffCandidates(token, 'Hospital Staff'),
      ])
      setOverview(ov)
      setStaffCandidates(cands || [])
      if (!hospitalId && ov?.hospitals?.length) {
        const firstMissing = ov.hospitals.find((h) => h.assigned_staff_count === 0) || ov.hospitals[0]
        setHospitalId(String(firstMissing.hospital_id))
      }
    } catch (err) {
      onBanner({ type: 'error', text: err?.message || 'Failed to load hospital staff management overview.' })
    } finally {
      setLoading(false)
    }
  }, [token, hospitalId, onBanner])

  useEffect(() => {
    loadOverview()
  }, [loadOverview])

  useEffect(() => {
    const timer = setTimeout(() => {
      loadDirectory()
    }, 180)
    return () => clearTimeout(timer)
  }, [loadDirectory])

  const handleCreateAccount = async (evt) => {
    evt.preventDefault()
    if (!hospitalId) return
    if (initialPassword.length < 8) {
      onBanner({ type: 'error', text: 'Initial password must be at least 8 characters.' })
      return
    }
    setBusy(true)
    setCreatedAccountInfo(null)
    try {
      const res = await operationsService.provisionHospitalStaffAccount(token, {
        hospital_id: Number(hospitalId),
        staff_name: staffName.trim(),
        staff_email: staffEmail.trim(),
        password: initialPassword,
      })
      setStaffName('')
      setStaffEmail('')
      setInitialPassword('')
      setCreatedAccountInfo({
        email: res.email,
        hospitalCode: res.hospital_code,
        hospitalName: res.hospital_name,
      })
      onBanner({
        type: 'live',
        text: `Hospital Staff account ${res.email} created and bound to ${res.hospital_code || res.hospital_name}.`,
      })
      await loadOverview()
      await loadDirectory()
      await onReload()
    } catch (err) {
      onBanner({ type: 'error', text: err?.message || 'Failed to create hospital staff account.' })
    } finally {
      setBusy(false)
    }
  }

  const handleRevoke = async (invId) => {
    setBusy(true)
    try {
      await operationsService.revokeHospitalStaffInvitation(token, invId, 'Revoked by Administrator')
      onBanner({ type: 'warn', text: `Invitation #${invId} revoked.` })
      await loadOverview()
    } catch (err) {
      onBanner({ type: 'error', text: err?.message || 'Failed to revoke invitation.' })
    } finally {
      setBusy(false)
    }
  }

  const handleReissue = async (invId) => {
    setBusy(true)
    try {
      const res = await operationsService.reissueHospitalStaffInvitation(token, invId)
      onBanner({ type: 'live', text: `Reissued invitation for ${res.staff_email}.` })
      await loadOverview()
    } catch (err) {
      onBanner({ type: 'error', text: err?.message || 'Failed to reissue invitation.' })
    } finally {
      setBusy(false)
    }
  }

  const handleBindExistingStaff = async (hospId) => {
    const selectedUserId = reassignDraft[hospId]
    if (!selectedUserId) return
    setBusy(true)
    try {
      await operationsService.assignHospitalStaff(token, hospId, Number(selectedUserId), true)
      onBanner({ type: 'live', text: `Bound Hospital Staff user #${selectedUserId} to Hospital #${hospId}.` })
      await loadOverview()
      await loadDirectory()
      await onReload()
    } catch (err) {
      onBanner({ type: 'error', text: err?.message || 'Failed to bind or reassign staff.' })
    } finally {
      setBusy(false)
    }
  }

  const hasActiveFilters = Boolean(searchQuery.trim() || filterHospitalId || filterStatus !== 'all')

  const handleClearFilters = () => {
    setSearchQuery('')
    setFilterHospitalId('')
    setFilterStatus('all')
  }

  const openResetModal = (member) => {
    setResetTarget(member)
    setResetMode('manual')
    setResetNewPassword('')
    setResetConfirmPassword('')
    setResetReason('')
  }

  const handleResetPasswordSubmit = async (evt) => {
    evt.preventDefault()
    if (!resetTarget) return

    if (resetMode === 'manual') {
      if (!resetNewPassword || resetNewPassword.length < 8) {
        onBanner({ type: 'error', text: 'New password must be at least 8 characters.' })
        return
      }
      if (!/[a-zA-Z]/.test(resetNewPassword) || !/[^a-zA-Z]/.test(resetNewPassword)) {
        onBanner({ type: 'error', text: 'Password must include at least one letter and one number or symbol.' })
        return
      }
      if (resetNewPassword !== resetConfirmPassword) {
        onBanner({ type: 'error', text: 'Password confirmation does not match.' })
        return
      }
    }

    setBusy(true)
    try {
      const res = await operationsService.resetHospitalStaffPassword(token, resetTarget.id, {
        generate_temporary: resetMode === 'generate',
        new_password: resetMode === 'manual' ? resetNewPassword : null,
        reason: resetReason.trim() || null,
      })
      setResetResult(
        res.temporary_password
          ? {
              email: res.email,
              name: resetTarget.name,
              temporaryPassword: res.temporary_password,
            }
          : null,
      )
      setResetTarget(null)
      onBanner({
        type: 'live',
        text: `Password reset for ${res.email}. All existing sessions have been revoked.`,
      })
      await loadDirectory()
    } catch (err) {
      onBanner({ type: 'error', text: err?.message || 'Failed to reset staff password.' })
    } finally {
      setBusy(false)
    }
  }

  const openStatusModal = (member) => {
    setStatusTarget(member)
    setStatusReason('')
  }

  const handleStatusSubmit = async (evt) => {
    evt.preventDefault()
    if (!statusTarget) return
    const nextActive = !statusTarget.is_active
    setBusy(true)
    try {
      const res = await operationsService.updateHospitalStaffAccountStatus(token, statusTarget.id, {
        is_active: nextActive,
        reason: statusReason.trim() || null,
      })
      setStatusTarget(null)
      onBanner({
        type: nextActive ? 'live' : 'warn',
        text: res.message,
      })
      await loadDirectory()
      await loadOverview()
    } catch (err) {
      onBanner({ type: 'error', text: err?.message || 'Failed to update staff account status.' })
    } finally {
      setBusy(false)
    }
  }

  const handleCopyTempPassword = async () => {
    if (!resetResult?.temporaryPassword) return
    try {
      await navigator.clipboard.writeText(resetResult.temporaryPassword)
      onBanner({ type: 'live', text: `Temporary password for ${resetResult.email} copied to clipboard.` })
    } catch {
      onBanner({ type: 'warn', text: 'Clipboard copy unavailable — please copy the temporary password manually.' })
    }
  }

  const summary = overview?.summary

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '1.15rem' }}>
      {summary && (
        <div className="portal-kpi-grid">
          <div className="portal-card portal-card--compact">
            <div className="portal-kpi-label">Approved Hospitals</div>
            <div className="portal-kpi-value">{summary.total_approved_hospitals}</div>
            <div className="portal-kpi-foot">Active approved network</div>
          </div>
          <div className="portal-card portal-card--compact">
            <div className="portal-kpi-label">With Staff / Missing</div>
            <div className="portal-kpi-value">
              {summary.hospitals_with_staff} / {summary.hospitals_without_staff}
            </div>
            <div className="portal-kpi-foot">{summary.hospitals_without_staff} hospitals need staff</div>
          </div>
          <div className="portal-card portal-card--compact">
            <div className="portal-kpi-label">Activated Staff Accounts</div>
            <div className="portal-kpi-value">{summary.activated_staff_accounts}</div>
            <div className="portal-kpi-foot">Hospital Staff users in DB</div>
          </div>
          <div className="portal-card portal-card--compact">
            <div className="portal-kpi-label">Legacy Invitations</div>
            <div className="portal-kpi-value">
              {summary.pending_invitations} / {summary.expired_or_revoked_invitations}
            </div>
            <div className="portal-kpi-foot">Pending / Expired-Revoked</div>
          </div>
        </div>
      )}

      {createdAccountInfo && (
        <div className="portal-banner portal-banner--live" role="status">
          <span>
            Staff account <strong>{createdAccountInfo.email}</strong> is active and bound to{' '}
            <strong>
              {createdAccountInfo.hospitalCode} — {createdAccountInfo.hospitalName}
            </strong>
            . Sign in at <code>/staff-login</code> using role <strong>Hospital Trauma Unit Desk</strong> and Hospital ID{' '}
            <code>{createdAccountInfo.hospitalCode}</code>.
          </span>
          <button type="button" className="portal-btn-sm" onClick={() => setCreatedAccountInfo(null)}>
            Dismiss
          </button>
        </div>
      )}

      {resetResult && (
        <div className="portal-banner portal-banner--live" role="status">
          <span>
            One-time temporary password generated for <strong>{resetResult.name}</strong> ({resetResult.email}):{' '}
            <code style={{ fontWeight: 700, padding: '0.15rem 0.4rem' }}>{resetResult.temporaryPassword}</code> — save
            it now; it will not be shown again. Existing sessions have been revoked.
          </span>
          <div className="portal-actions-row">
            <button type="button" className="portal-btn-sm" onClick={handleCopyTempPassword}>
              <Copy size={13} />
              Copy
            </button>
            <button type="button" className="portal-btn-sm" onClick={() => setResetResult(null)}>
              Dismiss
            </button>
          </div>
        </div>
      )}

      <div className="portal-card">
        <div className="portal-card__header">
          <div>
            <h2 className="portal-card__title" style={{ display: 'flex', alignItems: 'center', gap: '0.45rem' }}>
              <ShieldCheck size={17} />
              Hospital Staff Directory ({staffAccounts.length})
            </h2>
            <div className="portal-muted">
              Search, filter, reset passwords, or deactivate/reactivate hospital staff accounts. Password hashes and
              session tokens are never exposed.
            </div>
          </div>
          <button
            type="button"
            className="portal-btn-sm"
            disabled={directoryLoading || busy}
            onClick={() => loadDirectory()}
          >
            <RefreshCw size={13} />
            Refresh Directory
          </button>
        </div>

        <div className="portal-form-grid" style={{ marginBottom: '0.9rem' }}>
          <div className="portal-field">
            <label htmlFor="staff-dir-search">Search Name or Email</label>
            <div style={{ position: 'relative', display: 'flex', alignItems: 'center' }}>
              <Search
                size={14}
                style={{ position: 'absolute', left: '0.65rem', opacity: 0.65, pointerEvents: 'none' }}
              />
              <input
                id="staff-dir-search"
                className="portal-input"
                style={{ paddingLeft: '2rem', width: '100%' }}
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Search by staff name or email..."
              />
            </div>
          </div>
          <div className="portal-field">
            <label htmlFor="staff-dir-hospital">Filter by Hospital</label>
            <select
              id="staff-dir-hospital"
              className="portal-select"
              value={filterHospitalId}
              onChange={(e) => setFilterHospitalId(e.target.value)}
            >
              <option value="">All Hospitals</option>
              {(overview?.hospitals || []).map((h) => (
                <option key={h.hospital_id} value={String(h.hospital_id)}>
                  {h.hospital_code || `HOSP-${h.hospital_id}`} — {h.hospital_name}
                </option>
              ))}
            </select>
          </div>
          <div className="portal-field">
            <label htmlFor="staff-dir-status">Filter by Status</label>
            <select
              id="staff-dir-status"
              className="portal-select"
              value={filterStatus}
              onChange={(e) => setFilterStatus(e.target.value)}
            >
              <option value="all">All Statuses</option>
              <option value="active">Active</option>
              <option value="deactivated">Deactivated</option>
            </select>
          </div>
          <div className="portal-field" style={{ justifyContent: 'flex-end' }}>
            <label style={{ visibility: 'hidden' }}>Clear</label>
            <button
              type="button"
              className="portal-btn-sm"
              disabled={!hasActiveFilters || directoryLoading}
              onClick={handleClearFilters}
            >
              <X size={13} />
              Clear Filters
            </button>
          </div>
        </div>

        <div className="portal-table-wrap">
          <table className="portal-table">
            <thead>
              <tr>
                <th>Staff Name</th>
                <th>Email</th>
                <th>Assigned Hospital</th>
                <th>Role</th>
                <th>Status</th>
                <th>Created</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {directoryLoading && staffAccounts.length === 0 ? (
                <tr>
                  <td colSpan={7} className="portal-muted">
                    Loading hospital staff directory...
                  </td>
                </tr>
              ) : staffAccounts.length === 0 ? (
                <tr>
                  <td colSpan={7} className="portal-muted">
                    No hospital staff accounts match the current filters.
                  </td>
                </tr>
              ) : (
                staffAccounts.map((member) => (
                  <tr key={member.id}>
                    <td>
                      <strong>{member.name}</strong>
                      <div className="portal-muted">User #{member.id}</div>
                    </td>
                    <td>
                      <code>{member.email}</code>
                    </td>
                    <td>
                      {member.hospital_name ? (
                        <>
                          <strong>{member.hospital_code || `ID #${member.hospital_id}`}</strong>
                          <div className="portal-muted">
                            {member.hospital_name} (ID #{member.hospital_id})
                          </div>
                        </>
                      ) : (
                        <span className="portal-muted">Unassigned</span>
                      )}
                    </td>
                    <td>
                      <span className="portal-badge">{member.role}</span>
                    </td>
                    <td>
                      <span className={`portal-badge portal-badge--${member.is_active ? 'live' : 'danger'}`}>
                        {member.is_active ? 'Active' : 'Deactivated'}
                      </span>
                    </td>
                    <td className="portal-muted">{member.created_at ? formatDateTime(member.created_at) : '—'}</td>
                    <td>
                      <div className="portal-actions-row">
                        <button
                          type="button"
                          className="portal-btn-sm"
                          disabled={busy}
                          onClick={() => openResetModal(member)}
                        >
                          <KeyRound size={13} />
                          Reset Password
                        </button>
                        {member.is_active ? (
                          <button
                            type="button"
                            className="portal-btn-sm portal-btn-sm--danger"
                            disabled={busy}
                            onClick={() => openStatusModal(member)}
                          >
                            <UserX size={13} />
                            Deactivate
                          </button>
                        ) : (
                          <button
                            type="button"
                            className="portal-btn-sm portal-btn-sm--primary"
                            disabled={busy}
                            onClick={() => openStatusModal(member)}
                          >
                            <UserCheck size={13} />
                            Reactivate
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      <form className="portal-card" onSubmit={handleCreateAccount}>
        <div className="portal-card__header">
          <div>
            <h2 className="portal-card__title" style={{ display: 'flex', alignItems: 'center', gap: '0.45rem' }}>
              <UserPlus size={17} />
              Create Hospital Staff Account
            </h2>
            <div className="portal-muted">
              Local development &amp; demo provisioning: creates an active Argon2id Hospital Staff account bound
              directly to an approved hospital without SMTP or email links.
            </div>
          </div>
        </div>
        <div className="portal-form-grid">
          <div className="portal-field">
            <label htmlFor="prov-hosp">Target Approved Hospital</label>
            <select
              id="prov-hosp"
              className="portal-select"
              value={hospitalId}
              onChange={(e) => setHospitalId(e.target.value)}
              required
            >
              {(overview?.hospitals || []).map((h) => (
                <option key={h.hospital_id} value={String(h.hospital_id)}>
                  {h.hospital_code || `HOSP-${h.hospital_id}`} — {h.hospital_name} ({h.assigned_staff_count} staff)
                </option>
              ))}
            </select>
          </div>
          <div className="portal-field">
            <label htmlFor="prov-name">Staff Name</label>
            <input
              id="prov-name"
              className="portal-input"
              value={staffName}
              onChange={(e) => setStaffName(e.target.value)}
              placeholder="e.g. Dr. Priya Menon"
              required
            />
          </div>
          <div className="portal-field">
            <label htmlFor="prov-email">Staff Email</label>
            <input
              id="prov-email"
              className="portal-input"
              type="email"
              value={staffEmail}
              onChange={(e) => setStaffEmail(e.target.value)}
              placeholder="e.g. sparsh.desk@sern.local"
              required
            />
          </div>
          <div className="portal-field">
            <label htmlFor="prov-pass">Initial Password (min 8 chars)</label>
            <input
              id="prov-pass"
              className="portal-input"
              type="password"
              value={initialPassword}
              onChange={(e) => setInitialPassword(e.target.value)}
              placeholder="Set initial password"
              autoComplete="new-password"
              required
            />
          </div>
        </div>
        <div style={{ marginTop: '0.9rem' }}>
          <button type="submit" className="portal-btn-sm portal-btn-sm--primary" disabled={busy || loading}>
            <UserPlus size={14} />
            Create Hospital Staff Account
          </button>
        </div>
      </form>

      <div className="portal-card">
        <div className="portal-card__header">
          <h2 className="portal-card__title">Approved Hospitals &amp; Assigned Staff</h2>
        </div>
        <div className="portal-table-wrap">
          <table className="portal-table">
            <thead>
              <tr>
                <th>Hospital</th>
                <th>Staff Count</th>
                <th>Bound Staff Accounts</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {(overview?.hospitals || []).map((h) => (
                <tr key={h.hospital_id}>
                  <td>
                    <strong>
                      {h.hospital_code} — {h.hospital_name}
                    </strong>
                  </td>
                  <td>
                    <span className={`portal-badge portal-badge--${h.assigned_staff_count > 0 ? 'live' : 'warn'}`}>
                      {h.assigned_staff_count} {h.assigned_staff_count === 0 ? '(Missing Staff)' : 'Assigned'}
                    </span>
                  </td>
                  <td>
                    {h.assigned_staff.length === 0 ? (
                      <span className="portal-muted">No authorized staff bound</span>
                    ) : (
                      h.assigned_staff.map((u) => (
                        <div key={u.id} className="portal-muted">
                          #{u.id} {u.name} ({u.email})
                        </div>
                      ))
                    )}
                  </td>
                  <td>
                    <div className="portal-actions-row">
                      <button
                        type="button"
                        className="portal-btn-sm"
                        onClick={() => setHospitalId(String(h.hospital_id))}
                      >
                        Select Hospital
                      </button>
                      <select
                        aria-label={`Reassign staff to ${h.hospital_code}`}
                        className="portal-select"
                        style={{ width: 'auto' }}
                        value={reassignDraft[h.hospital_id] || ''}
                        onChange={(e) => setReassignDraft({ ...reassignDraft, [h.hospital_id]: e.target.value })}
                      >
                        <option value="">Reassign existing...</option>
                        {staffCandidates.map((c) => (
                          <option key={c.id} value={String(c.id)}>
                            #{c.id} {c.email}
                          </option>
                        ))}
                      </select>
                      <button
                        type="button"
                        className="portal-btn-sm"
                        disabled={busy || !reassignDraft[h.hospital_id]}
                        onClick={() => handleBindExistingStaff(h.hospital_id)}
                      >
                        Bind
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {(overview?.invitations || []).length > 0 && (
        <div className="portal-card">
          <div className="portal-card__header">
            <h2 className="portal-card__title">Existing Onboarding Invitations ({overview.invitations.length})</h2>
          </div>
          <div className="portal-table-wrap">
            <table className="portal-table">
              <thead>
                <tr>
                  <th>Hospital</th>
                  <th>Invitee</th>
                  <th>Status</th>
                  <th>Expires / Activated</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {overview.invitations.map((inv) => (
                  <tr key={inv.id}>
                    <td>
                      <strong>{inv.hospital_code}</strong>
                      <div className="portal-muted">{inv.hospital_name}</div>
                    </td>
                    <td>
                      <strong>{inv.staff_name}</strong>
                      <div className="portal-muted">{inv.staff_email}</div>
                    </td>
                    <td>
                      <span className={`portal-badge portal-badge--${getStatusTone(inv.status)}`}>{inv.status}</span>
                    </td>
                    <td className="portal-muted">
                      {inv.activated_at
                        ? `Activated ${formatDateTime(inv.activated_at)}`
                        : `Expires ${formatDateTime(inv.expires_at)}`}
                    </td>
                    <td className="portal-actions-row">
                      {inv.status === 'PENDING' && (
                        <button
                          type="button"
                          className="portal-btn-sm portal-btn-sm--danger"
                          disabled={busy}
                          onClick={() => handleRevoke(inv.id)}
                        >
                          <Ban size={13} />
                          Revoke
                        </button>
                      )}
                      {inv.status !== 'ACTIVATED' && (
                        <button
                          type="button"
                          className="portal-btn-sm"
                          disabled={busy}
                          onClick={() => handleReissue(inv.id)}
                        >
                          <RefreshCw size={13} />
                          Reissue
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {resetTarget && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="reset-pw-title"
          style={{
            position: 'fixed',
            inset: 0,
            background: 'rgba(6, 10, 18, 0.72)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            padding: '1rem',
            zIndex: 1200,
          }}
        >
          <form
            className="portal-card"
            onSubmit={handleResetPasswordSubmit}
            style={{ width: '100%', maxWidth: '480px', margin: 0 }}
          >
            <div className="portal-card__header">
              <div>
                <h3 id="reset-pw-title" className="portal-card__title">
                  Reset Staff Password
                </h3>
                <div className="portal-muted">
                  {resetTarget.name} (<code>{resetTarget.email}</code>) ·{' '}
                  {resetTarget.hospital_code || `Hospital #${resetTarget.hospital_id}`}
                </div>
              </div>
              <button
                type="button"
                className="portal-btn-sm"
                onClick={() => setResetTarget(null)}
                disabled={busy}
                aria-label="Close reset password dialog"
              >
                <X size={14} />
              </button>
            </div>

            <div className="portal-actions-row" style={{ marginBottom: '0.85rem' }}>
              <button
                type="button"
                className={`portal-btn-sm ${resetMode === 'manual' ? 'portal-btn-sm--primary' : ''}`}
                onClick={() => setResetMode('manual')}
              >
                Set Custom Password
              </button>
              <button
                type="button"
                className={`portal-btn-sm ${resetMode === 'generate' ? 'portal-btn-sm--primary' : ''}`}
                onClick={() => setResetMode('generate')}
              >
                Generate Temporary Password
              </button>
            </div>

            {resetMode === 'manual' ? (
              <div style={{ display: 'flex', flexDirection: 'column', gap: '0.7rem' }}>
                <div className="portal-field">
                  <label htmlFor="reset-new-pw">New Password (min 8 chars, letter + number/symbol)</label>
                  <input
                    id="reset-new-pw"
                    className="portal-input"
                    type="password"
                    value={resetNewPassword}
                    onChange={(e) => setResetNewPassword(e.target.value)}
                    autoComplete="new-password"
                    required
                  />
                </div>
                <div className="portal-field">
                  <label htmlFor="reset-confirm-pw">Confirm New Password</label>
                  <input
                    id="reset-confirm-pw"
                    className="portal-input"
                    type="password"
                    value={resetConfirmPassword}
                    onChange={(e) => setResetConfirmPassword(e.target.value)}
                    autoComplete="new-password"
                    required
                  />
                </div>
              </div>
            ) : (
              <div className="portal-banner portal-banner--warn" style={{ marginBottom: '0.7rem' }}>
                <span>
                  A strong random temporary password will be generated, hashed with Argon2id, and displayed once after
                  confirmation.
                </span>
              </div>
            )}

            <div className="portal-field" style={{ marginTop: '0.7rem' }}>
              <label htmlFor="reset-reason">Audit Reason (optional)</label>
              <input
                id="reset-reason"
                className="portal-input"
                value={resetReason}
                onChange={(e) => setResetReason(e.target.value)}
                placeholder="e.g. Operator requested credential reset"
              />
            </div>

            <div className="portal-muted" style={{ marginTop: '0.65rem' }}>
              Resetting the password immediately revokes all active HTTP and WebSocket sessions for this user.
            </div>

            <div className="portal-actions-row" style={{ marginTop: '1rem', justifyContent: 'flex-end' }}>
              <button type="button" className="portal-btn-sm" onClick={() => setResetTarget(null)} disabled={busy}>
                Cancel
              </button>
              <button type="submit" className="portal-btn-sm portal-btn-sm--primary" disabled={busy}>
                <KeyRound size={13} />
                {busy ? 'Resetting...' : 'Confirm Password Reset'}
              </button>
            </div>
          </form>
        </div>
      )}

      {statusTarget && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="status-modal-title"
          style={{
            position: 'fixed',
            inset: 0,
            background: 'rgba(6, 10, 18, 0.72)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            padding: '1rem',
            zIndex: 1200,
          }}
        >
          <form
            className="portal-card"
            onSubmit={handleStatusSubmit}
            style={{ width: '100%', maxWidth: '460px', margin: 0 }}
          >
            <div className="portal-card__header">
              <div>
                <h3 id="status-modal-title" className="portal-card__title">
                  {statusTarget.is_active ? 'Deactivate Staff Account' : 'Reactivate Staff Account'}
                </h3>
                <div className="portal-muted">
                  {statusTarget.name} (<code>{statusTarget.email}</code>) ·{' '}
                  {statusTarget.hospital_code || `Hospital #${statusTarget.hospital_id}`}
                </div>
              </div>
              <button
                type="button"
                className="portal-btn-sm"
                onClick={() => setStatusTarget(null)}
                disabled={busy}
                aria-label="Close status confirmation dialog"
              >
                <X size={14} />
              </button>
            </div>

            <div className={`portal-banner portal-banner--${statusTarget.is_active ? 'warn' : 'live'}`}>
              <span>
                {statusTarget.is_active
                  ? 'Deactivating immediately blocks login and revokes active sessions while preserving the user record and hospital binding.'
                  : 'Reactivating restores portal login access for this staff member under their existing hospital binding.'}
              </span>
            </div>

            <div className="portal-field" style={{ marginTop: '0.75rem' }}>
              <label htmlFor="status-reason">Audit Reason (optional)</label>
              <input
                id="status-reason"
                className="portal-input"
                value={statusReason}
                onChange={(e) => setStatusReason(e.target.value)}
                placeholder={statusTarget.is_active ? 'e.g. Shift handover / offboarding' : 'e.g. Returning to active duty'}
              />
            </div>

            <div className="portal-actions-row" style={{ marginTop: '1rem', justifyContent: 'flex-end' }}>
              <button type="button" className="portal-btn-sm" onClick={() => setStatusTarget(null)} disabled={busy}>
                Cancel
              </button>
              <button
                type="submit"
                className={`portal-btn-sm ${statusTarget.is_active ? 'portal-btn-sm--danger' : 'portal-btn-sm--primary'}`}
                disabled={busy}
              >
                {statusTarget.is_active ? <UserX size={13} /> : <UserCheck size={13} />}
                {busy
                  ? 'Updating...'
                  : statusTarget.is_active
                    ? 'Confirm Deactivation'
                    : 'Confirm Reactivation'}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  )
}
