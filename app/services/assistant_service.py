import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

import httpx
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from app.ai.face_detection import face_detection_service
from app.core.config import get_settings
from app.database.init_db import ensure_default_settings
from app.models.entities import (
    ActivityInsight,
    Camera,
    FaceEmbedding,
    Resident,
    SecurityAlert,
    VisitorEvent,
)

logger = logging.getLogger(__name__)


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def build_security_context(db: Session) -> Dict[str, Any]:
    """Assemble strictly real, non-secret, non-biometric facts from the live database."""
    now = utcnow()
    start_of_today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    seven_days_ago = start_of_today - timedelta(days=6)
    sys_settings = ensure_default_settings(db)

    total_residents = int(db.query(func.count(Resident.id)).scalar() or 0)
    active_residents = int(
        db.query(func.count(Resident.id)).filter(Resident.is_active.is_(True)).scalar() or 0
    )
    enrolled_embeddings = int(db.query(func.count(FaceEmbedding.id)).scalar() or 0)

    today_events = (
        db.query(VisitorEvent)
        .options(joinedload(VisitorEvent.camera))
        .filter(VisitorEvent.detected_at >= start_of_today)
        .order_by(VisitorEvent.detected_at.desc())
        .all()
    )
    today_recognized = [e for e in today_events if e.event_type == "recognized_resident"]
    today_unknown = [e for e in today_events if e.event_type == "unknown_visitor"]

    total_events_all = int(db.query(func.count(VisitorEvent.id)).scalar() or 0)
    total_unknown_all = int(
        db.query(func.count(VisitorEvent.id))
        .filter(VisitorEvent.event_type == "unknown_visitor")
        .scalar()
        or 0
    )
    total_recognized_all = int(
        db.query(func.count(VisitorEvent.id))
        .filter(VisitorEvent.event_type == "recognized_resident")
        .scalar()
        or 0
    )
    unreviewed_unknown_all = int(
        db.query(func.count(VisitorEvent.id))
        .filter(
            VisitorEvent.event_type == "unknown_visitor",
            VisitorEvent.review_status == "unreviewed",
        )
        .scalar()
        or 0
    )

    last_event = (
        db.query(VisitorEvent)
        .options(joinedload(VisitorEvent.camera))
        .order_by(VisitorEvent.detected_at.desc())
        .first()
    )

    recent_7d = (
        db.query(VisitorEvent)
        .options(joinedload(VisitorEvent.camera))
        .filter(VisitorEvent.detected_at >= seven_days_ago)
        .order_by(VisitorEvent.detected_at.desc())
        .limit(50)
        .all()
    )

    rec_people_rows = (
        db.query(
            VisitorEvent.person_label,
            func.count(VisitorEvent.id),
            func.max(VisitorEvent.detected_at),
        )
        .filter(VisitorEvent.event_type == "recognized_resident")
        .group_by(VisitorEvent.person_label)
        .order_by(func.max(VisitorEvent.detected_at).desc())
        .all()
    )

    cameras = db.query(Camera).order_by(Camera.id.asc()).all()
    connected_cams = [c for c in cameras if c.status == "connected"]

    unack_alerts = int(
        db.query(func.count(SecurityAlert.id))
        .filter(SecurityAlert.is_acknowledged.is_(False))
        .scalar()
        or 0
    )
    recent_alerts = (
        db.query(SecurityAlert).order_by(SecurityAlert.created_at.desc()).limit(10).all()
    )

    active_insights = (
        db.query(ActivityInsight)
        .filter(ActivityInsight.is_dismissed.is_(False))
        .order_by(ActivityInsight.created_at.desc())
        .limit(8)
        .all()
    )

    ai_status = face_detection_service.get_status()

    return {
        "snapshot_utc": now.isoformat() + "Z",
        "today_utc_date": start_of_today.strftime("%Y-%m-%d"),
        "residents": {
            "total_profiles": total_residents,
            "active_profiles": active_residents,
            "enrolled_face_samples": enrolled_embeddings,
        },
        "events_today": {
            "total": len(today_events),
            "recognized_residents": len(today_recognized),
            "unknown_visitors": len(today_unknown),
            "details": [
                {
                    "id": e.id,
                    "person_label": e.person_label,
                    "event_type": e.event_type,
                    "camera": e.camera.name if e.camera else "Browser / Manual Feed",
                    "similarity_score": e.similarity_score,
                    "liveness_status": e.liveness_status,
                    "review_status": e.review_status,
                    "detected_at_utc": e.detected_at.isoformat() + "Z",
                }
                for e in today_events[:25]
            ],
        },
        "events_totals": {
            "all_time_total": total_events_all,
            "all_time_recognized": total_recognized_all,
            "all_time_unknown": total_unknown_all,
            "unreviewed_unknown": unreviewed_unknown_all,
            "last_7_days_count": len(recent_7d),
        },
        "last_visitor": (
            {
                "id": last_event.id,
                "person_label": last_event.person_label,
                "event_type": last_event.event_type,
                "camera": last_event.camera.name if last_event.camera else "Browser / Manual Feed",
                "similarity_score": last_event.similarity_score,
                "review_status": last_event.review_status,
                "detected_at_utc": last_event.detected_at.isoformat() + "Z",
            }
            if last_event
            else None
        ),
        "recognized_enrolled_people": [
            {
                "name": name,
                "recognition_count": int(cnt),
                "last_seen_utc": last_dt.isoformat() + "Z" if last_dt else None,
            }
            for name, cnt, last_dt in rec_people_rows
        ],
        "cameras": {
            "total": len(cameras),
            "connected_count": len(connected_cams),
            "list": [
                {
                    "id": c.id,
                    "name": c.name,
                    "location": c.location,
                    "status": c.status,
                    "is_enabled": c.is_enabled,
                    "last_error": c.last_error,
                    "last_frame_at_utc": c.last_frame_at.isoformat() + "Z" if c.last_frame_at else None,
                }
                for c in cameras
            ],
        },
        "alerts": {
            "unacknowledged_count": unack_alerts,
            "recent": [
                {
                    "id": a.id,
                    "alert_type": a.alert_type,
                    "severity": a.severity,
                    "title": a.title,
                    "is_acknowledged": a.is_acknowledged,
                    "created_at_utc": a.created_at.isoformat() + "Z",
                }
                for a in recent_alerts
            ],
        },
        "active_analysis_insights": [
            {
                "type": i.insight_type,
                "severity": i.severity,
                "title": i.title,
                "summary": i.summary,
                "event_count": i.event_count,
                "created_at_utc": i.created_at.isoformat() + "Z",
            }
            for i in active_insights
        ],
        "face_recognition_engine": {
            "ready": ai_status["ready"],
            "model_name": ai_status["model_name"],
            "archive_corrupted": ai_status["archive_corrupted"],
            "status_detail": ai_status["message"],
        },
        "rules": {
            "recognition_threshold": sys_settings.recognition_threshold,
            "retention_days": sys_settings.retention_days,
            "repeated_unknown_threshold": sys_settings.repeated_unknown_threshold,
            "repeated_unknown_window_minutes": sys_settings.repeated_unknown_window_minutes,
            "quiet_hours_enabled": sys_settings.quiet_hours_enabled,
        },
        "recent_events_sample": [
            {
                "id": e.id,
                "person_label": e.person_label,
                "event_type": e.event_type,
                "camera": e.camera.name if e.camera else "Browser / Manual Feed",
                "similarity_score": e.similarity_score,
                "review_status": e.review_status,
                "detected_at_utc": e.detected_at.isoformat() + "Z",
            }
            for e in recent_7d[:20]
        ],
    }


