import json
import logging
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session, joinedload

from app.database.init_db import ensure_default_settings
from app.models.entities import (
    ActivityInsight,
    Camera,
    SecurityAlert,
    SystemSettings,
    VisitorEvent,
)
from app.notifications.notifier import ws_manager
from app.services.audit_service import create_notification

logger = logging.getLogger(__name__)


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _is_within_quiet_hours(dt: datetime, start_hhmm: str, end_hhmm: str) -> bool:
    try:
        sh, sm = [int(x) for x in start_hhmm.split(":")]
        eh, em = [int(x) for x in end_hhmm.split(":")]
    except Exception:
        return False
    cur = dt.hour * 60 + dt.minute
    start = sh * 60 + sm
    end = eh * 60 + em
    if start == end:
        return False
    if start < end:
        return start <= cur < end
    # Wraps past midnight (e.g. 23:00 -> 06:00)
    return cur >= start or cur < end


def _recent_insight_exists(
    db: Session,
    insight_type: str,
    camera_id: Optional[int],
    cooldown_minutes: int = 30,
) -> bool:
    cutoff = utcnow() - timedelta(minutes=cooldown_minutes)
    query = db.query(ActivityInsight.id).filter(
        ActivityInsight.insight_type == insight_type,
        ActivityInsight.created_at >= cutoff,
    )
    if camera_id is None:
        query = query.filter(ActivityInsight.camera_id.is_(None))
    else:
        query = query.filter(ActivityInsight.camera_id == camera_id)
    return query.first() is not None


def check_repeated_unknown_realtime(
    db: Session,
    camera: Optional[Camera],
    sys_settings: SystemSettings,
    latest_event_id: Optional[int] = None,
) -> Optional[SecurityAlert]:
    """
    Triggered right after storing an unknown_visitor event.
    Flags repeated unrecognized detections within the configured time window.
    """
    threshold = max(2, int(sys_settings.repeated_unknown_threshold or 3))
    window_mins = max(1, int(sys_settings.repeated_unknown_window_minutes or 15))
    now = utcnow()
    window_start = now - timedelta(minutes=window_mins)
    camera_id = camera.id if camera else None
    camera_name = camera.name if camera else "Browser / Manual Feed"

    q = db.query(VisitorEvent).filter(
        VisitorEvent.event_type == "unknown_visitor",
        VisitorEvent.detected_at >= window_start,
    )
    if camera_id is not None:
        q = q.filter(VisitorEvent.camera_id == camera_id)
    else:
        q = q.filter(VisitorEvent.camera_id.is_(None))

    count = q.count()
    if count < threshold:
        return None

    # Deduplicate repeated alerts within the same window
    recent_alert = db.query(SecurityAlert.id).filter(
        SecurityAlert.alert_type == "repeated_unknown",
        SecurityAlert.created_at >= window_start,
    )
    if camera_id is not None:
        recent_alert = recent_alert.filter(SecurityAlert.camera_id == camera_id)
    else:
        recent_alert = recent_alert.filter(SecurityAlert.camera_id.is_(None))
    if recent_alert.first() is not None:
        return None

    title = f"Repeated Unknown Visitors ({camera_name})"
    message = (
        f"{count} unrecognized visitor detections occurred at {camera_name} within the last "
        f"{window_mins} minutes (rule threshold: {threshold}). "
        "This observation reflects stored recognition counts only and does not determine intent. "
        "Please review the recent snapshots."
    )
    alert = SecurityAlert(
        visitor_event_id=latest_event_id,
        camera_id=camera_id,
        alert_type="repeated_unknown",
        severity="attention",
        title=title,
        message=message,
        is_acknowledged=False,
        created_at=now,
    )
    db.add(alert)
    db.flush()

    insight = ActivityInsight(
        camera_id=camera_id,
        insight_type="repeated_unknown",
        severity="attention",
        title=title,
        summary=message,
        evidence_json=json.dumps(
            {
                "count": count,
                "window_minutes": window_mins,
                "threshold": threshold,
                "camera_name": camera_name,
            }
        ),
        event_count=count,
        window_start=window_start,
        window_end=now,
        is_dismissed=False,
        created_at=now,
    )
    db.add(insight)
    db.commit()
    db.refresh(alert)

    ws_manager.broadcast_threadsafe(
        {
            "type": "security_alert",
            "alert": {
                "id": alert.id,
                "visitor_event_id": alert.visitor_event_id,
                "camera_id": alert.camera_id,
                "camera_name": camera_name,
                "alert_type": alert.alert_type,
                "severity": alert.severity,
                "title": alert.title,
                "message": alert.message,
                "is_acknowledged": False,
                "has_snapshot": False,
                "created_at": alert.created_at.isoformat(),
            },
        }
    )
    create_notification(
        db,
        title=title,
        message=message,
        category="security",
        severity="attention",
        alert_id=alert.id,
    )
    return alert


