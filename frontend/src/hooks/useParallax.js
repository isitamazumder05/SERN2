import { useEffect, useState } from 'react'

/**
 * Drives GPU-composited parallax layers via CSS custom properties (`--parallax-sy`,
 * `--parallax-px`, `--parallax-py`) on `containerRef` with zero React re-renders.
 * Respects `prefers-reduced-motion: reduce`.
 */
export function useParallax(containerRef) {
  const [prefersReducedMotion, setPrefersReducedMotion] = useState(() => {
    if (typeof window === 'undefined' || !window.matchMedia) return false
    return window.matchMedia('(prefers-reduced-motion: reduce)').matches
  })

  useEffect(() => {
    if (!window.matchMedia) return undefined
    const mediaQuery = window.matchMedia('(prefers-reduced-motion: reduce)')
    const onChange = (event) => {
      setPrefersReducedMotion(event.matches)
    }
    mediaQuery.addEventListener('change', onChange)
    return () => mediaQuery.removeEventListener('change', onChange)
  }, [])

  useEffect(() => {
    const host = containerRef?.current
    if (!host) return undefined

    const resetVars = () => {
      host.style.setProperty('--parallax-sy', '0px')
      host.style.setProperty('--parallax-px', '0px')
      host.style.setProperty('--parallax-py', '0px')
    }

    if (prefersReducedMotion) {
      resetVars()
      return undefined
    }

    let frameId = null
    let targetScrollY = window.scrollY || 0
    let targetPointerX = 0
    let targetPointerY = 0
    let currentScrollY = targetScrollY
    let currentPointerX = 0
    let currentPointerY = 0

    const scheduleFrame = () => {
      if (frameId !== null) return
      frameId = window.requestAnimationFrame(step)
    }

    const step = () => {
      frameId = null
      currentScrollY += (targetScrollY - currentScrollY) * 0.14
      currentPointerX += (targetPointerX - currentPointerX) * 0.10
      currentPointerY += (targetPointerY - currentPointerY) * 0.10

      host.style.setProperty('--parallax-sy', `${currentScrollY.toFixed(2)}px`)
      host.style.setProperty('--parallax-px', `${currentPointerX.toFixed(4)}px`)
      host.style.setProperty('--parallax-py', `${currentPointerY.toFixed(4)}px`)

      const delta =
        Math.abs(targetScrollY - currentScrollY) +
        Math.abs(targetPointerX - currentPointerX) +
        Math.abs(targetPointerY - currentPointerY)
      if (delta > 0.002) {
        scheduleFrame()
      }
    }

    const onScroll = () => {
      targetScrollY = window.scrollY || 0
      scheduleFrame()
    }

    const onPointerMove = (event) => {
      const rect = host.getBoundingClientRect()
      if (!rect.width || !rect.height) return
      const relX = (event.clientX - rect.left) / rect.width - 0.5
      const relY = (event.clientY - rect.top) / rect.height - 0.5
      targetPointerX = Math.max(-0.5, Math.min(0.5, relX))
      targetPointerY = Math.max(-0.5, Math.min(0.5, relY))
      scheduleFrame()
    }

    const onPointerLeave = () => {
      targetPointerX = 0
      targetPointerY = 0
      scheduleFrame()
    }

    step()
    window.addEventListener('scroll', onScroll, { passive: true })
    host.addEventListener('pointermove', onPointerMove, { passive: true })
    host.addEventListener('pointerleave', onPointerLeave, { passive: true })

    return () => {
      window.removeEventListener('scroll', onScroll)
      host.removeEventListener('pointermove', onPointerMove)
      host.removeEventListener('pointerleave', onPointerLeave)
      if (frameId !== null) {
        window.cancelAnimationFrame(frameId)
      }
    }
  }, [containerRef, prefersReducedMotion])

  return { prefersReducedMotion }
}
