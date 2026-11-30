import { useEffect, useState } from 'react'
import { AlertCircle, Building2, CheckCircle2, KeyRound, Lock, LogIn } from 'lucide-react'
import { authService } from '../../services/authService'
import { FormField } from '../common/FormField'
import './LoginPage.css'

export function HospitalStaffActivationPage({ onNavigateStaffLogin, onReturnHome }) {
  const [token] = useState(() => {
    if (typeof window === 'undefined') return ''
    return new URLSearchParams(window.location.search).get('token') || ''
  })
  const [checking, setChecking] = useState(true)
  const [inviteInfo, setInviteInfo] = useState(null)
  const [validationError, setValidationError] = useState('')

  const [password, setPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [submitError, setSubmitError] = useState('')
  const [activated, setActivated] = useState(null)

  useEffect(() => {
    let active = true
    async function check() {
      if (!token.trim()) {
        if (active) {
          setValidationError('No activation token provided in the URL.')
          setChecking(false)
        }
        return
      }
      try {
        const res = await authService.validateStaffInvitation(token.trim())
        if (active) setInviteInfo(res)
      } catch (err) {
        if (active) setValidationError(err?.message || 'Activation token is invalid, expired, or revoked.')
      } finally {
        if (active) setChecking(false)
      }
    }
    check()
    return () => {
      active = false
    }
  }, [token])

  const handleActivate = async (evt) => {
    evt.preventDefault()
    setSubmitError('')
    if (password.length < 8) {
      setSubmitError('Password must be at least 8 characters.')
      return
    }
    if (password !== confirmPassword) {
      setSubmitError('Passwords do not match.')
      return
    }
    setSubmitting(true)
    try {
      const res = await authService.activateStaffAccount({
        token: token.trim(),
        password,
      })
      setActivated(res)
    } catch (err) {
      setSubmitError(err?.message || 'Account activation failed.')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <main id="main-content" className="login-page">
      <div className="container login-page__grid" style={{ maxWidth: 620 }}>
        <section className="login-panel glass-panel" style={{ width: '100%' }}>
          <div className="auth-form__intro">
            <h1 style={{ fontSize: '1.5rem', marginBottom: '0.35rem' }}>
              Hospital Staff Account Activation
            </h1>
            <p>Activate your authorized Hospital Trauma Desk account with your own password.</p>
          </div>

          {checking ? (
            <div className="auth-demo-notice">
              <KeyRound size={17} aria-hidden="true" />
              <div>Validating single-use activation link...</div>
            </div>
          ) : validationError ? (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '0.9rem' }}>
              <div className="auth-alert auth-alert--error" role="alert">
                <AlertCircle size={17} aria-hidden="true" />
                <span>{validationError}</span>
              </div>
              <button type="button" className="btn btn-secondary" onClick={onReturnHome}>
                Return to Home
              </button>
            </div>
          ) : activated ? (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '0.9rem' }}>
              <div className="auth-demo-notice" role="status">
                <CheckCircle2 size={18} aria-hidden="true" />
                <div>
                  <strong>Account Activated</strong>
                  <p>
                    {activated.email} is now active and bound to{' '}
                    <strong>
                      {activated.hospital_name} ({activated.hospital_code})
                    </strong>
                    .
                  </p>
                  <p style={{ marginTop: '0.35rem' }}>
                    Sign in under <strong>Hospital Trauma Unit Desk</strong> using Hospital ID{' '}
                    <code>{activated.hospital_code}</code>.
                  </p>
                </div>
              </div>
              <button type="button" className="btn btn-primary" onClick={onNavigateStaffLogin}>
                <LogIn size={16} aria-hidden="true" />
                <span>Proceed to Staff Login</span>
              </button>
            </div>
          ) : (
            <form className="auth-form" onSubmit={handleActivate} noValidate>
              <div className="auth-demo-notice">
                <Building2 size={17} aria-hidden="true" />
                <div>
                  <strong>
                    {inviteInfo.hospital_name} ({inviteInfo.hospital_code})
                  </strong>
                  <p>
                    Invited Staff: {inviteInfo.staff_name} ({inviteInfo.staff_email})
                  </p>
                </div>
              </div>

              {submitError && (
                <div className="auth-alert auth-alert--error" role="alert">
                  <AlertCircle size={17} aria-hidden="true" />
                  <span>{submitError}</span>
                </div>
              )}

              <FormField
                label="Create Password (min 8 characters)"
                name="activatePassword"
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="Enter a strong password"
                autoComplete="new-password"
                required
                icon={Lock}
                disabled={submitting}
              />

              <FormField
                label="Confirm Password"
                name="activateConfirmPassword"
                type="password"
                value={confirmPassword}
                onChange={(e) => setConfirmPassword(e.target.value)}
                placeholder="Re-enter password"
                autoComplete="new-password"
                required
                icon={Lock}
                disabled={submitting}
              />

              <button type="submit" className="btn btn-primary auth-submit" disabled={submitting}>
                <CheckCircle2 size={17} aria-hidden="true" />
                <span>{submitting ? 'Activating Account...' : 'Activate Hospital Staff Account'}</span>
              </button>
            </form>
          )}
        </section>
      </div>
    </main>
  )
}
