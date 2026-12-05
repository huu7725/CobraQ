"""Authenticated, persistent quiz sessions with server-owned assignment metadata."""
from datetime import datetime, timezone
from pathlib import Path
import json
import random
import re
import time
from typing import Optional
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from ..core.config import data_path
from ..core.security import get_current_user
from ..core.storage import question_path
from ..db.group_store import group_store
from ..db.group_scores import group_scores
from ..services.document_store import LOCK, atomic_json

router = APIRouter(prefix="/quiz", tags=["quiz"])
SESSION_TTL_SECONDS = 24 * 60 * 60
SUBMISSION_GRACE_SECONDS = 30


def user_dir(uid):
    folder = data_path("users") / re.sub(r"[^\w]", "_", uid)
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def load_json(path, default):
    return json.loads(Path(path).read_text(encoding="utf-8")) if Path(path).exists() else default


def files_index_path(uid): return user_dir(uid) / "files_index.json"
def history_path(uid): return user_dir(uid) / "history.json"


def session_path(session_id):
    if not re.fullmatch(r"quiz-[a-f0-9]{32}", session_id):
        raise HTTPException(404, "Không tìm thấy phiên làm bài")
    return data_path("quiz_sessions", session_id + ".json")


def own_session(session_id, user):
    row = load_json(session_path(session_id), None)
    if row is None or row["owner"] != user["sub"]:
        raise HTTPException(404, "Không tìm thấy phiên làm bài")
    return row


def group_assignment(code, file_id, user):
    group = group_store.get_group(code)
    if not group:
        raise HTTPException(404, "Không tìm thấy nhóm")
    member = any(m["email"] == user["sub"] for m in group.get("members", []))
    if not member and group["teacher_email"] != user["sub"] and user.get("role") != "admin":
        raise HTTPException(403, "Bạn chưa tham gia nhóm này")
    assignment = next((f for f in group.get("files", []) if f["file_id"] == file_id), None)
    if assignment is None:
        raise HTTPException(404, "Đề chưa được giao cho nhóm này")
    return group, assignment


def public_session(row):
    return {"session_id": row["id"], "total": len(row["questions"]), "file_id": row["file_id"],
            "group_code": row["group_code"], "num_questions": len(row["questions"]),
            "time_limit": row["time_limit"], "started_at": row["started_at"],
            "expires_at": row["expires_at"], "remaining_seconds": max(0, int(row["deadline"] - time.time())),
            "status": row["status"], "result": row.get("result"),
            "questions": [{k: v for k, v in q.items() if not k.startswith("_")} for q in row["questions"]]}


@router.get("/start")
def start_quiz(num: int = Query(10, ge=1, le=200), file_id: str = "", group_code: str = "",
               current_user: dict = Depends(get_current_user)):
    uid = current_user["sub"]
    assignment = None
    owner = uid
    if group_code:
        if not file_id:
            raise HTTPException(422, "Cần chọn đề được giao")
        group, assignment = group_assignment(group_code, file_id, current_user)
        owner = group["teacher_email"]
        group_code = group["code"]
    if file_id:
        questions = load_json(question_path(user_dir(owner), file_id), [])
    else:
        questions = [q for fid in load_json(files_index_path(uid), {})
                     for q in load_json(question_path(user_dir(uid), fid), [])]
    valid = [q for q in questions if len(q.get("choices", [])) >= 2
             and q.get("answer") in {c.get("label") for c in q.get("choices", [])}
             and not set(q.get("extraction_issues", [])) & {
                 "missing_choices", "duplicate_or_empty_choices", "repeated_choice_label", "conflicting_answers"}]
    if not valid:
        raise HTTPException(422, "Chưa có câu đủ phương án và đáp án để chấm. Mở Xem và sửa để kiểm tra câu hỏi trước.")
    count = min(max(1, int(assignment.get("num_questions", num) if assignment else num)), 200, len(valid))
    # Group assignments with time_limit=0 are untimed; individual practice uses 90 seconds/question.
    limit = max(0, int(assignment.get("time_limit", 0))) if assignment else count * 90 / 60
    now = time.time()
    duration = limit * 60 if limit else SESSION_TTL_SECONDS
    quiz = []
    rng = random.SystemRandom()
    for i, question in enumerate(rng.sample(valid, count)):
        choices = [dict(c) for c in question["choices"]]
        rng.shuffle(choices)
        quiz.append({"id": i, "question": question["question"], "choices": choices, "_correct": question["answer"]})
    row = {"id": "quiz-" + uuid4().hex, "owner": uid, "display_name": current_user.get("name", uid),
           "file_id": file_id, "group_code": group_code, "questions": quiz, "time_limit": limit,
           "started_at": now, "deadline": now + duration,
           "expires_at": now + duration + SUBMISSION_GRACE_SECONDS, "status": "in_progress"}
    with LOCK:
        atomic_json(session_path(row["id"]), row)
    return public_session(row)


