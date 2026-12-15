from __future__ import annotations

import csv
import io
import re
from models import Student

LETTER_TO_NUMERIC = {
    "A+": 97,
    "A": 93,
    "A-": 90,
    "B+": 87,
    "B": 83,
    "B-": 80,
    "C+": 77,
    "C": 73,
    "C-": 70,
    "D+": 67,
    "D": 63,
    "D-": 60,
    "F": 50,
}

NAME_STOP = {
    "name",
    "student",
    "student name",
    "id",
    "student id",
    "grade",
    "score",
    "marks",
    "attendance",
    "present",
    "class",
    "physics",
}


def letter_from_numeric(score: float) -> str:
    if score >= 90:
        return "A"
    if score >= 80:
        return "B"
    if score >= 70:
        return "C"
    if score >= 60:
        return "D"
    return "F"


def _to_float(value: str | None) -> float | None:
    if value is None:
        return None
    text = str(value).strip().replace("%", "").replace(",", "")
    if not text or text.lower() in {"n/a", "na", "-", "none"}:
        return None
    try:
        return float(text)
    except ValueError:
        match = re.search(r"-?\d+(?:\.\d+)?", text)
        if match:
            return float(match.group(0))
        letter = text.upper()
        if letter in LETTER_TO_NUMERIC:
            return float(LETTER_TO_NUMERIC[letter])
        return None


def _looks_like_name(value: str) -> bool:
    value = re.sub(r"\s+", " ", value or "").strip()
    if len(value) < 3 or value.lower() in NAME_STOP:
        return False
    if re.fullmatch(r"[\d.%]+", value):
        return False
    letters = re.sub(r"[^A-Za-z]", "", value)
    return len(letters) >= 3


def parse_roster_text(raw: str) -> list[dict]:
    students: list[dict] = []
    if not raw.strip():
        return students

    students.extend(_parse_csv_block(raw))
    if students:
        return _dedupe(students)

    students.extend(_parse_pipe_or_tab(raw))
    if students:
        return _dedupe(students)

    students.extend(_parse_loose_lines(raw))
    return _dedupe(students)


def _parse_csv_block(raw: str) -> list[dict]:
    sample = raw.strip().splitlines()[:5]
    if not sample:
        return []
    try:
        dialect = csv.Sniffer().sniff("\n".join(sample), delimiters=",;\t|")
    except csv.Error:
        return []

    reader = csv.DictReader(io.StringIO(raw), dialect=dialect)
    if not reader.fieldnames:
        return []
    fields = { (f or "").strip().lower(): f for f in reader.fieldnames }
    name_key = _first_key(fields, ["name", "student name", "student", "full name"])
    grade_key = _first_key(fields, ["grade", "score", "marks", "average", "percent", "percentage", "mark"])
    att_key = _first_key(fields, ["attendance", "attendance %", "attendance_pct", "present", "attendance percent"])
    id_key = _first_key(fields, ["id", "student id", "sid", "student_id"])
    if not name_key:
        return []

    out = []
    for row in reader:
        name = str(row.get(name_key) or "").strip()
        if not _looks_like_name(name):
            continue
        grade = _to_float(row.get(grade_key) if grade_key else None)
        attendance = _to_float(row.get(att_key) if att_key else None)
        letter = ""
        raw_grade = str(row.get(grade_key) or "").strip().upper() if grade_key else ""
        if raw_grade in LETTER_TO_NUMERIC and grade is None:
            grade = float(LETTER_TO_NUMERIC[raw_grade])
            letter = raw_grade
        out.append(
            {
                "name": name,
                "student_id": str(row.get(id_key) or "").strip() if id_key else "",
                "numeric_grade": grade if grade is not None else 0.0,
                "letter_grade": letter or (letter_from_numeric(grade) if grade is not None else ""),
                "attendance_pct": attendance if attendance is not None else 100.0,
            }
        )
    return out


def _first_key(fields: dict[str, str], candidates: list[str]) -> str | None:
    for c in candidates:
        if c in fields:
            return fields[c]
    for lower, original in fields.items():
        for c in candidates:
            if c in lower:
                return original
    return None


def _parse_pipe_or_tab(raw: str) -> list[dict]:
    out = []
    for line in raw.splitlines():
        if "|" in line:
            parts = [p.strip() for p in line.split("|")]
        elif "\t" in line:
            parts = [p.strip() for p in line.split("\t")]
        else:
            continue
        parts = [p for p in parts if p]
        if len(parts) < 2:
            continue
        record = _record_from_parts(parts)
        if record:
            out.append(record)
    return out


def _parse_loose_lines(raw: str) -> list[dict]:
    out = []
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        lowered = line.lower()
        if "attendance" in lowered and ("name" in lowered or "student" in lowered):
            continue
            
        # Split by any whitespace to isolate tokens cleanly
        parts = re.split(r"\s+", line)
        if len(parts) < 3:
            continue
            
        name = parts[0]
        grade = _to_float(parts[1])
        attendance = _to_float(parts[2])
        
        if grade is None or attendance is None:
            continue
            
        out.append(
            {
                "name": name,
                "student_id": "",
                "numeric_grade": float(grade),
                "letter_grade": letter_from_numeric(float(grade)),
                "attendance_pct": float(attendance),
            }
        )
    return _dedupe(out)


def _record_from_parts(parts: list[str]) -> dict | None:
    if not parts or not _looks_like_name(parts[0]):
        return None
    name = parts[0]
    if name.lower() in NAME_STOP or any(h in name.lower() for h in ("grade", "attendance", "student name")):
        return None

    numbers = []
    for part in parts[1:]:
        val = _to_float(part)
        if val is not None:
            numbers.append(val)

    if not numbers:
        return None
    grade = numbers[0]
    attendance = numbers[1] if len(numbers) > 1 else 100.0
    return {
        "name": name,
        "student_id": "",
        "numeric_grade": float(grade),
        "letter_grade": letter_from_numeric(float(grade)),
        "attendance_pct": float(attendance),
    }


def _dedupe(records: list[dict]) -> list[dict]:
    seen = {}
    for rec in records:
        key = rec["name"].lower()
        seen[key] = rec
    return list(seen.values())


def apply_risk_rules(
    record: dict,
    grade_threshold: float,
    attendance_threshold: float,
) -> tuple[bool, str]:
    reasons = []
    grade = float(record.get("numeric_grade") or 0)
    attendance = float(record.get("attendance_pct") or 100)
    if grade < grade_threshold:
        reasons.append(f"Grade {grade:.1f} is below {grade_threshold:g}%")
    if attendance < attendance_threshold:
        reasons.append(f"Attendance {attendance:.1f}% is below {attendance_threshold:g}%")
    return (len(reasons) > 0, "; ".join(reasons))


def upsert_students(
    db,
    records: list[dict],
    source_document_id: int | None,
    grade_threshold: float,
    attendance_threshold: float,
) -> list[Student]:
    saved: list[Student] = []
    for rec in records:
        flagged, reasons = apply_risk_rules(rec, grade_threshold, attendance_threshold)
        existing = db.query(Student).filter(Student.name == rec["name"]).one_or_none()
        if existing is None:
            existing = Student(name=rec["name"])
            db.add(existing)
        existing.student_id = rec.get("student_id") or existing.student_id
        existing.numeric_grade = rec["numeric_grade"]
        existing.letter_grade = rec["letter_grade"]
        existing.attendance_pct = rec["attendance_pct"]
        existing.flagged = flagged
        existing.flag_reasons = reasons
        existing.source_document_id = source_document_id
        saved.append(existing)
    db.commit()
    for student in saved:
        db.refresh(student)
    return saved