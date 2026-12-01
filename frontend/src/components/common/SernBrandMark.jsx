import { useId } from 'react'

/**
 * Geometric SERN emblem combining hexagonal network structure with an ECG pulse vector.
 */
export function SernBrandMark({ size = 34, className = '' }) {
  const gradId = useId()

  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 48 48"
      fill="none"
      aria-hidden="true"
      className={className}
    >
      <defs>
        <linearGradient id={gradId} x1="4" y1="6" x2="44" y2="42" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="var(--accent-lavender)" />
          <stop offset="55%" stopColor="var(--accent-coral)" />
          <stop offset="100%" stopColor="var(--accent-rose)" />
        </linearGradient>
      </defs>
      <polygon
        points="24,3 42,13.5 42,34.5 24,45 6,34.5 6,13.5"
        fill="var(--bg-surface-glass-strong)"
        stroke={`url(#${gradId})`}
        strokeWidth="2.4"
      />
      <polygon
        points="24,8.5 37,16 37,32 24,39.5 11,32 11,16"
        fill="var(--accent-coral-soft)"
        stroke="var(--border-subtle)"
        strokeWidth="1"
      />
      <path
        d="M12.5 24.5H18L21 17.5L25 31L28.5 21.5L30.8 24.5H35.5"
        stroke={`url(#${gradId})`}
        strokeWidth="2.5"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <circle cx="24" cy="3" r="2.2" fill="var(--accent-lavender)" />
      <circle cx="42" cy="13.5" r="2.2" fill="var(--accent-coral)" />
      <circle cx="6" cy="34.5" r="2.2" fill="var(--accent-lavender)" />
    </svg>
  )
}
