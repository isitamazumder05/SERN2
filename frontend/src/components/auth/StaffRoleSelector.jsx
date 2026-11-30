import { useEffect, useId, useRef, useState } from 'react'
import { ChevronDown, Check } from 'lucide-react'
import { STAFF_ROLES } from '../../services/authService'
import './StaffRoleSelector.css'

export function StaffRoleSelector({ selectedRole, onChangeRole, disabled = false }) {
  const [isOpen, setIsOpen] = useState(false)
  const [activeIndex, setActiveIndex] = useState(() =>
    Math.max(
      0,
      STAFF_ROLES.findIndex((item) => item.value === selectedRole),
    ),
  )
  const containerRef = useRef(null)
  const buttonRef = useRef(null)
  const labelId = useId()
  const listboxId = useId()

  const activeOption = STAFF_ROLES.find((r) => r.value === selectedRole) || STAFF_ROLES[0]

  useEffect(() => {
    const idx = STAFF_ROLES.findIndex((item) => item.value === selectedRole)
    if (idx >= 0) {
      setActiveIndex(idx)
    }
  }, [selectedRole])

  useEffect(() => {
    if (!isOpen) return undefined
    const handleOutsideClick = (event) => {
      if (containerRef.current && !containerRef.current.contains(event.target)) {
        setIsOpen(false)
      }
    }
    document.addEventListener('mousedown', handleOutsideClick)
    return () => document.removeEventListener('mousedown', handleOutsideClick)
  }, [isOpen])

  const commitSelection = (index) => {
    const chosen = STAFF_ROLES[index]
    if (!chosen) return
    onChangeRole(chosen.value)
    setIsOpen(false)
    buttonRef.current?.focus()
  }

  const handleKeyDown = (event) => {
    if (disabled) return
    switch (event.key) {
      case 'ArrowDown': {
        event.preventDefault()
        if (!isOpen) {
          setIsOpen(true)
        } else {
          setActiveIndex((prev) => (prev + 1) % STAFF_ROLES.length)
        }
        break
      }
      case 'ArrowUp': {
        event.preventDefault()
        if (!isOpen) {
          setIsOpen(true)
        } else {
          setActiveIndex((prev) => (prev - 1 + STAFF_ROLES.length) % STAFF_ROLES.length)
        }
        break
      }
      case 'Home': {
        if (isOpen) {
          event.preventDefault()
          setActiveIndex(0)
        }
        break
      }
      case 'End': {
        if (isOpen) {
          event.preventDefault()
          setActiveIndex(STAFF_ROLES.length - 1)
        }
        break
      }
      case 'Enter':
      case ' ': {
        event.preventDefault()
        if (!isOpen) {
          setIsOpen(true)
        } else {
          commitSelection(activeIndex)
        }
        break
      }
      case 'Escape': {
        if (isOpen) {
          event.preventDefault()
          setIsOpen(false)
          buttonRef.current?.focus()
        }
        break
      }
      case 'Tab': {
        setIsOpen(false)
        break
      }
      default:
        break
    }
  }

  return (
    <div ref={containerRef} className={`role-selector ${isOpen ? 'is-open' : ''}`}>
      <span id={labelId} className="role-selector__label">
        Emergency Staff Role
      </span>

      <button
        ref={buttonRef}
        type="button"
        disabled={disabled}
        className="role-selector__trigger"
        aria-labelledby={labelId}
        aria-haspopup="listbox"
        aria-expanded={isOpen}
        aria-controls={listboxId}
        onClick={() => !disabled && setIsOpen((prev) => !prev)}
        onKeyDown={handleKeyDown}
      >
        <span className="role-selector__selected">
          <span className="role-selector__emoji" aria-hidden="true">
            {activeOption.emoji}
          </span>
          <span className="role-selector__text">{activeOption.label}</span>
        </span>
        <ChevronDown size={18} className="role-selector__chevron" aria-hidden="true" />
      </button>

      {isOpen && (
        <ul
          id={listboxId}
          role="listbox"
          aria-labelledby={labelId}
          tabIndex={-1}
          className="role-selector__menu"
          onKeyDown={handleKeyDown}
        >
          {STAFF_ROLES.map((option, index) => {
            const isSelected = option.value === selectedRole
            const isHighlighted = index === activeIndex
            return (
              <li
                key={option.value}
                role="option"
                aria-selected={isSelected}
                className={`role-selector__option ${isSelected ? 'is-selected' : ''} ${
                  isHighlighted ? 'is-highlighted' : ''
                }`}
                onMouseEnter={() => setActiveIndex(index)}
                onClick={() => commitSelection(index)}
              >
                <span className="role-selector__option-main">
                  <span className="role-selector__emoji" aria-hidden="true">
                    {option.emoji}
                  </span>
                  <span>{option.label}</span>
                </span>
                {isSelected && <Check size={16} className="role-selector__check" aria-hidden="true" />}
              </li>
            )
          })}
        </ul>
      )}
    </div>
  )
}
