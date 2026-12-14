"""Database layer (SQLite locally + PostgreSQL in cloud) and domain metadata for CityMind 4.0."""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import os
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("CITYMIND_DATA_DIR", str(BASE_DIR / "data")))
DB_PATH = Path(os.environ.get("CITYMIND_DB_PATH", str(DATA_DIR / "citymind.db")))


def _database_url() -> str:
    url = (os.environ.get("DATABASE_URL") or "").strip()
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    return url


def get_db_backend() -> str:
    return "postgres" if _database_url().startswith("postgresql://") else "sqlite"

CATEGORIES: dict[str, dict[str, str]] = {
    "overflowing_bins": {
        "ru": "Переполненные мусорные контейнеры",
        "kz": "Толып кеткен қоқыс контейнерлері",
        "color": "#8c6bd9",
        "service": "Спецавтобаза / Коммунальная очистка",
    },
    "illegal_dumps": {
        "ru": "Незаконные свалки",
        "kz": "Заңсыз қоқыс үйінділері",
        "color": "#a844b5",
        "service": "Экологическая инспекция / Санитарная очистка",
    },
    "road_damage": {
        "ru": "Повреждение дорожного покрытия",
        "kz": "Жол жабынының зақымдануы",
        "color": "#e65b57",
        "service": "Управление городской мобильности / Дорслужба",
    },
    "broken_sidewalks": {
        "ru": "Разрушенные тротуары",
        "kz": "Бүлінген тротуарлар",
        "color": "#f07b3f",
        "service": "Районный отдел благоустройства",
    },
    "infrastructure_damage": {
        "ru": "Повреждение городской инфраструктуры",
        "kz": "Қалалық инфрақұрылымның зақымдануы",
        "color": "#2868e8",
        "service": "Отдел городской инфраструктуры",
    },
    "lack_of_greenery": {
        "ru": "Недостаток зелёных насаждений",
        "kz": "Жасыл желектердің жетіспеушілігі",
        "color": "#159b70",
        "service": "Управление зелёной экономики / Зеленстрой",
    },
    "public_space_pollution": {
        "ru": "Загрязнение общественных пространств",
        "kz": "Қоғамдық кеңістіктердің ластануы",
        "color": "#23b7c8",
        "service": "Коммунальная служба благоустройства",
    },
    "street_lighting": {
        "ru": "Повреждение уличного освещения",
        "kz": "Көше жарығының зақымдануы",
        "color": "#e6a33b",
        "service": "Астана / Алматы Қала Жарық (Уличное освещение)",
    },
    "other": {
        "ru": "Другие городские проблемы",
        "kz": "Басқа қалалық мәселелер",
        "color": "#64748b",
        "service": "Единая диспетчерская служба 109 (Open Almaty)",
    },
}

URGENCY_LEVELS: dict[str, dict[str, Any]] = {
    "low": {"ru": "Низкий", "kz": "Төмен", "weight": 0.4, "rank": 1},
    "medium": {"ru": "Средний", "kz": "Орташа", "weight": 0.65, "rank": 2},
    "high": {"ru": "Высокий", "kz": "Жоғары", "weight": 0.85, "rank": 3},
    "critical": {"ru": "Критический", "kz": "Сыни", "weight": 1.0, "rank": 4},
}

STATUS_LIST = ["Новое", "Принято в работу", "На рассмотрении", "Отклонено", "Выполнено"]

ALMATY_DISTRICTS: dict[str, dict[str, Any]] = {
    "Алмалинский": {"lat": 43.2535, "lng": 76.9235, "radius_km": 3.2},
    "Бостандыкский": {"lat": 43.2180, "lng": 76.9060, "radius_km": 4.5},
    "Медеуский": {"lat": 43.2410, "lng": 76.9680, "radius_km": 4.8},
    "Ауэзовский": {"lat": 43.2255, "lng": 76.8515, "radius_km": 3.8},
    "Алатауский": {"lat": 43.2830, "lng": 76.8350, "radius_km": 5.5},
    "Жетысуский": {"lat": 43.2790, "lng": 76.9350, "radius_km": 4.0},
    "Наурызбайский": {"lat": 43.1960, "lng": 76.8280, "radius_km": 4.5},
    "Турксибский": {"lat": 43.3170, "lng": 76.9630, "radius_km": 5.0},
}


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


