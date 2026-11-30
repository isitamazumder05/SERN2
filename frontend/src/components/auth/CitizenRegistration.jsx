import { useState } from 'react'
import { User, Mail, Lock, ArrowLeft, UserCheck, AlertCircle, Info } from 'lucide-react'
import { FormField } from '../common/FormField'
import { authService } from '../../services/authService'
import { useAuth } from '../../hooks/useAuth'

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/

export function CitizenRegistration({ onBackToLogin, onSuccess }) {
  const { setAuthenticatedSession } = useAuth()
  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [fieldErrors, setFieldErrors] = useState({})
  const [submitError, setSubmitError] = useState('')
  const [isSubmitting, setIsSubmitting] = useState(false)

  const clearFieldError = (field) => {
    if (fieldErrors[field]) {
      setFieldErrors((prev) => ({ ...prev, [field]: '' }))
    }
  }

  const validate = () => {
    const errors = {}
    if (name.trim().length < 2) {
      errors.name = 'Full name must be at least 2 characters.'
    }
    if (!EMAIL_PATTERN.test(email.trim())) {
      errors.email = 'Please enter a valid email address.'
    }
    if (password.length < 6) {
      errors.password = 'Password must be at least 6 characters.'
    }
    if (!confirmPassword) {
      errors.confirmPassword = 'Please confirm your password.'
    } else if (confirmPassword !== password) {
      errors.confirmPassword = 'Passwords do not match.'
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
      const response = await authService.registerCitizen({
        name,
        email,
        password,
      })
      setAuthenticatedSession(response.token, response.user)
      onSuccess?.(response.user)
    } catch (err) {
      setSubmitError(err.message || 'Registration failed. Please review your details.')
    } finally {
      setIsSubmitting(false)
    }
  }

  return (
    <form className="auth-form" onSubmit={handleSubmit} noValidate>
      <div className="auth-form__intro">
        <h2>Citizen Registration</h2>
        <p>Create a Public Citizen account. Staff accounts cannot be self-registered.</p>
      </div>

      {submitError && (
        <div className="auth-alert auth-alert--error" role="alert">
          <AlertCircle size={17} aria-hidden="true" />
          <span>{submitError}</span>
        </div>
      )}

      <FormField
        label="Full Name"
        name="name"
        type="text"
        value={name}
        onChange={(e) => {
          setName(e.target.value)
          clearFieldError('name')
        }}
        placeholder="Aarav Sharma"
        autoComplete="name"
        required
        icon={User}
        error={fieldErrors.name}
        disabled={isSubmitting}
      />

      <FormField
        label="Email Address"
        name="email"
        type="email"
        value={email}
        onChange={(e) => {
          setEmail(e.target.value)
          clearFieldError('email')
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
          clearFieldError('password')
        }}
        placeholder="Minimum 6 characters"
        autoComplete="new-password"
        required
        icon={Lock}
        hint="Use at least 6 characters (8+ with letters and numbers recommended)."
        error={fieldErrors.password}
        disabled={isSubmitting}
      />

      <FormField
        label="Confirm Password"
        name="confirmPassword"
        type="password"
        value={confirmPassword}
        onChange={(e) => {
          setConfirmPassword(e.target.value)
          clearFieldError('confirmPassword')
        }}
        placeholder="Re-enter your password"
        autoComplete="new-password"
        required
        icon={Lock}
        error={fieldErrors.confirmPassword}
        disabled={isSubmitting}
      />

      <div className="auth-info-note">
        <Info size={15} aria-hidden="true" />
        <span>
          Contact number capture is omitted because the current backend User schema stores name,
          email, password hash, and role only.
        </span>
      </div>

      <button type="submit" className="btn btn-primary auth-submit" disabled={isSubmitting}>
        <UserCheck size={17} aria-hidden="true" />
        <span>{isSubmitting ? 'Creating Account...' : 'Create Citizen Account'}</span>
      </button>

      <div className="auth-form__footer">
        <button
          type="button"
          className="auth-inline-action"
          onClick={onBackToLogin}
          disabled={isSubmitting}
        >
          <ArrowLeft size={16} aria-hidden="true" />
          <span>Already registered? Back to Citizen Login</span>
        </button>
      </div>
    </form>
  )
}
