import csv
from datetime import datetime
import io
from typing import Any, Dict, List, Optional

from fpdf import FPDF
from sqlalchemy.orm import Session

from app.models.audit_log import AuditLog
from app.models.incident import Incident
from app.services.analytics_service import AnalyticsService
from app.services.audit_service import AuditService
from app.utils.datetime_utils import utc_now

MAX_EXPORT_ROWS = 2000


def _csv_safe_cell(val: Any) -> str:
    if val is None:
        return ""
    s = str(val).replace("\r\n", " ").replace("\n", " ")
    if s and s[0] in ("=", "+", "-", "@", "\t"):
        return "'" + s
    return s


def _pdf_safe_text(val: Any, max_len: int = 120) -> str:
    if val is None:
        return ""
    s = str(val).replace("→", "->").replace("—", "--").replace("–", "-").replace("\n", " ")
    cleaned = s.encode("latin-1", errors="replace").decode("latin-1")
    if len(cleaned) > max_len:
        return cleaned[: max_len - 3] + "..."
    return cleaned


class ReportExportService:
    """Generates RFC-4180 CSV (built-in csv) and structured PDF (fpdf2) reports from DB records."""

    @staticmethod
    def _fetch_audits(
        db: Session,
        *,
        action: Optional[str] = None,
        entity_type: Optional[str] = None,
        entity_id: Optional[str] = None,
        actor_role: Optional[str] = None,
        search: Optional[str] = None,
        start_date: Optional[datetime] = None,
        end_date: Optional[datetime] = None,
    ) -> tuple[List[AuditLog], int]:
        return AuditService.query_logs(
            db,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            actor_role=actor_role,
            search=search,
            start_date=start_date,
            end_date=end_date,
            limit=500,
            offset=0,
        )

    @staticmethod
    def _fetch_incidents(
        db: Session,
        *,
        status_filter: Optional[str] = None,
        category_filter: Optional[str] = None,
        start_date: Optional[datetime] = None,
        end_date: Optional[datetime] = None,
    ) -> List[Incident]:
        q = db.query(Incident)
        if status_filter:
            q = q.filter(Incident.status == status_filter.strip().upper())
        if category_filter:
            q = q.filter(Incident.category == category_filter.strip().upper())
        if start_date:
            q = q.filter(Incident.created_at >= start_date)
        if end_date:
            q = q.filter(Incident.created_at <= end_date)
        return q.order_by(Incident.created_at.desc(), Incident.id.desc()).limit(MAX_EXPORT_ROWS).all()

    @classmethod
    def generate_csv(
        cls,
        db: Session,
        *,
        report_type: str,
        actor: dict,
        filters: Dict[str, Any],
    ) -> bytes:
        buf = io.StringIO()
        writer = csv.writer(buf, lineterminator="\r\n")
        now_str = utc_now().isoformat() + "Z"

        writer.writerow(["# SERN Operational Report Export"])
        writer.writerow(["# report_type", report_type, "generated_at_utc", now_str, "exported_by_role", actor.get("role")])
        writer.writerow(["# filters", str({k: str(v) for k, v in filters.items() if v is not None})])

        if report_type == "incidents":
            rows = cls._fetch_incidents(
                db,
                status_filter=filters.get("status"),
                category_filter=filters.get("category"),
                start_date=filters.get("start_date"),
                end_date=filters.get("end_date"),
            )
            writer.writerow(["# total_records", len(rows)])
            writer.writerow([
                "id",
                "reference_code",
                "source",
                "category",
                "severity",
                "status",
                "latitude",
                "longitude",
                "emergency_id",
                "created_at",
                "verified_at",
                "resolved_at",
            ])
            for inc in rows:
                writer.writerow([
                    inc.id,
                    _csv_safe_cell(inc.reference_code),
                    _csv_safe_cell(inc.source),
                    _csv_safe_cell(inc.category),
                    _csv_safe_cell(inc.severity),
                    _csv_safe_cell(inc.status),
                    inc.latitude,
                    inc.longitude,
                    inc.emergency_id or "",
                    inc.created_at.isoformat() if inc.created_at else "",
                    inc.verified_at.isoformat() if inc.verified_at else "",
                    inc.resolved_at.isoformat() if inc.resolved_at else "",
                ])
        elif report_type == "summary":
            summary = AnalyticsService.compute_summary(
                db,
                start_date=filters.get("start_date"),
                end_date=filters.get("end_date"),
            )
            writer.writerow([
                "# timezone",
                summary["filters"]["timezone"],
                "start_date",
                summary["filters"]["start_date"] or "ALL",
                "end_date",
                summary["filters"]["end_date"] or "ALL",
            ])
            writer.writerow([
                "# dataset",
                "operational_only_simulations_excluded",
                "legacy_simulated_incidents_excluded",
                summary["dataset_integrity"]["legacy_simulated_incidents_excluded"],
            ])
            writer.writerow(["section", "metric", "value", "unit", "sample_size", "median", "std_dev", "q1", "q3", "iqr"])
            writer.writerow(["incidents", "total_operational", summary["incidents"]["total"], "count", "", "", "", "", "", ""])
            writer.writerow(["incidents", "verified_count", summary["incidents"]["verified_count"], "count", "", "", "", "", "", ""])
            writer.writerow(["incidents", "rejected_count", summary["incidents"]["rejected_count"], "count", "", "", "", "", "", ""])
            writer.writerow(["incidents", "pending_count", summary["incidents"]["pending_count"], "count", "", "", "", "", "", ""])
            writer.writerow(["incidents", "resolved_count", summary["incidents"]["resolved_count"], "count", "", "", "", "", "", ""])
            writer.writerow(["emergencies", "total", summary["emergencies"]["total"], "count", "", "", "", "", "", ""])
            writer.writerow(["emergencies", "dispatched_count", summary["emergencies"]["dispatched_count"], "count", "", "", "", "", "", ""])
            writer.writerow(["emergencies", "completed_count", summary["emergencies"]["completed_count"], "count", "", "", "", "", "", ""])
            writer.writerow(["fleet", "total", summary["fleet"]["total"], "units", "", "", "", "", "", ""])
            writer.writerow(["fleet", "active_count", summary["fleet"]["active_count"], "units", "", "", "", "", "", ""])
            writer.writerow(["fleet", "utilization_rate_percent", summary["fleet"]["utilization_rate_percent"], "percent", "", "", "", "", "", ""])
            writer.writerow(["hospitals", "total", summary["hospitals"]["total"], "facilities", "", "", "", "", "", ""])
            writer.writerow(["hospitals", "general_beds_available", summary["hospitals"]["general_beds_available"], "beds", "", "", "", "", "", ""])
            writer.writerow(["hospitals", "icu_beds_available", summary["hospitals"]["icu_beds_available"], "beds", "", "", "", "", "", ""])
            for tkey, tval in summary["timing_metrics"].items():
                writer.writerow([
                    "timing_metrics",
                    tkey,
                    tval["average_minutes"] if tval["average_minutes"] is not None else "",
                    tval.get("unit", "minutes"),
                    tval["sample_size"],
                    tval["median_minutes"] if tval["median_minutes"] is not None else "",
                    tval["std_dev_minutes"] if tval["std_dev_minutes"] is not None else "",
                    tval["q1_minutes"] if tval["q1_minutes"] is not None else "",
                    tval["q3_minutes"] if tval["q3_minutes"] is not None else "",
                    tval["iqr_minutes"] if tval["iqr_minutes"] is not None else "",
                ])
        else:
            rows, total = cls._fetch_audits(
                db,
                action=filters.get("action"),
                entity_type=filters.get("entity_type"),
                entity_id=filters.get("entity_id"),
                actor_role=filters.get("actor_role"),
                search=filters.get("search"),
                start_date=filters.get("start_date"),
                end_date=filters.get("end_date"),
            )
            writer.writerow(["# total_matching_records", total, "exported_records", len(rows)])
            writer.writerow(["id", "created_at", "actor_role", "actor_id", "action", "entity_type", "entity_id", "reason"])
            for row in rows:
                writer.writerow([
                    row.id,
                    row.created_at.isoformat() if row.created_at else "",
                    _csv_safe_cell(row.actor_role),
                    _csv_safe_cell(row.actor_id),
                    _csv_safe_cell(row.action),
                    _csv_safe_cell(row.entity_type),
                    _csv_safe_cell(row.entity_id),
                    _csv_safe_cell(row.reason),
                ])

        return buf.getvalue().encode("utf-8")

    @classmethod
    def generate_pdf(
        cls,
        db: Session,
        *,
        report_type: str,
        actor: dict,
        filters: Dict[str, Any],
    ) -> bytes:
        pdf = FPDF(orientation="L", unit="mm", format="A4")
        pdf.set_auto_page_break(auto=True, margin=14)
        pdf.add_page()

        now_str = utc_now().strftime("%Y-%m-%d %H:%M:%S UTC")
        pdf.set_font("Helvetica", "B", 15)
        pdf.cell(0, 9, _pdf_safe_text(f"SERN Operational Report - {report_type.upper()}"), new_x="LMARGIN", new_y="NEXT")

        pdf.set_font("Helvetica", "", 9)
        pdf.cell(
            0,
            6,
            _pdf_safe_text(f"Generated: {now_str} | Authorized Role: {actor.get('role')}", 180),
            new_x="LMARGIN",
            new_y="NEXT",
        )
        clean_filters = {k: str(v) for k, v in filters.items() if v is not None}
        pdf.cell(
            0,
            6,
            _pdf_safe_text(f"Applied Filters: {clean_filters or 'None'}", 180),
            new_x="LMARGIN",
            new_y="NEXT",
        )
        pdf.ln(3)

        if report_type == "incidents":
            rows = cls._fetch_incidents(
                db,
                status_filter=filters.get("status"),
                category_filter=filters.get("category"),
                start_date=filters.get("start_date"),
                end_date=filters.get("end_date"),
            )
            pdf.set_font("Helvetica", "B", 9)
            pdf.cell(0, 6, f"Total Incidents Matching Filters: {len(rows)}", new_x="LMARGIN", new_y="NEXT")
            if not rows:
                pdf.set_font("Helvetica", "I", 10)
                pdf.cell(0, 8, "No incidents match the selected criteria.", new_x="LMARGIN", new_y="NEXT")
            else:
                headers = [("ID", 14), ("Reference", 38), ("Source", 34), ("Category", 38), ("Severity", 24), ("Status", 44), ("Created At", 44)]
                pdf.set_font("Helvetica", "B", 8)
                for label, width in headers:
                    pdf.cell(width, 7, label, border=1)
                pdf.ln()
                pdf.set_font("Helvetica", "", 8)
                for inc in rows[:500]:
                    vals = [
                        (str(inc.id), 14),
                        (_pdf_safe_text(inc.reference_code, 22), 38),
                        (_pdf_safe_text(inc.source, 20), 34),
                        (_pdf_safe_text(inc.category, 22), 38),
                        (_pdf_safe_text(inc.severity, 12), 24),
                        (_pdf_safe_text(inc.status, 24), 44),
                        (_pdf_safe_text(inc.created_at.strftime("%Y-%m-%d %H:%M"), 20), 44),
                    ]
                    for v, w in vals:
                        pdf.cell(w, 6, v, border=1)
                    pdf.ln()
        elif report_type == "summary":
            summary = AnalyticsService.compute_summary(
                db,
                start_date=filters.get("start_date"),
                end_date=filters.get("end_date"),
            )
            pdf.set_font("Helvetica", "B", 10)
            pdf.cell(
                0,
                7,
                _pdf_safe_text(
                    f"Operational Summary (UTC | Simulated Excluded: {summary['dataset_integrity']['legacy_simulated_incidents_excluded']})"
                ),
                new_x="LMARGIN",
                new_y="NEXT",
            )
            pdf.set_font("Helvetica", "", 9)
            lines = [
                f"Incidents Total: {summary['incidents']['total']} (Verified: {summary['incidents']['verified_count']}, Rejected: {summary['incidents']['rejected_count']}, Pending: {summary['incidents']['pending_count']}, Resolved: {summary['incidents']['resolved_count']})",
                f"Emergencies Total: {summary['emergencies']['total']} (Dispatched: {summary['emergencies']['dispatched_count']}, Completed: {summary['emergencies']['completed_count']})",
                f"Ambulance Fleet: {summary['fleet']['total']} total, {summary['fleet']['active_count']} active, {summary['fleet']['utilization_rate_percent']}% utilization, {summary['fleet']['stale_or_unreported_location_count']} stale/unreported GPS",
                f"Hospitals: {summary['hospitals']['total']} total, General {summary['hospitals']['general_beds_available']}/{summary['hospitals']['general_beds_total']}, ICU {summary['hospitals']['icu_beds_available']}/{summary['hospitals']['icu_beds_total']}, Trauma {summary['hospitals']['trauma_capacity_available']}/{summary['hospitals']['trauma_capacity_total']}",
            ]
            for line in lines:
                pdf.cell(0, 6, _pdf_safe_text(line, 180), new_x="LMARGIN", new_y="NEXT")
            pdf.ln(2)
            pdf.set_font("Helvetica", "B", 9)
            pdf.cell(0, 6, "Timing Metrics (Unit: minutes, Operational Records Only)", new_x="LMARGIN", new_y="NEXT")
            pdf.set_font("Helvetica", "", 8)
            for tkey, tval in summary["timing_metrics"].items():
                tline = (
                    f"{tkey}: n={tval['sample_size']}, mean={tval['average_minutes']}, "
                    f"median={tval['median_minutes']}, sd={tval['std_dev_minutes']}, "
                    f"q1={tval['q1_minutes']}, q3={tval['q3_minutes']}, iqr={tval['iqr_minutes']}"
                )
                pdf.cell(0, 5, _pdf_safe_text(tline, 180), new_x="LMARGIN", new_y="NEXT")
        else:
            rows, total = cls._fetch_audits(
                db,
                action=filters.get("action"),
                entity_type=filters.get("entity_type"),
                entity_id=filters.get("entity_id"),
                actor_role=filters.get("actor_role"),
                search=filters.get("search"),
                start_date=filters.get("start_date"),
                end_date=filters.get("end_date"),
            )
            pdf.set_font("Helvetica", "B", 9)
            pdf.cell(0, 6, f"Audit Records: {total} total (showing {len(rows)})", new_x="LMARGIN", new_y="NEXT")
            if not rows:
                pdf.set_font("Helvetica", "I", 10)
                pdf.cell(0, 8, "No audit events match the selected criteria.", new_x="LMARGIN", new_y="NEXT")
            else:
                headers = [("ID", 14), ("Timestamp (UTC)", 38), ("Actor Role", 34), ("Action", 52), ("Entity", 42), ("Reason", 88)]
                pdf.set_font("Helvetica", "B", 8)
                for label, width in headers:
                    pdf.cell(width, 7, label, border=1)
                pdf.ln()
                pdf.set_font("Helvetica", "", 8)
                for row in rows:
                    vals = [
                        (str(row.id), 14),
                        (_pdf_safe_text(row.created_at.strftime("%Y-%m-%d %H:%M:%S") if row.created_at else "", 22), 38),
                        (_pdf_safe_text(row.actor_role or "System", 20), 34),
                        (_pdf_safe_text(row.action, 32), 52),
                        (_pdf_safe_text(f"{row.entity_type}#{row.entity_id}", 26), 42),
                        (_pdf_safe_text(row.reason or "-", 52), 88),
                    ]
                    for v, w in vals:
                        pdf.cell(w, 6, v, border=1)
                    pdf.ln()

        return bytes(pdf.output())
