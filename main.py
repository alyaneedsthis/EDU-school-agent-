from __future__ import annotations

import json
import os
import shutil
import uuid
from datetime import date, datetime
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database import Base, SessionLocal, engine, get_db, init_fts
from models import Approval, ChatLog, Document, DocumentChunk, ScheduledItem, Student
from services import ai
from services.documents import curriculum_context, extract_text, index_document, search_documents, chunk_text
from services.risk import parse_roster_text, upsert_students

load_dotenv()

TEACHER = {
    "name": "Ms. Sarah Ahmed",
    "subject": "Grade 11 Teacher",
    "school": "Future International School",
    "room": "Lab 3B",
}

GRADE_THRESHOLD = float(os.getenv("GRADE_AT_RISK_BELOW", "70"))
ATTENDANCE_THRESHOLD = float(os.getenv("ATTENDANCE_AT_RISK_BELOW", "85"))

UPLOAD_DIR = Path("uploads")
UPLOAD_DIR.mkdir(exist_ok=True)
STATIC_DIR = Path("static")
STATIC_DIR.mkdir(exist_ok=True)

ALLOWED_SUFFIXES = {".pdf", ".txt", ".md", ".markdown", ".csv"}

Base.metadata.create_all(bind=engine)
with engine.connect() as connection:
    init_fts(connection)

app = FastAPI(title="EduAgent", version="1.0.0")
app.mount("/assets", StaticFiles(directory=STATIC_DIR), name="assets")


GUARDRAIL = (
    "You are EduAgent, a helpful classroom copilot for Ms. Sarah Ahmed at Future International School. "
    "You never send emails, never change official grades, and never contact parents directly. "
    "Answer any user questions directly and accurately, regardless of the topic, while maintaining a helpful, professional teacher tone. "
    "Only draft parent emails when explicitly asked to contact a parent or handle a student concern."
)


def format_quiz_markdown(data: dict) -> str:
    lines = [f"### {data.get('title', 'Quiz')}", f"**Topic:** {data.get('topic', '')}\n"]
    for q in data.get("questions", []):
        lines.append(f"**Q{q.get('id')}: {q.get('prompt')}**")
        for choice in q.get("choices", []):
            lines.append(f"- {choice}")
        lines.append(f"*Answer:* {q.get('answer')}")
        if q.get('explanation'):
            lines.append(f"*Explanation:* {q.get('explanation')}")
        lines.append("")
    return "\n".join(lines)


def format_lesson_markdown(data: dict) -> str:
    lines = [f"### {data.get('title', 'Lesson Plan')}\n"]
    if data.get('objectives'):
        lines.append("**Objectives:**")
        for obj in data.get('objectives', []):
            lines.append(f"- {obj}")
        lines.append("")
    for key in ["warmup", "instruction", "practice", "assessment", "differentiation", "materials", "homework"]:
        val = data.get(key)
        if val:
            lines.append(f"**{key.capitalize()}:**")
            if isinstance(val, list):
                for item in val:
                    lines.append(f"- {item}")
            else:
                lines.append(str(val))
            lines.append("")
    return "\n".join(lines)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=8000)


class LessonRequest(BaseModel):
    topic: str = Field(min_length=1, max_length=400)
    duration_minutes: int = Field(default=45, ge=20, le=120)
    class_period: str = Field(default="Period 3")


class ScheduleRequest(BaseModel):
    item_date: date
    topic: str = Field(min_length=1, max_length=400)
    item_type: str = Field(default="quiz")


class ParentEmailRequest(BaseModel):
    student_id: int
    concern: str = Field(default="academic progress")


class ApprovalAction(BaseModel):
    note: str = ""


class SupportActionRequest(BaseModel):
    student_id: int
    action_type: str = Field(default="tutoring_plan")


