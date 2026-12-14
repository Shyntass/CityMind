"""Real AI API integration layer for CityMind 4.0 (Gemini & OpenAI-compatible)."""

from __future__ import annotations

import base64
import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from db import CATEGORIES, URGENCY_LEVELS


class AIError(Exception):
    """Structured AI integration error."""

    def __init__(self, code: str, message: str, status: int = 502) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def load_env_file(env_path: Path) -> None:
    """Load key=value pairs from .env if not already set in os.environ."""
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val


def get_ai_status() -> dict[str, Any]:
    provider = (os.environ.get("AI_PROVIDER") or "gemini").strip().lower()
    if provider == "openai":
        key = (os.environ.get("OPENAI_API_KEY") or "").strip()
        model = (os.environ.get("OPENAI_MODEL") or "gpt-4o-mini").strip()
        base_url = (os.environ.get("OPENAI_BASE_URL") or "https://api.openai.com/v1").strip()
        return {
            "provider": "openai",
            "model": model,
            "base_url": base_url,
            "configured": bool(key),
            "env_var": "OPENAI_API_KEY",
        }
    key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    model = (os.environ.get("GEMINI_MODEL") or "gemini-3.5-flash-lite").strip()
    return {
        "provider": "gemini",
        "model": model,
        "configured": bool(key),
        "env_var": "GEMINI_API_KEY",
    }


def _http_post_json(url: str, payload: dict[str, Any], headers: dict[str, str], timeout: int = 45) -> dict[str, Any]:
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw)
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")
        try:
            err_json = json.loads(err_body)
            msg = err_json.get("error", {}).get("message") or err_body
        except json.JSONDecodeError:
            msg = err_body or f"HTTP {exc.code}"
        raise AIError("AI_PROVIDER_ERROR", f"Ошибка AI API ({exc.code}): {msg}", status=502) from exc
    except urllib.error.URLError as exc:
        raise AIError("AI_NETWORK_ERROR", f"Не удалось подключиться к AI API: {exc.reason}", status=503) from exc
    except TimeoutError as exc:
        raise AIError("AI_TIMEOUT", "Превышено время ожидания ответа от AI API.", status=504) from exc


