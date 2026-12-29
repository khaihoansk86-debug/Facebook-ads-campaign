(() => {
  const state = {
    cockpit: null,
    campFilter: "ACTIVE",
    campSearch: "",
    expandAllAdsets: false,
    openCampIds: new Set(),
    openAdsetIds: new Set(),
    campIdsInitialized: false,
    statsLoaded: false,
    analyticsData: null,
    activeProjectId: "ALL",
    statsAccountId: "",
    statsProjectId: "ALL",
    activeTab: "assets",
    tab2Mode: "workspace",
    opsSubTab: "today",
    redflagSevFilter: "ALL",
    journalKindFilter: "ALL",
    folderAnalyticsData: null,
    watchdogDoc: null,
    workflowMode: "OVERVIEW",
    purposeMode: "ALL",
    statsViewMode: "tree",
    statsSearch: "",
    statsExpandAll: false,
    chartGroupMode: "funnel",
    postsLoaded: false,
    pagePosts: [],
    auditLoaded: false,
    watchdogLoaded: false,
    inboxLoaded: false,
    inboxReport: null,
    inboxSubTab: "distill",
    inboxScripts: null,
    inboxScriptsLoaded: false,
    selectedConvId: "",
    inboxCampaignId: "ALL",
    inboxSearch: "",
    inboxAttrFilter: "ALL",
    inboxQualityFilter: "ALL",
    inboxFlowFilter: "ALL",
    journalEntries: [],
    journalSearch: "",
    playbookLoaded: false,
    playbookItems: [],
    playbookFilter: "OPEN_ACTIVE",
    learningDigest: null,
    dailyBrief: null,
    dbSnapshot: null,
    csrfToken: "",
    accessTier: "staff",
    isLoopback: false,
    adminPinConfigured: false,
    pendingBudgetTarget: null,
  };

  function safeSlice(text, maxChars) {
    const chars = Array.from(String(text || ""));
    if (chars.length <= maxChars) return chars.join("");
    return `${chars.slice(0, maxChars).join("")}…`;
  }

  function esc(val) {
    return String(val ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function showToast(message, kind = "info") {
    const el = document.getElementById("toastBanner");
    el.textContent = message;
    el.className = `toast ${kind === "ok" ? "ok" : kind === "err" ? "err" : ""}`;
    el.classList.remove("hidden");
  }

  let statsAbortCtrl = null;
  let statsReqSeq = 0;
  let inboxAbortCtrl = null;
  let inboxReqSeq = 0;

  async function apiGet(url, options = {}) {
    const resp = await fetch(url, {
      credentials: "same-origin",
      signal: options?.signal,
    });
    const data = await resp.json();
    if (!resp.ok || data.ok === false) {
      throw new Error(data.error || `HTTP ${resp.status}`);
    }
    return data;
  }

  function _swrRead(key, maxAgeMs = 86400000) {
    try {
      const raw = localStorage.getItem(key);
      if (!raw) return null;
      const parsed = JSON.parse(raw);
      if (!parsed || !parsed.data || !parsed.ts) return null;
      if (Date.now() - Number(parsed.ts) > maxAgeMs) return null;
      return parsed;
    } catch (_e) {
      return null;
    }
  }

  function _swrWrite(key, data) {
    try {
      localStorage.setItem(key, JSON.stringify({ ts: Date.now(), data }));
    } catch (_e) {
      // Ignore storage quota errors cleanly
    }
  }

  function _formatSwrTime(ts) {
    try {
      return new Date(Number(ts)).toLocaleTimeString("vi-VN", { hour: "2-digit", minute: "2-digit" });
    } catch (_e) {
      return "";
    }
  }

  function applyRoleTierUi(auth) {
    if (auth && typeof auth === "object") {
      state.accessTier = String(auth.access_tier || state.accessTier || "staff");
      state.isLoopback = Boolean(auth.is_loopback);
      state.adminPinConfigured = Boolean(auth.admin_pin_configured);
    }
    const isAdmin = state.accessTier === "admin";
    document.body.classList.toggle("tier-admin", isAdmin);
    document.body.classList.toggle("tier-staff", !isAdmin);
    const badge = document.getElementById("roleTierBadge");
    if (badge) {
      badge.classList.toggle("is-admin", isAdmin);
      badge.classList.toggle("is-staff", !isAdmin);
      badge.textContent = isAdmin ? "🛠 Admin / Dev · Toàn quyền" : "👤 Nhân viên · Vận hành";
    }
    const toggleBtn = document.getElementById("toggleAdminLockBtn");
    if (toggleBtn) {
      toggleBtn.textContent = isAdmin ? "Về Nhân viên" : "Mở khóa Admin";
    }
    const dlBtn = document.getElementById("topbarConnectAiBtn");
    if (dlBtn) {
      const sp = dlBtn.querySelector("span");
      if (sp) sp.textContent = isAdmin ? "Connect AI Admin (.md)" : "Connect AI NV (.md)";
    }
    const cpBtn = document.getElementById("topbarCopyAiBtn");
    if (cpBtn) {
      cpBtn.textContent = isAdmin ? "Copy AI Admin" : "Copy AI NV";
    }
    if (state.csrfToken) window.__khCsrfToken = state.csrfToken;
  }

  async function ensureSession(forceRefresh = false) {
    if (!forceRefresh && state.csrfToken) {
      applyRoleTierUi();
      return state.csrfToken;
    }
    const auth = await apiGet("/api/auth/me");
    state.csrfToken = String(auth?.csrf_token || "");
    applyRoleTierUi(auth);
    return state.csrfToken;
  }

  async function apiPost(url, body) {
    const csrf = await ensureSession();
    const doPost = (tok) =>
      fetch(url, {
        method: "POST",
        credentials: "same-origin",
        headers: {
          "Content-Type": "application/json",
          ...(tok ? { "X-CSRF-Token": tok } : {}),
        },
        body: JSON.stringify(body || {}),
      });
    let resp = await doPost(csrf);
    if (resp.status === 403) {
      const fresh = await ensureSession(true);
      resp = await doPost(fresh);
    }
    const data = await resp.json();
    if (!resp.ok || data.ok === false) {
      throw new Error(data.error || `HTTP ${resp.status}`);
    }
    return data;
  }

  function statusBadge(status) {
    const up = String(status || "").toUpperCase();
    if (up === "ACTIVE") return `<span class="badge badge-ok">ACTIVE</span>`;
    if (up === "PAUSED") return `<span class="badge badge-warn">PAUSED</span>`;
    if (up === "IN_PROCESS" || up === "PENDING_REVIEW") return `<span class="badge badge-warn">${esc(up)}</span>`;
    return `<span class="badge badge-err">${esc(up || "KHÁC")}</span>`;
  }

  function renderTopStatus(cockpit) {
    const dot = document.getElementById("serverDot");
    const label = document.getElementById("serverLabel");
    const acc = cockpit.active_account || {};
    const ok = acc.account_status === 1 && cockpit.token?.has_ads_management;
    dot.className = `dot ${ok ? "ok" : "err"}`;
    const accName = String(acc.name || acc.id || "Meta");
    const stLabel = String(acc.status_label || "Đã kết nối");
    label.textContent = accName.toLowerCase().includes(stLabel.toLowerCase())
      ? accName
      : `${accName} · ${stLabel}`;
  }

  function renderReadinessCards(cockpit) {
    const tok = cockpit.token || {};
    const pages = cockpit.pages || [];
    const pagesByBm = cockpit.pages_by_bm || [];
    const accounts = cockpit.accounts || [];
    const pixels = cockpit.available_pixels || [];
    const projects = cockpit.projects || [];
    const auds = cockpit.audiences || [];

    const bmNames = Array.from(
      new Set(
        []
          .concat(pagesByBm.map((g) => g.business_name))
          .concat(accounts.map((a) => a.business_name))
          .map((s) => String(s || "").trim())
          .filter(Boolean)
      )
    );

    const overviewEl = document.getElementById("assetsOverviewChips");
    if (overviewEl) {
      overviewEl.innerHTML = [
        `<span class="chip ok">${bmNames.length || 1} BM kết nối</span>`,
        `<span class="chip">${pages.length} Fanpage</span>`,
        `<span class="chip">${accounts.length} TKQC</span>`,
        `<span class="chip">${pixels.length} Pixel / Dataset</span>`,
        `<span class="chip">${projects.length} Dự án</span>`,
      ].join("");
    }

    document.getElementById("tokenOwner").textContent = `${tok.system_user_name || "System User"} (${tok.system_user_id || "—"})`;
    const tokenBmMetaEl = document.getElementById("tokenBmMeta");
    if (tokenBmMetaEl) {
      const bmTxt = bmNames.length ? `${bmNames.length} BM: ${bmNames.join(" · ")}` : "Chưa gán BM";
      tokenBmMetaEl.textContent = `${bmTxt} · Graph API ${tok.api_version || "v25.0"}`;
    }
    document.getElementById("tokenMeta").textContent = `Chi tiết ${(tok.granted_permissions || []).length} quyền & Hồ sơ BM (bấm mở)`;
    const tokBadge = document.getElementById("tokenBadge");
    const hasAll = (tok.missing_permissions || []).length === 0;
    tokBadge.className = `badge ${hasAll ? "badge-ok" : "badge-warn"}`;
    tokBadge.textContent = hasAll ? "Đủ quyền" : `Thiếu ${tok.missing_permissions.length} quyền`;

    const bmProfSel = document.getElementById("bmProfileSelect");
    const bmProfWrap = document.getElementById("bmProfileWrap");
    const profObj = cockpit.bm_profiles || {};
    const savedProfs = profObj.profiles || [];
    if (bmProfWrap) bmProfWrap.classList.toggle("hidden", savedProfs.length === 0);
    bmProfSel.innerHTML = savedProfs.length
      ? savedProfs
          .map(
            (p) =>
              `<option value="${esc(p.profile_id)}" ${p.is_active ? "selected" : ""}>${esc(p.label)} · ${p.account_count || 0} TKQC / ${p.page_count || 0} Page</option>`
          )
          .join("")
      : `<option value="">Hồ sơ mặc định (.env)</option>`;

    const keyPerms = ["ads_management", "business_management", "pages_manage_ads", "pages_read_engagement"];
    document.getElementById("tokenPerms").innerHTML = keyPerms
      .map((p) => {
        const granted = (tok.granted_permissions || []).includes(p);
        return `<span class="chip ${granted ? "ok" : "missing"}">${granted ? "✓" : "✕"} ${esc(p)}</span>`;
      })
      .join("");

    // Pages grouped cleanly by owning BM
    const pageSel = document.getElementById("pageSelect");
    const postsPageSel = document.getElementById("postsPageSelect");
    const prevPostsPage = postsPageSel ? postsPageSel.value : "";
    const fmtPageOpt = (p) => {
      const pid = String(p.id || "");
      const nm = String(p.name || pid);
      const tail = pid.length > 4 ? `…${pid.slice(-4)}` : pid;
      return `<option value="${esc(pid)}" title="${esc(p.name)} (${esc(pid)})" ${p.is_default ? "selected" : ""}>${esc(nm)} (${esc(tail)})</option>`;
    };
    let pageOptsHtml = "";
    if (pagesByBm.length) {
      pageOptsHtml = pagesByBm
        .map(
          (g) => `
          <optgroup label="${esc(g.business_name)} (${(g.pages || []).length} Page)">
            ${(g.pages || []).map(fmtPageOpt).join("")}
          </optgroup>`
        )
        .join("");
    } else {
      pageOptsHtml = pages.length
        ? pages.map(fmtPageOpt).join("")
        : `<option value="${esc(cockpit.active_page?.id || "")}">${esc(cockpit.active_page?.name || "Chưa có Page")}</option>`;
    }
    pageSel.innerHTML = pageOptsHtml;
    if (postsPageSel) {
      postsPageSel.innerHTML = pageOptsHtml;
      if (prevPostsPage && pages.some((p) => p.id === prevPostsPage)) {
        postsPageSel.value = prevPostsPage;
      } else if (cockpit.active_page?.id) {
        postsPageSel.value = cockpit.active_page.id;
      }
    }

    const ap = cockpit.active_page || {};
    const pageBadge = document.getElementById("pageRoleBadge");
    pageBadge.className = `badge ${ap.has_manage_task ? "badge-ok" : "badge-warn"}`;
    pageBadge.textContent = ap.has_manage_task ? "Toàn quyền (MANAGE)" : "Quyền một phần";
    const apBmText = ap.business_name ? `Thuộc BM: ${ap.business_name}` : "Chưa rõ BM";
    const apFolText = ap.followers_count ? ` · ${Number(ap.followers_count).toLocaleString("en-US")} theo dõi` : "";
    document.getElementById("pageMeta").textContent = `${apBmText}${apFolText} · ${pages.length} Page (${pagesByBm.length || 1} BM)`;

    document.getElementById("pagesBmSummary").textContent = pagesByBm.length
      ? `Danh sách ${pages.length} Page theo ${pagesByBm.length} BM (bấm mở)`
      : `Danh sách ${pages.length} Page (bấm mở)`;
    document.getElementById("pagesBmList").innerHTML = pagesByBm.length
      ? pagesByBm
          .map(
            (g) => `
            <div class="bm-group-head">${esc(g.business_name)}${g.business_id ? ` · ${esc(g.business_id)}` : ""} (${(g.pages || []).length} Page)</div>
            ${(g.pages || [])
              .map((p) => {
                const fol = p.followers_count ? `${Number(p.followers_count).toLocaleString("en-US")} theo dõi` : "0 theo dõi";
                return `
                  <div class="mini-item">
                    <div class="mini-item-col">
                      <strong>${esc(p.name)}</strong>
                      <span>ID: ${esc(p.id)} · ${esc(fol)}</span>
                    </div>
                    <span class="badge ${p.has_manage_task ? "badge-ok" : "badge-warn"}">${p.has_manage_task ? "MANAGE" : "Một phần"}</span>
                  </div>`;
              })
              .join("")}`
          )
          .join("")
      : `<div class="mini-note">Chưa có Page nào.</div>`;

    // Ad Account grouped by owning BM & Audiences
    const accSel = document.getElementById("accountSelect");
    if (accounts.length) {
      const accGroups = new Map();
      for (const a of accounts) {
        const label = a.business_name ? `${a.business_name}${a.business_id ? ` (${a.business_id})` : ""}` : "Khác / Tài khoản cá nhân";
        if (!accGroups.has(label)) accGroups.set(label, []);
        accGroups.get(label).push(a);
      }
      accSel.innerHTML = Array.from(accGroups.entries())
        .map(
          ([bmLabel, items]) => `
          <optgroup label="${esc(bmLabel)}">
            ${items
              .map((a) => `<option value="${esc(a.id)}" ${a.is_current ? "selected" : ""}>${esc(a.name || a.id)} (${esc(a.currency || "")})</option>`)
              .join("")}
          </optgroup>`
        )
        .join("");
    } else {
      accSel.innerHTML = `<option value="${esc(cockpit.active_account?.id || "")}">${esc(cockpit.active_account?.name || "Chưa có TKQC")}</option>`;
    }

    const aa = cockpit.active_account || {};
    const accBadge = document.getElementById("accountStatusBadge");
    accBadge.className = `badge ${aa.account_status === 1 ? "badge-ok" : "badge-err"}`;
    accBadge.textContent = aa.status_label || "Không rõ";
    const accBmText = aa.business_name ? `Thuộc BM: ${aa.business_name}` : "Chưa rõ BM";
    document.getElementById("accountMeta").textContent =
      `${accBmText} · ${aa.currency || ""} · Đã chi: ${aa.amount_spent_display || "—"} · Thẻ: ${aa.funding_source || "Chưa rõ"}`;

    document.getElementById("audienceSummary").textContent = auds.length
      ? `${auds.length} Custom Audience & Mở Ads Manager (bấm mở)`
      : "Custom Audience & Mở Ads Manager (bấm mở)";
    document.getElementById("audienceChips").innerHTML = auds.length
      ? auds.map((a) => `<span class="chip ok">${esc(a.name)} · ${esc(a.approximate_count_lower_bound ?? "?")}</span>`).join("")
      : `<span class="chip missing">Chưa có Custom Audience nào</span>`;

    const openAudEl = document.getElementById("openAudiencesLink");
    if (openAudEl) openAudEl.href = cockpit.audiences_manager_url || "#";
    const openAdsEl = document.getElementById("openAdsManagerLink");
    if (openAdsEl) openAdsEl.href = cockpit.ads_manager_url || "#";

    const infraHint = document.getElementById("infraSummaryHint");
    const infraSec = document.getElementById("infraAssetsSection");
    if (infraHint) {
      infraHint.textContent = `${tok.system_user_name || "Token"} · ${hasAll ? "Đủ quyền" : "Thiếu quyền"} · ${pages.length} Page · ${accounts.length} TKQC · ${auds.length} Tệp`;
    }
    if (infraSec && (!tok.has_ads_management || aa.account_status !== 1)) {
      infraSec.open = true;
    }
    renderResourceProjectsMap(cockpit);
    renderGlobalProjectShell();
    renderProjectFolders();
  }

  function renderResourceProjectsMap(cockpit) {
    const box = document.getElementById("resourceProjectsList");
    if (!box) return;
    const projects = cockpit.projects || [];
    if (!projects.length) {
      box.innerHTML = `<div class="empty">Chưa có Dự án nào trong cấu hình.</div>`;
      return;
    }
    const pagesMap = new Map((cockpit.pages || []).map((p) => [p.id, p]));
    const accountsMap = new Map((cockpit.accounts || []).map((a) => [a.id, a.name || a.id]));
    const pixelsMap = new Map((cockpit.available_pixels || []).map((px) => [px.id, px]));
    const camps = cockpit.campaigns || [];
    box.innerHTML = projects
      .map((p) => {
        const pid = p.project_id;
        const pCamps = camps.filter((c) => c.project_id === pid);
        const activeCamps = pCamps.filter((c) => c.effective_status === "ACTIVE").length;
        const tkqcFromConfig = (p.ad_account_ids || []).map((id) => accountsMap.get(id) || id);
        const tkqcFromCamps = pCamps.map((c) => c.account_name).filter(Boolean);
        const tkqcNames = Array.from(new Set(tkqcFromConfig.concat(tkqcFromCamps)));

        const pageObjs = (p.page_ids || []).map((id) => pagesMap.get(id) || { id, name: id, followers_count: 0, has_manage_task: false });
        const totalFol = pageObjs.reduce((s, pg) => s + Number(pg.followers_count || 0), 0);
        const pageSummary = pageObjs.length
          ? `${pageObjs.length} Page · ${totalFol.toLocaleString("en-US")} theo dõi`
          : "Chưa gắn Page";

        const pxIds = p.pixel_ids || [];
        const pxSummary = pxIds.length
          ? pxIds.map((id) => pixelsMap.get(id)?.name || id).join(", ")
          : "Chưa gắn Pixel";
        const budTxt = Number(p.monthly_budget_vnd || 0) > 0
          ? `${Math.round(Number(p.monthly_budget_vnd)).toLocaleString("vi-VN")}đ/tháng`
          : "Chưa đặt";

        let readyClass = "badge-warn";
        let readyLabel = "Thiếu cấu hình";
        if (activeCamps > 0 && pageObjs.length > 0 && pxIds.length > 0) {
          readyClass = "badge-ok";
          readyLabel = `Đang chạy (${activeCamps} camp)`;
        } else if (pageObjs.length > 0 && pxIds.length > 0) {
          readyClass = "badge-info";
          readyLabel = "Sẵn sàng chạy";
        } else if (pxIds.length === 0) {
          readyClass = "badge-warn";
          readyLabel = "Thiếu Pixel";
        }

        const pageDetailsHtml = pageObjs.length
          ? pageObjs
              .map((pg) => {
                const fol = Number(pg.followers_count || 0).toLocaleString("en-US");
                return `
                  <div class="mini-item">
                    <div class="mini-item-col">
                      <strong title="${esc(pg.name)}">${esc(pg.name)}</strong>
                      <span>ID: ${esc(pg.id)} · ${fol} theo dõi</span>
                    </div>
                    <span class="badge ${pg.has_manage_task ? "badge-ok" : "badge-warn"}">${pg.has_manage_task ? "MANAGE" : "Hạn chế"}</span>
                  </div>`;
              })
              .join("")
          : `<div class="mini-note">Chưa có Fanpage thuộc dự án này.</div>`;

        const pxDetailsHtml = pxIds.length
          ? pxIds
              .map((id) => {
                const px = pixelsMap.get(id);
                return `
                  <div class="mini-item">
                    <div class="mini-item-col">
                      <strong>${esc(px?.name || "Dataset / Pixel Meta")}</strong>
                      <span>ID: ${esc(id)}${px?.account_name ? ` · ${esc(px.account_name)}` : ""}</span>
                    </div>
                    <span class="badge badge-info">Pixel</span>
                  </div>`;
              })
              .join("")
          : `<div class="mini-note">Chưa gắn Pixel/Dataset cho dự án này.</div>`;

        const modelHuman = {
          SPA_MESSAGING: "Spa · Tin nhắn",
          PIXEL_ECOM: "E-com · Pixel Web",
          HYBRID: "Hỗn hợp · Web & Tin",
        }[p.model] || p.model;
        return `
          <article class="resource-proj-card">
            <div class="resource-proj-head">
              <div class="resource-proj-title-wrap">
                <strong>${esc(p.name)}</strong>
                <span class="resource-proj-sub" title="${esc(pid)} · ${esc(p.model)}">${esc(modelHuman)} · ${esc(pid)}</span>
              </div>
              <div class="resource-proj-badges">
                <span class="badge ${readyClass}">${esc(readyLabel)}</span>
              </div>
            </div>
            <div class="resource-proj-specs">
              <div class="resource-spec-row">
                <span class="resource-spec-label">Fanpage</span>
                <span class="resource-spec-val" title="${esc(pageObjs.map((x) => x.name).join(', '))}">${esc(pageSummary)}</span>
              </div>
              <div class="resource-spec-row">
                <span class="resource-spec-label">TKQC</span>
                <span class="resource-spec-val" title="${esc(tkqcNames.join(', '))}">${esc(tkqcNames.length ? tkqcNames.join(", ") : "Chưa có camp / TKQC")}</span>
              </div>
              <div class="resource-spec-row">
                <span class="resource-spec-label">Pixel</span>
                <span class="resource-spec-val" title="${esc(pxSummary)}">${esc(pxSummary)}</span>
              </div>
              <div class="resource-spec-row">
                <span class="resource-spec-label">Mục tiêu</span>
                <span class="resource-spec-val">${esc(budTxt)}</span>
              </div>
            </div>
            <details class="mini-drop">
              <summary>Chi tiết ${pageObjs.length} Page · ${pxIds.length} Pixel (bấm mở)</summary>
              <div class="mini-panel">
                ${pageDetailsHtml}
                ${pxDetailsHtml}
              </div>
            </details>
            <div class="resource-proj-foot">
              <span class="muted" style="font-size:11.5px;">${pCamps.length} chiến dịch trong lịch sử</span>
              <button class="btn btn-secondary btn-xs js-open-folder-from-assets" type="button" data-project="${esc(pid)}">Mở Folder Dự án →</button>
            </div>
          </article>`;
      })
      .join("");
  }

  function updateRedflagCounters() {
    const curProj = state.activeProjectId || "ALL";
    const wdAlerts = (state.watchdogDoc?.alerts || []).filter((a) => curProj === "ALL" || !a.project_id || a.project_id === curProj);
    const handoffItems = (state.cockpit?.handoff_items || []).filter((it) => curProj === "ALL" || !it.project_id || it.project_id === curProj);
    const total = wdAlerts.length + handoffItems.length;
    const opsBadge = document.getElementById("opsRedflagsBadge");
    if (opsBadge) {
      opsBadge.textContent = String(total);
      opsBadge.className = `badge ${total > 0 ? "badge-err" : "badge-ok"}`;
    }
    const navPill = document.getElementById("navRedflagPill");
    if (navPill) {
      navPill.textContent = String(total);
      navPill.classList.toggle("hidden", total === 0);
    }
    const alertsSec = document.getElementById("tab4AlertsSection");
    const alertsHint = document.getElementById("tab4AlertsHint");
    if (alertsSec) alertsSec.open = total > 0;
    if (alertsHint) {
      alertsHint.textContent = total > 0
        ? `${total} cảnh báo / cấu hình Meta cần kiểm tra ngay`
        : "Hệ thống đang ổn định — bấm để xem chi tiết ngưỡng & hàng đợi";
    }
  }

  function renderHandoff(cockpit) {
    const curProj = state.activeProjectId || "ALL";
    const items = (cockpit.handoff_items || []).filter((it) => {
      if (curProj === "ALL") return true;
      return !it.project_id || it.project_id === curProj;
    });
    const sec = document.getElementById("handoffSection");
    const listHtml = items
      .map(
        (it) => `
      <div class="handoff-item">
        <div>
          <strong>${esc(it.title)}</strong>
          <span>${esc(it.detail)}</span>
        </div>
        <a class="btn btn-warn btn-sm" href="${esc(it.url)}" target="_blank" rel="noopener noreferrer">${esc(it.action_label || "Mở Meta")}</a>
      </div>`
      )
      .join("");

    if (sec) {
      if (!items.length) {
        sec.classList.add("hidden");
      } else {
        sec.classList.remove("hidden");
        const cntEl = document.getElementById("handoffCountBadge");
        if (cntEl) cntEl.textContent = `${items.length} lưu ý`;
        const hl = document.getElementById("handoffList");
        if (hl) hl.innerHTML = listHtml;
      }
    }
    const redList = document.getElementById("handoffRedList");
    if (redList) {
      redList.innerHTML = items.length
        ? listHtml
        : `<div class="empty">Không có phiếu lỗi cấu hình nào trên Meta cho phạm vi Dự án hiện tại.</div>`;
    }
    updateRedflagCounters();
  }

  function renderCampaignHistory(cockpit) {
    const container = document.getElementById("campaignsTree");
    const items = cockpit.campaign_history || [];
    if (!items.length) {
      container.innerHTML = `<div class="empty">Chưa có lịch sử đợt lên camp nào trong Sổ cái tool.</div>`;
      return;
    }
    container.innerHTML = items
      .map((it) => {
        const badgeCls = it.status === "completed" ? "badge-ok" : it.status === "partial" ? "badge-warn" : "badge";
        return `
          <div class="adset-card" style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;">
            <div>
              <div class="adset-title-row">
                <span class="badge ${badgeCls}">${esc(it.status || "LOG")}</span>
                <strong>${esc(it.title)}</strong>
                ${it.matches_active_account ? `<span class="badge badge-ok">TKQC hiện tại</span>` : `<span class="badge">${esc(it.account_id)}</span>`}
              </div>
              <div class="adset-sub">
                ${esc(String(it.created_at || "").replace("T", " "))} · ${it.adset_count} nhóm · ${it.ad_count} bài · Mã đợt: ${esc(it.operation_key)}
                ${(it.campaign_ids || []).length ? ` · Campaign ID: ${esc(it.campaign_ids.join(", "))}` : ""}
              </div>
            </div>
            ${it.ads_manager_url ? `<a class="btn btn-secondary btn-sm" href="${esc(it.ads_manager_url)}" target="_blank" rel="noopener noreferrer">Mở TKQC</a>` : ""}
          </div>`;
      })
      .join("");
  }

  function syncWorkspaceMode() {
    const foldersEl = document.getElementById("projectFoldersView");
    const wsEl = document.getElementById("projectWorkspaceView");
    if (foldersEl) foldersEl.classList.add("hidden");
    if (wsEl) wsEl.classList.remove("hidden");
  }

  function updateWorkspaceBreadcrumb() {
    const curProj = state.activeProjectId || "ALL";
    const ap = getActiveProjectObject();
    const titleEl = document.getElementById("workspaceFolderTitle");
    const badgeEl = document.getElementById("workspaceModelBadge");
    const stripEl = document.getElementById("workspaceAccountsStrip");
    const camps = state.cockpit?.campaigns || [];
    const pagesMap = new Map((state.cockpit?.pages || []).map((pg) => [pg.id, pg.name]));

    if (titleEl) {
      titleEl.textContent = ap
        ? ap.name
        : curProj === "UNASSIGNED"
          ? "Chưa gán Dự án"
          : "Tổng hợp Tất cả Dự án";
    }
    if (badgeEl) {
      badgeEl.textContent = ap ? ap.model : curProj === "ALL" ? "Tất cả" : "Chưa gán";
    }
    if (stripEl) {
      const relevantCamps = curProj === "ALL" ? camps : camps.filter((c) => (c.project_id || "UNASSIGNED") === curProj);
      const tkqcList = Array.from(new Set(relevantCamps.map((c) => c.account_name).filter(Boolean)));
      const pgNames = ap ? (ap.page_ids || []).map((id) => pagesMap.get(id) || id) : [];
      const actCnt = relevantCamps.filter((c) => c.effective_status === "ACTIVE").length;
      const parts = [];
      parts.push(`TKQC chạy dự án: ${tkqcList.length ? tkqcList.join(", ") : "Chưa có camp"}`);
      if (pgNames.length) parts.push(`Fanpage: ${pgNames.join(", ")}`);
      parts.push(`${actCnt}/${relevantCamps.length} camp đang bật`);
      stripEl.textContent = parts.join(" · ");
    }
  }

  function renderProjectFolders() {
    const grid = document.getElementById("projectFoldersGrid");
    const metaEl = document.getElementById("foldersSummaryMeta");
    if (!grid) return;
    const projects = getAllProjectsList();
    const camps = state.cockpit?.campaigns || [];
    const pagesMap = new Map((state.cockpit?.pages || []).map((pg) => [pg.id, pg.name]));
    const breakdown = state.folderAnalyticsData?.project_breakdown || state.analyticsData?.project_breakdown || [];
    const bkMap = new Map(breakdown.map((b) => [b.project_id, b]));

    const folderIconSvg = `<span class="folder-icon-badge" aria-hidden="true"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/></svg></span>`;

    const items = [...projects];
    if (camps.some((c) => (c.project_id || "UNASSIGNED") === "UNASSIGNED")) {
      items.push({
        project_id: "UNASSIGNED",
        name: "Chưa gán Dự án",
        model: "OTHER",
        page_ids: [],
        pixel_ids: [],
        monthly_budget_vnd: 0,
      });
    }
    if (!items.length) {
      grid.innerHTML = `<div class="empty">Chưa có Folder Dự án nào — bấm "+ Tạo Folder Dự án" để khởi tạo.</div>`;
      return;
    }
    if (metaEl) {
      const actTotal = camps.filter((c) => c.effective_status === "ACTIVE").length;
      metaEl.textContent = `Hiện có ${projects.length} Folder Dự án · ${actTotal} chiến dịch đang chạy — bấm vào Folder để xem Camp, TKQC chạy, Biểu đồ hiệu quả tổng quan và Báo cáo chi tiết.`;
    }

    const folderTheme = (pid) => {
      if (pid === "khai-hoan-skincare") return "--folder-accent:#14b8a6;--folder-accent-soft:rgba(20,184,166,0.12);--folder-accent-border:rgba(20,184,166,0.34);";
      if (pid === "khai-hoan-derma") return "--folder-accent:#3b82f6;--folder-accent-soft:rgba(59,130,246,0.12);--folder-accent-border:rgba(59,130,246,0.34);";
      if (pid === "lyia-house") return "--folder-accent:#a78bfa;--folder-accent-soft:rgba(167,139,250,0.12);--folder-accent-border:rgba(167,139,250,0.34);";
      return "--folder-accent:#94a3b8;--folder-accent-soft:rgba(148,163,184,0.12);--folder-accent-border:rgba(148,163,184,0.28);";
    };

    grid.innerHTML = items
      .map((p) => {
        const pid = p.project_id;
        const pCamps = camps.filter((c) => (c.project_id || "UNASSIGNED") === pid);
        const actCnt = pCamps.filter((c) => c.effective_status === "ACTIVE").length;
        const tkqcNames = Array.from(new Set(pCamps.map((c) => c.account_name).filter(Boolean)));
        const pgNames = (p.page_ids || []).map((id) => pagesMap.get(id) || id);
        const bk = bkMap.get(pid);
        const spendTxt = bk ? `${Math.round(Number(bk.spend_vnd || 0) / 1000).toLocaleString("vi-VN")}k đ` : "Đang quét…";
        const resVal = bk
          ? p.model === "PIXEL_ECOM"
            ? `${Number(bk.purchases || 0).toLocaleString("vi-VN")} đơn`
            : `${Number(bk.messages || 0).toLocaleString("vi-VN")} tin / ${Number(bk.thruplay || 0).toLocaleString("vi-VN")} view`
          : `${pCamps.length} camp`;
        const alertBadge = bk && bk.alert_count > 0
          ? `<span class="badge badge-err">${bk.alert_count} phiếu đỏ</span>`
          : `<span class="badge ${actCnt > 0 ? "badge-ok" : ""}">${actCnt > 0 ? "Đang chạy" : "Tạm nghỉ"}</span>`;
        const budGoal = Number((bk && bk.monthly_budget_vnd) || p.monthly_budget_vnd || 0);
        const spentPct = bk && bk.budget_spent_pct !== null && bk.budget_spent_pct !== undefined ? Number(bk.budget_spent_pct) : null;
        const pacingPct = bk && bk.budget_pacing_pct !== null && bk.budget_pacing_pct !== undefined ? Number(bk.budget_pacing_pct) : null;
        const pacingTxt = budGoal > 0 && spentPct !== null
          ? `Đã tiêu: ${spentPct}% (${Math.round(budGoal / 1000000 * 10) / 10}tr) · Dự kiến tốc độ: ${pacingPct ?? 0}%`
          : budGoal > 0
            ? `Mục tiêu: ${Math.round(budGoal / 1000000 * 10) / 10}tr/tháng`
            : "Chưa đặt ngân sách tháng";
        const fillPct = spentPct !== null ? Math.min(100, Math.max(4, spentPct)) : (actCnt > 0 ? 18 : 0);
        const fillTone = pacingPct !== null && pacingPct > 110 ? "#fb7185" : pacingPct !== null && pacingPct >= 85 ? "#fbbf24" : "";
        const isCurrent = state.activeProjectId === pid && state.tab2Mode === "workspace";
        return `
          <button class="proj-folder-card ${isCurrent ? "active-folder" : ""}" style="${folderTheme(pid)}" type="button" data-open-folder="${esc(pid)}">
            <div class="proj-folder-head">
              <div class="proj-folder-title">${folderIconSvg}<span>${esc(p.name)}</span></div>
              <div style="display:flex;gap:5px;flex-wrap:wrap;justify-content:flex-end;">
                <span class="badge badge-info">${esc(p.model)}</span>
                ${alertBadge}
              </div>
            </div>
            <div class="proj-folder-stats">
              <div><span class="proj-folder-stat-label">Chi 7 ngày</span><strong class="proj-folder-stat-val">${esc(spendTxt)}</strong></div>
              <div><span class="proj-folder-stat-label">Kết quả 7d</span><strong class="proj-folder-stat-val">${esc(resVal)}</strong></div>
              <div><span class="proj-folder-stat-label">Camp đang bật</span><strong class="proj-folder-stat-val">${actCnt}/${pCamps.length}</strong></div>
            </div>
            <div class="proj-folder-pacing">
              <div class="proj-pacing-row"><span>${esc(pacingTxt)}</span><span>${pacingPct !== null ? `${pacingPct}%` : ""}</span></div>
              <div class="proj-pacing-track"><div class="proj-pacing-fill" style="width:${fillPct}%;${fillTone ? `background:${fillTone};` : ""}"></div></div>
            </div>
            <div class="proj-folder-resources">
              <span><strong>TKQC:</strong> ${esc(tkqcNames.length ? tkqcNames.join(", ") : "Chưa có camp")}</span>
              <span>· <strong>Page:</strong> ${esc(pgNames.length ? pgNames.join(", ") : "Chưa gắn")}</span>
            </div>
            <div class="proj-folder-foot">
              <span class="muted" style="font-weight:500;">${pCamps.length} chiến dịch · ${(p.pixel_ids || []).length} Pixel</span>
              <span>Mở Folder →</span>
            </div>
          </button>`;
      })
      .join("");
    syncWorkspaceMode();
  }

  async function loadFolderAnalyticsSummary() {
    try {
      const data = await apiGet("/api/meta/cockpit-analytics?date_preset=last_7d&campaign_status=ALL&ad_account_id=ALL");
      state.folderAnalyticsData = data;
      renderProjectFolders();
      renderGlobalProjectShell();
    } catch (_err) {
      // Non-blocking background enrichment for folder cards
    }
  }

  function openProjectFolder(pid) {
    selectGlobalProject(pid || "ALL");
  }

  function closeProjectFolders() {
    selectGlobalProject("ALL");
  }

  function renderCampaigns(cockpit) {
    updateWorkspaceBreadcrumb();
    const secEl = document.getElementById("workspaceCampaignsSec");
    const titleEl = document.getElementById("campaignsSecTitle");
    const subEl = document.getElementById("campaignsSub");
    const curProj = state.activeProjectId || "ALL";
    const wfMode = state.workflowMode || "OVERVIEW";
    const isOverview = wfMode === "OVERVIEW";
    if (secEl) secEl.classList.toggle("hidden", isOverview);

    const accFilter = state.tab2Mode === "workspace" && state.statsAccountId && state.statsAccountId !== "ALL"
      ? state.statsAccountId
      : "ALL";
    const activeProjObj = getActiveProjectObject();
    const activeWfMeta = WORKFLOW_META[wfMode];
    if (titleEl) {
      titleEl.textContent = isOverview
        ? "2. Chiến dịch & các TKQC chạy Dự án"
        : `2. Chiến dịch & Nhóm Live · ${activeWfMeta ? activeWfMeta.label : wfMode}`;
    }
    if (subEl) {
      subEl.textContent = !isOverview && activeWfMeta
        ? `Đang lọc đúng các Chiến dịch & Nhóm thuộc "${activeWfMeta.short}" — bật/tắt & sửa ngân sách tại chỗ.`
        : activeProjObj
          ? `Gom toàn bộ Camp thuộc Dự án "${activeProjObj.name}" (xuyên TKQC) — bật/tắt & sửa ngân sách tại chỗ.`
          : "Gom toàn bộ Camp & Nhóm theo từng Dự án (xuyên TKQC) — bật/tắt & sửa ngân sách tại chỗ.";
    }
    if (state.campFilter === "HISTORY") {
      renderCampaignHistory(cockpit);
      return;
    }
    const q = state.campSearch.trim().toLowerCase();
    const matchAdsetFilter = (s, c) => {
      if (isOverview) return true;
      if (classifyAdsetWorkflow(s, c) !== wfMode) return false;
      if (wfMode === "FUNNEL_3T" && state.purposeMode !== "ALL") {
        const ftag = String(s.funnel_tag || "").toUpperCase();
        const opt = String(s.optimization_goal || "").toUpperCase();
        if (state.purposeMode === "T1_VIDEO") return ftag === "T1" || opt === "THRUPLAY" || opt === "TWO_SECOND_CONTINUOUS_VIDEO_VIEWS";
        if (state.purposeMode === "T2_MESSAGES") return ftag === "T2" || (ftag !== "T1" && ftag !== "T3" && opt === "CONVERSATIONS");
        if (state.purposeMode === "T3_RETARGET") return ftag === "T3";
      }
      return true;
    };

    const list = (cockpit.campaigns || [])
      .map((c) => {
        if (curProj !== "ALL" && (c.project_id || "UNASSIGNED") !== curProj) return null;
        if (accFilter !== "ALL" && c.account_id && c.account_id !== accFilter) return null;
        if (state.campFilter === "ACTIVE" && c.effective_status !== "ACTIVE") return null;
        const filteredSets = (c.adsets || []).filter((s) => matchAdsetFilter(s, c));
        if (!isOverview && !filteredSets.length) return null;
        const copyCamp = isOverview ? c : { ...c, adsets: filteredSets };
        if (q) {
          const hay = [
            copyCamp.name,
            copyCamp.account_name || "",
            copyCamp.project_name || "",
            ...(copyCamp.adsets || []).flatMap((s) => [s.name, ...(s.ads || []).map((a) => a.name)]),
          ]
            .join(" ")
            .toLowerCase();
          if (!hay.includes(q)) return null;
        }
        return copyCamp;
      })
      .filter(Boolean);

    if (!state.campIdsInitialized) {
      for (const c of list) {
        if (c.effective_status === "ACTIVE") state.openCampIds.add(String(c.id));
      }
      state.campIdsInitialized = true;
    }

    const container = document.getElementById("campaignsTree");
    if (!list.length) {
      container.innerHTML = `<div class="empty">${isOverview ? "Không có chiến dịch nào thuộc Dự án / bộ lọc hiện tại." : `Chưa có chiến dịch nào thuộc Nghiệp vụ "${esc(activeWfMeta ? activeWfMeta.short : wfMode)}" ở trạng thái đang lọc.`}</div>`;
      if (!state.analyticsData) renderWorkflowCards(null);
      return;
    }

    function buildCampCardHtml(c) {
      const cid = String(c.id);
      const cur = c.currency || cockpit.active_account?.currency || "USD";
      const campOpen = Boolean(q) || state.expandAllAdsets || state.openCampIds.has(cid);
      const nextCampStatus = c.status === "ACTIVE" ? "PAUSED" : "ACTIVE";
      const allSets = c.adsets || [];
      const activeSetCount = allSets.filter((s) => s.effective_status === "ACTIVE").length;

      const adsetsHtml = allSets
        .map((s) => {
          const sid = String(s.id);
          const adsetOpen = Boolean(q) || state.expandAllAdsets || state.openAdsetIds.has(sid);
          const nextSetStatus = s.status === "ACTIVE" ? "PAUSED" : "ACTIVE";
          const t = s.targeting || {};
          const incChips = (t.included_audiences || [])
            .map((x) => `<span class="chip ok">Bao gồm: ${esc(x.name)}</span>`)
            .join("");
          const excChips = (t.excluded_audiences || [])
            .map((x) => `<span class="chip excl">Loại trừ: ${esc(x.name)}</span>`)
            .join("");
          const allAds = s.ads || [];
          const activeAdsCount = allAds.filter((a) => a.effective_status === "ACTIVE").length;
          const adSummaryBadge =
            s.effective_status === "ACTIVE" && allAds.length && activeAdsCount === 0
              ? `<span class="badge badge-warn">0/${allAds.length} bài bật</span>`
              : `<span class="badge">${activeAdsCount}/${allAds.length} bài chạy</span>`;

          const adsHtml = allAds
            .map((ad) => {
              const nextAdStatus = ad.status === "ACTIVE" ? "PAUSED" : "ACTIVE";
              return `
                <div class="ad-row">
                  <div>${statusBadge(ad.effective_status)} <strong>${esc(ad.name)}</strong></div>
                  <button class="btn btn-ghost btn-sm js-toggle" data-type="ad" data-id="${esc(ad.id)}" data-name="${esc(ad.name)}" data-status="${nextAdStatus}">
                    ${nextAdStatus === "ACTIVE" ? "Bật Ad" : "Dừng Ad"}
                  </button>
                </div>`;
            })
            .join("");
          const isDaily = s.budget_mode === "Hàng ngày";
          const minorNum = Number(s.budget_minor || 0);
          const majorDefault = cur === "USD" ? (minorNum / 100).toFixed(2) : String(minorNum);

          return `
            <details class="adset-card" data-adset-id="${esc(sid)}" ${adsetOpen ? "open" : ""}>
              <summary class="adset-head">
                <div class="adset-title-wrap">
                  <div class="adset-title-row">
                    <span class="caret" aria-hidden="true">▸</span>
                    ${statusBadge(s.effective_status)}
                    ${s.funnel_tag ? `<span class="badge">${esc(s.funnel_tag)}</span>` : ""}
                    <strong>${esc(s.name)}</strong>
                    ${adSummaryBadge}
                  </div>
                  <div class="adset-sub">
                    ${esc(s.optimization_goal)} · Ngân sách ${esc(s.budget_mode)}: <strong>${esc(s.budget_display)}</strong> (còn ${esc(s.budget_remaining_display)})
                  </div>
                </div>
                <div class="toolbar js-no-toggle">
                  <button class="btn btn-secondary btn-sm js-edit-budget"
                    data-id="${esc(s.id)}" data-name="${esc(s.name)}" data-mode="${isDaily ? "daily" : "lifetime"}"
                    data-cur="${esc(cur)}" data-val="${esc(majorDefault)}">
                    Sửa ngân sách
                  </button>
                  <button class="btn ${nextSetStatus === "ACTIVE" ? "btn-success" : "btn-warn"} btn-sm js-toggle"
                    data-type="adset" data-id="${esc(s.id)}" data-name="${esc(s.name)}" data-status="${nextSetStatus}">
                    ${nextSetStatus === "ACTIVE" ? "Bật nhóm" : "Tạm dừng"}
                  </button>
                </div>
              </summary>
              <div class="adset-body">
                <div class="adset-sub">
                  <strong>Vùng:</strong> ${esc(t.geo_summary)} (${esc(t.location_type_label || "Mặc định")})
                  <span class="badge ${t.geo_locked ? "badge-ok" : "badge-err"}">${esc(t.geo_lock_label || (t.geo_locked ? "Khóa cứng Vùng (geo=0)" : "Thiếu geo=0"))}</span> ·
                  <strong>Đối tượng:</strong> ${esc(t.gender_label)} ${esc(t.age_min)}–${esc(t.age_max)}
                  <span class="badge ${t.advantage_mode === "locked" ? "badge-ok" : "badge-warn"}">${esc(t.advantage_label || "Mặc định")}</span>
                </div>
                <div class="adset-sub" style="margin-top:3px;">
                  <strong>Sở thích / Hành vi:</strong> ${esc(t.detailed_targeting_summary || "Target rộng")} · <strong>Vị trí HT:</strong> ${esc((t.positions || []).join(", ") || "Mặc định")}
                </div>
                ${incChips || excChips ? `<div class="chip-row">${incChips}${excChips}</div>` : ""}
                <div class="ad-rows">${adsHtml || `<span class="muted">Chưa có quảng cáo nào.</span>`}</div>
              </div>
            </details>`;
        })
        .join("");

      const accTag = c.account_name ? `<span class="badge">${esc(c.account_name)} · ${esc(cur)}</span>` : "";
      return `
        <details class="camp-card" data-camp-id="${esc(cid)}" ${campOpen ? "open" : ""}>
          <summary class="camp-head">
            <div class="camp-title">
              <span class="caret" aria-hidden="true">▸</span>
              ${statusBadge(c.effective_status)}
              <strong>${esc(c.name)}</strong>
              ${accTag}
              <span class="badge">${esc(c.objective)}</span>
              <span class="badge">${activeSetCount}/${allSets.length} nhóm chạy</span>
            </div>
            <div class="toolbar js-no-toggle">
              <button class="btn ${nextCampStatus === "ACTIVE" ? "btn-success" : "btn-warn"} btn-sm js-toggle"
                data-type="campaign" data-id="${esc(c.id)}" data-name="${esc(c.name)}" data-status="${nextCampStatus}">
                ${nextCampStatus === "ACTIVE" ? "Bật Campaign" : "Tạm dừng Camp"}
              </button>
            </div>
          </summary>
          <div class="adset-list">${adsetsHtml || `<div class="muted">Chưa có nhóm quảng cáo.</div>`}</div>
        </details>`;
    }

    if (curProj !== "ALL") {
      container.innerHTML = list.map(buildCampCardHtml).join("");
      if (!state.analyticsData) renderWorkflowCards(null);
      return;
    }

    const groups = new Map();
    for (const c of list) {
      const pid = c.project_id || "UNASSIGNED";
      if (!groups.has(pid)) {
        groups.set(pid, {
          project_id: pid,
          name: c.project_name || "Chưa gán Dự án",
          model: c.project_model || "",
          camps: [],
        });
      }
      groups.get(pid).camps.push(c);
    }

    container.innerHTML = Array.from(groups.values())
      .map((g) => {
        const activeCnt = g.camps.filter((c) => c.effective_status === "ACTIVE").length;
        return `
          <section class="proj-group-section">
            <div class="proj-group-head">
              <div class="proj-group-title">
                <strong>${esc(g.name)}</strong>
                ${g.model ? `<span class="badge badge-info">${esc(g.model)}</span>` : ""}
                <span class="badge ${activeCnt > 0 ? "badge-ok" : ""}">${activeCnt}/${g.camps.length} camp bật</span>
              </div>
              ${g.project_id !== "UNASSIGNED" ? `<button class="btn btn-secondary btn-xs js-focus-project" type="button" data-project="${esc(g.project_id)}">Chỉ xem Dự án này</button>` : ""}
            </div>
            ${g.camps.map(buildCampCardHtml).join("")}
          </section>`;
      })
      .join("");
  }

  async function loadCockpit() {
    try {
      const data = await apiGet("/api/meta/cockpit");
      state.cockpit = data;
      renderTopStatus(data);
      renderReadinessCards(data);
      renderHandoff(data);
      renderCampaigns(data);
      renderProjectFolders();
      if ((data.warnings || []).length) {
        showToast(data.warnings[0], "info");
      }
      syncStatsAccountSelect(data.accounts || [], data.active_account?.id || "");
      loadFolderAnalyticsSummary();
      if (!state.watchdogLoaded) loadWatchdog(false);
      if (state.accessTier === "admin") loadDbWidgetSummary(false);
    } catch (err) {
      document.getElementById("serverDot").className = "dot err";
      document.getElementById("serverLabel").textContent = "Lỗi kết nối Meta";
      showToast(err.message, "err");
    }
  }

  function formatMoneyByCur(v, cur) {
    if (v === null || v === undefined || Number.isNaN(Number(v))) return "—";
    const c = String(cur || "USD").toUpperCase();
    if (c === "MIXED") return `${Number(v).toLocaleString("en-US", { maximumFractionDigits: 2 })} (đa tệ)`;
    if (c === "VND") return `${Math.round(Number(v)).toLocaleString("vi-VN")}đ`;
    return `$${Number(v).toFixed(2)}`;
  }

  function formatIntByCur(v, cur) {
    return Number(v || 0).toLocaleString(String(cur || "").toUpperCase() === "VND" ? "vi-VN" : "en-US");
  }

  function syncStatsAccountSelect(accounts, activeId) {
    const sel = document.getElementById("statsAccountSelect");
    if (!sel) return;
    const list = accounts || [];
    const current = state.statsAccountId || activeId || "";
    const groups = new Map();
    for (const a of list) {
      const bm = a.business_name ? `${a.business_name}${a.business_id ? ` (${a.business_id})` : ""}` : "Khác / Tài khoản cá nhân";
      if (!groups.has(bm)) groups.set(bm, []);
      groups.get(bm).push(a);
    }
    const opts = [`<option value="ALL" ${current === "ALL" ? "selected" : ""}>Tất cả TKQC (${list.length})</option>`];
    for (const [bm, items] of groups.entries()) {
      opts.push(
        `<optgroup label="${esc(bm)}">${items
          .map((a) => {
            const fullLbl = `${a.name || a.id} (${a.currency || ""})`;
            const shortLbl = `${safeSlice(a.name || a.id, 24)} (${a.currency || ""})`;
            return `<option value="${esc(a.id)}" title="${esc(fullLbl)}" ${a.id === current ? "selected" : ""}>${esc(shortLbl)}</option>`;
          })
          .join("")}</optgroup>`
      );
    }
    if (!list.length && activeId) {
      opts.push(`<option value="${esc(activeId)}" selected>${esc(activeId)}</option>`);
    }
    sel.innerHTML = opts.join("");
  }

  const WORKFLOW_META = {
    FUNNEL_3T: {
      label: "1. Phễu 3 Tầng Tin nhắn (T1 · T2 · T3)",
      short: "1. Phễu 3 Tầng",
      desc: "Video nuôi tệp (T1) → Thu hút Tin nhắn (T2) → Chốt ấm Retarget (T3)",
      theme: "--wf-accent:#14b8a6;--wf-soft:rgba(20,184,166,0.14);--wf-border:rgba(20,184,166,0.45);",
    },
    PIXEL_CONVERSION: {
      label: "2. Chạy Pixel / Chuyển đổi Web",
      short: "2. Chạy Pixel",
      desc: "Đo ViewContent → Add to Cart → Checkout → Đơn hàng & ROAS",
      theme: "--wf-accent:#a78bfa;--wf-soft:rgba(167,139,250,0.14);--wf-border:rgba(167,139,250,0.45);",
    },
    AWARENESS_VIDEO: {
      label: "3. Nhận biết & Phủ Video Thuần",
      short: "3. Nhận biết Video",
      desc: "Mở rộng Reach, kéo Hook 3s, ThruPlay & người xem sâu >75%",
      theme: "--wf-accent:#38bdf8;--wf-soft:rgba(56,189,248,0.14);--wf-border:rgba(56,189,248,0.45);",
    },
    LEAD_FORM: {
      label: "4. Thu Lead Form / Đăng ký",
      short: "4. Lead Form",
      desc: "Thu SĐT / Form trực tiếp trên Meta & kiểm soát Giá / Lead",
      theme: "--wf-accent:#f59e0b;--wf-soft:rgba(245,158,11,0.14);--wf-border:rgba(245,158,11,0.45);",
    },
    CRM_RETENTION: {
      label: "5. Khách cũ & Lookalike (CRM)",
      short: "5. CRM / LAL",
      desc: "Up-sell tệp SĐT khách cũ, Lookalike 1–2% & kiểm soát tần suất",
      theme: "--wf-accent:#ec4899;--wf-soft:rgba(236,72,153,0.14);--wf-border:rgba(236,72,153,0.45);",
    },
    OTHER: {
      label: "Tương tác / Traffic khác",
      short: "Khác",
      desc: "Chiến dịch tương tác bài viết, traffic hoặc chưa gắn nhãn nghiệp vụ",
      theme: "--wf-accent:#94a3b8;--wf-soft:rgba(148,163,184,0.14);--wf-border:rgba(148,163,184,0.38);",
    },
  };

  const PRIMARY_WORKFLOW_KEYS = ["FUNNEL_3T", "PIXEL_CONVERSION", "AWARENESS_VIDEO", "LEAD_FORM", "CRM_RETENTION"];

  function classifyAdWorkflow(r, dataOpt) {
    const data = dataOpt || state.analyticsData;
    const obj = String(r?.campaign_objective || "").toUpperCase();
    const opt = String(r?.optimization_goal || "").toUpperCase();
    const ptag = String(r?.purpose_tag || "").toUpperCase();
    const ftag = String(r?.funnel_tag || "").toUpperCase();
    const tg = (data?.adset_targets || {})[r?.adset_id]?.targeting || {};
    const incNames = (Array.isArray(r?.included_audiences) ? r.included_audiences : (tg.included_audiences || []))
      .map((a) => a.name || "")
      .join(" ");
    const crmHay = `${r?.campaign_name || ""} ${r?.adset_name || ""} ${r?.ad_name || ""} ${incNames}`;
    if (/(^|[^a-z0-9])(crm|lal|lookalike|kh[-_\s]?cu|khách cũ|upsell|up-sell|cskh|customer\s*list|tệp số|re-?engage)([^a-z0-9]|$)/i.test(crmHay)) {
      return "CRM_RETENTION";
    }
    const hasPixelSignal =
      Boolean(r?.pixel_id) ||
      ["OUTCOME_SALES", "CONVERSIONS"].includes(obj) ||
      opt.includes("OFFSITE_CONVERSIONS") ||
      Number(r?.purchases || 0) > 0 ||
      Number(r?.add_to_cart || 0) > 0 ||
      Number(r?.view_content || 0) > 0;
    const is3Tier =
      ["T1", "T2", "T3"].includes(ftag) ||
      ptag === "T2_MESSAGES" ||
      ptag === "T3_RETARGET" ||
      opt === "CONVERSATIONS";
    if (is3Tier) return "FUNNEL_3T";
    if (hasPixelSignal) return "PIXEL_CONVERSION";
    if (obj === "OUTCOME_LEADS" || obj === "LEAD_GENERATION" || (Number(r?.leads || 0) > 0 && ptag === "LEAD_SALES")) {
      return "LEAD_FORM";
    }
    if (
      ptag === "T1_VIDEO" ||
      ["OUTCOME_AWARENESS", "BRAND_AWARENESS", "REACH", "VIDEO_VIEWS"].includes(obj) ||
      ["THRUPLAY", "TWO_SECOND_CONTINUOUS_VIDEO_VIEWS", "REACH", "IMPRESSIONS", "AD_RECALL_LIFT"].includes(opt)
    ) {
      return "AWARENESS_VIDEO";
    }
    return "OTHER";
  }

  function classifyAdsetWorkflow(s, c) {
    return classifyAdWorkflow({
      campaign_objective: c?.objective || "",
      campaign_name: c?.name || "",
      adset_id: s?.id || "",
      adset_name: s?.name || "",
      optimization_goal: s?.optimization_goal || "",
      funnel_tag: s?.funnel_tag || "",
      pixel_id: s?.pixel_id || "",
      included_audiences: (s?.targeting || {}).included_audiences || [],
    });
  }

  function computeLiveWorkflowCounts() {
    const counts = new Map();
    [...PRIMARY_WORKFLOW_KEYS, "OTHER"].forEach((k) => {
      counts.set(k, { camps: new Set(), activeCamps: new Set(), adsets: 0, liveAds: 0 });
    });
    const curProj = state.activeProjectId || "ALL";
    const accFilter = state.tab2Mode === "workspace" && state.statsAccountId && state.statsAccountId !== "ALL"
      ? state.statsAccountId
      : "ALL";
    for (const c of (state.cockpit?.campaigns || [])) {
      if (curProj !== "ALL" && (c.project_id || "UNASSIGNED") !== curProj) continue;
      if (accFilter !== "ALL" && c.account_id && c.account_id !== accFilter) continue;
      for (const s of (c.adsets || [])) {
        const k = classifyAdsetWorkflow(s, c);
        const slot = counts.get(k);
        slot.camps.add(String(c.id));
        if (String(c.effective_status || "").toUpperCase() === "ACTIVE") {
          slot.activeCamps.add(String(c.id));
        }
        slot.adsets += 1;
        slot.liveAds += (s.ads || []).length;
      }
    }
    return counts;
  }

  const PURPOSE_META = {
    ALL: { label: "Tất cả 3 Tầng", short: "3 Tầng" },
    T1_VIDEO: { label: "T1 · Video & Nuôi tệp", short: "T1 Video" },
    T2_MESSAGES: { label: "T2 · Thu hút Tin nhắn", short: "T2 Tin nhắn" },
    T3_RETARGET: { label: "T3 · Chốt ấm & Retarget", short: "T3 Chốt ấm" },
    LEAD_SALES: { label: "Lead / Đơn hàng", short: "Lead/Đơn" },
    OTHER: { label: "Khác / Chưa phân loại", short: "Khác" },
  };

  function getFilteredStatsRows(data) {
    const q = String(state.statsSearch || "").trim().toLowerCase();
    const targets = data?.adset_targets || {};
    const wf = state.workflowMode || "OVERVIEW";
    return (data?.ads || []).filter((r) => {
      if (wf !== "OVERVIEW" && classifyAdWorkflow(r, data) !== wf) return false;
      if (wf === "FUNNEL_3T" && state.purposeMode !== "ALL" && r.purpose_tag !== state.purposeMode) return false;
      if (q) {
        const tg = targets[r.adset_id]?.targeting || {};
        const regs = (targets[r.adset_id]?.delivery_regions || []).map((x) => x.region).join(" ");
        const hay = `${r.ad_name || ""} ${r.adset_name || ""} ${r.campaign_name || ""} ${r.account_name || ""} ${tg.geo_summary || ""} ${tg.detailed_targeting_summary || ""} ${regs}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }

  function computeWorkflowBuckets(data) {
    const ads = data?.ads || [];
    const bucketMap = new Map();
    [...PRIMARY_WORKFLOW_KEYS, "OTHER"].forEach((k) => {
      bucketMap.set(k, {
        key: k,
        ads: 0,
        spend: 0,
        spendVnd: 0,
        impressions: 0,
        reach: 0,
        allClicks: 0,
        linkClicks: 0,
        msgs: 0,
        replied: 0,
        depth2: 0,
        v3s: 0,
        thru: 0,
        p75: 0,
        vc: 0,
        atc: 0,
        ic: 0,
        purchases: 0,
        revenue: 0,
        leads: 0,
        maxFreq: 0,
        alerts: 0,
      });
    });
    for (const r of ads) {
      const k = classifyAdWorkflow(r, data);
      const b = bucketMap.get(k);
      b.ads += 1;
      b.spend += Number(r.spend || 0);
      b.spendVnd += Number(r.spend_vnd || (r.currency === "VND" ? r.spend : Number(r.spend || 0) * 25400));
      b.impressions += Number(r.impressions || 0);
      b.reach += Number(r.reach || 0);
      b.allClicks += Number(r.all_clicks || Math.round((Number(r.ctr || 0) / 100) * Number(r.impressions || 0)));
      b.linkClicks += Number(r.link_clicks || 0);
      b.msgs += Number(r.messages || 0);
      b.replied += Number(r.msg_replied_7d || 0);
      b.depth2 += Number(r.msg_depth_2 || 0);
      b.v3s += Number(r.video_3s || 0);
      b.thru += Number(r.thruplay || 0);
      b.p75 += Number(r.video_p75 || 0);
      b.vc += Number(r.view_content || 0);
      b.atc += Number(r.add_to_cart || 0);
      b.ic += Number(r.initiate_checkout || 0);
      b.purchases += Number(r.purchases || 0);
      b.revenue += Number(r.revenue || 0);
      b.leads += Number(r.leads || 0);
      b.maxFreq = Math.max(b.maxFreq, Number(r.frequency || 0));
      if (["FATIGUE_FREQ", "PAUSE_CANDIDATE", "NO_EXCLUSION"].includes(r.signal)) b.alerts += 1;
    }
    return bucketMap;
  }

  function formatWorkflowOutcome(k, b, cur, fM, fI) {
    if (k === "FUNNEL_3T") {
      const cpr = b.msgs > 0 ? fM(b.spend / b.msgs) + "/tin" : "—";
      return `${fI(b.msgs)} tin (${cpr}) · ${fI(b.thru)} Thru`;
    }
    if (k === "PIXEL_CONVERSION") {
      const roas = b.spend > 0 && b.revenue > 0 ? `${(b.revenue / b.spend).toFixed(2)}x` : "—";
      return `${fI(b.purchases)} đơn · ${fI(b.atc)} ATC · ROAS ${roas}`;
    }
    if (k === "AWARENESS_VIDEO") {
      return `${fI(b.thru)} ThruPlay · ${fI(b.p75)} >75%`;
    }
    if (k === "LEAD_FORM") {
      const cpl = b.leads > 0 ? fM(b.spend / b.leads) + "/lead" : "—";
      return `${fI(b.leads)} Lead (${cpl})`;
    }
    if (k === "CRM_RETENTION") {
      const convTxt = b.purchases > 0 ? `${fI(b.purchases)} đơn` : `${fI(b.msgs)} tin`;
      return `${convTxt} · Freq max ${b.maxFreq.toFixed(2)}`;
    }
    return `${fI(b.reach)} người tiếp cận`;
  }

  function renderWorkflowCards(dataOpt) {
    const data = dataOpt || state.analyticsData || null;
    const cardsWrap = document.getElementById("workflowCardsWrap");
    const grid = document.getElementById("workflowCardsGrid");
    const activeBar = document.getElementById("workflowActiveBar");
    const activeTitleEl = document.getElementById("workflowActiveTitle");
    const activeDescEl = document.getElementById("workflowActiveDesc");
    const quickPillsEl = document.getElementById("workflowQuickPills");
    const campSec = document.getElementById("workspaceCampaignsSec");
    const detailSec = document.getElementById("workspaceDetailSec");
    const auditSec = document.getElementById("deliveryAuditSection");
    const briefEl = document.getElementById("aiBriefBox");
    const promptEl = document.getElementById("workflowSelectPrompt");
    const detailTitle = document.getElementById("statsDetailTitle");
    if (!grid) return;

    const cur = data?.mixed_currency ? "MIXED" : data?.currency || "USD";
    const fM = (v) => formatMoneyByCur(v, cur);
    const fI = (v) => formatIntByCur(v, cur);
    const bucketMap = computeWorkflowBuckets(data || { ads: [] });
    const liveMap = computeLiveWorkflowCounts();

    const keysToShow = [...PRIMARY_WORKFLOW_KEYS];
    if (bucketMap.get("OTHER").ads > 0 || (liveMap.get("OTHER")?.adsets || 0) > 0) keysToShow.push("OTHER");

    const wfMode = state.workflowMode || "OVERVIEW";
    const isOverview = wfMode === "OVERVIEW";

    const activeCards = [];
    const emptyPills = [];
    keysToShow.forEach((k) => {
      const meta = WORKFLOW_META[k] || WORKFLOW_META.OTHER;
      const b = bucketMap.get(k);
      const lv = liveMap.get(k) || { camps: new Set(), activeCamps: new Set(), adsets: 0, liveAds: 0 };
      const hasAny = b.ads > 0 || lv.adsets > 0;
      const campCount = lv.camps.size;
      const activeCampCount = lv.activeCamps.size;
      const adCountShow = b.ads > 0 ? b.ads : lv.liveAds;
      if (!hasAny && keysToShow.some((ok) => (bucketMap.get(ok)?.ads || 0) > 0 || (liveMap.get(ok)?.adsets || 0) > 0)) {
        emptyPills.push(`<button type="button" class="wf-quick-pill" data-workflow="${esc(k)}">${esc(meta.short)} (0)</button>`);
        return;
      }
      const spendTxt = data ? (cur === "MIXED" ? formatVndExact(b.spendVnd) : fM(b.spend)) : (hasAny ? "Đang tải…" : "—");
      const outcomeTxt = data
        ? formatWorkflowOutcome(k, b, cur, fM, fI)
        : hasAny
          ? `${activeCampCount}/${campCount} camp bật · ${lv.adsets} nhóm`
          : "Chưa có chiến dịch";
      const statusChip = b.alerts > 0
        ? `<span class="badge badge-err">${b.alerts} cảnh báo</span>`
        : activeCampCount > 0
          ? `<span class="badge badge-ok">${activeCampCount} bật · ${lv.adsets} nhóm</span>`
          : hasAny
            ? `<span class="badge">${lv.adsets} nhóm · ${adCountShow} bài</span>`
            : `<span class="badge">0 bài</span>`;
      activeCards.push(`
        <button class="workflow-card ${!hasAny ? "is-empty" : ""}" style="${meta.theme}" type="button" role="tab" aria-selected="false" data-workflow="${esc(k)}">
          <div class="workflow-card-head">
            <strong class="workflow-card-title">${esc(meta.label)}</strong>
            ${statusChip}
          </div>
          <div class="workflow-card-metrics">
            <span><strong>Chi:</strong> ${esc(spendTxt)}</span>
            <span><strong>KQ:</strong> ${esc(outcomeTxt)}</span>
          </div>
          <div class="workflow-card-foot">
            <span>${hasAny ? "Mở điều khiển Live →" : "Chưa có camp →"}</span>
            <span>${campCount ? `${campCount} camp · ` : ""}${adCountShow} bài</span>
          </div>
        </button>`);
    });
    const emptyStripHtml = emptyPills.length
      ? `<div class="wf-empty-row" style="grid-column:1 / -1;display:flex;flex-wrap:wrap;align-items:center;gap:6px;padding-top:4px;"><span class="muted" style="font-size:11.5px;">Chưa phát sinh số liệu:</span>${emptyPills.join("")}</div>`
      : "";
    grid.innerHTML = activeCards.join("") + emptyStripHtml;

    const chartsSec = document.getElementById("workspaceChartsSection");
    if (chartsSec) chartsSec.open = isOverview;

    const activeWfMeta = WORKFLOW_META[wfMode];
    if (cardsWrap) cardsWrap.classList.toggle("hidden", !isOverview);
    if (activeBar) activeBar.classList.toggle("hidden", isOverview);
    if (activeTitleEl && activeWfMeta) activeTitleEl.textContent = activeWfMeta.label;
    if (activeDescEl && activeWfMeta) activeDescEl.textContent = activeWfMeta.desc;
    if (quickPillsEl) {
      quickPillsEl.innerHTML = keysToShow
        .map((k) => {
          const meta = WORKFLOW_META[k] || WORKFLOW_META.OTHER;
          const b = bucketMap.get(k);
          const lv = liveMap.get(k);
          const cnt = b.ads > 0 ? b.ads : (lv?.liveAds || 0);
          return `<button type="button" class="wf-quick-pill ${wfMode === k ? "active" : ""}" data-workflow="${esc(k)}">${esc(meta.short)} (${cnt})</button>`;
        })
        .join("");
    }
    if (promptEl) promptEl.classList.toggle("hidden", !isOverview);
    if (campSec) campSec.classList.toggle("hidden", isOverview);
    if (detailSec) detailSec.classList.toggle("hidden", isOverview);
    if (auditSec) auditSec.classList.toggle("hidden", isOverview);
    if (briefEl && isOverview) briefEl.classList.add("hidden");
    if (detailTitle) {
      detailTitle.textContent = isOverview
        ? "Chi tiết Chiến dịch ▸ Nhóm ▸ Bài"
        : `Bảng chi tiết từng Bài · ${activeWfMeta ? activeWfMeta.short : wfMode}`;
    }
  }

  function renderWorkflowInsightPanel(data, rows) {
    const panel = document.getElementById("workflowInsightPanel");
    if (!panel) return;
    const wf = state.workflowMode || "OVERVIEW";
    if (wf === "OVERVIEW") {
      panel.classList.add("hidden");
      panel.innerHTML = "";
      return;
    }

    const cur = data?.mixed_currency ? "MIXED" : data?.currency || "USD";
    const fM = (v) => formatMoneyByCur(v, cur);
    const fI = (v) => formatIntByCur(v, cur);
    const sum = (fn) => rows.reduce((s, r) => s + Number(fn(r) || 0), 0);
    const spend = sum((r) => r.spend);
    const imp = sum((r) => r.impressions);
    const reach = sum((r) => r.reach);
    const clicks = sum((r) => r.link_clicks);
    const msgs = sum((r) => r.messages);
    const rep = sum((r) => r.msg_replied_7d);
    const d2 = sum((r) => r.msg_depth_2);
    const v3s = sum((r) => r.video_3s);
    const thru = sum((r) => r.thruplay);
    const p75 = sum((r) => r.video_p75);
    const vc = sum((r) => r.view_content);
    const atc = sum((r) => r.add_to_cart);
    const ic = sum((r) => r.initiate_checkout);
    const pur = sum((r) => r.purchases);
    const rev = sum((r) => r.revenue);
    const leads = sum((r) => r.leads);
    const pct = (a, b) => (b > 0 ? ((a / b) * 100).toFixed(1) + "%" : "—");

    let headTxt = "";
    let steps = [];
    if (wf === "FUNNEL_3T") {
      const wfAllRows = (data?.ads || []).filter((r) => classifyAdWorkflow(r, data) === "FUNNEL_3T");
      const sT1 = wfAllRows.filter((r) => r.purpose_tag === "T1_VIDEO").reduce((s, r) => s + Number(r.spend || 0), 0);
      const sT2 = wfAllRows.filter((r) => r.purpose_tag === "T2_MESSAGES").reduce((s, r) => s + Number(r.spend || 0), 0);
      const sT3 = wfAllRows.filter((r) => r.purpose_tag === "T3_RETARGET").reduce((s, r) => s + Number(r.spend || 0), 0);
      const sTot = sT1 + sT2 + sT3;
      const missingExcl = wfAllRows.filter((r) => r.purpose_tag === "T3_RETARGET" && r.has_exclusion === false && String(r.status || "").toUpperCase() === "ACTIVE").length;
      headTxt = `Cân bằng Phễu 3 Tầng: <strong>T1: ${pct(sT1, sTot)}</strong> · <strong>T2: ${pct(sT2, sTot)}</strong> · <strong>T3: ${pct(sT3, sTot)}</strong>${missingExcl ? ` · <span class="badge badge-err">${missingExcl} nhóm T3 thiếu loại trừ 365d</span>` : ""}`;
      steps = [
        { label: "1. T1 Nuôi tệp Video", val: `${fI(thru)} Thru`, sub: `${fI(p75)} xem >75% · Chi ${fM(sT1)}` },
        { label: "2. Tin nhắn bắt đầu", val: `${fI(msgs)} tin`, sub: msgs > 0 ? `${fM(spend / msgs)}/tin` : "Chưa có tin" },
        { label: "3. Chat 2 chiều thật", val: `${fI(rep)} chat`, sub: rep > 0 ? `${pct(rep, msgs)} hồi âm · ${fM(spend / rep)}/chat` : "Đợi đồng bộ" },
        { label: "4. Chat sâu ≥2 tin", val: `${fI(d2)} ca`, sub: msgs > 0 ? `${pct(d2, msgs)} khách hỏi sâu` : "—" },
      ];
    } else if (wf === "PIXEL_CONVERSION") {
      const roas = spend > 0 && rev > 0 ? (rev / spend).toFixed(2) + "x" : "—";
      headTxt = `Phễu Chuyển đổi Pixel Website (${rows.length} bài · ROAS ${roas})`;
      steps = [
        { label: "1. Click → Xem SP (VC)", val: `${fI(vc)} VC`, sub: `${fI(clicks)} link clicks (${pct(clicks, imp)} CTR)` },
        { label: "2. Thêm vào giỏ (ATC)", val: `${fI(atc)} ATC`, sub: `${pct(atc, vc)} từ Xem SP` },
        { label: "3. Bắt đầu thanh toán", val: `${fI(ic)} IC`, sub: `${pct(ic, atc)} từ Giỏ hàng` },
        { label: "4. Đơn hàng (Purchase)", val: `${fI(pur)} đơn`, sub: pur > 0 ? `${pct(pur, atc)} chốt từ ATC · ${fM(spend / pur)}/đơn` : "Chưa phát sinh đơn" },
      ];
    } else if (wf === "AWARENESS_VIDEO") {
      const cP75 = p75 > 0 ? fM(spend / p75) + "/người" : "—";
      headTxt = `Phễu Độ phủ & Chất lượng Video (${rows.length} bài · Chi ${fM(spend)})`;
      steps = [
        { label: "1. Độ phủ (Reach)", val: fI(reach), sub: `${fI(imp)} hiển thị · CPM ${fM(imp > 0 ? (spend / imp) * 1000 : 0)}` },
        { label: "2. Hook 3 giây đầu", val: pct(v3s, imp), sub: `${fI(v3s)} lượt xem 3s` },
        { label: "3. Xem trọn (ThruPlay)", val: fI(thru), sub: thru > 0 ? `${pct(thru, imp)} · ${fM(spend / thru)}/Thru` : "—" },
        { label: "4. Xem sâu >75%", val: fI(p75), sub: `Tạo tệp retarget: ${cP75}` },
      ];
    } else if (wf === "LEAD_FORM") {
      headTxt = `Hiệu quả Thu Lead Form (${rows.length} bài · Chi ${fM(spend)})`;
      steps = [
        { label: "1. Hiển thị & Tiếp cận", val: fI(imp), sub: `${fI(reach)} người tiếp cận` },
        { label: "2. Click mở Form", val: fI(clicks), sub: `CTR ${pct(clicks, imp)}` },
        { label: "3. Lead thu được", val: fI(leads), sub: `CVR Form: ${pct(leads, clicks)}` },
        { label: "4. Chi phí / Lead (CPL)", val: leads > 0 ? fM(spend / leads) : "—", sub: "Theo dõi thêm tỷ lệ nghe máy" },
      ];
    } else if (wf === "CRM_RETENTION") {
      const maxF = rows.reduce((m, r) => Math.max(m, Number(r.frequency || 0)), 0);
      headTxt = `Chăm sóc Khách cũ & Lookalike (${rows.length} bài · Freq max ${maxF.toFixed(2)})`;
      steps = [
        { label: "1. Độ phủ tệp CRM/LAL", val: fI(reach), sub: `Tần suất max: ${maxF.toFixed(2)} (ngưỡng 3.5)` },
        { label: "2. Tin nhắn quay lại", val: fI(msgs), sub: msgs > 0 ? `${fM(spend / msgs)}/tin` : "—" },
        { label: "3. Đơn hàng / Lead", val: fI(pur + leads), sub: rev > 0 ? `Doanh thu: ${fM(rev)}` : "Chưa ghi doanh thu" },
        { label: "4. ROAS tệp CRM/LAL", val: spend > 0 && rev > 0 ? `${(rev / spend).toFixed(2)}x` : "—", sub: `Chi tiêu: ${fM(spend)}` },
      ];
    } else {
      headTxt = `Chi tiết nhóm Tương tác / Khác (${rows.length} bài)`;
      steps = [
        { label: "Chi tiêu", val: fM(spend), sub: `${fI(imp)} hiển thị` },
        { label: "Click liên kết", val: fI(clicks), sub: `CTR ${pct(clicks, imp)}` },
      ];
    }

    panel.innerHTML = `
      <div class="wf-insight-head"><span>${headTxt}</span></div>
      <div class="wf-funnel-steps">
        ${steps.map((s) => `<div class="wf-step-card"><span class="wf-step-label">${esc(s.label)}</span><strong class="wf-step-val">${esc(s.val)}</strong><span class="wf-step-sub">${esc(s.sub)}</span></div>`).join("")}
      </div>`;
    panel.classList.remove("hidden");
  }

  function renderPurposeTabs(data) {
    const bar = document.getElementById("statsPurposeTabs");
    const is3T = state.workflowMode === "FUNNEL_3T";
    if (bar) bar.classList.toggle("hidden", !is3T);
    const baseRows = (data?.ads || []).filter((r) => classifyAdWorkflow(r, data) === "FUNNEL_3T");
    const counts = { ALL: baseRows.length, T1_VIDEO: 0, T2_MESSAGES: 0, T3_RETARGET: 0 };
    const alerts = { ALL: 0, T1_VIDEO: 0, T2_MESSAGES: 0, T3_RETARGET: 0 };
    for (const r of baseRows) {
      const isAlert = ["FATIGUE_FREQ", "PAUSE_CANDIDATE", "NO_EXCLUSION"].includes(r.signal);
      if (isAlert) alerts.ALL += 1;
      if (counts[r.purpose_tag] !== undefined) {
        counts[r.purpose_tag] += 1;
        if (isAlert) alerts[r.purpose_tag] += 1;
      }
    }
    document.querySelectorAll("#statsPurposeTabs .purpose-tab").forEach((btn) => {
      const p = btn.dataset.purpose;
      const isAct = p === state.purposeMode;
      btn.classList.toggle("active", isAct);
      btn.setAttribute("aria-selected", isAct ? "true" : "false");
      const baseTitle = {
        ALL: "Tất cả 3 Tầng",
        T1_VIDEO: "T1 · Video & Nuôi tệp",
        T2_MESSAGES: "T2 · Thu hút Tin nhắn",
        T3_RETARGET: "T3 · Chốt ấm & Retarget",
      }[p] || p;
      const cnt = counts[p] || 0;
      const dot = alerts[p] > 0 ? `<span class="purpose-alert-dot" title="${alerts[p]} cảnh báo"></span>` : "";
      btn.innerHTML = `${esc(baseTitle)} <span class="purpose-cnt">${cnt}</span>${dot}`;
    });
  }

  function getAllProjectsList() {
    return state.analyticsData?.projects || state.cockpit?.projects || state.inboxReport?.projects || [];
  }

  function getActiveProjectObject() {
    const pid = state.activeProjectId || "ALL";
    if (pid === "ALL") return null;
    return getAllProjectsList().find((p) => p.project_id === pid) || null;
  }

  function renderGlobalProjectShell() {
    const bar = document.getElementById("statsProjectTabs");
    const scopeEl = document.getElementById("globalProjectScope");
    const projects = getAllProjectsList();
    const breakdown = state.analyticsData?.project_breakdown || [];
    const bkMap = new Map(breakdown.map((b) => [b.project_id, b]));
    const snapCamps = state.cockpit?.campaigns || [];
    const curSel = state.activeProjectId || "ALL";

    if (bar) {
      const totalActiveCamps = snapCamps.filter((c) => c.effective_status === "ACTIVE").length;
      const totalVnd = breakdown.reduce((s, p) => s + Number(p.spend_vnd || 0), 0);
      const allChip = totalVnd > 0 ? `${Math.round(totalVnd / 1000).toLocaleString("vi-VN")}k` : `${totalActiveCamps} camp bật`;
      const pills = [
        `<button class="proj-tab ${curSel === "ALL" ? "active" : ""}" type="button" data-project="ALL">Tất cả Dự án <span class="purpose-cnt">${esc(allChip)}</span></button>`,
      ];
      for (const p of projects) {
        const pid = p.project_id;
        const bk = bkMap.get(pid);
        const pCamps = snapCamps.filter((c) => (c.project_id || "UNASSIGNED") === pid);
        const actCnt = pCamps.filter((c) => c.effective_status === "ACTIVE").length;
        const isAct = curSel === pid;
        let subChip = `${actCnt} camp`;
        if (bk && bk.spend_vnd > 0) {
          subChip = `${Math.round(bk.spend_vnd / 1000).toLocaleString("vi-VN")}k`;
          if (bk.monthly_budget_vnd > 0 && bk.budget_spent_pct !== null && bk.budget_spent_pct !== undefined) {
            subChip += ` · ${bk.budget_spent_pct}%`;
          } else if (bk.monthly_budget_vnd > 0 && bk.budget_pacing_pct !== null) {
            subChip += ` · dk ${bk.budget_pacing_pct}%`;
          }
        }
        const alertDot = bk && bk.alert_count > 0 ? `<span class="purpose-alert-dot" title="${bk.alert_count} cảnh báo"></span>` : "";
        pills.push(
          `<button class="proj-tab ${isAct ? "active" : ""}" type="button" data-project="${esc(pid)}" title="${esc(p.name)} (${esc(p.model)})"><span class="proj-tab-name">${esc(p.name)}</span><span class="proj-tab-meta"><span class="purpose-cnt">${esc(subChip)}</span>${alertDot}</span></button>`
        );
      }
      if (snapCamps.some((c) => (c.project_id || "UNASSIGNED") === "UNASSIGNED")) {
        const unCnt = snapCamps.filter((c) => (c.project_id || "UNASSIGNED") === "UNASSIGNED").length;
        pills.push(
          `<button class="proj-tab ${curSel === "UNASSIGNED" ? "active" : ""}" type="button" data-project="UNASSIGNED"><span class="proj-tab-name">Chưa gán Dự án</span><span class="proj-tab-meta"><span class="purpose-cnt">${unCnt} camp</span></span></button>`
        );
      }
      bar.innerHTML = pills.join("");
    }

    const ap = getActiveProjectObject();
    const inboxBadge = document.getElementById("inboxProjectBadge");
    if (inboxBadge) inboxBadge.textContent = ap ? ap.name : (curSel === "UNASSIGNED" ? "Chưa gán Dự án" : "Tất cả Dự án");
    const wdBadge = document.getElementById("watchdogProjectBadge");
    if (wdBadge) wdBadge.textContent = ap ? ap.name : (curSel === "UNASSIGNED" ? "Chưa gán Dự án" : "Tất cả Dự án");

    if (scopeEl) {
      if (!ap) {
        const pageCnt = (state.cockpit?.pages || []).length;
        const accCnt = (state.cockpit?.accounts || []).length;
        const actCnt = snapCamps.filter((c) => c.effective_status === "ACTIVE").length;
        scopeEl.innerHTML = `<span><strong>Phạm vi:</strong> Toàn bộ ${projects.length} Dự án · ${actCnt} camp chạy · ${pageCnt} Page · ${accCnt} TKQC — chọn Folder bên trái để lọc đồng bộ.</span>`;
      } else {
        const pagesMap = new Map((state.cockpit?.pages || []).map((pg) => [pg.id, pg.name]));
        const pgNames = (ap.page_ids || []).map((id) => pagesMap.get(id) || id);
        const pxCount = (ap.pixel_ids || []).length;
        const projCamps = snapCamps.filter((c) => c.project_id === ap.project_id);
        const tkqcNames = Array.from(new Set(projCamps.map((c) => c.account_name).filter(Boolean)));
        const budTxt = ap.monthly_budget_vnd > 0 ? `${Math.round(ap.monthly_budget_vnd).toLocaleString("vi-VN")}đ/th` : "Chưa đặt ngân sách";
        const modelLbl = { SPA_MESSAGING: "Spa · Tin nhắn", PIXEL_ECOM: "E-com · Pixel", HYBRID: "Hỗn hợp" }[ap.model] || ap.model;
        scopeEl.innerHTML = `
          <span class="badge badge-info">${esc(modelLbl)}</span>
          <span title="Page: ${esc(pgNames.join(", "))} | TKQC: ${esc(tkqcNames.join(", ") || "Chưa có")}"><strong>${esc(ap.name)}</strong> · ${pgNames.length} Page · ${tkqcNames.length || 0} TKQC · ${esc(budTxt)}</span>`;
      }
    }
  }

  function renderProjectBar(data) {
    renderGlobalProjectShell();
  }

  function approxVndText(val, cur, suffix = "") {
    if (String(cur || "").toUpperCase() !== "USD") return "";
    const n = Number(val);
    if (!Number.isFinite(n) || n <= 0) return "";
    const k = Math.round((n * 25400) / 1000);
    return ` (~${k.toLocaleString("vi-VN")}k${suffix})`;
  }

  function formatVndExact(vnd) {
    return `${Math.round(Number(vnd || 0)).toLocaleString("vi-VN")}đ`;
  }

  function renderClockBanner(data) {
    const box = document.getElementById("statsClockBanner");
    if (!box) return;
    const cp = data?.clock_pacing;
    if (!cp) {
      box.classList.add("hidden");
      return;
    }
    const cur = data?.mixed_currency ? "MIXED" : data?.currency || "USD";
    const fM = (v) => formatMoneyByCur(v, cur);
    const fI = (v) => formatIntByCur(v, cur);
    const spikes = cp.spiking_adsets || [];
    const spikeHtml = spikes.length
      ? spikes
          .map(
            (s) =>
              `<span class="badge badge-err">Cắn thốc ${Number(s.pacing_ratio || 0).toFixed(1)}x: ${esc(safeSlice(s.adset_name, 30))} (${esc(fM(s.today_spend))}/${esc(fM(s.daily_budget))}, 0 KQ)</span>`
          )
          .join(" ")
      : `<span class="badge badge-ok">Nhịp tiêu hôm nay ổn định</span>`;

    const ap = data?.active_project;
    const projPart = ap
      ? ` · <strong>Dự án:</strong> ${esc(ap.name)}${ap.monthly_budget_vnd > 0 ? ` (Dự kiến ${formatVndExact(ap.projected_month_vnd)} / mục tiêu ${formatVndExact(ap.monthly_budget_vnd)})` : ""}`
      : "";
    const tdDisplay = cur === "MIXED" ? formatVndExact(cp.today_spend_vnd || 0) : `${fM(cp.today_spend || 0)}${approxVndText(cp.today_spend || 0, cur)}`;

    box.innerHTML = `
      <div class="clock-pacing-left">
        <span><strong>Đồng hồ TKQC (${esc(cp.timezone_name || "UTC")}):</strong> Đã trôi <strong>${Number(cp.elapsed_day_pct || 0).toFixed(0)}% ngày</strong></span>
        <span>· <strong>Hôm nay:</strong> ${esc(tdDisplay)} · ${fI(cp.today_messages || 0)} tin · ${fI(cp.today_thruplay || 0)} ThruPlay</span>
        <span>${projPart}</span>
      </div>
      <div class="clock-pacing-right">${spikeHtml}</div>`;
    box.classList.remove("hidden");
  }

  function renderKpiStrip(data, rows) {
    const box = document.getElementById("statsKpis");
    const cur = data.mixed_currency ? "MIXED" : data.currency || "USD";
    const fMoney = (v) => formatMoneyByCur(v, cur);
    const fInt = (v) => formatIntByCur(v, cur);
    const cp = data.clock_pacing || {};

    const spend = rows.reduce((s, r) => s + Number(r.spend || 0), 0);
    const todaySpend = rows.reduce((s, r) => s + Number(r.today_spend || 0), 0);
    const todayMsgs = rows.reduce((s, r) => s + Number(r.today_messages || 0), 0);
    const todayThru = rows.reduce((s, r) => s + Number(r.today_thruplay || 0), 0);
    const imp = rows.reduce((s, r) => s + Number(r.impressions || 0), 0);
    const reach = rows.reduce((s, r) => s + Number(r.reach || 0), 0);
    const allClicks = rows.reduce((s, r) => s + Number(r.all_clicks || Math.round((Number(r.ctr || 0) / 100) * Number(r.impressions || 0))), 0);
    const linkClicks = rows.reduce((s, r) => s + Number(r.link_clicks || 0), 0);
    const msgs = rows.reduce((s, r) => s + Number(r.messages || 0), 0);
    const leads = rows.reduce((s, r) => s + Number(r.leads || 0), 0);
    const spendVnd = rows.reduce((s, r) => s + Number(r.spend_vnd || (r.currency === "VND" ? r.spend : Number(r.spend || 0) * 25400)), 0);
    const todaySpendVnd = rows.reduce((s, r) => s + Number(r.today_spend_vnd || (r.currency === "VND" ? r.today_spend : Number(r.today_spend || 0) * 25400)), 0);
    const vc = rows.reduce((s, r) => s + Number(r.view_content || 0), 0);
    const atc = rows.reduce((s, r) => s + Number(r.add_to_cart || 0), 0);
    const ic = rows.reduce((s, r) => s + Number(r.initiate_checkout || 0), 0);
    const purchases = rows.reduce((s, r) => s + Number(r.purchases || 0), 0);
    const revenue = rows.reduce((s, r) => s + Number(r.revenue || 0), 0);
    const v3s = rows.reduce((s, r) => s + Number(r.video_3s || 0), 0);
    const thru = rows.reduce((s, r) => s + Number(r.thruplay || 0), 0);
    const p75 = rows.reduce((s, r) => s + Number(r.video_p75 || 0), 0);
    const maxFreq = rows.reduce((m, r) => Math.max(m, Number(r.frequency || 0)), 0);
    const avgFreq = reach > 0 ? imp / reach : 0;
    const cpm = imp > 0 ? (spend / imp) * 1000 : 0;
    const ctr = imp > 0 ? (allClicks / imp) * 100 : 0;
    const cpc = linkClicks > 0 ? spend / linkClicks : null;
    const alertsCount = rows.filter((r) => ["FATIGUE_FREQ", "PAUSE_CANDIDATE", "NO_EXCLUSION"].includes(r.signal)).length;
    const noExclCount = rows.filter((r) => r.signal === "NO_EXCLUSION").length;

    const delta = data.half_period_delta || {};
    const deltaHtml = (pct, label) => {
      if (pct === null || pct === undefined || !delta.available) return "";
      const cls = pct >= 0 ? "delta-up" : "delta-down";
      const sign = pct >= 0 ? "+" : "";
      return `<span class="kpi-sub"><span class="${cls}">${sign}${pct}%</span> ${esc(label)}</span>`;
    };

    let cards = [];
    const wf = state.workflowMode || "OVERVIEW";
    if (wf === "AWARENESS_VIDEO" || (wf === "FUNNEL_3T" && state.purposeMode === "T1_VIDEO")) {
      const hookRate = imp > 0 ? ((v3s / imp) * 100).toFixed(2) : "0.00";
      const p75Rate = imp > 0 ? ((p75 / imp) * 100).toFixed(2) : "0.00";
      const costThru = thru > 0 ? spend / thru : null;
      const costP75 = p75 > 0 ? spend / p75 : null;
      cards = [
        { label: wf === "AWARENESS_VIDEO" ? "Chi tiêu Nhận biết Video" : "Chi tiêu Video T1", val: `${fMoney(spend)}${approxVndText(spend, cur)}`, sub: `Hôm nay: ${fMoney(todaySpend)} (${fInt(todayThru)} Thru)` },
        { label: "CPM TB (Giá/1k hiển thị)", val: fMoney(cpm), sub: `${fInt(imp)} hiển thị · ${fInt(reach)} người` },
        { label: "Hook Rate (Xem 3s / Imp)", val: `${hookRate}%`, sub: `${fInt(v3s)} lượt 3s` },
        { label: "ThruPlay & Giá / ThruPlay", val: `${fInt(thru)}`, sub: costThru !== null ? `${fMoney(costThru)} / ThruPlay` : "—" },
        { label: "Xem sâu >75% (Nuôi tệp)", val: `${fInt(p75)} (${p75Rate}%)`, sub: costP75 !== null ? `${fMoney(costP75)} / người >75%` : "Chất lượng tệp retarget" },
        { label: "Tần suất cao nhất", val: maxFreq.toFixed(2), sub: alertsCount ? `${alertsCount} cần chú ý` : "Ổn định", hot: maxFreq >= 2.8 },
      ];
    } else if (wf === "FUNNEL_3T" && state.purposeMode === "T2_MESSAGES") {
      const cpmMsg = msgs > 0 ? spend / msgs : null;
      cards = [
        { label: "Chi tiêu Thu hút Tin nhắn", val: `${fMoney(spend)}${approxVndText(spend, cur)}`, sub: `Hôm nay: ${fMoney(todaySpend)} · ${fInt(todayMsgs)} tin` },
        { label: "Tin nhắn bắt đầu", val: fInt(msgs), sub: `${fInt(reach)} người${leads > 0 ? ` · +${fInt(leads)} Lead` : ""}` },
        { label: "Giá / Tin nhắn TB", val: cpmMsg !== null ? fMoney(cpmMsg) : "—", sub: cpmMsg !== null ? `Quy đổi${approxVndText(cpmMsg, cur, "/tin")}` : "Chưa có tin" },
        { label: "CPM & CTR TB", val: `${fMoney(cpm)} · ${ctr.toFixed(2)}%`, sub: `CPC link: ${cpc !== null ? fMoney(cpc) : "—"}` },
        { label: "Tần suất cao nhất T2", val: maxFreq.toFixed(2), sub: `TB ${avgFreq.toFixed(2)}`, hot: maxFreq >= 2.5 },
        { label: "Cần xử lý T2", val: `${alertsCount} bài`, sub: alertsCount ? "Mỏi tệp hoặc 0 tin" : "Đang ổn định", hot: alertsCount > 0 },
      ];
    } else if (wf === "FUNNEL_3T" && state.purposeMode === "T3_RETARGET") {
      const cpmMsg = msgs > 0 ? spend / msgs : null;
      cards = [
        { label: "Chi tiêu Chốt ấm T3", val: `${fMoney(spend)}${approxVndText(spend, cur)}`, sub: `Hôm nay: ${fMoney(todaySpend)} (${fInt(todayMsgs)} tin)` },
        { label: "Tin nhắn từ tệp ấm", val: fInt(msgs), sub: cpmMsg !== null ? `${fMoney(cpmMsg)}/tin${approxVndText(cpmMsg, cur)}` : "Chưa có tin từ tệp ấm" },
        { label: "Tiếp cận & Tần suất", val: `${fInt(reach)} · ${avgFreq.toFixed(2)}`, sub: `Max: ${maxFreq.toFixed(2)} (ngưỡng 3.5)`, hot: maxFreq >= 3.5 },
        { label: "Kiểm tra Loại trừ", val: noExclCount ? `${noExclCount} thiếu` : "Đủ loại trừ", sub: "Đã nhắn tin 365d", hot: noExclCount > 0 },
        { label: "CTR tệp ấm", val: `${ctr.toFixed(2)}%`, sub: `CPM ${fMoney(cpm)}` },
        { label: "Cần xử lý T3", val: `${alertsCount} bài`, sub: alertsCount ? "Kiểm tra đốt sáng / sáng sớm" : "Tệp ấm khỏe", hot: alertsCount > 0 },
      ];
    } else if (wf === "PIXEL_CONVERSION") {
      const cpa = purchases > 0 ? spend / purchases : null;
      const roas = spend > 0 && revenue > 0 ? (revenue / spend).toFixed(2) + "x" : "—";
      cards = [
        { label: "Chi tiêu Chạy Pixel", val: cur === "MIXED" ? formatVndExact(spendVnd) : `${fMoney(spend)}${approxVndText(spend, cur)}`, sub: `${rows.length} bài · H.nay ${cur === "MIXED" ? formatVndExact(todaySpendVnd) : fMoney(todaySpend)}` },
        { label: "Phễu Pixel (VC / ATC / IC)", val: `${fInt(vc)} / ${fInt(atc)} / ${fInt(ic)}`, sub: `Xem SP · Thêm giỏ · Thanh toán` },
        { label: "Đơn hàng Pixel", val: fInt(purchases), sub: revenue > 0 ? `Doanh thu: ${fMoney(revenue)}` : "Chưa ghi nhận doanh thu" },
        { label: "Giá / Đơn & ROAS", val: `${cpa !== null ? fMoney(cpa) : "—"} · ${roas}`, sub: atc > 0 ? `Tỷ lệ chốt ATC→Đơn: ${((purchases / atc) * 100).toFixed(1)}%` : "—" },
        { label: "CPM & CTR TB", val: `${fMoney(cpm)} · ${ctr.toFixed(2)}%`, sub: `Click link: ${fInt(linkClicks)} · Max Freq ${maxFreq.toFixed(2)}` },
        { label: "Cần xử lý Pixel", val: `${alertsCount} bài`, sub: alertsCount ? "Kiểm tra Pixel / CTR" : "Ổn định", hot: alertsCount > 0 },
      ];
    } else if (wf === "LEAD_FORM") {
      const cpl = leads > 0 ? spend / leads : null;
      cards = [
        { label: "Chi tiêu Thu Lead Form", val: cur === "MIXED" ? formatVndExact(spendVnd) : `${fMoney(spend)}${approxVndText(spend, cur)}`, sub: `${rows.length} bài · H.nay ${cur === "MIXED" ? formatVndExact(todaySpendVnd) : fMoney(todaySpend)}` },
        { label: "Tổng Lead thu được", val: fInt(leads), sub: `${fInt(linkClicks)} click link` },
        { label: "Giá / Lead TB", val: cpl !== null ? fMoney(cpl) : "—", sub: cpl !== null ? `Quy đổi${approxVndText(cpl, cur, "/lead")}` : "Chưa có Lead" },
        { label: "CPM & CTR TB", val: `${fMoney(cpm)} · ${ctr.toFixed(2)}%`, sub: `${fInt(reach)} người · ${fInt(imp)} HT` },
        { label: "Tần suất cao nhất", val: maxFreq.toFixed(2), sub: `TB ${avgFreq.toFixed(2)}` },
        { label: "Cần xử lý", val: `${alertsCount} bài`, sub: alertsCount ? "Kiểm tra Form / Giá Lead" : "Ổn định", hot: alertsCount > 0 },
      ];
    } else {
      const cprMsg = msgs > 0 ? spend / msgs : null;
      const s = data.summary || {};
      const showTotalSeriesDelta = wf === "OVERVIEW" && !String(state.statsSearch || "").trim();
      const leadNote = leads > 0 ? ` · +${fInt(leads)} Lead` : "";
      const pxNote = purchases > 0 || atc > 0 ? ` · ${fInt(atc)} ATC / ${fInt(purchases)} Đơn` : "";
      const spikeCnt = (cp.spiking_adsets || []).length;
      const mainToday = cur === "MIXED" ? formatVndExact(todaySpendVnd) : `${fMoney(todaySpend)}${approxVndText(todaySpend, cur)}`;
      const mainSpend = cur === "MIXED" ? formatVndExact(spendVnd) : `${fMoney(spend)}${approxVndText(spend, cur)}`;
      const msgPriceStr = cur === "MIXED" && msgs > 0 ? `${formatVndExact(spendVnd / msgs)}/tin` : (cprMsg !== null ? `${fMoney(cprMsg)}/tin${approxVndText(cprMsg, cur)}` : "Chưa có tin");
      cards = [
        { label: "Hôm nay (giờ TKQC)", val: mainToday, sub: `Qua ${Number(cp.elapsed_day_pct || 0).toFixed(0)}% ngày · ${fInt(todayMsgs)} tin · ${fInt(todayThru)} Thru` },
        { label: "Chi tiêu kỳ lọc", val: mainSpend, subHtml: showTotalSeriesDelta ? deltaHtml(delta.spend_daily_pct, "vs nửa đầu kỳ") : `<span class="kpi-sub">${rows.length} bài quảng cáo</span>` },
        { label: "Kết quả (Tin / Lead / Pixel)", val: `${fInt(msgs)} tin`, sub: `${msgPriceStr}${leadNote}${pxNote}` },
        { label: "CPM & CTR TB", val: `${cur === "MIXED" ? "Đa tệ" : fMoney(cpm)} · ${ctr.toFixed(2)}%`, sub: `${fInt(reach)} người · ${fInt(imp)} HT` },
        { label: "ThruPlay / Xem >75%", val: `${fInt(thru)} / ${fInt(p75)}`, sub: `Hook 3s: ${imp > 0 ? ((v3s / imp) * 100).toFixed(1) : "0.0"}%` },
        { label: "Cần xử lý ngay", val: `${alertsCount + spikeCnt} cảnh báo`, sub: `Freq max: ${Number(maxFreq || s.max_frequency || 0).toFixed(2)}${spikeCnt ? ` · ${spikeCnt} cắn thốc` : ""}`, hot: (alertsCount + spikeCnt) > 0 },
      ];
    }

    box.innerHTML = cards
      .map(
        (c) => `
      <article class="kpi">
        <span class="kpi-label">${esc(c.label)}</span>
        <strong class="kpi-val ${c.hot ? "freq-hot" : ""}">${esc(c.val)}</strong>
        ${c.subHtml ? c.subHtml : `<span class="kpi-sub">${esc(c.sub || "")}</span>`}
      </article>`
      )
      .join("");
  }

  function renderDailyChart(data) {
    const box = document.getElementById("dailyChartBox");
    const titleEl = document.getElementById("dailyChartTitle");
    const legEl = document.getElementById("dailyChartLegend");
    const byPurpose = data?.daily_series_by_purpose || {};
    const usePurpose = state.purposeMode !== "ALL" && Array.isArray(byPurpose[state.purposeMode]) && byPurpose[state.purposeMode].length > 0;
    const series = usePurpose ? byPurpose[state.purposeMode] : (data?.daily_series || []);
    const cur = data?.mixed_currency ? "MIXED" : data?.currency || "USD";

    let lineKey = "messages";
    let lineLabel = "Tin nhắn";
    const wf = state.workflowMode || "OVERVIEW";
    if (wf === "AWARENESS_VIDEO" || (wf === "FUNNEL_3T" && state.purposeMode === "T1_VIDEO")) {
      lineKey = "thruplay";
      lineLabel = "ThruPlay";
    } else if (wf === "PIXEL_CONVERSION" || wf === "LEAD_FORM") {
      lineKey = "conv";
      lineLabel = wf === "PIXEL_CONVERSION" ? "Đơn Pixel" : "Lead";
    }
    const pShort = state.purposeMode !== "ALL" ? ` (${(PURPOSE_META[state.purposeMode] || {}).short || state.purposeMode})` : "";
    titleEl.textContent = `Xu hướng ngày${pShort} — Chi tiêu & ${lineLabel}`;
    legEl.innerHTML = `<span><i class="leg-dot bar"></i> Chi tiêu</span><span><i class="leg-dot line"></i> ${esc(lineLabel)}</span>`;

    if (!series || !series.length) {
      box.innerHTML = `<div class="empty">Chưa có dữ liệu theo ngày trong khoảng thời gian này.</div>`;
      return;
    }
    const lineVal = (d) => (lineKey === "conv" ? Number(d.leads || 0) + Number(d.purchases || 0) : Number(d[lineKey] || 0));
    const W = 640;
    const H = 155;
    const padL = 46;
    const padR = 36;
    const padT = 18;
    const padB = 28;
    const plotW = W - padL - padR;
    const plotH = H - padT - padB;
    const maxSpend = Math.max(...series.map((d) => Number(d.spend || 0)), 1);
    const maxLine = Math.max(...series.map(lineVal), 1);
    const stepX = plotW / series.length;
    const barW = Math.min(28, Math.max(8, stepX * 0.56));
    const fmtM = (v) => (cur === "VND" ? `${Math.round(v / 1000)}k` : cur === "MIXED" ? `${Math.round(v)}` : `$${Number(v).toFixed(2)}`);

    const gridLines = [0, 0.5, 1]
      .map((ratio) => {
        const y = padT + plotH * (1 - ratio);
        const label = fmtM(maxSpend * ratio);
        return `
          <line x1="${padL}" y1="${y.toFixed(1)}" x2="${W - padR}" y2="${y.toFixed(1)}" stroke="#23324d" stroke-dasharray="3 3" />
          <text x="${padL - 6}" y="${(y + 4).toFixed(1)}" text-anchor="end" fill="#8ea0bd" font-size="10">${esc(label)}</text>`;
      })
      .join("");

    const bars = series
      .map((d, i) => {
        const cx = padL + stepX * i + stepX / 2;
        const h = (Number(d.spend || 0) / maxSpend) * plotH;
        const y = padT + plotH - h;
        const dateShort = String(d.date || "").slice(5);
        const showLabel = series.length <= 10 || i % Math.ceil(series.length / 8) === 0 || i === series.length - 1;
        return `
          <g>
            <rect x="${(cx - barW / 2).toFixed(1)}" y="${y.toFixed(1)}" width="${barW.toFixed(1)}" height="${Math.max(1.5, h).toFixed(1)}" rx="3" fill="rgba(59,130,246,0.72)">
              <title>${esc(d.date)} · Chi: ${esc(formatMoneyByCur(d.spend, cur))} · Tin: ${d.messages} · ThruPlay: ${d.thruplay}</title>
            </rect>
            ${showLabel ? `<text x="${cx.toFixed(1)}" y="${H - 8}" text-anchor="middle" fill="#8ea0bd" font-size="10">${esc(dateShort)}</text>` : ""}
          </g>`;
      })
      .join("");

    const pts = series.map((d, i) => {
      const cx = padL + stepX * i + stepX / 2;
      const v = lineVal(d);
      const y = padT + plotH - (v / maxLine) * plotH;
      return { cx, y, d, v };
    });
    const poly = pts.map((p) => `${p.cx.toFixed(1)},${p.y.toFixed(1)}`).join(" ");
    const baseY = (padT + plotH).toFixed(1);
    const areaPath = pts.length > 1
      ? `M ${pts[0].cx.toFixed(1)},${baseY} L ${pts.map((p) => `${p.cx.toFixed(1)},${p.y.toFixed(1)}`).join(" L ")} L ${pts[pts.length - 1].cx.toFixed(1)},${baseY} Z`
      : "";
    const dots = pts
      .map(
        (p, i) => `
      <circle cx="${p.cx.toFixed(1)}" cy="${p.y.toFixed(1)}" r="4" fill="#34d399" stroke="#06080d" stroke-width="1.5" />
      <text x="${p.cx.toFixed(1)}" y="${Math.max(11, p.y - 8).toFixed(1)}" text-anchor="middle" fill="#6ee7b7" font-size="10" font-weight="700">${p.v > 0 ? p.v : ""}</text>
      <rect class="js-chart-hover" data-idx="${i}" x="${(padL + stepX * i).toFixed(1)}" y="${padT}" width="${stepX.toFixed(1)}" height="${plotH}" fill="transparent" style="cursor:crosshair;" />`
      )
      .join("");

    box.innerHTML = `
      <svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="Biểu đồ xu hướng theo ngày">
        <defs>
          <linearGradient id="dailyAreaGrad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="#10b981" stop-opacity="0.28"/>
            <stop offset="100%" stop-color="#10b981" stop-opacity="0.0"/>
          </linearGradient>
        </defs>
        ${gridLines}
        ${bars}
        ${areaPath ? `<path d="${areaPath}" fill="url(#dailyAreaGrad)" />` : ""}
        <polyline fill="none" stroke="#34d399" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round" points="${poly}" />
        ${dots}
      </svg>
      <div id="dailyChartTooltip" class="chart-tooltip hidden"></div>`;

    const tip = document.getElementById("dailyChartTooltip");
    box.querySelectorAll(".js-chart-hover").forEach((rect) => {
      rect.addEventListener("mouseenter", (ev) => {
        if (!tip) return;
        const p = pts[Number(rect.dataset.idx)];
        if (!p) return;
        const spStr = formatMoneyByCur(p.d.spend, cur);
        const unitCost = p.v > 0 ? ` · ${formatMoneyByCur(Number(p.d.spend || 0) / p.v, cur)}/KQ` : "";
        tip.innerHTML = `<strong>${esc(p.d.date)}</strong><br>Chi: ${esc(spStr)} · ${p.v} ${esc(lineLabel)}${esc(unitCost)}`;
        tip.style.left = `${(p.cx / W) * 100}%`;
        tip.style.top = `${Math.max(24, (p.y / H) * 100)}%`;
        tip.classList.remove("hidden");
      });
      rect.addEventListener("mouseleave", () => {
        if (tip) tip.classList.add("hidden");
      });
    });
  }

  function renderGroupComparisonChart(data) {
    const box = document.getElementById("funnelChartBox");
    const titleEl = document.getElementById("groupChartTitle");
    if (!data) return;

    document.querySelectorAll("[data-chart-group]").forEach((b) => {
      b.classList.toggle("active", b.dataset.chartGroup === state.chartGroupMode);
    });

    if (state.chartGroupMode === "project") {
      titleEl.textContent = "Phân bổ theo Dự án (Quy đổi VNĐ · Xuyên TKQC)";
      const projs = (data.project_breakdown || []).filter((p) => p.ads_count > 0 || p.spend_vnd > 0);
      if (!projs.length) {
        box.innerHTML = `<div class="empty">Chưa có chi tiêu theo Dự án trong kỳ này.</div>`;
        return;
      }
      box.innerHTML = projs
        .map((p) => {
          const alertChip = p.alert_count > 0 ? `<span class="badge badge-err">${p.alert_count} cảnh báo</span>` : `<span class="badge badge-ok">Ổn</span>`;
          const budTxt = p.monthly_budget_vnd > 0 ? `<span>Mục tiêu tháng: ${formatVndExact(p.monthly_budget_vnd)} (dự kiến ${p.budget_pacing_pct || 0}%)</span>` : "";
          const kqTxt = p.model === "PIXEL_ECOM"
            ? `${p.add_to_cart || 0} ATC · ${p.purchases || 0} Đơn${p.roas > 0 ? ` (${p.roas}x ROAS)` : ""}`
            : `${p.messages || 0} tin (${p.cost_per_message_vnd ? formatVndExact(p.cost_per_message_vnd) + "/tin" : "—"}) · ${p.thruplay || 0} Thru`;
          return `
            <div class="funnel-row">
              <div class="funnel-row-head">
                <strong>${esc(p.name)} <span class="badge">${esc(p.model)}</span></strong>
                <span>${esc(formatVndExact(p.spend_vnd))} (${p.spend_share_pct}%) ${alertChip}</span>
              </div>
              <div class="funnel-track"><div class="funnel-fill" style="width:${Math.max(3, Math.min(100, Number(p.spend_share_pct || 0)))}%"></div></div>
              <div class="funnel-row-meta">
                <span>${esc(kqTxt)}</span>
                ${budTxt}
                <span>${p.account_names?.length ? esc(p.account_names.join(", ")) : "0 TKQC"}</span>
              </div>
            </div>`;
        })
        .join("");
      return;
    }

    if (state.chartGroupMode === "tkqc") {
      titleEl.textContent = "Phân bổ theo từng Tài khoản quảng cáo (TKQC)";
      const accs = data.account_breakdown || [];
      if (!accs.length) {
        box.innerHTML = `<div class="empty">Chưa có dữ liệu TKQC.</div>`;
        return;
      }
      box.innerHTML = accs
        .map((a) => {
          const curA = a.currency || "USD";
          const fM = (v) => formatMoneyByCur(v, curA);
          const fI = (v) => formatIntByCur(v, curA);
          const alertChip = a.alert_count > 0 ? `<span class="badge badge-err">${a.alert_count} cảnh báo</span>` : `<span class="badge badge-ok">Ổn</span>`;
          return `
            <div class="funnel-row">
              <div class="funnel-row-head">
                <strong>${esc(a.account_name)}${a.business_name ? ` · ${esc(a.business_name)}` : ""}</strong>
                <span>${esc(fM(a.spend))} (${a.spend_share_pct}%) ${alertChip}</span>
              </div>
              <div class="funnel-track"><div class="funnel-fill" style="width:${Math.max(3, Math.min(100, Number(a.spend_share_pct || 0)))}%"></div></div>
              <div class="funnel-row-meta">
                <span>${fI(a.messages)} tin (${a.cost_per_message !== null ? esc(fM(a.cost_per_message)) + "/tin" : "—"})</span>
                <span>${fI(a.thruplay)} ThruPlay (${fI(a.video_p75)} &gt;75%)</span>
                <span>CPM: ${esc(fM(a.cpm))}</span>
                <span>${a.ads_count} bài</span>
              </div>
            </div>`;
        })
        .join("");
      return;
    }

    const cur = data.mixed_currency ? "MIXED" : data.currency || "USD";
    const fM = (v) => formatMoneyByCur(v, cur);
    const fI = (v) => formatIntByCur(v, cur);

    if (state.chartGroupMode === "campaign" || (state.chartGroupMode === "funnel" && state.workflowMode !== "OVERVIEW" && state.workflowMode !== "FUNNEL_3T")) {
      titleEl.textContent = "Phân bổ theo từng Chiến dịch trên Meta";
      const ads = getFilteredStatsRows(data);
      const totalSpend = ads.reduce((s, a) => s + Number(a.spend || 0), 0);
      const map = new Map();
      for (const ad of ads) {
        const key = `${ad.account_id || ""}::${ad.campaign_name || "Chiến dịch"}`;
        if (!map.has(key)) {
          map.set(key, { name: ad.campaign_name || "Chiến dịch", acc: ad.account_name || "", cur: ad.currency || cur, spend: 0, impressions: 0, allClicks: 0, messages: 0, thruplay: 0, video_p75: 0, purchases: 0, atc: 0, leads: 0, adCount: 0 });
        }
        const item = map.get(key);
        item.spend += Number(ad.spend || 0);
        item.impressions += Number(ad.impressions || 0);
        item.allClicks += Number(ad.all_clicks || Math.round((Number(ad.ctr || 0) / 100) * Number(ad.impressions || 0)));
        item.messages += Number(ad.messages || 0);
        item.thruplay += Number(ad.thruplay || 0);
        item.video_p75 += Number(ad.video_p75 || 0);
        item.purchases += Number(ad.purchases || 0);
        item.atc += Number(ad.add_to_cart || 0);
        item.leads += Number(ad.leads || 0);
        item.adCount += 1;
      }
      const list = Array.from(map.values()).sort((a, b) => b.spend - a.spend);
      if (!list.length) {
        box.innerHTML = `<div class="empty">Chưa có chi tiêu theo chiến dịch trong Nghiệp vụ này.</div>`;
        return;
      }
      const wf = state.workflowMode || "OVERVIEW";
      box.innerHTML = list
        .map((c) => {
          const share = totalSpend > 0 ? ((c.spend / totalSpend) * 100).toFixed(1) : "0.0";
          const cpm = c.impressions > 0 ? (c.spend / c.impressions) * 1000 : 0;
          const ctr = c.impressions > 0 ? (c.allClicks / c.impressions) * 100 : 0;
          let mainRes = `${formatIntByCur(c.messages, c.cur)} tin (${c.messages > 0 ? formatMoneyByCur(c.spend / c.messages, c.cur) + "/tin" : "—"})`;
          if (wf === "PIXEL_CONVERSION") {
            mainRes = `${formatIntByCur(c.purchases, c.cur)} đơn · ${formatIntByCur(c.atc, c.cur)} ATC`;
          } else if (wf === "AWARENESS_VIDEO") {
            mainRes = `${formatIntByCur(c.thruplay, c.cur)} ThruPlay (${formatIntByCur(c.video_p75, c.cur)} &gt;75%)`;
          } else if (wf === "LEAD_FORM") {
            mainRes = `${formatIntByCur(c.leads, c.cur)} Lead (${c.leads > 0 ? formatMoneyByCur(c.spend / c.leads, c.cur) + "/lead" : "—"})`;
          }
          return `
            <div class="funnel-row">
              <div class="funnel-row-head">
                <strong>${esc(c.name)}</strong>
                <span>${esc(formatMoneyByCur(c.spend, c.cur))} (${share}%)</span>
              </div>
              <div class="funnel-track"><div class="funnel-fill" style="width:${Math.max(3, Math.min(100, Number(share)))}%"></div></div>
              <div class="funnel-row-meta">
                <span>${mainRes}</span>
                <span>CPM: ${esc(formatMoneyByCur(cpm, c.cur))}</span>
                <span>CTR: ${ctr.toFixed(2)}%</span>
                <span>${c.adCount} bài</span>
              </div>
            </div>`;
        })
        .join("");
      return;
    }

    if (state.workflowMode === "OVERVIEW") {
      titleEl.textContent = "Phân bổ Chi tiêu theo 5 Nghiệp vụ";
      const bucketMap = computeWorkflowBuckets(data);
      const activeBuckets = [...PRIMARY_WORKFLOW_KEYS, "OTHER"]
        .map((k) => bucketMap.get(k))
        .filter((b) => b && (b.ads > 0 || b.spend > 0))
        .sort((a, b) => b.spendVnd - a.spendVnd);
      if (!activeBuckets.length) {
        box.innerHTML = `<div class="empty">Chưa có chi tiêu theo nghiệp vụ trong khoảng thời gian này.</div>`;
        return;
      }
      const totVnd = activeBuckets.reduce((s, b) => s + b.spendVnd, 0);
      box.innerHTML = activeBuckets
        .map((b) => {
          const meta = WORKFLOW_META[b.key] || WORKFLOW_META.OTHER;
          const share = totVnd > 0 ? ((b.spendVnd / totVnd) * 100).toFixed(1) : "0.0";
          const cpm = b.impressions > 0 ? (b.spend / b.impressions) * 1000 : 0;
          const ctr = b.impressions > 0 ? (b.allClicks / b.impressions) * 100 : 0;
          const resTxt = formatWorkflowOutcome(b.key, b, cur, fM, fI);
          const alertBadge = b.alerts > 0 ? `<span class="badge badge-err">${b.alerts} lỗi</span>` : "";
          return `
            <div class="funnel-row">
              <div class="funnel-row-head">
                <strong>${esc(meta.label)} ${alertBadge}</strong>
                <span>${esc(cur === "MIXED" ? formatVndExact(b.spendVnd) : fM(b.spend))} (${share}%)</span>
              </div>
              <div class="funnel-track"><div class="funnel-fill" style="width:${Math.max(3, Math.min(100, Number(share)))}%"></div></div>
              <div class="funnel-row-meta">
                <span>${esc(resTxt)}</span>
                <span>CPM: ${esc(fM(cpm))}</span>
                <span>CTR: ${ctr.toFixed(2)}%</span>
                <span>${b.ads} bài</span>
              </div>
            </div>`;
        })
        .join("");
      return;
    }

    titleEl.textContent = "Phân bổ 3 Tầng trong Phễu (T1 · T2 · T3)";
    const t3Rows = (data.ads || []).filter((r) => classifyAdWorkflow(r, data) === "FUNNEL_3T");
    const tBuckets = ["T1_VIDEO", "T2_MESSAGES", "T3_RETARGET"].map((tag) => {
      const sub = t3Rows.filter((r) => r.purpose_tag === tag);
      const spend = sub.reduce((s, r) => s + Number(r.spend || 0), 0);
      const imp = sub.reduce((s, r) => s + Number(r.impressions || 0), 0);
      const allC = sub.reduce((s, r) => s + Number(r.all_clicks || 0), 0);
      const msgs = sub.reduce((s, r) => s + Number(r.messages || 0), 0);
      const thru = sub.reduce((s, r) => s + Number(r.thruplay || 0), 0);
      const p75 = sub.reduce((s, r) => s + Number(r.video_p75 || 0), 0);
      const alerts = sub.filter((r) => ["FATIGUE_FREQ", "PAUSE_CANDIDATE", "NO_EXCLUSION"].includes(r.signal)).length;
      return { tag, spend, imp, allC, msgs, thru, p75, alerts, ads: sub.length };
    }).filter((x) => x.ads > 0 || x.spend > 0);
    if (!tBuckets.length) {
      box.innerHTML = `<div class="empty">Chưa có chi tiêu trong Phễu 3 Tầng ở kỳ này.</div>`;
      return;
    }
    const tot3T = tBuckets.reduce((s, x) => s + x.spend, 0);
    box.innerHTML = tBuckets
      .map((p) => {
        const meta = PURPOSE_META[p.tag] || { label: p.tag };
        const share = tot3T > 0 ? ((p.spend / tot3T) * 100).toFixed(1) : "0.0";
        const cpm = p.imp > 0 ? (p.spend / p.imp) * 1000 : 0;
        const ctr = p.imp > 0 ? (p.allC / p.imp) * 100 : 0;
        const resTxt = p.tag === "T1_VIDEO"
          ? `${fI(p.thru)} ThruPlay · ${fI(p.p75)} >75%`
          : `${fI(p.msgs)} tin nhắn (${p.msgs > 0 ? esc(fM(p.spend / p.msgs)) + "/tin" : "—"})`;
        const alertBadge = p.alerts > 0 ? `<span class="badge badge-err">${p.alerts} lỗi</span>` : "";
        return `
          <div class="funnel-row">
            <div class="funnel-row-head">
              <strong>${esc(meta.label)} ${alertBadge}</strong>
              <span>${esc(fM(p.spend))} (${share}%)</span>
            </div>
            <div class="funnel-track"><div class="funnel-fill" style="width:${Math.max(3, Math.min(100, Number(share)))}%"></div></div>
            <div class="funnel-row-meta">
              <span>${resTxt}</span>
              <span>CPM: ${esc(fM(cpm))}</span>
              <span>CTR: ${ctr.toFixed(2)}%</span>
              <span>${p.ads} bài</span>
            </div>
          </div>`;
      })
      .join("");
  }

  function renderAiBrief(data, rows) {
    const briefBox = document.getElementById("aiBriefBox");
    if ((state.workflowMode || "OVERVIEW") === "OVERVIEW") {
      briefBox.classList.add("hidden");
      return;
    }
    const wf = state.workflowMode || "OVERVIEW";
    const cur = data.mixed_currency ? "MIXED" : data.currency || "USD";
    const fM = (v, rCur) => formatMoneyByCur(v, rCur || cur);
    const activeMsgWin = rows.filter((r) => r.messages > 0).sort((a, b) => (a.cost_per_message || 9e9) - (b.cost_per_message || 9e9))[0];
    const activeT1Win = rows.filter((r) => r.thruplay > 0).sort((a, b) => (a.cost_per_thruplay || 9e9) - (b.cost_per_thruplay || 9e9))[0];
    const activePxWin = rows.filter((r) => Number(r.purchases || 0) > 0).sort((a, b) => (b.roas || 0) - (a.roas || 0) || (a.spend / a.purchases) - (b.spend / b.purchases))[0];
    const activeLeadWin = rows.filter((r) => Number(r.leads || 0) > 0).sort((a, b) => (a.spend / a.leads) - (b.spend / b.leads))[0];
    const alerts = rows.filter((r) => ["FATIGUE_FREQ", "PAUSE_CANDIDATE", "NO_EXCLUSION"].includes(r.signal));

    const topParts = [];
    if (wf === "PIXEL_CONVERSION" && activePxWin) {
      topParts.push(`<span><strong>Top Đơn Pixel:</strong> ${esc(activePxWin.ad_name)} (${activePxWin.purchases} đơn${activePxWin.roas > 0 ? ` · ${activePxWin.roas}x ROAS` : ""})</span>`);
    } else if (wf === "LEAD_FORM" && activeLeadWin) {
      topParts.push(`<span><strong>Top Lead Form:</strong> ${esc(activeLeadWin.ad_name)} (${activeLeadWin.leads} Lead · ${esc(fM(activeLeadWin.spend / activeLeadWin.leads, activeLeadWin.currency))}/lead)</span>`);
    } else if (wf === "AWARENESS_VIDEO" && activeT1Win) {
      topParts.push(`<span><strong>Top Phủ Video:</strong> ${esc(activeT1Win.ad_name)} (${formatIntByCur(activeT1Win.thruplay, activeT1Win.currency)} ThruPlay · ${formatIntByCur(activeT1Win.video_p75, activeT1Win.currency)} &gt;75%)</span>`);
    } else {
      if (activeMsgWin) {
        topParts.push(`<span><strong>Top Tin nhắn:</strong> ${esc(activeMsgWin.ad_name)} (${esc(fM(activeMsgWin.cost_per_message, activeMsgWin.currency))}/tin)</span>`);
      }
      if (activeT1Win && wf === "FUNNEL_3T") {
        topParts.push(`<span><strong>Top Video T1:</strong> ${esc(activeT1Win.ad_name)} (${formatIntByCur(activeT1Win.thruplay, activeT1Win.currency)} ThruPlay · ${formatIntByCur(activeT1Win.video_p75, activeT1Win.currency)} &gt;75%)</span>`);
      }
    }
    if (!alerts.length && topParts.length) {
      topParts.push(`<span style="color:#6ee7b7;"><strong>Trạng thái:</strong> Không có cảnh báo đỏ trong Nghiệp vụ đang xem.</span>`);
    }

    if (!topParts.length && !alerts.length) {
      briefBox.classList.add("hidden");
      return;
    }

    const alertHtml = alerts.length
      ? `<div class="alert-chips">${alerts
          .slice(0, 6)
          .map(
            (a) =>
              `<button type="button" class="alert-pill-btn js-alert-jump" data-workflow="${esc(classifyAdWorkflow(a))}" data-search="${esc(a.ad_name)}" title="${esc(a.advice)}">[${esc(a.funnel_tag)}] ${esc(a.signal_label)}: ${esc(safeSlice(a.ad_name, 34))}</button>`
          )
          .join("")}</div>`
      : "";

    briefBox.innerHTML = `<div class="ai-brief-top">${topParts.join("")}</div>${alertHtml}`;
    briefBox.classList.remove("hidden");
  }

  function purposeColumnSpec() {
    const wf = state.workflowMode || "OVERVIEW";
    if (wf === "AWARENESS_VIDEO" || (wf === "FUNNEL_3T" && state.purposeMode === "T1_VIDEO")) {
      return [
        { key: "ad", label: "Quảng cáo / Nhóm", cls: "" },
        { key: "spend", label: "Chi tiêu", cls: "num" },
        { key: "recent", label: "Nhịp 3 ngày", cls: "num" },
        { key: "freq", label: "Tần suất", cls: "num" },
        { key: "cpm", label: "CPM", cls: "num" },
        { key: "hook", label: "Hook 3s", cls: "num" },
        { key: "thru", label: "ThruPlay / >75%", cls: "num" },
        { key: "diag", label: "Chẩn đoán AI", cls: "" },
        { key: "act", label: "Xử lý", cls: "num" },
      ];
    }
    if (wf === "PIXEL_CONVERSION") {
      return [
        { key: "ad", label: "Quảng cáo / Nhóm", cls: "" },
        { key: "spend", label: "Chi tiêu", cls: "num" },
        { key: "recent", label: "Nhịp 3 ngày", cls: "num" },
        { key: "freq", label: "Tần suất", cls: "num" },
        { key: "ctr", label: "CTR / CPM", cls: "num" },
        { key: "px_funnel", label: "VC / ATC / IC", cls: "num" },
        { key: "px_orders", label: "Đơn & Doanh thu", cls: "num" },
        { key: "cpa", label: "Giá/Đơn & ROAS", cls: "num" },
        { key: "diag", label: "Chẩn đoán AI", cls: "" },
        { key: "act", label: "Xử lý", cls: "num" },
      ];
    }
    if (wf === "LEAD_FORM") {
      return [
        { key: "ad", label: "Quảng cáo / Nhóm", cls: "" },
        { key: "spend", label: "Chi tiêu", cls: "num" },
        { key: "recent", label: "Nhịp 3 ngày", cls: "num" },
        { key: "freq", label: "Tần suất", cls: "num" },
        { key: "ctr", label: "CTR / CPM", cls: "num" },
        { key: "conv", label: "Lead", cls: "num" },
        { key: "cpa", label: "Giá / Lead", cls: "num" },
        { key: "diag", label: "Chẩn đoán AI", cls: "" },
        { key: "act", label: "Xử lý", cls: "num" },
      ];
    }
    return [
      { key: "ad", label: "Quảng cáo / Nhóm", cls: "" },
      { key: "spend", label: "Chi tiêu", cls: "num" },
      { key: "recent", label: "Nhịp 3 ngày", cls: "num" },
      { key: "freq", label: "Tần suất", cls: "num" },
      { key: "ctr", label: "CTR / CPM", cls: "num" },
      { key: "thru", label: "ThruPlay / >75%", cls: "num" },
      { key: "msgs", label: "Tin nhắn", cls: "num" },
      { key: "cpr", label: "Giá / Tin", cls: "num" },
      { key: "diag", label: "Chẩn đoán AI", cls: "" },
      { key: "act", label: "Xử lý", cls: "num" },
    ];
  }

  function sigBadgeHtml(sig, lbl) {
    if (sig === "KEEP_WIN" || sig === "KEEP_T1") return `<span class="badge badge-ok">${esc(lbl)}</span>`;
    if (sig === "FATIGUE_FREQ" || sig === "PAUSE_CANDIDATE" || sig === "NO_EXCLUSION") return `<span class="badge badge-err">${esc(lbl)}</span>`;
    return `<span class="badge badge-warn">${esc(lbl)}</span>`;
  }

  function renderRecentStripHtml(r, cur) {
    const days = r.recent_daily || [];
    if (!days.length) return `<span class="muted">—</span>`;
    const wf = state.workflowMode || "OVERVIEW";
    const isT1 = wf === "AWARENESS_VIDEO" || (wf === "FUNNEL_3T" && state.purposeMode === "T1_VIDEO") || r.purpose_tag === "T1_VIDEO";
    return `<div class="rhythm-pills">${days
      .map((d) => {
        const resVal = isT1 ? Number(d.thruplay || 0) : Number(d.messages || 0);
        const resUnit = isT1 ? "Th" : "tin";
        let cls = "rhythm-pill";
        if (d.is_today) cls += " is-today";
        if (resVal > 0) cls += " has-win";
        else if (!isT1 && Number(d.spend || 0) >= 0.8) cls += " is-zero";
        return `<span class="${cls}" title="${esc(d.date)} · Chi ${esc(formatMoneyByCur(d.spend, cur))}">${esc(d.label)}: ${esc(formatMoneyByCur(d.spend, cur))} · ${resVal}${resUnit}</span>`;
      })
      .join("")}</div>`;
  }

  function renderAdRowCells(r, cols, showCampSub) {
    const c = r.currency || "USD";
    const fM = (v) => formatMoneyByCur(v, c);
    const fI = (v) => formatIntByCur(v, c);
    const conv = Number(r.leads || 0) + Number(r.purchases || 0);
    return cols
      .map((col) => {
        if (col.key === "ad") {
          const sub = showCampSub ? `${r.campaign_name || ""}${r.adset_name ? " · " + r.adset_name : ""}` : "";
          const leadPill = Number(r.leads || 0) > 0 ? `<span class="badge badge-ok">+${fI(r.leads)} Lead</span>` : "";
          const postLink = r.post_url ? `<a class="post-ext-link" href="${esc(r.post_url)}" target="_blank" rel="noopener">Bài FB ↗</a>` : "";
          return `<td class="wrap"><div>${statusBadge(r.status)} <span class="badge">${esc(r.funnel_tag)}</span> ${leadPill}<strong>${esc(r.ad_name)}</strong>${postLink}</div>${sub ? `<div class="muted">${esc(sub)}</div>` : ""}</td>`;
        }
        if (col.key === "spend") {
          const wf = state.workflowMode || "OVERVIEW";
          const tdUnit = (wf === "AWARENESS_VIDEO" || (wf === "FUNNEL_3T" && state.purposeMode === "T1_VIDEO"))
            ? `${fI(r.today_thruplay || 0)} Thru`
            : (wf === "PIXEL_CONVERSION" || wf === "LEAD_FORM")
              ? `${fI(r.purchases || r.leads || 0)} KQ`
              : `${fI(r.today_messages || 0)} tin`;
          const tdTxt = Number(r.today_spend || 0) > 0 ? `<div class="muted">H.nay: ${esc(fM(r.today_spend))} (${tdUnit})</div>` : `<div class="muted">${esc(approxVndText(r.spend, c) || "—")}</div>`;
          return `<td class="num"><strong>${esc(fM(r.spend))}</strong>${tdTxt}</td>`;
        }
        if (col.key === "recent") return `<td class="num">${renderRecentStripHtml(r, c)}</td>`;
        if (col.key === "imp") return `<td class="num">${fI(r.impressions)}<div class="muted">${fI(r.reach)} người</div></td>`;
        if (col.key === "freq") return `<td class="num ${r.frequency >= 2.5 ? "freq-hot" : ""}">${Number(r.frequency || 0).toFixed(2)}<div class="muted">${fI(r.reach)} người</div></td>`;
        if (col.key === "cpm") return `<td class="num">${esc(fM(r.cpm))}<div class="muted">${fI(r.impressions)} HT</div></td>`;
        if (col.key === "ctr") {
          return col.label.includes("CPM")
            ? `<td class="num">${Number(r.ctr || 0).toFixed(2)}%<div class="muted">CPM ${esc(fM(r.cpm))}</div></td>`
            : `<td class="num">${Number(r.ctr || 0).toFixed(2)}%</td>`;
        }
        if (col.key === "hook") return `<td class="num">${Number(r.hook_rate_pct || 0).toFixed(1)}%<div class="muted">${fI(r.video_3s)} lượt 3s</div></td>`;
        if (col.key === "thru") {
          const p75Cost = r.cost_per_p75 !== null && r.cost_per_p75 !== undefined ? ` · ${fM(r.cost_per_p75)}/>75%` : "";
          return `<td class="num">${fI(r.thruplay)}<div class="muted">${fI(r.video_p75)} (&gt;75%)${esc(p75Cost)}</div></td>`;
        }
        if (col.key === "msgs") {
          const rep = Number(r.msg_replied_7d || 0);
          const d2 = Number(r.msg_depth_2 || 0);
          const subParts = [];
          if (rep > 0) subParts.push(`${fI(rep)} chat 2C`);
          if (d2 > 0) subParts.push(`${fI(d2)} sâu ≥2`);
          if (Number(r.leads || 0) > 0) subParts.push(`+${fI(r.leads)} Lead`);
          const subHtml = subParts.length ? `<div class="muted">${esc(subParts.join(" · "))}</div>` : "";
          return `<td class="num"><strong>${fI(r.messages)}</strong>${subHtml}</td>`;
        }
        if (col.key === "cpr") return `<td class="num">${esc(fM(r.cost_per_message))}<div class="muted">${esc(approxVndText(r.cost_per_message, c))}</div></td>`;
        if (col.key === "px_funnel") {
          return `<td class="num"><strong>${fI(r.view_content || 0)}</strong> / ${fI(r.add_to_cart || 0)} / ${fI(r.initiate_checkout || 0)}<div class="muted">VC · ATC · IC</div></td>`;
        }
        if (col.key === "px_orders") {
          const revTxt = Number(r.revenue || 0) > 0 ? `<div class="muted">DT: ${esc(fM(r.revenue))}</div>` : `<div class="muted">Chưa ghi DT</div>`;
          return `<td class="num"><strong>${fI(r.purchases || 0)} đơn</strong>${revTxt}</td>`;
        }
        if (col.key === "conv") {
          const pxSub = Number(r.add_to_cart || 0) > 0 || Number(r.view_content || 0) > 0
            ? ` · ${fI(r.view_content || 0)}VC/${fI(r.add_to_cart || 0)}ATC`
            : "";
          return `<td class="num"><strong>${fI(conv)}</strong><div class="muted">${fI(r.leads)}L · ${fI(r.purchases)}Đ${pxSub}</div></td>`;
        }
        if (col.key === "cpa") {
          const roasTxt = Number(r.roas || 0) > 0 ? `<div class="muted">ROAS ${Number(r.roas).toFixed(2)}x</div>` : "";
          return `<td class="num">${conv > 0 ? esc(fM(r.spend / conv)) : "—"}${roasTxt}</td>`;
        }
        if (col.key === "act") {
          const isAct = String(r.status || "").toUpperCase() === "ACTIVE";
          const nextSt = isAct ? "PAUSED" : "ACTIVE";
          const lbl = isAct ? "Tạm dừng" : "Bật";
          const cls = isAct ? "btn-secondary" : "btn-primary";
          return `<td class="num"><button class="btn ${cls} btn-xs js-stats-obj-ctrl" type="button" data-id="${esc(r.ad_id)}" data-type="ad" data-name="${esc(r.ad_name)}" data-status="${nextSt}">${lbl}</button></td>`;
        }
        return `<td class="advice-cell">${sigBadgeHtml(r.signal, r.signal_label)}<div class="muted" style="margin-top:4px;">${esc(r.advice)}</div></td>`;
      })
      .join("");
  }

  function renderStatsTree(data, rows) {
    const container = document.getElementById("statsTreeContainer");
    const flatWrap = document.getElementById("statsFlatWrap");
    const expandBtn = document.getElementById("toggleStatsExpandBtn");
    renderAnalyticsTable(data, rows);
    if (state.statsViewMode === "flat") {
      container.classList.add("hidden");
      flatWrap.classList.remove("hidden");
      if (expandBtn) expandBtn.classList.add("hidden");
      return;
    }
    container.classList.remove("hidden");
    flatWrap.classList.add("hidden");
    if (expandBtn) expandBtn.classList.remove("hidden");

    if (!rows.length) {
      container.innerHTML = `<div class="empty">Không có dữ liệu quảng cáo khớp Nghiệp vụ / bộ lọc hiện tại.</div>`;
      return;
    }

    const cols = purposeColumnSpec();
    const theadHtml = `<tr>${cols.map((col) => `<th class="${col.cls}">${esc(col.label)}</th>`).join("")}</tr>`;

    // Hierarchy: TKQC -> Campaign -> Adset -> Ads
    const tkqcMap = new Map();
    for (const r of rows) {
      const ak = r.account_id || "default";
      if (!tkqcMap.has(ak)) {
        tkqcMap.set(ak, { id: ak, name: r.account_name || ak, biz: r.business_name || "", cur: r.currency || data.currency || "USD", spend: 0, msgs: 0, thru: 0, alerts: 0, camps: new Map() });
      }
      const tk = tkqcMap.get(ak);
      tk.spend += Number(r.spend || 0);
      tk.msgs += Number(r.messages || 0);
      tk.thru += Number(r.thruplay || 0);
      if (["FATIGUE_FREQ", "PAUSE_CANDIDATE", "NO_EXCLUSION"].includes(r.signal)) tk.alerts += 1;

      const ck = r.campaign_id || r.campaign_name || "camp";
      if (!tk.camps.has(ck)) {
        tk.camps.set(ck, { id: ck, name: r.campaign_name || "Chiến dịch", obj: r.campaign_objective || "", cur: tk.cur, spend: 0, msgs: 0, thru: 0, conv: 0, alerts: 0, adsets: new Map() });
      }
      const cp = tk.camps.get(ck);
      cp.spend += Number(r.spend || 0);
      cp.msgs += Number(r.messages || 0);
      cp.thru += Number(r.thruplay || 0);
      cp.conv += Number(r.leads || 0) + Number(r.purchases || 0);
      if (["FATIGUE_FREQ", "PAUSE_CANDIDATE", "NO_EXCLUSION"].includes(r.signal)) cp.alerts += 1;

      const sk = r.adset_id || r.adset_name || "adset";
      if (!cp.adsets.has(sk)) {
        cp.adsets.set(sk, { id: sk, name: r.adset_name || "Nhóm quảng cáo", tag: r.funnel_tag, goal: r.optimization_goal || "", hasExcl: r.has_exclusion, cur: tk.cur, spend: 0, msgs: 0, thru: 0, conv: 0, maxFreq: 0, alerts: 0, ads: [] });
      }
      const stRef = cp.adsets.get(sk);
      stRef.spend += Number(r.spend || 0);
      stRef.msgs += Number(r.messages || 0);
      stRef.thru += Number(r.thruplay || 0);
      stRef.conv += Number(r.leads || 0) + Number(r.purchases || 0);
      stRef.maxFreq = Math.max(stRef.maxFreq, Number(r.frequency || 0));
      if (["FATIGUE_FREQ", "PAUSE_CANDIDATE", "NO_EXCLUSION"].includes(r.signal)) stRef.alerts += 1;
      stRef.ads.push(r);
    }

    const showTkqcWrapper = tkqcMap.size > 1 || state.statsAccountId === "ALL";
    const hasSearch = Boolean(String(state.statsSearch || "").trim());

    container.innerHTML = Array.from(tkqcMap.values())
      .map((tk) => {
        const campsHtml = Array.from(tk.camps.values())
          .sort((a, b) => b.spend - a.spend)
          .map((cp) => {
            const isCampOpen = state.statsExpandAll || hasSearch;
            const adsetsHtml = Array.from(cp.adsets.values())
              .sort((a, b) => b.spend - a.spend)
              .map((st) => {
                const isSetOpen = state.statsExpandAll || hasSearch;
                const exclBadge = st.hasExcl === true
                  ? `<span class="badge badge-ok">Đã loại trừ</span>`
                  : st.hasExcl === false && st.tag === "T3"
                    ? `<span class="badge badge-err">Thiếu loại trừ</span>`
                    : "";
                const wfModeTree = state.workflowMode || "OVERVIEW";
                const isVideoTree = wfModeTree === "AWARENESS_VIDEO" || (wfModeTree === "FUNNEL_3T" && state.purposeMode === "T1_VIDEO");
                const isConvTree = wfModeTree === "PIXEL_CONVERSION" || wfModeTree === "LEAD_FORM";
                const resPart = isVideoTree
                  ? `${formatIntByCur(st.thru, st.cur)} ThruPlay`
                  : isConvTree
                    ? `${formatIntByCur(st.conv || 0, st.cur)} ${wfModeTree === "PIXEL_CONVERSION" ? "đơn/KQ" : "Lead"}`
                    : `${formatIntByCur(st.msgs, st.cur)} tin`;
                const tEntry = (data.adset_targets || {})[st.id];
                const tg = tEntry?.targeting || {};
                const topRegs = (tEntry?.delivery_regions || []).slice(0, 3).map((x) => `${x.region} ${x.spend_share_pct}%`).join(" · ");
                const topDemos = (tEntry?.delivery_demographics || []).slice(0, 3).map((x) => {
                  const res = isVideoTree
                    ? `${x.thruplay || 0} Thru`
                    : isConvTree
                      ? `${wfModeTree === "PIXEL_CONVERSION" ? (x.purchases || 0) + " đơn" : (x.leads || 0) + " Lead"}`
                      : `${x.messages || 0} tin`;
                  return `${x.label} ${x.spend_share_pct}% (${res})`;
                }).join(" · ");
                const topPlaces = (tEntry?.delivery_placements || []).slice(0, 3).map((x) => `${x.placement} ${x.spend_share_pct}%`).join(" · ");
                const incNames = (tg.included_audiences || []).map((a) => a.name).filter(Boolean).join(", ");
                const excNames = (tg.excluded_audiences || []).map((a) => a.name).filter(Boolean).join(", ");
                const advBadge = tg.advantage_mode
                  ? `<span class="badge ${tg.advantage_mode === "locked" ? "badge-ok" : "badge-warn"}">${esc(tg.advantage_label || "")}</span>`
                  : "";
                const geoBadge = tg.geo_lock_label
                  ? `<span class="badge ${tg.geo_locked ? "badge-ok" : "badge-err"}">${esc(tg.geo_lock_label)}</span>`
                  : "";
                const budPart = tEntry?.budget_mode
                  ? `<span>${esc(tEntry.budget_mode)}: <strong>${esc(tEntry.budget_display)}</strong> (còn ${esc(tEntry.budget_remaining_display)})</span>`
                  : "";
                const todayPart = tEntry && (Number(tEntry.today_spend || 0) > 0 || tEntry.pacing_flag === "SPIKE")
                  ? `<span>Hôm nay: <strong>${esc(formatMoneyByCur(tEntry.today_spend, st.cur))}</strong> (${tEntry.today_messages || 0} tin)</span>`
                  : "";
                const spikeBadge = tEntry?.pacing_flag === "SPIKE"
                  ? `<span class="badge badge-err">Cắn thốc ${Number(tEntry.pacing_ratio || 0).toFixed(1)}x</span>`
                  : "";
                const isSetActive = String(tEntry?.effective_status || "ACTIVE").toUpperCase() === "ACTIVE";
                const setCtrlBtn = tEntry
                  ? `<button class="btn ${isSetActive ? "btn-secondary" : "btn-primary"} btn-xs js-stats-obj-ctrl" type="button" data-id="${esc(st.id)}" data-type="adset" data-name="${esc(st.name)}" data-status="${isSetActive ? "PAUSED" : "ACTIVE"}">${isSetActive ? "Pause hạ nhiệt Nhóm" : "Bật lại Nhóm"}</button>`
                  : "";
                const targetBarHtml = tEntry
                  ? `<div class="target-audit-bar">
                      <span><strong>Vùng đặt:</strong> ${esc(tg.geo_summary || "—")} (${esc(tg.location_type_label || "Mặc định")}) ${geoBadge}</span>
                      <span><strong>Tuổi/Giới:</strong> ${esc(tg.gender_label || "—")} ${esc(tg.age_min ?? 18)}–${esc(tg.age_max ?? 65)} ${advBadge}</span>
                      ${incNames ? `<span><strong>Tệp nhắm:</strong> ${esc(incNames)}</span>` : ""}
                      ${excNames ? `<span><strong>Loại trừ:</strong> ${esc(excNames)}</span>` : ""}
                      ${tEntry.project_name ? `<span><strong>Dự án:</strong> ${esc(tEntry.project_name)}</span>` : ""}
                      ${tEntry.pixel_id ? `<span><strong>Pixel:</strong> ${esc(tEntry.pixel_id)}${tEntry.custom_event_type ? " (" + esc(tEntry.custom_event_type) + ")" : ""}</span>` : ""}
                      <span><strong>Sở thích/Hành vi:</strong> ${esc(tg.detailed_targeting_summary || "Target rộng")}</span>
                      ${topPlaces ? `<span><strong>Vị trí thực tế:</strong> ${esc(topPlaces)}</span>` : ""}
                      ${topDemos ? `<span><strong>Tuổi/Giới thực tế:</strong> ${esc(topDemos)}</span>` : ""}
                      ${topRegs ? `<span><strong>Tỉnh:</strong> ${esc(topRegs)}</span>` : ""}
                      ${setCtrlBtn}
                    </div>`
                  : "";
                return `
                  <details class="stats-adset-card" ${isSetOpen ? "open" : ""}>
                    <summary>
                      <div class="adset-title-row">
                        <span class="caret" aria-hidden="true">▸</span>
                        <span class="badge">${esc(st.tag)}</span>
                        <strong>${esc(st.name)}</strong>
                        ${exclBadge}
                        ${spikeBadge}
                        ${st.alerts > 0 ? `<span class="badge badge-err">${st.alerts} cảnh báo</span>` : ""}
                      </div>
                      <div class="stats-camp-metrics">
                        ${budPart}
                        ${todayPart}
                        <span>Kỳ lọc: <strong>${esc(formatMoneyByCur(st.spend, st.cur))}</strong></span>
                        <span>${resPart}</span>
                        <span class="${st.maxFreq >= 2.5 ? "freq-hot" : ""}">Freq max: ${st.maxFreq.toFixed(2)}</span>
                        <span>${st.ads.length} bài</span>
                      </div>
                    </summary>
                    ${targetBarHtml}
                    <div class="table-wrap" style="margin-top:6px;">
                      <table class="data-table mini-ad-table">
                        <thead>${theadHtml}</thead>
                        <tbody>${st.ads.map((ad) => `<tr class="${String(ad.status || "").toUpperCase() !== "ACTIVE" ? "row-paused" : ""}">${renderAdRowCells(ad, cols, false)}</tr>`).join("")}</tbody>
                      </table>
                    </div>
                  </details>`;
              })
              .join("");

    const wf = state.workflowMode || "OVERVIEW";
    const isVideoMode = wf === "AWARENESS_VIDEO" || (wf === "FUNNEL_3T" && state.purposeMode === "T1_VIDEO");
    const isConvMode = wf === "PIXEL_CONVERSION" || wf === "LEAD_FORM";
    const cpMetric = isVideoMode
      ? `<span>ThruPlay: <strong>${formatIntByCur(cp.thru, cp.cur)}</strong></span>`
      : isConvMode
        ? `<span>${wf === "PIXEL_CONVERSION" ? "Đơn Pixel" : "Lead"}: <strong>${formatIntByCur(cp.conv, cp.cur)}</strong></span>`
        : `<span>Tin nhắn: <strong>${formatIntByCur(cp.msgs, cp.cur)}</strong> (${cp.msgs > 0 ? esc(formatMoneyByCur(cp.spend / cp.msgs, cp.cur)) + "/tin" : "—"})</span>`;

            return `
              <details class="stats-camp-card" ${isCampOpen ? "open" : ""}>
                <summary>
                  <div class="camp-title">
                    <span class="caret" aria-hidden="true">▸</span>
                    <strong>${esc(cp.name)}</strong>
                    ${cp.obj ? `<span class="badge">${esc(cp.obj)}</span>` : ""}
                    <span class="badge">${cp.adsets.size} nhóm</span>
                    ${cp.alerts > 0 ? `<span class="badge badge-err">${cp.alerts} cảnh báo</span>` : ""}
                  </div>
                  <div class="stats-camp-metrics">
                    <span>Tổng chi: <strong>${esc(formatMoneyByCur(cp.spend, cp.cur))}</strong></span>
                    ${cpMetric}
                  </div>
                </summary>
                <div class="stats-adset-list">${adsetsHtml}</div>
              </details>`;
          })
          .join("");

        if (!showTkqcWrapper) return campsHtml;
        return `
          <div class="tkqc-group">
            <div class="tkqc-group-head">
              <div class="tkqc-group-title">
                <strong>${esc(tk.name)}</strong>
                ${tk.biz ? `<span class="badge">${esc(tk.biz)}</span>` : ""}
                <span class="badge">${esc(tk.cur)}</span>
                ${tk.alerts > 0 ? `<span class="badge badge-err">${tk.alerts} cảnh báo</span>` : `<span class="badge badge-ok">Ổn định</span>`}
              </div>
              <div class="stats-camp-metrics">
                <span>Tổng chi TKQC: <strong>${esc(formatMoneyByCur(tk.spend, tk.cur))}</strong></span>
                <span>Tin: <strong>${formatIntByCur(tk.msgs, tk.cur)}</strong></span>
                <span>ThruPlay: <strong>${formatIntByCur(tk.thru, tk.cur)}</strong></span>
              </div>
            </div>
            ${campsHtml}
          </div>`;
      })
      .join("");
  }

  function renderAnalyticsTable(dataOpt, rowsOpt) {
    const data = dataOpt || state.analyticsData;
    if (!data) return;
    const rows = rowsOpt || getFilteredStatsRows(data);
    const thead = document.getElementById("statsTableHead");
    const tbody = document.getElementById("statsTableBody");
    const cols = purposeColumnSpec();
    thead.innerHTML = `<tr>${cols.map((col) => `<th class="${col.cls}">${esc(col.label)}</th>`).join("")}</tr>`;

    if (!rows.length) {
      tbody.innerHTML = `<tr><td colspan="${cols.length}" class="empty">Không có dữ liệu quảng cáo khớp bộ lọc hiện tại.</td></tr>`;
      return;
    }
    tbody.innerHTML = rows.map((r) => `<tr class="${String(r.status || "").toUpperCase() !== "ACTIVE" ? "row-paused" : ""}">${renderAdRowCells(r, cols, true)}</tr>`).join("");
  }

  function renderDeliveryAuditCharts(data) {
    const regBox = document.getElementById("regionChartBox");
    const demoBox = document.getElementById("demoChartBox");
    const placeBox = document.getElementById("placementChartBox");
    if (!regBox || !demoBox) return;
    const cur = data?.mixed_currency ? "MIXED" : data?.currency || "USD";
    const fM = (v) => formatMoneyByCur(v, cur);
    const fI = (v) => formatIntByCur(v, cur);
    const pMode = state.workflowMode === "AWARENESS_VIDEO"
      ? "T1_VIDEO"
      : state.workflowMode === "PIXEL_CONVERSION" || state.workflowMode === "LEAD_FORM"
        ? "LEAD_SALES"
        : state.purposeMode;
    const isT1 = pMode === "T1_VIDEO";
    const isLeadSales = pMode === "LEAD_SALES";
    const isPx = state.workflowMode === "PIXEL_CONVERSION";

    const demosSrc = pMode !== "ALL" && (data?.age_gender_by_purpose || {})[pMode]?.length
      ? data.age_gender_by_purpose[pMode]
      : (data?.age_gender_breakdown || []);
    const demos = demosSrc.slice(0, 8);
    const validDemos = isT1
      ? demos.filter((d) => Number(d.thruplay || 0) > 0)
      : isLeadSales
        ? demos.filter((d) => Number((isPx ? d.purchases : d.leads) || 0) > 0)
        : demos.filter((d) => Number(d.messages || 0) > 0);
    const demoUnitCost = (d) => {
      if (isT1) return d.cost_per_thruplay || 9e9;
      if (isLeadSales) {
        const cnt = Number(isPx ? d.purchases : d.leads || 0);
        return cnt > 0 ? Number(d.spend || 0) / cnt : 9e9;
      }
      return d.cost_per_message || 9e9;
    };
    const bestDemo = validDemos.slice().sort((a, b) => demoUnitCost(a) - demoUnitCost(b))[0];
    const worstDemo = validDemos.length > 1
      ? validDemos.slice().sort((a, b) => demoUnitCost(b) - demoUnitCost(a))[0]
      : null;

    demoBox.innerHTML = demos.length
      ? demos
          .map((d) => {
            const isBest = bestDemo && d.label === bestDemo.label;
            const isWorst = worstDemo && d.label === worstDemo.label && d.label !== bestDemo?.label;
            const cntVal = isT1 ? Number(d.thruplay || 0) : isLeadSales ? Number((isPx ? d.purchases : d.leads) || 0) : Number(d.messages || 0);
            const badge = isBest
              ? `<span class="badge badge-ok">Rẻ nhất</span>`
              : isWorst
                ? `<span class="badge badge-err">Đắt nhất</span>`
                : Number(d.spend || 0) >= 0.5 && cntVal === 0
                  ? `<span class="badge badge-warn">0 kết quả</span>`
                  : "";
            const resLine = isT1
              ? `<span>${fI(d.thruplay || 0)} ThruPlay · ${fI(d.video_p75 || 0)} &gt;75% (${d.cost_per_thruplay !== null ? esc(fM(d.cost_per_thruplay)) + "/Thru" : "—"})</span>`
              : isLeadSales
                ? `<span><strong>${fI(cntVal)} ${isPx ? "đơn" : "Lead"}</strong> (${cntVal > 0 ? esc(fM(Number(d.spend || 0) / cntVal)) : "—"})</span>`
                : `<span><strong>${fI(d.messages)} tin</strong> (${d.cost_per_message !== null ? esc(fM(d.cost_per_message)) + "/tin" + esc(approxVndText(d.cost_per_message, cur)) : "—"})</span>`;
            return `
          <div class="funnel-row">
            <div class="funnel-row-head">
              <strong>${esc(d.label)} ${badge}</strong>
              <span>${esc(fM(d.spend))} (${d.spend_share_pct}%)</span>
            </div>
            <div class="funnel-track"><div class="funnel-fill" style="width:${Math.max(3, Math.min(100, Number(d.spend_share_pct || 0)))}%"></div></div>
            <div class="funnel-row-meta">
              ${resLine}
              <span>${fI(d.reach)} người</span>
              <span>${fI(d.impressions)} HT</span>
            </div>
          </div>`;
          })
          .join("")
      : `<div class="empty">Chưa có số liệu Tuổi × Giới tính cho mục đang chọn.</div>`;

    if (placeBox) {
      const placeSrc = pMode !== "ALL" && (data?.placement_by_purpose || {})[pMode]?.length
        ? data.placement_by_purpose[pMode]
        : (data?.placement_breakdown || []);
      const places = placeSrc.slice(0, 6);
      placeBox.innerHTML = places.length
        ? places
            .map((p) => {
              const pCnt = isLeadSales ? Number((isPx ? p.purchases : p.leads) || 0) : Number(p.messages || 0);
              const resTxt = isT1
                ? `${fI(p.thruplay || 0)} ThruPlay · ${fI(p.video_p75 || 0)} &gt;75%`
                : isLeadSales
                  ? `${fI(pCnt)} ${isPx ? "đơn" : "Lead"} (${pCnt > 0 ? esc(fM(Number(p.spend || 0) / pCnt)) : "—"})`
                  : `${fI(p.messages)} tin (${p.cost_per_message !== null ? esc(fM(p.cost_per_message)) + "/tin" : "—"})`;
              return `
            <div class="funnel-row">
              <div class="funnel-row-head">
                <strong>${esc(p.placement)}</strong>
                <span>${esc(fM(p.spend))} (${p.spend_share_pct}%)</span>
              </div>
              <div class="funnel-track"><div class="funnel-fill" style="width:${Math.max(3, Math.min(100, Number(p.spend_share_pct || 0)))}%"></div></div>
              <div class="funnel-row-meta">
                <span>${resTxt}</span>
                <span>${fI(p.impressions)} HT</span>
              </div>
            </div>`;
            })
            .join("")
        : `<div class="empty">Chưa có phân bổ Vị trí hiển thị trong kỳ này.</div>`;
    }

    const regsSrc = pMode !== "ALL" && (data?.region_by_purpose || {})[pMode]?.length
      ? data.region_by_purpose[pMode]
      : (data?.region_breakdown || []);
    const regs = regsSrc.slice(0, 8);
    if (!regs.length) {
      regBox.innerHTML = `<div class="empty">Chưa có số liệu kiểm tra Vùng/Tỉnh trong kỳ này.</div>`;
    } else if (regs.length === 1 && Number(regs[0].spend_share_pct || 0) >= 99.5) {
      const r0 = regs[0];
      regBox.innerHTML = `<div class="geo-clean-pill"><strong>Khóa vùng chuẩn 100%:</strong> Toàn bộ ${esc(fM(r0.spend))} (${fI(r0.reach)} người · ${fI(r0.impressions)} HT) phân phối tại <strong>${esc(r0.region)}</strong> — không tràn tỉnh ngoài. <span class="muted">(Meta ẩn số tin nhắn theo tỉnh.)</span></div>`;
    } else {
      regBox.innerHTML =
        `<div class="geo-leak-pill">Phát hiện ${regs.length} tỉnh/khu vực đang nhận chi tiêu — kiểm tra xem có tràn ra ngoài vùng mục tiêu:</div>` +
        regs
          .map(
            (r) => `
          <div class="funnel-row">
            <div class="funnel-row-head">
              <strong>${esc(r.region)}</strong>
              <span>${esc(fM(r.spend))} (${r.spend_share_pct}%)</span>
            </div>
            <div class="funnel-track"><div class="funnel-fill" style="width:${Math.max(3, Math.min(100, Number(r.spend_share_pct || 0)))}%"></div></div>
            <div class="funnel-row-meta">
              <span>${fI(r.reach)} người</span>
              <span>${fI(r.impressions)} hiển thị</span>
            </div>
          </div>`
          )
          .join("");
    }

    const sec2Sum = document.getElementById("sec2Summary");
    if (sec2Sum) {
      const topR = regs[0] ? `${regs[0].region} (${regs[0].spend_share_pct}%)` : "Chưa có vùng";
      const bestTxt = bestDemo
        ? isT1
          ? `Rẻ nhất: ${bestDemo.label} (${fI(bestDemo.thruplay)} Thru)`
          : `Rẻ nhất: ${bestDemo.label} (${fM(bestDemo.cost_per_message)}/tin)`
        : "";
      const worstTxt = worstDemo && worstDemo.label !== bestDemo?.label
        ? isT1
          ? ` · Đắt: ${worstDemo.label}`
          : ` · Đắt: ${worstDemo.label} (${fM(worstDemo.cost_per_message)}/tin)`
        : "";
      sec2Sum.textContent = `${topR}${bestTxt ? " · " + bestTxt : ""}${worstTxt}`;
    }
  }

  function renderStatsView() {
    const data = state.analyticsData;
    if (!data) return;
    const wantProj = state.statsProjectId || "ALL";
    const dataProj = data.project_id || "ALL";
    if (wantProj !== "ALL" && dataProj !== wantProj) return;
    const projGroupBtn = document.querySelector('[data-chart-group="project"]');
    if (projGroupBtn) projGroupBtn.classList.toggle("hidden", wantProj !== "ALL");
    if (wantProj !== "ALL" && state.chartGroupMode === "project") state.chartGroupMode = "funnel";

    renderProjectBar(data);
    renderWorkflowCards(data);
    renderPurposeTabs(data);
    renderClockBanner(data);
    const rows = getFilteredStatsRows(data);
    renderWorkflowInsightPanel(data, rows);
    renderKpiStrip(data, rows);
    renderAiBrief(data, rows);
    renderDailyChart(data);
    renderGroupComparisonChart(data);
    renderDeliveryAuditCharts(data);
    renderStatsTree(data, rows);

    const cur = data.mixed_currency ? "MIXED" : data.currency || "USD";
    const sec1Sum = document.getElementById("sec1Summary");
    if (sec1Sum) {
      const s = data.summary || {};
      sec1Sum.textContent = `Chi ${formatMoneyByCur(s.spend || 0, cur)} · ${formatIntByCur(s.messages || 0, cur)} tin · ${formatIntByCur(s.thruplay || 0, cur)} ThruPlay`;
    }
    const sec3Sum = document.getElementById("sec3Summary");
    if (sec3Sum) {
      const campCnt = new Set(rows.map((r) => r.campaign_id || r.campaign_name)).size;
      sec3Sum.textContent = `${campCnt} chiến dịch · ${rows.length} bài (bấm từng dòng để xổ)`;
    }
  }

  function resetStatsWorkspaceUI(loadingText = "Đang tải số liệu & phân bổ vùng/tuổi từ Meta Insights…", resetWorkflow = true) {
    state.analyticsData = null;
    state.statsLoaded = false;
    if (resetWorkflow) {
      state.workflowMode = "OVERVIEW";
      state.purposeMode = "ALL";
    }
    const wantProj = state.statsProjectId || "ALL";
    const projGroupBtn = document.querySelector('[data-chart-group="project"]');
    if (projGroupBtn) projGroupBtn.classList.toggle("hidden", wantProj !== "ALL");
    renderWorkflowCards(null);
    renderPurposeTabs({ ads: [] });
    const wfInsight = document.getElementById("workflowInsightPanel");
    if (wfInsight) {
      wfInsight.classList.add("hidden");
      wfInsight.innerHTML = "";
    }
    if (state.cockpit) renderCampaigns(state.cockpit);

    const clockEl = document.getElementById("statsClockBanner");
    if (clockEl) {
      clockEl.classList.add("hidden");
      clockEl.innerHTML = "";
    }
    const briefEl = document.getElementById("aiBriefBox");
    if (briefEl) {
      briefEl.classList.add("hidden");
      briefEl.innerHTML = "";
    }
    const kpiEl = document.getElementById("statsKpis");
    if (kpiEl) {
      kpiEl.querySelectorAll(".kpi-val").forEach((v) => { v.textContent = "—"; });
      kpiEl.querySelectorAll(".kpi-sub").forEach((s) => { s.textContent = "Đang đồng bộ…"; });
    }
    const waitHtml = `<div class="empty">${esc(loadingText)}</div>`;
    ["dailyChartBox", "funnelChartBox", "demoChartBox", "placementChartBox", "regionChartBox"].forEach((id) => {
      const el = document.getElementById(id);
      if (el) el.innerHTML = waitHtml;
    });
    const sec1Sum = document.getElementById("sec1Summary");
    if (sec1Sum) sec1Sum.textContent = "Đang tải số liệu…";
    const sec3Sum = document.getElementById("sec3Summary");
    if (sec3Sum) sec3Sum.textContent = "Đang tải chi tiết…";
    const treeEl = document.getElementById("statsTreeContainer");
    if (treeEl) treeEl.innerHTML = waitHtml;
    const tbody = document.getElementById("statsTableBody");
    if (tbody) tbody.innerHTML = `<tr><td colspan="10" class="empty">${esc(loadingText)}</td></tr>`;
  }

  async function loadStats() {
    if (statsAbortCtrl) statsAbortCtrl.abort();
    statsAbortCtrl = new AbortController();
    const reqSeq = ++statsReqSeq;
    const reqProj = state.statsProjectId || "ALL";

    const preset = document.getElementById("statsRangeSelect").value;
    const status = document.getElementById("statsStatusSelect").value;
    const accPick = state.statsAccountId || document.getElementById("statsAccountSelect")?.value || "";
    const treeEl = document.getElementById("statsTreeContainer");
    const tbody = document.getElementById("statsTableBody");
    const swrKey = `kh_swr_stats:${reqProj}:${preset}:${status}:${accPick || "ALL"}`;
    const cached = _swrRead(swrKey);
    if (cached) {
      state.statsLoaded = true;
      state.analyticsData = cached.data;
      renderStatsView();
      const metaEl = document.getElementById("statsMeta");
      const tsTxt = _formatSwrTime(cached.ts);
      if (metaEl && tsTxt) metaEl.textContent = `Số liệu cache lúc ${tsTxt} · đang đồng bộ mới từ Meta ở nền…`;
    } else {
      resetStatsWorkspaceUI("Đang tải số liệu & phân bổ vùng/tuổi từ Meta Insights…", false);
    }
    try {
      const accParam = accPick ? `&ad_account_id=${encodeURIComponent(accPick)}` : "";
      const projParam = reqProj && reqProj !== "ALL"
        ? `&project_id=${encodeURIComponent(reqProj)}`
        : "";
      const data = await apiGet(
        `/api/meta/cockpit-analytics?date_preset=${encodeURIComponent(preset)}&campaign_status=${encodeURIComponent(status)}${accParam}${projParam}`,
        { signal: statsAbortCtrl.signal }
      );
      if (reqSeq !== statsReqSeq || reqProj !== (state.statsProjectId || "ALL")) return;
      const respProj = data.project_id || "ALL";
      if (reqProj !== "ALL" && respProj !== reqProj) return;

      _swrWrite(swrKey, data);
      state.statsLoaded = true;
      state.analyticsData = data;
      if (!state.statsAccountId) {
        state.statsAccountId = data.account_id || "";
      }
      if ((data.accounts || []).length) {
        syncStatsAccountSelect(data.accounts, data.account_id);
      }
      if ((data.warnings || []).length) {
        showToast(data.warnings[0], "info");
      }
      renderStatsView();
    } catch (err) {
      if (err?.name === "AbortError" || reqSeq !== statsReqSeq) return;
      if (!cached) {
        if (treeEl) treeEl.innerHTML = `<div class="empty">${esc(err.message)}</div>`;
        if (tbody) tbody.innerHTML = `<tr><td colspan="10" class="empty">${esc(err.message)}</td></tr>`;
      }
    }
  }

  function renderPagePosts() {
    const filter = document.getElementById("postsCtaFilter").value;
    const listEl = document.getElementById("postsList");
    const posts = (state.pagePosts || []).filter((p) => {
      if (filter === "READY") return Boolean(p.cta_ready);
      if (filter === "MISSING") return !p.cta_ready;
      return true;
    });
    if (!posts.length) {
      listEl.innerHTML = `<div class="empty">Không có bài viết nào khớp bộ lọc.</div>`;
      return;
    }
    listEl.innerHTML = posts
      .slice(0, 60)
      .map(
        (p) => `
      <article class="post-card">
        ${p.thumbnail_url ? `<img class="post-thumb" src="${esc(p.thumbnail_url)}" alt="">` : `<div class="post-thumb"></div>`}
        <div class="post-body">
          <div class="chip-row" style="margin-top:0;">
            <span class="badge">${esc(p.media_type || "post")}</span>
            <span class="badge ${p.cta_ready ? "badge-ok" : "badge-warn"}">
              ${p.cta_ready ? "✓ Có nút Gửi tin nhắn" : "Thiếu nút Gửi tin nhắn"}
            </span>
            <span class="muted">${esc(String(p.created_time || "").slice(0, 10))}</span>
          </div>
          <p>${esc(safeSlice(p.message || "(Không có caption)", 180))}</p>
          <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:4px;">
            ${p.object_story_id && !p.cta_ready ? `<button class="btn btn-primary btn-sm js-attach-cta-dom" type="button" data-story-id="${esc(p.object_story_id)}">Gắn nút DOM</button>` : ""}
            ${p.object_story_id ? `<button class="btn btn-secondary btn-sm js-copy-post-id" type="button" data-story-id="${esc(p.object_story_id)}">Copy ID bài</button>` : ""}
            <a class="btn btn-ghost btn-sm" href="${esc(p.permalink_url || p.link)}" target="_blank" rel="noopener noreferrer">Mở bài gốc</a>
          </div>
        </div>
      </article>`
      )
      .join("");
  }

  async function loadPagePosts() {
    const days = Number(document.getElementById("postsDaysSelect").value || 30);
    const listEl = document.getElementById("postsList");
    listEl.innerHTML = `<div class="empty">Đang quét bài viết Page…</div>`;
    const until = new Date();
    const since = new Date(until.getTime() - days * 86400000);
    const iso = (d) => d.toISOString().slice(0, 10);
    const pgId = document.getElementById("postsPageSelect")?.value || state.cockpit?.active_page?.id || document.getElementById("pageSelect")?.value || "";
    const pgParam = pgId ? `&page_id=${encodeURIComponent(pgId)}` : "";
    try {
      const data = await apiGet(`/api/meta/page-posts?since=${iso(since)}&until=${iso(until)}${pgParam}`);
      state.pagePosts = data.posts || [];
      state.postsLoaded = true;
      renderPagePosts();
    } catch (err) {
      listEl.innerHTML = `<div class="empty">${esc(err.message)}</div>`;
    }
  }

  function renderWatchdog(doc) {
    state.watchdogDoc = doc;
    const badge = document.getElementById("watchdogStatusBadge");
    const meta = document.getElementById("watchdogMeta");
    const alertsEl = document.getElementById("watchdogAlertsList");
    const eventsEl = document.getElementById("watchdogEventsList");
    const eventsSum = document.getElementById("watchdogEventsSummary");
    if (!badge || !alertsEl) return;

    const st = String(doc?.status || "IDLE").toUpperCase();
    const sum = doc?.summary || {};
    badge.className = `badge ${st === "OK" ? "badge-ok" : st === "ALERT" ? "badge-err" : "badge-warn"}`;
    badge.textContent = st === "OK" ? "Ổn định 24/24" : st === "ALERT" ? `${sum.high_alerts || 0} cảnh báo đỏ` : st === "WARN" ? `${sum.total_alerts || 0} lưu ý` : "Chưa quét";

    if (doc?.last_checked_at) {
      const elp = doc.elapsed_day_pct ? ` · Qua ${doc.elapsed_day_pct}% ngày` : "";
      const tdSp = sum.spend_today !== undefined ? ` · Hôm nay $${Number(sum.spend_today || 0).toFixed(2)}` : "";
      meta.textContent = `Quét lúc: ${doc.last_checked_at.replace("T", " ").replace("+00:00", " UTC")}${elp}${tdSp} · ${sum.active_campaigns ?? 0} camp bật.`;
    }

    const pol = doc?.policy || {};
    const apEl = document.getElementById("wdAutoPauseToggle");
    const arEl = document.getElementById("wdAutoResumeToggle");
    const asEl = document.getElementById("wdAutoSilentToggle");
    const srEl = document.getElementById("wdSpikeRatio");
    const buEl = document.getElementById("wdBurnUsd");
    const smEl = document.getElementById("wdSilentMinHours");
    if (apEl) apEl.checked = Boolean(pol.auto_pause_on_spike);
    if (arEl && pol.auto_resume_on_cooldown !== undefined) arEl.checked = Boolean(pol.auto_resume_on_cooldown);
    if (asEl) asEl.checked = pol.auto_silent_followup !== false;
    if (srEl && pol.spike_ratio) srEl.value = String(pol.spike_ratio);
    if (buEl && pol.burn_no_result_usd) buEl.value = String(pol.burn_no_result_usd);
    if (smEl && pol.silent_min_hours) smEl.value = String(pol.silent_min_hours);
    renderSilentAutoBadge(pol);

    const curProj = state.activeProjectId || "ALL";
    const allProjAlerts = (doc?.alerts || []).filter((a) => {
      if (curProj === "ALL") return true;
      return !a.project_id || a.project_id === curProj;
    });
    const alerts = allProjAlerts.filter((a) => {
      if (state.redflagSevFilter === "ALL") return true;
      return String(a.severity || "").toUpperCase() === state.redflagSevFilter;
    });
    alertsEl.innerHTML = alerts.length
      ? alerts
          .map((a) => {
            const canPause = a.object_id && ["campaign", "adset", "ad"].includes(a.object_type);
            const isInboxSla = a.code === "INBOX_SLA_OVERDUE" || a.object_type === "inbox";
            const actionBtn = canPause
              ? `<button type="button" class="btn btn-warn btn-sm js-wd-pause" data-id="${esc(a.object_id)}" data-type="${esc(a.object_type)}" data-name="${esc(a.ad_name || a.adset_name || a.title)}">Pause hạ nhiệt</button>`
              : isInboxSla
              ? `<button type="button" class="btn btn-primary btn-sm js-open-inbox-sla">Mở Tab Inbox (SLA ≥10p)</button>`
              : "";
            return `
          <div class="watchdog-alert ${a.severity === "HIGH" ? "sev-high" : "sev-medium"}">
            <div class="journal-top">
              <strong>${esc(a.title)}</strong>
              <div style="display:flex;align-items:center;gap:6px;">
                ${actionBtn}
                <span class="badge ${a.severity === "HIGH" ? "badge-err" : "badge-warn"}">${a.severity === "HIGH" ? "Cần xử lý" : "Lưu ý"}</span>
              </div>
            </div>
            <div style="margin-top:4px;">${esc(a.detail)}</div>
            <div class="journal-meta" style="margin-top:4px;">
              ${a.account_name ? `<span>TKQC: ${esc(a.account_name)}</span>` : ""}
              ${a.campaign_name ? `<span>Camp: ${esc(a.campaign_name)}</span>` : ""}
            </div>
          </div>`;
          })
          .join("")
      : `<div class="empty">Tất cả chiến dịch đều ổn định · chưa có Phiếu Báo Đỏ khớp bộ lọc.</div>`;
    updateRedflagCounters();

    const coolEl = document.getElementById("watchdogCooldownList");
    const coolSum = document.getElementById("watchdogCooldownSummary");
    const queue = doc?.cooldown_queue || [];
    const coolingCnt = queue.filter((q) => q.status === "COOLING").length;
    if (coolSum) coolSum.textContent = `Hàng đợi Hồi nhịp (${coolingCnt} đang hạ nhiệt / ${queue.length} tổng)`;
    if (coolEl) {
      coolEl.innerHTML = queue.length
        ? queue
            .slice(0, 15)
            .map((q) => {
              const isCooling = q.status === "COOLING";
              return `
              <div class="audit-item">
                <div class="journal-top">
                  <strong>${esc(q.object_name)} (${esc(q.object_type)})</strong>
                  <div style="display:flex;align-items:center;gap:6px;">
                    ${isCooling ? `<button type="button" class="btn btn-success btn-sm js-wd-resume" data-id="${esc(q.object_id)}">Hồi nhịp ngay</button>` : ""}
                    <span class="badge ${isCooling ? "badge-warn" : "badge-ok"}">${isCooling ? "Đang hạ nhiệt" : "Đã hồi nhịp"}</span>
                  </div>
                </div>
                <div style="margin-top:3px;">${esc(q.reason)}</div>
                <div class="muted" style="margin-top:2px;">Pause lúc ${esc(q.paused_at)} · Hồi dự kiến: ${esc(q.cooldown_until)}</div>
              </div>`;
            })
            .join("")
        : `<div class="empty">Chưa có nhóm/bài nào trong hàng đợi hạ nhiệt.</div>`;
    }

    const events = doc?.events || [];
    if (eventsSum) eventsSum.textContent = `Lịch sử các lần quét 24/24 gần đây (${events.length})`;
    if (eventsEl) {
      eventsEl.innerHTML = events.length
        ? events
            .slice(0, 20)
            .map(
              (ev) => `
            <div class="audit-item">
              <div class="journal-top">
                <strong>${esc(ev.summary)}</strong>
                <span class="badge ${ev.status === "OK" ? "badge-ok" : ev.status === "ALERT" ? "badge-err" : "badge-warn"}">${esc(ev.status)}</span>
              </div>
              <div class="muted" style="margin-top:2px;">${esc(ev.checked_at)}</div>
            </div>`
            )
            .join("")
        : `<div class="empty">Chưa có lượt quét lịch sử nào.</div>`;
    }
  }

  function renderDomWorkerStatus(st) {
    const badge = document.getElementById("domWorkerBadge");
    const meta = document.getElementById("domWorkerMeta");
    if (!badge || !meta) return;
    if (!st || !st.playwright_installed) {
      badge.className = "badge badge-err";
      badge.textContent = "DOM Worker · Chưa có Playwright";
      meta.textContent = "Cần cài Playwright để chạy trình duyệt dự phòng 24/24.";
      return;
    }
    const needLogin = Boolean(st.needs_login);
    badge.className = `badge ${st.login_window_open ? "badge-info" : needLogin ? "badge-warn" : "badge-ok"}`;
    badge.textContent = st.login_window_open
      ? "DOM Worker · Đang chờ đăng nhập"
      : needLogin
      ? "DOM Worker · Cần đăng nhập Facebook 1 lần"
      : `DOM Worker · Sẵn sàng 24/24 (${st.browser_channel || "chrome"})`;
    const parts = [];
    if (st.sent_count > 0) parts.push(`Đã gửi qua DOM: ${st.sent_count} tin`);
    if (st.cta_attached_count > 0) parts.push(`Đã gắn CTA: ${st.cta_attached_count} bài`);
    if (st.last_login_ok_at) parts.push(`Phiên OK: ${String(st.last_login_ok_at).replace("T", " ").slice(0, 16)}`);
    if (st.last_error) parts.push(`Lưu ý: ${st.last_error}`);
    if (!parts.length) parts.push("Hỗ trợ rep 24/24 & thao tác Business Suite khi API bị giới hạn.");
    meta.textContent = parts.join(" · ");
  }

  async function loadDomWorkerStatus() {
    try {
      const st = await apiGet("/api/meta/dom-worker");
      renderDomWorkerStatus(st);
    } catch (_) {}
  }

  async function loadWatchdog(forceRun = false) {
    loadDomWorkerStatus();
    const alertsEl = document.getElementById("watchdogAlertsList");
    if (forceRun && alertsEl) alertsEl.innerHTML = `<div class="empty">Đang quét trực tiếp toàn bộ camp trên Meta…</div>`;
    try {
      const data = forceRun
        ? await apiPost("/api/meta/watchdog/run", {})
        : await apiGet("/api/meta/watchdog");
      state.watchdogLoaded = true;
      renderWatchdog(data);
      if (forceRun) showToast("Đã hoàn tất quét giám sát Camp 24/24.", "ok");
    } catch (err) {
      if (alertsEl) alertsEl.innerHTML = `<div class="empty">${esc(err.message)}</div>`;
    }
  }

  function renderJournalEntries() {
    const listEl = document.getElementById("auditLogList");
    if (!listEl) return;
    const q = String(state.journalSearch || "").trim().toLowerCase();
    const curProj = state.activeProjectId || "ALL";
    const kindFilter = state.journalKindFilter || "ALL";
    const items = (state.journalEntries || []).filter((it) => {
      if (curProj !== "ALL" && it.project_id && it.project_id !== curProj) return false;
      if (kindFilter === "DEPLOY" && !["DEPLOY_AD", "TOOL_PUBLISH"].includes(it.kind)) return false;
      if (kindFilter === "ALERT_PAUSE" && !["WATCHDOG", "PAUSE_ENABLE"].includes(it.kind)) {
        if (it.kind === "WATCHDOG") { /* keep */ }
        else if (!/pause|hồi nhịp|cảnh báo/i.test(`${it.kind || ""} ${it.kind_label || ""} ${it.title || ""}`)) return false;
      }
      if (kindFilter === "OPS_OTHER" && ["DEPLOY_AD", "TOOL_PUBLISH", "WATCHDOG"].includes(it.kind)) return false;
      if (!q) return true;
      const hay = `${it.title || ""} ${it.account_name || ""} ${it.account_id || ""} ${it.page_name || ""} ${it.project_name || ""} ${it.context || ""} ${it.kind_label || ""}`.toLowerCase();
      return hay.includes(q);
    });
    const histBadge = document.getElementById("opsHistoryBadge");
    if (histBadge) histBadge.textContent = `${items.length} log`;
    if (!items.length) {
      listEl.innerHTML = `<div class="empty">Chưa có dữ liệu lên bài hay lịch sử xử lý khớp bộ lọc.</div>`;
      return;
    }
    listEl.innerHTML = items
      .map((it) => {
        const stUp = String(it.status || "").toUpperCase();
        const stCls = stUp === "ACTIVE" || stUp === "OK" || stUp === "COMPLETED" ? "badge-ok" : stUp === "ERROR" || stUp === "DISAPPROVED" ? "badge-err" : "badge-warn";
        const kindCls = it.kind === "DEPLOY_AD" || it.kind === "TOOL_PUBLISH" ? "badge-ok" : it.kind === "WATCHDOG" ? "badge-err" : "";
        const tlCls = it.kind === "DEPLOY_AD" || it.kind === "TOOL_PUBLISH" ? "tl-deploy" : it.kind === "WATCHDOG" ? "tl-alert" : "";
        return `
          <div class="journal-row ${tlCls}">
            <div class="journal-top">
              <div class="journal-top-title">
                <span class="badge ${kindCls}">${esc(it.kind_label || it.kind)}</span>
                <strong>${esc(it.title)}</strong>
              </div>
              <span class="badge ${stCls}">${esc(stUp || "OK")}</span>
            </div>
            <div class="journal-meta">
              <span><strong>Ngày:</strong> ${esc(String(it.timestamp || "").replace("T", " ").slice(0, 16))}</span>
              <span><strong>TKQC:</strong> ${esc(it.account_name || it.account_id || "—")}</span>
              <span><strong>Page:</strong> ${esc(it.page_name || it.page_id || "—")}</span>
              ${it.context ? `<span>${esc(it.context)}</span>` : ""}
            </div>
          </div>`;
      })
      .join("");
  }

  async function loadAuditLog() {
    const listEl = document.getElementById("auditLogList");
    const df = document.getElementById("journalDateSelect")?.value || "7d";
    listEl.innerHTML = `<div class="empty">Đang tải nhật ký lên bài &amp; thao tác…</div>`;
    try {
      const data = await apiGet(`/api/meta/ops-journal?date_filter=${encodeURIComponent(df)}`);
      state.auditLoaded = true;
      state.journalEntries = data.entries || [];
      renderJournalEntries();
    } catch (err) {
      listEl.innerHTML = `<div class="empty">${esc(err.message)}</div>`;
    }
  }

  function renderPlaybookItems() {
    const listEl = document.getElementById("playbookList");
    const sumEl = document.getElementById("playbookStatsSummary");
    const badgeEl = document.getElementById("opsPlaybookBadge");
    if (!listEl) return;
    const curProj = state.activeProjectId || "ALL";
    const f = state.playbookFilter || "OPEN_ACTIVE";
    const allItems = state.playbookItems || [];
    const scopedItems = allItems.filter((it) => curProj === "ALL" || !it.project_id || it.project_id === curProj);
    const activeCount = scopedItems.filter((it) => ["OPEN", "ACTIVE"].includes(String(it.status || "").toUpperCase())).length;
    if (badgeEl) badgeEl.textContent = `${activeCount} mở`;
    const items = allItems.filter((it) => {
      if (curProj !== "ALL" && it.project_id && it.project_id !== curProj) return false;
      const st = String(it.status || "").toUpperCase();
      const kd = String(it.kind || "").toUpperCase();
      if (f === "OPEN_ACTIVE") return st === "OPEN" || st === "ACTIVE";
      if (f === "CHECKPOINT") return (kd === "CHECKPOINT" || kd === "HANDOFF") && st === "OPEN";
      if (f === "RULE") return kd === "RULE" && st === "ACTIVE";
      return true;
    });
    if (sumEl) {
      const openCp = items.filter((it) => it.status === "OPEN").length;
      const rules = items.filter((it) => it.kind === "RULE" && it.status === "ACTIVE").length;
      sumEl.textContent = `${openCp} việc đang mở · ${rules} rule/bài học đang hiệu lực`;
    }
    if (!items.length) {
      listEl.innerHTML = `<div class="empty">Chưa có bài học hay lịch hẹn kiểm tra nào khớp bộ lọc.</div>`;
      return;
    }
    listEl.innerHTML = items
      .map((it) => {
        const st = String(it.status || "").toUpperCase();
        const kd = String(it.kind || "RULE").toUpperCase();
        const stCls = st === "DONE" || st === "ACTIVE" ? "badge-ok" : st === "OPEN" ? "badge-warn" : "";
        const kindLabel = kd === "RULE" ? "Bài học / Rule" : kd === "CHECKPOINT" ? "Hẹn kiểm tra" : "Bàn giao ca";
        const kindCls = kd === "RULE" ? "badge-ok" : "badge-warn";
        const actionBtn =
          st === "OPEN"
            ? `<button class="btn btn-secondary btn-sm" type="button" data-pb-action="DONE" data-pb-id="${esc(it.id)}">Đánh dấu xong</button>`
            : st === "ACTIVE"
            ? `<button class="btn btn-ghost btn-sm" type="button" data-pb-action="ARCHIVED" data-pb-id="${esc(it.id)}">Lưu trữ</button>`
            : `<button class="btn btn-ghost btn-sm" type="button" data-pb-action="${kd === "RULE" ? "ACTIVE" : "OPEN"}" data-pb-id="${esc(it.id)}">Mở lại</button>`;
        return `
          <div class="journal-row ${kd === "RULE" ? "tl-deploy" : ""}">
            <div class="journal-top">
              <div class="journal-top-title">
                <span class="badge ${kindCls}">${esc(kindLabel)}</span>
                <strong>${esc(it.title)}</strong>
              </div>
              <div class="journal-top-actions">
                <span class="badge ${stCls}">${esc(st)}</span>
                ${actionBtn}
              </div>
            </div>
            <p style="margin:6px 0;font-size:13px;line-height:1.45;color:var(--text-1);">${esc(it.content)}</p>
            <div class="journal-meta">
              <span><strong>Nguồn:</strong> ${esc(it.actor || "Team")}</span>
              <span><strong>Ghi lúc:</strong> ${esc(String(it.created_at || "").replace("T", " ").slice(0, 16))}</span>
              ${it.due_at ? `<span><strong>Hẹn check:</strong> ${esc(it.due_at)}</span>` : ""}
              ${it.project_id ? `<span><strong>Dự án:</strong> ${esc(it.project_id)}</span>` : "<span><strong>Phạm vi:</strong> Dùng chung mọi Dự án</span>"}
              ${it.resolution_note ? `<span><strong>Kết quả:</strong> ${esc(it.resolution_note)}</span>` : ""}
            </div>
          </div>`;
      })
      .join("");
  }

  async function loadPlaybook() {
    const listEl = document.getElementById("playbookList");
    try {
      const data = await apiGet("/api/ai/playbook?limit=80");
      state.playbookLoaded = true;
      state.playbookItems = data.items || [];
      renderPlaybookItems();
    } catch (err) {
      if (listEl) listEl.innerHTML = `<div class="empty">${esc(err.message)}</div>`;
    }
  }

  function renderLearningDigest(doc) {
    const body = document.getElementById("learningDigestBody");
    const metaEl = document.getElementById("learningDigestMeta");
    const repairAllBtn = document.getElementById("runQuickRepairAllBtn");
    if (!body) return;
    const latest = doc?.latest_digest;
    const sched = doc?.schedule_state || {};
    const fmtShortStamp = (iso) => {
      const s = String(iso || "").trim();
      if (!s) return "";
      const m = s.match(/^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}:\d{2})/);
      return m ? `${m[3]}/${m[2]} ${m[4]}` : s.slice(0, 16).replace("T", " ");
    };
    const buildDualLearnHtml = () => {
      const curProj = state.activeProjectId || "ALL";
      const matchProj = (item) => curProj === "ALL" || !item?.project_id || item.project_id === curProj;
      const skillsArr = ((latest?.learned_ads_skills?.length ? latest.learned_ads_skills : state.adsSkillsOverview?.ads_skills?.items) || []).filter(matchProj);
      const voicesArr = ((latest?.learned_project_voices?.length ? latest.learned_project_voices : state.adsSkillsOverview?.voices?.items) || []).filter(matchProj);
      const learnSched = state.adsSkillsOverview?.schedule || { enabled: true, run_time: "21:00", last_run_date: "", last_run_at: "" };
      const lastSyncTxt = fmtShortStamp(latest?.generated_at || learnSched.last_run_at);
      const schedBarHtml = `
        <div class="audit-item" style="display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:10px;margin-bottom:10px;">
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
            <span class="badge ${learnSched.enabled ? "badge-ok" : "badge-warn"}">${learnSched.enabled ? "Tự học 1 lần/ngày" : "Đang tắt tự học"}</span>
            <span style="font-size:12.5px;color:var(--text-secondary);">
              ${lastSyncTxt ? `Cập nhật: <strong>${esc(lastSyncTxt)}</strong> · ` : ""}Khung tự học: <strong>${esc(learnSched.run_time || "21:00")} VN</strong>
            </span>
          </div>
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
            <label style="display:flex;align-items:center;gap:5px;font-size:12px;color:var(--text-secondary);">
              <input id="dailyLearningEnabledInput" type="checkbox" ${learnSched.enabled !== false ? "checked" : ""}> Bật hằng ngày
            </label>
            <input id="dailyLearningTimeInput" type="time" value="${esc(learnSched.run_time || "21:00")}" style="padding:4px 8px;height:32px;border-radius:8px;border:1px solid var(--border-default);background:var(--bg-canvas);color:var(--text-primary);font-size:12.5px;">
            <button id="saveDailyLearningSchedBtn" class="btn btn-secondary btn-sm" type="button">Lưu khung giờ</button>
          </div>
        </div>`;
      if (!skillsArr.length && !voicesArr.length) return schedBarHtml;
      return `${schedBarHtml}<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:12px;">
          <div style="min-width:0;">
            <h3 style="margin:0 0 8px;font-size:13px;color:var(--text-secondary);">Skill Phân tích &amp; Chỉnh Camp</h3>
            <div style="display:grid;gap:7px;">
              ${skillsArr.map((sk) => `
                <details class="audit-item mini-drop" style="margin-top:0;min-width:0;overflow:hidden;">
                  <summary style="justify-content:space-between;gap:8px;flex-wrap:wrap;">
                    <span style="font-weight:700;color:var(--text-primary);text-align:left;">${esc(sk.project_name)}</span>
                    <span class="badge ${sk.rules?.length ? "badge-ok" : ""}">${(sk.rules || []).length} rule · ${esc(sk.filename || "")}</span>
                  </summary>
                  <div class="muted" style="font-size:11.5px;margin-top:6px;">${esc(sk.headline_summary || "")}</div>
                  ${sk.markdown ? `<pre class="daily-brief-pre" style="margin-top:6px;max-height:180px;">${esc(sk.markdown)}</pre>` : ""}
                </details>`).join("") || `<div class="muted">Chưa rút skill Ads cho Dự án này.</div>`}
            </div>
          </div>
          <div style="min-width:0;">
            <h3 style="margin:0 0 8px;font-size:13px;color:var(--text-secondary);">Giọng văn &amp; File Kiến thức</h3>
            <div style="display:grid;gap:7px;">
              ${voicesArr.map((vc) => {
                const tp = vc.tone_profile || {};
                return `<div class="audit-item" style="min-width:0;overflow:hidden;">
                  <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
                    <strong>${esc(vc.project_name)}</strong>
                    <span class="badge badge-ok">${esc(vc.filename || "")}</span>
                  </div>
                  <div class="muted" style="margin-top:4px;">Xưng: <strong>${esc(tp.brand_self_ref || "bên mình")} / ${esc(tp.customer_address || "bạn")}</strong> · Học từ ${esc(vc.learned_conversations_count || 0)} hội thoại</div>
                </div>`;
              }).join("") || `<div class="muted">Chưa học giọng văn Dự án này.</div>`}
            </div>
          </div>
        </div>`;
    };
    const dualLearnHtml = buildDualLearnHtml();

    if (!latest) {
      if (repairAllBtn) repairAllBtn.classList.add("hidden");
      body.innerHTML = `${dualLearnHtml}<div class="empty">Chưa có bản đúc kết 09:30/20:30 — bấm "Quét Tin nhắn &amp; Đúc kết ngay" để tổng hợp đầy đủ.</div>`;
      return;
    }
    const sum = latest.summary || {};
    if (metaEl) {
      metaEl.textContent = `Quét gần nhất: ${fmtShortStamp(latest.generated_at)} (${latest.slot_label || ""}) · Sáng: ${sched.last_morning_date || "chờ"} · Tối: ${sched.last_evening_date || "chờ"} · Đã đẩy ${latest.content_hub_pushed || 0} brief`;
    }
    const repairs = latest.quick_repairs || [];
    if (repairAllBtn) {
      repairAllBtn.classList.toggle("hidden", repairs.length === 0);
      repairAllBtn.textContent = `Tự sửa nhanh (${repairs.length} bài)`;
    }
    const camps = latest.campaign_rows || [];
    const brief = latest.content_creative_brief || {};
    const wins = brief.winning_directives || [];
    const avoids = brief.avoid_directives || [];
    const cmps = latest.comparisons || [];

    const campHtml = camps.length
      ? `<div class="timeline-list" style="max-height:220px;">${camps.map((c) => `
          <div class="journal-row">
            <div class="journal-top">
              <strong>${esc(c.campaign_name)}</strong>
              <span class="badge ${c.replied_7d > 0 ? "badge-ok" : "badge-warn"}">${esc(c.started)} tin · ${esc(Math.min(Number(c.replied_7d || 0), Number(c.started || 0)))} rep (${esc(Math.min(100, Number(c.reply_rate_pct || 0)))}%)</span>
            </div>
            <div class="journal-meta">
              <span><strong>Chi 7d:</strong> ${esc(c.currency === "VND" ? formatVnd(c.spend_vnd) : "$" + Number(c.spend || 0).toFixed(2))}</span>
              <span><strong>Sâu ≥2 vòng:</strong> ${esc(c.depth_2)}</span>
              <span><strong>Đặt lịch/SĐT:</strong> ${esc(c.inbox_booked_or_phone)}</span>
              <span><strong>Giá/rep:</strong> ${c.cost_per_replied_vnd ? esc(formatVnd(c.cost_per_replied_vnd)) : "—"}</span>
            </div>
          </div>`).join("")}</div>`
      : `<div class="empty">Chưa có chiến dịch phát sinh tin nhắn trong 7 ngày qua.</div>`;

    const winHtml = wins.length
      ? wins.map((w) => `
          <div class="journal-row tl-deploy">
            <div class="journal-top">
              <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                <span class="badge badge-ok">Góc Đang Thắng</span>
                <strong>${esc(w.ad_name)}</strong>
              </div>
              <span class="badge badge-ok">${esc(Math.min(Number(w.replied_7d || 0), Number(w.started || 0)))}/${esc(w.started)} rep (${esc(Math.min(100, Number(w.reply_rate_pct || 0)))}%) · ${esc(w.cost_per_replied)}/rep</span>
            </div>
            <p style="margin:6px 0;font-size:13px;color:var(--text-1);">${esc(w.directive)}</p>
          </div>`).join("")
      : `<div class="empty">Chưa có bài đạt ngưỡng Winner rõ rệt.</div>`;

    const repairHtml = repairs.length
      ? repairs.map((r) => `
          <div class="journal-row tl-alert">
            <div class="journal-top">
              <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                <span class="badge badge-err">${esc(r.code)}</span>
                <strong>${esc(r.name)}</strong>
              </div>
              <button class="btn btn-danger btn-sm js-quick-repair-one" type="button" data-obj-id="${esc(r.object_id)}">Pause ngay</button>
            </div>
            <p style="margin:4px 0 0;font-size:12.5px;color:var(--text-2);">${esc(r.reason)}</p>
          </div>`).join("")
      : avoids.map((av) => `
          <div class="journal-row">
            <div class="journal-top">
              <span class="badge badge-warn">Né góc này</span>
              <strong>${esc(av.ad_name)}</strong>
            </div>
            <p style="margin:4px 0 0;font-size:12.5px;color:var(--text-2);">${esc(av.reason)}</p>
          </div>`).join("");

    body.innerHTML = `
      ${dualLearnHtml}
      ${cmps.length ? `<div class="journal-row"><span class="badge badge-info">Tiến triển vs lần quét trước</span><p style="margin:6px 0 0;font-size:13px;">${cmps.map(esc).join(" · ")}</p></div>` : ""}
      <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:12px;">
        <div><h3 style="margin:0 0 8px;font-size:13px;color:var(--text-2);">Hiệu quả Tin nhắn theo Chiến dịch (7d)</h3>${campHtml}</div>
        <div><h3 style="margin:0 0 8px;font-size:13px;color:var(--text-2);">Chỉ đạo cho Content làm Creative</h3><div class="timeline-list" style="max-height:220px;">${winHtml}</div></div>
      </div>
      ${repairHtml ? `<div><h3 style="margin:0 0 8px;font-size:13px;color:var(--text-2);">Sửa nhanh &amp; Cảnh báo bài kém</h3><div class="timeline-list" style="max-height:200px;">${repairHtml}</div></div>` : ""}
    `;
  }

  async function loadLearningDigest(forceRun = false) {
    const body = document.getElementById("learningDigestBody");
    if (forceRun && body) body.innerHTML = `<div class="empty">Đang đồng bộ Inbox, tự học Skill chỉnh Camp &amp; Giọng văn Dự án…</div>`;
    try {
      const proj = state.activeProjectId && state.activeProjectId !== "ALL" ? state.activeProjectId : "";
      const [data, skillsOv] = await Promise.all([
        forceRun
          ? apiPost("/api/ai/learning-digest/run", { slot: "manual", project_id: proj, sync_inbox: true, sync_content_hub: true, auto_distill_playbook: true })
          : apiGet("/api/ai/learning-digest"),
        apiGet(`/api/meta/ads-skill-knowledge?project_id=${encodeURIComponent(proj || "ALL")}`).catch(() => null),
      ]);
      state.learningDigest = data;
      if (skillsOv) state.adsSkillsOverview = skillsOv;
      renderLearningDigest(data);
      if (forceRun) {
        const dCnt = data?.latest_digest?.distilled_playbook_titles?.length || 0;
        showToast(`Đã tự học Skill chỉnh Camp, Giọng văn Dự án & đúc kết ${dCnt} mục Playbook.`, "ok");
        await loadPlaybook();
      }
    } catch (err) {
      if (body) body.innerHTML = `<div class="empty">${esc(err.message)}</div>`;
    }
  }

  async function loadDailyBrief(forceGen = false) {
    const pre = document.getElementById("dailyBriefContent");
    const sumEl = document.getElementById("dailyBriefSummary");
    if (!pre) return;
    if (forceGen) pre.textContent = "Đang tổng hợp báo cáo phân tích sâu hôm nay…";
    try {
      const data = forceGen
        ? await apiPost("/api/meta/daily-brief/generate", {})
        : await apiGet("/api/meta/daily-brief");
      state.dailyBrief = data;
      pre.textContent = data.markdown || "Chưa có dữ liệu.";
      if (sumEl) sumEl.textContent = `Ngày ${data.date || ""} · ${data.proposals_count ?? 0} đề xuất tối ưu`;
      if (forceGen) showToast("Đã tạo & lưu Báo cáo Phân tích Sâu hôm nay.", "ok");
    } catch (err) {
      pre.textContent = err.message;
    }
  }

  function formatVnd(val) {
    const n = Math.round(Number(val || 0));
    return `${n.toLocaleString("vi-VN")}đ`;
  }

  function formatWaitShort(mins) {
    const m = Math.max(0, Number(mins || 0));
    if (m >= 1440) return `${Math.round(m / 1440)} ngày`;
    if (m >= 60) return `${Math.round(m / 60)}h`;
    return `${m}p`;
  }

  function qualityBadgeHtml(stage, label) {
    if (stage === "BOOKED_OR_PHONE") return `<span class="badge badge-ok">${esc(label || "Có SĐT / Hẹn lịch")}</span>`;
    if (stage === "DEEP_ENGAGED") return `<span class="badge badge-info">${esc(label || "Tư vấn sâu")}</span>`;
    if (stage === "JUNK") return `<span class="badge badge-err">${esc(label || "Tin rác / Chặn User")}</span>`;
    return `<span class="badge badge-warn">${esc(label || "Hỏi giá / Thả trôi")}</span>`;
  }

  function campaignVerdictBadgeHtml(verdictCode, verdictLabel) {
    if (verdictCode === "EFFECTIVE") return `<span class="badge badge-ok">${esc(verdictLabel || "Camp Hiệu quả")}</span>`;
    if (verdictCode === "SPAM_HEAVY") return `<span class="badge badge-err">${esc(verdictLabel || "Toàn tin rác / Spam")}</span>`;
    if (verdictCode === "DROP_HEAVY") return `<span class="badge badge-warn">${esc(verdictLabel || "Hỏi giá rồi im")}</span>`;
    return `<span class="badge">${esc(verdictLabel || "Đang theo dõi")}</span>`;
  }

  function attributionBadgeHtml(attr) {
    const src = String(attr?.source || "UNATTRIBUTED").toUpperCase();
    const lbl = attr?.source_label || "Chưa rõ bài";
    if (src === "WEBHOOK" || src === "MANUAL") return `<span class="badge badge-ok" title="${esc(attr?.reason || "")}">${esc(lbl)}</span>`;
    if (src === "CONTENT_MATCH") return `<span class="badge badge-info" title="${esc(attr?.reason || "")}">${esc(lbl)}</span>`;
    return `<span class="badge badge-warn" title="${esc(attr?.reason || "")}">${esc(lbl)}</span>`;
  }

  function syncInboxCampaignSelects(campId) {
    state.inboxCampaignId = campId || "ALL";
    const s1 = document.getElementById("inboxCampaignSelect");
    const s2 = document.getElementById("inboxConvCampaignFilter");
    if (s1 && Array.from(s1.options).some((o) => o.value === state.inboxCampaignId)) s1.value = state.inboxCampaignId;
    else if (s1) s1.value = "ALL";
    if (s2 && Array.from(s2.options).some((o) => o.value === state.inboxCampaignId)) s2.value = state.inboxCampaignId;
    else if (s2) s2.value = "ALL";
  }

  function populateInboxSelects(report) {
    const projSel = document.getElementById("inboxProjectSelect");
    if (projSel) {
      const projects = report.projects || state.cockpit?.projects || [];
      projSel.innerHTML =
        `<option value="ALL">Tất cả Dự án (${projects.length})</option>` +
        projects.map((p) => `<option value="${esc(p.project_id)}">${esc(p.name || p.project_id)}</option>`).join("");
      const curProj = state.activeProjectId || report.project_id || "ALL";
      projSel.value = Array.from(projSel.options).some((o) => o.value === curProj) ? curProj : "ALL";
    }

    const camps = report.campaign_rows || [];
    const buildCampOpts = (firstLabel, maxLen) =>
      `<option value="ALL">${esc(firstLabel)} (${camps.length})</option>` +
      camps
        .map(
          (c) =>
            `<option value="${esc(c.campaign_id)}" title="[${esc(c.project_name || "Dự án")}] ${esc(c.campaign_name || c.campaign_id)}">${esc(safeSlice(c.campaign_name || c.campaign_id, maxLen))}</option>`
        )
        .join("");
    const campConfigs = [
      ["inboxCampaignSelect", "Tất cả Camp", 26],
      ["inboxConvCampaignFilter", "Mọi Camp", 16],
    ];
    campConfigs.forEach(([id, firstLabel, maxLen]) => {
      const sel = document.getElementById(id);
      if (!sel) return;
      sel.innerHTML = buildCampOpts(firstLabel, maxLen);
      const curCamp = state.inboxCampaignId || "ALL";
      sel.value = Array.from(sel.options).some((o) => o.value === curCamp) ? curCamp : "ALL";
    });
    if (!camps.some((c) => c.campaign_id === state.inboxCampaignId)) {
      state.inboxCampaignId = "ALL";
    }

    const pageSel = document.getElementById("inboxPageSelect");
    if (pageSel) {
      const curPage = pageSel.value || report.page_id || "ALL";
      const ap = getActiveProjectObject();
      const allowedPageIds = ap && (ap.page_ids || []).length ? new Set(ap.page_ids) : null;
      const pages = (report.pages || []).filter((p) => !allowedPageIds || allowedPageIds.has(p.id));
      pageSel.innerHTML =
        `<option value="ALL">Tất cả Fanpage (${pages.length})</option>` +
        pages.map((p) => `<option value="${esc(p.id)}" title="${esc(p.name)} (${esc(p.id)})">${esc(safeSlice(p.name, 26))} (…${esc(String(p.id).slice(-4))})</option>`).join("");
      if (Array.from(pageSel.options).some((o) => o.value === curPage)) pageSel.value = curPage;
      else pageSel.value = "ALL";
    }
  }

  function renderInboxKpis(report) {
    const box = document.getElementById("inboxKpis");
    if (!box) return;
    const s = report.summary || {};
    const started = Number(s.meta_started || 0);
    const replied = Number(s.meta_replied || 0);
    const replyPct = started > 0 ? `${Math.round((replied / started) * 100)}% phản hồi` : "Chưa có chat mới";
    const totalSpendVnd = (report.ad_funnel_rows || []).reduce((acc, r) => acc + Number(r.spend_vnd || 0), 0);
    const potentialCnt = Number(s.inbox_potential || 0);
    const junkCnt = Number(s.inbox_junk || 0);
    const inboxTot = Number(s.inbox_total || 0);
    const cpPotVnd = potentialCnt > 0 ? Math.round(totalSpendVnd / potentialCnt) : 0;
    const effCamps = Number(s.effective_campaigns_count || 0);
    const spamCamps = Number(s.spam_campaigns_count || 0);
    const totalCamps = (report.campaign_rows || []).length;

    const cards = [
      {
        label: "Mở chat / Chat 2 chiều",
        val: `${Number(started).toLocaleString("vi-VN")} / ${Number(replied).toLocaleString("vi-VN")}`,
        sub: replyPct,
      },
      {
        label: "Khách Tiềm năng (Lọc)",
        val: `${potentialCnt} ca`,
        sub: `${Number(s.inbox_booked_or_phone || 0)} SĐT/Hẹn · ${Number(s.inbox_deep_engaged || 0)} tư vấn sâu`,
      },
      {
        label: "Tin nhắn Rác (Cần chặn)",
        val: `${junkCnt} user`,
        sub: `${inboxTot > 0 ? Math.round((junkCnt / inboxTot) * 100) : 0}% tổng inbox · ${Number(s.inbox_price_drop || 0)} hỏi giá/im`,
      },
      {
        label: "Camp Hiệu quả / Camp Rác",
        val: `${effCamps} Tốt · ${spamCamps} Rác`,
        sub: `Trên tổng ${totalCamps} camp chạy tin nhắn`,
      },
      {
        label: "Chi phí / Khách Tiềm năng",
        val: cpPotVnd > 0 ? formatVnd(cpPotVnd) : "—",
        sub: `Tổng chi phạm vi: ${formatVnd(totalSpendVnd)}`,
      },
      {
        label: "Doanh thu / Chờ rep",
        val: formatVnd(s.manual_revenue_vnd || 0),
        sub: `${Number(s.inbox_needs_reply || 0)} chờ rep (${Number(s.inbox_sla_10m || 0)} ≥10p) · ${Number(s.capi_sent_count || 0)} CAPI`,
      },
    ];
    box.innerHTML = cards
      .map(
        (c) =>
          `<article class="kpi"><span class="kpi-label">${esc(c.label)}</span><strong class="kpi-val">${esc(c.val)}</strong><div class="muted" style="margin-top:4px;font-size:11px;">${esc(c.sub)}</div></article>`
      )
      .join("");
  }

  function renderInboxFunnel(report) {
    const strip = document.getElementById("inboxCampaignStrip");
    const tbody = document.getElementById("inboxFunnelBody");
    const sumEl = document.getElementById("inboxFunnelSummary");
    const camps = report.campaign_rows || [];
    const selectedCampId = state.inboxCampaignId || "ALL";
    const ads = (report.ad_funnel_rows || []).filter(
      (a) => selectedCampId === "ALL" || a.campaign_id === selectedCampId
    );

    if (sumEl) {
      const campLabel = selectedCampId === "ALL" ? "Tất cả Camp" : (camps.find((c) => c.campaign_id === selectedCampId)?.campaign_name || selectedCampId);
      sumEl.textContent = `${campLabel} · ${ads.length} bài quảng cáo (bấm card Camp ở trên để lọc nhanh)`;
    }

    if (strip) {
      if (!camps.length) {
        strip.innerHTML = `<div class="empty">Chưa có chiến dịch Messenger nào phát sinh số liệu trong Dự án này.</div>`;
      } else {
        // Group campaigns cleanly by Project
        const groups = new Map();
        for (const c of camps) {
          const pid = c.project_id || "unassigned";
          if (!groups.has(pid)) groups.set(pid, { project_id: pid, project_name: c.project_name || "Chưa gắn Dự án", items: [] });
          groups.get(pid).items.push(c);
        }
        strip.innerHTML = Array.from(groups.values())
          .map((grp) => {
            const potSum = grp.items.reduce((a, b) => a + Number(b.inbox_potential || 0), 0);
            const junkSum = grp.items.reduce((a, b) => a + Number(b.inbox_junk || 0), 0);
            const cardsHtml = grp.items
              .map((c) => {
                const isActive = selectedCampId === c.campaign_id;
                const clsState =
                  c.verdict_code === "SPAM_HEAVY"
                    ? "camp-verdict-spam"
                    : c.verdict_code === "EFFECTIVE"
                    ? "camp-verdict-good"
                    : "";
                return `
                  <button type="button" class="inbox-camp-card ${clsState} ${isActive ? "selected" : ""}" data-inbox-camp-id="${esc(c.campaign_id)}">
                    <div class="inbox-camp-card-head">
                      <strong>${esc(safeSlice(c.campaign_name, 46))}</strong>
                      ${campaignVerdictBadgeHtml(c.verdict_code, c.verdict_label)}
                    </div>
                    <div class="inbox-camp-card-meta">
                      <span>Chi: ${esc(formatMoneyByCur(c.spend, c.currency))} (${esc(formatVnd(c.spend_vnd))})</span>
                      <span>Mở: ${c.started} · 2C: ${c.replied_7d} · Sâu ≥2: ${c.depth_2}</span>
                      <span>Tiềm năng: <strong style="color:var(--status-success);">${c.inbox_potential || 0}</strong> (${c.inbox_booked_or_phone || 0} SĐT/Hẹn)</span>
                      <span>Tin rác: <strong style="color:${(c.inbox_junk || 0) > 0 ? "var(--status-danger)" : "inherit"};">${c.inbox_junk || 0}</strong> (${c.junk_rate_pct || 0}%)</span>
                    </div>
                    <div class="muted" style="font-size:11.5px;margin-top:6px;text-align:left;">${esc(c.verdict_reason || "")}</div>
                  </button>`;
              })
              .join("");
            return `
              <div class="inbox-proj-group">
                <div class="inbox-proj-group-head">
                  <strong>Dự án: ${esc(grp.project_name)}</strong>
                  <span class="muted">${grp.items.length} camp · ${potSum} tiềm năng · ${junkSum} tin rác</span>
                </div>
                <div class="inbox-camp-strip">${cardsHtml}</div>
              </div>`;
          })
          .join("");
      }
    }

    if (!tbody) return;
    if (!ads.length) {
      tbody.innerHTML = `<tr><td colspan="7" class="empty">Chưa có bài quảng cáo khớp Dự án / Camp đang chọn.</td></tr>`;
      return;
    }

    const verdictsByAd = {};
    for (const v of (report.distillation?.ad_verdicts || [])) {
      if (v.ad_id) verdictsByAd[v.ad_id] = v;
    }

    tbody.innerHTML = ads
      .map((a) => {
        const rev = Number(a.manual_revenue_vnd || 0);
        const v = verdictsByAd[a.ad_id] || {};
        const potCnt = Number(a.inbox_potential || 0);
        const junkCnt = Number(a.inbox_junk || 0);
        const inboxSummary = `${potCnt} Tiềm năng · ${junkCnt} Rác`;
        const trustNote = `${a.inbox_price_drop || 0} giá/im · ${a.inbox_verified || 0} chuẩn`;
        const autoTag = v.auto_reply_enabled ? `<span class="badge badge-ok" style="margin-left:4px;">Auto-Reply</span>` : v.has_script ? `<span class="badge badge-info" style="margin-left:4px;">Có mẫu</span>` : "";
        return `
          <tr>
            <td class="wrap">
              <strong>${esc(a.ad_name)}</strong>
              <div class="muted">${esc(safeSlice(a.campaign_name, 26))} · [${esc(a.funnel_tag)}] ${statusBadge(a.status)} ${autoTag}</div>
            </td>
            <td class="num">${esc(formatMoneyByCur(a.spend, a.currency))}<div class="muted">${esc(formatVnd(a.spend_vnd))}</div></td>
            <td class="num">${a.started} mở / <strong>${a.replied_7d} rep</strong><div class="muted">${Math.min(100, Number(a.reply_rate_pct || 0))}% rep</div></td>
            <td class="num"><strong>${a.depth_2}</strong><div class="muted">${a.depth_3} (≥3)</div></td>
            <td class="num">${a.cost_per_replied !== null && a.cost_per_replied !== undefined ? esc(formatMoneyByCur(a.cost_per_replied, a.currency)) : "—"}<div class="muted">${a.cost_per_replied_vnd ? esc(formatVnd(a.cost_per_replied_vnd)) : ""}</div></td>
            <td class="num"><strong>${esc(inboxSummary)}</strong><div class="muted">${esc(trustNote)}</div></td>
            <td class="num"><strong>${rev > 0 ? esc(formatVnd(rev)) : "—"}</strong>${v.distilled_note ? `<div class="muted">${esc(safeSlice(v.distilled_note, 64))}</div>` : ""}${a.inbox_needs_reply > 0 ? `<div class="muted" style="color:var(--status-warning);">${a.inbox_needs_reply} chờ rep</div>` : ""}</td>
          </tr>`;
      })
      .join("");
  }

  function renderInboxDetailPane(conv, report) {
    const pane = document.getElementById("inboxDetailPane");
    if (!pane) return;
    if (!conv) {
      pane.innerHTML = `<div class="empty">Chọn một hội thoại bên trái để đọc nội dung chat và xác nhận nguồn Ads.</div>`;
      return;
    }
    const attr = conv.attribution || {};
    const msgs = conv.messages || [];
    const adsOpts = report.ads_options || [];
    const curAdId = attr.ad_id || "";
    const curOutcome = conv.manual_outcome || "";
    const pixels = report.available_pixels || [];
    const activeProj = getActiveProjectObject();
    const projPixIds = new Set(activeProj?.pixel_ids || []);
    const sortedPixels = [...pixels].sort((a, b) => Number(projPixIds.has(b.id)) - Number(projPixIds.has(a.id)));
    const pixelOptionsHtml = sortedPixels.length
      ? sortedPixels
          .map((px) => {
            const fullLbl = `${px.name} (${px.id})${px.account_name ? ` · ${px.account_name}` : ""}`;
            const shortLbl = `${safeSlice(px.name, 16)} (…${String(px.id).slice(-4)})`;
            return `<option value="${esc(px.id)}" title="${esc(fullLbl)}">${esc(shortLbl)}</option>`;
          })
          .join("")
      : `<option value="">Chưa thấy Dataset/Pixel</option>`;
    const capiEvents = conv.capi_events || [];
    const capiHistoryHtml = capiEvents.length
      ? `<div class="chip-row" style="margin-top:8px;">${capiEvents
          .map(
            (ev) =>
              `<span class="chip ok">✓ CAPI ${esc(ev.event_name)} · ${esc(formatVnd(ev.value_vnd))} (received=${ev.events_received ?? 1}) · ${esc(String(ev.sent_at || "").slice(0, 16).replace("T", " "))}</span>`
          )
          .join("")}</div>`
      : `<div class="muted" style="margin-top:6px;">Chưa bắn CAPI cho khách này — dùng nút bên dưới sau khi khách chốt lịch hoặc chuyển khoản để dạy Meta tối ưu đúng khách thật.</div>`;
    const waitBadge = conv.needs_reply
      ? `<span class="badge ${conv.needs_reply_sla_10m ? "badge-err" : "badge-warn"}">${conv.needs_reply_sla_10m ? `SLA: Chờ rep ${formatWaitShort(conv.wait_minutes || 10)}` : "Đang chờ Page trả lời"}</span>`
      : "";
    const flowBadge = conv.flow_label ? `<span class="badge badge-info">${esc(conv.flow_label)}</span>` : "";
    const flowDraftHtml = conv.suggested_staff_reply
      ? `<div class="inbox-assign-form" style="margin-top:10px;">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
            <strong style="font-size:12.5px;">Luồng gợi ý: ${esc(conv.flow_label || "Đa luồng")}</strong>
            ${conv.escalation_reason ? `<span class="badge badge-warn">${esc(conv.escalation_reason)}</span>` : ""}
          </div>
          <textarea id="flowDraftReplyInput" rows="4" style="width:100%;margin-top:6px;resize:vertical;">${esc(conv.suggested_staff_reply)}</textarea>
          <div class="modal-actions" style="margin-top:8px;display:flex;gap:8px;flex-wrap:wrap;">
            <button class="btn btn-secondary btn-sm js-copy-flow-draft" type="button">Copy mẫu trả lời</button>
            <button class="btn btn-primary btn-sm" type="button" id="sendFlowDraftBtn" data-conv-id="${esc(conv.conv_id)}">Gửi qua Page</button>
          </div>
        </div>`
      : "";
    const adOptionsHtml =
      `<option value="">— Chưa gán bài Ad —</option>` +
      adsOpts
        .map(
          (o) =>
            `<option value="${esc(o.ad_id)}" title="[${esc(o.funnel_tag || "Ad")}] ${esc(o.ad_name)} (${esc(o.campaign_name)})" ${o.ad_id === curAdId ? "selected" : ""}>[${esc(o.funnel_tag || "Ad")}] ${esc(safeSlice(o.ad_name, 16))}</option>`
        )
        .join("");

    const msgsHtml = msgs.length
      ? msgs
          .map((m) => {
            const isPage = m.sender_role === "page";
            const ts = String(m.created_time || "").replace("T", " ").slice(0, 16);
            return `
              <div class="chat-msg ${isPage ? "page" : "cust"}">
                <div class="chat-msg-meta">${esc(m.sender_name || (isPage ? "Page" : "Khách"))} · ${esc(ts)}</div>
                <div>${esc(m.text || "(Tệp đính kèm / Nhãn dán)")}</div>
              </div>`;
          })
          .join("")
      : `<div class="empty">Chưa tải được tin nhắn chi tiết — bấm "Quét Inbox ngay" để đồng bộ.</div>`;

    const screenNote =
      conv.quality_stage === "JUNK"
        ? `<div class="muted" style="margin-top:4px;color:var(--status-danger);"><strong>Lý do lọc Rác:</strong> ${esc(conv.spam_reason || "Tin nhắn rác / Không nhu cầu")} · PSID: <code>${esc(conv.psid || "—")}</code></div>`
        : conv.potential_reason
        ? `<div class="muted" style="margin-top:4px;color:var(--status-success);"><strong>Lý do Tiềm năng:</strong> ${esc(conv.potential_reason)}</div>`
        : "";
    const scopeLine = `${conv.project_name || "Dự án"}${attr.campaign_name ? ` › ${safeSlice(attr.campaign_name, 34)}` : ""}`;

    pane.innerHTML = `
      <div class="inbox-detail-head">
        <div>
          <strong style="font-size:15px;">${esc(conv.customer_name || "Khách hàng")}</strong>
          <div class="muted">${esc(scopeLine)} · ${conv.customer_turns || 0} tin khách / ${conv.page_turns || 0} tin Page</div>
          <div class="conv-badges" style="margin-top:6px;">
            ${qualityBadgeHtml(conv.quality_stage, conv.quality_label)}
            ${flowBadge}
            ${attributionBadgeHtml(attr)}
            ${conv.has_phone ? `<span class="badge badge-ok">SĐT: ${esc(conv.phone_masked || "Đã để lại")}</span>` : ""}
            ${waitBadge}
            ${capiEvents.length ? `<span class="badge badge-ok">CAPI ✓ (${capiEvents.length})</span>` : ""}
          </div>
          ${screenNote}
        </div>
        ${conv.link ? `<a class="btn btn-secondary btn-sm" href="${esc(conv.link)}" target="_blank" rel="noopener noreferrer">${conv.quality_stage === "JUNK" ? "Mở Page để chặn User" : "Mở Inbox Page"}</a>` : ""}
      </div>

      <div class="chat-thread" id="inboxChatMessages">${msgsHtml}</div>

      ${flowDraftHtml}

      <details class="mini-drop" style="margin-top:10px;">
        <summary>Ghi nhận thủ công / Bắn CAPI (khi không thao tác qua AI)</summary>
        <form id="inboxAssignForm" class="inbox-assign-form" data-conv-id="${esc(conv.conv_id)}" style="margin-top:8px;">
          <strong style="font-size:12.5px;">Xác nhận Nguồn bài Ads &amp; Chốt kết quả thực tế</strong>
          <div class="inbox-edit-grid">
            <div>
              <label class="field-label" for="assignAdSelect">Bài Ads mang khách về</label>
              <select id="assignAdSelect">${adOptionsHtml}</select>
            </div>
            <div>
              <label class="field-label" for="assignOutcomeSelect">Kết quả tư vấn</label>
              <select id="assignOutcomeSelect">
                <option value="" ${!curOutcome ? "selected" : ""}>Tự động theo chat</option>
                <option value="BOOKED_OR_PHONE" ${curOutcome === "BOOKED_OR_PHONE" ? "selected" : ""}>Chốt hẹn / Lấy SĐT</option>
                <option value="DEEP_ENGAGED" ${curOutcome === "DEEP_ENGAGED" ? "selected" : ""}>Tư vấn sâu (tiềm năng)</option>
                <option value="PRICE_ONLY_OR_DROP" ${curOutcome === "PRICE_ONLY_OR_DROP" ? "selected" : ""}>Hỏi giá / Không chốt</option>
                <option value="JUNK" ${curOutcome === "JUNK" ? "selected" : ""}>Tin rác / Spam</option>
              </select>
            </div>
            <div>
              <label class="field-label" for="assignRevenueInput">Doanh thu chốt (VNĐ)</label>
              <input id="assignRevenueInput" type="number" min="0" step="50000" value="${Number(conv.revenue_vnd || 0)}">
            </div>
            <div>
              <label class="field-label" for="assignNotesInput">Ghi chú CSKH / Sale</label>
              <input id="assignNotesInput" type="text" value="${esc(conv.notes || "")}" placeholder="Ghi chú lịch hẹn, liệu trình…">
            </div>
          </div>
          <div class="modal-actions" style="margin-top:10px;">
            <button class="btn btn-primary btn-sm" type="submit" id="saveInboxAssignBtn">Lưu xác nhận</button>
          </div>
        </form>

        <div class="inbox-assign-form" id="inboxCapiBox">
          <strong style="font-size:12.5px;">Conversions API (CAPI) lên Meta Dataset</strong>
          <div class="inbox-edit-grid">
            <div>
              <label class="field-label" for="capiDatasetSelect">Dataset / Pixel</label>
              <select id="capiDatasetSelect">${pixelOptionsHtml}</select>
            </div>
            <div>
              <label class="field-label" for="capiEventSelect">Sự kiện gửi Meta</label>
              <select id="capiEventSelect">
                <option value="Purchase">Purchase (Chốt đơn)</option>
                <option value="Schedule">Schedule (Đặt lịch)</option>
                <option value="Lead">Lead (Tiềm năng)</option>
              </select>
            </div>
            <div>
              <label class="field-label" for="capiValueInput">Giá trị quy đổi (VNĐ)</label>
              <input id="capiValueInput" type="number" min="0" step="50000" value="${Number(conv.revenue_vnd || 0)}">
            </div>
            <div>
              <label class="field-label" for="capiTestCodeInput">Test Event Code (tùy chọn)</label>
              <input id="capiTestCodeInput" type="text" placeholder="Để trống khi bắn thật">
            </div>
          </div>
          ${capiHistoryHtml}
          <div class="modal-actions" style="margin-top:10px;">
            <button class="btn btn-success btn-sm" type="button" id="sendInboxCapiBtn" data-conv-id="${esc(conv.conv_id)}" ${sortedPixels.length ? "" : "disabled"}>Bắn CAPI lên Meta</button>
          </div>
        </div>
      </details>`;
  }

  function renderInboxConversations(report) {
    const listEl = document.getElementById("inboxConvList");
    const sumEl = document.getElementById("inboxConvSummary");
    if (!listEl) return;
    const q = String(state.inboxSearch || "").trim().toLowerCase();
    const attrF = state.inboxAttrFilter || "ALL";
    const qualF = state.inboxQualityFilter || "ALL";
    const flowF = state.inboxFlowFilter || "ALL";
    const campF = state.inboxCampaignId || "ALL";

    const filtered = (report.conversations || []).filter((c) => {
      if (campF !== "ALL" && String(c.attribution?.campaign_id || "") !== campF) return false;
      if (flowF !== "ALL" && String(c.flow_id || "") !== flowF) return false;

      const src = String(c.attribution?.source || "UNATTRIBUTED").toUpperCase();
      if (attrF === "VERIFIED" && !["WEBHOOK", "MANUAL"].includes(src)) return false;
      if (attrF === "SUGGESTED" && src !== "CONTENT_MATCH") return false;
      if (attrF === "UNATTRIBUTED" && src !== "UNATTRIBUTED") return false;

      if (qualF === "SLA_10M" && !c.needs_reply_sla_10m) return false;
      else if (qualF === "NEEDS_REPLY" && !c.needs_reply) return false;
      else if (qualF === "POTENTIAL" && !["BOOKED_OR_PHONE", "DEEP_ENGAGED"].includes(c.quality_stage)) return false;
      else if (qualF !== "ALL" && qualF !== "NEEDS_REPLY" && qualF !== "SLA_10M" && qualF !== "POTENTIAL" && c.quality_stage !== qualF) return false;

      if (q) {
        const hay = `${c.customer_name || ""} ${c.psid || ""} ${c.project_name || ""} ${c.page_name || ""} ${c.snippet || ""} ${c.customer_summary_text || ""} ${c.attribution?.ad_name || ""} ${c.attribution?.campaign_name || ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    if (sumEl) {
      const potN = filtered.filter((c) => ["BOOKED_OR_PHONE", "DEEP_ENGAGED"].includes(c.quality_stage)).length;
      const junkN = filtered.filter((c) => c.quality_stage === "JUNK").length;
      sumEl.textContent = `Hiển thị ${filtered.length} / ${(report.conversations || []).length} hội thoại (${potN} tiềm năng · ${junkN} tin rác cần chặn)`;
    }

    if (!filtered.length) {
      listEl.innerHTML = `<div class="empty">Không có hội thoại nào khớp Dự án / Camp / Bộ lọc hiện tại.</div>`;
      renderInboxDetailPane(null, report);
      return;
    }

    let selected = filtered.find((c) => c.conv_id === state.selectedConvId);
    if (!selected) {
      selected = filtered[0];
      state.selectedConvId = selected.conv_id;
    }

    listEl.innerHTML = filtered
      .map((c) => {
        const isSel = c.conv_id === selected.conv_id;
        const ts = String(c.updated_time || "").replace("T", " ").slice(0, 16);
        const adName = c.attribution?.ad_name ? safeSlice(c.attribution.ad_name, 30) : "";
        return `
          <button type="button" class="conv-row ${isSel ? "selected" : ""}" data-conv-id="${esc(c.conv_id)}">
            <div class="conv-row-head">
              <strong>${esc(c.customer_name || "Khách hàng")}</strong>
              <span class="muted">${esc(ts)}</span>
            </div>
            <div class="conv-snippet">${esc(safeSlice(c.opening_text || c.snippet || "(Không có nội dung text)", 96))}</div>
            <div class="conv-badges">
              ${qualityBadgeHtml(c.quality_stage, c.quality_label)}
              ${c.has_phone ? `<span class="badge badge-ok">${esc(c.phone_masked || "SĐT")}</span>` : ""}
              ${c.needs_reply ? `<span class="badge ${c.needs_reply_sla_10m ? "badge-err" : "badge-warn"}">${c.needs_reply_sla_10m ? `Đợi ${formatWaitShort(c.wait_minutes || 10)}` : "Chờ rep"}</span>` : ""}
              ${adName ? `<span class="muted" style="font-size:11px;">→ ${esc(adName)}</span>` : ""}
            </div>
          </button>`;
      })
      .join("");

    renderInboxDetailPane(selected, report);
  }

  function renderSilentAutoBadge(pol) {
    const autoBadge = document.getElementById("inboxSilentAutoBadge");
    const subDesc = document.getElementById("inboxSilentSubDesc");
    const enabled = pol?.auto_silent_followup !== false;
    const minH = Number(pol?.silent_min_hours || 2.0);
    if (autoBadge) {
      autoBadge.className = `badge ${enabled ? "badge-ok" : "badge-warn"}`;
      autoBadge.textContent = enabled ? `Tự động ≥${minH}h` : "Tự nhắc: Tắt";
    }
    if (subDesc) {
      subDesc.textContent = enabled
        ? `Page đã tư vấn nhưng khách im ≥ ${minH} giờ → tự nhắc nhẹ 1 lần (08:00–21:30).`
        : `Page đã trả lời nhưng khách im ≥ ${minH} giờ (tự nhắc nền đang tắt).`;
    }
  }

  function renderInboxDistillation(report) {
    const funnelEl = document.getElementById("inboxDistillFunnel");
    const topicsEl = document.getElementById("inboxTopicsList");
    const slaEl = document.getElementById("inboxUrgentSlaList");
    const slaPill = document.getElementById("inboxSlaSubPill");
    const potListEl = document.getElementById("inboxPotentialLeadsList");
    const potPillEl = document.getElementById("inboxPotentialCountPill");
    const spamListEl = document.getElementById("inboxSpamUsersList");
    const spamPillEl = document.getElementById("inboxSpamCountPill");
    const dist = report?.distillation || {};
    const f = dist.funnel || {};
    const campF = state.inboxCampaignId || "ALL";

    if (slaPill) {
      const cnt = Number(f.sla_10m || 0);
      slaPill.textContent = String(cnt);
      slaPill.classList.toggle("hidden", cnt <= 0);
    }

    const potLeads = (dist.potential_leads || []).filter((x) => campF === "ALL" || x.campaign_id === campF);
    if (potPillEl) potPillEl.textContent = `${potLeads.length} khách`;
    if (potListEl) {
      potListEl.innerHTML = potLeads.length
        ? potLeads
            .map(
              (p) => `
            <button type="button" class="screen-row screen-row-good js-jump-screen-conv" data-conv-id="${esc(p.conv_id)}" data-quality="POTENTIAL">
              <div class="screen-row-top">
                <strong>${esc(p.customer_name || "Khách")}${p.phone_masked ? ` · ${esc(p.phone_masked)}` : ""}</strong>
                ${qualityBadgeHtml(p.quality_stage, p.quality_label)}
              </div>
              <div class="muted" style="font-size:11px;">${esc(p.project_name || "")}${p.campaign_name ? ` › ${esc(safeSlice(p.campaign_name, 34))}` : ""}${p.ad_name ? ` › ${esc(safeSlice(p.ad_name, 28))}` : ""}</div>
              <div style="font-size:12px;margin-top:3px;">${esc(safeSlice(p.snippet || "", 88))}</div>
              <div class="muted" style="font-size:11px;margin-top:2px;color:var(--status-success);">${esc(p.potential_reason || "")}</div>
            </button>`
            )
            .join("")
        : `<div class="empty">Chưa có hội thoại tiềm năng nào khớp phạm vi Dự án / Camp này.</div>`;
    }

    const spamUsers = (dist.spam_users_to_block || []).filter((x) => campF === "ALL" || x.campaign_id === campF);
    if (spamPillEl) spamPillEl.textContent = `${spamUsers.length} user`;
    if (spamListEl) {
      spamListEl.innerHTML = spamUsers.length
        ? spamUsers
            .map(
              (u) => `
            <div class="screen-row screen-row-spam">
              <div class="screen-row-top">
                <strong>${esc(u.customer_name || "User")}</strong>
                <span class="badge badge-err">Chặn User</span>
              </div>
              <div class="muted" style="font-size:11px;">PSID: <code>${esc(u.psid || "—")}</code> · ${esc(u.project_name || "")}${u.campaign_name ? ` › ${esc(safeSlice(u.campaign_name, 30))}` : ""}</div>
              <div style="font-size:12px;margin-top:3px;">${esc(safeSlice(u.snippet || "(Không có nội dung text)", 88))}</div>
              <div class="screen-row-foot">
                <span class="muted" style="font-size:11px;color:var(--status-danger);">${esc(u.spam_reason || "Tin nhắn rác")}</span>
                <div style="display:flex;gap:6px;align-items:center;">
                  <button type="button" class="btn btn-secondary btn-xs js-jump-screen-conv" data-conv-id="${esc(u.conv_id)}" data-quality="JUNK">Xem chat</button>
                  ${u.link ? `<a class="btn btn-danger btn-xs" href="${esc(u.link)}" target="_blank" rel="noopener noreferrer">Chặn trên Page →</a>` : ""}
                </div>
              </div>
            </div>`
            )
            .join("")
        : `<div class="empty">Không có user tin nhắn rác cần chặn trong phạm vi đang chọn.</div>`;
    }

    if (funnelEl) {
      const steps = [
        { label: "1. Tổng hội thoại Inbox", val: `${f.inbox_total || 0}`, sub: `${f.needs_reply || 0} ca đang chờ Page trả lời` },
        { label: "2. Tư vấn sâu (≥2 lượt)", val: `${f.deep_engaged || 0} (${f.deep_rate_pct || 0}%)`, sub: "Khách hỏi kỹ liệu trình / tình trạng" },
        { label: "3. Có SĐT / Đặt lịch", val: `${f.booked_or_phone || 0} (${f.booked_rate_pct || 0}%)`, sub: "Khách tiềm năng chốt quầy" },
        { label: "4. Hỏi giá rồi thả trôi", val: `${f.price_drop || 0} (${f.drop_rate_pct || 0}%)`, sub: "Nhóm dễ rớt sau khi báo giá" },
        { label: "5. Chờ rep ≥ 10 phút", val: `${f.sla_10m || 0} khách`, sub: f.avg_wait_minutes ? `TB đợi ${f.avg_wait_minutes} phút` : "CSKH đang rep kịp thời" },
      ];
      funnelEl.innerHTML = steps
        .map(
          (st) => `
          <div class="wf-step-card">
            <span class="wf-step-label">${esc(st.label)}</span>
            <strong class="wf-step-val">${esc(st.val)}</strong>
            <span class="wf-step-sub">${esc(st.sub)}</span>
          </div>`
        )
        .join("");
    }

    const flowStripEl = document.getElementById("inboxFlowStrip");
    if (flowStripEl) {
      const flows = dist.flow_breakdown || [];
      flowStripEl.innerHTML = flows.length
        ? `<span class="muted" style="font-size:11.5px;align-self:center;">Luồng xử lý:</span>` +
          flows
            .map((fl) => {
              const repTag = fl.needs_reply_count > 0 ? ` · ${fl.needs_reply_count} chờ rep` : "";
              return `<button type="button" class="chip js-jump-flow ${state.inboxFlowFilter === fl.flow_id ? "ok" : ""}" data-flow-id="${esc(fl.flow_id)}">${esc(fl.flow_label)}: <strong>${fl.count}</strong>${esc(repTag)}</button>`;
            })
            .join("")
        : "";
    }

    if (topicsEl) {
      const topics = dist.top_topics || [];
      topicsEl.innerHTML = topics.length
        ? topics
            .map(
              (t) => `
            <div class="funnel-row">
              <div class="funnel-row-head">
                <strong>${esc(t.label)}</strong>
                <span>${t.count} ca · <span class="badge ${t.drop_rate_pct >= 50 ? "badge-err" : "badge-ok"}">${t.drop_rate_pct}% thả trôi</span></span>
              </div>
              <div class="funnel-row-meta" style="margin-top:4px;">
                <span>Chốt SĐT/Lịch: <strong>${t.booked_count}</strong> · Thả trôi: ${t.drop_count}</span>
              </div>
              <div class="muted" style="font-size:11.5px;margin-top:4px;">${esc(t.recommended_reply)}</div>
            </div>`
            )
            .join("")
        : `<div class="empty">Chưa đủ nội dung hội thoại để phân nhóm chủ đề.</div>`;
    }

    if (slaEl) {
      const urgent = dist.urgent_sla || [];
      slaEl.innerHTML = urgent.length
        ? urgent
            .map(
              (u) => `
            <button type="button" class="sla-urgent-row js-jump-sla-conv" data-conv-id="${esc(u.conv_id)}" style="width:100%;text-align:left;cursor:pointer;">
              <div style="min-width:0;">
                <strong>${esc(u.customer_name || "Khách")}</strong> <span class="badge badge-err">Đợi ${formatWaitShort(u.wait_minutes)}</span>
                <div class="muted" style="font-size:11px;">${esc(u.page_name || "")}${u.ad_name ? ` · ${esc(safeSlice(u.ad_name, 36))}` : ""}</div>
                <div style="margin-top:2px;">${esc(safeSlice(u.snippet || "", 90))}</div>
              </div>
              <span class="muted" style="font-size:11px;white-space:nowrap;">Xem chat →</span>
            </button>`
            )
            .join("")
        : `<div class="empty">Tuyệt vời — hiện không có khách nào chờ trả lời quá 10 phút.</div>`;
    }

    const capiEl = document.getElementById("inboxCapiQueueList");
    const capiPill = document.getElementById("inboxCapiPendingPill");
    const capiBtnAll = document.getElementById("pushAllHotCapiBtn");
    const allCapiCands = (dist.capi_candidates || []).filter((x) => {
      const pFilter = state.activeProjectId || "ALL";
      return pFilter === "ALL" || x.project_id === pFilter;
    });
    const hotCapiCands = allCapiCands.filter((x) => x.tier === "HOT_PURCHASE" || x.tier === "HOT_BOOKED");
    const capiCands = hotCapiCands.length ? hotCapiCands : allCapiCands.slice(0, 6);
    const unsentCapi = capiCands.filter((x) => !x.already_sent_capi);
    if (capiPill) capiPill.textContent = `${unsentCapi.length} chờ đẩy / ${capiCands.length}`;
    if (capiBtnAll) capiBtnAll.disabled = !unsentCapi.some((x) => x.tier === "HOT_PURCHASE" || x.tier === "HOT_BOOKED");
    if (capiEl) {
      capiEl.innerHTML = capiCands.length
        ? capiCands
            .map((c) => {
              const evBadge = c.recommended_event === "Purchase"
                ? `<span class="badge badge-ok">Purchase · ${formatVnd(c.recommended_value_vnd || 0)}</span>`
                : `<span class="badge badge-info">${esc(c.recommended_event)}</span>`;
              const statusEl = c.already_sent_capi
                ? `<span class="badge badge-ok">Đã gửi CAPI ✓</span>`
                : `<button type="button" class="btn btn-primary btn-xs js-push-single-capi" data-conv-id="${esc(c.conv_id)}" data-dataset-id="${esc(c.dataset_id || "")}" ${c.dataset_id ? "" : "disabled"}>Đẩy CAPI</button>`;
              return `
                <div class="screen-row ${c.already_sent_capi ? "" : "screen-row-good"}">
                  <div class="screen-row-top">
                    <strong>${esc(c.customer_name || "Khách")}${c.phone_masked ? ` · ${esc(c.phone_masked)}` : ""}</strong>
                    ${evBadge}
                  </div>
                  <div class="muted" style="font-size:11px;">${esc(c.project_name || "")} · Dataset: <code>${esc(c.dataset_id || "Chưa gắn")}</code>${c.ad_name ? ` › ${esc(safeSlice(c.ad_name, 26))}` : ""}</div>
                  <div class="screen-row-foot">
                    <span class="muted" style="font-size:11px;">${esc(c.reason || "")}</span>
                    <div style="display:flex;gap:6px;align-items:center;">
                      <button type="button" class="btn btn-secondary btn-xs js-jump-screen-conv" data-conv-id="${esc(c.conv_id)}" data-quality="POTENTIAL">Xem chat</button>
                      ${statusEl}
                    </div>
                  </div>
                </div>`;
            })
            .join("")
        : `<div class="empty">Chưa có ca tiềm năng hoặc đơn chốt nào trong phạm vi Dự án đang chọn.</div>`;
    }

    const silentEl = document.getElementById("inboxSilentLeadsList");
    const silentPill = document.getElementById("inboxSilentPendingPill");
    const silentBtnAll = document.getElementById("sendAllSilentFollowupBtn");
    renderSilentAutoBadge(state.watchdogDoc?.policy || {});
    const silentCands = (dist.silent_leads || []).filter((x) => {
      const pFilter = state.activeProjectId || "ALL";
      return pFilter === "ALL" || x.project_id === pFilter;
    });
    const pendingSilent = silentCands.filter((x) => !x.already_nudged);
    if (silentPill) silentPill.textContent = `${pendingSilent.length} cần nhắc`;
    if (silentBtnAll) silentBtnAll.disabled = pendingSilent.length === 0;
    if (silentEl) {
      silentEl.innerHTML = silentCands.length
        ? silentCands
            .map((s) => {
              const actionEl = s.already_nudged
                ? `<span class="badge badge-ok">Đã nhắc ✓</span>`
                : `<button type="button" class="btn btn-primary btn-xs js-send-single-silent" data-conv-id="${esc(s.conv_id)}">Gửi nhắc</button>`;
              return `
                <div class="screen-row">
                  <div class="screen-row-top">
                    <strong>${esc(s.customer_name || "Khách")}</strong>
                    <span class="badge badge-warn">Im ${s.silence_hours}h · Còn ${s.window_remaining_hours}h</span>
                  </div>
                  <div class="muted" style="font-size:11px;">${esc(s.project_name || "")}${s.ad_name ? ` › ${esc(safeSlice(s.ad_name, 26))}` : ""}</div>
                  <div style="font-size:12px;margin-top:4px;background:var(--bg-elevated);padding:6px 8px;border-radius:6px;border:1px solid var(--border-subtle);">${esc(s.suggested_nudge || "")}</div>
                  <div class="screen-row-foot">
                    <span class="muted" style="font-size:11px;">Khách nhắn gần nhất: "${esc(safeSlice(s.last_cust_text || "", 44))}"</span>
                    <div style="display:flex;gap:6px;align-items:center;">
                      <button type="button" class="btn btn-secondary btn-xs js-jump-screen-conv" data-conv-id="${esc(s.conv_id)}" data-quality="ALL">Xem chat</button>
                      ${actionEl}
                    </div>
                  </div>
                </div>`;
            })
            .join("")
        : `<div class="empty">Không có khách im lặng (≥ 2h) còn trong khung 24h Meta.</div>`;
    }

    const pbEl = document.getElementById("inboxSalesPlaybookList");
    if (pbEl) {
      const pbs = (report?.closing_playbooks || []).filter((x) => {
        const pFilter = state.activeProjectId || "ALL";
        return pFilter === "ALL" || x.project_id === pFilter;
      });
      pbEl.innerHTML = pbs.length
        ? pbs
            .map((pb) => {
              const rows = (pb.sales_closing_playbook || [])
                .map(
                  (item) => `
                  <div class="funnel-row">
                    <div class="funnel-row-head">
                      <strong>${esc(item.title)}</strong>
                      <button type="button" class="btn btn-secondary btn-xs js-copy-sales-script" data-script="${esc(item.script)}">Copy mẫu</button>
                    </div>
                    <div class="muted" style="font-size:11px;margin-top:2px;">Tín hiệu: ${esc(item.trigger)}</div>
                    <div style="font-size:12.5px;margin-top:4px;">"${esc(item.script)}"</div>
                  </div>`
                )
                .join("");
              return `<div style="margin-bottom:10px;"><div class="muted" style="font-size:12px;font-weight:600;margin-bottom:6px;">${esc(pb.project_name)}</div>${rows}</div>`;
            })
            .join("")
        : `<div class="empty">Chưa có kịch bản chốt sale cho Dự án này.</div>`;
    }
  }

  function renderInboxScripts() {
    const scripts = state.inboxScripts || {};
    const adRules = Object.values(scripts.ad_rules || {});
    const canned = scripts.canned_replies || [];
    const listEl = document.getElementById("inboxScriptsReadOnlyList");
    if (listEl) {
      const activeAuto = adRules.filter((r) => r.auto_reply_enabled).length;
      const chips = [
        `<span class="chip">${adRules.length} kịch bản Ads (${activeAuto} đang bật Auto-Reply)</span>`,
        `<span class="chip">${canned.length} câu mẫu CSKH</span>`,
      ];
      for (const r of adRules.slice(0, 6)) {
        const srcHint = r.creative_source_summary ? ` · ${r.creative_source_summary}` : "";
        chips.push(`<span class="chip ${r.auto_reply_enabled ? "ok" : ""}">${esc(safeSlice(r.ad_name || r.ad_id, 30))}${esc(srcHint)} · ${r.auto_reply_enabled ? "Auto ON" : "Mẫu"}</span>`);
      }
      listEl.innerHTML = `<div class="chip-row">${chips.join("")}</div>`;
    }

    const kbEl = document.getElementById("inboxKnowledgeCards");
    const kbItems = state.inboxKnowledge?.items || [];
    if (kbEl) {
      kbEl.innerHTML = kbItems.length
        ? kbItems
            .map((it) => {
              const tp = it.tone_profile || {};
              const statusCls = it.file_exists ? "badge-ok" : "badge-warn";
              const statusTxt = it.file_exists ? `${it.filename} (${it.learned_conversations_count} ca)` : "Chưa tạo file";
              return `
                <details class="mini-drop">
                  <summary>
                    <strong>${esc(it.project_name)}</strong>
                    <span class="badge ${statusCls}" style="margin-left:6px;">${esc(statusTxt)}</span>
                    ${tp.brand_self_ref ? `<span class="muted" style="margin-left:6px;">Xưng: ${esc(tp.brand_self_ref)} / ${esc(tp.customer_address || "chị")}</span>` : ""}
                  </summary>
                  <pre class="daily-brief-pre" style="margin-top:6px;max-height:220px;">${esc(it.markdown || "Chưa có dữ liệu kiến thức — bảo AI đồng bộ kiến thức dự án này.")}</pre>
                </details>`;
            })
            .join("")
        : `<div class="muted">Đang tải thông tin file kiến thức Dự án…</div>`;
    }
  }

  async function loadMessengerScripts() {
    try {
      const [scriptsData, kbData] = await Promise.all([
        apiGet(`/api/meta/messenger-scripts?project_id=${encodeURIComponent(state.activeProjectId || "ALL")}`),
        apiGet(`/api/meta/project-reply-knowledge?project_id=${encodeURIComponent(state.activeProjectId || "ALL")}`).catch(() => ({ items: [] })),
      ]);
      state.inboxScripts = scriptsData;
      state.inboxKnowledge = kbData;
      state.inboxScriptsLoaded = true;
      renderInboxScripts();
    } catch (err) {
      showToast(err.message, "err");
    }
  }

  function activateInboxSubTab(sub) {
    const valid = ["distill", "manage"].includes(sub) ? sub : "distill";
    state.inboxSubTab = valid;
    document.querySelectorAll("#inboxSubTabs .ops-subtab").forEach((b) => {
      const isMatch = b.dataset.inboxSub === valid;
      b.classList.toggle("active", isMatch);
      b.setAttribute("aria-selected", isMatch ? "true" : "false");
    });
    const mapPanels = {
      distill: "inboxSubDistill",
      manage: "inboxSubManage",
    };
    Object.entries(mapPanels).forEach(([key, pid]) => {
      const el = document.getElementById(pid);
      if (el) el.classList.toggle("active", key === valid);
    });
  }

  function renderInboxReport(report) {
    state.inboxReport = report;
    populateInboxSelects(report);
    const metaEl = document.getElementById("inboxSyncMeta");
    if (metaEl) {
      metaEl.textContent = report.last_synced_at
        ? `Đồng bộ Inbox lần cuối: ${report.last_synced_at.replace("T", " ").replace("+00:00", " UTC")} · ${(report.conversations || []).length} hội thoại đã lưu.`
        : `Chưa quét Inbox từ Facebook Graph API — bấm "Quét Inbox ngay" để kéo hội thoại mới nhất.`;
    }
    const vtEl = document.getElementById("inboxVerifyToken");
    if (vtEl && report.webhook_verify_token) vtEl.textContent = report.webhook_verify_token;
    renderInboxKpis(report);
    renderInboxDistillation(report);
    renderInboxFunnel(report);
    renderInboxConversations(report);
    if (state.inboxScriptsLoaded) renderInboxScripts();
    else loadMessengerScripts();
  }

  async function loadInboxReport() {
    if (inboxAbortCtrl) inboxAbortCtrl.abort();
    inboxAbortCtrl = new AbortController();
    const reqSeq = ++inboxReqSeq;
    const tbody = document.getElementById("inboxFunnelBody");
    const pageId = document.getElementById("inboxPageSelect")?.value || "ALL";
    const projId = state.activeProjectId || "ALL";
    const preset = document.getElementById("inboxRangeSelect")?.value || "last_7d";
    const swrKey = `kh_swr_inbox:${projId}:${pageId}:${preset}`;
    const cached = _swrRead(swrKey);
    if (cached) {
      state.inboxLoaded = true;
      renderInboxReport(cached.data);
      const metaEl = document.getElementById("inboxSyncMeta");
      const tsTxt = _formatSwrTime(cached.ts);
      if (metaEl && tsTxt) metaEl.textContent = `${metaEl.textContent} · cache lúc ${tsTxt} (đang đồng bộ mới…)`;
    } else if (tbody) {
      tbody.innerHTML = `<tr><td colspan="8" class="empty">Đang tổng hợp số liệu Messenger &amp; Inbox…</td></tr>`;
    }
    try {
      const qs = new URLSearchParams({ date_preset: preset });
      if (pageId && pageId !== "ALL") qs.set("page_id", pageId);
      if (projId && projId !== "ALL") qs.set("project_id", projId);
      const data = await apiGet(`/api/meta/messenger-report?${qs.toString()}`, { signal: inboxAbortCtrl.signal });
      if (reqSeq !== inboxReqSeq || projId !== (state.activeProjectId || "ALL")) return;
      _swrWrite(swrKey, data);
      state.inboxLoaded = true;
      renderInboxReport(data);
    } catch (err) {
      if (err?.name === "AbortError" || reqSeq !== inboxReqSeq) return;
      if (!cached) {
        if (tbody) tbody.innerHTML = `<tr><td colspan="8" class="empty">${esc(err.message)}</td></tr>`;
        showToast(err.message, "err");
      }
    }
  }

  async function syncInboxNow() {
    const btn = document.getElementById("syncInboxBtn");
    const pageId = document.getElementById("inboxPageSelect")?.value || "ALL";
    const projId = state.activeProjectId || "ALL";
    if (btn) btn.disabled = true;
    try {
      const body = { limit: 35 };
      if (pageId && pageId !== "ALL") body.page_id = pageId;
      if (projId && projId !== "ALL") body.project_id = projId;
      const res = await apiPost("/api/meta/messenger-sync", body);
      const errCnt = (res.errors || []).length;
      showToast(
        `Đã quét ${res.synced_count || 0} hội thoại từ ${(res.pages_synced || []).length} Fanpage${errCnt ? ` (${errCnt} lỗi nhỏ)` : ""}.`,
        errCnt ? "info" : "ok"
      );
      await loadInboxReport();
    } catch (err) {
      showToast(err.message, "err");
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  function activateOpsSubTab(sub) {
    const alias = sub === "history" || sub === "playbook" || sub === "journal" ? "journal" : "today";
    state.opsSubTab = alias;
    document.querySelectorAll("#opsSubTabs .ops-subtab").forEach((b) => {
      const isMatch = b.dataset.opsSub === alias;
      b.classList.toggle("active", isMatch);
      b.setAttribute("aria-selected", isMatch ? "true" : "false");
    });
    const mapPanels = { today: "opsSubToday", journal: "opsSubJournal" };
    Object.entries(mapPanels).forEach(([key, pid]) => {
      const el = document.getElementById(pid);
      if (el) el.classList.toggle("active", key === alias);
    });
    if (alias === "journal") {
      if (!state.auditLoaded) loadAuditLog();
      if (!state.playbookLoaded) loadPlaybook();
    }
  }

  function selectGlobalProject(pid) {
    const nextPid = pid || "ALL";
    state.activeProjectId = nextPid;
    state.statsProjectId = nextPid;
    state.tab2Mode = "workspace";
    state.workflowMode = "OVERVIEW";
    state.purposeMode = "ALL";
    state.inboxLoaded = false;
    state.inboxReport = null;
    state.inboxScriptsLoaded = false;
    state.inboxKnowledge = null;
    state.statsAccountId = "ALL";
    const sel = document.getElementById("statsAccountSelect");
    if (sel) sel.value = "ALL";
    state.chartGroupMode = nextPid !== "ALL" ? "funnel" : "project";
    const inboxPageSel = document.getElementById("inboxPageSelect");
    if (inboxPageSel) inboxPageSel.value = "ALL";
    state.inboxCampaignId = "ALL";

    syncWorkspaceMode();
    updateWorkspaceBreadcrumb();
    renderGlobalProjectShell();
    if (state.cockpit) {
      renderHandoff(state.cockpit);
      renderCampaigns(state.cockpit);
    }
    if (state.watchdogDoc) renderWatchdog(state.watchdogDoc);
    if (state.auditLoaded) renderJournalEntries();
    if (state.playbookLoaded) renderPlaybookItems();
    if (state.activeTab === "stats") loadStats();
    if (state.activeTab === "inbox") loadInboxReport();
  }

  function activateTab(target) {
    const valid = ["assets", "stats", "library", "inbox"].includes(target) ? target : "assets";
    state.activeTab = valid;
    document.querySelectorAll(".tab").forEach((b) => {
      const isMatch = b.dataset.tab === valid;
      b.classList.toggle("active", isMatch);
      b.setAttribute("aria-selected", isMatch ? "true" : "false");
    });
    document.querySelectorAll(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === `tab-${valid}`));
    if (location.hash !== `#${valid}`) {
      history.replaceState(null, "", `#${valid}`);
    }
    if (valid === "stats") {
      syncWorkspaceMode();
      if (!state.statsLoaded) loadStats();
    }
    if (valid === "library") {
      activateOpsSubTab(state.opsSubTab || "today");
      if (!state.watchdogLoaded) loadWatchdog(false);
      if (!state.auditLoaded) loadAuditLog();
      if (!state.playbookLoaded) loadPlaybook();
      if (!state.learningDigest) loadLearningDigest(false);
      if (!state.dailyBrief) loadDailyBrief(false);
    }
    if (valid === "inbox") {
      if (!state.watchdogLoaded) loadWatchdog(false);
      if (!state.inboxLoaded) loadInboxReport();
    }
  }

  // Tab switching & URL hash routing (#assets, #stats, #library)
  document.querySelectorAll(".tab").forEach((btn) => {
    btn.addEventListener("click", () => activateTab(btn.dataset.tab));
  });
  window.addEventListener("hashchange", () => {
    const h = location.hash.replace(/^#/, "").trim();
    if (h) activateTab(h);
  });

  // Campaign filters & inline actions
  document.querySelectorAll("[data-camp-filter]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-camp-filter]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.campFilter = btn.dataset.campFilter;
      if (state.cockpit) renderCampaigns(state.cockpit);
    });
  });
  document.getElementById("campSearchInput").addEventListener("input", (e) => {
    state.campSearch = e.target.value || "";
    if (state.cockpit) renderCampaigns(state.cockpit);
  });

  document.getElementById("toggleExpandAllBtn").addEventListener("click", (e) => {
    state.expandAllAdsets = !state.expandAllAdsets;
    e.currentTarget.textContent = state.expandAllAdsets ? "Thu gọn nhóm" : "Mở hết nhóm";
    if (!state.expandAllAdsets) {
      state.openAdsetIds.clear();
    }
    if (state.cockpit) renderCampaigns(state.cockpit);
  });

  document.getElementById("tab-assets").addEventListener("click", (e) => {
    const sum = e.target.closest("summary");
    if (!sum) return;
    if (e.target.closest("button")) {
      // Prevent native <summary> toggle while allowing bubble click handlers to run.
      e.preventDefault();
      return;
    }
    const link = e.target.closest("a[href]");
    if (link) {
      e.preventDefault();
      window.open(link.href, "_blank", "noopener,noreferrer");
    }
  });

  document.getElementById("campaignsTree").addEventListener("toggle", (e) => {
    const det = e.target;
    if (!(det instanceof HTMLDetailsElement)) return;
    if (det.dataset.campId) {
      if (det.open) state.openCampIds.add(det.dataset.campId);
      else state.openCampIds.delete(det.dataset.campId);
    } else if (det.dataset.adsetId) {
      if (det.open) state.openAdsetIds.add(det.dataset.adsetId);
      else state.openAdsetIds.delete(det.dataset.adsetId);
    }
  }, true);

  document.getElementById("campaignsTree").addEventListener("click", async (e) => {
    const focusBtn = e.target.closest(".js-focus-project");
    if (focusBtn) {
      selectGlobalProject(focusBtn.dataset.project || "ALL");
      return;
    }
    const toggleBtn = e.target.closest(".js-toggle");
    if (toggleBtn) {
      const { id, type, name, status } = toggleBtn.dataset;
      toggleBtn.disabled = true;
      try {
        await apiPost("/api/meta/object-control", {
          object_id: id,
          object_type: type,
          object_name: name,
          status,
        });
        showToast(`Đã chuyển '${name}' sang ${status}.`, "ok");
        state.auditLoaded = false;
        await loadCockpit();
      } catch (err) {
        showToast(err.message, "err");
        toggleBtn.disabled = false;
      }
      return;
    }
    const budgetBtn = e.target.closest(".js-edit-budget");
    if (budgetBtn) {
      state.pendingBudgetTarget = {
        id: budgetBtn.dataset.id,
        name: budgetBtn.dataset.name,
        mode: budgetBtn.dataset.mode,
        currency: budgetBtn.dataset.cur,
      };
      document.getElementById("budgetModalTitle").textContent = `Ngân sách: ${budgetBtn.dataset.name}`;
      document.getElementById("budgetModalSub").textContent = `Đơn vị: ${budgetBtn.dataset.cur} (${budgetBtn.dataset.mode === "daily" ? "Hàng ngày" : "Trọn đời"})`;
      document.getElementById("budgetAmountInput").value = budgetBtn.dataset.val;
      document.getElementById("budgetDialog").showModal();
    }
  });

  // Asset selectors
  document.getElementById("pageSelect").addEventListener("change", async (e) => {
    try {
      await apiPost("/api/meta/select-assets", { page_id: e.target.value });
      showToast("Đã chuyển Fanpage mặc định.", "ok");
      state.postsLoaded = false;
      await loadCockpit();
    } catch (err) {
      showToast(err.message, "err");
    }
  });
  document.getElementById("accountSelect").addEventListener("change", async (e) => {
    try {
      await apiPost("/api/meta/select-assets", { ad_account_id: e.target.value });
      showToast("Đã chuyển Tài khoản quảng cáo.", "ok");
      state.statsLoaded = false;
      state.statsAccountId = "";
      await loadCockpit();
    } catch (err) {
      showToast(err.message, "err");
    }
  });

  // Modals & Refresh buttons
  document.getElementById("refreshBtn").addEventListener("click", () => {
    state.statsLoaded = false;
    state.postsLoaded = false;
    state.auditLoaded = false;
    loadCockpit();
    if (state.activeTab === "stats") loadStats();
    else if (state.activeTab === "inbox") loadInboxReport();
    else if (state.activeTab === "library") {
      loadWatchdog(false);
      loadLearningDigest(false);
      loadAuditLog();
      loadPlaybook();
    }
  });
  async function submitNewToken(rawToken, onSuccessClearEl, labelText = "") {
    const token = String(rawToken || "").trim();
    if (!token) {
      showToast("Hãy dán Access Token (EAA…) trước khi lưu.", "err");
      return;
    }
    try {
      await apiPost("/api/meta/bm-profiles/save", { access_token: token, label: labelText });
      if (onSuccessClearEl) onSuccessClearEl.value = "";
      const labelEl = document.getElementById("quickProfileLabel");
      if (labelEl) labelEl.value = "";
      const dlg = document.getElementById("tokenDialog");
      if (dlg.open) dlg.close();
      state.statsLoaded = false;
      state.postsLoaded = false;
      state.campIdsInitialized = false;
      showToast("Đã xác thực & lưu Hồ sơ BM / Token mới.", "ok");
      await loadCockpit();
    } catch (err) {
      showToast(err.message, "err");
    }
  }

  document.getElementById("bmProfileSelect").addEventListener("change", async (e) => {
    const pid = e.target.value;
    if (!pid) return;
    try {
      await apiPost("/api/meta/bm-profiles/activate", { profile_id: pid });
      state.statsLoaded = false;
      state.postsLoaded = false;
      state.campIdsInitialized = false;
      showToast("Đã chuyển sang hồ sơ BM đã chọn.", "ok");
      await loadCockpit();
    } catch (err) {
      showToast(err.message, "err");
    }
  });

  document.getElementById("quickTokenForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const input = document.getElementById("quickTokenInput");
    const label = document.getElementById("quickProfileLabel").value.trim();
    await submitNewToken(input.value, input, label);
  });

  document.getElementById("toggleAdminLockBtn")?.addEventListener("click", async () => {
    if (state.accessTier === "admin") {
      try {
        const res = await apiPost("/api/auth/admin-lock", {});
        state.csrfToken = String(res?.csrf_token || state.csrfToken);
        applyRoleTierUi(res);
        showToast("Đã chuyển về chế độ Nhân viên (ẩn Token & cấu hình lõi).", "ok");
      } catch (err) {
        showToast(err.message, "err");
      }
      return;
    }
    if (state.isLoopback) {
      try {
        const res = await apiPost("/api/auth/admin-unlock", { pin: "" });
        state.csrfToken = String(res?.csrf_token || state.csrfToken);
        applyRoleTierUi(res);
        showToast("Đã mở khóa chế độ Admin / Dev trên máy chủ.", "ok");
      } catch (err) {
        showToast(err.message, "err");
      }
      return;
    }
    const pinInp = document.getElementById("adminPinInput");
    if (pinInp) pinInp.value = "";
    document.getElementById("adminUnlockDialog")?.showModal();
  });

  document.getElementById("cancelAdminUnlockBtn")?.addEventListener("click", () => {
    document.getElementById("adminUnlockDialog")?.close();
  });

  document.getElementById("adminUnlockForm")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const pin = String(document.getElementById("adminPinInput")?.value || "").trim();
    if (!pin) return;
    try {
      const res = await apiPost("/api/auth/admin-unlock", { pin });
      state.csrfToken = String(res?.csrf_token || state.csrfToken);
      applyRoleTierUi(res);
      const pinInp = document.getElementById("adminPinInput");
      if (pinInp) pinInp.value = "";
      document.getElementById("adminUnlockDialog")?.close();
      showToast("Đã mở khóa chế độ Admin / Dev.", "ok");
      loadDbWidgetSummary(false);
    } catch (err) {
      showToast(err.message, "err");
    }
  });

  document.getElementById("openTokenBtn").addEventListener("click", () => {
    document.getElementById("tokenInput").value = "";
    document.getElementById("tokenDialog").showModal();
  });
  document.getElementById("cancelTokenBtn").addEventListener("click", () => document.getElementById("tokenDialog").close());
  document.getElementById("tokenForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const input = document.getElementById("tokenInput");
    await submitNewToken(input.value, input);
  });

  document.getElementById("cancelBudgetBtn").addEventListener("click", () => document.getElementById("budgetDialog").close());
  document.getElementById("budgetForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const target = state.pendingBudgetTarget;
    if (!target) return;
    const val = document.getElementById("budgetAmountInput").value;
    const body = {
      object_id: target.id,
      object_type: "adset",
      object_name: target.name,
      currency: target.currency,
    };
    if (target.mode === "daily") body.daily_budget_major = val;
    else body.lifetime_budget_major = val;
    try {
      await apiPost("/api/meta/object-control", body);
      document.getElementById("budgetDialog").close();
      showToast(`Đã cập nhật ngân sách cho '${target.name}'.`, "ok");
      state.auditLoaded = false;
      await loadCockpit();
    } catch (err) {
      showToast(err.message, "err");
    }
  });

  document.getElementById("copyTokenBtn").addEventListener("click", async () => {
    try {
      const res = await apiPost("/api/meta/reveal-token", {});
      if (!res.access_token) throw new Error("Không có Token.");
      await navigator.clipboard.writeText(res.access_token);
      showToast("Đã copy Access Token vào Clipboard.", "ok");
    } catch (err) {
      showToast("Không copy được Token: " + err.message, "err");
    }
  });

  function aiConnectUrl(formatMode) {
    const preset = document.getElementById("statsRangeSelect")?.value || "last_7d";
    const status = document.getElementById("statsStatusSelect")?.value || "ALL";
    const accPick = state.statsAccountId || document.getElementById("statsAccountSelect")?.value || "";
    const accParam = accPick ? `&ad_account_id=${encodeURIComponent(accPick)}` : "";
    const projParam = state.statsProjectId && state.statsProjectId !== "ALL"
      ? `&project_id=${encodeURIComponent(state.statsProjectId)}`
      : "";
    const tierParam = state.accessTier === "admin" ? "admin" : "staff";
    return `/api/meta/ai-connect-pack?date_preset=${encodeURIComponent(preset)}&campaign_status=${encodeURIComponent(status)}${accParam}${projParam}&tier=${encodeURIComponent(tierParam)}&format=${encodeURIComponent(formatMode)}`;
  }

  function triggerDownloadAiConnect() {
    const url = aiConnectUrl("download");
    const a = document.createElement("a");
    a.href = url;
    a.download = "";
    document.body.appendChild(a);
    a.click();
    a.remove();
    showToast("Đang tải gói Connect AI (.md) — ném thẳng file này vào Gemini Web / ChatGPT / Antigravity để phân tích ngay!", "ok");
  }

  document.getElementById("topbarConnectAiBtn")?.addEventListener("click", triggerDownloadAiConnect);
  const handleCopyAiPrompt = async () => {
    try {
      const data = await apiGet(aiConnectUrl("json"));
      await navigator.clipboard.writeText(data.markdown || "");
      showToast(`Đã copy gói Connect AI (${data.filename}) — dán thẳng vào Gemini Web hoặc Agent bất kỳ!`, "ok");
    } catch (err) {
      showToast("Không copy được gói Connect AI: " + err.message, "err");
    }
  };
  document.getElementById("topbarCopyAiBtn")?.addEventListener("click", handleCopyAiPrompt);
  document.getElementById("copyAiConnectBtn")?.addEventListener("click", handleCopyAiPrompt);

  document.getElementById("loadStatsBtn")?.addEventListener("click", loadStats);
  document.getElementById("statsProjectTabs").addEventListener("click", (e) => {
    const btn = e.target.closest(".proj-tab");
    if (!btn) return;
    selectGlobalProject(btn.dataset.project || "ALL");
  });

  function populateProjectModal(selectedId) {
    const projects = getAllProjectsList();
    const sel = document.getElementById("projectEditSelect");
    const pages = state.cockpit?.pages || [];
    const pixels = state.analyticsData?.available_pixels || state.cockpit?.available_pixels || [];
    if (!sel) return;
    const opts = [`<option value="">+ Tạo Dự án mới</option>`].concat(
      projects.map((p) => `<option value="${esc(p.project_id)}" ${p.project_id === selectedId ? "selected" : ""}>${esc(p.name)} (${esc(p.model)})</option>`)
    );
    sel.innerHTML = opts.join("");
    const active = projects.find((p) => p.project_id === sel.value) || null;
    document.getElementById("projNameInput").value = active ? active.name : "";
    document.getElementById("projModelSelect").value = active ? active.model : "SPA_MESSAGING";
    document.getElementById("projBudgetInput").value = active ? active.monthly_budget_vnd || 0 : 0;
    document.getElementById("projKeywordsInput").value = active ? (active.keywords || []).join(", ") : "";
    document.getElementById("deleteProjectBtn").style.display = active ? "inline-flex" : "none";

    const checkedPages = new Set(active ? active.page_ids || [] : []);
    document.getElementById("projPagesChecklist").innerHTML = pages.length
      ? pages
          .map(
            (pg) =>
              `<label class="proj-check-item"><input type="checkbox" class="js-proj-page-chk" value="${esc(pg.id)}" ${checkedPages.has(pg.id) ? "checked" : ""}><span>${esc(pg.name)} (${esc(pg.id)})</span></label>`
          )
          .join("")
      : `<div class="muted">Chưa có Fanpage nào trong Cockpit.</div>`;

    const checkedPixels = new Set(active ? active.pixel_ids || [] : []);
    const knownPxIds = new Set(pixels.map((x) => x.id));
    document.getElementById("projPixelsChecklist").innerHTML = pixels.length
      ? pixels
          .map(
            (px) =>
              `<label class="proj-check-item"><input type="checkbox" class="js-proj-pixel-chk" value="${esc(px.id)}" ${checkedPixels.has(px.id) ? "checked" : ""}><span>${esc(px.name)} (${esc(px.id)})</span></label>`
          )
          .join("")
      : `<div class="muted">Không thấy Pixel trên TKQC hiện tại (nhập ID bổ sung ở ô dưới).</div>`;
    const extraPx = Array.from(checkedPixels).filter((x) => !knownPxIds.has(x));
    document.getElementById("projExtraPixelsInput").value = extraPx.join(", ");
  }

  document.getElementById("manageProjectsBtn").addEventListener("click", () => {
    const preselect = state.statsProjectId && state.statsProjectId !== "ALL"
      ? state.statsProjectId
      : (state.analyticsData?.projects?.[0]?.project_id || "");
    populateProjectModal(preselect);
    document.getElementById("projectDialog").showModal();
  });
  document.getElementById("projectEditSelect").addEventListener("change", (e) => {
    populateProjectModal(e.target.value);
  });
  document.getElementById("cancelProjectBtn").addEventListener("click", () => document.getElementById("projectDialog").close());
  document.getElementById("projectForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const editId = document.getElementById("projectEditSelect").value;
    const pageIds = Array.from(document.querySelectorAll(".js-proj-page-chk:checked")).map((c) => c.value);
    const pxChecked = Array.from(document.querySelectorAll(".js-proj-pixel-chk:checked")).map((c) => c.value);
    const pxExtra = String(document.getElementById("projExtraPixelsInput").value || "")
      .split(/[\s,;]+/)
      .map((s) => s.trim())
      .filter(Boolean);
    const payload = {
      project_id: editId,
      name: document.getElementById("projNameInput").value.trim(),
      model: document.getElementById("projModelSelect").value,
      monthly_budget_vnd: Number(document.getElementById("projBudgetInput").value || 0),
      page_ids: pageIds,
      pixel_ids: Array.from(new Set(pxChecked.concat(pxExtra))),
      keywords: document.getElementById("projKeywordsInput").value,
    };
    try {
      const res = await apiPost("/api/meta/projects", payload);
      document.getElementById("projectDialog").close();
      showToast(`Đã lưu cấu hình dự án '${res.project.name}'.`, "ok");
      state.activeProjectId = res.project.project_id;
      state.statsProjectId = res.project.project_id;
      await loadCockpit();
      if (state.statsLoaded || state.activeTab === "stats") await loadStats();
      if (state.inboxLoaded || state.activeTab === "inbox") await loadInboxReport();
    } catch (err) {
      showToast(err.message, "err");
    }
  });
  document.getElementById("deleteProjectBtn").addEventListener("click", async () => {
    const editId = document.getElementById("projectEditSelect").value;
    if (!editId) return;
    try {
      await apiPost("/api/meta/projects/delete", { project_id: editId });
      document.getElementById("projectDialog").close();
      showToast("Đã xóa cấu hình dự án.", "ok");
      if (state.activeProjectId === editId) selectGlobalProject("ALL");
      await loadCockpit();
      if (state.statsLoaded || state.activeTab === "stats") await loadStats();
      if (state.inboxLoaded || state.activeTab === "inbox") await loadInboxReport();
    } catch (err) {
      showToast(err.message, "err");
    }
  });
  document.getElementById("statsAccountSelect").addEventListener("change", (e) => {
    state.statsAccountId = e.target.value;
    if (state.statsAccountId === "ALL") {
      state.chartGroupMode = "tkqc";
    } else if (state.chartGroupMode === "tkqc") {
      state.chartGroupMode = "funnel";
    }
    if (state.cockpit) renderCampaigns(state.cockpit);
    loadStats();
  });
  document.getElementById("projectFoldersGrid")?.addEventListener("click", (e) => {
    const card = e.target.closest("[data-open-folder]");
    if (!card) return;
    openProjectFolder(card.dataset.openFolder || "ALL");
  });
  document.getElementById("backToFoldersBtn")?.addEventListener("click", closeProjectFolders);
  document.getElementById("openAllProjectsWorkspaceBtn")?.addEventListener("click", () => openProjectFolder("ALL"));
  document.getElementById("refreshFoldersBtn")?.addEventListener("click", async () => {
    await loadCockpit();
    showToast("Đã cập nhật số liệu Dự án.", "ok");
  });
  document.getElementById("createFolderProjBtn")?.addEventListener("click", () => {
    populateProjectModal("");
    document.getElementById("projectDialog").showModal();
  });
  document.getElementById("openProjectModalFromAssetsBtn")?.addEventListener("click", () => {
    populateProjectModal("");
    document.getElementById("projectDialog").showModal();
  });
  document.getElementById("resourceProjectsList").addEventListener("click", (e) => {
    const editBtn = e.target.closest(".js-edit-proj-res");
    if (editBtn) {
      populateProjectModal(editBtn.dataset.project || "");
      document.getElementById("projectDialog").showModal();
      return;
    }
    const openBtn = e.target.closest(".js-open-folder-from-assets");
    if (openBtn) {
      activateTab("stats");
      openProjectFolder(openBtn.dataset.project || "ALL");
    }
  });
  document.getElementById("statsRangeSelect").addEventListener("change", loadStats);
  document.getElementById("statsStatusSelect").addEventListener("change", loadStats);
  document.getElementById("statsSearchInput").addEventListener("input", (e) => {
    state.statsSearch = e.target.value || "";
    renderStatsView();
  });
  function setWorkflowViewState(nextWf, nextPurpose = "ALL") {
    state.workflowMode = nextWf || "OVERVIEW";
    state.purposeMode = nextPurpose || "ALL";
    if (state.analyticsData) {
      renderStatsView();
    } else {
      renderWorkflowCards(null);
      renderPurposeTabs({ ads: [] });
      renderWorkflowInsightPanel(null, []);
    }
    if (state.cockpit) renderCampaigns(state.cockpit);
  }

  document.getElementById("workflowCardsGrid").addEventListener("click", (e) => {
    const card = e.target.closest("[data-workflow]");
    if (!card) return;
    setWorkflowViewState(card.dataset.workflow || "OVERVIEW", "ALL");
  });
  document.getElementById("workflowQuickPills").addEventListener("click", (e) => {
    const pill = e.target.closest("[data-workflow]");
    if (!pill) return;
    const wf = pill.dataset.workflow || "OVERVIEW";
    setWorkflowViewState(state.workflowMode === wf ? "OVERVIEW" : wf, "ALL");
  });
  document.getElementById("backToWorkflowsBtn").addEventListener("click", () => {
    setWorkflowViewState("OVERVIEW", "ALL");
  });
  document.querySelectorAll("#statsPurposeTabs .purpose-tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      setWorkflowViewState(state.workflowMode || "FUNNEL_3T", btn.dataset.purpose || "ALL");
    });
  });
  document.querySelectorAll("[data-chart-group]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.chartGroupMode = btn.dataset.chartGroup;
      if (state.analyticsData) renderGroupComparisonChart(state.analyticsData);
    });
  });
  document.querySelectorAll("[data-stats-view]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-stats-view]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.statsViewMode = btn.dataset.statsView;
      if (state.analyticsData) renderStatsTree(state.analyticsData, getFilteredStatsRows(state.analyticsData));
    });
  });
  document.getElementById("toggleStatsExpandBtn").addEventListener("click", (e) => {
    state.statsExpandAll = !state.statsExpandAll;
    e.currentTarget.textContent = state.statsExpandAll ? "Thu gọn" : "Mở hết";
    if (state.analyticsData) renderStatsTree(state.analyticsData, getFilteredStatsRows(state.analyticsData));
  });
  document.getElementById("aiBriefBox").addEventListener("click", (e) => {
    const jump = e.target.closest(".js-alert-jump");
    if (!jump) return;
    const term = jump.dataset.search || "";
    const wf = jump.dataset.workflow || "";
    if (wf) {
      state.workflowMode = wf;
      state.purposeMode = "ALL";
    }
    const input = document.getElementById("statsSearchInput");
    input.value = term;
    state.statsSearch = term;
    state.statsExpandAll = true;
    document.getElementById("toggleStatsExpandBtn").textContent = "Thu gọn";
    renderStatsView();
    if (state.cockpit) renderCampaigns(state.cockpit);
  });
  document.getElementById("tab-stats").addEventListener("click", async (e) => {
    const sum = e.target.closest("summary");
    if (sum && e.target.closest("button")) {
      e.preventDefault();
    }
    const btn = e.target.closest(".js-stats-obj-ctrl");
    if (!btn) return;
    btn.disabled = true;
    const nextStatus = btn.dataset.status;
    try {
      await apiPost("/api/meta/object-control", {
        object_id: btn.dataset.id,
        object_type: btn.dataset.type,
        object_name: btn.dataset.name,
        status: nextStatus,
      });
      showToast(`Đã ${nextStatus === "PAUSED" ? "tạm dừng" : "bật lại"} '${btn.dataset.name}'.`, "ok");
      state.auditLoaded = false;
      await loadStats();
    } catch (err) {
      showToast(err.message, "err");
      btn.disabled = false;
    }
  });
  document.getElementById("loadPostsBtn").addEventListener("click", loadPagePosts);
  document.getElementById("postsCtaFilter").addEventListener("change", () => {
    if (state.postsLoaded) renderPagePosts();
    else loadPagePosts();
  });
  document.getElementById("pageLibrarySection").addEventListener("toggle", (e) => {
    if (e.currentTarget.open && !state.postsLoaded) loadPagePosts();
  });
  document.getElementById("runWatchdogBtn").addEventListener("click", () => loadWatchdog(true));
  document.getElementById("saveWatchdogPolicyBtn").addEventListener("click", async () => {
    try {
      const body = {
        auto_pause_on_spike: document.getElementById("wdAutoPauseToggle").checked,
        auto_resume_on_cooldown: document.getElementById("wdAutoResumeToggle").checked,
        auto_silent_followup: document.getElementById("wdAutoSilentToggle")?.checked ?? true,
        spike_ratio: Number(document.getElementById("wdSpikeRatio").value || 2.0),
        burn_no_result_usd: Number(document.getElementById("wdBurnUsd").value || 4.0),
        silent_min_hours: Number(document.getElementById("wdSilentMinHours")?.value || 2.0),
      };
      await apiPost("/api/meta/watchdog/policy", body);
      showToast("Đã lưu luật giám sát & chống cắn thốc 24/24.", "ok");
      await loadWatchdog(false);
    } catch (err) {
      showToast(err.message, "err");
    }
  });
  document.getElementById("watchdogAlertsList").addEventListener("click", async (e) => {
    const slaBtn = e.target.closest(".js-open-inbox-sla");
    if (slaBtn) {
      state.inboxQualityFilter = "SLA_10M";
      const sel = document.getElementById("inboxQualityFilter");
      if (sel) sel.value = "SLA_10M";
      activateTab("inbox");
      activateInboxSubTab("manage");
      if (state.inboxReport) renderInboxConversations(state.inboxReport);
      return;
    }
    const btn = e.target.closest(".js-wd-pause");
    if (!btn) return;
    btn.disabled = true;
    try {
      await apiPost("/api/meta/object-control", {
        object_id: btn.dataset.id,
        object_type: btn.dataset.type,
        object_name: btn.dataset.name,
        status: "PAUSED",
      });
      showToast(`Đã Pause '${btn.dataset.name}' để hạ nhiệt.`, "ok");
      await loadWatchdog(true);
    } catch (err) {
      showToast(err.message, "err");
      btn.disabled = false;
    }
  });
  document.getElementById("watchdogCooldownList").addEventListener("click", async (e) => {
    const btn = e.target.closest(".js-wd-resume");
    if (!btn) return;
    btn.disabled = true;
    try {
      await apiPost("/api/meta/watchdog/resume", { object_id: btn.dataset.id });
      showToast("Đã bật hồi nhịp lại thành công.", "ok");
      await loadWatchdog(true);
    } catch (err) {
      showToast(err.message, "err");
      btn.disabled = false;
    }
  });
  document.getElementById("testDomWorkerBtn")?.addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    btn.disabled = true;
    try {
      const res = await apiPost("/api/meta/dom-worker/test", {});
      renderDomWorkerStatus(res.status || res);
      showToast(res.logged_in ? "Phiên trình duyệt DOM đã đăng nhập sẵn sàng 24/24!" : "Trình duyệt DOM chưa đăng nhập — bấm 'Mở trình duyệt đăng nhập'.", res.logged_in ? "ok" : "err");
    } catch (err) {
      showToast(err.message, "err");
    } finally {
      btn.disabled = false;
    }
  });
  document.getElementById("openDomLoginBtn")?.addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    btn.disabled = true;
    try {
      const res = await apiPost("/api/meta/dom-worker/login", {});
      renderDomWorkerStatus(res.status || res);
      showToast(res.message || "Đã mở trình duyệt DOM để đăng nhập Facebook 1 lần.", "ok");
    } catch (err) {
      showToast(err.message, "err");
    } finally {
      btn.disabled = false;
    }
  });
  document.getElementById("generateDailyBriefBtn").addEventListener("click", () => loadDailyBrief(true));
  document.getElementById("runLearningDigestBtn").addEventListener("click", () => loadLearningDigest(true));
  document.getElementById("copyContentBriefBtn").addEventListener("click", async () => {
    const md = state.learningDigest?.latest_digest?.markdown || "";
    if (!md) {
      showToast("Chưa có dữ liệu — bấm Quét Tin nhắn & Đúc kết ngay trước nhé.", "err");
      return;
    }
    try {
      await navigator.clipboard.writeText(md);
      showToast("Đã copy Bản tin Tin nhắn & Chỉ đạo Content để gửi nhóm Content.", "ok");
    } catch (err) {
      showToast("Không copy được: " + err.message, "err");
    }
  });
  document.getElementById("runQuickRepairAllBtn").addEventListener("click", async () => {
    try {
      const res = await apiPost("/api/ai/learning-digest/quick-repair", {});
      showToast(`Đã Pause ${res.repaired_count || 0} bài lỗi/đốt tiền.`, "ok");
      await loadLearningDigest(true);
    } catch (err) {
      showToast(err.message, "err");
    }
  });
  document.getElementById("learningDigestBody").addEventListener("click", async (e) => {
    const saveSchedBtn = e.target.closest("#saveDailyLearningSchedBtn");
    if (saveSchedBtn) {
      const timeVal = document.getElementById("dailyLearningTimeInput")?.value || "21:00";
      const enabledVal = !!document.getElementById("dailyLearningEnabledInput")?.checked;
      saveSchedBtn.disabled = true;
      try {
        const res = await apiPost("/api/meta/ads-skill-knowledge/schedule", {
          run_time: timeVal,
          enabled: enabledVal,
        });
        if (!state.adsSkillsOverview) state.adsSkillsOverview = {};
        state.adsSkillsOverview.schedule = res.schedule;
        renderLearningDigest(state.learningDigest || {});
        showToast(
          enabledVal
            ? `Đã lưu lịch tự học 1 lần/ngày lúc ${res.schedule?.run_time || timeVal} (VN).`
            : "Đã tạm tắt lịch tự học hằng ngày.",
          "ok"
        );
      } catch (err) {
        showToast(err.message, "err");
        saveSchedBtn.disabled = false;
      }
      return;
    }
    const btn = e.target.closest(".js-quick-repair-one");
    if (!btn) return;
    const oid = btn.dataset.objId || "";
    btn.disabled = true;
    try {
      const res = await apiPost("/api/ai/learning-digest/quick-repair", { object_ids: [oid] });
      showToast(`Đã Pause ${res.repaired_count || 0} bài (${oid}).`, "ok");
      await loadLearningDigest(true);
    } catch (err) {
      showToast(err.message, "err");
      btn.disabled = false;
    }
  });
  document.getElementById("copyDailyBriefBtn").addEventListener("click", async () => {
    const txt = state.dailyBrief?.markdown || document.getElementById("dailyBriefContent")?.textContent || "";
    if (!txt) return;
    try {
      await navigator.clipboard.writeText(txt);
      showToast("Đã copy Báo cáo Phân tích Sâu hôm nay.", "ok");
    } catch (err) {
      showToast("Không copy được: " + err.message, "err");
    }
  });
  document.getElementById("opsSubTabs")?.addEventListener("click", (e) => {
    const btn = e.target.closest(".ops-subtab");
    if (!btn) return;
    activateOpsSubTab(btn.dataset.opsSub || "today");
  });
  document.querySelectorAll("[data-redflag-sev]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-redflag-sev]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.redflagSevFilter = btn.dataset.redflagSev || "ALL";
      if (state.watchdogDoc) renderWatchdog(state.watchdogDoc);
    });
  });
  document.getElementById("journalDateSelect").addEventListener("change", loadAuditLog);
  document.getElementById("journalKindSelect").addEventListener("change", (e) => {
    state.journalKindFilter = e.target.value || "ALL";
    renderJournalEntries();
  });
  document.getElementById("journalSearchInput").addEventListener("input", (e) => {
    state.journalSearch = e.target.value || "";
    renderJournalEntries();
  });
  document.getElementById("refreshAuditBtn").addEventListener("click", loadAuditLog);
  document.getElementById("playbookConnectAiBtn")?.addEventListener("click", triggerDownloadAiConnect);
  document.getElementById("refreshPlaybookBtn").addEventListener("click", loadPlaybook);
  document.getElementById("compactPlaybookBtn").addEventListener("click", async () => {
    try {
      const res = await apiPost("/api/ai/playbook/compact", {});
      showToast(`Đã thu gọn Playbook: giữ ${res.active_rules} rule, gộp ${res.archived_duplicates} bản trùng.`, "ok");
      await loadPlaybook();
    } catch (err) {
      showToast(err.message, "err");
    }
  });
  document.getElementById("postsList").addEventListener("click", async (e) => {
    const attachBtn = e.target.closest(".js-attach-cta-dom");
    if (attachBtn) {
      const sid = attachBtn.dataset.storyId || "";
      if (!sid) return;
      const origText = attachBtn.textContent;
      attachBtn.disabled = true;
      attachBtn.textContent = "Đang gắn DOM…";
      try {
        const res = await apiPost("/api/meta/dom-worker/attach-cta", { post_id: sid });
        renderDomWorkerStatus(res.status || res);
        showToast(res.already_ready ? "Bài đã có sẵn nút Gửi tin nhắn." : "Đã gắn nút Gửi tin nhắn qua DOM thành công!", "ok");
        await loadPagePosts();
      } catch (err) {
        showToast("Lỗi gắn nút DOM: " + err.message, "err");
        attachBtn.disabled = false;
        attachBtn.textContent = origText;
      }
      return;
    }
    const copyBtn = e.target.closest(".js-copy-post-id");
    if (!copyBtn) return;
    const sid = copyBtn.dataset.storyId || "";
    try {
      await navigator.clipboard.writeText(sid);
      showToast(`Đã copy ID bài: ${sid}`, "ok");
    } catch (err) {
      showToast("Không copy được: " + err.message, "err");
    }
  });
  document.getElementById("playbookFilterSelect").addEventListener("change", (e) => {
    state.playbookFilter = e.target.value || "OPEN_ACTIVE";
    renderPlaybookItems();
  });
  document.getElementById("playbookCreateForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = document.getElementById("savePlaybookBtn");
    if (btn) btn.disabled = true;
    try {
      const proj = state.activeProjectId && state.activeProjectId !== "ALL" ? state.activeProjectId : "";
      await apiPost("/api/ai/playbook", {
        kind: document.getElementById("playbookKindInput").value || "RULE",
        actor: document.getElementById("playbookActorInput").value || "Danny",
        due_at: document.getElementById("playbookDueInput").value || "",
        title: document.getElementById("playbookTitleInput").value || "",
        content: document.getElementById("playbookContentInput").value || "",
        project_id: proj,
      });
      document.getElementById("playbookTitleInput").value = "";
      document.getElementById("playbookContentInput").value = "";
      document.getElementById("playbookDueInput").value = "";
      showToast("Đã lưu vào Kho Bài học & Bàn giao chung.", "ok");
      await loadPlaybook();
    } catch (err) {
      showToast(err.message, "err");
    } finally {
      if (btn) btn.disabled = false;
    }
  });
  document.getElementById("playbookList").addEventListener("click", async (e) => {
    const btn = e.target.closest("[data-pb-action]");
    if (!btn) return;
    const itemId = btn.dataset.pbId || "";
    const nextStatus = btn.dataset.pbAction || "DONE";
    btn.disabled = true;
    try {
      await apiPost(`/api/ai/playbook/${encodeURIComponent(itemId)}/status`, { status: nextStatus });
      showToast(`Đã cập nhật trạng thái -> ${nextStatus}.`, "ok");
      await loadPlaybook();
    } catch (err) {
      showToast(err.message, "err");
      btn.disabled = false;
    }
  });

  // Tab 3: Inbox & Messenger Attribution listeners
  document.getElementById("syncInboxBtn")?.addEventListener("click", syncInboxNow);
  document.getElementById("inboxProjectSelect")?.addEventListener("change", (e) => {
    selectGlobalProject(e.target.value || "ALL");
  });
  document.getElementById("jumpToTab4LearningBtn")?.addEventListener("click", () => {
    activateTab("library");
    activateOpsSubTab("today");
  });
  function handleInboxCampaignFilterChange(val) {
    syncInboxCampaignSelects(val || "ALL");
    if (state.inboxReport) {
      renderInboxDistillation(state.inboxReport);
      renderInboxFunnel(state.inboxReport);
      renderInboxConversations(state.inboxReport);
    }
  }
  document.getElementById("inboxCampaignSelect").addEventListener("change", (e) => handleInboxCampaignFilterChange(e.target.value));
  document.getElementById("inboxConvCampaignFilter").addEventListener("change", (e) => handleInboxCampaignFilterChange(e.target.value));
  document.getElementById("inboxCampaignStrip").addEventListener("click", (e) => {
    const card = e.target.closest("[data-inbox-camp-id]");
    if (!card) return;
    const cid = card.dataset.inboxCampId || "ALL";
    handleInboxCampaignFilterChange(state.inboxCampaignId === cid ? "ALL" : cid);
  });
  document.getElementById("inboxSubDistill").addEventListener("click", (e) => {
    const btn = e.target.closest(".js-jump-screen-conv");
    if (!btn || !state.inboxReport) return;
    state.selectedConvId = btn.dataset.convId || "";
    const qf = btn.dataset.quality || "ALL";
    state.inboxQualityFilter = qf;
    const sel = document.getElementById("inboxQualityFilter");
    if (sel) sel.value = qf;
    activateInboxSubTab("manage");
    renderInboxConversations(state.inboxReport);
  });
  document.getElementById("inboxPageSelect").addEventListener("change", loadInboxReport);
  document.getElementById("inboxRangeSelect").addEventListener("change", loadInboxReport);
  document.getElementById("inboxConvSearch").addEventListener("input", (e) => {
    state.inboxSearch = e.target.value || "";
    if (state.inboxReport) renderInboxConversations(state.inboxReport);
  });
  document.getElementById("inboxAttributionFilter").addEventListener("change", (e) => {
    state.inboxAttrFilter = e.target.value || "ALL";
    if (state.inboxReport) renderInboxConversations(state.inboxReport);
  });
  document.getElementById("inboxQualityFilter").addEventListener("change", (e) => {
    state.inboxQualityFilter = e.target.value || "ALL";
    if (state.inboxReport) renderInboxConversations(state.inboxReport);
  });
  document.getElementById("inboxFlowFilter")?.addEventListener("change", (e) => {
    state.inboxFlowFilter = e.target.value || "ALL";
    if (state.inboxReport) renderInboxConversations(state.inboxReport);
  });
  document.getElementById("inboxFlowStrip")?.addEventListener("click", (e) => {
    const chip = e.target.closest(".js-jump-flow");
    if (!chip || !state.inboxReport) return;
    const fid = chip.dataset.flowId || "ALL";
    state.inboxFlowFilter = state.inboxFlowFilter === fid ? "ALL" : fid;
    const sel = document.getElementById("inboxFlowFilter");
    if (sel) sel.value = state.inboxFlowFilter;
    activateInboxSubTab("manage");
    renderInboxConversations(state.inboxReport);
  });
  document.getElementById("inboxConvList").addEventListener("click", (e) => {
    const row = e.target.closest(".conv-row");
    if (!row || !state.inboxReport) return;
    state.selectedConvId = row.dataset.convId || "";
    renderInboxConversations(state.inboxReport);
  });
  document.getElementById("inboxSubTabs").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-inbox-sub]");
    if (!btn) return;
    activateInboxSubTab(btn.dataset.inboxSub);
  });
  document.getElementById("inboxUrgentSlaList").addEventListener("click", (e) => {
    const btn = e.target.closest(".js-jump-sla-conv");
    if (!btn || !state.inboxReport) return;
    state.selectedConvId = btn.dataset.convId || "";
    state.inboxQualityFilter = "SLA_10M";
    const sel = document.getElementById("inboxQualityFilter");
    if (sel) sel.value = "SLA_10M";
    activateInboxSubTab("manage");
    renderInboxConversations(state.inboxReport);
  });
  document.getElementById("pushAllHotCapiBtn")?.addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    btn.disabled = true;
    try {
      const pid = state.activeProjectId && state.activeProjectId !== "ALL" ? state.activeProjectId : "";
      const res = await apiPost("/api/meta/messenger-capi-batch", { project_id: pid, only_hot: true });
      showToast(`Đã đẩy ${res.sent_count || 0} sự kiện CAPI lên Meta (bỏ qua ${res.skipped_count || 0}, lỗi ${res.failed_count || 0}).`, res.failed_count ? "warn" : "ok");
      await loadInboxReport();
    } catch (err) {
      showToast(err.message, "err");
      btn.disabled = false;
    }
  });
  document.getElementById("inboxCapiQueueList")?.addEventListener("click", async (e) => {
    const btn = e.target.closest(".js-push-single-capi");
    if (!btn) return;
    btn.disabled = true;
    try {
      const res = await apiPost("/api/meta/messenger-capi-batch", {
        conv_ids: [btn.dataset.convId || ""],
        dataset_id: btn.dataset.datasetId || "",
        only_hot: false,
      });
      showToast(`Đã đẩy CAPI cho ${res.sent_count || 0} hội thoại.`, res.failed_count ? "err" : "ok");
      await loadInboxReport();
    } catch (err) {
      showToast(err.message, "err");
      btn.disabled = false;
    }
  });
  document.getElementById("sendAllSilentFollowupBtn")?.addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    btn.disabled = true;
    try {
      const pid = state.activeProjectId && state.activeProjectId !== "ALL" ? state.activeProjectId : "";
      const res = await apiPost("/api/meta/messenger-silent-followup", { project_id: pid, dry_run: false, use_llm: true });
      showToast(`Đã gửi nhắc nhẹ cho ${res.sent_count || 0} khách im lặng (bỏ qua ${res.skipped_count || 0}).`, res.failed_count ? "warn" : "ok");
      await loadInboxReport();
    } catch (err) {
      showToast(err.message, "err");
      btn.disabled = false;
    }
  });
  document.getElementById("inboxSilentLeadsList")?.addEventListener("click", async (e) => {
    const btn = e.target.closest(".js-send-single-silent");
    if (!btn) return;
    btn.disabled = true;
    try {
      const res = await apiPost("/api/meta/messenger-silent-followup", {
        conv_ids: [btn.dataset.convId || ""],
        dry_run: false,
        use_llm: true,
      });
      showToast(`Đã gửi tin nhắc cho ${res.sent_count || 0} khách.`, res.failed_count ? "err" : "ok");
      await loadInboxReport();
    } catch (err) {
      showToast(err.message, "err");
      btn.disabled = false;
    }
  });
  document.getElementById("inboxSalesPlaybookList")?.addEventListener("click", async (e) => {
    const btn = e.target.closest(".js-copy-sales-script");
    if (!btn) return;
    try {
      await navigator.clipboard.writeText(btn.dataset.script || "");
      showToast("Đã copy kịch bản chốt sale vào clipboard.", "ok");
    } catch {
      showToast("Không truy cập được clipboard — hãy chọn text để copy.", "warn");
    }
  });
  document.getElementById("inboxDetailPane").addEventListener("submit", async (e) => {
    const form = e.target.closest("#inboxAssignForm");
    if (!form) return;
    e.preventDefault();
    const convId = form.dataset.convId || "";
    const btn = document.getElementById("saveInboxAssignBtn");
    if (btn) btn.disabled = true;
    try {
      await apiPost("/api/meta/messenger-conversation", {
        conv_id: convId,
        ad_id: document.getElementById("assignAdSelect").value || "",
        manual_outcome: document.getElementById("assignOutcomeSelect").value || "",
        revenue_vnd: Number(document.getElementById("assignRevenueInput").value || 0),
        notes: document.getElementById("assignNotesInput").value || "",
      });
      showToast("Đã lưu xác nhận nguồn Ads & kết quả hội thoại.", "ok");
      await loadInboxReport();
    } catch (err) {
      showToast(err.message, "err");
    } finally {
      if (btn) btn.disabled = false;
    }
  });
  document.getElementById("inboxDetailPane").addEventListener("click", async (e) => {
    const copyFlowBtn = e.target.closest(".js-copy-flow-draft");
    if (copyFlowBtn) {
      const txt = document.getElementById("flowDraftReplyInput")?.value || "";
      try {
        await navigator.clipboard.writeText(txt);
        showToast("Đã copy câu gợi ý trả lời theo luồng.", "ok");
      } catch {
        showToast("Không truy cập được clipboard — hãy chọn text để copy.", "warn");
      }
      return;
    }
    const sendFlowBtn = e.target.closest("#sendFlowDraftBtn");
    if (sendFlowBtn) {
      const convId = sendFlowBtn.dataset.convId || "";
      const txt = (document.getElementById("flowDraftReplyInput")?.value || "").trim();
      if (!txt) {
        showToast("Nội dung trả lời đang trống.", "err");
        return;
      }
      sendFlowBtn.disabled = true;
      try {
        await apiPost("/api/meta/messenger-reply", { conv_id: convId, message_text: txt });
        showToast("Đã gửi tin nhắn trả lời khách qua Page.", "ok");
        await loadInboxReport();
      } catch (err) {
        showToast(err.message, "err");
      } finally {
        sendFlowBtn.disabled = false;
      }
      return;
    }
    const capiBtn = e.target.closest("#sendInboxCapiBtn");
    if (!capiBtn) return;
    const convId = capiBtn.dataset.convId || "";
    capiBtn.disabled = true;
    try {
      const res = await apiPost("/api/meta/messenger-capi", {
        conv_id: convId,
        dataset_id: document.getElementById("capiDatasetSelect")?.value || "",
        event_name: document.getElementById("capiEventSelect")?.value || "Purchase",
        value_vnd: Number(document.getElementById("capiValueInput")?.value || 0),
        test_event_code: document.getElementById("capiTestCodeInput")?.value || "",
      });
      const rec = res.receipt || {};
      showToast(`Đã bắn CAPI ${rec.event_name || "Event"} (${formatVnd(rec.value_vnd || 0)}) lên Dataset ${rec.dataset_id} (received=${rec.events_received ?? 1}).`, "ok");
      await loadInboxReport();
    } catch (err) {
      showToast(err.message, "err");
      capiBtn.disabled = false;
    }
  });

  const sidebarEl = document.getElementById("appSidebar");
  const openSbBtn = document.getElementById("openSidebarBtn");
  const closeSbBtn = document.getElementById("closeSidebarBtn");
  if (openSbBtn && sidebarEl) openSbBtn.addEventListener("click", () => sidebarEl.classList.add("mobile-open"));
  if (closeSbBtn && sidebarEl) closeSbBtn.addEventListener("click", () => sidebarEl.classList.remove("mobile-open"));
  document.querySelectorAll(".tab, .proj-tab").forEach((el) => {
    el.addEventListener("click", () => {
      if (sidebarEl) sidebarEl.classList.remove("mobile-open");
    });
  });

  function formatBytes(bytes) {
    const n = Number(bytes || 0);
    if (!n || n <= 0) return "0 B";
    const units = ["B", "KB", "MB", "GB", "TB"];
    let idx = 0;
    let val = n;
    while (val >= 1024 && idx < units.length - 1) {
      val /= 1024;
      idx += 1;
    }
    return `${val.toFixed(idx === 0 ? 0 : val >= 100 ? 0 : 1)} ${units[idx]}`;
  }

  function formatShortTime(iso) {
    if (!iso) return "—";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return String(iso);
    return d.toLocaleString("vi-VN", { hour12: false });
  }

  function dbStatusBadgeHtml(status, label) {
    const st = String(status || "").toUpperCase();
    if (st === "ONLINE") return `<span class="badge badge-ok">${esc(label || "ONLINE")}</span>`;
    if (st === "EMPTY" || st === "DEGRADED") return `<span class="badge badge-warn">${esc(label || st)}</span>`;
    return `<span class="badge badge-err">${esc(label || "MISSING")}</span>`;
  }

  function renderDbSidebarPill(snap) {
    const dot = document.getElementById("dbStatusDot");
    const lbl = document.getElementById("dbStatusLabel");
    if (!dot || !lbl || !snap) return;
    const sum = snap.summary || {};
    const primaryOk = sum.primary_status === "ONLINE";
    const hasIssue = Number(sum.issue_databases || 0) > 0;
    dot.className = `dot ${primaryOk && !hasIssue ? "ok" : primaryOk ? "" : "err"}`;
    const dbCount = Number(sum.total_databases || 1);
    lbl.textContent = `DB Live · ${dbCount} kho · ${formatBytes(sum.total_size_bytes || 0)}`;
  }

  function renderDbWidgetModal(snap) {
    if (!snap) return;
    const hostEl = document.getElementById("dbWidgetHostMeta");
    const stripEl = document.getElementById("dbWidgetSummaryStrip");
    const listEl = document.getElementById("dbWidgetList");
    const candWrap = document.getElementById("dbWidgetCandidatesWrap");
    if (!stripEl || !listEl) return;

    const host = snap.host || {};
    const disk = snap.disk || {};
    const sum = snap.summary || {};
    if (hostEl) {
      hostEl.textContent = `Máy chủ ${host.hostname || "local"} · Ổ ${disk.mount || ""} còn trống ${formatBytes(disk.free_bytes || 0)} / ${formatBytes(disk.total_bytes || 0)}`;
    }

    stripEl.innerHTML = `
      <div class="dbw-kpi"><span>Database đang gom</span><strong>${Number(sum.total_databases || 0)}</strong></div>
      <div class="dbw-kpi"><span>Trạng thái sẵn sàng</span><strong>${Number(sum.online_databases || 0)} / ${Number(sum.total_databases || 0)}</strong></div>
      <div class="dbw-kpi"><span>Tổng dung lượng DB</span><strong>${esc(formatBytes(sum.total_size_bytes || 0))}</strong></div>
      <div class="dbw-kpi"><span>Ổ đĩa còn trống</span><strong>${esc(formatBytes(disk.free_bytes || 0))}</strong></div>
    `;

    listEl.innerHTML = (snap.databases || [])
      .map((db) => {
        const tables = db.tables || [];
        const tablesHtml = tables.length
          ? `<div class="dbw-tables-grid">${tables
              .map((t) => {
                const cntTxt = t.record_count !== null && t.record_count !== undefined ? `${t.record_count} mục` : "";
                const szTxt = t.size_bytes ? formatBytes(t.size_bytes) : "";
                const statTxt = [cntTxt, szTxt].filter(Boolean).join(" · ") || (t.exists ? "OK" : "Trống");
                return `<div class="dbw-table-item ${t.exists ? "" : "is-missing"}">
                  <div class="dbw-table-name" title="${esc(t.name)}">
                    <strong>${esc(t.label || t.name)}</strong>
                    <small>${esc(t.name)}</small>
                  </div>
                  <span class="dbw-table-stat">${esc(statTxt)}</span>
                </div>`;
              })
              .join("")}</div>`
          : "";

        const shardInfo = db.shard_count ? `<span>Inbox Shards: ${Number(db.shard_count)}</span>` : "";
        const cacheInfo = db.cache_bytes ? `<span>Browser Profile Cache: ${esc(formatBytes(db.cache_bytes))}</span>` : "";
        const removeBtn = !db.builtin
          ? `<button class="btn btn-ghost btn-xs js-remove-server-db" type="button" data-db-id="${esc(db.id)}">Gỡ khỏi Widget</button>`
          : "";

        return `<article class="dbw-card ${db.builtin ? "is-primary" : ""}">
          <div class="dbw-card-top">
            <div class="dbw-card-title">
              <strong>${esc(db.name)}</strong>
              <span class="dbw-engine-tag">${esc(db.engine_label || db.kind)}</span>
              ${dbStatusBadgeHtml(db.status, db.status_label)}
            </div>
            <div style="display:flex;gap:6px;align-items:center;">
              ${db.backup_supported ? `<a class="btn btn-secondary btn-xs" href="/api/system/databases/backup">Sao lưu (.zip)</a>` : ""}
              ${removeBtn}
            </div>
          </div>
          ${db.path ? `<div class="dbw-path">${esc(db.path)}</div>` : ""}
          ${db.notes ? `<div class="dbw-notes">${esc(db.notes)}</div>` : ""}
          <div class="dbw-meta-row">
            <span>Dự án: ${esc(db.project || "—")}</span>
            <span>Dung lượng: ${esc(formatBytes(db.size_bytes || 0))}</span>
            <span>Bảng / Tệp: ${Number(db.table_count || 0)}</span>
            ${shardInfo}
            ${cacheInfo}
            <span>Cập nhật: ${esc(formatShortTime(db.updated_at))}</span>
          </div>
          ${tablesHtml}
        </article>`;
      })
      .join("");

    const cands = snap.candidates || [];
    if (candWrap) {
      if (!cands.length) {
        candWrap.classList.add("hidden");
        candWrap.innerHTML = "";
      } else {
        candWrap.classList.remove("hidden");
        candWrap.innerHTML = `
          <div class="dbw-cand-head">Phát hiện ${cands.length} Database khác trên máy chủ chưa gom vào Widget:</div>
          <div class="dbw-cand-list">
            ${cands
              .map(
                (c, idx) => `<div class="dbw-cand-row">
                  <div class="dbw-cand-info">
                    <strong>${esc(c.name)}</strong> <span class="dbw-engine-tag">${esc(c.engine_label || c.kind)}</span>
                    <small title="${esc(c.path)}">${esc(c.path)}</small>
                  </div>
                  <button class="btn btn-secondary btn-xs js-quick-add-db" type="button" data-cand-idx="${idx}">+ Gom vào Widget</button>
                </div>`
              )
              .join("")}
          </div>
        `;
      }
    }
  }

  async function loadDbWidgetSummary(openModal = false) {
    try {
      const snap = await apiGet("/api/system/databases");
      state.dbSnapshot = snap;
      renderDbSidebarPill(snap);
      const dlg = document.getElementById("dbWidgetDialog");
      if (openModal || dlg?.open) {
        renderDbWidgetModal(snap);
        if (openModal && dlg && !dlg.open) dlg.showModal();
      }
    } catch (err) {
      const dot = document.getElementById("dbStatusDot");
      const lbl = document.getElementById("dbStatusLabel");
      if (dot) dot.className = "dot err";
      if (lbl) lbl.textContent = "Database · Chưa kết nối";
      if (openModal) showToast(err.message, "err");
    }
  }

  document.getElementById("openDbWidgetBtn")?.addEventListener("click", () => loadDbWidgetSummary(true));
  document.getElementById("closeDbWidgetBtn")?.addEventListener("click", () => document.getElementById("dbWidgetDialog")?.close());
  document.getElementById("refreshDbWidgetBtn")?.addEventListener("click", () => loadDbWidgetSummary(false));
  document.getElementById("popoutDbWidgetBtn")?.addEventListener("click", () => {
    window.open("/db-widget", "KhaiHoanDbWidget", "width=560,height=740,noopener");
  });

  document.getElementById("dbWidgetAddForm")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = document.getElementById("dbAddSubmitBtn");
    if (btn) btn.disabled = true;
    try {
      const snap = await apiPost("/api/system/databases", {
        name: document.getElementById("dbAddName")?.value || "",
        project: document.getElementById("dbAddProject")?.value || "",
        kind: document.getElementById("dbAddKind")?.value || "sqlite",
        engine_label: document.getElementById("dbAddEngine")?.value || "",
        path: document.getElementById("dbAddPath")?.value || "",
        notes: document.getElementById("dbAddNotes")?.value || "",
      });
      state.dbSnapshot = snap;
      renderDbSidebarPill(snap);
      renderDbWidgetModal(snap);
      e.target.reset();
      const det = document.getElementById("dbWidgetAddDetails");
      if (det) det.open = false;
      showToast("Đã gom Database mới vào Widget máy chủ.", "ok");
    } catch (err) {
      showToast(err.message, "err");
    } finally {
      if (btn) btn.disabled = false;
    }
  });

  document.getElementById("dbWidgetDialog")?.addEventListener("click", async (e) => {
    const quickBtn = e.target.closest(".js-quick-add-db");
    if (quickBtn) {
      const idx = Number(quickBtn.dataset.candIdx);
      const cand = (state.dbSnapshot?.candidates || [])[idx];
      if (!cand) return;
      quickBtn.disabled = true;
      try {
        const snap = await apiPost("/api/system/databases", cand);
        state.dbSnapshot = snap;
        renderDbSidebarPill(snap);
        renderDbWidgetModal(snap);
        showToast(`Đã gom '${cand.name}' vào Widget.`, "ok");
      } catch (err) {
        showToast(err.message, "err");
        quickBtn.disabled = false;
      }
      return;
    }
    const rmBtn = e.target.closest(".js-remove-server-db");
    if (rmBtn) {
      const dbId = rmBtn.dataset.dbId || "";
      if (!dbId) return;
      rmBtn.disabled = true;
      try {
        const snap = await apiPost("/api/system/databases/delete", { id: dbId });
        state.dbSnapshot = snap;
        renderDbSidebarPill(snap);
        renderDbWidgetModal(snap);
        showToast("Đã gỡ Database khỏi danh sách theo dõi của Widget.", "ok");
      } catch (err) {
        showToast(err.message, "err");
        rmBtn.disabled = false;
      }
    }
  });

  const initialHash = location.hash.replace(/^#/, "").trim();
  if (initialHash) activateTab(initialHash);
  (async () => {
    try { await ensureSession(true); } catch (_) {}
    loadCockpit();
    if (state.accessTier === "admin") loadDbWidgetSummary(false);
  })();
})();
