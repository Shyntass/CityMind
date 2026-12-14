"""End-to-end automated tests for CityMind 4.0 roles, DB, multi-photo, and staff workflow."""

from __future__ import annotations

import base64
import http.cookiejar
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

_TMP = Path(tempfile.mkdtemp(prefix="citymind_test_"))
os.environ["CITYMIND_DATA_DIR"] = str(_TMP / "data")
os.environ["CITYMIND_DB_PATH"] = str(_TMP / "data" / "citymind_test.db")
os.environ["CITYMIND_UPLOADS_DIR"] = str(_TMP / "uploads")
os.environ["CITYMIND_SECRET"] = "test-secret-key"
os.environ.pop("GEMINI_API_KEY", None)
os.environ.pop("OPENAI_API_KEY", None)

import ai_service  # noqa: E402
import db  # noqa: E402
import server  # noqa: E402

VALID_PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)
VALID_PNG_DATA_URL = "data:image/png;base64," + base64.b64encode(VALID_PNG_BYTES).decode("ascii")


class CityMindEndToEndTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        db.init_db()
        cls.httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.CityMindHandler)
        cls.port = cls.httpd.server_address[1]
        cls.base_url = f"http://127.0.0.1:{cls.port}"
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def make_opener(self) -> urllib.request.OpenerDirector:
        jar = http.cookiejar.CookieJar()
        return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))

    def req(
        self,
        opener: urllib.request.OpenerDirector,
        method: str,
        path: str,
        body: dict | None = None,
    ) -> tuple[int, dict | str, dict[str, str]]:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"} if body is not None else {}
        request = urllib.request.Request(self.base_url + path, data=data, headers=headers, method=method)
        try:
            with opener.open(request, timeout=10) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                try:
                    parsed = json.loads(raw)
                except json.JSONDecodeError:
                    parsed = raw
                return resp.status, parsed, dict(resp.headers)
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", errors="replace")
            try:
                parsed = json.loads(raw)
            except json.JSONDecodeError:
                parsed = raw
            return exc.code, parsed, dict(exc.headers)

    def test_01_static_assets_and_security(self) -> None:
        opener = self.make_opener()
        for path in ("/", "/static/styles.css", "/static/app.js", "/api/meta"):
            status, _, _ = self.req(opener, "GET", path)
            self.assertEqual(status, 200, f"Failed GET {path}")

        status, _, _ = self.req(opener, "GET", "/static/../server.py")
        self.assertIn(status, (403, 404))

    def test_02_guest_restrictions_on_backend(self) -> None:
        guest = self.make_opener()
        # Guest CAN view map reports and analytics
        st, _, _ = self.req(guest, "GET", "/api/reports")
        self.assertEqual(st, 200)
        st, _, _ = self.req(guest, "GET", "/api/analytics")
        self.assertEqual(st, 200)

        # Guest CANNOT submit reports, attach/analyze photos, view personal reports, export CSV, update statuses, or add comments
        st, _, _ = self.req(
            guest,
            "POST",
            "/api/reports",
            {"title": "Тест", "category_key": "road_damage", "place": "Абая 1", "description": "Яма на дороге у дома"},
        )
        self.assertEqual(st, 401)
        st, _, _ = self.req(guest, "POST", "/api/ai/analyze-photo", {"image": VALID_PNG_DATA_URL})
        self.assertEqual(st, 401)
        st, _, _ = self.req(guest, "GET", "/api/reports?mine=1")
        self.assertEqual(st, 401)
        st, _, _ = self.req(guest, "GET", "/api/reports/export")
        self.assertEqual(st, 401)
        st, _, _ = self.req(guest, "PATCH", "/api/reports/CM-202601/status", {"status": "Принято в работу"})
        self.assertEqual(st, 401)
        st, _, _ = self.req(guest, "POST", "/api/reports/CM-202601/comments", {"text": "Тест"})
        self.assertEqual(st, 401)
        st, _, _ = self.req(guest, "PATCH", "/api/auth/profile", {"name": "Гость"})
        self.assertEqual(st, 401)

    def test_03_auth_and_role_boundaries(self) -> None:
        resident = self.make_opener()
        st, _, _ = self.req(resident, "POST", "/api/auth/login", {"email": "resident1@citymind.kz", "password": "wrong"})
        self.assertEqual(st, 401)

        st, data, _ = self.req(
            resident,
            "POST",
            "/api/auth/register",
            {"name": "Айгерим", "email": "aigerim@citymind.kz", "password": "Password123"},
        )
        self.assertEqual(st, 201)
        self.assertEqual(data["user"]["account_type"], "resident")

        # Resident cannot update status, add staff comment, or export all reports
        st, _, _ = self.req(resident, "PATCH", "/api/reports/CM-202601/status", {"status": "Выполнено"})
        self.assertEqual(st, 403)
        st, _, _ = self.req(resident, "POST", "/api/reports/CM-202601/comments", {"text": "Коммент"})
        self.assertEqual(st, 403)
        st, _, _ = self.req(resident, "GET", "/api/reports/export")
        self.assertEqual(st, 403)

        # Staff cannot submit resident reports or upload resident photos
        staff = self.make_opener()
        st, _, _ = self.req(staff, "POST", "/api/auth/login", {"email": "akimat@citymind.kz", "password": "CityMind2026"})
        self.assertEqual(st, 200)
        st, _, _ = self.req(
            staff,
            "POST",
            "/api/reports",
            {"title": "От сотрудника", "category_key": "road_damage", "place": "Абая 5", "description": "Попытка подачи от сотрудника"},
        )
        self.assertEqual(st, 403)
        st, _, _ = self.req(staff, "POST", "/api/ai/analyze-photo", {"image": VALID_PNG_DATA_URL})
        self.assertEqual(st, 403)

    def test_04_resident_photo_ai_and_unconfigured_guard(self) -> None:
        resident = self.make_opener()
        st, _, _ = self.req(resident, "POST", "/api/auth/login", {"email": "resident1@citymind.kz", "password": "CityMind2026"})
        self.assertEqual(st, 200)

        # Unconfigured AI returns 503 without faking
        with patch.dict(os.environ, {"GEMINI_API_KEY": "", "OPENAI_API_KEY": ""}, clear=False):
            st, data, _ = self.req(resident, "POST", "/api/ai/analyze-photo", {"image": VALID_PNG_DATA_URL})
            self.assertEqual(st, 503)
            self.assertEqual(data.get("code"), "AI_NOT_CONFIGURED")

        # Disguised non-image payload rejected
        fake_b64 = base64.b64encode(b"not-a-real-image").decode("ascii")
        st, _, _ = self.req(resident, "POST", "/api/ai/analyze-photo", {"image": f"data:image/png;base64,{fake_b64}"})
        self.assertEqual(st, 400)

        mock_urban = {
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {
                                "text": json.dumps(
                                    {
                                        "is_valid_urban_issue": True,
                                        "invalid_reason": "",
                                        "category": "road_damage",
                                        "summary": "Глубокая выбоина на проезжей части.",
                                        "urgency": "critical",
                                        "urgency_reason": "Угроза ДТП.",
                                        "confidence": 94,
                                        "recommended_actions": ["Оградить участок", "Выполнить ремонт"],
                                        "responsible_service": "Дорслужба",
                                    }
                                )
                            }
                        ]
                    }
                }
            ]
        }
        with patch.dict(os.environ, {"AI_PROVIDER": "gemini", "GEMINI_API_KEY": "fake-key"}, clear=False):
            with patch("ai_service._http_post_json", return_value=mock_urban):
                st, data, _ = self.req(resident, "POST", "/api/ai/analyze-photo", {"image": VALID_PNG_DATA_URL})
        self.assertEqual(st, 200)
        self.assertEqual(data["result"]["category"], "road_damage")
        self.assertEqual(data["result"]["urgency"], "critical")

    def test_05_multiphoto_report_and_staff_processing_workflow(self) -> None:
        resident = self.make_opener()
        st, _, _ = self.req(resident, "POST", "/api/auth/login", {"email": "resident1@citymind.kz", "password": "CityMind2026"})
        self.assertEqual(st, 200)

        _, before_an, _ = self.req(resident, "GET", "/api/analytics")

        # Resident submits report with title + 2 photos + coordinates
        st, created, _ = self.req(
            resident,
            "POST",
            "/api/reports",
            {
                "title": "Разбитый фонарь и провод на Тимирязева",
                "category_key": "street_lighting",
                "urgency": "high",
                "district": "Бостандыкский",
                "place": "ул. Тимирязева, 42",
                "description": "Не работают фонари у пешеходного перехода, вечером темно.",
                "lat": 43.229,
                "lng": 76.915,
                "images": [VALID_PNG_DATA_URL, VALID_PNG_DATA_URL],
            },
        )
        self.assertEqual(st, 201)
        rep = created["report"]
        rid = rep["id"]
        self.assertEqual(rep["title"], "Разбитый фонарь и провод на Тимирязева")
        self.assertEqual(rep["status"], "Новое")
        self.assertEqual(len(rep["photos"]), 2)

        # Verify both photos are served safely
        for p_url in rep["photos"]:
            st_img, _, hdrs = self.req(resident, "GET", p_url)
            self.assertEqual(st_img, 200)
            self.assertEqual(hdrs.get("X-Content-Type-Options"), "nosniff")

        # Analytics updated automatically
        _, after_an, _ = self.req(resident, "GET", "/api/analytics")
        self.assertEqual(after_an["total"], before_an["total"] + 1)

        # Staff processes the report: accepts -> adds comment -> rejects without reason fails -> completes
        staff = self.make_opener()
        st, _, _ = self.req(staff, "POST", "/api/auth/login", {"email": "akimat@citymind.kz", "password": "CityMind2026"})
        self.assertEqual(st, 200)

        # Rejecting without reason must fail with 400
        st, _, _ = self.req(staff, "PATCH", f"/api/reports/{rid}/status", {"status": "Отклонено", "rejection_reason": ""})
        self.assertEqual(st, 400)

        # Move through statuses with comment
        st, upd, _ = self.req(
            staff,
            "PATCH",
            f"/api/reports/{rid}/status",
            {"status": "Принято в работу", "comment": "Бригада выехала на участок."},
        )
        self.assertEqual(st, 200)
        self.assertEqual(upd["report"]["status"], "Принято в работу")
        self.assertEqual(len(upd["report"]["comments"]), 1)

        st, upd, _ = self.req(staff, "POST", f"/api/reports/{rid}/comments", {"text": "Светильники заменены, проверяем."})
        self.assertEqual(st, 200)
        self.assertEqual(len(upd["report"]["comments"]), 2)

        st, upd, _ = self.req(staff, "PATCH", f"/api/reports/{rid}/status", {"status": "Выполнено"})
        self.assertEqual(st, 200)
        self.assertEqual(upd["report"]["status"], "Выполнено")

        _, final_an, _ = self.req(staff, "GET", "/api/analytics")
        self.assertEqual(final_an["resolved"], before_an["resolved"] + 1)

        # Staff CSV export contains title
        st, csv_text, _ = self.req(staff, "GET", "/api/reports/export")
        self.assertEqual(st, 200)
        self.assertIn("Разбитый фонарь и провод на Тимирязева", csv_text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
