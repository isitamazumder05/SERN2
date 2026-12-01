import { useEffect, useRef, useState } from 'react'
import { API_BASE_URL } from '../config/env'
import { ApiError } from '../services/apiClient'
import { authService } from '../services/authService'

function buildWebSocketTicketUrl(ticket) {
  const encoded = encodeURIComponent(ticket)
  if (/^https?:\/\//i.test(API_BASE_URL)) {
    const wsBase = API_BASE_URL.replace(/^http:/i, 'ws:').replace(/^https:/i, 'wss:')
    return `${wsBase}/ws?ticket=${encoded}`
  }
  const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
  const basePath = API_BASE_URL.startsWith('/') ? API_BASE_URL : `/${API_BASE_URL}`
  return `${proto}//${window.location.host}${basePath}/ws?ticket=${encoded}`
}

/**
 * Authenticated WebSocket subscriber pushing live incident, fleet, dispatch,
 * hospital capacity, and handover updates to role portals using short-lived
 * single-use tickets obtained via POST /api/ws/ticket (no JWTs in URLs).
 */
export function useOperationsSocket(token, onEvent) {
  const [status, setStatus] = useState('disconnected')
  const [lastEventAt, setLastEventAt] = useState(null)
  const onEventRef = useRef(onEvent)

  useEffect(() => {
    onEventRef.current = onEvent
  }, [onEvent])

  useEffect(() => {
    if (!token || typeof WebSocket === 'undefined') {
      setStatus('disconnected')
      return undefined
    }

    let isDisposed = false
    let socket = null
    let reconnectTimer = null
    let activeAbort = null
    let attempt = 0

    const scheduleReconnect = () => {
      if (isDisposed) return
      setStatus('reconnecting')
      const backoffMs = Math.min(15000, 1500 * Math.pow(1.6, attempt))
      attempt += 1
      reconnectTimer = window.setTimeout(connect, backoffMs)
    }

    const connect = async () => {
      if (isDisposed) return
      setStatus('connecting')

      activeAbort = new AbortController()
      let ticketData
      try {
        ticketData = await authService.issueWebSocketTicket(token, activeAbort.signal)
      } catch (err) {
        if (isDisposed || err?.name === 'AbortError') return
        if (err instanceof ApiError && (err.status === 401 || err.status === 403)) {
          setStatus('unauthorized')
          return
        }
        scheduleReconnect()
        return
      }

      if (isDisposed || !ticketData?.ticket) return

      try {
        socket = new WebSocket(buildWebSocketTicketUrl(ticketData.ticket))
      } catch {
        setStatus('offline')
        return
      }

      socket.onopen = () => {
        if (isDisposed) return
        attempt = 0
        setStatus('connected')
      }

      socket.onmessage = (evt) => {
        if (isDisposed) return
        setLastEventAt(new Date().toISOString())
        try {
          const parsed = JSON.parse(evt.data)
          if (onEventRef.current) {
            onEventRef.current(parsed)
          }
        } catch {
          // Ignore malformed frame
        }
      }

      socket.onerror = () => {
        if (!isDisposed) {
          setStatus('reconnecting')
        }
      }

      socket.onclose = (evt) => {
        if (isDisposed) return
        if (evt.code === 1008) {
          setStatus('unauthorized')
          return
        }
        scheduleReconnect()
      }
    }

    connect()

    return () => {
      isDisposed = true
      if (activeAbort) {
        activeAbort.abort()
      }
      if (reconnectTimer) {
        window.clearTimeout(reconnectTimer)
      }
      if (socket && socket.readyState < 2) {
        socket.close()
      }
    }
  }, [token])

  return { socketStatus: status, lastEventAt }
}