def _probe_ollama(base_url: str) -> Tuple[bool, Optional[str]]:
    url = f"{base_url.rstrip('/')}/api/tags"
    try:
        with httpx.Client(timeout=1.5) as client:
            resp = client.get(url)
            if resp.status_code == 200:
                return True, None
            return False, f"Ollama returned HTTP {resp.status_code}"
    except Exception:
        return False, "Ollama server is not reachable at configured OLLAMA_BASE_URL."


def get_assistant_status() -> Dict[str, Any]:
    """Check which real LLM provider is configured/reachable without fabricating availability."""
    settings = get_settings()
    choice = (settings.AI_PROVIDER or "auto").strip().lower()

    if choice == "none":
        return {
            "llm_available": False,
            "configured_provider": "none",
            "active_provider": "none",
            "model_name": None,
            "message": "AI LLM provider is disabled (AI_PROVIDER=none). Assistant returns verified database facts only.",
        }

    if choice == "openai" or (choice == "auto" and settings.OPENAI_API_KEY.strip()):
        if not settings.OPENAI_API_KEY.strip():
            return {
                "llm_available": False,
                "configured_provider": "openai",
                "active_provider": "none",
                "model_name": settings.OPENAI_MODEL,
                "message": "OPENAI_API_KEY is missing in backend/.env.",
            }
        return {
            "llm_available": True,
            "configured_provider": choice,
            "active_provider": "openai",
            "model_name": settings.OPENAI_MODEL,
            "message": f"Connected to OpenAI API ({settings.OPENAI_MODEL}).",
        }

    if choice == "gemini" or (choice == "auto" and settings.GEMINI_API_KEY.strip()):
        if not settings.GEMINI_API_KEY.strip():
            return {
                "llm_available": False,
                "configured_provider": "gemini",
                "active_provider": "none",
                "model_name": settings.GEMINI_MODEL,
                "message": "GEMINI_API_KEY is missing in backend/.env.",
            }
        return {
            "llm_available": True,
            "configured_provider": choice,
            "active_provider": "gemini",
            "model_name": settings.GEMINI_MODEL,
            "message": f"Connected to Google Gemini API ({settings.GEMINI_MODEL}).",
        }

    if choice in ("ollama", "auto"):
        ok, err = _probe_ollama(settings.OLLAMA_BASE_URL)
        if ok:
            return {
                "llm_available": True,
                "configured_provider": choice,
                "active_provider": "ollama",
                "model_name": settings.OLLAMA_MODEL,
                "message": f"Connected to local Ollama server ({settings.OLLAMA_MODEL}).",
            }
        if choice == "ollama":
            return {
                "llm_available": False,
                "configured_provider": "ollama",
                "active_provider": "none",
                "model_name": settings.OLLAMA_MODEL,
                "message": err or "Local Ollama server unavailable.",
            }

    return {
        "llm_available": False,
        "configured_provider": choice,
        "active_provider": "none",
        "model_name": None,
        "message": (
            "No external LLM API key (OPENAI_API_KEY / GEMINI_API_KEY) is configured and local Ollama is not running. "
            "The assistant will answer strictly with verified database facts until a real LLM is configured."
        ),
    }


