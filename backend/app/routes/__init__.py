from app.routes.health import router as health_router
from app.routes.accidents import router as accidents_router
from app.routes.ambulances import router as ambulances_router
from app.routes.emergencies import router as emergencies_router
from app.routes.hospitals import router as hospitals_router
from app.routes.notifications import router as notifications_router
from app.routes.routing import router as routing_router
from app.routes.ws import router as ws_router
from app.routes.auth import router as auth_router
from app.routes.traffic import router as traffic_router
from app.routes.audits import router as audits_router
from app.routes.incidents import router as incidents_router
from app.routes.ml_advisory import router as ml_advisory_router
from app.routes.fleet_v1 import router as fleet_v1_router
from app.routes.hospitals_v1 import router as hospitals_v1_router
from app.routes.assignments_v1 import router as assignments_v1_router
from app.routes.routing_v1 import router as routing_v1_router
from app.routes.dispatch_v1 import router as dispatch_v1_router
from app.routes.handover_v1 import router as handover_v1_router
from app.routes.analytics_v1 import router as analytics_v1_router
from app.routes.reports_v1 import router as reports_v1_router
from app.routes.notifications_v1 import router as notifications_v1_router
from app.routes.resource_requests_v1 import router as resource_requests_v1_router
from app.routes.hospital_staff_v1 import router as hospital_staff_v1_router

__all__ = [
    "health_router",
    "accidents_router",
    "ambulances_router",
    "emergencies_router",
    "hospitals_router",
    "notifications_router",
    "routing_router",
    "ws_router",
    "auth_router",
    "traffic_router",
    "audits_router",
    "incidents_router",
    "ml_advisory_router",
    "fleet_v1_router",
    "hospitals_v1_router",
    "assignments_v1_router",
    "routing_v1_router",
    "dispatch_v1_router",
    "handover_v1_router",
    "analytics_v1_router",
    "reports_v1_router",
    "notifications_v1_router",
    "resource_requests_v1_router",
    "hospital_staff_v1_router",
]