def compute_activity_summary(db: Session, days: int = 14) -> Dict[str, Any]:
    """Compute honest, database-derived analytics with zero fabricated baselines."""
    sys_settings = ensure_default_settings(db)
    now = utcnow()
    start_of_today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    since = start_of_today - timedelta(days=days - 1)

    events = (
        db.query(VisitorEvent)
        .options(joinedload(VisitorEvent.camera), joinedload(VisitorEvent.resident))
        .filter(VisitorEvent.detected_at >= since)
        .order_by(VisitorEvent.detected_at.desc())
        .all()
    )

    hourly_recognized = [0] * 24
    hourly_unknown = [0] * 24
    daily_counts: Dict[str, Dict[str, int]] = {}
    for d in range(days - 1, -1, -1):
        key = (start_of_today - timedelta(days=d)).strftime("%Y-%m-%d")
        daily_counts[key] = {"recognized": 0, "unknown": 0}

    camera_counter: Counter[str] = Counter()
    review_counter: Counter[str] = Counter()
    quiet_hour_events = 0
    liveness_warnings = 0
    recognized_total = 0
    unknown_total = 0
    recognized_names: Counter[str] = Counter()

    for ev in events:
        hour = ev.detected_at.hour
        day_key = ev.detected_at.strftime("%Y-%m-%d")
        cam_label = ev.camera.name if ev.camera else "Browser / Manual Feed"
        camera_counter[cam_label] += 1
        review_counter[ev.review_status] += 1

        if ev.event_type == "recognized_resident":
            recognized_total += 1
            hourly_recognized[hour] += 1
            recognized_names[ev.person_label] += 1
            if day_key in daily_counts:
                daily_counts[day_key]["recognized"] += 1
        else:
            unknown_total += 1
            hourly_unknown[hour] += 1
            if day_key in daily_counts:
                daily_counts[day_key]["unknown"] += 1

        if sys_settings.quiet_hours_enabled and _is_within_quiet_hours(
            ev.detected_at, sys_settings.quiet_hours_start, sys_settings.quiet_hours_end
        ):
            quiet_hour_events += 1

        if ev.liveness_status in ("uncertain", "spoof_suspected"):
            liveness_warnings += 1

    today_key = start_of_today.strftime("%Y-%m-%d")
    today_total = daily_counts[today_key]["recognized"] + daily_counts[today_key]["unknown"]

    prior_days_totals = [
        v["recognized"] + v["unknown"]
        for k, v in daily_counts.items()
        if k != today_key and (v["recognized"] + v["unknown"]) > 0
    ]
    baseline_ready = len(prior_days_totals) >= 3
    baseline_avg = round(sum(prior_days_totals) / len(prior_days_totals), 2) if baseline_ready else None

    unreviewed_unknown = (
        db.query(VisitorEvent.id)
        .filter(
            VisitorEvent.event_type == "unknown_visitor",
            VisitorEvent.review_status == "unreviewed",
        )
        .count()
    )
    suspicious_marked = (
        db.query(VisitorEvent.id)
        .filter(VisitorEvent.review_status == "suspicious")
        .count()
    )

    cam_errors_24h = (
        db.query(SecurityAlert)
        .filter(
            SecurityAlert.alert_type == "camera_error",
            SecurityAlert.created_at >= (now - timedelta(hours=24)),
        )
        .all()
    )
    cam_error_counts: Dict[Optional[int], int] = Counter(a.camera_id for a in cam_errors_24h)
    cameras = db.query(Camera).order_by(Camera.id.asc()).all()
    camera_health = [
        {
            "camera_id": c.id,
            "name": c.name,
            "location": c.location,
            "status": c.status,
            "errors_last_24h": int(cam_error_counts.get(c.id, 0)),
            "last_error": c.last_error,
        }
        for c in cameras
    ]

    insights = (
        db.query(ActivityInsight)
        .filter(ActivityInsight.is_dismissed.is_(False))
        .order_by(ActivityInsight.created_at.desc())
        .limit(20)
        .all()
    )

    return {
        "period_days": days,
        "total_events": len(events),
        "recognized_total": recognized_total,
        "unknown_total": unknown_total,
        "today_total": today_total,
        "baseline_ready": baseline_ready,
        "baseline_days_with_data": len(prior_days_totals),
        "baseline_daily_average": baseline_avg,
        "quiet_hours_enabled": sys_settings.quiet_hours_enabled,
        "quiet_hours_window": f"{sys_settings.quiet_hours_start}–{sys_settings.quiet_hours_end} UTC",
        "quiet_hour_events": quiet_hour_events,
        "liveness_warnings": liveness_warnings,
        "unreviewed_unknown_total": unreviewed_unknown,
        "suspicious_marked_total": suspicious_marked,
        "repeated_unknown_rule": {
            "threshold": sys_settings.repeated_unknown_threshold,
            "window_minutes": sys_settings.repeated_unknown_window_minutes,
        },
        "hourly_distribution": [
            {
                "hour": f"{h:02d}:00",
                "recognized": hourly_recognized[h],
                "unknown": hourly_unknown[h],
            }
            for h in range(24)
        ],
        "daily_trend": [
            {
                "date": k[5:],
                "full_date": k,
                "recognized": v["recognized"],
                "unknown": v["unknown"],
            }
            for k, v in daily_counts.items()
        ],
        "camera_breakdown": [
            {"camera_name": name, "count": count}
            for name, count in camera_counter.most_common(10)
        ],
        "review_breakdown": dict(review_counter),
        "top_recognized_residents": [
            {"name": name, "count": count} for name, count in recognized_names.most_common(10)
        ],
        "camera_health": camera_health,
        "active_insights": [serialize_insight(i) for i in insights],
        "methodology_note": (
            "All metrics and alerts are computed directly from stored database events using configurable "
            "statistical and threshold rules. SmartHome AI does not detect weapons, criminal intent, or emotions."
        ),
    }


