import { useEffect, useRef, useState } from 'react'
import {
  ArrowRight,
  BellRing,
  Cpu,
  Hospital,
  Navigation,
  ShieldCheck,
  TrafficCone,
  Truck,
} from 'lucide-react'
import './FeaturesSection.css'

const CAPABILITIES = [
  {
    id: 'ml-detection',
    step: '01',
    icon: Cpu,
    tone: 'coral',
    title: 'AI-Based Accident Detection',
    shortLabel: 'AI Detection',
    statusLabel: 'Implemented · Random Forest & Simulator Active',
    statusTone: 'live',
    description:
      'Evaluates 29-feature vehicle accelerometer, gyroscope, and GPS speed telemetry using a trained Random Forest classifier to flag crash risk.',
    limitationNote:
      'Advisory decision support only — requires explicit human Administrator verification before any dispatch.',
    ecosystemLink: 'Telemetry Signals → ML Risk Advisory → Admin Verification Queue',
  },
  {
    id: 'traffic-monitoring',
    step: '02',
    icon: TrafficCone,
    tone: 'lavender',
    title: 'Intelligent Traffic Monitoring',
    shortLabel: 'Traffic Signals',
    statusLabel: 'Partial · Seeded Corridors & Signal State',
    statusTone: 'warn',
    description:
      'Tracks junction signals and emergency corridor preemption states so dispatchers can account for intersection congestion.',
    limitationNote:
      'Models seeded Bengaluru junctions; external live municipal traffic-camera feeds are not integrated.',
    ecosystemLink: 'Junction State → Congestion Context → Preemption Corridor',
  },
  {
    id: 'route-coordination',
    step: '03',
    icon: Navigation,
    tone: 'coral',
    title: 'Emergency Route Coordination',
    shortLabel: 'OSM Routing',
    statusLabel: 'Implemented · OSM Road-Network Active',
    statusTone: 'live',
    description:
      'Computes road-network paths on OpenStreetMap graphs and previews dispatch impact in a non-mutating simulator before unit assignment.',
    limitationNote:
      'Travel times are road-network estimates when live traffic telemetry is unavailable.',
    ecosystemLink: 'Incident Coordinates → OSM Road Graph → Ambulance-to-Hospital Leg',
  },
  {
    id: 'fleet-management',
    step: '04',
    icon: Truck,
    tone: 'lavender',
    title: 'Ambulance Fleet Management',
    shortLabel: 'Fleet Control',
    statusLabel: 'Implemented · Onboarding, GPS & Dispatch Active',
    statusTone: 'live',
    description:
      'Manages staff registration approval, unit availability, timestamped GPS freshness, and atomic assignment without double-booking.',
    limitationNote:
      'Approved units become dispatch-eligible only after explicitly reporting GPS freshness and AVAILABLE status.',
    ecosystemLink: 'Unit Registration → Admin Approval → Live GPS & Mission Lifecycle',
  },
  {
    id: 'hospital-coordination',
    step: '05',
    icon: Hospital,
    tone: 'coral',
    title: 'Hospital and Trauma Unit Coordination',
    shortLabel: 'Hospital Network',
    statusLabel: 'Implemented · Capacity & Handover Active',
    statusTone: 'live',
    description:
      'Coordinates hospital onboarding approval, timestamped General/ICU/Trauma bed capacity, incoming case acceptance, and patient handover.',
    limitationNote:
      'Hospital bed counts rely on explicit staff updates; stale or unreported capacities are flagged clearly.',
    ecosystemLink: 'Hospital Approval → Live Bed Capacity → Incoming Acceptance & Handover',
  },
  {
    id: 'notifications',
    step: '06',
    icon: BellRing,
    tone: 'lavender',
    title: 'Emergency Notifications',
    shortLabel: 'Live Alerts',
    statusLabel: 'Implemented · In-App & WebSocket Live',
    statusTone: 'live',
    description:
      'Delivers role-scoped dispatch, onboarding, and handover notifications in real time over authenticated WebSocket channels.',
    limitationNote:
      'External SMS and mobile push delivery require configured Twilio or Firebase credentials; simulated runs stay isolated.',
    ecosystemLink: 'Operational Event → Role-Scoped Filter → WebSocket & Alert Log',
  },
  {
    id: 'admin-monitoring',
    step: '07',
    icon: ShieldCheck,
    tone: 'coral',
    title: 'Centralized Administrative Monitoring',
    shortLabel: 'Command Center',
    statusLabel: 'Implemented · Operations Portal & Audits Active',
    statusTone: 'live',
    description:
      'Unifies incident verification, resource onboarding coordination, dispatch approval, analytics charts, CSV/PDF exports, and immutable audit logs.',
    limitationNote:
      'Every high-impact operational transition requires explicit Administrator authorization.',
    ecosystemLink: 'All Network Nodes → Human Oversight → Immutable Audit Trail',
  },
]

