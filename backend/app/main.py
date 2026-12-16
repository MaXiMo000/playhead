from __future__ import annotations

import os

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import models, schemas
from .anomaly import is_out_of_scope
from .database import Base, add_missing_columns, engine, get_db
from .middleware import MaxBodySizeMiddleware, SecurityHeadersMiddleware
from .security import verify_api_key

Base.metadata.create_all(bind=engine)
add_missing_columns(engine, models.Event.__table__)

app = FastAPI(title="Playhead API")

limiter = Limiter(key_func=get_remote_address)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(MaxBodySizeMiddleware)

# Real origin allowlist, not "*" -- set ALLOWED_ORIGINS (comma-separated) for
# any deployment beyond default local dev ports.
_default_origins = "http://localhost:5173,http://localhost:5174,http://127.0.0.1:5173"
allowed_origins = os.environ.get("ALLOWED_ORIGINS", _default_origins).split(",")
app.add_middleware(
    CORSMiddleware, allow_origins=allowed_origins, allow_methods=["*"], allow_headers=["*"],
)


@app.get("/health")
def health():
    return {"status": "ok"}


RECEIPT_FIELDS = ("receipt_status", "receipt_detail")


def _merge(row: models.Event, event: schemas.EventIn) -> None:
    """A tool_use_id arriving again: retried uploads and re-imports change
    nothing, and the hook's event and receipt's verdict for one call combine
    into one row in either order. A receipt only adds its verdict. A recorded
    event (hook or transcript) fills what the row lacks, and replaces what a
    receipt alone had put there: a row with a verdict and no cwd came from a
    receipt, since receipt's per-call records carry no working directory."""
    incoming = event.model_dump()
    if event.receipt_status is not None:
        fields, replace = RECEIPT_FIELDS, False
    else:
        fields = [f for f in incoming if f not in RECEIPT_FIELDS]
        replace = row.cwd is None and row.receipt_status is not None
    for field in fields:
        if incoming[field] is not None and (replace or getattr(row, field) is None):
            setattr(row, field, incoming[field])
    row.is_anomalous = is_out_of_scope(row.cwd, row.file_path, row.tool_name)


def _new_row(event: schemas.EventIn) -> models.Event:
    return models.Event(
        **event.model_dump(),
        is_anomalous=is_out_of_scope(event.cwd, event.file_path, event.tool_name),
    )


@app.post("/events", response_model=schemas.EventOut, status_code=201, dependencies=[Depends(verify_api_key)])
@limiter.limit("60/minute")
def create_event(request: Request, event: schemas.EventIn, db: Session = Depends(get_db)):
    row = db.scalar(select(models.Event).where(models.Event.tool_use_id == event.tool_use_id))
    if row is None:
        row = _new_row(event)
        db.add(row)
    else:
        _merge(row, event)
    db.commit()
    db.refresh(row)
    return row


MAX_BATCH = 100


@app.post("/events/batch", status_code=201, dependencies=[Depends(verify_api_key)])
@limiter.limit("60/minute")
def create_events(request: Request, events: list[schemas.EventIn], db: Session = Depends(get_db)):
    """Up to MAX_BATCH events in one request, still under the 5MB body cap
    and the same rate limit, so importing a session of hundreds of tool
    calls takes seconds rather than minutes at 60 requests a minute."""
    if len(events) > MAX_BATCH:
        raise HTTPException(status_code=413, detail=f"at most {MAX_BATCH} events per batch")
    # One query for the rows that already exist, one insert for the rest,
    # rather than a lookup and flush per event.
    ids = [e.tool_use_id for e in events]
    rows = {r.tool_use_id: r for r in db.scalars(
        select(models.Event).where(models.Event.tool_use_id.in_(ids)))}
    created = 0
    for event in events:
        row = rows.get(event.tool_use_id)  # a repeated id inside one batch is inserted once
        if row is None:
            rows[event.tool_use_id] = row = _new_row(event)
            db.add(row)
            created += 1
        else:
            _merge(row, event)
    db.commit()
    return {"created": created, "existing": len(events) - created}


@app.get("/sessions", response_model=list[schemas.SessionSummary], dependencies=[Depends(verify_api_key)])
def list_sessions(db: Session = Depends(get_db)):
    rows = db.execute(
        select(
            models.Event.session_id,
            func.count(models.Event.id).label("event_count"),
            func.min(models.Event.ts_start).label("started_at"),
            func.max(models.Event.ts_end).label("ended_at"),
        )
        .where(models.Event.session_id.is_not(None))
        .group_by(models.Event.session_id)
        .order_by(func.min(models.Event.ts_start).desc())
    ).all()
    return [
        schemas.SessionSummary(
            session_id=r.session_id, event_count=r.event_count,
            started_at=r.started_at, ended_at=r.ended_at,
        )
        for r in rows
    ]


@app.get(
    "/sessions/{session_id}/events",
    response_model=list[schemas.EventOut],
    dependencies=[Depends(verify_api_key)],
)
def session_events(session_id: str, db: Session = Depends(get_db)):
    rows = db.scalars(
        select(models.Event)
        .where(models.Event.session_id == session_id)
        .order_by(models.Event.ts_start)
    ).all()
    if not rows:
        raise HTTPException(status_code=404, detail="no events for this session_id")
    return rows
