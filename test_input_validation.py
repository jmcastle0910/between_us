"""최근 수정한 CSRF·알림 번호 처리를 임시 DB에서 재현한다."""
import tempfile
import unittest
from contextlib import closing

from app import app
from groups import connect
from input_validation import csrf_matches, notification_cursor
from werkzeug.exceptions import BadRequest


class InputValidationTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="between-us-validation-")
        self.original_path = app.instance_path
        self.original_testing = app.config["TESTING"]
        app.instance_path = self.directory.name
        app.config["TESTING"] = True
        self.client = app.test_client()
        with self.client.session_transaction() as session:
            session.update(student_id="1111", name="김철수", csrf_token="valid-token")

    def tearDown(self):
        app.instance_path = self.original_path
        app.config["TESTING"] = self.original_testing
        self.directory.cleanup()

    def test_csrf_helper_accepts_only_matching_ascii_strings(self):
        self.assertTrue(csrf_matches("valid-token", "valid-token"))
        for supplied in ("wrong", "한글토큰", None, 123, b"valid-token"):
            with self.subTest(supplied=supplied):
                self.assertFalse(csrf_matches(supplied, "valid-token"))

    def test_non_ascii_login_token_shows_error_and_valid_login_succeeds(self):
        client = app.test_client()
        client.get("/login")
        response = client.post("/login", data={
            "student_id": "1111", "password": "test", "csrf_token": "한글토큰",
        })
        self.assertEqual(response.status_code, 200)
        self.assertIn("화면을 새로고침".encode(), response.data)
        with client.session_transaction() as session:
            token = session["csrf_token"]
        self.assertEqual(client.post("/login", data={
            "student_id": "1111", "password": "test", "csrf_token": token,
        }).status_code, 302)

    def test_non_ascii_form_tokens_are_rejected_without_exceptions(self):
        # HTTP 헤더의 비ASCII 문자는 실제 네트워크에서 제약이 있으므로 폼을 사용한다.
        for path, data in (
            ("/logout", {}),
            ("/api/notifications/delete-all", {"through": "0"}),
            ("/groups/1/notifications/read", {"through": "0"}),
        ):
            with self.subTest(path=path):
                self.assertEqual(self.client.post(path, data={
                    **data, "csrf_token": "한글토큰",
                }).status_code, 400)

    def test_cursor_helper_bounds_missing_values_and_invalid_inputs(self):
        self.assertIsNone(notification_cursor(None))
        for raw, expected in (("0", 0), ("9223372036854775807", 9223372036854775807)):
            self.assertEqual(notification_cursor(raw, required=True), expected)
        for raw in (None, "", "-1", "abc", "1.5", "9223372036854775808"):
            with self.subTest(raw=raw), self.assertRaises(BadRequest):
                notification_cursor(raw, required=True)

    def test_invalid_cursor_routes_return_400(self):
        for raw in ("", "-1", "abc", "1.5", "9223372036854775808"):
            with self.subTest(raw=raw):
                self.assertEqual(self.client.get("/api/notifications", query_string={"since": raw}).status_code, 400)
                for path in ("/api/notifications/delete-all", "/groups/1/notifications/read"):
                    self.assertEqual(self.client.post(path, data={
                        "csrf_token": "valid-token", "through": raw,
                    }).status_code, 400)

    def test_cursor_boundary_routes_and_valid_settings_succeed(self):
        self.assertEqual(self.client.get("/api/notifications").status_code, 200)
        for raw in ("0", "9223372036854775807"):
            with self.subTest(raw=raw):
                self.assertEqual(self.client.get("/api/notifications", query_string={"since": raw}).status_code, 200)
                for path in ("/api/notifications/delete-all", "/groups/1/notifications/read"):
                    self.assertEqual(self.client.post(path, data={
                        "csrf_token": "valid-token", "through": raw,
                    }).status_code, 200)
        headers = {"X-CSRF-Token": "valid-token"}
        self.assertEqual(self.client.post("/api/preferences", json={"categories": ["study"]}, headers=headers).status_code, 200)
        self.assertEqual(self.client.post("/api/timetable", json={"entries": []}, headers=headers).status_code, 200)

    def test_invalid_since_rolls_back_individual_and_bulk_deletion(self):
        with app.app_context(), closing(connect()) as db, db:
            db.execute(
                "INSERT INTO gatherings(id,title,category,description,location,meeting,max_members,owner_id,ends_at) VALUES (?,?,?,?,?,?,?,?,?)",
                (1, "검증 모임", "study", "본문", "도서관", "2099-10-13T10:00", 4, "1111", "2099-10-13T12:00"),
            )
            notification_id = db.execute(
                "INSERT INTO notifications(recipient_id,group_id,kind,message,created_at) VALUES (?,?,?,?,?)",
                ("1111", 1, "test", "검증 알림", "2026-10-13T10:00:00"),
            ).lastrowid
        for path in (f"/api/notifications/{notification_id}/delete", "/api/notifications/delete-all"):
            with self.subTest(path=path):
                response = self.client.post(path, data={
                    "csrf_token": "valid-token", "through": str(notification_id),
                    "since": "9223372036854775808",
                })
                self.assertEqual(response.status_code, 400)
                with app.app_context(), closing(connect()) as db:
                    self.assertEqual(db.execute("SELECT deleted FROM notifications WHERE id=?", (notification_id,)).fetchone()[0], 0)
        self.assertEqual(self.client.post(f"/api/notifications/{notification_id}/delete", data={
            "csrf_token": "valid-token", "since": "0",
        }).status_code, 200)

    def test_missing_csrf_still_rejected(self):
        self.assertEqual(self.client.post("/api/notifications/delete-all", data={"through": "0"}).status_code, 400)
        self.assertEqual(self.client.post("/logout").status_code, 400)
        self.assertEqual(self.client.post("/api/timetable", json={"entries": []}).status_code, 400)


if __name__ == "__main__":
    unittest.main()
