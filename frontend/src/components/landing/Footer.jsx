import { SernBrandMark } from '../common/SernBrandMark'
import './Footer.css'

export function Footer({ onNavigateHome, onCitizenAccess, onStaffAccess }) {
  const getScrollBehavior = () =>
    typeof window !== 'undefined' &&
    window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches
      ? 'auto'
      : 'smooth'

  const handleSectionScroll = (event, sectionId) => {
    event.preventDefault()
    if (sectionId === 'home') {
      if (onNavigateHome) {
        onNavigateHome()
        return
      }
      window.scrollTo({ top: 0, behavior: getScrollBehavior() })
      return
    }

    const target = document.getElementById(sectionId)
    if (target) {
      target.scrollIntoView({ behavior: getScrollBehavior(), block: 'start' })
    }
  }

  return (
    <footer className="site-footer" aria-label="Footer">
      <div className="container">
        <div className="site-footer__top">
          <div className="site-footer__brand-block">
            <a
              href="#home"
              className="site-footer__brand"
              onClick={(e) => handleSectionScroll(e, 'home')}
            >
              <SernBrandMark size={30} />
              <span className="site-footer__wordmark">SERN</span>
            </a>

            <p className="site-footer__tagline">Every Second Matters. Every Response Counts.</p>
            <p className="site-footer__desc">
              Coordinating citizens, ambulance teams, trauma hospitals, and traffic signals in one
              system.
            </p>
          </div>

          <div className="site-footer__columns">
            <nav className="site-footer__col" aria-label="Footer navigation">
              <h2 className="site-footer__heading">Explore</h2>
              <ul className="site-footer__list">
                <li>
                  <a
                    href="#home"
                    className="site-footer__link"
                    onClick={(e) => handleSectionScroll(e, 'home')}
                  >
                    Home
                  </a>
                </li>
                <li>
                  <a
                    href="#about"
                    className="site-footer__link"
                    onClick={(e) => handleSectionScroll(e, 'about')}
                  >
                    About
                  </a>
                </li>
                <li>
                  <a
                    href="#features"
                    className="site-footer__link"
                    onClick={(e) => handleSectionScroll(e, 'features')}
                  >
                    Features
                  </a>
                </li>
              </ul>
            </nav>

            <nav className="site-footer__col" aria-label="Platform access">
              <h2 className="site-footer__heading">Platform</h2>
              <ul className="site-footer__list">
                <li>
                  <button
                    type="button"
                    className="site-footer__link site-footer__btn"
                    onClick={onCitizenAccess}
                  >
                    Citizen Access
                  </button>
                </li>
                <li>
                  <button
                    type="button"
                    className="site-footer__link site-footer__btn"
                    onClick={onStaffAccess}
                  >
                    Emergency Staff Access
                  </button>
                </li>
              </ul>
            </nav>
          </div>
        </div>

        <div className="site-footer__bottom">
          <p className="site-footer__copy">&copy; 2026 SERN. All rights reserved.</p>
        </div>
      </div>
    </footer>
  )
}
