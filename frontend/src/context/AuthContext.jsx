import { useCallback, useEffect, useState } from 'react'
import { APP_CONFIG } from '../config/env'
import { authService } from '../services/authService'
import { AuthContext } from './contextObjects'

function getStoredToken() {
  try {
    return localStorage.getItem(APP_CONFIG.authTokenKey) || null
  } catch {
    return null
  }
}

export function AuthProvider({ children }) {
  const [token, setToken] = useState(getStoredToken)
  const [user, setUser] = useState(null)
  const [isCheckingSession, setIsCheckingSession] = useState(() => Boolean(getStoredToken()))

  useEffect(() => {
    let active = true
    if (!token) {
      setUser(null)
      setIsCheckingSession(false)
      return undefined
    }

    setIsCheckingSession(true)
    authService
      .getSession(token)
      .then((res) => {
        if (!active) return
        setUser(res.user || null)
      })
      .catch(() => {
        if (!active) return
        try {
          localStorage.removeItem(APP_CONFIG.authTokenKey)
        } catch {
          // Ignore storage error
        }
        setToken(null)
        setUser(null)
      })
      .finally(() => {
        if (active) {
          setIsCheckingSession(false)
        }
      })

    return () => {
      active = false
    }
  }, [token])

  const setAuthenticatedSession = useCallback((nextToken, nextUser) => {
    try {
      localStorage.setItem(APP_CONFIG.authTokenKey, nextToken)
    } catch {
      // Ignore storage error
    }
    setToken(nextToken)
    setUser(nextUser)
    setIsCheckingSession(false)
  }, [])

  const logout = useCallback(() => {
    try {
      localStorage.removeItem(APP_CONFIG.authTokenKey)
    } catch {
      // Ignore storage error
    }
    setToken(null)
    setUser(null)
    setIsCheckingSession(false)
  }, [])

  return (
    <AuthContext.Provider
      value={{
        token,
        user,
        isAuthenticated: Boolean(token && user),
        isCheckingSession,
        setAuthenticatedSession,
        logout,
      }}
    >
      {children}
    </AuthContext.Provider>
  )
}
