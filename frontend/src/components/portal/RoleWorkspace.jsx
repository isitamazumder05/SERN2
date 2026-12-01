import { useCallback, useState } from 'react'
import { useAuth } from '../../hooks/useAuth'
import { useOperationsSocket } from '../../hooks/useOperationsSocket'
import { AdminPortal } from './AdminPortal'
import { AmbulancePortal } from './AmbulancePortal'
import { CitizenPortal } from './CitizenPortal'
import { HospitalPortal } from './HospitalPortal'
import { PortalShell } from './PortalShell'

export function RoleWorkspace({ onReturnHome, onSignOut }) {
  const { user, token, logout } = useAuth()
  const [lastSocketEvent, setLastSocketEvent] = useState(null)

  const handleSocketEvent = useCallback((evt) => {
    setLastSocketEvent({ event: evt, receivedAt: Date.now() })
  }, [])

  const { socketStatus } = useOperationsSocket(token, handleSocketEvent)

  const handleSignOut = () => {
    logout()
    onSignOut()
  }

  const sharedProps = {
    user,
    token,
    socketStatus,
    lastSocketEvent,
    onReturnHome,
    onSignOut: handleSignOut,
  }

  if (user?.role === 'Administrator') {
    return <AdminPortal {...sharedProps} />
  }
  if (user?.role === 'Ambulance Staff') {
    return <AmbulancePortal {...sharedProps} />
  }
  if (user?.role === 'Hospital Staff') {
    return <HospitalPortal {...sharedProps} />
  }
  if (user?.role === 'Public Citizen') {
    return <CitizenPortal {...sharedProps} />
  }

  return (
    <PortalShell
      user={user}
      navItems={[]}
      activeTab=""
      onSelectTab={() => {}}
      title="Unsupported Session Role"
      subtitle="No workspace is mapped to the current account role."
      socketStatus={socketStatus}
      onReturnHome={onReturnHome}
      onSignOut={handleSignOut}
    >
      <div className="portal-card portal-banner portal-banner--error">
        <span>Unknown role &ldquo;{user?.role}&rdquo;. Please sign in again with a valid role.</span>
      </div>
    </PortalShell>
  )
}
