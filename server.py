"""CityMind 4.0 — HTTP backend server with SQLite, secure uploads, auth, and AI API."""

from __future__ import annotations

import base64
import csv
import hashlib
import hmac
import io
import json
import mimetypes
import os
import re
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from ai_service import (
    AIError,
    analyze_district_ai,
    analyze_urban_photo,
    chat_assistant,
    check_ai_connection,
    get_ai_status,
    load_env_file,
)
from db import (
    ALMATY_DISTRICTS,
    BASE_DIR,
    CATEGORIES,
    STATUS_LIST,
    URGENCY_LEVELS,
    add_chat_message,
    add_report_comment,
    aggregate_area_data,
    clear_chat_history,
    compute_analytics,
    create_report,
    get_chat_history,
    get_conn,
    get_db_backend,
    get_report,
    hash_password,
    infer_district,
    init_db,
    list_reports,
    now_iso,
    update_report_status,
    verify_password,
)

UPLOADS_DIR = Path(os.environ.get("CITYMIND_UPLOADS_DIR", str(BASE_DIR / "uploads")))
STATIC_DIR = BASE_DIR / "static"
MAX_IMAGE_BYTES = 5 * 1024 * 1024  # 5 MB
SESSION_TTL_SECONDS = 7 * 24 * 3600

_RUNTIME_SECRET = secrets.token_hex(32)


def get_secret() -> bytes:
    return (os.environ.get("CITYMIND_SECRET") or _RUNTIME_SECRET).encode("utf-8")


