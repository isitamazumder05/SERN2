import { memo } from 'react'
import './ParallaxNetworkCanvas.css'

/**
 * Generates vertices for a flat-top hexagon centered at (cx, cy) with radius r.
 */
function hexPoints(cx, cy, r) {
  const pts = []
  for (let i = 0; i < 6; i += 1) {
    const angle = (Math.PI / 180) * (60 * i)
    pts.push(`${(cx + r * Math.cos(angle)).toFixed(1)},${(cy + r * Math.sin(angle)).toFixed(1)}`)
  }
  return pts.join(' ')
}

function hexVertices(cx, cy, r) {
  const pts = []
  for (let i = 0; i < 6; i += 1) {
    const angle = (Math.PI / 180) * (60 * i)
    pts.push({
      x: Number((cx + r * Math.cos(angle)).toFixed(1)),
      y: Number((cy + r * Math.sin(angle)).toFixed(1)),
    })
  }
  return pts
}

const HEX_CLUSTER = [
  // Left lavender zone
  { cx: 120, cy: 360, r: 52, tone: 'lavender', filled: true },
  { cx: 198, cy: 315, r: 52, tone: 'lavender', filled: false },
  { cx: 198, cy: 405, r: 52, tone: 'lavender', filled: false },
  { cx: 276, cy: 360, r: 52, tone: 'lavender', filled: true },
  { cx: 276, cy: 270, r: 52, tone: 'lavender', filled: false },
  { cx: 354, cy: 315, r: 52, tone: 'lavender', filled: false },
  { cx: 354, cy: 405, r: 52, tone: 'coral', filled: true },
  // Center-left rose transition
  { cx: 432, cy: 360, r: 52, tone: 'coral', filled: false },
  { cx: 510, cy: 315, r: 52, tone: 'coral', filled: true },
  { cx: 510, cy: 405, r: 52, tone: 'coral', filled: false },
  // Center coral-rose bridge (upper & lower flanks around hero title)
  { cx: 588, cy: 270, r: 52, tone: 'coral', filled: false },
  { cx: 666, cy: 225, r: 52, tone: 'coral', filled: true },
  { cx: 744, cy: 225, r: 52, tone: 'coral', filled: false },
  { cx: 822, cy: 270, r: 52, tone: 'coral', filled: false },
  { cx: 666, cy: 495, r: 52, tone: 'coral', filled: false },
  { cx: 744, cy: 495, r: 52, tone: 'coral', filled: true },
  // Center-right coral-to-lavender transition
  { cx: 900, cy: 315, r: 52, tone: 'coral', filled: false },
  { cx: 900, cy: 405, r: 52, tone: 'coral', filled: true },
  { cx: 978, cy: 360, r: 52, tone: 'coral', filled: false },
  { cx: 1056, cy: 315, r: 52, tone: 'lavender', filled: true },
  { cx: 1056, cy: 405, r: 52, tone: 'lavender', filled: false },
  // Right lavender zone
  { cx: 1134, cy: 360, r: 52, tone: 'lavender', filled: false },
  { cx: 1212, cy: 315, r: 52, tone: 'lavender', filled: true },
  { cx: 1212, cy: 405, r: 52, tone: 'lavender', filled: false },
  { cx: 1290, cy: 360, r: 52, tone: 'lavender', filled: true },
]

const CROSS_SILHOUETTES = [
  { x: 110, y: 265, size: 32, tone: 'lavender', outlined: false },
  { x: 255, y: 455, size: 42, tone: 'lavender', outlined: true },
  { x: 390, y: 215, size: 36, tone: 'coral', outlined: true },
  { x: 475, y: 465, size: 44, tone: 'coral', outlined: false },
  { x: 645, y: 155, size: 34, tone: 'coral', outlined: false },
  { x: 840, y: 175, size: 38, tone: 'coral', outlined: true },
  { x: 960, y: 465, size: 42, tone: 'coral', outlined: false },
  { x: 1105, y: 220, size: 38, tone: 'lavender', outlined: true },
  { x: 1265, y: 445, size: 46, tone: 'lavender', outlined: false },
]

