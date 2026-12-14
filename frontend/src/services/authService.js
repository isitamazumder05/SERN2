import { apiRequest } from './apiClient'

export const STAFF_ROLES = [
  {
    value: 'Ambulance Staff',
    label: 'Ambulance Paramedic / Fleet Staff',
    shortLabel: 'Ambulance Fleet',
    emoji: '🚑',
    idLabel: 'Ambulance ID',
    idPlaceholder: 'e.g. KA-01-EM-1080',
    idHelp: 'Assigned unit registration or fleet dispatch identifier.',
  },
  {
    value: 'Hospital Staff',
    label: 'Hospital Trauma Unit Desk',
    shortLabel: 'Hospital Trauma Desk',
    emoji: '🏥',
    idLabel: 'Hospital ID',
    idPlaceholder: 'e.g. HOSP-BLR-01',
    idHelp: 'Facility identifier assigned to your trauma desk.',
  },
  {
    value: 'Administrator',
    label: 'Administrator',
    shortLabel: 'Command Administrator',
    emoji: '👑',
    idLabel: 'Admin ID',
    idPlaceholder: 'e.g. ADMIN-HQ-2026',
    idHelp: 'Centralized command authorization identifier.',
  },
]

export const CITIZEN_ROLE = 'Public Citizen'

export const authService = {
  /**
   * Citizen login via backend /auth/login enforcing the Public Citizen role.
   */
  loginCitizen({ email, password }) {
    return apiRequest('/auth/login', {
      method: 'POST',
      body: {
        email: email.trim(),
        password,
        role: CITIZEN_ROLE,
      },
    })
  },

  /**
   * Citizen-only self-registration via backend /auth/register.
   */
  registerCitizen({ name, email, password }) {
    return apiRequest('/auth/register', {
      method: 'POST',
      body: {
        name: name.trim(),
        email: email.trim(),
        password,
        role: CITIZEN_ROLE,
      },
    })
  },

  /**
   * Staff demonstration login validated server-side against env-configured credentials.
   */
  loginStaff({ email, password, role, credentialId }) {
    const body = {
      email: email.trim(),
      password,
      role,
    }
    if (credentialId && credentialId.trim()) {
      body.credential_id = credentialId.trim()
    }
    return apiRequest('/auth/staff-login', {
      method: 'POST',
      body,
    })
  },

  /**
   * Validate persisted JWT session against backend /auth/me.
   */
  getSession(token) {
    return apiRequest('/auth/me', {
      method: 'GET',
      token,
    })
  },

  /**
   * Issue a single-use short-lived WebSocket authentication ticket via POST /ws/ticket.
   */
  issueWebSocketTicket(token, signal) {
    return apiRequest('/ws/ticket', {
      method: 'POST',
      token,
      signal,
    })
  },

  validateStaffInvitation(token) {
    return apiRequest(`/v1/hospital-staff/activate/validate?token=${encodeURIComponent(token)}`, {
      method: 'GET',
    })
  },

  activateStaffAccount({ token, password }) {
    return apiRequest('/v1/hospital-staff/activate', {
      method: 'POST',
      body: { token, password },
    })
  },

  /**
   * Query backend health status (database + AccidentDetectionML availability).
   */
  getBackendHealth() {
    return apiRequest('/health', {
      method: 'GET',
    })
  },
}