def _student_payload(student: Student) -> dict:
    return {
        "id": student.id,
        "name": student.name,
        "student_id": student.student_id,
        "numeric_grade": student.numeric_grade,
        "letter_grade": student.letter_grade,
        "attendance_pct": student.attendance_pct,
        "flagged": student.flagged,
        "flag_reasons": student.flag_reasons,
        "updated_at": student.updated_at.isoformat() if student.updated_at else None,
    }


def _approval_payload(item: Approval) -> dict:
    return {
        "id": item.id,
        "item_type": item.item_type,
        "title": item.title,
        "content": item.content,
        "status": item.status,
        "related_id": item.related_id,
        "teacher_note": item.teacher_note,
        "created_at": item.created_at.isoformat() if item.created_at else None,
        "reviewed_at": item.reviewed_at.isoformat() if item.reviewed_at else None,
    }


def create_approval(db: Session, item_type: str, title: str, content: str, related_id: Optional[int] = None) -> Approval:
    row = Approval(item_type=item_type, title=title, content=content, status="draft", related_id=related_id)
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def save_upload(file: UploadFile) -> tuple[Path, str]:
    original = Path(file.filename or "upload").name
    suffix = Path(original).suffix.lower()
    if suffix not in ALLOWED_SUFFIXES:
        raise HTTPException(400, "Upload a PDF, TXT, CSV, or Markdown file.")
    stored = UPLOAD_DIR / f"{uuid.uuid4().hex}{suffix}"
    with stored.open("wb") as handle:
        shutil.copyfileobj(file.file, handle)
    return stored, original


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/teacher")
def teacher_profile():
    status = ai.provider_status()
    return {**TEACHER, "ai": status, "grade_threshold": GRADE_THRESHOLD, "attendance_threshold": ATTENDANCE_THRESHOLD}


@app.get("/api/briefing")
def morning_briefing(db: Session = Depends(get_db)):
    students = db.query(Student).order_by(Student.name.asc()).all()
    flagged = [s for s in students if s.flagged]
    pending = db.query(Approval).filter(Approval.status == "draft").order_by(Approval.created_at.desc()).all()
    today = date.today()
    scheduled = (
        db.query(ScheduledItem)
        .filter(ScheduledItem.item_date >= today)
        .order_by(ScheduledItem.item_date.asc())
        .limit(8)
        .all()
    )
    docs = db.query(Document).order_by(Document.uploaded_at.desc()).limit(5).all()

    snapshot = {
        "date": today.isoformat(),
        "teacher": TEACHER,
        "class_size": len(students),
        "at_risk_count": len(flagged),
        "pending_approvals": len(pending),
        "upcoming_items": [
            {"id": s.id, "date": s.item_date.isoformat(), "topic": s.topic, "type": s.item_type, "status": s.status}
            for s in scheduled
        ],
        "at_risk_students": [_student_payload(s) for s in flagged],
        "recent_documents": [
            {"id": d.id, "name": d.original_name, "category": d.category, "chars": d.char_count}
            for d in docs
        ],
        "ai": ai.provider_status(),
    }

    narrative = None
    if ai.provider_status()["configured"] and (students or pending or scheduled):
        try:
            narrative = ai.complete(
                GUARDRAIL,
                (
                    "Write a concise morning briefing (180-250 words) for Ms. Sarah Ahmed. "
                    "Use only this live classroom data. Suggest 2-3 actions she can take today. "
                    "Do not invent students. Do not claim emails were sent or grades were changed.\n\n"
                    f"{json.dumps(snapshot, default=str)}"
                ),
                temperature=0.3,
            )
        except ai.AIConfigError:
            narrative = None
        except Exception as exc:
            narrative = f"Live briefing summary unavailable: {exc}"

    snapshot["narrative"] = narrative or (
        "Live AI briefing is off until an API key is added. "
        "At-risk flags, documents, and approvals below are still from the real database."
    )
    return snapshot


