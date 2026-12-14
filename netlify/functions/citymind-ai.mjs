const MODEL = process.env.GEMINI_MODEL || "gemini-3.5-flash-lite";

const CATEGORIES = [
  "overflowing_bins",
  "illegal_dumps",
  "road_damage",
  "broken_sidewalks",
  "infrastructure_damage",
  "lack_of_greenery",
  "public_space_pollution",
  "street_lighting",
  "other",
];

const URGENCY = ["low", "medium", "high", "critical"];

function json(status, body) {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Cache-Control": "no-store",
    },
  });
}

function extractText(data) {
  return (data?.candidates?.[0]?.content?.parts || [])
    .map((part) => part.text || "")
    .join("")
    .trim();
}

async function callGemini(systemPrompt, parts, jsonMode = false) {
  const apiKey = process.env.GEMINI_API_KEY;
  if (!apiKey) throw new Error("Не задана переменная окружения GEMINI_API_KEY.");
  const generationConfig = { temperature: 0.3, maxOutputTokens: 1000 };
  if (jsonMode) generationConfig.responseMimeType = "application/json";

  const response = await fetch(
    `https://generativelanguage.googleapis.com/v1beta/models/${MODEL}:generateContent`,
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "x-goog-api-key": apiKey,
      },
      body: JSON.stringify({
        systemInstruction: { parts: [{ text: systemPrompt }] },
        contents: [{ role: "user", parts }],
        generationConfig,
      }),
    }
  );

  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const message = data?.error?.message || `Gemini API вернул HTTP ${response.status}`;
    throw new Error(message);
  }
  const text = extractText(data);
  if (!text) throw new Error("Gemini вернул пустой ответ.");
  return text;
}

export default async (request) => {
  if (request.method !== "POST") return json(405, { error: "Используйте POST." });

  try {
    const body = await request.json();
    const action = body.action;

    if (action === "chat") {
      const message = String(body.message || "").trim().slice(0, 3000);
      if (!message) return json(400, { error: "Введите вопрос." });
      const history = Array.isArray(body.history)
        ? body.history.slice(-10).map((item) => String(item).slice(0, 1200)).join("\n")
        : "";
      const text = await callGemini(
        "Ты — AI-ассистент CityMind 4.0 (Алматы). Отвечай на языке пользователя (RU/KZ). Не выдумывай статистику и события.",
        [{ text: [history, `Вопрос: ${message}`].filter(Boolean).join("\n\n") }]
      );
      return json(200, { text });
    }

    if (action === "analyzeImage") {
      const image = String(body.image || "");
      const match = image.match(/^data:(image\/(?:jpeg|png|webp));base64,([A-Za-z0-9+/=]+)$/);
      if (!match) return json(400, { error: "Поддерживаются JPG, PNG и WEBP." });
      if (match[2].length > 6_800_000) return json(413, { error: "Фото слишком большое (макс. 5 МБ)." });

      const description = String(body.description || "").slice(0, 1500);
      const place = String(body.place || "").slice(0, 300);
      const prompt = [
        "Проанализируй фото для CityMind 4.0 (Алматы).",
        "Если фото не относится к городской среде или плохого качества, верни is_valid_urban_issue=false и invalid_reason.",
        `Иначе верни JSON: is_valid_urban_issue (true), category (${CATEGORIES.join("|")}), summary, urgency (${URGENCY.join("|")}), urgency_reason, confidence (0-100), recommended_actions (массив), responsible_service.`,
        `Место: ${place || "не указано"}`,
        `Описание: ${description || "не указано"}`,
      ].join("\n");

      const text = await callGemini(
        "Ты экспертная система компьютерного зрения CityMind 4.0. Возвращай только JSON.",
        [{ text: prompt }, { inlineData: { mimeType: match[1], data: match[2] } }],
        true
      );

      const result = JSON.parse(text.replace(/^```json\s*|\s*```$/g, ""));
      if (result.is_valid_urban_issue !== false) {
        if (!CATEGORIES.includes(result.category)) result.category = "other";
        if (!URGENCY.includes(result.urgency)) result.urgency = "medium";
        result.confidence = Math.max(0, Math.min(100, Number(result.confidence) || 75));
        result.recommended_actions = Array.isArray(result.recommended_actions)
          ? result.recommended_actions.slice(0, 5).map(String)
          : [];
      }
      return json(200, { result });
    }

    return json(400, { error: "Неизвестное действие." });
  } catch (error) {
    return json(500, { error: error?.message || "Не удалось выполнить запрос ИИ." });
  }
};
