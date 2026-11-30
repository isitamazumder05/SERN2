import { useId, useState } from 'react'
import { Eye, EyeOff } from 'lucide-react'
import './FormField.css'

export function FormField({
  label,
  type = 'text',
  name,
  value,
  onChange,
  placeholder,
  autoComplete,
  required = false,
  error = '',
  hint = '',
  icon: Icon = null,
  disabled = false,
}) {
  const id = useId()
  const [showPassword, setShowPassword] = useState(false)
  const isPassword = type === 'password'
  const inputType = isPassword && showPassword ? 'text' : type
  const errorId = `${id}-error`
  const hintId = `${id}-hint`

  const describedBy =
    [error ? errorId : null, hint ? hintId : null].filter(Boolean).join(' ') || undefined

  return (
    <div className={`form-field ${error ? 'has-error' : ''}`}>
      <label className="form-field__label" htmlFor={id}>
        <span>{label}</span>
        {required && (
          <span className="form-field__req" aria-hidden="true">
            *
          </span>
        )}
      </label>

      <div className="form-field__control">
        {Icon && (
          <span className="form-field__icon" aria-hidden="true">
            <Icon size={17} strokeWidth={1.9} />
          </span>
        )}
        <input
          id={id}
          name={name}
          type={inputType}
          value={value}
          onChange={onChange}
          placeholder={placeholder}
          autoComplete={autoComplete}
          required={required}
          disabled={disabled}
          aria-invalid={Boolean(error)}
          aria-describedby={describedBy}
          className={`form-field__input ${Icon ? 'has-icon' : ''} ${isPassword ? 'has-toggle' : ''}`}
        />
        {isPassword && (
          <button
            type="button"
            className="form-field__toggle"
            onClick={() => setShowPassword((prev) => !prev)}
            aria-label={showPassword ? 'Hide password' : 'Show password'}
            tabIndex={0}
          >
            {showPassword ? <EyeOff size={16} /> : <Eye size={16} />}
          </button>
        )}
      </div>

      {hint && !error && (
        <p id={hintId} className="form-field__hint">
          {hint}
        </p>
      )}
      {error && (
        <p id={errorId} className="form-field__error" role="alert">
          {error}
        </p>
      )}
    </div>
  )
}
