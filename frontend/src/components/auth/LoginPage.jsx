import { useId, useRef, useState } from 'react'
import { Users, Siren } from 'lucide-react'
import { SernBrandMark } from '../common/SernBrandMark'
import { CitizenLogin } from './CitizenLogin'
import { CitizenRegistration } from './CitizenRegistration'
import { StaffLogin } from './StaffLogin'
import './LoginPage.css'

export function LoginPage({ initialMode = 'citizen', initialCitizenView = 'login', onAuthSuccess }) {
  const [portalMode, setPortalMode] = useState(initialMode) // 'citizen' | 'staff'
  const [citizenView, setCitizenView] = useState(initialCitizenView) // 'login' | 'register'
  const citizenTabRef = useRef(null)
  const staffTabRef = useRef(null)
  const citizenTabId = useId()
  const staffTabId = useId()
  const panelId = useId()

  const switchPortal = (nextMode) => {
    setPortalMode(nextMode)
    if (nextMode === 'staff') {
      setCitizenView('login')
    }
  }

  const handleTabKeyDown = (event) => {
    if (event.key === 'ArrowRight' || event.key === 'ArrowLeft') {
      event.preventDefault()
      const next = portalMode === 'citizen' ? 'staff' : 'citizen'
      switchPortal(next)
      if (next === 'citizen') {
        citizenTabRef.current?.focus()
      } else {
        staffTabRef.current?.focus()
      }
    }
  }

  return (
    <main id="main-content" className="login-page">
      <div className="login-page__backdrop" aria-hidden="true" />

      <div className="container login-layout">
        <aside className="login-context">
          <div className="login-context__brand">
            <SernBrandMark size={40} />
            <div>
              <span className="login-context__eyebrow">SERN Access Gateway</span>
              <h1>Unified Emergency Access</h1>
            </div>
          </div>

          <p className="login-context__desc">
            Role-separated access for public citizens and authorized emergency response personnel.
          </p>

          <div className="login-context__cards">
            <div className={`context-card ${portalMode === 'citizen' ? 'is-active' : ''}`}>
              <strong>Citizen Portal</strong>
              <p>
                Open registration for members of the public to access citizen advisories and
                incident reporting workflows.
              </p>
            </div>
            <div className={`context-card ${portalMode === 'staff' ? 'is-active' : ''}`}>
              <strong>Emergency Services Staff</strong>
              <p>
                Role-verified access for Ambulance Paramedics, Hospital Trauma Desks, and
                Administrators using assigned unit or facility IDs.
              </p>
            </div>
          </div>
        </aside>

        <section className="login-panel glass-panel" aria-label="Authentication">
          {/* Separated Portal Switcher */}
          <div
            className="portal-switcher"
            role="tablist"
            aria-label="Login type"
            onKeyDown={handleTabKeyDown}
          >
            <button
              ref={citizenTabRef}
              id={citizenTabId}
              type="button"
              role="tab"
              aria-selected={portalMode === 'citizen'}
              aria-controls={panelId}
              tabIndex={portalMode === 'citizen' ? 0 : -1}
              className={`portal-tab ${portalMode === 'citizen' ? 'is-active' : ''}`}
              onClick={() => switchPortal('citizen')}
            >
              <Users size={16} aria-hidden="true" />
              <span>Citizen / User</span>
            </button>

            <button
              ref={staffTabRef}
              id={staffTabId}
              type="button"
              role="tab"
              aria-selected={portalMode === 'staff'}
              aria-controls={panelId}
              tabIndex={portalMode === 'staff' ? 0 : -1}
              className={`portal-tab ${portalMode === 'staff' ? 'is-active' : ''}`}
              onClick={() => switchPortal('staff')}
            >
              <Siren size={16} aria-hidden="true" />
              <span>Emergency Services</span>
            </button>
          </div>

          <div
            id={panelId}
            role="tabpanel"
            aria-labelledby={portalMode === 'citizen' ? citizenTabId : staffTabId}
            key={`${portalMode}-${citizenView}`}
            className="login-panel__body"
          >
            {portalMode === 'citizen' ? (
              citizenView === 'register' ? (
                <CitizenRegistration
                  onBackToLogin={() => setCitizenView('login')}
                  onSuccess={onAuthSuccess}
                />
              ) : (
                <CitizenLogin
                  onSwitchToRegister={() => setCitizenView('register')}
                  onSuccess={onAuthSuccess}
                />
              )
            ) : (
              <StaffLogin onSuccess={onAuthSuccess} />
            )}
          </div>
        </section>
      </div>
    </main>
  )
}