def serialize_insight(insight: ActivityInsight) -> Dict[str, Any]:
    evidence = None
    if insight.evidence_json:
        try:
            evidence = json.loads(insight.evidence_json)
        except Exception:
            evidence = None
    return {
        "id": insight.id,
        "camera_id": insight.camera_id,
        "insight_type": insight.insight_type,
        "severity": insight.severity,
        "title": insight.title,
        "summary": insight.summary,
        "evidence": evidence,
        "event_count": insight.event_count,
        "window_start": insight.window_start.isoformat() if insight.window_start else None,
        "window_end": insight.window_end.isoformat() if insight.window_end else None,
        "is_dismissed": insight.is_dismissed,
        "created_at": insight.created_at.isoformat(),
    }


def run_activity_analysis(db: Session) -> Dict[str, Any]:
    """Run rule-based pattern detection over real stored events and persist deduplicated insights."""
    sys_settings = ensure_default_settings(db)
    now = utcnow()
    created: List[ActivityInsight] = []

    # 1. Repeated unknown visitor bursts in the last 24h grouped by camera
    threshold = max(2, int(sys_settings.repeated_unknown_threshold or 3))
    window_mins = max(1, int(sys_settings.repeated_unknown_window_minutes or 15))
    since_24h = now - timedelta(hours=24)

    unk_24h = (
        db.query(VisitorEvent)
        .options(joinedload(VisitorEvent.camera))
        .filter(
            VisitorEvent.event_type == "unknown_visitor",
            VisitorEvent.detected_at >= since_24h,
        )
        .order_by(VisitorEvent.detected_at.asc())
        .all()
    )
    by_cam: Dict[Optional[int], List[VisitorEvent]] = defaultdict(list)
    cam_names: Dict[Optional[int], str] = {}
    for ev in unk_24h:
        by_cam[ev.camera_id].append(ev)
        cam_names[ev.camera_id] = ev.camera.name if ev.camera else "Browser / Manual Feed"

    for cam_id, evs in by_cam.items():
        # Sliding window to find peak burst
        max_cluster = 0
        best_start: Optional[datetime] = None
        best_end: Optional[datetime] = None
        left = 0
        for right in range(len(evs)):
            while (evs[right].detected_at - evs[left].detected_at) > timedelta(minutes=window_mins):
                left += 1
            cluster = right - left + 1
            if cluster > max_cluster:
                max_cluster = cluster
                best_start = evs[left].detected_at
                best_end = evs[right].detected_at
        if max_cluster >= threshold and not _recent_insight_exists(
            db, "repeated_unknown", cam_id, cooldown_minutes=60
        ):
            name = cam_names[cam_id]
            title = f"Repeated Unknown Visitor Pattern ({name})"
            summary = (
                f"Detected {max_cluster} unrecognized visitor events within {window_mins} minutes "
                f"on {name} in the past 24 hours (threshold: {threshold}). "
                "Human review recommended; recognition events do not establish intent."
            )
            ins = ActivityInsight(
                camera_id=cam_id,
                insight_type="repeated_unknown",
                severity="attention",
                title=title,
                summary=summary,
                evidence_json=json.dumps(
                    {
                        "peak_count": max_cluster,
                        "window_minutes": window_mins,
                        "threshold": threshold,
                        "camera_name": name,
                    }
                ),
                event_count=max_cluster,
                window_start=best_start,
                window_end=best_end,
                is_dismissed=False,
                created_at=now,
            )
            db.add(ins)
            created.append(ins)

    # 2. Quiet-hours activity pattern (only if enabled in settings)
    if sys_settings.quiet_hours_enabled:
        recent_all = (
            db.query(VisitorEvent)
            .filter(VisitorEvent.detected_at >= since_24h)
            .all()
        )
        qh_events = [
            e
            for e in recent_all
            if _is_within_quiet_hours(
                e.detected_at, sys_settings.quiet_hours_start, sys_settings.quiet_hours_end
            )
        ]
        if qh_events and not _recent_insight_exists(
            db, "unusual_hour", None, cooldown_minutes=120
        ):
            title = "Quiet-Hours Activity Recorded"
            summary = (
                f"{len(qh_events)} visitor event(s) were recorded during configured quiet hours "
                f"({sys_settings.quiet_hours_start}–{sys_settings.quiet_hours_end} UTC) in the last 24 hours."
            )
            ins = ActivityInsight(
                camera_id=None,
                insight_type="unusual_hour",
                severity="warning",
                title=title,
                summary=summary,
                evidence_json=json.dumps(
                    {
                        "quiet_hours_start": sys_settings.quiet_hours_start,
                        "quiet_hours_end": sys_settings.quiet_hours_end,
                        "count": len(qh_events),
                    }
                ),
                event_count=len(qh_events),
                window_start=since_24h,
                window_end=now,
                is_dismissed=False,
                created_at=now,
            )
            db.add(ins)
            created.append(ins)

    # 3. Activity spike compared to trailing 14-day baseline (only when baseline has >= 3 days with events)
    summary_stats = compute_activity_summary(db, days=14)
    if (
        summary_stats["baseline_ready"]
        and summary_stats["baseline_daily_average"] is not None
        and summary_stats["baseline_daily_average"] > 0
        and summary_stats["today_total"]
        >= summary_stats["baseline_daily_average"] * float(sys_settings.activity_spike_multiplier or 2.5)
        and not _recent_insight_exists(db, "activity_spike", None, cooldown_minutes=240)
    ):
        title = "Elevated Daily Event Volume"
        summary = (
            f"Today's event count ({summary_stats['today_total']}) is at least "
            f"{sys_settings.activity_spike_multiplier:.1f}x the trailing daily average "
            f"({summary_stats['baseline_daily_average']} events/day across "
            f"{summary_stats['baseline_days_with_data']} active prior days)."
        )
        ins = ActivityInsight(
            camera_id=None,
            insight_type="activity_spike",
            severity="warning",
            title=title,
            summary=summary,
            evidence_json=json.dumps(
                {
                    "today_total": summary_stats["today_total"],
                    "baseline_average": summary_stats["baseline_daily_average"],
                    "multiplier": sys_settings.activity_spike_multiplier,
                }
            ),
            event_count=summary_stats["today_total"],
            window_start=now.replace(hour=0, minute=0, second=0, microsecond=0),
            window_end=now,
            is_dismissed=False,
            created_at=now,
        )
        db.add(ins)
        created.append(ins)

    # 4. Camera instability check (3+ camera errors in 24h)
    cam_err_alerts = (
        db.query(SecurityAlert)
        .filter(
            SecurityAlert.alert_type == "camera_error",
            SecurityAlert.created_at >= since_24h,
        )
        .all()
    )
    err_counts = Counter(a.camera_id for a in cam_err_alerts if a.camera_id is not None)
    for cam_id, err_cnt in err_counts.items():
        if err_cnt >= 3 and not _recent_insight_exists(
            db, "camera_instability", cam_id, cooldown_minutes=120
        ):
            cam = db.query(Camera).filter(Camera.id == cam_id).first()
            cname = cam.name if cam else f"Camera #{cam_id}"
            title = f"Camera Instability Detected ({cname})"
            summary = (
                f"{cname} logged {err_cnt} connection error alert(s) in the last 24 hours. "
                "Check USB/RTSP connectivity, power, and Windows camera privacy settings."
            )
            ins = ActivityInsight(
                camera_id=cam_id,
                insight_type="camera_instability",
                severity="warning",
                title=title,
                summary=summary,
                evidence_json=json.dumps({"camera_name": cname, "errors_24h": err_cnt}),
                event_count=err_cnt,
                window_start=since_24h,
                window_end=now,
                is_dismissed=False,
                created_at=now,
            )
            db.add(ins)
            created.append(ins)

    if created:
        db.commit()
        for ins in created:
            db.refresh(ins)
            create_notification(
                db,
                title=ins.title,
                message=ins.summary,
                category="security",
                severity=ins.severity,
            )

    return {
        "new_insights_count": len(created),
        "new_insights": [serialize_insight(i) for i in created],
        "summary": compute_activity_summary(db, days=14),
    }
