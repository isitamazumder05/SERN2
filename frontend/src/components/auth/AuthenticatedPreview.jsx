import { useEffect, useState } from 'react'
import { CheckCircle2, LogOut, Server, Shield, Cpu, Database, Home } from 'lucide-react'
import { useAuth } from '../../hooks/useAuth'
import { authService } from '../../services/authService'
import { SernBrandMark } from '../common/SernBrandMark'
import './AuthenticatedPreview.css'

/**
 * Clean Phase-1 session confirmation view styled in the Reference Image 1 modular panel language.
 * Full role-specific internal dashboards are reserved for the subsequent development phase.
 */
export function AuthenticatedPreview({ onSignOut, onReturnHome }) {
  const { user, logout } = useAuth()
  const [health, setHealth] = useState(null)
  const [healthError, setHealthError] = useState('')

  useEffect(() => {
    let active = true
    authService
      .getBackendHealth()
      .then((res) => {
        if (active) setHealth(res)
      })
      .catch((err) => {
        if (active) setHealthError(err.message || 'Health probe unavailable')
      })
    return () => {
      active = false
    }
  }, [])

  const handleLogout = () => {
    logout()
    onSignOut?.()
  }

  return (
    <main id="main-content" className="session-page">
      <div className="session-page__backdrop" aria-hidden="true" />

      <div className="container session-shell">
        {/* Compact Top Bar echoing Reference Image 1 */}
        <div className="session-topbar glass-panel">
          <div className="session-topbar__user">
            <SernBrandMark size={38} />
            <div>
              <h1>Welcome, {user?.name || 'Verified User'}</h1>
              <p>
                <span>{user?.role}</span>
                {user?.credential_id ? ` · ID: ${user.credential_id}` : ''}
              </p>
            </div>
          </div>

          <div className="session-topbar__actions">
            {user?.isDemoAccount && (
              <span className="session-pill is-warn">Demo Credentials Session</span>
            )}
            <span className="session-pill is-live">
              <CheckCircle2 size={14} aria-hidden="true" />
              <span>Authenticated</span>
            </span>
            {onReturnHome && (
              <button type="button" className="btn btn-ghost" onClick={onReturnHome}>
                <Home size={16} aria-hidden="true" />
                <span>Landing Page</span>
              </button>
            )}
            <button type="button" className="btn btn-secondary" onClick={handleLogout}>
              <LogOut size={16} aria-hidden="true" />
              <span>Sign Out</span>
            </button>
          </div>
        </div>

        {/* Modular Panel Grid */}
        <div className="session-panels">
          <section className="session-card glass-panel" aria-labelledby="identity-heading">
            <div className="session-card__header">
              <Shield size={18} aria-hidden="true" />
              <h2 id="identity-heading">Verified Session Identity</h2>
            </div>
            <dl className="session-dl">
              <div>
                <dt>Account Name</dt>
                <dd>{user?.name || '—'}</dd>
              </div>
              <div>
                <dt>Email</dt>
                <dd>{user?.email || '—'}</dd>
              </div>
              <div>
                <dt>Assigned Role</dt>
                <dd>{user?.role || '—'}</dd>
              </div>
              <div>
                <dt>Credential Identifier</dt>
                <dd>{user?.credential_id || 'None (Public Citizen)'}</dd>
              </div>
            </dl>
          </section>

          <section className="session-card glass-panel" aria-labelledby="backend-heading">
            <div className="session-card__header">
              <Server size={18} aria-hidden="true" />
              <h2 id="backend-heading">Backend Service Health</h2>
            </div>

            {health ? (
              <div className="health-metrics">
                <div className="health-item">
                  <Database size={16} aria-hidden="true" />
                  <span>Database</span>
                  <strong className="is-live">{health.database}</strong>
                </div>
                <div className="health-item">
                  <Cpu size={16} aria-hidden="true" />
                  <span>AccidentDetectionML</span>
                  <strong className={health.ml_model_loaded ? 'is-live' : 'is-warn'}>
                    {health.ml_model_loaded ? 'Model Loaded' : 'Unavailable'}
                  </strong>
                </div>
                <div className="health-item">
                  <CheckCircle2 size={16} aria-hidden="true" />
                  <span>API Status</span>
                  <strong className="is-live">{health.status}</strong>
                </div>
              </div>
            ) : (
              <p className="session-muted">
                {healthError || 'Checking live backend health status...'}
              </p>
            )}
          </section>

          <section className="session-card glass-panel session-card--wide" aria-labelledby="phase-heading">
            <div className="session-card__header">
              <h2 id="phase-heading">Phase 1 Scope — Internal Dashboards Next</h2>
            </div>
            <p className="session-muted">
              Authentication and role verification succeeded against the SERN backend. In accordance
              with the Phase 1 scope, full internal role-specific operational panels (live incident
              triage, fleet dispatch, hospital coordination, and traffic preemption controls) are
              reserved for the subsequent dashboard implementation phase.
            </p>
          </section>
        </div>
      </div>
    </main>
  )
}
