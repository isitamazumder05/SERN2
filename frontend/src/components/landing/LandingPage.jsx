import { useRef } from 'react'
import { useParallax } from '../../hooks/useParallax'
import { HeroSection } from './HeroSection'
import { AboutSection } from './AboutSection'
import { FeaturesSection } from './FeaturesSection'
import { Footer } from './Footer'
import './LandingPage.css'

export function LandingPage({
  onGetStarted,
  onCitizenAccess,
  onStaffAccess,
  isAuthenticated,
}) {
  const landingRef = useRef(null)
  useParallax(landingRef)

  const handleNavigateHome = () => {
    const reduced =
      typeof window !== 'undefined' &&
      window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches
    window.scrollTo({ top: 0, behavior: reduced ? 'auto' : 'smooth' })
  }

  return (
    <main id="main-content" ref={landingRef} className="landing-page">
      <div className="landing-descent-bg" aria-hidden="true">
        <div className="landing-descent-layer landing-descent-layer--glow" />
        <div className="landing-descent-layer landing-descent-layer--nodes">
          <svg viewBox="0 0 1440 900" preserveAspectRatio="xMidYMid slice" className="landing-descent-svg">
            <line x1="120" y1="160" x2="380" y2="340" />
            <line x1="380" y1="340" x2="210" y2="620" />
            <line x1="1260" y1="180" x2="1040" y2="410" />
            <line x1="1040" y1="410" x2="1280" y2="710" />
            <line x1="380" y1="340" x2="1040" y2="410" />
            <circle cx="120" cy="160" r="4" className="is-lavender" />
            <circle cx="380" cy="340" r="5" className="is-coral" />
            <circle cx="210" cy="620" r="4" className="is-lavender" />
            <circle cx="1260" cy="180" r="4" className="is-coral" />
            <circle cx="1040" cy="410" r="5" className="is-lavender" />
            <circle cx="1280" cy="710" r="4" className="is-coral" />
          </svg>
        </div>
      </div>
      <HeroSection onGetStarted={onGetStarted} isAuthenticated={isAuthenticated} />
      <AboutSection />
      <FeaturesSection />
      <Footer
        onNavigateHome={handleNavigateHome}
        onCitizenAccess={onCitizenAccess || onGetStarted}
        onStaffAccess={onStaffAccess || onGetStarted}
      />
    </main>
  )
}