@app.post("/api/documents/upload")
async def upload_document(
    file: UploadFile = File(...),
    category: str = Form("curriculum"),
    db: Session = Depends(get_db),
):
    stored, original = save_upload(file)
    try:
        text_body, page_count = extract_text(stored, original)
    except ValueError as exc:
        stored.unlink(missing_ok=True)
        raise HTTPException(400, str(exc)) from exc

    if not text_body.strip():
        raise HTTPException(400, "No extractable text was found in that file.")

    doc = Document(
        filename=stored.name,
        original_name=original,
        content_type=file.content_type or "application/octet-stream",
        extracted_text=text_body,
        page_count=page_count,
        char_count=len(text_body),
        category=category,
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)
    chunks = chunk_text(text_body)
    index_document(db, doc, chunks)

    auto_lesson_approval = None
    try:
        raw = ai.complete(
            GUARDRAIL,
            (
                f"Create a 45-minute Grade 11 lesson plan based on this newly uploaded document titled '{original}'.\n"
                "Return JSON with keys: title, objectives (array), warmup, instruction, "
                "practice, assessment, differentiation, materials, homework.\n\n"
                f"Document content snippet:\n{text_body[:3000]}"
            ),
            json_mode=True,
            temperature=0.35,
        )
        lesson_data = ai.parse_json(raw)
        lesson_content = format_lesson_markdown(lesson_data)
        
        auto_lesson_approval = create_approval(
            db,
            "lesson_plan",
            f"Auto-generated Lesson: {original}",
            lesson_content,
            related_id=doc.id
        )
    except Exception:
        pass

    return {
        "id": doc.id,
        "name": original,
        "pages": page_count,
        "characters": len(text_body),
        "chunks": len(chunks),
        "category": category,
        "preview": text_body[:500],
        "auto_lesson_approval_id": auto_lesson_approval.id if auto_lesson_approval else None,
    }


@app.get("/api/documents")
def list_documents(db: Session = Depends(get_db)):
    docs = db.query(Document).order_by(Document.uploaded_at.desc()).all()
    return [
        {
            "id": d.id,
            "name": d.original_name,
            "category": d.category,
            "pages": d.page_count,
            "characters": d.char_count,
            "uploaded_at": d.uploaded_at.isoformat() if d.uploaded_at else None,
        }
        for d in docs
    ]


@app.get("/api/documents/search")
def search(q: str, db: Session = Depends(get_db)):
    hits = search_documents(db, q, limit=10)
    return [
        {
            "document_id": h["document_id"],
            "filename": h["filename"],
            "excerpt": h["chunk_text"][:700],
            "rank": h.get("rank"),
        }
        for h in hits
    ]


@app.post("/api/roster/upload")
async def upload_roster(file: UploadFile = File(...), db: Session = Depends(get_db)):
    stored, original = save_upload(file)
    text_body, page_count = extract_text(stored, original)
    if not text_body.strip():
        raise HTTPException(400, "Could not extract roster text from that file.")

    doc = Document(
        filename=stored.name,
        original_name=original,
        content_type=file.content_type or "application/octet-stream",
        extracted_text=text_body,
        page_count=page_count,
        char_count=len(text_body),
        category="roster",
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)
    index_document(db, doc, chunk_text(text_body))

    records = parse_roster_text(text_body)
    if not records:
        raise HTTPException(
            400,
            "No student rows found. Use columns for name, grade, and attendance "
            "(CSV/table) or lines like: Aisha Khan  62  78%",
        )

    students = upsert_students(db, records, doc.id, GRADE_THRESHOLD, ATTENDANCE_THRESHOLD)
    flagged = [s for s in students if s.flagged]
    if flagged:
        lines = [
            f"- {s.name}: grade {s.numeric_grade:.1f} ({s.letter_grade}), attendance {s.attendance_pct:.1f}%. {s.flag_reasons}"
            for s in flagged
        ]
        create_approval(
            db,
            "support_action",
            f"At-risk flags after roster upload ({len(flagged)} students)",
            (
                "EduAgent flagged the students below from the uploaded roster. "
                "This is a draft support list only. No emails were sent and no grades were changed.\n\n"
                + "\n".join(lines)
            ),
            related_id=doc.id,
        )

    return {
        "document_id": doc.id,
        "parsed": len(students),
        "flagged": len(flagged),
        "students": [_student_payload(s) for s in students],
        "thresholds": {"grade_below": GRADE_THRESHOLD, "attendance_below": ATTENDANCE_THRESHOLD},
    }