@router.get("/sessions/{session_id}")
def get_session(session_id: str, current_user: dict = Depends(get_current_user)):
    row = own_session(session_id, current_user)
    if row["status"] == "in_progress" and time.time() > row["expires_at"]:
        raise HTTPException(410, "Phiên làm bài đã hết hạn")
    return public_session(row)


class SubmitBody(BaseModel):
    session_id: str
    answers: dict[str, str]
    time_taken: int = Field(default=0, ge=0)  # Compatibility only: elapsed time is measured by server.
    file_id: str = ""
    group_code: Optional[str] = None


@router.post("/submit")
def submit_quiz(body: SubmitBody, current_user: dict = Depends(get_current_user)):
    with LOCK:
        row = own_session(body.session_id, current_user)
        if body.file_id and body.file_id != row["file_id"]:
            raise HTTPException(409, "Đề không khớp phiên làm bài")
        if body.group_code and body.group_code != row["group_code"]:
            raise HTTPException(409, "Nhóm không khớp phiên làm bài")
        if row["status"] == "submitted":
            if body.answers != row["submitted_answers"]:
                raise HTTPException(409, "Phiên đã nộp, không thể thay đáp án")
            return row["result"]
        now = time.time()
        if now > row["expires_at"]:
            raise HTTPException(410, "Phiên làm bài đã hết hạn")
        if row["group_code"]:
            group_assignment(row["group_code"], row["file_id"], current_user)
        allowed = {str(q["id"]): {c["label"] for c in q["choices"]} for q in row["questions"]}
        if any(key not in allowed or (answer and answer not in allowed[key]) for key, answer in body.answers.items()):
            raise HTTPException(422, "Đáp án không thuộc phiên làm bài")
        details = [{"id": q["id"], "question": q["question"], "choices": q["choices"],
                    "user": body.answers.get(str(q["id"]), ""), "correct": q["_correct"],
                    "ok": body.answers.get(str(q["id"]), "") == q["_correct"]} for q in row["questions"]]
        score = sum(d["ok"] for d in details)
        result = {"score": score, "total": len(details), "percent": round(score / len(details) * 100), "details": details}
        elapsed = max(0, int(min(now, row["deadline"]) - row["started_at"]))
        history = load_json(history_path(row["owner"]), [])
        if not any(h.get("session_id") == row["id"] for h in history):
            history.append({"id": len(history) + 1, "session_id": row["id"],
                            "date": datetime.fromtimestamp(now, timezone.utc).isoformat(),
                            "score": score, "total": len(details), "percent": result["percent"],
                            "time_taken": elapsed, "file_id": row["file_id"] or "all", "group_code": row["group_code"],
                            "wrong_questions": [d["question"][:60] for d in details if not d["ok"]][:5]})
            atomic_json(history_path(row["owner"]), history)
        if row["group_code"]:
            group_scores.save_score(row["group_code"], row["file_id"], row["owner"], row["display_name"],
                                    {**result, "session_id": row["id"], "time_taken": elapsed,
                                     "answers": body.answers, "total_questions": len(details)})
        row.update(status="submitted", submitted_at=now, submitted_answers=body.answers, result=result)
        atomic_json(session_path(row["id"]), row)
        return result