class _CompatConn:
    """Uniform connection wrapper supporting SQLite locally and PostgreSQL in cloud."""

    def __init__(self, raw_conn: Any, is_pg: bool) -> None:
        self._conn = raw_conn
        self._is_pg = is_pg

    def execute(self, sql: str, params: tuple[Any, ...] | list[Any] = ()) -> Any:
        if self._is_pg:
            sql = sql.replace("?", "%s")
        return self._conn.execute(sql, params)

    def executescript(self, sql: str) -> None:
        if self._is_pg:
            for stmt in sql.split(";"):
                clean = stmt.strip()
                if clean:
                    self._conn.execute(clean)
        else:
            self._conn.executescript(sql)

    def __enter__(self) -> "_CompatConn":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if exc_type:
            self._conn.rollback()
        else:
            self._conn.commit()
        self._conn.close()


def get_conn() -> _CompatConn:
    db_url = _database_url()
    if db_url.startswith("postgresql://"):
        import psycopg
        from psycopg.rows import dict_row

        conn = psycopg.connect(db_url, row_factory=dict_row)
        return _CompatConn(conn, is_pg=True)

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return _CompatConn(conn, is_pg=False)


def hash_password(password: str, salt: str | None = None) -> tuple[str, str]:
    if not salt:
        salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000)
    return digest.hex(), salt


def verify_password(password: str, expected_hash: str, salt: str) -> bool:
    actual_hash, _ = hash_password(password, salt)
    return hmac.compare_digest(actual_hash, expected_hash)


