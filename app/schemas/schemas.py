from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field


# --- Auth & Users ---
class SetupStatusResponse(BaseModel):
    has_admin: bool
    database_connected: bool
    database_dialect: str = "sqlite"
    database_error: Optional[str] = None


class AdminRegisterRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=64, pattern=r"^[a-zA-Z0-9_.-]+$")
    email: EmailStr
    full_name: str = Field(..., min_length=2, max_length=120)
    password: str = Field(..., min_length=8, max_length=128)


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=191)
    password: str = Field(..., min_length=1, max_length=128)


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ForgotPasswordResponse(BaseModel):
    message: str
    smtp_configured: bool
    delivery_status: str


class ResetPasswordRequest(BaseModel):
    token: str = Field(..., min_length=16, max_length=256)
    new_password: str = Field(..., min_length=8, max_length=128)


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    email: str
    full_name: str
    role: str
    is_active: bool
    last_login_at: Optional[datetime] = None
    created_at: datetime


class UserCreateRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=64, pattern=r"^[a-zA-Z0-9_.-]+$")
    email: EmailStr
    full_name: str = Field(..., min_length=2, max_length=120)
    password: str = Field(..., min_length=8, max_length=128)
    role: Literal["admin", "viewer"] = "viewer"
    is_active: bool = True


class UserUpdateRequest(BaseModel):
    full_name: Optional[str] = Field(default=None, min_length=2, max_length=120)
    email: Optional[EmailStr] = None
    role: Optional[Literal["admin", "viewer"]] = None
    is_active: Optional[bool] = None


class AdminResetUserPasswordRequest(BaseModel):
    new_password: str = Field(..., min_length=8, max_length=128)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_at: datetime
    user: UserResponse


class UpdateProfileRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=120)
    email: EmailStr


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(..., min_length=1, max_length=128)
    new_password: str = Field(..., min_length=8, max_length=128)


# --- Residents & Biometrics (never exposes raw embeddings) ---
class FaceSampleResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    resident_id: int
    model_name: str
    quality_score: float
    source_type: str
    created_at: datetime
    has_image: bool = False


class ResidentCreate(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=120)
    relationship_label: str = Field(default="Resident", min_length=1, max_length=64)
    phone: Optional[str] = Field(default=None, max_length=32)
    email: Optional[EmailStr] = None
    notes: Optional[str] = Field(default=None, max_length=1000)
    consent_given: bool = True
    is_active: bool = True


class ResidentUpdate(BaseModel):
    full_name: Optional[str] = Field(default=None, min_length=2, max_length=120)
    relationship_label: Optional[str] = Field(default=None, min_length=1, max_length=64)
    phone: Optional[str] = Field(default=None, max_length=32)
    email: Optional[EmailStr] = None
    notes: Optional[str] = Field(default=None, max_length=1000)
    consent_given: Optional[bool] = None
    is_active: Optional[bool] = None


class ResidentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    full_name: str
    relationship_label: str
    phone: Optional[str] = None
    email: Optional[str] = None
    notes: Optional[str] = None
    consent_given: bool
    consent_timestamp: Optional[datetime] = None
    is_active: bool
    created_at: datetime
    updated_at: datetime
    face_count: int = 0
    faces: List[FaceSampleResponse] = []


class WebcamCaptureRequest(BaseModel):
    image_base64: str = Field(..., min_length=32)


class FaceEnrollResult(BaseModel):
    face_id: int
    resident_id: int
    quality_score: float
    model_name: str
    source_type: str
    message: str


# --- Cameras ---
class CameraCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    source_identifier: str = Field(default="0", min_length=1, max_length=255)
    location: str = Field(default="Main Entrance", min_length=1, max_length=120)
    resolution_width: int = Field(default=640, ge=320, le=3840)
    resolution_height: int = Field(default=480, ge=240, le=2160)
    fps: int = Field(default=15, ge=1, le=60)
    is_enabled: bool = True


class CameraUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=120)
    source_identifier: Optional[str] = Field(default=None, min_length=1, max_length=255)
    location: Optional[str] = Field(default=None, min_length=1, max_length=120)
    resolution_width: Optional[int] = Field(default=None, ge=320, le=3840)
    resolution_height: Optional[int] = Field(default=None, ge=240, le=2160)
    fps: Optional[int] = Field(default=None, ge=1, le=60)
    is_enabled: Optional[bool] = None


class CameraResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    source_identifier: str
    location: str
    resolution_width: int
    resolution_height: int
    fps: int
    is_enabled: bool
    is_active: bool
    status: str
    last_error: Optional[str] = None
    last_frame_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime


class ProbedCamera(BaseModel):
    index: int
    name: str
    available: bool
    width: Optional[int] = None
    height: Optional[int] = None


class FrameAnalyzeRequest(BaseModel):
    camera_id: Optional[int] = None
    image_base64: str = Field(..., min_length=32)
    record_event: bool = True


class DetectedFaceResult(BaseModel):
    bbox: List[int]
    event_type: Literal["recognized_resident", "unknown_visitor"]
    person_label: str
    resident_id: Optional[int] = None
    similarity_score: Optional[float] = None
    liveness_status: str
    liveness_score: Optional[float] = None
    event_id: Optional[int] = None
    alert_id: Optional[int] = None


class FrameAnalyzeResponse(BaseModel):
    faces_detected: int
    detections: List[DetectedFaceResult]
    ai_model: str
    notice: str


