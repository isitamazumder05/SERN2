import { ArrowLeft } from 'lucide-react'
import { SernBrandMark } from './SernBrandMark'
import { ThemeToggle } from './ThemeToggle'
import './Navbar.css'

export function Navbar({ route, onNavigate, isAuthenticated, user }) {
  const isLanding = route === 'landing'

  return (
    <header className="site-header">
      <div className="container site-header__inner">
        <a
          href="/"
          className="site-brand"
          onClick={(e) => {
            e.preventDefault()
            onNavigate('landing')
          }}
        >
          <SernBrandMark size={32} />
          <span className="site-brand__text">
            <span className="site-brand__name">SERN</span>
          </span>
        </a>

        {isLanding ? (
          <nav className="site-nav" aria-label="Primary">
            <a href="#about" className="site-nav__link">
              About
            </a>
            <a href="#features" className="site-nav__link">
              Capabilities
            </a>
          </nav>
        ) : (
          <button
            type="button"
            className="btn btn-ghost site-header__back"
            onClick={() => onNavigate('landing')}
          >
            <ArrowLeft size={16} />
            <span>Back to Home</span>
          </button>
        )}

        <div className="site-header__actions">
          {isLanding && (
            <button
              type="button"
              className="btn btn-secondary site-header__cta"
              onClick={() => onNavigate(isAuthenticated ? 'session' : 'login')}
            >
              {isAuthenticated ? `Portal (${user?.role?.split(' ')[0] || 'Active'})` : 'Access Platform'}
            </button>
          )}
          <ThemeToggle />
        </div>
      </div>
    </header>
  )
}