def infer_district(place: str, lat: float | None = None, lng: float | None = None) -> str:
    text = (place or "").lower()
    for name in ALMATY_DISTRICTS:
        stem = name[:6].lower()
        if stem in text:
            return name
    if lat is not None and lng is not None:
        best_name = "Алмалинский"
        best_dist = float("inf")
        for name, coords in ALMATY_DISTRICTS.items():
            d = haversine_km(lat, lng, coords["lat"], coords["lng"])
            if d < best_dist:
                best_dist = d
                best_name = name
        return best_name
    return "Алмалинский"


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def init_db() -> None:
    is_pg = get_db_backend() == "postgres"
    pk_col = "SERIAL PRIMARY KEY" if is_pg else "INTEGER PRIMARY KEY AUTOINCREMENT"
    with get_conn() as conn:
        conn.executescript(
            f"""
            CREATE TABLE IF NOT EXISTS users (
                id {pk_col},
                email TEXT UNIQUE NOT NULL,
                name TEXT NOT NULL,
                role TEXT NOT NULL,
                account_type TEXT NOT NULL DEFAULT 'resident',
                password_hash TEXT NOT NULL,
                salt TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS reports (
                id TEXT PRIMARY KEY,
                author_email TEXT NOT NULL,
                author_name TEXT NOT NULL,
                category_key TEXT NOT NULL,
                category_name TEXT NOT NULL,
                district TEXT NOT NULL,
                place TEXT NOT NULL,
                title TEXT NOT NULL DEFAULT '',
                description TEXT NOT NULL,
                urgency TEXT NOT NULL,
                status TEXT NOT NULL,
                lat REAL,
                lng REAL,
                photo_path TEXT,
                photos_json TEXT NOT NULL DEFAULT '[]',
                comments_json TEXT NOT NULL DEFAULT '[]',
                rejection_reason TEXT NOT NULL DEFAULT '',
                ai_json TEXT,
                status_history_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS chat_messages (
                id {pk_col},
                session_key TEXT NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            """
        )

        # Migrate existing reports schema if upgrading from older DB
        if is_pg:
            conn.execute("ALTER TABLE reports ADD COLUMN IF NOT EXISTS title TEXT NOT NULL DEFAULT ''")
            conn.execute("ALTER TABLE reports ADD COLUMN IF NOT EXISTS photos_json TEXT NOT NULL DEFAULT '[]'")
            conn.execute("ALTER TABLE reports ADD COLUMN IF NOT EXISTS comments_json TEXT NOT NULL DEFAULT '[]'")
            conn.execute("ALTER TABLE reports ADD COLUMN IF NOT EXISTS rejection_reason TEXT NOT NULL DEFAULT ''")
        else:
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(reports)").fetchall()}
            if "title" not in cols:
                conn.execute("ALTER TABLE reports ADD COLUMN title TEXT NOT NULL DEFAULT ''")
            if "photos_json" not in cols:
                conn.execute("ALTER TABLE reports ADD COLUMN photos_json TEXT NOT NULL DEFAULT '[]'")
            if "comments_json" not in cols:
                conn.execute("ALTER TABLE reports ADD COLUMN comments_json TEXT NOT NULL DEFAULT '[]'")
            if "rejection_reason" not in cols:
                conn.execute("ALTER TABLE reports ADD COLUMN rejection_reason TEXT NOT NULL DEFAULT ''")

        # Normalize legacy status names and empty titles/photos_json
        conn.execute("UPDATE reports SET status = 'Принято в работу' WHERE status = 'В работе'")
        conn.execute("UPDATE reports SET status = 'Выполнено' WHERE status = 'Решено'")
        conn.execute("UPDATE reports SET title = category_name || ' — ' || place WHERE title = ''")

        # Seed demo users if absent
        demo_users = [
            ("resident1@citymind.kz", "Алия Садыкова", "Житель Алматы", "resident", "CityMind2026"),
            ("resident2@citymind.kz", "Данияр Нурланов", "Житель Алматы", "resident", "CityMind2026"),
            ("akimat@citymind.kz", "Сотрудник акимата", "Сотрудник акимата", "staff", "CityMind2026"),
        ]
        for email, name, role, account_type, pw in demo_users:
            exists = conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
            if not exists:
                pw_hash, salt = hash_password(pw)
                conn.execute(
                    """
                    INSERT INTO users (email, name, role, account_type, password_hash, salt, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (email, name, role, account_type, pw_hash, salt, now_iso()),
                )

        # Seed initial Almaty reports if table is empty
        count = conn.execute("SELECT COUNT(*) AS cnt FROM reports").fetchone()["cnt"]
        if count == 0:
            _seed_initial_reports(conn)


def _seed_initial_reports(conn: sqlite3.Connection) -> None:
    base_time = datetime.now(timezone.utc).astimezone()
    samples = [
        ("CM-202601", "resident1@citymind.kz", "Алия Садыкова", "road_damage", "Алмалинский", "пр. Абая — ул. Байтурсынова", "Глубокая выбоина на проезжей части Абая", "Глубокая выбоина на крайней правой полосе, создает аварийную ситуацию в час пик.", "critical", "Принято в работу", 43.2387, 76.9280, 9),
        ("CM-202602", "resident2@citymind.kz", "Данияр Нурланов", "overflowing_bins", "Ауэзовский", "мкр. Аксай-2, у дома 14", "Переполненные контейнеры в Аксай-2", "Мусорные контейнеры переполнены уже третий день, отходы разбросаны вокруг площадки.", "high", "На рассмотрении", 43.2250, 76.8400, 8),
        ("CM-202603", "resident1@citymind.kz", "Алия Садыкова", "broken_sidewalks", "Алмалинский", "ул. Панфилова, ниже Гоголя", "Разрушена плитка на тротуаре по Панфилова", "Плитка на пешеходной части просела и частично разрушена, пожилым людям трудно проходить.", "medium", "Выполнено", 43.2585, 76.9470, 7),
        ("CM-202604", "resident2@citymind.kz", "Данияр Нурланов", "street_lighting", "Бостандыкский", "ул. Тимирязева — ул. Шашкина", "Не работает освещение на переходе Тимирязева", "Не работают четыре фонаря уличного освещения вдоль пешеходного перехода.", "high", "Принято в работу", 43.2295, 76.9210, 6),
        ("CM-202605", "resident1@citymind.kz", "Алия Садыкова", "illegal_dumps", "Алатауский", "мкр. Шанырак-2, ул. Жанкожа батыра", "Стихийная свалка возле остановки в Шанырак-2", "Стихийная свалка строительного и бытового мусора на пустыре возле остановки.", "critical", "Новое", 43.2860, 76.8240, 5),
        ("CM-202606", "resident2@citymind.kz", "Данияр Нурланов", "lack_of_greenery", "Бостандыкский", "мкр. Орбита-3, дворовая территория", "Нехватка деревьев у детской площадки Орбита-3", "Нехватка тенистых деревьев и сухой газон вдоль детской площадки.", "low", "Выполнено", 43.2015, 76.8665, 5),
        ("CM-202607", "resident1@citymind.kz", "Алия Садыкова", "public_space_pollution", "Медеуский", "Парк 28 гвардейцев-панфиловцев", "Загрязнение центральной аллеи в парке", "Переполненные урны и мусор возле скамеек на центральной аллее.", "medium", "На рассмотрении", 43.2588, 76.9545, 4),
        ("CM-202608", "resident2@citymind.kz", "Данияр Нурланов", "infrastructure_damage", "Медеуский", "мкр. Самал-2, пр. Достык", "Сломано ограждение и скамейка в Самал-2", "Повреждено металлическое ограждение вдоль пешеходной зоны и сломана скамейка.", "medium", "Выполнено", 43.2285, 76.9585, 4),
        ("CM-202609", "resident1@citymind.kz", "Алия Садыкова", "road_damage", "Жетысуский", "пр. Райымбека — ул. Суюнбая", "Просадка асфальта на Райымбека — Суюнбая", "Трещины и просадка асфальта перед перекрёстком, собирается вода после дождя.", "high", "Новое", 43.2740, 76.9420, 3),
        ("CM-202610", "resident2@citymind.kz", "Данияр Нурланов", "street_lighting", "Турксибский", "ул. Шолохова, у школы №32", "Тёмный пешеходный переход у школы №32", "Темный участок дороги у пешеходного перехода, фонари мигают и отключаются.", "high", "На рассмотрении", 43.3145, 76.9560, 2),
        ("CM-202611", "resident1@citymind.kz", "Алия Садыкова", "overflowing_bins", "Бостандыкский", "мкр. Коктем-2, возле корпуса 8", "Несвоевременный вывоз мусора в Коктем-2", "Контейнерная площадка переполнена, требуется дополнительный вывоз.", "medium", "Принято в работу", 43.2350, 76.9105, 2),
        ("CM-202612", "resident2@citymind.kz", "Данияр Нурланов", "broken_sidewalks", "Наурызбайский", "мкр. Калкаман-2, ул. Ашимова", "Разбитый край тротуара у остановки Калкаман-2", "Разрушенная кромка тротуара у автобусной остановки.", "medium", "Новое", 43.2040, 76.8320, 1),
        ("CM-202613", "resident1@citymind.kz", "Алия Садыкова", "public_space_pollution", "Алмалинский", "ул. Жибек Жолы (Арбат)", "Загрязнение зоны вокруг клумб на Арбате", "Повреждена и загрязнена зона вокруг декоративных клумб.", "low", "Выполнено", 43.2615, 76.9435, 1),
        ("CM-202614", "resident2@citymind.kz", "Данияр Нурланов", "infrastructure_damage", "Ауэзовский", "район озера Сайран, восточный берег", "Сломанный поручень на берегу Сайрана", "Сломанный поручень на спуске и повреждённая табличка навигации.", "medium", "Новое", 43.2385, 76.8745, 0),
    ]
    for rid, author_email, author_name, cat_key, district, place, title, desc, urgency, status, lat, lng, days_ago in samples:
        ts = (base_time - timedelta(days=days_ago)).isoformat(timespec="seconds")
        cat_name = CATEGORIES[cat_key]["ru"]
        history = [{"status": "Новое", "date": ts}]
        if status != "Новое":
            history.append({"status": status, "date": ts})
        conn.execute(
            """
            INSERT INTO reports (
                id, author_email, author_name, category_key, category_name,
                district, place, title, description, urgency, status, lat, lng,
                photo_path, photos_json, comments_json, rejection_reason, ai_json,
                status_history_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '[]', '[]', '', ?, ?, ?, ?)
            """,
            (
                rid,
                author_email,
                author_name,
                cat_key,
                cat_name,
                district,
                place,
                title,
                desc,
                urgency,
                status,
                lat,
                lng,
                None,
                None,
                json.dumps(history, ensure_ascii=False),
                ts,
                ts,
            ),
        )


def serialize_report(row: sqlite3.Row) -> dict[str, Any]:
    ai_data = None
    if row["ai_json"]:
        try:
            ai_data = json.loads(row["ai_json"])
        except json.JSONDecodeError:
            ai_data = None
    try:
        history = json.loads(row["status_history_json"])
    except json.JSONDecodeError:
        history = []

    keys = row.keys()
    raw_photos = row["photos_json"] if "photos_json" in keys else "[]"
    try:
        photos = json.loads(raw_photos or "[]")
        if not isinstance(photos, list):
            photos = []
    except json.JSONDecodeError:
        photos = []
    if not photos and row["photo_path"]:
        photos = [row["photo_path"]]

    raw_comments = row["comments_json"] if "comments_json" in keys else "[]"
    try:
        comments = json.loads(raw_comments or "[]")
        if not isinstance(comments, list):
            comments = []
    except json.JSONDecodeError:
        comments = []

    title = (row["title"] if "title" in keys else "") or f"{row['category_name']} — {row['place']}"
    rejection_reason = row["rejection_reason"] if "rejection_reason" in keys else ""

    return {
        "id": row["id"],
        "author_email": row["author_email"],
        "author_name": row["author_name"],
        "category_key": row["category_key"],
        "category_name": row["category_name"],
        "district": row["district"],
        "place": row["place"],
        "title": title,
        "description": row["description"],
        "urgency": row["urgency"],
        "status": row["status"],
        "lat": row["lat"],
        "lng": row["lng"],
        "photo_url": photos[0] if photos else row["photo_path"],
        "photos": photos,
        "comments": comments,
        "rejection_reason": rejection_reason,
        "ai": ai_data,
        "history": history,
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def get_report(report_id: str) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM reports WHERE id = ?", (report_id,)).fetchone()
    return serialize_report(row) if row else None


def list_reports(
    category: str | None = None,
    urgency: str | None = None,
    status: str | None = None,
    district: str | None = None,
    author_email: str | None = None,
    search: str | None = None,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if category and category != "all":
        clauses.append("category_key = ?")
        params.append(category)
    if urgency and urgency != "all":
        clauses.append("urgency = ?")
        params.append(urgency)
    if status and status != "all":
        clauses.append("status = ?")
        params.append(status)
    if district and district != "all":
        clauses.append("district = ?")
        params.append(district)
    if author_email:
        clauses.append("author_email = ?")
        params.append(author_email)
    if search:
        like = f"%{search.strip()}%"
        clauses.append("(title LIKE ? OR place LIKE ? OR district LIKE ? OR description LIKE ? OR id LIKE ?)")
        params.extend([like, like, like, like, like])

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = f"SELECT * FROM reports {where} ORDER BY created_at DESC"
    with get_conn() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [serialize_report(r) for r in rows]


def create_report(data: dict[str, Any]) -> dict[str, Any]:
    rid = data.get("id") or f"CM-{int(datetime.now().timestamp() * 1000) % 100000000:08d}"
    ts = now_iso()
    cat_key = data["category_key"]
    cat_name = CATEGORIES.get(cat_key, CATEGORIES["other"])["ru"]
    lat = data.get("lat")
    lng = data.get("lng")
    district = data.get("district") or infer_district(data.get("place", ""), lat, lng)
    title = (data.get("title") or "").strip() or f"{cat_name} — {data['place']}"
    photos = [p for p in (data.get("photos") or []) if p]
    if not photos and data.get("photo_url"):
        photos = [data["photo_url"]]
    primary_photo = photos[0] if photos else None
    history = [{"status": "Новое", "date": ts}]
    ai_json = json.dumps(data["ai"], ensure_ascii=False) if data.get("ai") else None

    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO reports (
                id, author_email, author_name, category_key, category_name,
                district, place, title, description, urgency, status, lat, lng,
                photo_path, photos_json, comments_json, rejection_reason, ai_json,
                status_history_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '[]', '', ?, ?, ?, ?)
            """,
            (
                rid,
                data["author_email"],
                data["author_name"],
                cat_key,
                cat_name,
                district,
                data["place"],
                title,
                data["description"],
                data["urgency"],
                "Новое",
                lat,
                lng,
                primary_photo,
                json.dumps(photos, ensure_ascii=False),
                ai_json,
                json.dumps(history, ensure_ascii=False),
                ts,
                ts,
            ),
        )
        row = conn.execute("SELECT * FROM reports WHERE id = ?", (rid,)).fetchone()
    return serialize_report(row)