def sign_session(user: dict[str, Any]) -> str:
    payload = {
        "email": user["email"],
        "name": user["name"],
        "role": user["role"],
        "account_type": user["account_type"],
        "exp": int(time.time()) + SESSION_TTL_SECONDS,
    }
    raw = base64.urlsafe_b64encode(json.dumps(payload, ensure_ascii=False).encode("utf-8")).decode("ascii")
    sig = hmac.new(get_secret(), raw.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{raw}.{sig}"


def verify_session(token: str | None) -> dict[str, Any] | None:
    if not token or "." not in token:
        return None
    raw, sig = token.split(".", 1)
    expected = hmac.new(get_secret(), raw.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        return None
    try:
        payload = json.loads(base64.urlsafe_b64decode(raw.encode("ascii")).decode("utf-8"))
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        return payload
    except Exception:
        return None


def detect_image_type(data: bytes) -> tuple[str, str] | None:
    """Inspect magic bytes to validate real image content."""
    if len(data) < 12:
        return None
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg", ".jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png", ".png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp", ".webp"
    return None


def decode_data_url_image(data_url: str) -> tuple[bytes, str, str]:
    match = re.match(r"^data:(image/(?:jpeg|jpg|png|webp));base64,([A-Za-z0-9+/=\s]+)$", data_url.strip())
    if not match:
        raise ValueError("Поддерживаются только изображения в формате JPG, PNG или WEBP.")
    raw_b64 = re.sub(r"\s+", "", match.group(2))
    if len(raw_b64) > (MAX_IMAGE_BYTES * 4 // 3) + 1024:
        raise ValueError("Размер изображения превышает допустимый лимит 5 МБ.")
    try:
        img_bytes = base64.b64decode(raw_b64, validate=True)
    except Exception as exc:
        raise ValueError("Некорректные данные изображения.") from exc
    if len(img_bytes) > MAX_IMAGE_BYTES:
        raise ValueError("Размер изображения превышает допустимый лимит 5 МБ.")
    detected = detect_image_type(img_bytes)
    if not detected:
        raise ValueError("Файл не является корректным изображением JPG, PNG или WEBP.")
    mime_type, ext = detected
    return img_bytes, mime_type, ext


def _get_cloudinary_config() -> tuple[str, str, str] | None:
    url = (os.environ.get("CLOUDINARY_URL") or "").strip()
    if url.startswith("cloudinary://"):
        parsed = urllib.parse.urlparse(url)
        if parsed.username and parsed.password and parsed.hostname:
            return parsed.hostname, parsed.username, parsed.password
    cloud = (os.environ.get("CLOUDINARY_CLOUD_NAME") or "").strip()
    key = (os.environ.get("CLOUDINARY_API_KEY") or "").strip()
    secret = (os.environ.get("CLOUDINARY_API_SECRET") or "").strip()
    if cloud and key and secret:
        return cloud, key, secret
    return None


def get_storage_backend() -> str:
    return "cloudinary" if _get_cloudinary_config() else "local"


def _upload_to_cloudinary(img_bytes: bytes, ext: str, cfg: tuple[str, str, str]) -> str:
    cloud, api_key, api_secret = cfg
    timestamp = str(int(time.time()))
    folder = "citymind"
    sign_str = f"folder={folder}&timestamp={timestamp}{api_secret}"
    signature = hashlib.sha1(sign_str.encode("utf-8")).hexdigest()

    mime = "image/jpeg" if ext == ".jpg" else ("image/png" if ext == ".png" else "image/webp")
    b64_data = base64.b64encode(img_bytes).decode("ascii")
    payload = urllib.parse.urlencode(
        {
            "file": f"data:{mime};base64,{b64_data}",
            "api_key": api_key,
            "timestamp": timestamp,
            "folder": folder,
            "signature": signature,
        }
    ).encode("utf-8")

    req = urllib.request.Request(
        f"https://api.cloudinary.com/v1_1/{cloud}/image/upload",
        data=payload,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        secure_url = str(data.get("secure_url") or "")
        if not secure_url.startswith("https://"):
            raise RuntimeError("Cloudinary не вернул secure_url.")
        return secure_url
    except urllib.error.HTTPError as exc:
        err = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Ошибка загрузки фото в Cloudinary ({exc.code}): {err}") from exc


def save_uploaded_image(img_bytes: bytes, ext: str) -> str:
    cfg = _get_cloudinary_config()
    if cfg:
        return _upload_to_cloudinary(img_bytes, ext, cfg)

    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    filename = f"{secrets.token_hex(16)}{ext}"
    target = (UPLOADS_DIR / filename).resolve()
    if UPLOADS_DIR.resolve() not in target.parents:
        raise ValueError("Недопустимый путь сохранения файла.")
    target.write_bytes(img_bytes)
    return f"/uploads/{filename}"


def validate_existing_photo_url(photo_url: str | None) -> str | None:
    if not photo_url:
        return None
    cleaned = photo_url.strip()
    if re.fullmatch(r"https://res\.cloudinary\.com/[A-Za-z0-9_-]+/image/upload/.+", cleaned):
        return cleaned
    if not re.fullmatch(r"/uploads/[a-f0-9]{32}\.(jpg|png|webp)", cleaned):
        return None
    target = (UPLOADS_DIR / cleaned.split("/")[-1]).resolve()
    if target.exists() and target.is_file():
        return cleaned
    return None


class CityMindHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        # Keep console output clean and readable
        print(f"[CityMind] {self.address_string()} - {format % args}")

    def _cors_headers(self) -> dict[str, str]:
        allowed = (os.environ.get("CORS_ORIGIN") or "").strip()
        origin = self.headers.get("Origin") or ""
        if allowed and origin and (allowed == "*" or origin == allowed):
            return {
                "Access-Control-Allow-Origin": origin,
                "Access-Control-Allow-Credentials": "true",
                "Access-Control-Allow-Methods": "GET, POST, PATCH, DELETE, OPTIONS",
                "Access-Control-Allow-Headers": "Content-Type, Authorization",
                "Vary": "Origin",
            }
        return {}

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        for k, v in self._cors_headers().items():
            self.send_header(k, v)
        self.end_headers()

    def _send_bytes(
        self,
        status: int,
        data: bytes,
        content_type: str,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in self._cors_headers().items():
            self.send_header(k, v)
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _send_json(
        self,
        status: int,
        payload: Any,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        headers = {"Cache-Control": "no-store"}
        if extra_headers:
            headers.update(extra_headers)
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send_bytes(status, body, "application/json; charset=utf-8", headers)

    def _read_json_body(self, max_bytes: int = 8 * 1024 * 1024) -> dict[str, Any]:
        length_str = self.headers.get("Content-Length") or "0"
        try:
            length = int(length_str)
        except ValueError as exc:
            raise ValueError("Некорректный заголовок Content-Length.") from exc
        if length <= 0:
            return {}
        if length > max_bytes:
            raise OverflowError("Размер запроса превышает допустимый лимит.")
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception as exc:
            raise ValueError("Некорректный формат JSON.") from exc
        if not isinstance(data, dict):
            raise ValueError("Ожидается JSON-объект.")
        return data

    def _get_session_user(self) -> dict[str, Any] | None:
        auth = self.headers.get("Authorization") or ""
        if auth.startswith("Bearer "):
            user = verify_session(auth[7:].strip())
            if user:
                return user
        cookie_header = self.headers.get("Cookie") or ""
        if cookie_header:
            c = cookies.SimpleCookie()
            try:
                c.load(cookie_header)
                if "citymind_session" in c:
                    return verify_session(c["citymind_session"].value)
            except Exception:
                return None
        return None

    def _get_chat_session_key(self, user: dict[str, Any] | None, client_sid: str | None = None) -> str:
        if user:
            return f"user:{user['email']}"
        if client_sid and re.fullmatch(r"[A-Za-z0-9_-]{8,64}", client_sid):
            return f"guest:{client_sid}"
        return f"guest:{self.client_address[0]}"

    def _serve_file(self, path: Path) -> None:
        if not path.exists() or not path.is_file():
            self._send_json(404, {"error": "Файл не найден."})
            return
        ctype, _ = mimetypes.guess_type(str(path))
        if not ctype:
            ctype = "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
            ctype = f"{ctype}; charset=utf-8"
        self._send_bytes(200, path.read_bytes(), ctype, {"Cache-Control": "no-cache"})

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        if path == "/" or path == "/index.html":
            return self._serve_file(BASE_DIR / "index.html")

        if path.startswith("/static/"):
            rel = urllib.parse.unquote(path[len("/static/"):])
            target = (STATIC_DIR / rel).resolve()
            if STATIC_DIR.resolve() not in target.parents:
                return self._send_json(403, {"error": "Доступ запрещён."})
            return self._serve_file(target)

        if path.startswith("/uploads/"):
            rel = urllib.parse.unquote(path[len("/uploads/"):])
            target = (UPLOADS_DIR / rel).resolve()
            if UPLOADS_DIR.resolve() not in target.parents:
                return self._send_json(403, {"error": "Доступ запрещён."})
            return self._serve_file(target)

        if path == "/api/health":
            return self._send_json(
                200,
                {
                    "ok": True,
                    "db": get_db_backend(),
                    "storage": get_storage_backend(),
                    "ai": get_ai_status(),
                },
            )

        if path == "/api/meta":
            return self._send_json(
                200,
                {
                    "categories": CATEGORIES,
                    "urgency_levels": URGENCY_LEVELS,
                    "statuses": STATUS_LIST,
                    "districts": ALMATY_DISTRICTS,
                    "db": get_db_backend(),
                    "storage": get_storage_backend(),
                    "ai": get_ai_status(),
                },
            )

        if path == "/api/auth/me":
            user = self._get_session_user()
            return self._send_json(200, {"user": user})

        if path == "/api/reports":
            user = self._get_session_user()
            mine = qs.get("mine", [""])[0] == "1"
            if mine:
                if not user:
                    return self._send_json(401, {"error": "Войдите в аккаунт, чтобы просмотреть свои обращения."})
                if user.get("account_type") != "resident":
                    return self._send_json(403, {"error": "Личные обращения доступны только жителям."})
                author_email = user["email"]
            else:
                author_email = None
            rows = list_reports(
                category=qs.get("category", ["all"])[0],
                urgency=qs.get("urgency", ["all"])[0],
                status=qs.get("status", ["all"])[0],
                district=qs.get("district", ["all"])[0],
                author_email=author_email,
                search=qs.get("search", [""])[0],
            )
            return self._send_json(200, {"reports": rows})

        match_rep = re.fullmatch(r"/api/reports/([A-Za-z0-9-]+)", path)
        if match_rep and match_rep.group(1) != "export":
            report = get_report(match_rep.group(1))
            if not report:
                return self._send_json(404, {"error": "Обращение не найдено."})
            return self._send_json(200, {"report": report})

        if path == "/api/reports/export":
            user = self._get_session_user()
            if not user:
                return self._send_json(401, {"error": "Требуется авторизация."})
            if user.get("account_type") != "staff":
                return self._send_json(403, {"error": "Экспорт всех обращений доступен только сотрудникам."})
            rows = list_reports()
            buf = io.StringIO()
            writer = csv.writer(buf, delimiter=";")
            writer.writerow(["ID", "Заголовок", "Категория", "Район", "Адрес", "Срочность", "Статус", "Описание", "Причина отклонения", "Дата"])
            for r in rows:
                writer.writerow(
                    [
                        r["id"],
                        r["title"],
                        r["category_name"],
                        r["district"],
                        r["place"],
                        URGENCY_LEVELS.get(r["urgency"], {}).get("ru", r["urgency"]),
                        r["status"],
                        r["description"],
                        r.get("rejection_reason", ""),
                        r["created_at"],
                    ]
                )
            csv_bytes = ("\ufeff" + buf.getvalue()).encode("utf-8")
            return self._send_bytes(
                200,
                csv_bytes,
                "text/csv; charset=utf-8",
                {"Content-Disposition": 'attachment; filename="citymind-reports.csv"'},
            )

        if path == "/api/analytics":
            return self._send_json(200, compute_analytics())

        if path == "/api/ai/status":
            return self._send_json(200, get_ai_status())

        if path == "/api/ai/chat":
            user = self._get_session_user()
            sid = qs.get("session_id", [""])[0]
            skey = self._get_chat_session_key(user, sid)
            return self._send_json(200, {"messages": get_chat_history(skey)})

        self._send_json(404, {"error": "Маршрут не найден."})

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        try:
            if path == "/api/auth/login":
                return self._handle_login()
            if path == "/api/auth/register":
                return self._handle_register()
            if path == "/api/auth/logout":
                return self._send_json(
                    200,
                    {"ok": True},
                    {"Set-Cookie": "citymind_session=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax"},
                )
            if path == "/api/reports":
                return self._handle_create_report()
            match_comment = re.fullmatch(r"/api/reports/([A-Za-z0-9-]+)/comments", path)
            if match_comment:
                return self._handle_add_comment(match_comment.group(1))
            if path == "/api/ai/analyze-photo":
                return self._handle_analyze_photo()
            if path == "/api/ai/chat":
                return self._handle_chat()
            if path == "/api/ai/district-analysis":
                return self._handle_district_analysis()
            if path == "/api/ai/test":
                user = self._get_session_user()
                if not user:
                    return self._send_json(401, {"error": "Требуется авторизация."})
                return self._send_json(200, check_ai_connection())
            self._send_json(404, {"error": "Маршрут не найден."})
        except OverflowError as exc:
            self._send_json(413, {"error": str(exc)})
        except ValueError as exc:
            self._send_json(400, {"error": str(exc)})
        except AIError as exc:
            self._send_json(exc.status, {"error": exc.message, "code": exc.code})
        except Exception as exc:
            print(f"[CityMind][ERROR] {path}: {exc}")
            self._send_json(500, {"error": "Внутренняя ошибка сервера."})

    def do_PATCH(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        try:
            if path == "/api/auth/profile":
                return self._handle_profile_update()
            match = re.fullmatch(r"/api/reports/([A-Za-z0-9-]+)/status", path)
            if match:
                return self._handle_status_update(match.group(1))
            self._send_json(404, {"error": "Маршрут не найден."})
        except ValueError as exc:
            self._send_json(400, {"error": str(exc)})
        except Exception as exc:
            print(f"[CityMind][ERROR] PATCH {path}: {exc}")
            self._send_json(500, {"error": "Внутренняя ошибка сервера."})

    def do_DELETE(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)
        if path == "/api/ai/chat":
            user = self._get_session_user()
            sid = qs.get("session_id", [""])[0]
            clear_chat_history(self._get_chat_session_key(user, sid))
            return self._send_json(200, {"ok": True})
        self._send_json(404, {"error": "Маршрут не найден."})

    def _issue_session_response(self, user: dict[str, Any], status: int = 200) -> None:
        token = sign_session(user)
        is_https = (self.headers.get("X-Forwarded-Proto") or "").lower() == "https"
        secure_attr = "; Secure" if is_https else ""
        cookie_val = f"citymind_session={token}; Path=/; Max-Age={SESSION_TTL_SECONDS}; HttpOnly; SameSite=Lax{secure_attr}"
        self._send_json(status, {"user": user}, {"Set-Cookie": cookie_val})

    def _handle_login(self) -> None:
        body = self._read_json_body(64_000)
        email = str(body.get("email") or "").strip().lower()
        password = str(body.get("password") or "")
        if not email or not password:
            raise ValueError("Введите электронную почту и пароль.")
        with get_conn() as conn:
            row = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        if not row or not verify_password(password, row["password_hash"], row["salt"]):
            return self._send_json(401, {"error": "Неверная почта или пароль."})
        user = {
            "email": row["email"],
            "name": row["name"],
            "role": row["role"],
            "account_type": row["account_type"],
        }
        self._issue_session_response(user)

    def _handle_register(self) -> None:
        body = self._read_json_body(64_000)
        name = str(body.get("name") or "").strip()
        email = str(body.get("email") or "").strip().lower()
        password = str(body.get("password") or "")
        if len(name) < 2:
            raise ValueError("Имя должно содержать минимум 2 символа.")
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            raise ValueError("Введите корректный адрес электронной почты.")
        if len(password) < 4:
            raise ValueError("Пароль должен содержать минимум 4 символа.")

        pw_hash, salt = hash_password(password)
        with get_conn() as conn:
            exists = conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
            if exists:
                return self._send_json(409, {"error": "Аккаунт с такой почтой уже существует."})
            conn.execute(
                """
                INSERT INTO users (email, name, role, account_type, password_hash, salt, created_at)
                VALUES (?, ?, ?, 'resident', ?, ?, ?)
                """,
                (email, name[:80], "Житель Алматы", pw_hash, salt, now_iso()),
            )
        user = {"email": email, "name": name[:80], "role": "Житель Алматы", "account_type": "resident"}
        self._issue_session_response(user, status=201)

    def _handle_profile_update(self) -> None:
        user = self._get_session_user()
        if not user:
            return self._send_json(401, {"error": "Требуется авторизация."})
        body = self._read_json_body(32_000)
        name = str(body.get("name") or "").strip()
        if len(name) < 2 or len(name) > 80:
            raise ValueError("Имя должно быть от 2 до 80 символов.")
        with get_conn() as conn:
            conn.execute("UPDATE users SET name = ? WHERE email = ?", (name, user["email"]))
        updated = {**user, "name": name}
        self._issue_session_response(updated)

    def _handle_analyze_photo(self) -> None:
        user = self._get_session_user()
        if not user:
            return self._send_json(401, {"error": "Войдите в аккаунт, чтобы прикреплять и анализировать фотографии."})
        if user.get("account_type") != "resident":
            return self._send_json(403, {"error": "Загрузка фото при подаче обращения доступна только жителям."})

        body = self._read_json_body(8 * 1024 * 1024)
        image_data_url = str(body.get("image") or "")
        if not image_data_url:
            raise ValueError("Прикрепите фотографию (JPG, PNG или WEBP).")
        img_bytes, mime_type, ext = decode_data_url_image(image_data_url)
        description = str(body.get("description") or "").strip()[:1500]
        place = str(body.get("place") or "").strip()[:300]
        lang = "kz" if body.get("lang") == "kz" else "ru"

        result = analyze_urban_photo(img_bytes, mime_type, description=description, place=place, lang=lang)
        photo_url = save_uploaded_image(img_bytes, ext)
        self._send_json(200, {"result": result, "photo_url": photo_url})

    def _handle_create_report(self) -> None:
        user = self._get_session_user()
        if not user:
            return self._send_json(401, {"error": "Чтобы отправить обращение, войдите в аккаунт."})
        if user.get("account_type") != "resident":
            return self._send_json(403, {"error": "Сотрудник обрабатывает обращения в своём кабинете и не подаёт новые обращения."})

        body = self._read_json_body(28 * 1024 * 1024)
        cat_key = str(body.get("category_key") or "").strip()
        if cat_key not in CATEGORIES:
            raise ValueError("Выберите корректную категорию проблемы.")
        title = str(body.get("title") or "").strip()
        if len(title) < 3 or len(title) > 160:
            raise ValueError("Укажите заголовок обращения (от 3 до 160 символов).")
        place = str(body.get("place") or "").strip()
        if len(place) < 3 or len(place) > 300:
            raise ValueError("Укажите адрес или место (от 3 до 300 символов).")
        description = str(body.get("description") or "").strip()
        if len(description) < 10 or len(description) > 2500:
            raise ValueError("Опишите проблему подробнее (от 10 до 2500 символов).")

        urgency = str(body.get("urgency") or "medium").strip().lower()
        if urgency not in URGENCY_LEVELS:
            raise ValueError("Укажите корректный уровень срочности.")

        lat_raw = body.get("lat")
        lng_raw = body.get("lng")
        lat: float | None = None
        lng: float | None = None
        if lat_raw is not None and lng_raw is not None and lat_raw != "" and lng_raw != "":
            try:
                lat = float(lat_raw)
                lng = float(lng_raw)
            except (TypeError, ValueError) as exc:
                raise ValueError("Некорректные координаты местоположения.") from exc
            if not (43.0 <= lat <= 43.55 and 76.6 <= lng <= 77.3):
                raise ValueError("Координаты должны находиться в пределах города Алматы.")

        district = str(body.get("district") or "").strip()
        if district and district not in ALMATY_DISTRICTS:
            district = ""
        if not district:
            district = infer_district(place, lat, lng)
        if lat is None or lng is None:
            d_center = ALMATY_DISTRICTS.get(district, ALMATY_DISTRICTS["Алмалинский"])
            lat, lng = d_center["lat"], d_center["lng"]

        photos: list[str] = []
        raw_urls = body.get("photo_urls") if isinstance(body.get("photo_urls"), list) else []
        if body.get("photo_url"):
            raw_urls = [body.get("photo_url")] + raw_urls
        for candidate in raw_urls[:5]:
            valid_url = validate_existing_photo_url(candidate)
            if valid_url and valid_url not in photos:
                photos.append(valid_url)

        raw_images = body.get("images") if isinstance(body.get("images"), list) else []
        if body.get("image"):
            raw_images = [body.get("image")] + raw_images
        for raw_img in raw_images:
            if len(photos) >= 5:
                break
            img_bytes, _, ext = decode_data_url_image(str(raw_img))
            photos.append(save_uploaded_image(img_bytes, ext))

        ai_payload = body.get("ai") if isinstance(body.get("ai"), dict) else None

        report = create_report(
            {
                "author_email": user["email"],
                "author_name": user["name"],
                "category_key": cat_key,
                "district": district,
                "place": place,
                "title": title,
                "description": description,
                "urgency": urgency,
                "lat": lat,
                "lng": lng,
                "photos": photos,
                "ai": ai_payload,
            }
        )
        self._send_json(201, {"report": report})

    def _handle_status_update(self, report_id: str) -> None:
        user = self._get_session_user()
        if not user:
            return self._send_json(401, {"error": "Требуется авторизация сотрудника."})
        if user.get("account_type") != "staff":
            return self._send_json(403, {"error": "Изменять статус обращений могут только сотрудники."})
        body = self._read_json_body(32_000)
        new_status = str(body.get("status") or "").strip()
        rejection_reason = str(body.get("rejection_reason") or "").strip()[:500]
        comment = str(body.get("comment") or body.get("note") or "").strip()[:1000]
        updated = update_report_status(
            report_id,
            new_status,
            rejection_reason=rejection_reason,
            comment=comment,
            staff_name=user["name"],
            staff_email=user["email"],
        )
        if not updated:
            return self._send_json(404, {"error": "Обращение не найдено."})
        self._send_json(200, {"report": updated})

    def _handle_add_comment(self, report_id: str) -> None:
        user = self._get_session_user()
        if not user:
            return self._send_json(401, {"error": "Требуется авторизация сотрудника."})
        if user.get("account_type") != "staff":
            return self._send_json(403, {"error": "Добавлять служебные комментарии могут только сотрудники."})
        body = self._read_json_body(32_000)
        text = str(body.get("text") or "").strip()[:1000]
        updated = add_report_comment(report_id, text, user["name"], user["email"])
        if not updated:
            return self._send_json(404, {"error": "Обращение не найдено."})
        self._send_json(200, {"report": updated})

    def _handle_chat(self) -> None:
        user = self._get_session_user()
        body = self._read_json_body(128_000)
        message = str(body.get("message") or "").strip()
        if not message or len(message) > 3000:
            raise ValueError("Введите сообщение длиной от 1 до 3000 символов.")
        sid = str(body.get("session_id") or "").strip()
        skey = self._get_chat_session_key(user, sid)
        last_photo = body.get("last_photo_analysis") if isinstance(body.get("last_photo_analysis"), dict) else None

        history = get_chat_history(skey, limit=12)
        analytics_snapshot = compute_analytics()
        recent_reports = list_reports()[:12]

        reply = chat_assistant(
            message=message,
            history=history,
            analytics_snapshot=analytics_snapshot,
            recent_reports=recent_reports,
            last_photo_analysis=last_photo,
        )
        add_chat_message(skey, "user", message)
        add_chat_message(skey, "assistant", reply)
        self._send_json(200, {"reply": reply, "history": get_chat_history(skey)})

    def _handle_district_analysis(self) -> None:
        body = self._read_json_body(64_000)
        district = str(body.get("district") or "").strip() or None
        lang = "kz" if body.get("lang") == "kz" else "ru"
        lat = body.get("lat")
        lng = body.get("lng")
        radius_km = float(body.get("radius_km") or 2.0)
        radius_km = max(0.3, min(15.0, radius_km))

        center_lat: float | None = float(lat) if lat is not None and lat != "" else None
        center_lng: float | None = float(lng) if lng is not None and lng != "" else None
        if district and district not in ALMATY_DISTRICTS and center_lat is None:
            raise ValueError("Выберите существующий район Алматы или область на карте.")

        area_data = aggregate_area_data(
            district=district,
            center_lat=center_lat,
            center_lng=center_lng,
            radius_km=radius_km,
        )
        report = analyze_district_ai(area_data, lang=lang)
        self._send_json(200, {"analysis": report})


def run_server() -> None:
    load_env_file(BASE_DIR / ".env")
    init_db()
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    host = os.environ.get("HOST") or "0.0.0.0"
    port = int(os.environ.get("PORT") or "8000")
    server = ThreadingHTTPServer((host, port), CityMindHandler)
    ai = get_ai_status()
    print(f"CityMind 4.0 server running at http://{host}:{port}")
    print(f"DB: {get_db_backend()} | Storage: {get_storage_backend()} | AI: {ai['provider']} ({ai['model']}, configured={ai['configured']})")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down CityMind server...")
        server.server_close()


if __name__ == "__main__":
    run_server()
