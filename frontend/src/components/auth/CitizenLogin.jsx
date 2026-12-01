import { useState } from 'react'
import { Mail, Lock, LogIn, UserPlus, AlertCircle } from 'lucide-react'
import { FormField } from '../common/FormField'
import { authService } from '../../services/authService'
import { useAuth } from '../../hooks/useAuth'

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/

export function CitizenLogin({ onSwitchToRegister, onSuccess }) {
  const { setAuthenticatedSession } = useAuth()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [fieldErrors, setFieldErrors] = useState({})
  const [submitError, setSubmitError] = useState('')
  const [isSubmitting, setIsSubmitting] = useState(false)

  const validate = () => {
    const nextErrors = {}
    if (!EMAIL_PATTERN.test(email.trim())) {
      nextErrors.email = 'Please enter a valid email address.'
    }
    if (!password) {
      nextErrors.password = 'Password is required.'
    }
    setFieldErrors(nextErrors)
    return Object.keys(nextErrors).length === 0
  }

  const handleSubmit = async (event) => {
    event.preventDefault()
    setSubmitError('')
    if (!validate()) return

    setIsSubmitting(true)
    try {
      const response = await authService.loginCitizen({ email, password })
      setAuthenticatedSession(response.token, response.user)
      onSuccess?.(response.user)
    } catch (err) {
      setSubmitError(err.message || 'Unable to sign in. Please check your credentials.')
    } finally {
      setIsSubmitting(false)
    }
  }

  return (
    <form className="auth-form" onSubmit={handleSubmit} noValidate>
      <div className="auth-form__intro">
        <h2>Citizen Sign In</h2>
        <p>Access SERN public emergency notifications and citizen reporting portal.</p>
      </div>

      {submitError && (
        <div className="auth-alert auth-alert--error" role="alert">
          <AlertCircle size={17} aria-hidden="true" />
          <span>{submitError}</span>
        </div>
      )}

      <FormField
        label="Email Address"
        name="email"
        type="email"
        value={email}
        onChange={(e) => {
          setEmail(e.target.value)
          if (fieldErrors.email) setFieldErrors((prev) => ({ ...prev, email: '' }))
        }}
        placeholder="citizen@example.com"
        autoComplete="email"
        required
        icon={Mail}
        error={fieldErrors.email}
        disabled={isSubmitting}
      />

      <FormField
        label="Password"
        name="password"
        type="password"
        value={password}
        onChange={(e) => {
          setPassword(e.target.value)
          if (fieldErrors.password) setFieldErrors((prev) => ({ ...prev, password: '' }))
        }}
        placeholder="Enter your password"
        autoComplete="current-password"
        required
        icon={Lock}
        error={fieldErrors.password}
        disabled={isSubmitting}
      />

      <button type="submit" className="btn btn-primary auth-submit" disabled={isSubmitting}>
        <LogIn size={17} aria-hidden="true" />
        <span>{isSubmitting ? 'Signing In...' : 'Login as Citizen'}</span>
      </button>

      <div className="auth-form__footer">
        <button
          type="button"
          className="auth-inline-action"
          onClick={onSwitchToRegister}
          disabled={isSubmitting}
        >
          <UserPlus size={16} aria-hidden="true" />
          <span>New Applicant? Register here.</span>
        </button>

        <p className="auth-form__note">
          Password reset emails are not yet enabled in the backend service.
        </p>
      </div>
    </form>
  )
}
