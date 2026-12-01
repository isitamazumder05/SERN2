import { Home, LogOut, Radio } from 'lucide-react'
import { SernBrandMark } from '../common/SernBrandMark'
import { ThemeToggle } from '../common/ThemeToggle'
import { getStatusTone } from './portalUtils'
import './PortalShell.css'

export function PortalShell({
  user,
  navItems,
  activeTab,
  onSelectTab,
  title,
  subtitle,
  topbarActions = null,
  socketStatus = 'disconnected',
  onReturnHome,
  onSignOut,
  children,
}) {
  const roleTone = getStatusTone(user?.role === 'Administrator' ? 'LIVE' : 'NEUTRAL')
  const socketTone =
    socketStatus === 'connected'
      ? 'live'
      : socketStatus === 'reconnecting' || socketStatus === 'connecting'
        ? 'warn'
        : 'neutral'

  return (
    <div className="portal-layout">
      <aside className="portal-sidebar" aria-label="Operations Navigation">
        <div className="portal-sidebar__brand">
          <SernBrandMark size={30} />
          <div className="portal-sidebar__brand-title">
            <span className="portal-sidebar__brand-name">SERN 2.0</span>
            <span className="portal-sidebar__brand-sub">Operations Console</span>
          </div>
        </div>

        <div className="portal-sidebar__identity">
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '0.4rem' }}>
            <span className={`portal-badge portal-badge--${roleTone}`}>{user?.role || 'Session'}</span>
            {user?.credential_id && <span className="portal-badge portal-badge--neutral">{user.credential_id}</span>}
          </div>
          <div className="portal-sidebar__user-name">{user?.name || 'Authenticated User'}</div>
          <div className="portal-sidebar__user-meta">{user?.email}</div>
        </div>

        <nav className="portal-nav">
          {navItems.map((item) => {
            const Icon = item.icon
            const isActive = item.id === activeTab
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => onSelectTab(item.id)}
                className={`portal-nav__item ${isActive ? 'is-active' : ''}`}
              >
                <span className="portal-nav__item-left">
                  {Icon && <Icon size={16} />}
                  <span>{item.label}</span>
                </span>
                {item.count !== undefined && item.count !== null && (
                  <span className="portal-nav__count">{item.count}</span>
                )}
              </button>
            )
          })}
        </nav>

        <div className="portal-sidebar__footer">
          <div className="portal-sidebar__controls">
            <span className={`portal-badge portal-badge--${socketTone}`}>
              <Radio size={12} />
              WS: {socketStatus}
            </span>
            <ThemeToggle />
          </div>

          <div className="portal-sidebar__btn-row">
            <button type="button" className="portal-btn-sm" onClick={onReturnHome}>
              <Home size={14} />
              Home
            </button>
            <button type="button" className="portal-btn-sm portal-btn-sm--primary" onClick={onSignOut}>
              <LogOut size={14} />
              Sign Out
            </button>
          </div>
        </div>
      </aside>

      <main id="main-content" className="portal-main">
        <header className="portal-topbar">
          <div>
            <h1 className="portal-topbar__title">{title}</h1>
            {subtitle && <p className="portal-topbar__subtitle">{subtitle}</p>}
          </div>
          {topbarActions && <div className="portal-topbar__actions">{topbarActions}</div>}
        </header>

        {children}
      </main>
    </div>
  )
}