const RING_RADIUS = 122
const RING_CENTER = 160
const RING_CIRCUMFERENCE = 2 * Math.PI * RING_RADIUS

export function FeaturesSection() {
  const trackRef = useRef(null)
  const stageRef = useRef(null)
  const [activeIndex, setActiveIndex] = useState(0)
  const [scrollProgress, setScrollProgress] = useState(0)

  useEffect(() => {
    const track = trackRef.current
    if (!track) return undefined

    let rafId = null

    const updateFromScroll = () => {
      rafId = null
      const rect = track.getBoundingClientRect()
      const scrollable = track.offsetHeight - window.innerHeight
      if (scrollable <= 16) return

      const raw = -rect.top / scrollable
      const clamped = Math.max(0, Math.min(1, raw))
      const nextIndex = Math.min(CAPABILITIES.length - 1, Math.floor(clamped * CAPABILITIES.length))

      setActiveIndex((prev) => (prev === nextIndex ? prev : nextIndex))
      setScrollProgress((prev) => (Math.abs(prev - clamped) > 0.005 ? clamped : prev))
      if (stageRef.current) {
        stageRef.current.style.setProperty('--cap-progress', clamped.toFixed(4))
      }
    }

    const onScroll = () => {
      if (rafId !== null) return
      rafId = window.requestAnimationFrame(updateFromScroll)
    }

    updateFromScroll()
    window.addEventListener('scroll', onScroll, { passive: true })
    window.addEventListener('resize', onScroll, { passive: true })
    return () => {
      window.removeEventListener('scroll', onScroll)
      window.removeEventListener('resize', onScroll)
      if (rafId !== null) window.cancelAnimationFrame(rafId)
    }
  }, [])

  const scrollToCapability = (targetIdx) => {
    const track = trackRef.current
    if (!track) return
    const clampedIdx = Math.max(0, Math.min(CAPABILITIES.length - 1, targetIdx))
    setActiveIndex(clampedIdx)

    const scrollable = track.offsetHeight - window.innerHeight
    if (scrollable <= 16) {
      const card = document.getElementById(`capability-panel-${CAPABILITIES[clampedIdx].id}`)
      card?.scrollIntoView({ behavior: 'smooth', block: 'center' })
      return
    }

    const trackTop = window.scrollY + track.getBoundingClientRect().top
    const targetProgress = (clampedIdx + 0.5) / CAPABILITIES.length
    const targetY = trackTop + scrollable * targetProgress
    const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches
    window.scrollTo({ top: targetY, behavior: reduced ? 'auto' : 'smooth' })
  }

  const handleKeyDown = (event) => {
    if (event.key === 'ArrowRight' || event.key === 'ArrowDown') {
      event.preventDefault()
      scrollToCapability(activeIndex + 1)
    } else if (event.key === 'ArrowLeft' || event.key === 'ArrowUp') {
      event.preventDefault()
      scrollToCapability(activeIndex - 1)
    }
  }

  const activeCap = CAPABILITIES[activeIndex]
  const prevCap = CAPABILITIES[(activeIndex - 1 + CAPABILITIES.length) % CAPABILITIES.length]
  const nextCap = CAPABILITIES[(activeIndex + 1) % CAPABILITIES.length]
  const arcOffset = RING_CIRCUMFERENCE * (1 - Math.max(0.06, scrollProgress || (activeIndex + 1) / CAPABILITIES.length))

  return (
    <section
      id="features"
      ref={trackRef}
      className="features-section"
      aria-labelledby="features-heading"
    >
      <div ref={stageRef} className="features-sticky-stage">
        <div className="container features-stage-inner">
          <div className="features-header">
            <div>
              <span className="section-eyebrow">Platform Capabilities</span>
              <h2 id="features-heading" className="section-title">
                Connected intelligence across every stage of response.
              </h2>
            </div>
            <p className="features-header__note">
              Scroll to descend through each connected node of the SERN network, or select any node
              directly. Statuses reflect verified codebase functionality.
            </p>
          </div>

          <div
            className="features-cinematic-grid"
            onKeyDown={handleKeyDown}
            tabIndex={0}
            aria-label="Platform capabilities interactive sequence. Use left and right arrow keys to navigate capabilities."
          >
            {/* Circular Connected-Node Progress Visualization */}
            <div className="capability-ring-panel glass-panel">
              <div className="capability-ring-wrap">
                <svg viewBox="0 0 320 320" className="capability-ring-svg" aria-hidden="true">
                  <circle
                    cx={RING_CENTER}
                    cy={RING_CENTER}
                    r={RING_RADIUS}
                    className="capability-ring-track"
                  />
                  <circle
                    cx={RING_CENTER}
                    cy={RING_CENTER}
                    r={RING_RADIUS}
                    className="capability-ring-progress"
                    strokeDasharray={RING_CIRCUMFERENCE}
                    strokeDashoffset={arcOffset}
                    transform={`rotate(-90 ${RING_CENTER} ${RING_CENTER})`}
                  />

                  {CAPABILITIES.map((cap, idx) => {
                    const angle = ((idx / CAPABILITIES.length) * 360 - 90) * (Math.PI / 180)
                    const nx = RING_CENTER + RING_RADIUS * Math.cos(angle)
                    const ny = RING_CENTER + RING_RADIUS * Math.sin(angle)
                    const isActive = idx === activeIndex
                    return (
                      <line
                        key={`spoke-${cap.id}`}
                        x1={RING_CENTER}
                        y1={RING_CENTER}
                        x2={nx}
                        y2={ny}
                        className={`capability-ring-spoke ${isActive ? 'is-active' : ''}`}
                      />
                    )
                  })}
                </svg>

                <div className="capability-ring-core">
                  <span className="capability-ring-step">
                    {activeCap.step} / 0{CAPABILITIES.length}
                  </span>
                  <strong>{activeCap.shortLabel}</strong>
                  <span className="capability-ring-hint">Scroll or click node</span>
                </div>

                {CAPABILITIES.map((cap, idx) => {
                  const angle = ((idx / CAPABILITIES.length) * 360 - 90) * (Math.PI / 180)
                  const leftPct = 50 + (RING_RADIUS / 160) * 50 * Math.cos(angle)
                  const topPct = 50 + (RING_RADIUS / 160) * 50 * Math.sin(angle)
                  const isActive = idx === activeIndex
                  const isCompleted = idx < activeIndex
                  const Icon = cap.icon
                  return (
                    <button
                      key={cap.id}
                      type="button"
                      className={`capability-node-btn ${isActive ? 'is-active' : ''} ${
                        isCompleted ? 'is-completed' : ''
                      }`}
                      style={{ left: `${leftPct}%`, top: `${topPct}%` }}
                      onClick={() => scrollToCapability(idx)}
                      aria-label={`Capability ${cap.step}: ${cap.title}`}
                      aria-current={isActive ? 'step' : undefined}
                      title={`${cap.step}. ${cap.title}`}
                    >
                      <Icon size={15} strokeWidth={2.2} aria-hidden="true" />
                    </button>
                  )
                })}
              </div>

              <div className="capability-ring-legend">
                <span>Prev: {prevCap.shortLabel}</span>
                <span>Next: {nextCap.shortLabel}</span>
              </div>
            </div>

            {/* Pinned One-Capability-At-A-Time Stage */}
            <div className="capability-stage-stack">
              {CAPABILITIES.map((item, idx) => {
                const Icon = item.icon
                const stateClass =
                  idx === activeIndex ? 'is-active' : idx < activeIndex ? 'is-past' : 'is-upcoming'
                return (
                  <article
                    key={item.id}
                    id={`capability-panel-${item.id}`}
                    className={`capability-stage-card glass-panel ${stateClass}`}
                  >
                    <div className="feature-card__top">
                      <div className="capability-card-id">
                        <div className={`feature-icon feature-icon--${item.tone}`} aria-hidden="true">
                          <Icon size={22} strokeWidth={2} />
                        </div>
                        <span className="capability-step-pill">Node {item.step} of 07</span>
                      </div>
                      <span className={`feature-status is-${item.statusTone}`}>{item.statusLabel}</span>
                    </div>

                    <h3 className="capability-stage-title">{item.title}</h3>
                    <p className="feature-description capability-stage-desc">{item.description}</p>

                    <div className="capability-ecosystem-bar" aria-label="Network connection">
                      <ArrowRight size={14} aria-hidden="true" />
                      <span>{item.ecosystemLink}</span>
                    </div>

                    {item.limitationNote && <p className="feature-note">{item.limitationNote}</p>}
                  </article>
                )
              })}
            </div>
          </div>
        </div>
      </div>
    </section>
  )
}
