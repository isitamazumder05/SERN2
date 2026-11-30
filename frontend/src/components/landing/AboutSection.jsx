import { Radio, Ambulance, Route, Building2 } from 'lucide-react'
import './AboutSection.css'

const COORDINATION_STAGES = [
  {
    step: '01',
    title: 'Incident Detection',
    detail: 'Vehicle sensors flag potential crashes for fast operator verification.',
    icon: Radio,
    tone: 'coral',
  },
  {
    step: '02',
    title: 'Ambulance Dispatch',
    detail: 'Assigns the nearest available unit while preventing double-booking.',
    icon: Ambulance,
    tone: 'lavender',
  },
  {
    step: '03',
    title: 'Smart Route Guidance',
    detail: 'Compares fastest and low-congestion paths with priority signal support.',
    icon: Route,
    tone: 'coral',
  },
  {
    step: '04',
    title: 'Hospital Coordination',
    detail: 'Alerts the receiving trauma desk and tracks unit readiness end to end.',
    icon: Building2,
    tone: 'lavender',
  },
]

export function AboutSection() {
  return (
    <section id="about" className="about-section" aria-labelledby="about-heading">
      <div className="container about-grid">
        <div className="about-narrative" data-reveal="">
          <span className="section-eyebrow">About SERN</span>
          <h2 id="about-heading" className="section-title">
            Unifying emergency response before every second slips away.
          </h2>
          <p className="about-lead">
            SERN connects citizens, ambulance teams, hospitals, and administrators in a single
            emergency coordination network. By combining accident detection with traffic and
            routing intelligence, it helps responders reach scenes faster and hand off care smoothly.
          </p>

          <dl className="about-facts">
            <div className="about-fact">
              <dt>Human Verification</dt>
              <dd>Operators confirm alerts before dispatch</dd>
            </div>
            <div className="about-fact">
              <dt>City Coverage</dt>
              <dd>Monitored junctions &amp; partner hospitals</dd>
            </div>
          </dl>
        </div>

        <div className="about-chain glass-panel" data-reveal="">
          <div className="about-chain__header">
            <span className="about-chain__title">Coordinated Response Lifecycle</span>
            <span className="about-chain__badge">End-to-End Flow</span>
          </div>

          <ol className="about-chain__list">
            {COORDINATION_STAGES.map((item) => {
              const Icon = item.icon
              return (
                <li key={item.step} className="about-chain__item">
                  <div className={`about-chain__icon is-${item.tone}`} aria-hidden="true">
                    <Icon size={18} strokeWidth={2} />
                  </div>
                  <div className="about-chain__body">
                    <div className="about-chain__meta">
                      <span className="about-chain__step">Stage {item.step}</span>
                      <h3>{item.title}</h3>
                    </div>
                    <p>{item.detail}</p>
                  </div>
                </li>
              )
            })}
          </ol>
        </div>
      </div>
    </section>
  )
}
