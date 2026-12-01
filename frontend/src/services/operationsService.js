import { apiDownloadBlob, apiRequest, buildQueryString } from './apiClient'

export const operationsService = {
  // ---- Incidents & Citizen Reporting (M2) ----
  submitIncident(token, formData) {
    return apiRequest('/v1/incidents', {
      method: 'POST',
      token,
      body: formData,
    })
  },

  listIncidents(token, filters = {}) {
    return apiRequest(`/v1/incidents${buildQueryString(filters)}`, { token })
  },

  getIncident(token, incidentId) {
    return apiRequest(`/v1/incidents/${incidentId}`, { token })
  },

  submitMoreInfo(token, incidentId, formData) {
    return apiRequest(`/v1/incidents/${incidentId}/more-info`, {
      method: 'POST',
      token,
      body: formData,
    })
  },

  fetchIncidentMediaBlob(token, incidentId, mediaId) {
    return apiDownloadBlob(`/v1/incidents/${incidentId}/media/${mediaId}`, { token })
  },

  verifyIncident(token, incidentId, payload) {
    return apiRequest(`/v1/incidents/${incidentId}/verify`, {
      method: 'POST',
      token,
      body: payload,
    })
  },

  rejectIncident(token, incidentId, payload) {
    return apiRequest(`/v1/incidents/${incidentId}/reject`, {
      method: 'POST',
      token,
      body: payload,
    })
  },

  requestMoreInfo(token, incidentId, payload) {
    return apiRequest(`/v1/incidents/${incidentId}/request-info`, {
      method: 'POST',
      token,
      body: payload,
    })
  },

  approveIncidentDispatch(token, incidentId, payload) {
    return apiRequest(`/v1/incidents/${incidentId}/approve-dispatch`, {
      method: 'POST',
      token,
      body: payload,
    })
  },

  runIncidentMlAdvisory(token, incidentId, sensorData) {
    return apiRequest(`/v1/incidents/${incidentId}/ml-advisory`, {
      method: 'POST',
      token,
      body: sensorData,
    })
  },

  // ---- Fleet / Ambulances (M3) ----
  listAmbulances(token, filters = {}) {
    return apiRequest(`/v1/ambulances${buildQueryString(filters)}`, { token })
  },

  registerAmbulance(token, payload) {
    return apiRequest('/v1/ambulances', {
      method: 'POST',
      token,
      body: payload,
    })
  },

  updateAmbulance(token, ambulanceId, payload) {
    return apiRequest(`/v1/ambulances/${ambulanceId}`, {
      method: 'PATCH',
      token,
      body: payload,
    })
  },

  setAmbulanceApproval(token, ambulanceId, payload) {
    return apiRequest(`/v1/ambulances/${ambulanceId}/approval`, {
      method: 'PATCH',
      token,
      body: payload,
    })
  },

  updateAmbulanceStatus(token, ambulanceId, payload) {
    return apiRequest(`/v1/ambulances/${ambulanceId}/status`, {
      method: 'PATCH',
      token,
      body: payload,
    })
  },

  updateAmbulanceLocation(token, ambulanceId, payload) {
    return apiRequest(`/v1/ambulances/${ambulanceId}/location`, {
      method: 'PATCH',
      token,
      body: payload,
    })
  },

  // ---- Hospitals (M3) ----
  listHospitals(token, filters = {}) {
    return apiRequest(`/v1/hospitals${buildQueryString(filters)}`, { token })
  },

  registerHospital(token, payload) {
    return apiRequest('/v1/hospitals', {
      method: 'POST',
      token,
      body: payload,
    })
  },

  updateHospital(token, hospitalId, payload) {
    return apiRequest(`/v1/hospitals/${hospitalId}`, {
      method: 'PATCH',
      token,
      body: payload,
    })
  },

  setHospitalApproval(token, hospitalId, payload) {
    return apiRequest(`/v1/hospitals/${hospitalId}/approval`, {
      method: 'PATCH',
      token,
      body: payload,
    })
  },

  updateHospitalCapacity(token, hospitalId, payload) {
    return apiRequest(`/v1/hospitals/${hospitalId}/capacity`, {
      method: 'PATCH',
      token,
      body: payload,
    })
  },

  getHospitalCapacityHistory(token, hospitalId, filters = {}) {
    return apiRequest(`/v1/hospitals/${hospitalId}/capacity-history${buildQueryString(filters)}`, {
      token,
    })
  },

  // ---- OSM Routing & Dispatch Simulator / Approval (M4) ----
  getRoutingStatus(token) {
    return apiRequest('/v1/routing/status', { token })
  },

  computeOsmRoute(token, payload) {
    return apiRequest('/v1/routing/route', {
      method: 'POST',
      token,
      body: payload,
    })
  },

  refreshOsmCache(token, payload = {}) {
    return apiRequest('/v1/routing/refresh-osm', {
      method: 'POST',
      token,
      body: payload,
    })
  },

  simulateDispatch(token, payload) {
    return apiRequest('/v1/dispatch/simulate', {
      method: 'POST',
      token,
      body: payload,
    })
  },

  approveAndExecuteDispatch(token, payload) {
    return apiRequest('/v1/dispatch/approve', {
      method: 'POST',
      token,
      body: payload,
    })
  },

  listAssignments(token, filters = {}) {
    return apiRequest(`/v1/assignments${buildQueryString(filters)}`, { token })
  },

  // ---- Hospital Incoming & Handover + Ambulance Missions (M4) ----
  listIncomingHospitalCases(token, filters = {}) {
    return apiRequest(`/v1/emergencies/incoming${buildQueryString(filters)}`, { token })
  },

  listMyAmbulanceMissions(token, filters = {}) {
    return apiRequest(`/v1/emergencies/my-missions${buildQueryString(filters)}`, { token })
  },

  acceptIncomingPatient(token, emergencyId, payload = {}) {
    return apiRequest(`/v1/emergencies/${emergencyId}/hospital-accept`, {
      method: 'POST',
      token,
      body: payload,
    })
  },

  rejectIncomingPatient(token, emergencyId, payload) {
    return apiRequest(`/v1/emergencies/${emergencyId}/hospital-reject`, {
      method: 'POST',
      token,
      body: payload,
    })
  },

  confirmHandover(token, emergencyId, payload = {}) {
    return apiRequest(`/v1/emergencies/${emergencyId}/handover`, {
      method: 'POST',
      token,
      body: payload,
    })
  },

  rerouteEmergencyHospital(token, emergencyId, hospitalId) {
    return apiRequest(`/emergencies/${emergencyId}/assign-hospital`, {
      method: 'POST',
      token,
      body: { hospital_id: hospitalId },
    })
  },

  // ---- Analytics, Audits, Notifications & Reports (M4) ----
  getAnalyticsSummary(token, filters = {}) {
    return apiRequest(`/v1/analytics/summary${buildQueryString(filters)}`, { token })
  },

  listAudits(token, filters = {}) {
    return apiRequest(`/v1/audits${buildQueryString(filters)}`, { token })
  },

  downloadReport(token, filters = {}) {
    return apiDownloadBlob(`/v1/reports/export${buildQueryString(filters)}`, { token })
  },

  listNotifications(token, filters = {}) {
    return apiRequest(`/v1/notifications${buildQueryString(filters)}`, { token })
  },

  // ---- Human-in-the-Loop Resource Onboarding & Coordination ----
  submitAmbulanceOnboarding(token, payload) {
    return apiRequest('/v1/ambulances/requests', {
      method: 'POST',
      token,
      body: payload,
    })
  },

  submitHospitalOnboarding(token, payload) {
    return apiRequest('/v1/hospitals/requests', {
      method: 'POST',
      token,
      body: payload,
    })
  },

  assignAmbulanceStaff(token, ambulanceId, userId, reassign = false) {
    return apiRequest(`/v1/ambulances/${ambulanceId}/assign-staff`, {
      method: 'POST',
      token,
      body: { user_id: userId, reassign: Boolean(reassign) },
    })
  },

  assignHospitalStaff(token, hospitalId, userId, reassign = false) {
    return apiRequest(`/v1/hospitals/${hospitalId}/assign-staff`, {
      method: 'POST',
      token,
      body: { user_id: userId, reassign: Boolean(reassign) },
    })
  },

  listApprovedFleet(token) {
    return apiRequest('/v1/ambulances/fleet', { token })
  },

  listApprovedHospitalNetwork(token) {
    return apiRequest('/v1/hospitals/network', { token })
  },

  listResourceRequests(token, filters = {}) {
    return apiRequest(`/v1/resource-requests${buildQueryString(filters)}`, { token })
  },

  getResourceRequestDetail(token, resourceType, resourceId) {
    return apiRequest(`/v1/resource-requests/${resourceType}/${resourceId}`, { token })
  },

  reviewResourceRequest(token, resourceType, resourceId, payload) {
    return apiRequest(`/v1/resource-requests/${resourceType}/${resourceId}/review`, {
      method: 'POST',
      token,
      body: payload,
    })
  },

  respondResourceMoreInfo(token, resourceType, resourceId, payload) {
    return apiRequest(`/v1/resource-requests/${resourceType}/${resourceId}/respond-info`, {
      method: 'POST',
      token,
      body: payload,
    })
  },

  listStaffCandidates(token, role = '') {
    return apiRequest(`/v1/resource-requests/staff-candidates${buildQueryString({ role })}`, { token })
  },

  // ---- AI Accident Detection Simulator (standalone non-mutating inference) ----
  runMlAdvisorySimulator(token, payload) {
    return apiRequest('/v1/ml/simulate', {
      method: 'POST',
      token,
      body: payload,
    })
  },

  // ---- Hospital Staff Onboarding & Invitations ----
  getHospitalStaffOverview(token) {
    return apiRequest('/v1/hospital-staff/overview', { token })
  },

  createHospitalStaffInvitation(token, payload) {
    return apiRequest('/v1/hospital-staff/invitations', {
      method: 'POST',
      token,
      body: payload,
    })
  },

  provisionHospitalStaffAccount(token, payload) {
    return apiRequest('/v1/hospital-staff/accounts', {
      method: 'POST',
      token,
      body: payload,
    })
  },

  revokeHospitalStaffInvitation(token, invitationId, reason = '') {
    return apiRequest(`/v1/hospital-staff/invitations/${invitationId}/revoke`, {
      method: 'POST',
      token,
      body: { reason: reason || undefined },
    })
  },

  reissueHospitalStaffInvitation(token, invitationId) {
    return apiRequest(`/v1/hospital-staff/invitations/${invitationId}/reissue`, {
      method: 'POST',
      token,
    })
  },

  listHospitalStaffAccounts(token, filters = {}) {
    return apiRequest(`/v1/hospital-staff/accounts${buildQueryString(filters)}`, { token })
  },

  resetHospitalStaffPassword(token, userId, payload) {
    return apiRequest(`/v1/hospital-staff/accounts/${userId}/reset-password`, {
      method: 'POST',
      token,
      body: payload,
    })
  },

  updateHospitalStaffAccountStatus(token, userId, payload) {
    return apiRequest(`/v1/hospital-staff/accounts/${userId}/status`, {
      method: 'PATCH',
      token,
      body: payload,
    })
  },
}
