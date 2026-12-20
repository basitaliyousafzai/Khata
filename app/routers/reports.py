from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.orm import Session

from app.auth import require_auth
from app.database import get_db
from app.models import Setting
from app.services.export import export_report_csv, export_report_excel
from app.services.ledger import generate_report
from app.services.pdf import generate_report_pdf

router = APIRouter(prefix="/api/reports", tags=["reports"], dependencies=[Depends(require_auth)])


def _num_style(db: Session) -> str:
    s = db.query(Setting).filter(Setting.key == "number_format").first()
    return s.value if s and s.value else "south_asian"


@router.get("/{report_type}")
def get_report(
    report_type: str,
    date_from: Optional[date] = Query(None),
    date_to: Optional[date] = Query(None),
    target_date: Optional[date] = Query(None),
    year: Optional[int] = Query(None),
    month: Optional[int] = Query(None),
    account_id: Optional[int] = Query(None),
    contact_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
):
    try:
        return generate_report(
            db,
            report_type=report_type,
            date_from=date_from,
            date_to=date_to,
            target_date=target_date,
            year=year,
            month=month,
            account_id=account_id,
            contact_id=contact_id,
            style=_num_style(db),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/{report_type}/export/{fmt}")
def export_report(
    report_type: str,
    fmt: str,
    date_from: Optional[date] = Query(None),
    date_to: Optional[date] = Query(None),
    target_date: Optional[date] = Query(None),
    year: Optional[int] = Query(None),
    month: Optional[int] = Query(None),
    account_id: Optional[int] = Query(None),
    contact_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
):
    try:
        data = generate_report(
            db,
            report_type=report_type,
            date_from=date_from,
            date_to=date_to,
            target_date=target_date,
            year=year,
            month=month,
            account_id=account_id,
            contact_id=contact_id,
            style=_num_style(db),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    f = fmt.lower()
    fname_base = f"khata_{report_type}_{date.today().isoformat()}"

    if f == "pdf":
        content = generate_report_pdf(db, data)
        return Response(
            content=content,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{fname_base}.pdf"'},
        )
    if f in ("xlsx", "excel"):
        content = export_report_excel(data)
        return Response(
            content=content,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{fname_base}.xlsx"'},
        )
    if f == "csv":
        content = export_report_csv(data)
        return Response(
            content=content,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{fname_base}.csv"'},
        )
    raise HTTPException(status_code=400, detail="Unsupported export format. Use pdf, xlsx, or csv.")