@app.get("/api/students")
def list_students(db: Session = Depends(get_db)):
    students = db.query(Student).order_by(Student.flagged.desc(), Student.numeric_grade.asc()).all()
    return [_student_payload(s) for s in students]


@app.post("/api/chat")
def chat(payload: ChatRequest, db: Session = Depends(get_db)):
    message_lower = payload.message.lower()
    context = ""
    sources = []

    if message_lower not in {"hi", "hello", "hey", "help", "sup", "good morning"}:
        hits = search_documents(db, payload.message, limit=5)
        if not hits:
            # Fallback: grab the latest uploaded curriculum document directly if keyword search is too narrow
            latest_doc = db.query(Document).filter(Document.category == "curriculum").order_by(Document.uploaded_at.desc()).first()
            if latest_doc and latest_doc.extracted_text:
                context = f"[{latest_doc.original_name}]\n{latest_doc.extracted_text[:4000]}"
                sources = [{"filename": latest_doc.original_name, "document_id": latest_doc.id}]
        else:
            context = "\n\n".join(f"[{h['filename']}]\n{h['chunk_text']}" for h in hits)
            sources = [{"filename": h["filename"], "document_id": h["document_id"]} for h in hits]

    flagged = db.query(Student).filter(Student.flagged.is_(True)).all()
    roster_note = "\n".join(
        f"- {s.name}: {s.numeric_grade:.1f} / {s.letter_grade}, attendance {s.attendance_pct:.1f}% ({s.flag_reasons})"
        for s in flagged
    )
    db.add(ChatLog(role="user", content=payload.message))
    db.commit()

    try:
        answer = ai.complete(
            GUARDRAIL,
            (
                f"Teacher question: {payload.message}\n\n"
                f"Currently flagged students:\n{roster_note or '(none)'}\n\n"
                f"Relevant Document Context:\n{context or '(No specific document matched)'}\n\n"
                "Answer the teacher's question directly and accurately, regardless of the subject matter or topic."
            ),
            temperature=0.4,
        )
    except ai.AIConfigError as exc:
        raise HTTPException(503, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(502, f"Live AI request failed: {exc}") from exc

    db.add(ChatLog(role="assistant", content=answer))
    db.commit()
    return {"reply": answer, "sources": sources}


@app.post("/api/lessons/generate")
def generate_lesson(payload: LessonRequest, db: Session = Depends(get_db)):
    context = curriculum_context(db, payload.topic)
    try:
        raw = ai.complete(
            GUARDRAIL,
            (
                f"Create a {payload.duration_minutes}-minute Grade 11 lesson plan "
                f"for {payload.class_period} on: {payload.topic}.\n"
                "Return JSON with keys: title, objectives (array), warmup, instruction, "
                "practice, assessment, differentiation, materials, homework.\n"
                f"Curriculum context:\n{context or '(no indexed documents yet; use accurate Grade 11 level.)'}"
            ),
            json_mode=True,
            temperature=0.35,
        )
        data = ai.parse_json(raw)
        content = format_lesson_markdown(data)
    except ai.AIConfigError as exc:
        raise HTTPException(503, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(502, f"Live lesson generation failed: {exc}") from exc

    approval = create_approval(
        db,
        "lesson_plan",
        f"Lesson plan: {payload.topic}",
        content,
    )
    return {"approval": _approval_payload(approval), "lesson": data}


@app.post("/api/schedule")
def schedule_quiz(payload: ScheduleRequest, db: Session = Depends(get_db)):
    context = curriculum_context(db, payload.topic)
    item_type = payload.item_type if payload.item_type in {"quiz", "lesson"} else "quiz"
    try:
        if item_type == "quiz":
            raw = ai.complete(
                GUARDRAIL,
                (
                    "Generate a customized 5-question multiple-choice quiz for Grade 11.\n"
                    f"Topic: {payload.topic}\nDate: {payload.item_date.isoformat()}\n"
                    "Return JSON: {\"title\": str, \"topic\": str, \"questions\": ["
                    "{\"id\":1,\"prompt\":\"\",\"choices\":[\"A\",\"B\",\"C\",\"D\"],\"answer\":\"A\",\"explanation\":\"\"}]}\n"
                    "Exactly 5 questions. Ground items in this curriculum when possible:\n"
                    f"{context or '(no indexed documents; still write accurate Grade 11 items.)'}"
                ),
                json_mode=True,
                temperature=0.4,
            )
            data = ai.parse_json(raw)
            questions = data.get("questions") or []
            if len(questions) != 5:
                raise HTTPException(502, "The model did not return exactly 5 quiz questions. Try again.")
            content = format_quiz_markdown(data)
            title = data.get("title") or f"Quiz: {payload.topic}"
        else:
            raw = ai.complete(
                GUARDRAIL,
                (
                    f"Write a compact lesson outline for {payload.topic} on {payload.item_date.isoformat()}. "
                    "Return JSON with title, objectives, sequence, exit_ticket."
                    f"\nCurriculum:\n{context}"
                ),
                json_mode=True,
            )
            data = ai.parse_json(raw)
            content = format_lesson_markdown(data)
            title = data.get("title") or f"Lesson: {payload.topic}"
    except HTTPException:
        raise
    except ai.AIConfigError as exc:
        raise HTTPException(503, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(502, f"Live generation failed: {exc}") from exc

    item = ScheduledItem(
        item_date=payload.item_date,
        topic=payload.topic,
        item_type=item_type,
        generated_content=content,
        status="draft",
    )
    db.add(item)
    db.commit()
    db.refresh(item)

    approval = create_approval(db, item_type, title, content, related_id=item.id)
    item.approval_id = approval.id
    db.commit()
    return {
        "scheduled": {
            "id": item.id,
            "date": item.item_date.isoformat(),
            "topic": item.topic,
            "type": item.item_type,
            "status": item.status,
        },
        "approval": _approval_payload(approval),
        "payload": data,
    }


@app.get("/api/schedule")
def list_schedule(db: Session = Depends(get_db)):
    items = db.query(ScheduledItem).order_by(ScheduledItem.item_date.asc()).all()
    return [
        {
            "id": s.id,
            "date": s.item_date.isoformat(),
            "topic": s.topic,
            "type": s.item_type,
            "status": s.status,
            "approval_id": s.approval_id,
            "created_at": s.created_at.isoformat() if s.created_at else None,
            "content": s.generated_content,
        }
        for s in items
    ]


@app.post("/api/parent-email/draft")
def draft_parent_email(payload: ParentEmailRequest, db: Session = Depends(get_db)):
    student = db.get(Student, payload.student_id)
    if not student:
        raise HTTPException(404, "Student not found. Upload a roster first.")
    try:
        body = ai.complete(
            GUARDRAIL,
            (
                "Draft a professional parent email that Ms. Sarah Ahmed can review and send herself. "
                "Do not send anything. Do not mention automated grading changes.\n"
                f"Student: {student.name}\nGrade: {student.numeric_grade} ({student.letter_grade})\n"
                f"Attendance: {student.attendance_pct}%\nFlags: {student.flag_reasons or 'none'}\n"
                f"Concern: {payload.concern}\n"
                "Include subject line, greeting, 2-3 specific next steps, and a request for a brief conference."
            ),
            temperature=0.3,
        )
    except ai.AIConfigError as ext:
        raise HTTPException(503, str(ext)) from ext
    except Exception as exc:
        raise HTTPException(502, f"Live draft failed: {exc}") from exc

    approval = create_approval(
        db,
        "parent_email",
        f"Parent email draft: {student.name}",
        body,
        related_id=student.id,
    )
    return {"approval": _approval_payload(approval), "sent": False}


@app.post("/api/support-actions")
def support_action(payload: SupportActionRequest, db: Session = Depends(get_db)):
    student = db.get(Student, payload.student_id)
    if not student:
        raise HTTPException(404, "Student not found.")
    try:
        body = ai.complete(
            GUARDRAIL,
            (
                "Create a classroom support plan draft (not executed) for this student.\n"
                f"Student: {student.name}, grade {student.numeric_grade}, attendance {student.attendance_pct}%, "
                f"reasons: {student.flag_reasons}. Action type: {payload.action_type}. "
                "Include check-in schedule, practice focus, and what NOT to change in the official gradebook."
            ),
        )
    except ai.AIConfigError as exc:
        raise HTTPException(503, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(502, f"Live draft failed: {exc}") from exc

    approval = create_approval(
        db,
        "support_action",
        f"Support plan: {student.name}",
        body,
        related_id=student.id,
    )
    return {"approval": _approval_payload(approval), "executed": False}


@app.get("/api/approvals")
def list_approvals(status: Optional[str] = None, db: Session = Depends(get_db)):
    query = db.query(Approval).order_by(Approval.created_at.desc())
    if status:
        query = query.filter(Approval.status == status)
    return [_approval_payload(row) for row in query.all()]


@app.post("/api/approvals/{approval_id}/approve")
def approve_item(approval_id: int, payload: ApprovalAction, db: Session = Depends(get_db)):
    item = db.get(Approval, approval_id)
    if not item:
        raise HTTPException(404, "Approval item not found.")
    item.status = "approved"
    item.teacher_note = payload.note
    item.reviewed_at = datetime.utcnow()
    if item.related_id and item.item_type in {"quiz", "lesson"}:
        scheduled = db.get(ScheduledItem, item.related_id)
        if scheduled:
            scheduled.status = "approved"
    db.commit()
    db.refresh(item)
    return {
        "approval": _approval_payload(item),
        "notice": (
            "Approved for classroom use. EduAgent did not send any email and did not "
            "edit official school grades."
        ),
    }


@app.post("/api/approvals/{approval_id}/reject")
def reject_item(approval_id: int, payload: ApprovalAction, db: Session = Depends(get_db)):
    item = db.get(Approval, approval_id)
    if not item:
        raise HTTPException(404, "Approval item not found.")
    item.status = "rejected"
    item.teacher_note = payload.note
    item.reviewed_at = datetime.utcnow()
    if item.related_id and item.item_type in {"quiz", "lesson"}:
        scheduled = db.get(ScheduledItem, item.related_id)
        if scheduled:
            scheduled.status = "rejected"
    db.commit()
    db.refresh(item)
    return {"approval": _approval_payload(item)}


@app.get("/api/health")
def health():
    return {"ok": True, "ai": ai.provider_status()}


def seed_sample_if_empty() -> None:
    db = SessionLocal()
    try:
        if db.query(Document).count() > 0:
            return
        sample = Path("sample_data/grade11_physics_curriculum.md")
        if not sample.exists():
            return
        text_body = sample.read_text(encoding="utf-8")
        doc = Document(
            filename=sample.name,
            original_name=sample.name,
            content_type="text/markdown",
            extracted_text=text_body,
            page_count=1,
            char_count=len(text_body),
            category="curriculum",
        )
        db.add(doc)
        db.commit()
        db.refresh(doc)
        index_document(db, doc, chunk_text(text_body))
    finally:
        db.close()


@app.delete("/api/documents")
def clear_all_documents(db: Session = Depends(get_db)):
    try:
        db.query(Student).update({Student.source_document_id: None})
        db.query(Approval).delete()
        db.query(DocumentChunk).delete()
        db.query(Document).delete()
        db.commit()
        return {"status": "success", "message": "All documents cleared"}
    except Exception as e:
        db.rollback()
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))


seed_sample_if_empty()