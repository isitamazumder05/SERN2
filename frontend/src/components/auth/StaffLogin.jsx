import { useState } from 'react'
import { Mail, Lock, BadgeCheck, ShieldAlert, AlertCircle, LogIn } from 'lucide-react'
import { FormField } from '../common/FormField'
import { StaffRoleSelector } from './StaffRoleSelector'
import { STAFF_ROLES, authService } from '../../services/authService'
import { useAuth } from '../../hooks/useAuth'

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/

export function StaffLogin({ onSuccess }) {
  const { setAuthenticatedSession } = useAuth()
  const [selectedRole, setSelectedRole] = useState(STAFF_ROLES[0].value)
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [credentialId, setCredentialId] = useState('')
  const [fieldErrors, setFieldErrors] = useState({})
  const [submitError, setSubmitError] = useState('')
  const [isSubmitting, setIsSubmitting] = useState(false)

  const roleMeta = STAFF_ROLES.find((r) => r.value === selectedRole) || STAFF_ROLES[0]
  const requiresCredentialId = selectedRole === 'Administrator'

  const handleRoleChange = (nextRole) => {
    setSelectedRole(nextRole)
    setCredentialId('')
    setFieldErrors({})
    setSubmitError('')
  }

  const clearError = (field) => {
    if (fieldErrors[field]) {
      setFieldErrors((prev) => ({ ...prev, [field]: '' }))
    }
  }

  const validate = () => {
    const errors = {}
    if (!EMAIL_PATTERN.test(email.trim())) {
      errors.email = 'Please enter a valid staff email address.'
    }
    if (!password) {
      errors.password = 'Password is required.'
    }
    if (requiresCredentialId && !credentialId.trim()) {
      errors.credentialId = `${roleMeta.idLabel} is required.`
    }
    setFieldErrors(errors)
    return Object.keys(errors).length === 0
  }

  const handleSubmit = async (event) => {
    event.preventDefault()
    setSubmitError('')
    if (!validate()) return

    setIsSubmitting(true)
    try {
      const response = await authService.loginStaff({
        email,
        password,
        role: selectedRole,
        credentialId: requiresCredentialId ? credentialId : undefined,
      })
      setAuthenticatedSession(response.token, response.user)
      onSuccess?.(response.user)
    } catch (err) {
      setSubmitError(
        err.message || 'Staff authentication failed. Verify role, email, password, and ID.',
      )
    } finally {
      setIsSubmitting(false)
    }
  }

  return (
    <form className="auth-form" onSubmit={handleSubmit} noValidate>
      <div className="auth-form__intro">
        <h2>Emergency Services &amp; Staff Access</h2>
        <p>Select your assigned operational role and sign in with authorized credentials.</p>
      </div>

      <div className="auth-demo-notice" role="note">
        <ShieldAlert size={17} aria-hidden="true" />
        <div>
          <strong>Demonstration Accounts Only</strong>
          <p>
            Initial staff login validates against server-side environment demo credentials, not
            production authentication. Public staff self-registration is disabled.
          </p>
        </div>
      </div>

      {submitError && (
        <div className="auth-alert auth-alert--error" role="alert">
          <AlertCircle size={17} aria-hidden="true" />
          <span>{submitError}</span>
        </div>
      )}

      <StaffRoleSelector
        selectedRole={selectedRole}
        onChangeRole={handleRoleChange}
        disabled={isSubmitting}
      />

      {/* Dynamically mounts only the selected role's fields */}
      <div key={selectedRole} className="staff-role-fields">
        <FormField
          label="Staff Email"
          name="staffEmail"
          type="email"
          value={email}
          onChange={(e) => {
            setEmail(e.target.value)
            clearError('email')
          }}
          placeholder="staff.unit@sern.local"
          autoComplete="username"
          required
          icon={Mail}
          error={fieldErrors.email}
          disabled={isSubmitting}
        />

        <FormField
          label="Password"
          name="staffPassword"
          type="password"
          value={password}
          onChange={(e) => {
            setPassword(e.target.value)
            clearError('password')
          }}
          placeholder="Enter staff password"
          autoComplete="current-password"
          required
          icon={Lock}
          error={fieldErrors.password}
          disabled={isSubmitting}
        />

        {requiresCredentialId && (
          <FormField
            label={roleMeta.idLabel}
            name="credentialId"
            type="text"
            value={credentialId}
            onChange={(e) => {
              setCredentialId(e.target.value)
              clearError('credentialId')
            }}
            placeholder={roleMeta.idPlaceholder}
            autoComplete="off"
            required
            icon={BadgeCheck}
            hint={roleMeta.idHelp}
            error={fieldErrors.credentialId}
            disabled={isSubmitting}
          />
        )}
      </div>

      <button type="submit" className="btn btn-primary auth-submit" disabled={isSubmitting}>
        <LogIn size={17} aria-hidden="true" />
        <span>
          {isSubmitting ? 'Verifying Credentials...' : `Sign In as ${roleMeta.shortLabel}`}
        </span>
      </button>
    </form>
  )
}