# --- Visitor Events & Alerts ---
class VisitorEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    camera_id: Optional[int] = None
    camera_name: Optional[str] = None
    resident_id: Optional[int] = None
    resident_name: Optional[str] = None
    event_type: str
    person_label: str
    similarity_score: Optional[float] = None
    liveness_status: str
    liveness_score: Optional[float] = None
    has_snapshot: bool = False
    review_status: str
    review_notes: Optional[str] = None
    reviewed_by: Optional[int] = None
    reviewed_at: Optional[datetime] = None
    detected_at: datetime


class VisitorEventReviewRequest(BaseModel):
    review_status: Literal[
        "unreviewed",
        "confirmed_resident",
        "known_guest",
        "benign_visitor",
        "suspicious",
    ]
    review_notes: Optional[str] = Field(default=None, max_length=1000)


class SecurityAlertResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    visitor_event_id: Optional[int] = None
    camera_id: Optional[int] = None
    camera_name: Optional[str] = None
    alert_type: str
    severity: str
    title: str
    message: str
    is_acknowledged: bool
    acknowledged_by: Optional[int] = None
    acknowledged_at: Optional[datetime] = None
    created_at: datetime
    has_snapshot: bool = False


# --- Notifications ---
class NotificationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: Optional[int] = None
    alert_id: Optional[int] = None
    title: str
    message: str
    category: str
    severity: str
    is_read: bool
    read_at: Optional[datetime] = None
    created_at: datetime


# --- Audit Logs ---
class AuditLogResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: Optional[int] = None
    username: Optional[str] = None
    action: str
    resource_type: str
    resource_id: Optional[str] = None
    status: str
    ip_address: Optional[str] = None
    user_agent: Optional[str] = None
    details: Optional[Dict[str, Any]] = None
    created_at: datetime


# --- AI Assistant ---
class AssistantAskRequest(BaseModel):
    question: str = Field(..., min_length=2, max_length=1000)


class AssistantStatusResponse(BaseModel):
    llm_available: bool
    configured_provider: str
    active_provider: str
    model_name: Optional[str] = None
    message: str


class AssistantMessageResponse(BaseModel):
    id: int
    role: str
    content: str
    provider: Optional[str] = None
    model_name: Optional[str] = None
    facts: Optional[Dict[str, Any]] = None
    created_at: datetime


class AssistantAskResponse(BaseModel):
    answer: str
    llm_available: bool
    provider: str
    model_name: Optional[str] = None
    status_message: str
    facts: Dict[str, Any]
    message_id: int


# --- System Settings ---
class SystemSettingsResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    recognition_threshold: float
    liveness_enabled: bool
    liveness_threshold: float
    store_unknown_snapshots: bool
    store_recognized_snapshots: bool
    retention_days: int
    alert_cooldown_seconds: int
    repeated_unknown_threshold: int
    repeated_unknown_window_minutes: int
    quiet_hours_enabled: bool
    quiet_hours_start: str
    quiet_hours_end: str
    activity_spike_multiplier: float
    notifications_enabled: bool
    email_notifications_enabled: bool
    notification_email: Optional[str] = None
    webhook_url: Optional[str] = None
    privacy_consent_required: bool
    updated_at: datetime


class SystemSettingsUpdate(BaseModel):
    recognition_threshold: Optional[float] = Field(default=None, ge=0.2, le=0.95)
    liveness_enabled: Optional[bool] = None
    liveness_threshold: Optional[float] = Field(default=None, ge=0.1, le=0.95)
    store_unknown_snapshots: Optional[bool] = None
    store_recognized_snapshots: Optional[bool] = None
    retention_days: Optional[int] = Field(default=None, ge=1, le=3650)
    alert_cooldown_seconds: Optional[int] = Field(default=None, ge=1, le=3600)
    repeated_unknown_threshold: Optional[int] = Field(default=None, ge=2, le=50)
    repeated_unknown_window_minutes: Optional[int] = Field(default=None, ge=1, le=180)
    quiet_hours_enabled: Optional[bool] = None
    quiet_hours_start: Optional[str] = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    quiet_hours_end: Optional[str] = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    activity_spike_multiplier: Optional[float] = Field(default=None, ge=1.2, le=10.0)
    notifications_enabled: Optional[bool] = None
    email_notifications_enabled: Optional[bool] = None
    notification_email: Optional[EmailStr] = None
    webhook_url: Optional[str] = Field(default=None, max_length=512)
    privacy_consent_required: Optional[bool] = None


# --- Dashboard Analytics ---
class DailyAnalyticsPoint(BaseModel):
    date: str
    recognized: int
    unknown: int


class DashboardSummaryResponse(BaseModel):
    total_residents: int
    active_residents: int
    enrolled_face_samples: int = 0
    recognized_today: int
    unknown_today: int
    unacknowledged_alerts: int
    unread_notifications: int = 0
    active_insights: int = 0
    cameras_total: int
    cameras_connected: int
    recent_activity: List[VisitorEventResponse]
    recent_alerts: List[SecurityAlertResponse]
    daily_analytics: List[DailyAnalyticsPoint]
    ai_engine_ready: bool
    ai_engine_name: str
    ai_engine_status: Optional[Dict[str, Any]] = None
    ai_assistant_available: bool = False
    ai_assistant_provider: str = "none"
    database_dialect: str = "sqlite"
    safety_notice: str
