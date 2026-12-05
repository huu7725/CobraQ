from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from backend.app.api import quiz
from backend.app.core.security import get_current_user
from backend.app.services.document_store import atomic_json


class QuizSessionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        patches = [patch.object(quiz, "data_path", lambda *parts: self.root.joinpath(*parts)),
                   patch.object(type(quiz.group_store), "_path", self.root / "groups.json"),
                   patch.object(type(quiz.group_scores), "_path", self.root / "scores.json")]
        for p in patches: p.start(); self.addCleanup(p.stop)
        self.user = {"sub": "student@example.com", "name": "Student", "role": "student"}
        self.app = FastAPI(); self.app.include_router(quiz.router, prefix="/api")
        self.app.dependency_overrides[get_current_user] = lambda: self.user
        self.client = TestClient(self.app)
        self.addCleanup(self.client.close)
        self.write_bank(self.user["sub"])

    def write_bank(self, user):
        atomic_json(quiz.question_path(quiz.user_dir(user), "sample"), [
            {"question": "A question with exactly one keyed answer?", "answer": "A",
             "choices": [{"label": "A", "text": "Correct"}, {"label": "B", "text": "Wrong"}]}])

    def start(self):
        response = self.client.get("/api/quiz/start?file_id=sample&num=1")
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("_correct", response.text)
        return response.json()["session_id"]

    def body(self, sid): return {"session_id": sid, "answers": {"0": "A"}}

    def test_header_without_jwt_cannot_start_or_submit(self):
        self.app.dependency_overrides.clear()
        self.assertEqual(self.client.get("/api/quiz/start?file_id=sample", headers={"X-User-Id":"student@example.com"}).status_code, 401)
        self.assertEqual(self.client.post("/api/quiz/submit", json=self.body("fake")).status_code, 401)

    def test_other_user_cannot_read_or_submit(self):
        sid = self.start(); self.user = {"sub": "other", "role": "student"}
        self.assertEqual(self.client.get(f"/api/quiz/sessions/{sid}").status_code, 404)
        self.assertEqual(self.client.post("/api/quiz/submit", json=self.body(sid)).status_code, 404)

    def test_persistent_session_and_idempotent_submission(self):
        sid = self.start()
        self.assertTrue(quiz.session_path(sid).is_file())
        self.assertEqual(self.client.get(f"/api/quiz/sessions/{sid}").status_code, 200)
        first = self.client.post("/api/quiz/submit", json=self.body(sid))
        second = self.client.post("/api/quiz/submit", json=self.body(sid))
        self.assertEqual(first.json(), second.json())
        self.assertEqual(first.json()["score"], 1)
        self.assertEqual(len(quiz.load_json(quiz.history_path(self.user["sub"]), [])), 1)
        changed = self.body(sid); changed["answers"] = {"0":"B"}
        self.assertEqual(self.client.post("/api/quiz/submit", json=changed).status_code, 409)

    def test_concurrent_submit_writes_one_history_entry(self):
        sid = self.start(); body = quiz.SubmitBody(**self.body(sid))
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: quiz.submit_quiz(body, self.user), range(2)))
        self.assertEqual(results[0], results[1])
        self.assertEqual(len(quiz.load_json(quiz.history_path(self.user["sub"]), [])), 1)

    def test_server_rejects_expiry_metadata_spoof_and_foreign_answers(self):
        sid = self.start()
        for extra in ({"file_id":"another"}, {"group_code":"OTHER"}, {"answers":{"99":"A"}}):
            response = self.client.post("/api/quiz/submit", json={**self.body(sid), **extra})
            self.assertIn(response.status_code, (409, 422))
        row = quiz.load_json(quiz.session_path(sid), None); row["expires_at"] = 0
        atomic_json(quiz.session_path(sid), row)
        self.assertEqual(self.client.post("/api/quiz/submit", json=self.body(sid)).status_code, 410)

    def test_group_requires_membership_and_assignment_and_uses_stored_metadata(self):
        group = {"code":"CLASS", "teacher_email":"teacher@example.com", "members":[],
                 "files":[{"file_id":"sample", "num_questions":1, "time_limit":0}]}
        atomic_json(self.root / "groups.json", [group]); self.write_bank(group["teacher_email"])
        self.assertEqual(self.client.get("/api/quiz/start?file_id=sample&group_code=CLASS").status_code, 403)
        group["members"] = [{"email":self.user["sub"]}]; atomic_json(self.root / "groups.json", [group])
        self.assertEqual(self.client.get("/api/quiz/start?file_id=unknown&group_code=CLASS").status_code, 404)
        session = self.client.get("/api/quiz/start?file_id=sample&group_code=CLASS").json()
        self.assertEqual(session["time_limit"], 0)
        self.assertEqual(self.client.post("/api/quiz/submit", json=self.body(session["session_id"])).status_code, 200)
        self.assertEqual(quiz.group_scores.get_student_scores("CLASS", "sample", self.user["sub"])["score"], 1)


if __name__ == "__main__": unittest.main()