def update_report_status(
    report_id: str,
    new_status: str,
    rejection_reason: str | None = None,
    comment: str | None = None,
    staff_name: str = "Сотрудник",
    staff_email: str = "",
) -> dict[str, Any] | None:
    if new_status not in STATUS_LIST:
        raise ValueError("Недопустимый статус обращения.")
    if new_status == "Отклонено" and not (rejection_reason or "").strip():
        raise ValueError("При отклонении обращения необходимо указать причину.")

    ts = now_iso()
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM reports WHERE id = ?", (report_id,)).fetchone()
        if not row:
            return None
        history = json.loads(row["status_history_json"] or "[]")
        comments = json.loads((row["comments_json"] if "comments_json" in row.keys() else "[]") or "[]")
        clean_reason = (rejection_reason or "").strip() if new_status == "Отклонено" else ""

        entry: dict[str, Any] = {"status": new_status, "date": ts, "by": staff_name}
        if clean_reason:
            entry["note"] = clean_reason
        elif comment and comment.strip():
            entry["note"] = comment.strip()
        history.append(entry)

        if comment and comment.strip():
            comments.append(
                {
                    "author_name": staff_name,
                    "author_email": staff_email,
                    "text": comment.strip(),
                    "created_at": ts,
                }
            )

        conn.execute(
            """
            UPDATE reports
            SET status = ?, rejection_reason = ?, comments_json = ?, status_history_json = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                new_status,
                clean_reason,
                json.dumps(comments, ensure_ascii=False),
                json.dumps(history, ensure_ascii=False),
                ts,
                report_id,
            ),
        )
        updated = conn.execute("SELECT * FROM reports WHERE id = ?", (report_id,)).fetchone()
    return serialize_report(updated)


def add_report_comment(
    report_id: str,
    text: str,
    staff_name: str,
    staff_email: str,
) -> dict[str, Any] | None:
    clean = text.strip()
    if not clean:
        raise ValueError("Комментарий не может быть пустым.")
    ts = now_iso()
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM reports WHERE id = ?", (report_id,)).fetchone()
        if not row:
            return None
        comments = json.loads((row["comments_json"] if "comments_json" in row.keys() else "[]") or "[]")
        comments.append(
            {
                "author_name": staff_name,
                "author_email": staff_email,
                "text": clean,
                "created_at": ts,
            }
        )
        conn.execute(
            "UPDATE reports SET comments_json = ?, updated_at = ? WHERE id = ?",
            (json.dumps(comments, ensure_ascii=False), ts, report_id),
        )
        updated = conn.execute("SELECT * FROM reports WHERE id = ?", (report_id,)).fetchone()
    return serialize_report(updated)


def compute_analytics() -> dict[str, Any]:
    reports = list_reports()
    total = len(reports)
    by_status = {s: 0 for s in STATUS_LIST}
    by_category = {k: 0 for k in CATEGORIES}
    by_urgency = {u: 0 for u in URGENCY_LEVELS}
    by_district: dict[str, int] = {d: 0 for d in ALMATY_DISTRICTS}
    by_date: dict[str, int] = {}

    for r in reports:
        st = r["status"] if r["status"] in by_status else "Новое"
        by_status[st] += 1

        ck = r["category_key"] if r["category_key"] in by_category else "other"
        by_category[ck] += 1

        urg = r["urgency"] if r["urgency"] in by_urgency else "medium"
        by_urgency[urg] += 1

        dist = r["district"] or "Алмалинский"
        by_district[dist] = by_district.get(dist, 0) + 1

        day = (r["created_at"] or "")[:10]
        if day:
            by_date[day] = by_date.get(day, 0) + 1

    resolved = by_status["Выполнено"]
    in_progress = by_status["Принято в работу"]
    in_progress_share = round((in_progress / total) * 100, 1) if total else 0.0
    resolved_share = round((resolved / total) * 100, 1) if total else 0.0

    sorted_dates = sorted(by_date.items())
    sorted_districts = sorted(by_district.items(), key=lambda x: x[1], reverse=True)

    return {
        "total": total,
        "resolved": resolved,
        "resolved_share": resolved_share,
        "in_progress": in_progress,
        "in_progress_share": in_progress_share,
        "new_count": by_status["Новое"],
        "under_review_count": by_status["На рассмотрении"],
        "rejected_count": by_status["Отклонено"],
        "urgent_open": sum(
            1 for r in reports if r["urgency"] in ("high", "critical") and r["status"] not in ("Выполнено", "Отклонено")
        ),
        "by_status": by_status,
        "by_category": [
            {"key": k, "label": CATEGORIES[k]["ru"], "count": by_category[k], "color": CATEGORIES[k]["color"]}
            for k in CATEGORIES
        ],
        "by_urgency": [
            {"key": u, "label": URGENCY_LEVELS[u]["ru"], "count": by_urgency[u]}
            for u in ("low", "medium", "high", "critical")
        ],
        "by_date": [{"date": d, "count": c} for d, c in sorted_dates],
        "by_district": [{"district": d, "count": c} for d, c in sorted_districts],
    }


def aggregate_area_data(
    district: str | None = None,
    center_lat: float | None = None,
    center_lng: float | None = None,
    radius_km: float = 2.0,
) -> dict[str, Any]:
    """Collect only factual DB records for a selected district or map circle."""
    all_reports = list_reports()
    if center_lat is not None and center_lng is not None:
        matched = []
        for r in all_reports:
            if r["lat"] is not None and r["lng"] is not None:
                if haversine_km(center_lat, center_lng, float(r["lat"]), float(r["lng"])) <= radius_km:
                    matched.append(r)
        area_label = f"Выбранная область ({center_lat:.4f}, {center_lng:.4f}, радиус {radius_km:.1f} км)"
    else:
        target = district or "Алмалинский"
        matched = [r for r in all_reports if r["district"] == target]
        area_label = f"{target} район, Алматы"

    by_category: dict[str, int] = {}
    by_urgency = {u: 0 for u in URGENCY_LEVELS}
    by_status = {s: 0 for s in STATUS_LIST}
    place_counts: dict[str, int] = {}

    for r in matched:
        cname = r["category_name"]
        by_category[cname] = by_category.get(cname, 0) + 1
        if r["urgency"] in by_urgency:
            by_urgency[r["urgency"]] += 1
        if r["status"] in by_status:
            by_status[r["status"]] += 1
        place_key = (r["place"] or "").strip()
        if place_key:
            place_counts[place_key] = place_counts.get(place_key, 0) + 1

    # Spatial proximity check for recurring hotspots (reports within 0.35 km of each other)
    hotspots: list[dict[str, Any]] = []
    used = set()
    for i, r1 in enumerate(matched):
        if i in used or r1["lat"] is None or r1["lng"] is None:
            continue
        cluster = [r1]
        for j, r2 in enumerate(matched):
            if j <= i or j in used or r2["lat"] is None or r2["lng"] is None:
                continue
            if haversine_km(float(r1["lat"]), float(r1["lng"]), float(r2["lat"]), float(r2["lng"])) <= 0.45:
                cluster.append(r2)
                used.add(j)
        if len(cluster) >= 2:
            hotspots.append(
                {
                    "area": r1["place"],
                    "count": len(cluster),
                    "categories": list({c["category_name"] for c in cluster}),
                }
            )

    greenery_reports = [r for r in matched if r["category_key"] == "lack_of_greenery"]
    infra_reports = [
        r for r in matched if r["category_key"] in ("road_damage", "broken_sidewalks", "infrastructure_damage", "street_lighting")
    ]

    return {
        "area_label": area_label,
        "total_reports": len(matched),
        "by_category": by_category,
        "by_urgency": by_urgency,
        "by_status": by_status,
        "high_and_critical_count": by_urgency["high"] + by_urgency["critical"],
        "recurring_places": [p for p, c in place_counts.items() if c > 1],
        "spatial_hotspots": hotspots,
        "greenery_reports_count": len(greenery_reports),
        "infrastructure_reports_count": len(infra_reports),
        "external_gis_connected": False,
        "data_limitations": [
            "Анализ опирается только на зарегистрированные обращения в базе данных CityMind.",
            "Официальные ГИС-слои зелёных насаждений и паспорта инженерной инфраструктуры не подключены.",
            "Отсутствие обращений в отдельных зонах не является доказательством отсутствия проблем.",
        ],
        "sample_reports": [
            {
                "id": r["id"],
                "category": r["category_name"],
                "place": r["place"],
                "urgency": r["urgency"],
                "status": r["status"],
                "description": r["description"][:180],
            }
            for r in matched[:15]
        ],
    }


def add_chat_message(session_key: str, role: str, content: str) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO chat_messages (session_key, role, content, created_at) VALUES (?, ?, ?, ?)",
            (session_key, role, content, now_iso()),
        )


def get_chat_history(session_key: str, limit: int = 30) -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT role, content, created_at FROM chat_messages WHERE session_key = ? ORDER BY id DESC LIMIT ?",
            (session_key, limit),
        ).fetchall()
    return [{"role": r["role"], "content": r["content"], "created_at": r["created_at"]} for r in reversed(rows)]


def clear_chat_history(session_key: str) -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM chat_messages WHERE session_key = ?", (session_key,))