_SYSTEM_PROMPT = """You are the SmartHome AI Security Assistant inside an actual home security dashboard.
STRICT RULES:
1. Rely ONLY on the JSON database snapshot provided to you. NEVER invent visitor names, counts, timestamps, or camera statuses.
2. Always organize your answer into two clear sections:
   **Stored Facts (from database)** — exact numbers, timestamps (UTC), labels, camera states directly from the JSON.
   **AI Interpretation & Recommendations** — practical, concise home security analysis and next steps based strictly on those facts.
3. Never claim to detect weapons, criminal intentions, emotions, or dangerous behavior. Unknown Visitor simply means an unmatched face.
4. Keep answers clear, concise, factual, and honest when data is empty (e.g., 0 events or no cameras configured).
"""


def _call_openai(question: str, context: Dict[str, Any]) -> str:
    settings = get_settings()
    payload = {
        "model": settings.OPENAI_MODEL,
        "temperature": 0.2,
        "messages": [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {
                "role": "user",
                "content": (
                    f"Database snapshot (UTC):\n{json.dumps(context, indent=2)}\n\n"
                    f"User question: {question}"
                ),
            },
        ],
    }
    headers = {
        "Authorization": f"Bearer {settings.OPENAI_API_KEY.strip()}",
        "Content-Type": "application/json",
    }
    with httpx.Client(timeout=settings.AI_ASSISTANT_TIMEOUT_SEC) as client:
        resp = client.post("https://api.openai.com/v1/chat/completions", json=payload, headers=headers)
        resp.raise_for_status()
        data = resp.json()
        return data["choices"][0]["message"]["content"].strip()


