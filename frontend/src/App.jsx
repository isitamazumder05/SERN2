import { useCallback, useEffect, useState } from 'react'
import { ThemeProvider } from './context/ThemeContext'
import { AuthProvider } from './context/AuthContext'
import { useAuth } from './hooks/useAuth'
import { useRevealOnScroll } from './hooks/useRevealOnScroll'
import { Navbar } from './components/common/Navbar'
import { LandingPage } from './components/landing/LandingPage'
import { HospitalStaffActivationPage } from './components/auth/HospitalStaffActivationPage'
import { LoginPage } from './components/auth/LoginPage'
import { RoleWorkspace } from './components/portal/RoleWorkspace'

function routeFromPathname(pathname) {
  if (pathname === '/login') return 'login'
  if (pathname === '/staff-login') return 'staff-login'
  if (pathname === '/register') return 'register'
  if (pathname === '/activate-staff') return 'activate-staff'
  if (pathname === '/session') return 'session'
  return 'landing'
}

function pathnameForRoute(route) {
  if (route === 'login') return '/login'
  if (route === 'staff-login') return '/staff-login'
  if (route === 'register') return '/register'
  if (route === 'activate-staff') return '/activate-staff'
  if (route === 'session') return '/session'
  return '/'
}

function SernShell() {
  const { isAuthenticated, user, isCheckingSession } = useAuth()
  const [route, setRoute] = useState(() =>
    routeFromPathname(typeof window !== 'undefined' ? window.location.pathname : '/'),
  )

  useRevealOnScroll(route)

  const navigate = useCallback((nextRoute) => {
    setRoute(nextRoute)
    const targetPath = pathnameForRoute(nextRoute)
    if (window.location.pathname !== targetPath) {
      window.history.pushState({ route: nextRoute }, '', targetPath)
    }
    window.scrollTo({ top: 0, behavior: 'auto' })
  }, [])

  useEffect(() => {
    const onPopState = () => {
      setRoute(routeFromPathname(window.location.pathname))
    }
    window.addEventListener('popstate', onPopState)
    return () => window.removeEventListener('popstate', onPopState)
  }, [])

  // Guard /session when unauthenticated once session check completes
  useEffect(() => {
    if (!isCheckingSession && route === 'session' && !isAuthenticated) {
      navigate('login')
    }
  }, [isAuthenticated, isCheckingSession, navigate, route])

  const activeRoute = route === 'session' && !isAuthenticated ? 'login' : route
  const isInsideWorkspace = activeRoute === 'session' && isAuthenticated

  return (
    <>
      <a href="#main-content" className="skip-link">
        Skip to main content
      </a>

      {!isInsideWorkspace && (
        <Navbar
          route={activeRoute}
          onNavigate={navigate}
          isAuthenticated={isAuthenticated}
          user={user}
        />
      )}

      {activeRoute === 'landing' && (
        <LandingPage
          isAuthenticated={isAuthenticated}
          onGetStarted={() => navigate(isAuthenticated ? 'session' : 'login')}
          onCitizenAccess={() => navigate('login')}
          onStaffAccess={() => navigate('staff-login')}
        />
      )}

      {(activeRoute === 'login' || activeRoute === 'staff-login' || activeRoute === 'register') && (
        <LoginPage
          key={activeRoute}
          initialMode={activeRoute === 'staff-login' ? 'staff' : 'citizen'}
          initialCitizenView={activeRoute === 'register' ? 'register' : 'login'}
          onAuthSuccess={() => navigate('session')}
        />
      )}

      {activeRoute === 'activate-staff' && (
        <HospitalStaffActivationPage
          onNavigateStaffLogin={() => navigate('staff-login')}
          onReturnHome={() => navigate('landing')}
        />
      )}

      {isInsideWorkspace && (
        <RoleWorkspace
          onReturnHome={() => navigate('landing')}
          onSignOut={() => navigate('landing')}
        />
      )}
    </>
  )
}

export default function App() {
  return (
    <ThemeProvider>
      <AuthProvider>
        <SernShell />
      </AuthProvider>
    </ThemeProvider>
  )
}
