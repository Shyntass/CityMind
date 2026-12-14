/* CityMind 4.0 — Role-aware Smart City platform frontend */

(() => {
  const $ = (id) => document.getElementById(id);

  const state = {
    user: null,
    authMode: "login",
    lang: localStorage.getItem("citymind_lang") || "ru",
    defaultDistrict: localStorage.getItem("citymind_default_district") || "Алмалинский",
    meta: null,
    reports: [],
    analytics: null,
    currentPage: "overview",
    selectedPhotos: [], // [{ name, size, dataUrl, uploadedUrl }]
    lastPhotoAnalysis: null,
    pickedCoords: null,
    pickerMap: null,
    pickerMarker: null,
    mainMap: null,
    markersLayer: null,
    heatLayer: null,
    areaCircle: null,
    mapMode: "markers",
    areaPickActive: false,
    addFromMapMode: false,
    customArea: null,
    charts: {},
    activeStaffReportId: null,
    lightboxPhotos: [],
    lightboxIndex: 0,
    lightboxZoomed: false,
    chatSessionId: localStorage.getItem("citymind_chat_sid") || ("sid_" + Math.random().toString(36).slice(2, 12)),
  };
  localStorage.setItem("citymind_chat_sid", state.chatSessionId);

  const I18N = {
    ru: {
      auth_kicker: "УМНЫЙ ГОРОД · ИИ-ПЛАТФОРМА АЛМАТЫ",
      auth_hero_title: "Давайте сделаем Алматы лучше.",
      auth_hero_sub: "Единая интеллектуальная платформа городских обращений Алматы: интерактивная карта проблем, живая аналитика, подача заявок с фото и кабинет городских служб.",
      auth_pt1: "Карта и аналитика",
      auth_pt2: "Обращения с фото",
      auth_pt3: "Кабинет служб",
      nav_label: "РАЗДЕЛЫ ПЛАТФОРМЫ",
      welcome_title: "Интеллектуальный мониторинг городской среды Алматы",
      welcome_submit_btn: "Подать обращение",
      welcome_staff_btn: "Кабинет сотрудника",
      nav: {
        overview: "Главная панель",
        "jump-map": "Интерактивная карта",
        "jump-analytics": "Аналитика",
        "submit-report": "Подать обращение",
        "my-reports": "Мои обращения",
        "staff-cabinet": "Кабинет сотрудника",
        assistant: "AI-ассистент",
        settings: "Настройки",
      },
    },
    kz: {
      auth_kicker: "АҚЫЛДЫ ҚАЛА · АЛМАТЫ ЖИ-ПЛАТФОРМАСЫ",
      auth_hero_title: "Алматыны бірге жақсартайық.",
      auth_hero_sub: "Алматы қалалық өтініштерінің бірыңғай платформасы: интерактивті карта, нақты аналитика, фотосы бар өтініштер және қызметтер кабинеті.",
      auth_pt1: "Карта және аналитика",
      auth_pt2: "Фото өтініштер",
      auth_pt3: "Қызмет кабинеті",
      nav_label: "ПЛАТФОРМА БӨЛІМДЕРІ",
      welcome_title: "Алматы қалалық ортасының зияткерлік мониторингі",
      welcome_submit_btn: "Өтініш беру",
      welcome_staff_btn: "Қызметкер кабинеті",
      nav: {
        overview: "Басты панель",
        "jump-map": "Интерактивті карта",
        "jump-analytics": "Аналитика",
        "submit-report": "Өтініш беру",
        "my-reports": "Менің өтініштерім",
        "staff-cabinet": "Қызметкер кабинеті",
        assistant: "ЖИ-көмекші",
        settings: "Баптаулар",
      },
    },
  };

  function roleType() {
    if (!state.user) return "guest";
    return state.user.account_type || "guest";
  }

  function getNavItemsForRole() {
    const r = roleType();
    if (r === "staff") {
      return [
        ["overview", "▦", null],
        ["jump-map", "⌖", "overview-map-anchor"],
        ["jump-analytics", "▥", "overview-analytics-anchor"],
        ["staff-cabinet", "◈", null],
        ["assistant", "✦", null],
        ["settings", "⚙", null],
      ];
    }
    if (r === "resident") {
      return [
        ["overview", "▦", null],
        ["jump-map", "⌖", "overview-map-anchor"],
        ["jump-analytics", "▥", "overview-analytics-anchor"],
        ["submit-report", "＋", null],
        ["my-reports", "▤", null],
        ["assistant", "✦", null],
        ["settings", "⚙", null],
      ];
    }
    // Guest: ONLY Interactive Map and Analytics (on Главная панель)
    return [
      ["overview", "▦", null],
      ["jump-map", "⌖", "overview-map-anchor"],
      ["jump-analytics", "▥", "overview-analytics-anchor"],
    ];
  }

  function escapeHTML(val) {
    return String(val ?? "").replace(/[&<>"']/g, (ch) => ({
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#39;",
    }[ch]));
  }

  function showToast(msg, ms = 4500) {
    const t = $("toast");
    t.textContent = msg;
    t.style.display = "block";
    clearTimeout(t._tm);
    t._tm = setTimeout(() => { t.style.display = "none"; }, ms);
  }

  async function api(url, options = {}) {
    const opts = {
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
      ...options,
    };
    const res = await fetch(url, opts);
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      const err = new Error(data.error || `HTTP ${res.status}`);
      err.status = res.status;
      err.code = data.code;
      throw err;
    }
    return data;
  }

  function promptAuth(reason) {
    $("auth-prompt-text").textContent = reason || "Это действие доступно только авторизованным пользователям.";
    $("auth-prompt-modal").classList.remove("hidden");
  }

  function returnToAuthScreen() {
    $("auth-prompt-modal").classList.add("hidden");
    state.user = null;
    location.hash = "";
    $("dashboard").classList.add("hidden");
    $("auth").classList.remove("hidden");
  }

  function setLanguage(lang) {
    state.lang = lang === "kz" ? "kz" : "ru";
    localStorage.setItem("citymind_lang", state.lang);
    document.documentElement.lang = state.lang === "kz" ? "kk" : "ru";

    document.querySelectorAll(".lang-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.lang === state.lang);
    });

    const dict = I18N[state.lang];
    document.querySelectorAll("[data-i18n]").forEach((el) => {
      const key = el.dataset.i18n;
      if (dict[key]) el.textContent = dict[key];
    });

    if (state.authMode === "login") {
      $("auth-title").textContent = state.lang === "kz" ? "Қош келдіңіз!" : "Добро пожаловать!";
      $("auth-sub").textContent = state.lang === "kz"
        ? "CityMind платформасымен жұмыс істеу үшін жүйеге кіріңіз."
        : "Войдите в аккаунт или создайте новый, чтобы работать с платформой CityMind.";
      $("auth-submit").textContent = state.lang === "kz" ? "CityMind жүйесіне кіру" : "Войти в CityMind";
      $("login-tab").textContent = state.lang === "kz" ? "Кіру" : "Вход";
      $("register-tab").textContent = state.lang === "kz" ? "Тіркелу" : "Регистрация";
    } else {
      $("auth-title").textContent = state.lang === "kz" ? "Тіркелу" : "Создать аккаунт";
      $("auth-sub").textContent = state.lang === "kz"
        ? "Алматы қаласының ортасын жақсартуға қосылыңыз."
        : "Зарегистрируйтесь, чтобы отправлять обращения и отслеживать решения.";
      $("auth-submit").textContent = state.lang === "kz" ? "Аккаунт құру" : "Создать аккаунт";
    }

    buildNav();
    populateSelects();
    updatePageTitle();
    if (state.user) {
      renderOverview();
      renderAnalyticsCharts();
      renderMyReports();
      renderStaffCabinet();
      if (state.mainMap) renderMainMap();
    }
  }

  // ===== AUTH =====
  function setAuthMode(mode) {
    state.authMode = mode;
    $("login-tab").classList.toggle("active", mode === "login");
    $("register-tab").classList.toggle("active", mode === "register");
    $("name-field").classList.toggle("hidden", mode === "login");
    $("auth-err").classList.add("hidden");
    setLanguage(state.lang);
  }

  function showAuthError(msg) {
    const el = $("auth-err");
    el.textContent = msg;
    el.classList.toggle("hidden", !msg);
  }

  async function loginWith(email, password) {
    showAuthError("");
    const data = await api("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    });
    await enterDashboard(data.user);
  }

  async function enterDashboard(user) {
    state.user = user;
    $("auth").classList.add("hidden");
    $("dashboard").classList.remove("hidden");

    const r = roleType();
    const name = user.name || (user.email ? user.email.split("@")[0] : "Гость");
    $("user-name").textContent = name;
    $("user-role").textContent = user.role || "Гость";
    $("avatar").textContent = name[0].toUpperCase();
    $("set-name").value = r === "guest" ? "" : name;
    $("logout").textContent = r === "guest" ? "Войти ↗" : "Выйти ↗";

    // Role-specific single primary button on overview welcome banner
    $("welcome-btns").classList.toggle("hidden", r === "guest");
    $("welcome-submit-btn").classList.toggle("hidden", r !== "resident");
    $("welcome-staff-btn").classList.toggle("hidden", r !== "staff");
    $("add-from-map-btn").classList.toggle("hidden", r !== "resident");

    buildNav();
    await refreshAllData();
    if (r !== "guest") await loadChatHistory();
    routeFromHash();
  }

  // ===== NAVIGATION =====
  function buildNav() {
    const dict = I18N[state.lang].nav;
    const items = getNavItemsForRole();

    $("main-nav").innerHTML = items.map(([id, icon, scrollTarget]) => {
      const label = dict[id] || id;
      const active = state.currentPage === id ? "active" : "";
      return `<a href="#${id}" data-nav-id="${id}" data-scroll-target="${scrollTarget || ""}" class="${active}">${icon} &nbsp; ${escapeHTML(label)}</a>`;
    }).join("");

    $("mobile-nav").innerHTML = items.map(([id, icon, scrollTarget]) => {
      const label = dict[id] || id;
      const active = state.currentPage === id ? "active" : "";
      return `<a href="#${id}" data-nav-id="${id}" data-scroll-target="${scrollTarget || ""}" class="${active}">${icon} ${escapeHTML(label.split(" ")[0])}</a>`;
    }).join("");

    document.querySelectorAll("[data-nav-id]").forEach((a) => {
      a.onclick = (e) => {
        e.preventDefault();
        const navId = a.dataset.navId;
        const scrollTarget = a.dataset.scrollTarget;
        if (scrollTarget) {
          goToPage("overview");
          setTimeout(() => {
            const targetEl = $(scrollTarget);
            if (targetEl) targetEl.scrollIntoView({ behavior: "smooth", block: "start" });
          }, 80);
        } else {
          goToPage(navId);
        }
      };
    });
  }

  function updatePageTitle() {
    const dict = I18N[state.lang].nav;
    $("page-title").textContent = dict[state.currentPage] || "CityMind 4.0";
    const r = roleType();
    $("page-eyebrow").textContent = r === "staff"
      ? "STAFF CABINET · ALMATY SERVICES"
      : r === "resident"
        ? "SMART CITY ALMATY · CITIZEN"
        : "GUEST VIEW · MAP & ANALYTICS";
  }

  function goToPage(pageId) {
    const r = roleType();

    // Strict role guards
    if (r === "guest" && pageId !== "overview") {
      promptAuth("Гостю доступны только интерактивная карта и аналитика. Войдите или зарегистрируйтесь для доступа к остальным разделам.");
      pageId = "overview";
    } else if (r === "resident" && pageId === "staff-cabinet") {
      showToast("Кабинет сотрудника недоступен для аккаунта жителя.");
      pageId = "overview";
    } else if (r === "staff" && (pageId === "submit-report" || pageId === "my-reports")) {
      showToast("Для сотрудника подача пользовательских обращений отключена. Используйте «Кабинет сотрудника».");
      pageId = "staff-cabinet";
    }

    if (!document.getElementById(`page-${pageId}`)) pageId = "overview";
    state.currentPage = pageId;
    location.hash = pageId;

    document.querySelectorAll(".page").forEach((p) => p.classList.remove("on"));
    $(`page-${pageId}`).classList.add("on");
    document.querySelectorAll("[data-nav-id]").forEach((a) => {
      a.classList.toggle("active", a.dataset.navId === pageId);
    });
    updatePageTitle();

    if (pageId === "overview") {
      setTimeout(() => {
        initMainMap();
        if (state.mainMap) state.mainMap.invalidateSize();
        renderMainMap();
        renderAnalyticsCharts();
      }, 60);
    }
    if (pageId === "submit-report") {
      setTimeout(() => {
        initPickerMap();
        if (state.pickerMap) state.pickerMap.invalidateSize();
      }, 60);
    }
    if (pageId === "staff-cabinet") {
      renderStaffCabinet();
    }
    if (pageId === "my-reports") {
      renderMyReports();
    }
  }

  function routeFromHash() {
    const h = location.hash.replace("#", "").trim();
    goToPage(h || "overview");
  }

  // ===== METADATA & DATA REFRESH =====
  async function loadMeta() {
    state.meta = await api("/api/meta");
    updateAIStatusUI(state.meta.ai);
    populateSelects();
  }

  function updateAIStatusUI(ai) {
    if (!ai) return;
    const badge = $("side-ai-status");
    if (ai.configured) {
      badge.textContent = `● AI активен (${ai.provider}: ${ai.model})`;
      badge.style.color = "#89f0c8";
    } else {
      badge.textContent = `○ AI не настроен (${ai.env_var})`;
      badge.style.color = "#fcd37a";
    }
    $("ai-config-box").innerHTML = ai.configured
      ? `<b>Статус:</b> <span style="color:#159b70">Настроен и готов к работе</span><br><b>Провайдер:</b> ${escapeHTML(ai.provider)}<br><b>Модель:</b> ${escapeHTML(ai.model)}<br><b>Переменная ключа:</b> <code>${escapeHTML(ai.env_var)}</code> (задана на сервере)`
      : `<b>Статус:</b> <span style="color:#c93732">API-ключ не задан</span><br><b>Ожидаемый провайдер:</b> ${escapeHTML(ai.provider)} (${escapeHTML(ai.model)})<br><b>Требуется переменная:</b> <code>${escapeHTML(ai.env_var)}</code> в файле <code>.env</code>`;
  }

  function populateSelects() {
    if (!state.meta) return;
    const langKey = state.lang === "kz" ? "kz" : "ru";
    const { categories, urgency_levels, statuses, districts } = state.meta;

    const repCat = $("rep-category");
    const prevCat = repCat.value;
    repCat.innerHTML = `<option value="">Выберите категорию</option>` +
      Object.entries(categories).map(([k, v]) => `<option value="${k}">${escapeHTML(v[langKey])}</option>`).join("");
    if (prevCat) repCat.value = prevCat;

    const repUrg = $("rep-urgency");
    const prevUrg = repUrg.value || "medium";
    repUrg.innerHTML = Object.entries(urgency_levels)
      .map(([k, v]) => `<option value="${k}">${escapeHTML(v[langKey])}</option>`).join("");
    repUrg.value = prevUrg;

    const districtOpts = Object.keys(districts)
      .map((d) => `<option value="${escapeHTML(d)}">${escapeHTML(d)}</option>`).join("");
    $("rep-district").innerHTML = districtOpts;
    $("rep-district").value = state.defaultDistrict;
    $("ai-district-select").innerHTML = districtOpts;
    $("ai-district-select").value = state.defaultDistrict;
    $("set-default-district").innerHTML = districtOpts;
    $("set-default-district").value = state.defaultDistrict;

    $("filter-category").innerHTML = `<option value="all">Все категории</option>` +
      Object.entries(categories).map(([k, v]) => `<option value="${k}">${escapeHTML(v[langKey])}</option>`).join("");
    $("filter-urgency").innerHTML = `<option value="all">Любая срочность</option>` +
      Object.entries(urgency_levels).map(([k, v]) => `<option value="${k}">${escapeHTML(v[langKey])}</option>`).join("");
    $("filter-status").innerHTML = `<option value="all">Все статусы</option>` +
      statuses.map((s) => `<option value="${escapeHTML(s)}">${escapeHTML(s)}</option>`).join("");
    $("filter-district").innerHTML = `<option value="all">Все районы Алматы</option>` + districtOpts;

    const statusAllOpts = `<option value="all">Все статусы</option>` +
      statuses.map((s) => `<option value="${escapeHTML(s)}">${escapeHTML(s)}</option>`).join("");
    $("my-status-filter").innerHTML = statusAllOpts;
    $("staff-status-filter").innerHTML = statusAllOpts;
    $("staff-urgency-filter").innerHTML = `<option value="all">Любая срочность</option>` +
      Object.entries(urgency_levels).map(([k, v]) => `<option value="${k}">${escapeHTML(v[langKey])}</option>`).join("");
    $("modal-status-select").innerHTML = statuses
      .map((s) => `<option value="${escapeHTML(s)}">${escapeHTML(s)}</option>`).join("");

    $("map-legend").innerHTML = Object.entries(categories).map(([, v]) =>
      `<span><i class="dot" style="background:${v.color}"></i>${escapeHTML(v[langKey])}</span>`
    ).join("");
  }

  async function refreshAllData() {
    const [repRes, anRes] = await Promise.all([
      api("/api/reports"),
      api("/api/analytics"),
    ]);
    state.reports = repRes.reports || [];
    state.analytics = anRes;

    renderOverview();
    renderMyReports();
    renderStaffCabinet();
    if (state.mainMap) renderMainMap();
    if (state.currentPage === "overview") renderAnalyticsCharts();
  }

  function urgencyLabel(key) {
    const langKey = state.lang === "kz" ? "kz" : "ru";
    return state.meta?.urgency_levels?.[key]?.[langKey] || key;
  }

  function categoryColor(key) {
    return state.meta?.categories?.[key]?.color || "#2868e8";
  }

  // ===== OVERVIEW (WITH EMBEDDED MAP + ANALYTICS) =====
  function renderOverview() {
    const a = state.analytics;
    if (!a) return;
    $("kpi-total").textContent = a.total;
    $("kpi-resolved").textContent = a.resolved;
    $("kpi-resolved-share").textContent = `${a.resolved_share}% от общего числа`;
    $("kpi-progress").textContent = a.in_progress;
    $("kpi-progress-share").textContent = `${a.in_progress_share}% в активной обработке`;
    $("kpi-urgent").textContent = a.urgent_open;

    const recent = state.reports.slice(0, 5);
    $("overview-recent").innerHTML = recent.length
      ? recent.map((r) => `
          <div class="report-card ${r.photo_url ? "" : "no-photo"}">
            ${r.photo_url ? `<img class="report-thumb" src="${escapeHTML(r.photo_url)}" alt="Фото">` : ""}
            <div>
              <div class="report-card-top">
                <div>
                  <b>${escapeHTML(r.title)}</b>
                  <div style="margin-top:4px;display:flex;gap:5px;flex-wrap:wrap">
                    <span class="badge badge-cat">${escapeHTML(r.category_name)}</span>
                    <span class="badge badge-urg-${escapeHTML(r.urgency)}">${escapeHTML(urgencyLabel(r.urgency))}</span>
                  </div>
                </div>
                <span class="badge badge-status">${escapeHTML(r.status)}</span>
              </div>
              <small class="muted-copy">${escapeHTML(r.district)} · ${escapeHTML(r.place)}</small>
              <p>${escapeHTML(r.description)}</p>
              <small class="muted-copy">${escapeHTML(r.id)} · ${escapeHTML(r.created_at.slice(0, 16).replace("T", " "))}</small>
            </div>
          </div>
        `).join("")
      : `<p class="muted-copy">Пока нет обращений.</p>`;
  }

  // ===== INTERACTIVE MAP + DISTRICT AI (ON OVERVIEW) =====
  function initMainMap() {
    if (state.mainMap || !window.L) return;
    state.mainMap = L.map("main-map", { scrollWheelZoom: true }).setView([43.2389, 76.915], 12);
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19,
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a>',
    }).addTo(state.mainMap);

    state.mainMap.on("click", (e) => {
      if (state.areaPickActive) {
        state.areaPickActive = false;
        $("pick-area-btn").classList.remove("active");
        const radiusKm = Number($("area-radius-select").value) || 2;
        state.customArea = { lat: e.latlng.lat, lng: e.latlng.lng, radiusKm };
        if (state.areaCircle) state.mainMap.removeLayer(state.areaCircle);
        state.areaCircle = L.circle([e.latlng.lat, e.latlng.lng], {
          radius: radiusKm * 1000,
          color: "#2868e8",
          fillColor: "#2868e8",
          fillOpacity: 0.14,
          weight: 2,
        }).addTo(state.mainMap);
        $("area-mode-hint").textContent = `Выбрана область на карте (${e.latlng.lat.toFixed(4)}, ${e.latlng.lng.toFixed(4)}, радиус ${radiusKm} км).`;
        return;
      }

      if (state.addFromMapMode) {
        state.addFromMapMode = false;
        $("add-from-map-btn").textContent = "＋ Добавить обращение с карты";
        if (roleType() === "guest") {
          promptAuth("Чтобы подать обращение с карты, войдите в аккаунт жителя.");
          return;
        }
        if (roleType() === "staff") {
          showToast("Сотрудники не подают пользовательские обращения.");
          return;
        }
        goToPage("submit-report");
        setTimeout(() => {
          initPickerMap();
          setPickedCoords(e.latlng.lat, e.latlng.lng);
        }, 120);
        showToast("Координаты выбраны! Заполните заголовок и описание.");
      }
    });
  }

  function getFilteredMapReports() {
    const cat = $("filter-category").value || "all";
    const urg = $("filter-urgency").value || "all";
    const st = $("filter-status").value || "all";
    const dist = $("filter-district").value || "all";
    const q = ($("map-search-input").value || "").trim().toLowerCase();

    return state.reports.filter((r) => {
      if (cat !== "all" && r.category_key !== cat) return false;
      if (urg !== "all" && r.urgency !== urg) return false;
      if (st !== "all" && r.status !== st) return false;
      if (dist !== "all" && r.district !== dist) return false;
      if (q) {
        const hay = `${r.title} ${r.place} ${r.district} ${r.description} ${r.category_name} ${r.id}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return Number.isFinite(Number(r.lat)) && Number.isFinite(Number(r.lng));
    });
  }

  function renderMainMap() {
    if (!state.mainMap) return;
    if (state.markersLayer) {
      try { state.mainMap.removeLayer(state.markersLayer); } catch {}
      state.markersLayer = null;
    }
    if (state.heatLayer) {
      try { state.mainMap.removeLayer(state.heatLayer); } catch {}
      state.heatLayer = null;
    }

    const filtered = getFilteredMapReports();
    $("map-status-line").textContent = `Показано обращений на карте: ${filtered.length} из ${state.reports.length}`;

    if (state.mapMode === "heat" && window.L && typeof L.heatLayer === "function") {
      const heatPts = filtered.map((r) => {
        const w = state.meta?.urgency_levels?.[r.urgency]?.weight || 0.65;
        return [Number(r.lat), Number(r.lng), w];
      });
      state.heatLayer = L.heatLayer(heatPts, {
        radius: 36,
        blur: 20,
        maxZoom: 17,
        minOpacity: 0.45,
        gradient: { 0.2: "#23b7c8", 0.5: "#e6a33b", 0.75: "#e65b57", 1.0: "#b91c1c" },
      }).addTo(state.mainMap);
      return;
    }

    state.markersLayer = window.L.markerClusterGroup
      ? L.markerClusterGroup({ showCoverageOnHover: false, maxClusterRadius: 45, spiderfyOnMaxZoom: true })
      : L.layerGroup();

    filtered.forEach((r) => {
      const fill = categoryColor(r.category_key);
      const borderCol = r.urgency === "critical" ? "#b91c1c" : r.urgency === "high" ? "#e65b57" : "#ffffff";
      const radius = r.urgency === "critical" ? 11 : r.urgency === "high" ? 10 : r.urgency === "medium" ? 8 : 7;

      const marker = L.circleMarker([Number(r.lat), Number(r.lng)], {
        radius,
        color: borderCol,
        weight: r.urgency === "critical" || r.urgency === "high" ? 3 : 2,
        fillColor: fill,
        fillOpacity: 0.92,
      });

      const photoHtml = r.photo_url
        ? `<img src="${escapeHTML(r.photo_url)}" alt="Фото проблемы" style="width:100%;max-height:130px;object-fit:cover;border-radius:8px;margin:6px 0">`
        : "";
      const popupHtml = `
        <div style="min-width:210px;max-width:260px">
          <b>${escapeHTML(r.title)}</b><br>
          <small>${escapeHTML(r.id)} · ${escapeHTML(r.category_name)}</small><br>
          <span style="color:${borderCol === "#ffffff" ? "#364761" : borderCol};font-weight:700">Срочность: ${escapeHTML(urgencyLabel(r.urgency))}</span> · Статус: <b>${escapeHTML(r.status)}</b><br>
          <small>${escapeHTML(r.district)} · ${escapeHTML(r.place)}</small>
          ${photoHtml}
          <div style="margin-top:5px">${escapeHTML(r.description)}</div>
        </div>
      `;
      marker.bindPopup(popupHtml);
      state.markersLayer.addLayer(marker);
    });

    state.markersLayer.addTo(state.mainMap);
  }

  async function runDistrictAI() {
    $("district-ai-error").classList.add("hidden");
    $("district-ai-output").classList.add("hidden");
    $("district-ai-loading").classList.remove("hidden");
    $("run-district-ai-btn").disabled = true;

    const payload = { lang: state.lang };
    if (state.customArea) {
      payload.lat = state.customArea.lat;
      payload.lng = state.customArea.lng;
      payload.radius_km = Number($("area-radius-select").value) || state.customArea.radiusKm;
    } else {
      payload.district = $("ai-district-select").value;
    }

    try {
      const data = await api("/api/ai/district-analysis", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      const a = data.analysis;
      const m = a.metrics;
      const out = $("district-ai-output");
      out.classList.remove("hidden");
      out.innerHTML = `
        <h4>${escapeHTML(a.area_label)}</h4>
        <div class="district-metrics">
          <div class="district-metric"><span>Всего обращений</span><b>${m.total_reports}</b></div>
          <div class="district-metric"><span>Высокая и крит. срочность</span><b>${m.high_and_critical_count}</b></div>
          <div class="district-metric"><span>По зелёным зонам</span><b>${m.greenery_reports_count}</b></div>
          <div class="district-metric"><span>По инфраструктуре</span><b>${m.infrastructure_reports_count}</b></div>
        </div>
        <h4>Общая оценка</h4>
        <p>${escapeHTML(a.overall_assessment)}</p>
        <h4>Основные проблемы</h4>
        <ul>${(a.main_problems || []).map((x) => `<li>${escapeHTML(x)}</li>`).join("") || "<li>Не выявлено достаточно обращений</li>"}</ul>
        <h4>Проблемные зоны</h4>
        <ul>${(a.problem_zones || []).map((x) => `<li>${escapeHTML(x)}</li>`).join("") || "<li>Повторяющиеся зоны не зафиксированы</li>"}</ul>
        <h4>Приоритеты для городских служб</h4>
        <ul>${(a.service_priorities || []).map((x) => `<li>${escapeHTML(x)}</li>`).join("")}</ul>
        <h4>Рекомендации</h4>
        <ul>${(a.recommendations || []).map((x) => `<li>${escapeHTML(x)}</li>`).join("")}</ul>
        <div class="limitations-box">
          <b>Ограничения анализа:</b>
          <ul>${(a.limitations || []).map((x) => `<li>${escapeHTML(x)}</li>`).join("")}</ul>
        </div>
      `;
    } catch (err) {
      $("district-ai-error").textContent = err.message;
      $("district-ai-error").classList.remove("hidden");
    } finally {
      $("district-ai-loading").classList.add("hidden");
      $("run-district-ai-btn").disabled = false;
    }
  }

  // ===== ANALYTICS (ON OVERVIEW) =====
  function destroyChart(key) {
    if (state.charts[key]) {
      state.charts[key].destroy();
      delete state.charts[key];
    }
  }

  function renderAnalyticsCharts() {
    const a = state.analytics;
    if (!a || !window.Chart) return;

    destroyChart("categories");
    state.charts.categories = new Chart($("chart-categories"), {
      type: "bar",
      data: {
        labels: a.by_category.map((c) => c.label),
        datasets: [{
          label: "Обращений",
          data: a.by_category.map((c) => c.count),
          backgroundColor: a.by_category.map((c) => c.color),
          borderRadius: 6,
        }],
      },
      options: {
        indexAxis: "y",
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: { x: { beginAtZero: true, ticks: { precision: 0 } } },
      },
    });

    destroyChart("urgency");
    state.charts.urgency = new Chart($("chart-urgency"), {
      type: "doughnut",
      data: {
        labels: a.by_urgency.map((u) => u.label),
        datasets: [{
          data: a.by_urgency.map((u) => u.count),
          backgroundColor: ["#159b70", "#e6a33b", "#e65b57", "#b91c1c"],
        }],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { position: "bottom" } },
      },
    });

    destroyChart("dates");
    state.charts.dates = new Chart($("chart-dates"), {
      type: "line",
      data: {
        labels: a.by_date.map((d) => d.date),
        datasets: [{
          label: "Заявок за день",
          data: a.by_date.map((d) => d.count),
          borderColor: "#2868e8",
          backgroundColor: "#2868e822",
          fill: true,
          tension: 0.25,
        }],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: { y: { beginAtZero: true, ticks: { precision: 0 } } },
      },
    });

    destroyChart("districts");
    state.charts.districts = new Chart($("chart-districts"), {
      type: "bar",
      data: {
        labels: a.by_district.map((d) => d.district),
        datasets: [{
          label: "Обращений",
          data: a.by_district.map((d) => d.count),
          backgroundColor: "#23b7c8",
          borderRadius: 6,
        }],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: { y: { beginAtZero: true, ticks: { precision: 0 } } },
      },
    });
  }

  // ===== SUBMIT REPORT («ПОДАТЬ ОБРАЩЕНИЕ» + MULTI-PHOTO + OPTIONAL AI) =====
  function setFlowStep(n) {
    document.querySelectorAll("#flow-steps span").forEach((el, idx) => {
      el.classList.toggle("on", idx < n);
    });
  }

  function initPickerMap() {
    if (state.pickerMap || !window.L) return;
    const center = state.meta?.districts?.[state.defaultDistrict] || { lat: 43.2389, lng: 76.928 };
    state.pickerMap = L.map("picker-map").setView([center.lat, center.lng], 12);
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19,
      attribution: "&copy; OpenStreetMap",
    }).addTo(state.pickerMap);

    state.pickerMap.on("click", (e) => {
      setPickedCoords(e.latlng.lat, e.latlng.lng);
      setFlowStep(3);
    });
  }

  function setPickedCoords(lat, lng) {
    state.pickedCoords = { lat: Number(lat), lng: Number(lng) };
    if (state.pickerMap) {
      if (state.pickerMarker) {
        state.pickerMarker.setLatLng([lat, lng]);
      } else {
        state.pickerMarker = L.marker([lat, lng]).addTo(state.pickerMap);
      }
      state.pickerMap.setView([lat, lng], Math.max(state.pickerMap.getZoom(), 14));
    }
    $("picker-coords-label").textContent = `Выбраны координаты: ${lat.toFixed(5)}, ${lng.toFixed(5)}`;
  }

  async function geocodeAlmaty(query) {
    const url = "https://nominatim.openstreetmap.org/search?format=jsonv2&limit=1&q=" +
      encodeURIComponent(`${query}, Алматы, Казахстан`);
    const res = await fetch(url, { headers: { "Accept-Language": "ru" } });
    if (!res.ok) throw new Error("Не удалось выполнить поиск адреса.");
    const data = await res.json();
    if (!data.length) throw new Error("Адрес в Алматы не найден. Попробуйте отметить точку кликом на карте.");
    return { lat: Number(data[0].lat), lng: Number(data[0].lon), label: data[0].display_name };
  }

  function renderSelectedPhotos() {
    const wrap = $("photos-gallery-preview");
    if (!state.selectedPhotos.length) {
      wrap.classList.add("hidden");
      wrap.innerHTML = "";
      return;
    }
    wrap.classList.remove("hidden");
    wrap.innerHTML = state.selectedPhotos.map((p, idx) => `
      <div class="photo-thumb-card">
        <img src="${p.dataUrl}" alt="${escapeHTML(p.name)}" data-preview-idx="${idx}">
        <button type="button" class="photo-thumb-remove" data-remove-idx="${idx}" aria-label="Удалить фото">×</button>
        <div class="photo-thumb-name">${escapeHTML(p.name)}</div>
      </div>
    `).join("");

    wrap.querySelectorAll("[data-remove-idx]").forEach((btn) => {
      btn.onclick = () => {
        const i = Number(btn.dataset.removeIdx);
        state.selectedPhotos.splice(i, 1);
        renderSelectedPhotos();
      };
    });
    wrap.querySelectorAll("[data-preview-idx]").forEach((img) => {
      img.onclick = () => openLightbox(state.selectedPhotos.map((p) => p.dataUrl), Number(img.dataset.previewIdx));
    });
  }

  async function runPhotoAnalysis() {
    if (roleType() !== "resident") {
      promptAuth("Анализ и загрузка фотографий доступны только авторизованным жителям.");
      return;
    }
    if (!state.selectedPhotos.length) {
      $("photo-ai-error").textContent = "Сначала прикрепите хотя бы одну фотографию (JPG, PNG или WEBP).";
      $("photo-ai-error").classList.remove("hidden");
      return;
    }
    $("photo-ai-error").classList.add("hidden");
    $("photo-ai-result").classList.add("hidden");
    $("photo-ai-loading").classList.remove("hidden");
    $("analyze-photo-btn").disabled = true;
    $("reanalyze-photo-btn").disabled = true;
    setFlowStep(2);

    try {
      const primary = state.selectedPhotos[0];
      const data = await api("/api/ai/analyze-photo", {
        method: "POST",
        body: JSON.stringify({
          image: primary.dataUrl,
          description: $("rep-description").value.trim(),
          place: $("rep-place").value.trim(),
          lang: state.lang,
        }),
      });
      const r = data.result;
      primary.uploadedUrl = data.photo_url || null;
      state.lastPhotoAnalysis = r;
      $("reanalyze-photo-btn").classList.remove("hidden");
      $("explain-last-photo-btn").classList.remove("hidden");

      const box = $("photo-ai-result");
      box.classList.remove("hidden");

      if (!r.is_valid_urban_issue) {
        box.innerHTML = `
          <h4>⚠ Изображение не подходит для анализа городской проблемы</h4>
          <p>${escapeHTML(r.invalid_reason)}</p>
          <small class="muted-copy">Вы можете загрузить другое фото и нажать «Повторный анализ».</small>
        `;
        setFlowStep(1);
        return;
      }

      if (r.category) $("rep-category").value = r.category;
      if (r.urgency) $("rep-urgency").value = r.urgency;
      if (r.category_label && !$("rep-title").value.trim()) {
        $("rep-title").value = r.category_label;
      }
      if (r.summary && !$("rep-description").value.trim()) {
        $("rep-description").value = r.summary;
      }

      box.innerHTML = `
        <h4>✦ Результаты AI-анализа</h4>
        <div class="ai-meta-badges">
          <span class="badge badge-cat">${escapeHTML(r.category_label)}</span>
          <span class="badge badge-urg-${escapeHTML(r.urgency)}">Срочность: ${escapeHTML(r.urgency_label)}</span>
          <span class="badge badge-status">Уверенность: ${Number(r.confidence)}%</span>
        </div>
        <p><b>Описание:</b> ${escapeHTML(r.summary)}</p>
        <p><b>Обоснование срочности:</b> ${escapeHTML(r.urgency_reason)}</p>
        <p><b>Служба:</b> ${escapeHTML(r.responsible_service)}</p>
        <div><b>Рекомендации:</b>
          <ul>${(r.recommended_actions || []).map((a) => `<li>${escapeHTML(a)}</li>`).join("")}</ul>
        </div>
      `;
      setFlowStep(3);
    } catch (err) {
      $("photo-ai-error").textContent = err.message;
      $("photo-ai-error").classList.remove("hidden");
      setFlowStep(1);
    } finally {
      $("photo-ai-loading").classList.add("hidden");
      $("analyze-photo-btn").disabled = false;
      $("reanalyze-photo-btn").disabled = false;
    }
  }

  function clearAllSelectedPhotos() {
    state.selectedPhotos = [];
    state.lastPhotoAnalysis = null;
    $("photo-input").value = "";
    renderSelectedPhotos();
    $("photo-ai-result").classList.add("hidden");
    $("photo-ai-error").classList.add("hidden");
    $("reanalyze-photo-btn").classList.add("hidden");
    setFlowStep(1);
  }

  // ===== STAFF CABINET (DEDICATED) =====
  function renderStaffCabinet() {
    if (roleType() !== "staff") return;
    const byStatus = state.analytics?.by_status || {};
    $("st-new").textContent = byStatus["Новое"] || 0;
    $("st-review").textContent = byStatus["На рассмотрении"] || 0;
    $("st-progress").textContent = byStatus["Принято в работу"] || 0;
    $("st-done").textContent = byStatus["Выполнено"] || 0;
    $("st-rejected").textContent = byStatus["Отклонено"] || 0;

    const sf = $("staff-status-filter").value || "all";
    const uf = $("staff-urgency-filter").value || "all";
    const q = ($("staff-search-input").value || "").trim().toLowerCase();

    const list = state.reports.filter((r) => {
      if (sf !== "all" && r.status !== sf) return false;
      if (uf !== "all" && r.urgency !== uf) return false;
      if (q) {
        const hay = `${r.id} ${r.title} ${r.place} ${r.district} ${r.description} ${r.author_name}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    $("staff-reports-list").innerHTML = list.length
      ? list.map((r) => {
          const photos = r.photos && r.photos.length ? r.photos : (r.photo_url ? [r.photo_url] : []);
          return `
            <div class="report-card staff-card-row ${photos.length ? "" : "no-photo"}" data-open-report="${escapeHTML(r.id)}">
              ${photos.length ? `<img class="report-thumb" src="${escapeHTML(photos[0])}" alt="Фото">` : ""}
              <div>
                <div class="report-card-top">
                  <div>
                    <b>${escapeHTML(r.title)}</b>
                    <div style="margin-top:4px;display:flex;gap:5px;flex-wrap:wrap">
                      <span class="badge badge-cat">${escapeHTML(r.category_name)}</span>
                      <span class="badge badge-urg-${escapeHTML(r.urgency)}">${escapeHTML(urgencyLabel(r.urgency))}</span>
                      ${photos.length ? `<span class="badge badge-status">📷 ${photos.length} фото</span>` : ""}
                    </div>
                  </div>
                  <span class="badge badge-status">${escapeHTML(r.status)}</span>
                </div>
                <small class="muted-copy">${escapeHTML(r.id)} · ${escapeHTML(r.created_at.slice(0, 16).replace("T", " "))} · ${escapeHTML(r.district)} — ${escapeHTML(r.place)}</small>
                <p>${escapeHTML(r.description)}</p>
                <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap">
                  <small class="muted-copy">Заявитель: ${escapeHTML(r.author_name)} · Комментариев: ${(r.comments || []).length}</small>
                  <button type="button" class="secondary-btn">Открыть обращение →</button>
                </div>
              </div>
            </div>
          `;
        }).join("")
      : `<p class="muted-copy">Обращений по выбранным фильтрам нет.</p>`;

    document.querySelectorAll("[data-open-report]").forEach((card) => {
      card.onclick = () => openStaffReportModal(card.dataset.openReport);
    });
  }

  function openStaffReportModal(reportId) {
    const r = state.reports.find((x) => x.id === reportId);
    if (!r) return;
    state.activeStaffReportId = r.id;

    $("modal-report-id").textContent = r.id;
    $("modal-report-title").textContent = r.title;
    $("modal-badges").innerHTML = `
      <span class="badge badge-cat">${escapeHTML(r.category_name)}</span>
      <span class="badge badge-urg-${escapeHTML(r.urgency)}">Срочность: ${escapeHTML(urgencyLabel(r.urgency))}</span>
      <span class="badge badge-status">${escapeHTML(r.status)}</span>
    `;
    $("modal-author").textContent = `${r.author_name} (${r.author_email})`;
    $("modal-date").textContent = r.created_at.slice(0, 19).replace("T", " ");
    $("modal-place").textContent = `${r.district} район, ${r.place}`;
    $("modal-coords").textContent = r.lat && r.lng ? `${Number(r.lat).toFixed(5)}, ${Number(r.lng).toFixed(5)}` : "Не указаны";
    $("modal-description").textContent = r.description;

    const photos = r.photos && r.photos.length ? r.photos : (r.photo_url ? [r.photo_url] : []);
    if (photos.length) {
      $("modal-photos-section").classList.remove("hidden");
      $("modal-photos-grid").innerHTML = photos.map((url, idx) => `
        <div class="modal-photo-item" data-modal-photo="${idx}">
          <img src="${escapeHTML(url)}" alt="Фотография ${idx + 1}">
          <span>Увеличить фото ${idx + 1}</span>
        </div>
      `).join("");
      $("modal-photos-grid").querySelectorAll("[data-modal-photo]").forEach((el) => {
        el.onclick = () => openLightbox(photos, Number(el.dataset.modalPhoto));
      });
    } else {
      $("modal-photos-section").classList.add("hidden");
    }

    $("modal-status-select").value = r.status;
    $("modal-rejection-reason").value = r.rejection_reason || "";
    $("modal-rejection-field").classList.toggle("hidden", r.status !== "Отклонено");
    $("modal-comment-input").value = "";
    $("modal-error").classList.add("hidden");

    $("modal-comments-list").innerHTML = (r.comments || []).length
      ? r.comments.slice().reverse().map((c) => `
          <div class="comment-item">
            <small>${escapeHTML(c.author_name)} · ${escapeHTML(c.created_at.slice(0, 16).replace("T", " "))}</small>
            <div>${escapeHTML(c.text)}</div>
          </div>
        `).join("")
      : `<p class="muted-copy">Комментариев пока нет.</p>`;

    $("modal-history-list").innerHTML = (r.history || []).slice().reverse().map((h) => `
      <div class="comment-item">
        <small>${escapeHTML(h.date.slice(0, 16).replace("T", " "))}${h.by ? " · " + escapeHTML(h.by) : ""}</small>
        <div><b>${escapeHTML(h.status)}</b>${h.note ? ` — ${escapeHTML(h.note)}` : ""}</div>
      </div>
    `).join("");

    $("staff-report-modal").classList.remove("hidden");
  }

  // ===== LIGHTBOX =====
  function openLightbox(photos, index = 0) {
    if (!photos || !photos.length) return;
    state.lightboxPhotos = photos;
    state.lightboxIndex = Math.max(0, Math.min(index, photos.length - 1));
    state.lightboxZoomed = false;
    updateLightboxView();
    $("photo-lightbox").classList.remove("hidden");
  }

  function updateLightboxView() {
    const url = state.lightboxPhotos[state.lightboxIndex];
    const img = $("lightbox-img");
    img.src = url;
    img.classList.toggle("zoomed", state.lightboxZoomed);
    $("lightbox-zoom-btn").textContent = state.lightboxZoomed ? "Сбросить масштаб" : "Увеличить (2x)";
    $("lightbox-counter").textContent = `${state.lightboxIndex + 1} / ${state.lightboxPhotos.length}`;
    $("lightbox-prev").style.display = state.lightboxPhotos.length > 1 ? "grid" : "none";
    $("lightbox-next").style.display = state.lightboxPhotos.length > 1 ? "grid" : "none";
  }

  // ===== MY REPORTS (FOR RESIDENTS) =====
  function statusTimelineHtml(status) {
    const flow = ["Новое", "На рассмотрении", "Принято в работу", "Выполнено"];
    if (status === "Отклонено") {
      return `<span class="timeline-step done">Новое</span><span class="timeline-step done">На рассмотрении</span><span class="timeline-step rejected">Отклонено</span>`;
    }
    const idx = flow.indexOf(status);
    return flow.map((s, i) => `<span class="timeline-step ${idx >= i ? "done" : ""}">${escapeHTML(s)}</span>`).join("");
  }

  function renderMyReports() {
    if (roleType() !== "resident") return;
    const filter = $("my-status-filter").value || "all";
    const mine = state.reports.filter((r) => {
      if (r.author_email !== state.user.email) return false;
      if (filter !== "all" && r.status !== filter) return false;
      return true;
    });

    $("my-reports-list").innerHTML = mine.length
      ? mine.map((r) => {
          const photos = r.photos && r.photos.length ? r.photos : (r.photo_url ? [r.photo_url] : []);
          const comments = r.comments || [];
          return `
            <div class="report-card ${photos.length ? "" : "no-photo"}">
              ${photos.length ? `<img class="report-thumb" src="${escapeHTML(photos[0])}" alt="Фото" data-my-zoom="${escapeHTML(r.id)}" style="cursor:zoom-in">` : ""}
              <div>
                <div class="report-card-top">
                  <div>
                    <b>${escapeHTML(r.title)}</b>
                    <div style="margin-top:4px;display:flex;gap:5px;flex-wrap:wrap">
                      <span class="badge badge-cat">${escapeHTML(r.category_name)}</span>
                      <span class="badge badge-urg-${escapeHTML(r.urgency)}">${escapeHTML(urgencyLabel(r.urgency))}</span>
                    </div>
                  </div>
                  <span class="badge badge-status">${escapeHTML(r.status)}</span>
                </div>
                <small class="muted-copy">${escapeHTML(r.id)} · ${escapeHTML(r.district)} — ${escapeHTML(r.place)}</small>
                <p>${escapeHTML(r.description)}</p>
                ${photos.length > 1 ? `
                  <div class="thumbs-mini-row">
                    ${photos.map((u, idx) => `<img src="${escapeHTML(u)}" alt="Фото ${idx + 1}" data-my-photo-id="${escapeHTML(r.id)}" data-my-photo-idx="${idx}">`).join("")}
                  </div>
                ` : ""}
                ${r.rejection_reason ? `<div class="error-banner" style="margin:6px 0"><b>Причина отклонения:</b> ${escapeHTML(r.rejection_reason)}</div>` : ""}
                ${comments.length ? `<div class="ai-config-box" style="margin:6px 0;padding:8px 10px"><b>Последний комментарий службы:</b> ${escapeHTML(comments[comments.length - 1].text)}</div>` : ""}
                <div class="status-timeline">${statusTimelineHtml(r.status)}</div>
                <div style="margin-top:8px;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px">
                  <small class="muted-copy">${escapeHTML(r.created_at.slice(0, 16).replace("T", " "))}</small>
                  <button type="button" class="secondary-btn focus-map-btn" data-lat="${r.lat}" data-lng="${r.lng}">Показать на карте</button>
                </div>
              </div>
            </div>
          `;
        }).join("")
      : `<p class="muted-copy">Обращений по выбранному фильтру пока нет.</p>`;

    document.querySelectorAll(".focus-map-btn").forEach((b) => {
      b.onclick = () => {
        goToPage("overview");
        setTimeout(() => {
          $("overview-map-anchor").scrollIntoView({ behavior: "smooth", block: "start" });
          if (state.mainMap) state.mainMap.setView([Number(b.dataset.lat), Number(b.dataset.lng)], 16);
        }, 120);
      };
    });
    document.querySelectorAll("[data-my-zoom]").forEach((img) => {
      img.onclick = () => {
        const rep = state.reports.find((x) => x.id === img.dataset.myZoom);
        if (rep && rep.photos?.length) openLightbox(rep.photos, 0);
      };
    });
    document.querySelectorAll("[data-my-photo-id]").forEach((img) => {
      img.onclick = () => {
        const rep = state.reports.find((x) => x.id === img.dataset.myPhotoId);
        if (rep && rep.photos?.length) openLightbox(rep.photos, Number(img.dataset.myPhotoIdx));
      };
    });
  }

  // ===== AI ASSISTANT =====
  function renderChatFeed(messages) {
    const feed = $("chat-feed");
    if (!messages || !messages.length) {
      feed.innerHTML = `<div class="chat-msg assistant">Здравствуйте! Я AI-ассистент CityMind 4.0 (Алматы). Я анализирую реальные обращения в базе данных и могу помочь с анализом фотографий, статистикой по районам, экологией и оформлением жалоб. Спрашивайте на русском или казахском языке.</div>`;
      return;
    }
    feed.innerHTML = messages.map((m) =>
      `<div class="chat-msg ${m.role === "user" ? "user" : "assistant"}">${escapeHTML(m.content)}</div>`
    ).join("");
    feed.scrollTop = feed.scrollHeight;
  }

  async function loadChatHistory() {
    try {
      const data = await api(`/api/ai/chat?session_id=${encodeURIComponent(state.chatSessionId)}`);
      renderChatFeed(data.messages);
    } catch {
      renderChatFeed([]);
    }
  }

  async function sendChatMessage(text) {
    const msg = (text || "").trim();
    if (!msg) return;
    $("chat-error").classList.add("hidden");

    const feed = $("chat-feed");
    const uBubble = document.createElement("div");
    uBubble.className = "chat-msg user";
    uBubble.textContent = msg;
    feed.appendChild(uBubble);
    feed.scrollTop = feed.scrollHeight;

    $("chat-typing").classList.remove("hidden");
    $("assistant-send-btn").disabled = true;

    try {
      const data = await api("/api/ai/chat", {
        method: "POST",
        body: JSON.stringify({
          message: msg,
          session_id: state.chatSessionId,
          last_photo_analysis: state.lastPhotoAnalysis,
        }),
      });
      renderChatFeed(data.history);
    } catch (err) {
      $("chat-error").textContent = err.message;
      $("chat-error").classList.remove("hidden");
    } finally {
      $("chat-typing").classList.add("hidden");
      $("assistant-send-btn").disabled = false;
    }
  }

  // ===== EVENTS =====
  function bindEvents() {
    document.querySelectorAll(".lang-btn").forEach((b) => {
      b.onclick = () => setLanguage(b.dataset.lang);
    });

    $("login-tab").onclick = () => setAuthMode("login");
    $("register-tab").onclick = () => setAuthMode("register");

    $("auth-form").onsubmit = async (e) => {
      e.preventDefault();
      showAuthError("");
      const email = $("auth-email").value.trim().toLowerCase();
      const password = $("auth-password").value;
      try {
        if (state.authMode === "register") {
          const name = $("auth-name").value.trim();
          const data = await api("/api/auth/register", {
            method: "POST",
            body: JSON.stringify({ name, email, password }),
          });
          await enterDashboard(data.user);
        } else {
          await loginWith(email, password);
        }
      } catch (err) {
        showAuthError(err.message);
      }
    };

    $("demo-resident").onclick = () => loginWith("resident1@citymind.kz", "CityMind2026").catch((e) => showAuthError(e.message));
    $("demo-gov").onclick = () => loginWith("akimat@citymind.kz", "CityMind2026").catch((e) => showAuthError(e.message));
    $("public-map").onclick = () => enterDashboard({
      email: "guest@public",
      name: "Гость",
      role: "Гость (карта и аналитика)",
      account_type: "guest",
    });

    $("logout").onclick = async () => {
      if (roleType() !== "guest") {
        await api("/api/auth/logout", { method: "POST" }).catch(() => {});
      }
      returnToAuthScreen();
    };

    $("auth-prompt-login-btn").onclick = returnToAuthScreen;
    $("close-auth-prompt").onclick = () => $("auth-prompt-modal").classList.add("hidden");
    $("auth-prompt-cancel-btn").onclick = () => $("auth-prompt-modal").classList.add("hidden");

    $("user-pill").onclick = () => {
      if (roleType() === "guest") {
        promptAuth("Настройки профиля доступны после авторизации.");
      } else {
        goToPage("settings");
      }
    };
    $("user-pill").onkeydown = (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        $("user-pill").click();
      }
    };

    document.querySelectorAll("[data-go]").forEach((btn) => {
      btn.onclick = () => goToPage(btn.dataset.go);
    });
    document.querySelectorAll("[data-scroll]").forEach((btn) => {
      btn.onclick = () => {
        const el = $(btn.dataset.scroll);
        if (el) el.scrollIntoView({ behavior: "smooth", block: "start" });
      };
    });

    // Multi-photo input
    $("photo-input").onchange = async () => {
      if (roleType() !== "resident") {
        $("photo-input").value = "";
        promptAuth("Прикреплять фотографии могут только авторизованные жители.");
        return;
      }
      const files = [...($("photo-input").files || [])];
      if (!files.length) return;
      $("photo-ai-error").classList.add("hidden");

      for (const f of files) {
        if (state.selectedPhotos.length >= 5) {
          showToast("Можно прикрепить не более 5 фотографий.");
          break;
        }
        if (!["image/jpeg", "image/png", "image/webp"].includes(f.type)) {
          $("photo-ai-error").textContent = `Файл «${f.name}» отклонён: поддерживаются только JPG, PNG и WEBP.`;
          $("photo-ai-error").classList.remove("hidden");
          continue;
        }
        if (f.size > 5 * 1024 * 1024) {
          $("photo-ai-error").textContent = `Файл «${f.name}» превышает 5 МБ.`;
          $("photo-ai-error").classList.remove("hidden");
          continue;
        }
        const dataUrl = await new Promise((resolve) => {
          const reader = new FileReader();
          reader.onload = () => resolve(reader.result);
          reader.readAsDataURL(f);
        });
        state.selectedPhotos.push({ name: f.name, size: f.size, dataUrl, uploadedUrl: null });
      }
      $("photo-input").value = "";
      renderSelectedPhotos();
      setFlowStep(1);
    };

    $("analyze-photo-btn").onclick = runPhotoAnalysis;
    $("reanalyze-photo-btn").onclick = runPhotoAnalysis;

    $("geocode-place-btn").onclick = async () => {
      const q = $("rep-place").value.trim();
      if (q.length < 3) return showToast("Введите адрес или ориентир для поиска.");
      try {
        const res = await geocodeAlmaty(q);
        initPickerMap();
        setPickedCoords(res.lat, res.lng);
        setFlowStep(3);
        showToast("Адрес найден на карте!");
      } catch (err) {
        showToast(err.message);
      }
    };

    $("report-form").onsubmit = async (e) => {
      e.preventDefault();
      if (roleType() !== "resident") {
        promptAuth("Отправлять обращения могут только авторизованные жители.");
        return;
      }
      const btn = $("submit-report-btn");
      btn.disabled = true;
      btn.textContent = "Сохранение…";

      try {
        let coords = state.pickedCoords;
        const place = $("rep-place").value.trim();
        if (!coords) {
          try {
            const geo = await geocodeAlmaty(place);
            coords = { lat: geo.lat, lng: geo.lng };
          } catch {
            coords = null;
          }
        }

        const photoUrls = state.selectedPhotos.filter((p) => p.uploadedUrl).map((p) => p.uploadedUrl);
        const images = state.selectedPhotos.filter((p) => !p.uploadedUrl).map((p) => p.dataUrl);

        const data = await api("/api/reports", {
          method: "POST",
          body: JSON.stringify({
            title: $("rep-title").value.trim(),
            category_key: $("rep-category").value,
            urgency: $("rep-urgency").value,
            district: $("rep-district").value,
            place,
            description: $("rep-description").value.trim(),
            lat: coords ? coords.lat : null,
            lng: coords ? coords.lng : null,
            photo_urls: photoUrls,
            images,
            ai: state.lastPhotoAnalysis,
          }),
        });

        setFlowStep(4);
        $("report-form").reset();
        clearAllSelectedPhotos();
        state.pickedCoords = null;
        if (state.pickerMarker && state.pickerMap) {
          state.pickerMap.removeLayer(state.pickerMarker);
          state.pickerMarker = null;
        }
        $("picker-coords-label").textContent = "Нажмите на карту для выбора точной точки или воспользуйтесь кнопкой «Найти».";
        $("rep-district").value = state.defaultDistrict;
        $("rep-urgency").value = "medium";

        await refreshAllData();
        showToast(`✓ Обращение ${data.report.id} сохранено!`);
        goToPage("my-reports");
      } catch (err) {
        showToast(err.message);
      } finally {
        btn.disabled = false;
        btn.textContent = "Отправить обращение";
      }
    };

    // Map controls
    $("mode-markers-btn").onclick = () => {
      state.mapMode = "markers";
      $("mode-markers-btn").classList.add("active");
      $("mode-heat-btn").classList.remove("active");
      renderMainMap();
    };
    $("mode-heat-btn").onclick = () => {
      state.mapMode = "heat";
      $("mode-heat-btn").classList.add("active");
      $("mode-markers-btn").classList.remove("active");
      renderMainMap();
    };
    $("add-from-map-btn").onclick = () => {
      if (roleType() === "guest") {
        promptAuth("Для подачи обращения с карты необходимо войти в аккаунт жителя.");
        return;
      }
      if (roleType() === "staff") {
        showToast("Сотрудники не подают пользовательские обращения.");
        return;
      }
      state.addFromMapMode = !state.addFromMapMode;
      $("add-from-map-btn").textContent = state.addFromMapMode
        ? "Нажмите на карту в нужном месте…"
        : "＋ Добавить обращение с карты";
      if (state.addFromMapMode) showToast("Кликните на карту Алматы, чтобы указать место проблемы.");
    };

    ["filter-category", "filter-urgency", "filter-status"].forEach((id) => {
      $(id).onchange = renderMainMap;
    });
    $("filter-district").onchange = () => {
      const d = $("filter-district").value;
      if (d !== "all" && state.meta?.districts?.[d] && state.mainMap) {
        const c = state.meta.districts[d];
        state.mainMap.setView([c.lat, c.lng], 13);
      }
      renderMainMap();
    };
    $("map-search-btn").onclick = async () => {
      renderMainMap();
      const q = $("map-search-input").value.trim();
      if (!q) return;
      try {
        const geo = await geocodeAlmaty(q);
        if (state.mainMap) state.mainMap.setView([geo.lat, geo.lng], 15);
      } catch {}
    };
    $("map-search-input").onkeydown = (e) => {
      if (e.key === "Enter") $("map-search-btn").click();
    };

    // District AI controls
    $("ai-district-select").onchange = () => {
      state.customArea = null;
      if (state.areaCircle && state.mainMap) {
        state.mainMap.removeLayer(state.areaCircle);
        state.areaCircle = null;
      }
      $("area-mode-hint").textContent = `Выбран административный район: ${$("ai-district-select").value}.`;
      const d = state.meta?.districts?.[$("ai-district-select").value];
      if (d && state.mainMap) state.mainMap.setView([d.lat, d.lng], 13);
    };
    $("pick-area-btn").onclick = () => {
      state.areaPickActive = true;
      $("pick-area-btn").classList.add("active");
      $("area-mode-hint").textContent = "Кликните на любую точку карты для выбора области анализа.";
      showToast("Кликните по карте, чтобы задать центр области анализа.");
    };
    $("run-district-ai-btn").onclick = runDistrictAI;

    // Staff cabinet filters & modal actions
    ["staff-status-filter", "staff-urgency-filter"].forEach((id) => {
      $(id).onchange = renderStaffCabinet;
    });
    $("staff-search-input").oninput = renderStaffCabinet;
    $("export-csv-btn").onclick = () => { window.location.href = "/api/reports/export"; };

    $("close-staff-modal").onclick = () => $("staff-report-modal").classList.add("hidden");
    $("modal-status-select").onchange = () => {
      $("modal-rejection-field").classList.toggle("hidden", $("modal-status-select").value !== "Отклонено");
    };
    document.querySelectorAll("[data-quick-status]").forEach((btn) => {
      btn.onclick = () => {
        $("modal-status-select").value = btn.dataset.quickStatus;
        $("modal-rejection-field").classList.toggle("hidden", btn.dataset.quickStatus !== "Отклонено");
      };
    });

    $("modal-save-status-btn").onclick = async () => {
      if (!state.activeStaffReportId) return;
      $("modal-error").classList.add("hidden");
      const newStatus = $("modal-status-select").value;
      const rejectionReason = $("modal-rejection-reason").value.trim();
      const comment = $("modal-comment-input").value.trim();

      try {
        await api(`/api/reports/${encodeURIComponent(state.activeStaffReportId)}/status`, {
          method: "PATCH",
          body: JSON.stringify({
            status: newStatus,
            rejection_reason: rejectionReason,
            comment,
          }),
        });
        await refreshAllData();
        openStaffReportModal(state.activeStaffReportId);
        showToast(`Обращение ${state.activeStaffReportId}: статус «${newStatus}» сохранён.`);
      } catch (err) {
        $("modal-error").textContent = err.message;
        $("modal-error").classList.remove("hidden");
      }
    };

    $("modal-add-comment-btn").onclick = async () => {
      if (!state.activeStaffReportId) return;
      $("modal-error").classList.add("hidden");
      const text = $("modal-comment-input").value.trim();
      if (!text) {
        $("modal-error").textContent = "Введите текст комментария.";
        $("modal-error").classList.remove("hidden");
        return;
      }
      try {
        await api(`/api/reports/${encodeURIComponent(state.activeStaffReportId)}/comments`, {
          method: "POST",
          body: JSON.stringify({ text }),
        });
        await refreshAllData();
        openStaffReportModal(state.activeStaffReportId);
        showToast("Комментарий добавлен.");
      } catch (err) {
        $("modal-error").textContent = err.message;
        $("modal-error").classList.remove("hidden");
      }
    };

    // Lightbox controls
    $("lightbox-close").onclick = () => $("photo-lightbox").classList.add("hidden");
    $("lightbox-prev").onclick = () => {
      state.lightboxIndex = (state.lightboxIndex - 1 + state.lightboxPhotos.length) % state.lightboxPhotos.length;
      state.lightboxZoomed = false;
      updateLightboxView();
    };
    $("lightbox-next").onclick = () => {
      state.lightboxIndex = (state.lightboxIndex + 1) % state.lightboxPhotos.length;
      state.lightboxZoomed = false;
      updateLightboxView();
    };
    $("lightbox-zoom-btn").onclick = () => {
      state.lightboxZoomed = !state.lightboxZoomed;
      updateLightboxView();
    };

    // Assistant
    $("assistant-form").onsubmit = (e) => {
      e.preventDefault();
      if ($("assistant-send-btn").disabled) return;
      const val = $("assistant-input").value;
      if (!val.trim()) return;
      $("assistant-input").value = "";
      sendChatMessage(val);
    };
    document.querySelectorAll("[data-quick]").forEach((b) => {
      b.onclick = () => sendChatMessage(b.dataset.quick);
    });
    $("explain-last-photo-btn").onclick = () => {
      sendChatMessage("Объясни подробно последний результат анализа фотографии.");
    };
    $("clear-chat-btn").onclick = async () => {
      await api(`/api/ai/chat?session_id=${encodeURIComponent(state.chatSessionId)}`, { method: "DELETE" });
      renderChatFeed([]);
      showToast("История чата очищена.");
    };

    // My reports
    $("my-status-filter").onchange = renderMyReports;

    // Settings
    $("save-profile-btn").onclick = async () => {
      if (roleType() === "guest") {
        promptAuth("Для изменения профиля необходимо войти в аккаунт.");
        return;
      }
      const name = $("set-name").value.trim();
      if (name.length < 2) return showToast("Имя должно содержать минимум 2 символа.");
      try {
        const data = await api("/api/auth/profile", {
          method: "PATCH",
          body: JSON.stringify({ name }),
        });
        state.user = data.user;
        $("user-name").textContent = data.user.name;
        $("avatar").textContent = data.user.name[0].toUpperCase();
        state.defaultDistrict = $("set-default-district").value;
        localStorage.setItem("citymind_default_district", state.defaultDistrict);
        showToast("Настройки сохранены.");
      } catch (err) {
        showToast(err.message);
      }
    };
    $("set-default-district").onchange = () => {
      state.defaultDistrict = $("set-default-district").value;
      localStorage.setItem("citymind_default_district", state.defaultDistrict);
    };
    $("test-ai-btn").onclick = async () => {
      $("ai-test-result").textContent = "Проверка соединения с AI API…";
      try {
        const res = await api("/api/ai/test", { method: "POST", body: "{}" });
        $("ai-test-result").textContent = res.message;
        $("ai-test-result").style.color = res.ok ? "#159b70" : "#c93732";
      } catch (err) {
        $("ai-test-result").textContent = err.message;
        $("ai-test-result").style.color = "#c93732";
      }
    };

    window.addEventListener("hashchange", routeFromHash);
  }

  // ===== INIT =====
  async function init() {
    bindEvents();
    await loadMeta();
    setLanguage(state.lang);

    try {
      const meRes = await api("/api/auth/me");
      if (meRes.user) {
        await enterDashboard(meRes.user);
      }
    } catch {
      // Remain on auth screen
    }
  }

  init();
})();
