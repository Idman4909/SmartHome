from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_admin
from app.database.session import get_db
from app.models.entities import ActivityInsight, User
from app.services.analysis_service import (
    compute_activity_summary,
    run_activity_analysis,
    serialize_insight,
)
from app.services.audit_service import log_audit

router = APIRouter(prefix="/api/analysis", tags=["AI Activity Analysis"])


@router.get("/summary")
def get_analysis_summary(
    days: int = Query(default=14, ge=7, le=90),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    return compute_activity_summary(db, days=days)


@router.post("/run")
def trigger_analysis(
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    result = run_activity_analysis(db)
    log_audit(
        db,
        "analysis.run",
        "analysis",
        user=current_user,
        request=request,
        details={"new_insights_count": result["new_insights_count"]},
    )
    return result


@router.get("/insights")
def list_insights(
    include_dismissed: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    query = db.query(ActivityInsight)
    if not include_dismissed:
        query = query.filter(ActivityInsight.is_dismissed.is_(False))
    rows = query.order_by(ActivityInsight.created_at.desc()).limit(limit).all()
    return [serialize_insight(i) for i in rows]


@router.post("/insights/{insight_id}/dismiss")
def dismiss_insight(
    insight_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    ins = db.query(ActivityInsight).filter(ActivityInsight.id == insight_id).first()
    if ins is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Insight not found.")
    ins.is_dismissed = True
    db.commit()
    log_audit(
        db,
        "analysis.insight_dismiss",
        "analysis",
        user=current_user,
        resource_id=insight_id,
        request=request,
    )
    return {"message": "Insight dismissed.", "id": insight_id}
