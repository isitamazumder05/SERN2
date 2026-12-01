# SERN 2.0 — Landing Page Parallax & Interactive Capabilities Report

**Project:** SERN 2.0 — Intelligent Emergency Response & Traffic Coordination  
**Repository:** `C:\Users\ISITA\OneDrive\Desktop\SERN2`  
**Date:** 2026-11-29  

---

## 1. Files Modified & Created

- [frontend/src/components/landing/LandingPage.jsx](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/components/landing/LandingPage.jsx) — attached `useParallax(landingRef)` across the full landing page and added fixed multi-layer vertical descent background elements (`landing-descent-bg`, atmospheric glows, and connected network nodes).
- [frontend/src/components/landing/LandingPage.css](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/components/landing/LandingPage.css) — GPU-composited `translate3d` background layers, `scroll-margin-top: 84px` on `#about` and `#features` for sticky-header clearance, and `prefers-reduced-motion` safeguards.
- [frontend/src/components/landing/HeroSection.css](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/components/landing/HeroSection.css) — added slower foreground parallax translation (`calc(var(--parallax-sy, 0px) * 0.14)`) on `.hero-section__content` relative to `ParallaxNetworkCanvas` layers.
- [frontend/src/components/landing/FeaturesSection.jsx](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/components/landing/FeaturesSection.jsx) — transformed the static capabilities grid into a scroll-controlled, one-capability-at-a-time sticky stage with a circular connected-node progress ring, truthful SERN2 implementation statuses, and keyboard/click node navigation.
- [frontend/src/components/landing/FeaturesSection.css](file:///C:/Users/ISITA/OneDrive/Desktop/SERN2/frontend/src/components/landing/FeaturesSection.css) — sticky scroll track (`360vh`), layered CSS grid transitions (`opacity` + `translate3d` + `scale`), circular SVG progress ring & glowing node states, and responsive mobile/reduced-motion fallback.

*(No backend files, database records, ML models, or dependencies were modified or added.)*

---

## 2. Animation & Scroll-Progress Architecture

### Multi-Layer Vertical Descent
- `useParallax` updates `--parallax-sy`, `--parallax-px`, and `--parallax-py` via `requestAnimationFrame` on scroll and pointer movement with **zero React re-renders**.
- Background atmospheric glow (`-0.04x` scroll) and network nodes (`-0.09x` scroll) move at distinct rates from `ParallaxNetworkCanvas` (`0.06x`–`0.36x`) and foreground hero content (`0.14x`), creating smooth layered depth.

### Sticky Capabilities Stage & Circular Node Progression
- `.features-section` spans `360vh` while `.features-sticky-stage` pins at `top: 74px` (below the sticky navbar).
- A passive `scroll` listener + `requestAnimationFrame` computes normalized scroll progress `clamped` in `[0, 1]` and maps it to `activeIndex` (`0`–`6`), updating React state **only** when the active capability index changes.
- **One-at-a-Time Transitions**:
  - `is-past` (`idx < activeIndex`): fades out and translates upward (`translate3d(0, -28px, 0) scale(0.97)`).
  - `is-active` (`idx === activeIndex`): `opacity: 1`, `translate3d(0, 0, 0) scale(1)`.
  - `is-upcoming` (`idx > activeIndex`): waits below (`translate3d(0, 32px, 0) scale(0.97)`).
- **Circular Connected-Node Ring**:
  - 7 capability nodes sit evenly on a `122px` SVG perimeter connected by spokes to the central SERN core (`01 / 07`..`07 / 07`) and an SVG progress arc (`stroke-dashoffset` driven by scroll progress).
  - Active node glows in coral (`--accent-coral`), completed nodes use understated lavender (`--accent-lavender-soft`), and upcoming nodes remain muted.
  - Clicking any node or pressing `ArrowLeft`/`ArrowRight`/`ArrowUp`/`ArrowDown` smoothly scrolls to that capability's scroll offset.

---

## 3. Desktop, Mobile, Accessibility & Theme Support

- **Desktop (`> 900px`)**: Full pinned sticky scroll experience with circular node ring and single-card focal transitions; easy to enter and exit without scroll trapping.
- **Mobile (`<= 900px`) & `prefers-reduced-motion: reduce`**: Automatically collapses `.features-section` to normal document flow (`height: auto`, `position: static`) and displays all 7 capabilities in a clean, readable vertical stack with zero forced transforms.
- **Themes & Navigation**: Uses existing CSS design tokens (`--bg-surface-glass`, `--accent-coral`, `--accent-lavender`, `--text-primary`, `--border-subtle`) for full light/dark contrast, preserving `#about`, `#features`, portal links, and all authentication routes.

---

## 4. Verification Results

- **Frontend ESLint (`npm run lint`)**: `0 errors, 0 warnings`.
- **Frontend Vite Production Build (`npm run build`)**: Passed (`2,346` modules transformed).
- **Backend & Database**: Untouched.