def _call_gemini(question: str, context: Dict[str, Any]) -> str:
    settings = get_settings()
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{settings.GEMINI_MODEL}:generateContent"
    )
    payload = {
        "systemInstruction": {"parts": [{"text": _SYSTEM_PROMPT}]},
        "contents": [
            {
                "role": "user",
                "parts": [
                    {
                        "text": (
                            f"Database snapshot (UTC):\n{json.dumps(context, indent=2)}\n\n"
                            f"User question: {question}"
                        )
                    }
                ],
            }
        ],
        "generationConfig": {"temperature": 0.2},
    }
    with httpx.Client(timeout=settings.AI_ASSISTANT_TIMEOUT_SEC) as client:
        resp = client.post(url, params={"key": settings.GEMINI_API_KEY.strip()}, json=payload)
        resp.raise_for_status()
        data = resp.json()
        return data["candidates"][0]["content"]["parts"][0]["text"].strip()


def _call_ollama(question: str, context: Dict[str, Any]) -> str:
    settings = get_settings()
    url = f"{settings.OLLAMA_BASE_URL.rstrip('/')}/api/chat"
    payload = {
        "model": settings.OLLAMA_MODEL,
        "stream": False,
        "messages": [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {
                "role": "user",
                "content": (
                    f"Database snapshot (UTC):\n{json.dumps(context, indent=2)}\n\n"
                    f"User question: {question}"
                ),
            },
        ],
    }
    with httpx.Client(timeout=settings.AI_ASSISTANT_TIMEOUT_SEC) as client:
        resp = client.post(url, json=payload)
        resp.raise_for_status()
        data = resp.json()
        return data["message"]["content"].strip()