def _call_llm(
    system_prompt: str,
    messages: list[dict[str, Any]],
    image_data_url: str | None = None,
    json_mode: bool = False,
    max_tokens: int = 1000,
) -> str:
    status = get_ai_status()
    if not status["configured"]:
        raise AIError(
            "AI_NOT_CONFIGURED",
            f"AI API не настроен. Задайте переменную окружения {status['env_var']} в файле .env и перезапустите сервер.",
            status=503,
        )

    if status["provider"] == "openai":
        api_key = os.environ["OPENAI_API_KEY"].strip()
        oai_messages: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}]
        for idx, msg in enumerate(messages):
            role = "assistant" if msg["role"] == "assistant" else "user"
            if image_data_url and idx == len(messages) - 1 and role == "user":
                oai_messages.append(
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": msg["content"]},
                            {"type": "image_url", "image_url": {"url": image_data_url}},
                        ],
                    }
                )
            else:
                oai_messages.append({"role": role, "content": msg["content"]})

        payload: dict[str, Any] = {
            "model": status["model"],
            "messages": oai_messages,
            "temperature": 0.3,
            "max_tokens": max_tokens,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        url = f"{status['base_url'].rstrip('/')}/chat/completions"
        data = _http_post_json(
            url,
            payload,
            {"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
        )
        text = (data.get("choices") or [{}])[0].get("message", {}).get("content", "").strip()
        if not text:
            raise AIError("AI_EMPTY_RESPONSE", "AI вернул пустой ответ.", status=502)
        return text

    # Gemini API
    api_key = os.environ["GEMINI_API_KEY"].strip()
    contents: list[dict[str, Any]] = []
    for idx, msg in enumerate(messages):
        role = "model" if msg["role"] == "assistant" else "user"
        parts: list[dict[str, Any]] = [{"text": msg["content"]}]
        if image_data_url and idx == len(messages) - 1 and role == "user":
            match = re.match(r"^data:(image/(?:jpeg|png|webp));base64,([A-Za-z0-9+/=]+)$", image_data_url)
            if not match:
                raise AIError("INVALID_IMAGE", "Поддерживаются изображения JPG, PNG и WEBP.", status=400)
            parts.append({"inlineData": {"mimeType": match.group(1), "data": match.group(2)}})
        contents.append({"role": role, "parts": parts})

    gen_cfg: dict[str, Any] = {"temperature": 0.3, "maxOutputTokens": max_tokens}
    if json_mode:
        gen_cfg["responseMimeType"] = "application/json"

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{status['model']}:generateContent"
    data = _http_post_json(
        url,
        {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": contents,
            "generationConfig": gen_cfg,
        },
        {"Content-Type": "application/json", "x-goog-api-key": api_key},
    )
    parts_out = (data.get("candidates") or [{}])[0].get("content", {}).get("parts") or []
    text = "".join(p.get("text", "") for p in parts_out).strip()
    if not text:
        raise AIError("AI_EMPTY_RESPONSE", "Gemini вернул пустой ответ.", status=502)
    return text


def _parse_json_object(raw_text: str) -> dict[str, Any]:
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_text.strip(), flags=re.IGNORECASE)
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass
    match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
    if match:
        try:
            parsed = json.loads(match.group(0))
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass
    raise AIError("AI_PARSE_ERROR", "Не удалось разобрать структурированный JSON-ответ от ИИ.", status=502)


def analyze_urban_photo(
    image_bytes: bytes,
    mime_type: str,
    description: str = "",
    place: str = "",
    lang: str = "ru",
) -> dict[str, Any]:
    b64 = base64.b64encode(image_bytes).decode("ascii")
    data_url = f"data:{mime_type};base64,{b64}"

    cat_keys = ", ".join(CATEGORIES.keys())
    cat_desc = "\n".join(f"- {k}: {v['ru']}" for k, v in CATEGORIES.items())
    out_lang = "казахском" if lang == "kz" else "русском"

    system_prompt = (
        "Ты — экспертная система компьютерного зрения CityMind 4.0 для анализа городской среды Алматы. "
        "Отвечай строго в формате JSON без пояснений вне JSON. Пиши все текстовые поля на "
        f"{out_lang} языке."
    )
    user_prompt = f"""Проанализируй загруженную фотографию городской среды.

ПРАВИЛА:
1. Сначала проверь, относится ли изображение к городской среде (улица, двор, дорога, тротуар, освещение, мусор, парк, городская инфраструктура) и достаточно ли качество изображения для анализа (не слишком размыто, не темно, объект различим).
2. Если фото НЕ относится к городской среде (например, селфи, кот, документ, экран, мем, еда) ИЛИ качество слишком низкое, верни:
   - "is_valid_urban_issue": false
   - "invalid_reason": чёткое объяснение причины на {out_lang} языке
   - НЕ придумывай несуществующую проблему!
3. Если фото относится к городской среде и проблема различима, выбери ОДНУ категорию строго из списка:
{cat_desc}
4. Оцени уровень срочности ("urgency"): "low" (низкий), "medium" (средний), "high" (высокий), "critical" (критический).
   Учитывай НЕ ТОЛЬКО категорию, но и реальную серьёзность видимой ситуации (например, угроза безопасности пешеходов/водителей, перекрытие проезда, открытый люк, крупная свалка, полностью тёмный переход -> high или critical).
5. Верни строго JSON-объект со следующими полями:
{{
  "is_valid_urban_issue": boolean,
  "invalid_reason": string,
  "category": one of [{cat_keys}],
  "summary": string (краткое объективное описание проблемы по фото, 1-3 предложения),
  "urgency": "low" | "medium" | "high" | "critical",
  "urgency_reason": string (обоснование выбранной срочности с опорой на видимые признаки),
  "confidence": number (0..100 — уверенность модели в классификации),
  "recommended_actions": [string, ...] (2-4 конкретных рекомендуемых действия для устранения проблемы),
  "responsible_service": string (профильная городская служба Алматы)
}}

Дополнительный контекст от пользователя (проверяй глазами по фото, не доверяй слепо):
- Место: {place or "не указано"}
- Комментарий: {description or "не указан"}"""

    raw = _call_llm(
        system_prompt=system_prompt,
        messages=[{"role": "user", "content": user_prompt}],
        image_data_url=data_url,
        json_mode=True,
        max_tokens=900,
    )
    parsed = _parse_json_object(raw)

    is_valid = bool(parsed.get("is_valid_urban_issue", True))
    if not is_valid:
        return {
            "is_valid_urban_issue": False,
            "invalid_reason": str(
                parsed.get("invalid_reason")
                or "Изображение не относится к городской среде либо его качество недостаточно для достоверного анализа."
            ).strip(),
            "category": None,
            "category_label": None,
            "summary": "",
            "urgency": None,
            "urgency_label": None,
            "urgency_reason": "",
            "confidence": max(0, min(100, int(round(float(parsed.get("confidence") or 0))))),
            "recommended_actions": [],
            "responsible_service": "",
        }

    cat = str(parsed.get("category") or "other").strip()
    if cat not in CATEGORIES:
        cat = "other"

    urgency = str(parsed.get("urgency") or "medium").strip().lower()
    if urgency not in URGENCY_LEVELS:
        urgency = "medium"

    actions_raw = parsed.get("recommended_actions")
    actions = [str(a).strip() for a in actions_raw[:5] if str(a).strip()] if isinstance(actions_raw, list) else []

    confidence = parsed.get("confidence", 75)
    try:
        confidence_int = max(0, min(100, int(round(float(confidence)))))
    except (TypeError, ValueError):
        confidence_int = 75

    lang_key = "kz" if lang == "kz" else "ru"
    return {
        "is_valid_urban_issue": True,
        "invalid_reason": "",
        "category": cat,
        "category_label": CATEGORIES[cat][lang_key],
        "summary": str(parsed.get("summary") or "").strip(),
        "urgency": urgency,
        "urgency_label": URGENCY_LEVELS[urgency][lang_key],
        "urgency_reason": str(parsed.get("urgency_reason") or "").strip(),
        "confidence": confidence_int,
        "recommended_actions": actions,
        "responsible_service": str(parsed.get("responsible_service") or CATEGORIES[cat]["service"]).strip(),
    }


def chat_assistant(
    message: str,
    history: list[dict[str, str]],
    analytics_snapshot: dict[str, Any],
    recent_reports: list[dict[str, Any]],
    last_photo_analysis: dict[str, Any] | None = None,
) -> str:
    context_payload = {
        "total_reports": analytics_snapshot["total"],
        "by_status": analytics_snapshot["by_status"],
        "urgent_open": analytics_snapshot["urgent_open"],
        "by_category": [
            {"category": c["label"], "count": c["count"]}
            for c in analytics_snapshot["by_category"]
            if c["count"] > 0
        ],
        "by_district": [d for d in analytics_snapshot["by_district"] if d["count"] > 0],
        "recent_reports": [
            {
                "id": r["id"],
                "category": r["category_name"],
                "district": r["district"],
                "place": r["place"],
                "urgency": r["urgency"],
                "status": r["status"],
                "description": r["description"][:140],
            }
            for r in recent_reports[:12]
        ],
    }
    if last_photo_analysis:
        context_payload["last_photo_analysis"] = last_photo_analysis

    system_prompt = (
        "Ты — интеллектуальный AI-ассистент платформы CityMind 4.0 для анализа городской среды Алматы.\n"
        "Твои задачи: отвечать на вопросы о городских проблемах Алматы, объяснять результаты анализа фотографий, "
        "помогать правильно оформить жалобу, анализировать статистику обращений, отвечать про конкретные районы "
        "и предлагать решения экологических и инфраструктурных проблем.\n"
        "СТРОГИЕ ПРАВИЛА:\n"
        "1. Отвечай на языке пользователя (русский или казахский; если пользователь пишет на казахском — отвечай на казахском).\n"
        "2. Опирайся ТОЛЬКО на переданные реальные данные проекта ниже, когда говоришь о статистике, обращениях и районах. "
        "НИКОГДА не выдумывай статистику, числа, события или статусы заявок.\n"
        "3. Если данных по вопросу недостаточно, прямо сообщи об этом.\n"
        "4. Будь структурированным, конкретным и полезным.\n\n"
        f"АКТУАЛЬНЫЕ ДАННЫЕ БАЗЫ CITYMIND:\n{json.dumps(context_payload, ensure_ascii=False)}"
    )

    conv_messages = [{"role": m["role"], "content": m["content"]} for m in history[-10:]]
    conv_messages.append({"role": "user", "content": message})

    return _call_llm(system_prompt=system_prompt, messages=conv_messages, max_tokens=1000)


def analyze_district_ai(area_data: dict[str, Any], lang: str = "ru") -> dict[str, Any]:
    out_lang = "казахском" if lang == "kz" else "русском"
    system_prompt = (
        "Ты — городской аналитик ИИ платформы CityMind 4.0 (Алматы). "
        f"Верни строго JSON без пояснений вне JSON на {out_lang} языке."
    )
    user_prompt = f"""Сформируй аналитический отчёт по территории на основе ТОЛЬКО переданных данных из базы обращений.

СТРОГИЕ ПРАВИЛА:
1. НЕ выдавай отсутствие обращений за доказательство отсутствия проблем.
2. НЕ придумывай данные о зелёных зонах, парках или общественной инфраструктуре, если их нет в переданных данных.
3. Если данных мало или внешние ГИС-слои отсутствуют, прямо и честно укажи ограничения анализа.
4. Верни строго JSON:
{{
  "overall_assessment": string (общая оценка состояния территории с учётом объёма данных),
  "main_problems": [string, ...] (основные выявленные категории/проблемы),
  "problem_zones": [string, ...] (конкретные адреса или повторяющиеся зоны из данных, либо указание что повторяющихся зон не зафиксировано),
  "service_priorities": [string, ...] (приоритеты для городских служб),
  "recommendations": [string, ...] (реалистичные рекомендации по улучшению территории),
  "limitations": [string, ...] (прямое указание ограничений анализа и неполноты данных)
}}

ФАКТИЧЕСКИЕ ДАННЫЕ ТЕРРИТОРИИ:
{json.dumps(area_data, ensure_ascii=False)}"""

    raw = _call_llm(
        system_prompt=system_prompt,
        messages=[{"role": "user", "content": user_prompt}],
        json_mode=True,
        max_tokens=1100,
    )
    parsed = _parse_json_object(raw)

    def as_list(val: Any) -> list[str]:
        if isinstance(val, list):
            return [str(x).strip() for x in val if str(x).strip()]
        return []

    limitations = as_list(parsed.get("limitations"))
    if not limitations:
        limitations = area_data.get("data_limitations", [])

    return {
        "area_label": area_data["area_label"],
        "metrics": {
            "total_reports": area_data["total_reports"],
            "high_and_critical_count": area_data["high_and_critical_count"],
            "greenery_reports_count": area_data["greenery_reports_count"],
            "infrastructure_reports_count": area_data["infrastructure_reports_count"],
            "by_category": area_data["by_category"],
            "by_urgency": area_data["by_urgency"],
            "by_status": area_data["by_status"],
            "spatial_hotspots": area_data["spatial_hotspots"],
        },
        "overall_assessment": str(parsed.get("overall_assessment") or "").strip(),
        "main_problems": as_list(parsed.get("main_problems")),
        "problem_zones": as_list(parsed.get("problem_zones")),
        "service_priorities": as_list(parsed.get("service_priorities")),
        "recommendations": as_list(parsed.get("recommendations")),
        "limitations": limitations,
    }


def check_ai_connection() -> dict[str, Any]:
    status = get_ai_status()
    if not status["configured"]:
        return {
            "ok": False,
            **status,
            "message": f"Переменная {status['env_var']} не задана в .env.",
        }
    try:
        reply = _call_llm(
            system_prompt="Ответь одним коротким словом: OK",
            messages=[{"role": "user", "content": "Проверка соединения"}],
            max_tokens=20,
        )
        return {"ok": True, **status, "message": f"Подключение работает ({reply[:30]})."}
    except AIError as exc:
        return {"ok": False, **status, "message": exc.message}
