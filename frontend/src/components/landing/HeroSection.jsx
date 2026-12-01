import { useRef } from 'react'
import { ArrowRight, ChevronDown, Activity } from 'lucide-react'
import { useParallax } from '../../hooks/useParallax'
import { SernBrandMark } from '../common/SernBrandMark'
import { ParallaxNetworkCanvas } from './ParallaxNetworkCanvas'
import './HeroSection.css'

export function HeroSection({ onGetStarted, isAuthenticated }) {
  const heroRef = useRef(null)
  useParallax(heroRef)

  return (
    <section id="home" ref={heroRef} className="hero-section" aria-labelledby="hero-brand-title">
      <ParallaxNetworkCanvas />

      <div className="container hero-section__content">
        <div className="hero-eyebrow">
          <Activity size={15} className="hero-eyebrow__icon" aria-hidden="true" />
          <span>Intelligent Emergency Response &amp; Traffic Coordination</span>
        </div>

        <div className="hero-brand-lockup">
          <SernBrandMark size={58} className="hero-brand-lockup__mark" />
          <h1 id="hero-brand-title" className="hero-wordmark">
            SERN
          </h1>
        </div>

        <p className="hero-tagline">Every Second Matters. Every Response Counts.</p>

        <p className="hero-subtitle">
          Intelligent emergency response and traffic coordination for a faster, safer tomorrow.
        </p>

        <div className="hero-actions">
          <button
            type="button"
            className="btn btn-primary hero-cta"
            onClick={onGetStarted}
          >
            <span>{isAuthenticated ? 'Open Active Session' : 'Get Started'}</span>
            <ArrowRight size={18} aria-hidden="true" />
          </button>

          <a href="#about" className="btn btn-secondary">
            <span>Explore SERN</span>
          </a>
        </div>

        <div className="hero-roles-strip" aria-label="Connected platform participants">
          <span className="hero-role-pill">Citizens</span>
          <span className="hero-role-dot" aria-hidden="true" />
          <span className="hero-role-pill">Ambulance Fleet</span>
          <span className="hero-role-dot" aria-hidden="true" />
          <span className="hero-role-pill">Hospital Trauma Units</span>
          <span className="hero-role-dot" aria-hidden="true" />
          <span className="hero-role-pill">Traffic Command</span>
        </div>
      </div>

      <a href="#about" className="hero-scroll-cue" aria-label="Scroll to About SERN">
        <span>Scroll to explore</span>
        <ChevronDown size={16} aria-hidden="true" />
      </a>
    </section>
  )
}