def format_verified_facts_reply(question: str, ctx: Dict[str, Any], notice: str) -> str:
    """
    Honest non-LLM database fact formatter used ONLY when no real LLM API or local Ollama is available.
    Clearly labels output as raw database facts (not AI-generated interpretation).
    """
    q = question.lower()
    lines: List[str] = [
        "**Verified Database Facts (No LLM Configured / Unavailable)**",
        f"_Status: {notice}_",
        "",
    ]

    if "camera" in q or "connected" in q or "stream" in q:
        cams = ctx["cameras"]
        lines.append(f"- Configured cameras: **{cams['total']}** ({cams['connected_count']} connected)")
        if cams["list"]:
            for c in cams["list"]:
                err = f" — Error: {c['last_error']}" if c["last_error"] else ""
                lines.append(f"  - **{c['name']}** ({c['location']}): `{c['status']}`{err}")
        else:
            lines.append("- No cameras are configured yet in the database.")
        fe = ctx["face_recognition_engine"]
        lines.append(f"- Face Recognition Engine (`{fe['model_name']}`): {fe['status_detail']}")
    elif "unknown" in q:
        lines.append(f"- Unknown visitor events today (UTC {ctx['today_utc_date']}): **{ctx['events_today']['unknown_visitors']}**")
        lines.append(f"- All-time unknown visitor events: **{ctx['events_totals']['all_time_unknown']}**")
        lines.append(f"- Unreviewed unknown events: **{ctx['events_totals']['unreviewed_unknown']}**")
        unks = [e for e in ctx["events_today"]["details"] if e["event_type"] == "unknown_visitor"]
        if unks:
            lines.append("- Today's unknown visitor timestamps:")
            for e in unks[:10]:
                lines.append(f"  - {e['detected_at_utc']} at **{e['camera']}** (review: `{e['review_status']}`)")
    elif "last" in q:
        lv = ctx["last_visitor"]
        if lv:
            lines.append(
                f"- Last detected visitor: **{lv['person_label']}** (`{lv['event_type']}`) "
                f"at **{lv['detected_at_utc']}** on **{lv['camera']}** "
                f"(review: `{lv['review_status']}`)."
            )
        else:
            lines.append("- No visitor events have been recorded in the database yet.")
    elif "enrolled" in q or "recognized" in q or "resident" in q:
        res = ctx["residents"]
        lines.append(
            f"- Registered resident profiles: **{res['total_profiles']}** "
            f"({res['active_profiles']} active), enrolled face samples: **{res['enrolled_face_samples']}**."
        )
        people = ctx["recognized_enrolled_people"]
        if people:
            lines.append("- Enrolled people recognized in stored events:")
            for p in people:
                lines.append(f"  - **{p['name']}**: {p['recognition_count']} time(s), last seen {p['last_seen_utc']}")
        else:
            lines.append("- No enrolled residents have been matched in stored visitor events yet.")
    elif "today" in q or "who visited" in q:
        et = ctx["events_today"]
        lines.append(f"- Total detections today (UTC {ctx['today_utc_date']}): **{et['total']}**")
        lines.append(f"- Recognized residents: **{et['recognized_residents']}**")
        lines.append(f"- Unknown visitors: **{et['unknown_visitors']}**")
        if et["details"]:
            for e in et["details"][:12]:
                lines.append(f"  - {e['detected_at_utc']} — **{e['person_label']}** (`{e['event_type']}`) at {e['camera']}")
        else:
            lines.append("- No visitors were detected today.")
    else:
        et = ctx["events_today"]
        lines.append(f"- Today's events (UTC {ctx['today_utc_date']}): **{et['total']}** ({et['recognized_residents']} recognized, {et['unknown_visitors']} unknown)")
        lines.append(f"- All-time stored events: **{ctx['events_totals']['all_time_total']}** ({ctx['events_totals']['all_time_unknown']} unknown, {ctx['events_totals']['unreviewed_unknown']} unreviewed)")
        lines.append(f"- Registered residents: **{ctx['residents']['total_profiles']}** ({ctx['residents']['enrolled_face_samples']} encrypted face sample(s))")
        lines.append(f"- Cameras: **{ctx['cameras']['connected_count']} / {ctx['cameras']['total']}** connected")
        lines.append(f"- Unacknowledged alerts: **{ctx['alerts']['unacknowledged_count']}**")
        if ctx["last_visitor"]:
            lv = ctx["last_visitor"]
            lines.append(f"- Last visitor event: **{lv['person_label']}** at {lv['detected_at_utc']} ({lv['camera']})")
        else:
            lines.append("- Last visitor event: None recorded yet.")
        lines.append(f"- Face Recognition Engine: {ctx['face_recognition_engine']['status_detail']}")

    lines.append("")
    lines.append(
        "_To enable AI-generated interpretation and recommendations, configure `OPENAI_API_KEY`, "
        "`GEMINI_API_KEY`, or start local Ollama (`OLLAMA_BASE_URL`) in `backend/.env`._"
    )
    return "\n".join(lines)


def answer_security_question(db: Session, question: str) -> Dict[str, Any]:
    ctx = build_security_context(db)
    status = get_assistant_status()

    if not status["llm_available"]:
        return {
            "answer": format_verified_facts_reply(question, ctx, status["message"]),
            "llm_available": False,
            "provider": "db-facts-only",
            "model_name": None,
            "status_message": status["message"],
            "facts": ctx,
        }

    active = status["active_provider"]
    try:
        if active == "openai":
            answer = _call_openai(question, ctx)
        elif active == "gemini":
            answer = _call_gemini(question, ctx)
        elif active == "ollama":
            answer = _call_ollama(question, ctx)
        else:
            raise RuntimeError(f"Unsupported AI provider: {active}")
        return {
            "answer": answer,
            "llm_available": True,
            "provider": active,
            "model_name": status["model_name"],
            "status_message": status["message"],
            "facts": ctx,
        }
    except Exception as exc:
        logger.warning("LLM provider '%s' failed: %s", active, exc)
        err_note = f"Configured LLM provider '{active}' failed ({type(exc).__name__}). Showing verified database facts only."
        return {
            "answer": format_verified_facts_reply(question, ctx, err_note),
            "llm_available": False,
            "provider": "db-facts-only",
            "model_name": status["model_name"],
            "status_message": err_note,
            "facts": ctx,
        }
