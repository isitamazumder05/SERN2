import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  Activity,
  Ambulance,
  BarChart3,
  Building2,
  ClipboardCheck,
  Cpu,
  Map as MapIcon,
  Navigation,
  RefreshCw,
  ShieldCheck,
  UserPlus,
} from 'lucide-react'
import { operationsService } from '../../services/operationsService'
import { OsmOperationsMap } from './OsmOperationsMap'
import { PortalShell } from './PortalShell'
import { AdminAiSimulatorPanel } from './admin/AdminAiSimulatorPanel'
import { AdminAnalyticsAuditPanel } from './admin/AdminAnalyticsAuditPanel'
import { AdminCoordinationPanel } from './admin/AdminCoordinationPanel'
import { AdminDispatchPanel } from './admin/AdminDispatchPanel'
import { AdminFleetHospitalPanel } from './admin/AdminFleetHospitalPanel'
import { AdminHospitalStaffPanel } from './admin/AdminHospitalStaffPanel'
import { AdminIncidentsPanel } from './admin/AdminIncidentsPanel'
import { formatDateTime, getStatusTone } from './portalUtils'

export function AdminPortal({
  user,
  token,
  socketStatus,
  lastSocketEvent,
  onReturnHome,
  onSignOut,
}) {
  const [activeTab, setActiveTab] = useState('overview')
  const [incidents, setIncidents] = useState([])
  const [ambulances, setAmbulances] = useState([])
  const [hospitals, setHospitals] = useState([])
  const [missions, setMissions] = useState([])
  const [analytics, setAnalytics] = useState(null)
  const [audits, setAudits] = useState([])
  const [auditTotal, setAuditTotal] = useState(0)
  const [loading, setLoading] = useState(true)
  const [banner, setBanner] = useState(null)

  const [incStatusFilter, setIncStatusFilter] = useState('')
  const [incSearch, setIncSearch] = useState('')
  const [simTargetIncidentId, setSimTargetIncidentId] = useState(null)

  const [dateFilter, setDateFilter] = useState({ start_date: '', end_date: '' })
  const [auditFilter, setAuditFilter] = useState({
    action: '',
    actor_role: '',
    actor_id: '',
    search: '',
  })

  const loadAnalyticsAndAudits = useCallback(async () => {
    if (!token) return
    try {
      const [anaRes, audRes] = await Promise.all([
        operationsService.getAnalyticsSummary(token, {
          start_date: dateFilter.start_date ? `${dateFilter.start_date}T00:00:00` : undefined,
          end_date: dateFilter.end_date ? `${dateFilter.end_date}T23:59:59` : undefined,
        }),
        operationsService.listAudits(token, {
          limit: 100,
          action: auditFilter.action || undefined,
          actor_role: auditFilter.actor_role || undefined,
          actor_id: auditFilter.actor_id || undefined,
          search: auditFilter.search || undefined,
          start_date: dateFilter.start_date ? `${dateFilter.start_date}T00:00:00` : undefined,
          end_date: dateFilter.end_date ? `${dateFilter.end_date}T23:59:59` : undefined,
        }),
      ])
      setAnalytics(anaRes)
      setAudits(audRes?.items || [])
      setAuditTotal(audRes?.total || 0)
    } catch (err) {
      setBanner({ type: 'error', text: err?.message || 'Failed to load analytics or audits.' })
    }
  }, [token, dateFilter, auditFilter])

  const loadAll = useCallback(async () => {
    if (!token) return
    setLoading(true)
    try {
      const [incRes, ambRes, hospRes, missRes] = await Promise.all([
        operationsService.listIncidents(token, {
          limit: 150,
          status: incStatusFilter || undefined,
          search: incSearch || undefined,
        }),
        operationsService.listAmbulances(token, { limit: 150 }),
        operationsService.listHospitals(token, { limit: 150 }),
        operationsService.listMyAmbulanceMissions(token, { include_completed: true }),
      ])
      setIncidents(incRes?.items || [])
      setAmbulances(ambRes?.items || [])
      setHospitals(hospRes?.items || [])
      setMissions(missRes?.items || [])
      await loadAnalyticsAndAudits()
    } catch (err) {
      setBanner({ type: 'error', text: err?.message || 'Failed to refresh command dashboard.' })
    } finally {
      setLoading(false)
    }
  }, [token, incStatusFilter, incSearch, loadAnalyticsAndAudits])

  useEffect(() => {
    loadAll()
  }, [loadAll])

  useEffect(() => {
    if (lastSocketEvent) {
      loadAll()
    }
  }, [lastSocketEvent, loadAll])

  const pendingVerificationCount = useMemo(
    () =>
      incidents.filter((i) => i.status === 'PENDING_VERIFICATION' || i.status === 'MORE_INFO_REQUESTED').length,
    [incidents],
  )
  const dispatchReadyCount = useMemo(
    () => incidents.filter((i) => i.status === 'DISPATCH_APPROVED').length,
    [incidents],
  )
  const activeMissions = useMemo(
    () => missions.filter((m) => m.emergency_status !== 'COMPLETED' && m.emergency_status !== 'CANCELLED'),
    [missions],
  )
  const overviewRoutes = useMemo(
    () =>
      activeMissions
        .filter((m) => Array.isArray(m.route?.leaflet_latlngs) && m.route.leaflet_latlngs.length >= 2)
        .map((m) => ({
          id: `ov-route-${m.emergency_id}`,
          latlngs: m.route.leaflet_latlngs,
          color: '#6455a6',
          label: `Emergency #${m.emergency_id} (${m.route.distance_km} km)`,
        })),
    [activeMissions],
  )

  const pendingResourceCount = useMemo(
    () =>
      ambulances.filter((a) => ['SUBMITTED', 'PENDING_REVIEW', 'MORE_INFORMATION_REQUESTED'].includes(a.approval_status))
        .length +
      hospitals.filter((h) => ['SUBMITTED', 'PENDING_REVIEW', 'MORE_INFORMATION_REQUESTED'].includes(h.approval_status))
        .length,
    [ambulances, hospitals],
  )

  const navItems = [
    { id: 'overview', label: 'Operations Map', icon: MapIcon, count: activeMissions.length },
    { id: 'incidents', label: 'Incident Queue', icon: ClipboardCheck, count: pendingVerificationCount },
    { id: 'simulator', label: 'AI Simulator', icon: Cpu },
    { id: 'dispatch', label: 'Dispatch Simulator', icon: Navigation, count: dispatchReadyCount },
    { id: 'coordination', label: 'Resource Onboarding', icon: ShieldCheck, count: pendingResourceCount },
    { id: 'hospital_staff', label: 'Hospital Staff', icon: UserPlus },
    { id: 'fleet', label: 'Fleet & Hospitals', icon: Building2, count: ambulances.length + hospitals.length },
    { id: 'analytics', label: 'Analytics & Audits', icon: BarChart3 },
  ]

  return (
    <PortalShell
      user={user}
      navItems={navItems}
      activeTab={activeTab}
      onSelectTab={setActiveTab}
      title="Administrator Operations Center"
      subtitle="Human-verified incident triage, non-mutating OSM dispatch simulation, fleet governance, and audit analytics."
      socketStatus={socketStatus}
      onReturnHome={onReturnHome}
      onSignOut={onSignOut}
      topbarActions={
        <button type="button" className="portal-btn-sm" onClick={loadAll} disabled={loading}>
          <RefreshCw size={14} />
          Refresh All
        </button>
      }
    >
      {banner && (
        <div className={`portal-banner portal-banner--${banner.type}`} role="status">
          <span>{banner.text}</span>
          <button type="button" className="portal-btn-sm" onClick={() => setBanner(null)}>
            Dismiss
          </button>
        </div>
      )}

      {activeTab === 'overview' && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '1.15rem' }}>
          <div className="portal-kpi-grid">
            <div className="portal-card portal-card--compact">
              <div className="portal-kpi-label">Awaiting Verification</div>
              <div className="portal-kpi-value">{pendingVerificationCount}</div>
              <div className="portal-kpi-foot">Requires Administrator review</div>
            </div>
            <div className="portal-card portal-card--compact">
              <div className="portal-kpi-label">Dispatch Ready</div>
              <div className="portal-kpi-value">{dispatchReadyCount}</div>
              <div className="portal-kpi-foot">Approved for unit simulation</div>
            </div>
            <div className="portal-card portal-card--compact">
              <div className="portal-kpi-label">Fleet Units Ready</div>
              <div className="portal-kpi-value">
                {ambulances.filter((a) => a.is_active && a.approval_status === 'APPROVED' && a.status === 'AVAILABLE').length}
              </div>
              <div className="portal-kpi-foot">Out of {ambulances.length} registered units</div>
            </div>
            <div className="portal-card portal-card--compact">
              <div className="portal-kpi-label">Confirmed Bed Pool</div>
              <div className="portal-kpi-value">
                {hospitals
                  .filter((h) => h.is_active && h.approval_status === 'APPROVED' && !h.is_capacity_stale)
                  .reduce((acc, h) => acc + (h.general_beds_available || 0) + (h.icu_beds_available || 0), 0)}
              </div>
              <div className="portal-kpi-foot">Non-stale confirmed general + ICU beds</div>
            </div>
          </div>

          <div className="portal-grid-asymmetric">
            <div className="portal-card">
              <div className="portal-card__header">
                <h2 className="portal-card__title">Live Regional Operations Map (OSM)</h2>
              </div>
              <OsmOperationsMap
                height={420}
                incidents={incidents.filter((i) => i.status !== 'RESOLVED' && i.status !== 'REJECTED')}
                ambulances={ambulances.filter((a) => a.is_active)}
                hospitals={hospitals.filter((h) => h.is_active)}
                routes={overviewRoutes}
              />
            </div>

            <div className="portal-card">
              <div className="portal-card__header">
                <h2 className="portal-card__title">Active Missions ({activeMissions.length})</h2>
              </div>
              {activeMissions.length === 0 ? (
                <div className="portal-empty">No active ambulance missions right now.</div>
              ) : (
                <div style={{ display: 'flex', flexDirection: 'column', gap: '0.65rem' }}>
                  {activeMissions.map((m) => (
                    <div key={m.emergency_id} className="portal-card portal-card--compact">
                      <div className="portal-actions-row" style={{ justifyContent: 'space-between' }}>
                        <strong>
                          <Ambulance size={14} style={{ verticalAlign: 'middle', marginRight: 4 }} />
                          #{m.emergency_id} {m.incident?.reference_code || ''}
                        </strong>
                        <span className={`portal-badge portal-badge--${getStatusTone(m.emergency_status)}`}>
                          {m.emergency_status}
                        </span>
                      </div>
                      <div className="portal-muted" style={{ marginTop: '0.25rem' }}>
                        Unit: {m.ambulance?.ambulance_code || m.ambulance?.registration_number || '—'} • Hospital:{' '}
                        {m.hospital?.name || 'Pending Reassignment'} ({m.hospital_acceptance_status})
                      </div>
                      <div className="portal-muted">
                        Updated {formatDateTime(m.updated_at)}
                        {m.route ? ` • ${m.route.distance_km} km` : ''}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {activeTab === 'incidents' && (
        <AdminIncidentsPanel
          token={token}
          incidents={incidents}
          statusFilter={incStatusFilter}
          onChangeStatusFilter={setIncStatusFilter}
          searchQuery={incSearch}
          onChangeSearchQuery={setIncSearch}
          onReload={loadAll}
          onBanner={setBanner}
          onOpenSimulatorForIncident={(incId) => {
            setSimTargetIncidentId(incId)
            setActiveTab('dispatch')
          }}
        />
      )}

      {activeTab === 'dispatch' && (
        <AdminDispatchPanel
          token={token}
          incidents={incidents}
          ambulances={ambulances}
          hospitals={hospitals}
          missions={missions}
          initialIncidentId={simTargetIncidentId}
          onReload={loadAll}
          onBanner={setBanner}
        />
      )}

      {activeTab === 'simulator' && (
        <AdminAiSimulatorPanel token={token} onBanner={setBanner} />
      )}

      {activeTab === 'coordination' && (
        <AdminCoordinationPanel token={token} onReload={loadAll} onBanner={setBanner} />
      )}

      {activeTab === 'hospital_staff' && (
        <AdminHospitalStaffPanel token={token} onReload={loadAll} onBanner={setBanner} />
      )}

      {activeTab === 'fleet' && (
        <AdminFleetHospitalPanel
          token={token}
          ambulances={ambulances}
          hospitals={hospitals}
          onReload={loadAll}
          onBanner={setBanner}
        />
      )}

      {activeTab === 'analytics' && (
        <AdminAnalyticsAuditPanel
          token={token}
          analytics={analytics}
          audits={audits}
          auditTotal={auditTotal}
          dateFilter={dateFilter}
          onChangeDateFilter={setDateFilter}
          onApplyAnalyticsDate={loadAnalyticsAndAudits}
          auditFilter={auditFilter}
          onChangeAuditFilter={setAuditFilter}
          onSearchAudits={loadAnalyticsAndAudits}
          onBanner={setBanner}
        />
      )}
    </PortalShell>
  )
}