export const ParallaxNetworkCanvas = memo(function ParallaxNetworkCanvas() {
  return (
    <div className="parallax-canvas" aria-hidden="true">
      {/* Atmospheric dusk / light-mode gradient field */}
      <div className="parallax-canvas__atmosphere" />

      {/* Layer 1: Faint aerial city road network & background hex tessellation */}
      <div
        className="parallax-layer parallax-layer--roads"
        style={{ '--p-scroll': 0.06, '--p-pointer': 12 }}
      >
        <svg viewBox="0 0 1440 820" preserveAspectRatio="xMidYMid slice" className="parallax-svg">
          <g className="road-grid">
            <path d="M-40 180 C 260 120, 480 280, 760 220 S 1220 110, 1500 210" />
            <path d="M-60 540 C 220 470, 420 620, 740 530 S 1180 430, 1500 540" />
            <path d="M180 -20 C 230 220, 190 460, 290 840" />
            <path d="M1180 -20 C 1110 240, 1210 510, 1080 840" />
            <path d="M460 80 L 980 680" strokeDasharray="6 10" />
            <path d="M980 90 L 450 690" strokeDasharray="6 10" />
          </g>
          <g className="hex-backdrop">
            <polygon points={hexPoints(160, 190, 82)} />
            <polygon points={hexPoints(300, 140, 74)} />
            <polygon points={hexPoints(1150, 170, 86)} />
            <polygon points={hexPoints(1290, 560, 78)} />
            <polygon points={hexPoints(210, 590, 72)} />
          </g>
        </svg>
      </div>

      {/* Layer 2: Soft translucent medical cross silhouettes */}
      <div
        className="parallax-layer parallax-layer--crosses"
        style={{ '--p-scroll': 0.14, '--p-pointer': 22 }}
      >
        <svg viewBox="0 0 1440 720" preserveAspectRatio="xMidYMid slice" className="parallax-svg">
          {CROSS_SILHOUETTES.map((c, idx) => {
            const arm = c.size * 0.34
            const half = c.size / 2
            const d = `M ${c.x - arm / 2} ${c.y - half} h ${arm} v ${half - arm / 2} h ${half - arm / 2} v ${arm} h ${-(half - arm / 2)} v ${half - arm / 2} h ${-arm} v ${-(half - arm / 2)} h ${-(half - arm / 2)} v ${-arm} h ${half - arm / 2} Z`
            return (
              <path
                key={idx}
                d={d}
                className={`medical-cross medical-cross--${c.tone} ${c.outlined ? 'is-outlined' : ''}`}
              />
            )
          })}
        </svg>
      </div>

      {/* Layer 3: Interconnected hexagonal network + illuminated emergency-response pathways */}
      <div
        className="parallax-layer parallax-layer--network"
        style={{ '--p-scroll': 0.24, '--p-pointer': 34 }}
      >
        <svg viewBox="0 0 1440 720" preserveAspectRatio="xMidYMid slice" className="parallax-svg">
          <g className="corridor-trails">
            <path
              d="M 120 360 L 276 360 L 354 315 L 510 315 L 666 225 L 744 225 L 900 315 L 1056 315 L 1212 315"
              className="corridor-trail corridor-trail--lavender"
            />
            <path
              d="M 198 405 L 354 405 L 432 360 L 510 405 L 666 495 L 744 495 L 900 405 L 1056 405 L 1290 360"
              className="corridor-trail corridor-trail--coral"
            />
          </g>

          <g>
            {HEX_CLUSTER.map((hex, idx) => (
              <polygon
                key={idx}
                points={hexPoints(hex.cx, hex.cy, hex.r)}
                className={`hex-cell hex-cell--${hex.tone} ${hex.filled ? 'is-filled' : ''}`}
              />
            ))}
          </g>

          <g>
            {HEX_CLUSTER.filter((_, idx) => idx % 2 === 0).flatMap((hex, hexIdx) =>
              hexVertices(hex.cx, hex.cy, hex.r)
                .filter((_, vIdx) => vIdx % 2 === 0)
                .map((pt, vIdx) => (
                  <circle
                    key={`${hexIdx}-${vIdx}`}
                    cx={pt.x}
                    cy={pt.y}
                    r="3.2"
                    className={`hex-node hex-node--${hex.tone}`}
                  />
                )),
            )}
          </g>
        </svg>
      </div>

      {/* Layer 4: Healthcare & Emergency Response Symbols at staggered depths */}
      <div
        className="parallax-layer parallax-layer--icons"
        style={{ '--p-scroll': 0.35, '--p-pointer': 44 }}
      >
        <svg viewBox="0 0 1440 720" preserveAspectRatio="xMidYMid slice" className="parallax-svg">
          {/* Far Left: Clinical Capsule / Medication (cx 120, cy 360) */}
          <g transform="translate(120, 360) rotate(-32)" className="symbol-badge symbol-badge--lavender">
            <rect x="-14" y="-6.5" width="28" height="13" rx="6.5" fill="none" stroke="currentColor" strokeWidth="2.1" />
            <path d="M0 -6.5 H7.5 A6.5 6.5 0 0 1 7.5 6.5 H0 Z" fill="currentColor" opacity="0.86" />
          </g>

          {/* Left: Ambulance / Fleet Node (cx 198, cy 315) */}
          <g transform="translate(198, 315)" className="symbol-badge symbol-badge--lavender">
            <rect x="-18" y="-10" width="24" height="17" rx="3" fill="currentColor" opacity="0.9" />
            <path d="M6 -5 H14 L18 1 V7 H6 Z" fill="currentColor" opacity="0.72" />
            <path d="M-9 -1.5 H-3 M-6 -4.5 V1.5" stroke="var(--bg-canvas)" strokeWidth="2.2" strokeLinecap="round" />
            <circle cx="-9" cy="9" r="3.4" fill="currentColor" />
            <circle cx="11" cy="9" r="3.4" fill="currentColor" />
          </g>

          {/* Left-mid: Care & Response Team (cx 276, cy 360) */}
          <g transform="translate(276, 360)" className="symbol-badge symbol-badge--lavender">
            <circle cx="0" cy="-6" r="4.5" fill="currentColor" opacity="0.9" />
            <circle cx="-10" cy="-3" r="3.5" fill="currentColor" opacity="0.72" />
            <circle cx="10" cy="-3" r="3.5" fill="currentColor" opacity="0.72" />
            <path d="M-6 11 C-6 5 -3.5 3 0 3 C3.5 3 6 5 6 11 Z" fill="currentColor" opacity="0.9" />
            <path d="M-15 11 C-15 6.5 -12.5 5 -10 5 C-8.5 5 -7.5 5.5 -6.8 6.5" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
            <path d="M15 11 C15 6.5 12.5 5 10 5 C8.5 5 7.5 5.5 6.8 6.5" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
          </g>

          {/* Left-mid: Heartbeat / Patient Vitals (cx 354, cy 405) */}
          <g transform="translate(354, 405)" className="symbol-badge symbol-badge--coral">
            <path
              d="M0 15 C-14 5 -19 -4 -14 -12 C-9 -19 0 -14 0 -8 C0 -14 9 -19 14 -12 C19 -4 14 5 0 15 Z"
              fill="currentColor"
              opacity="0.88"
            />
            <path
              d="M-11 -1 H-5 L-2 -7 L2 6 L5 -2 H11"
              fill="none"
              stroke="var(--bg-canvas)"
              strokeWidth="2"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </g>

          {/* Upper-center: Paramedic / First Responder Emblem (cx 666, cy 225) */}
          <g transform="translate(666, 225)" className="symbol-badge symbol-badge--coral">
            <circle cx="0" cy="-7" r="7.5" fill="currentColor" opacity="0.9" />
            <path d="M-14 15 C-14 6 -8 2 0 2 C8 2 14 6 14 15 Z" fill="currentColor" opacity="0.88" />
            <path d="M-3 -7 H3 M0 -10 V-4" stroke="var(--bg-canvas)" strokeWidth="1.8" strokeLinecap="round" />
          </g>

          {/* Lower-center: Traffic Signal Preemption / Route Sync (cx 744, cy 495) */}
          <g transform="translate(744, 495)" className="symbol-badge symbol-badge--coral">
            <rect x="-8" y="-17" width="16" height="34" rx="5" fill="none" stroke="currentColor" strokeWidth="2.2" />
            <circle cx="0" cy="-8" r="3.2" fill="currentColor" opacity="0.35" />
            <circle cx="0" cy="0" r="3.2" fill="currentColor" opacity="0.55" />
            <circle cx="0" cy="8" r="3.8" fill="currentColor" />
          </g>

          {/* Right-mid: Telemetry Diagnostics Monitor (cx 900, cy 405) */}
          <g transform="translate(900, 405)" className="symbol-badge symbol-badge--coral">
            <rect x="-17" y="-13" width="34" height="22" rx="3.5" fill="none" stroke="currentColor" strokeWidth="2.2" />
            <path
              d="M-11 -2 H-5 L-2 -8 L2 4 L5 -3 H11"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
            <path d="M-6 13 H6 M0 9 V13" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" />
          </g>

          {/* Right: Medical Kit / Trauma Unit Readiness (cx 1056, cy 315) */}
          <g transform="translate(1056, 315)" className="symbol-badge symbol-badge--lavender">
            <rect x="-16" y="-9" width="32" height="23" rx="4" fill="currentColor" opacity="0.9" />
            <path d="M-7 -9 V-13 C-7 -15 -5 -16 -3 -16 H3 C5 -16 7 -15 7 -13 V-9" fill="none" stroke="currentColor" strokeWidth="2.2" />
            <path d="M-5 2.5 H5 M0 -2.5 V7.5" stroke="var(--bg-canvas)" strokeWidth="2.5" strokeLinecap="round" />
          </g>

          {/* Right-outer: Diagnostics / Signal Analysis (cx 1212, cy 315) */}
          <g transform="translate(1212, 315)" className="symbol-badge symbol-badge--lavender">
            <path d="M-4 -14 L6 -4 L2 0 L-8 -10 Z" fill="currentColor" opacity="0.88" />
            <path d="M2 -2 C10 -2 13 6 10 12 H-11" fill="none" stroke="currentColor" strokeWidth="2.3" strokeLinecap="round" />
            <circle cx="-1" cy="6" r="2.6" fill="currentColor" />
          </g>

          {/* Far Right: Hospital Cross Beacon (cx 1290, cy 360) */}
          <g transform="translate(1290, 360)" className="symbol-badge symbol-badge--lavender">
            <path
              d="M-5 -15 H5 V-5 H15 V5 H5 V15 H-5 V5 H-15 V-5 H-5 Z"
              fill="currentColor"
              opacity="0.9"
            />
          </g>
        </svg>
      </div>

      {/* Layer 5: Subtle foreground coordinate pins */}
      <div
        className="parallax-layer parallax-layer--foreground"
        style={{ '--p-scroll': 0.46, '--p-pointer': 54 }}
      >
        <svg viewBox="0 0 1440 720" preserveAspectRatio="xMidYMid slice" className="parallax-svg">
          <g className="foreground-pins">
            <circle cx="145" cy="210" r="4" className="pin-pulse pin-pulse--lavender" />
            <circle cx="510" cy="220" r="4" className="pin-pulse pin-pulse--coral" />
            <circle cx="930" cy="510" r="4" className="pin-pulse pin-pulse--coral" />
            <circle cx="1235" cy="215" r="4" className="pin-pulse pin-pulse--lavender" />
          </g>
        </svg>
      </div>

      {/* Central focal scrim ensuring crisp typography legibility in both themes */}
      <div className="parallax-canvas__scrim" />
    </div>
  )
})
