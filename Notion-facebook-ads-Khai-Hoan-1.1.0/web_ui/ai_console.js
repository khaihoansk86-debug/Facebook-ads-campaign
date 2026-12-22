(function () {
  "use strict";

  const state = {
    activePageId: "",
    csrfToken: "",
    polling: true,
    pollTimer: null,
  };

  function el(id) {
    return document.getElementById(id);
  }

  function escapeHtml(text) {
    return String(text || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function showToast(message, kind) {
    const box = el("toastBanner");
    if (!box) return;
    box.textContent = message;
    box.className = "toast " + (kind || "ok");
    window.clearTimeout(box._timer);
    box._timer = window.setTimeout(() => box.classList.add("hidden"), 4500);
  }

  async function apiJson(url, options) {
    const resp = await fetch(url, options || {});
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok || data.ok === false) {
      throw new Error(data.error || `HTTP ${resp.status}`);
    }
    return data;
  }

  async function ensureCsrf() {
    if (state.csrfToken) return state.csrfToken;
    const data = await apiJson("/api/auth/me");
    state.csrfToken = data.csrf_token || "";
    return state.csrfToken;
  }

  async function postWithCsrf(url, body) {
    const token = await ensureCsrf();
    return apiJson(url, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": token,
      },
      body: JSON.stringify(body || {}),
    });
  }

  function pillClass(status) {
    const s = String(status || "").toUpperCase();
    if (["OK", "APPROVED", "META_READY", "META_PUBLISHED", "APPLIED", "WINNER", "ACTIVE"].includes(s)) return "pill-ok";
    if (["ERROR", "REJECTED", "LOSER", "NEEDS_ATTENTION", "FATIGUED"].includes(s)) return "pill-err";
    if (["PENDING_APPROVAL", "PROPOSED", "NEW", "PENDING", "PAUSED"].includes(s)) return "pill-warn";
    return "pill-info";
  }

  function formatTime(iso) {
    if (!iso) return "";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso;
    return d.toLocaleString("vi-VN", { hour12: false });
  }

  async function loadStatus() {
    try {
      const meta = await apiJson("/api/meta/status");
      const metaPill = el("metaStatusPill");
      if (meta.configured) {
        metaPill.textContent = "Meta: đã cấu hình";
        metaPill.className = "pill pill-ok";
      } else {
        metaPill.textContent = "Meta: chưa gắn token";
        metaPill.className = "pill pill-warn";
      }
    } catch (_) {
      const metaPill = el("metaStatusPill");
      metaPill.textContent = "Meta: lỗi kết nối";
      metaPill.className = "pill pill-err";
    }

    try {
      const hub = await apiJson("/api/content-hub/status");
      const hubPill = el("hubStatusPill");
      if (hub.connected) {
        hubPill.textContent = `Content Hub: online`;
        hubPill.className = "pill pill-ok";
      } else {
        hubPill.textContent = "Content Hub: offline";
        hubPill.className = "pill pill-warn";
      }
    } catch (_) {
      const hubPill = el("hubStatusPill");
      hubPill.textContent = "Content Hub: offline";
      hubPill.className = "pill pill-warn";
    }
  }

  async function loadPageWorkspaces() {
    try {
      const data = await apiJson("/api/pages/workspaces");
      el("kpiPageCount").textContent = String(data.count || 0);
      const select = el("pageWorkspaceSelect");
      const current = state.activePageId;
      const opts = ['<option value="">Tất cả Page</option>'];
      (data.pages || []).forEach((p) => {
        const pid = escapeHtml(p.page_id);
        const label = escapeHtml(`${p.page_name || p.page_id}${p.ad_account_id ? " · " + p.ad_account_id : ""}`);
        opts.push(`<option value="${pid}">${label}</option>`);
      });
      select.innerHTML = opts.join("");
      if (current) {
        select.value = current;
      }
    } catch (_) {
      // keep silent
    }
  }

  async function loadReviews() {
    const container = el("reviewsList");
    try {
      const data = await apiJson("/api/reviews");
      const reviews = Array.isArray(data.reviews) ? data.reviews : [];
      const pending = reviews.filter((r) => ["NEW", "PENDING", "PENDING_REVIEW", "APPROVED"].includes(String(r.status || "").toUpperCase()));
      el("kpiPendingReviews").textContent = String(pending.length);
      el("kpiTotalReviews").textContent = `Tổng ${reviews.length} phiếu bàn giao`;
      el("reviewsCountPill").textContent = `${reviews.length} phiếu`;

      if (!reviews.length) {
        container.innerHTML = '<div class="empty-box">Chưa có kế hoạch nào do AI gửi lên. Hãy ra lệnh cho AI qua MCP <code>submit_planner_review</code>.</div>';
        return;
      }

      container.innerHTML = reviews.slice(0, 15).map((r) => {
        const st = String(r.status || "NEW").toUpperCase();
        const title = escapeHtml(r.plan_name || r.id || "Kế hoạch chưa đặt tên");
        const sub = escapeHtml(r.submitted_by || "AI / MCP");
        const flowsCount = r.flow_count ?? (Array.isArray(r.flows) ? r.flows.length : 0);
        const linksCount = r.link_count ?? (Array.isArray(r.links) ? r.links.length : 0);
        const canApprove = ["NEW", "PENDING", "PENDING_REVIEW", "NEEDS_CHANGES"].includes(st);
        const canPublish = st === "APPROVED";
        return `
          <article class="item-card" data-review-id="${escapeHtml(r.id)}">
            <div class="item-card-top">
              <span class="item-card-title">${title}</span>
              <span class="pill ${pillClass(st)}">${escapeHtml(st)}</span>
            </div>
            <div class="item-card-meta">
              ID: <code>${escapeHtml(r.id)}</code> · Tạo bởi: <strong>${sub}</strong> · ${flowsCount} nhóm · ${linksCount} bài · ${escapeHtml(formatTime(r.created_at))}
            </div>
            ${r.note ? `<p class="item-card-body">${escapeHtml(r.note)}</p>` : ""}
            <div class="item-actions">
              ${canApprove ? `<button class="btn btn-primary btn-sm" data-action="approve-review" data-id="${escapeHtml(r.id)}">Duyệt kế hoạch</button>` : ""}
              ${canPublish ? `<button class="btn btn-primary btn-sm" data-action="publish-review" data-id="${escapeHtml(r.id)}">Đẩy lên Meta (PAUSED)</button>` : ""}
              <a class="btn btn-secondary btn-sm" href="/#review=${encodeURIComponent(r.id)}">Mở chi tiết</a>
            </div>
          </article>
        `;
      }).join("");
    } catch (err) {
      container.innerHTML = `<div class="empty-box">Không tải được danh sách phiếu: ${escapeHtml(err.message)}</div>`;
    }
  }

  async function loadDecisions() {
    const container = el("decisionsList");
    const statusFilter = el("decisionStatusFilter").value || "ALL";
    const qs = new URLSearchParams({ status: statusFilter, limit: "25" });
    if (state.activePageId) qs.set("page_id", state.activePageId);
    try {
      const data = await apiJson(`/api/ai/decisions?${qs.toString()}`);
      const items = data.decisions || [];
      el("kpiProposedDecisions").textContent = String(data.proposed_count || 0);
      el("kpiTotalDecisions").textContent = `Tổng ${data.total || 0} phân tích AI`;

      if (!items.length) {
        container.innerHTML = '<div class="empty-box">Chưa có khuyến nghị AI nào khớp bộ lọc. AI có thể ghi đề xuất qua MCP <code>log_ai_decision</code>.</div>';
        return;
      }

      container.innerHTML = items.map((d) => {
        const actions = (d.recommended_actions || []).map((a) => `<li>${escapeHtml(a)}</li>`).join("");
        return `
          <article class="item-card">
            <div class="item-card-top">
              <span class="item-card-title">[${escapeHtml(d.decision_type)}] ${escapeHtml(d.title)}</span>
              <span class="pill ${pillClass(d.status)}">${escapeHtml(d.status)}</span>
            </div>
            <div class="item-card-meta">
              Độ tin cậy: <strong>${escapeHtml(d.confidence)}</strong> · Nguồn: ${escapeHtml(d.requested_by)}
              ${d.page_id ? ` · Page: <code>${escapeHtml(d.page_id)}</code>` : ""}
              · ${escapeHtml(formatTime(d.created_at))}
            </div>
            <p class="item-card-body">${escapeHtml(d.summary)}</p>
            ${d.rationale ? `<p class="item-card-meta">Lý do AI: ${escapeHtml(d.rationale)}</p>` : ""}
            ${actions ? `<ul class="action-list">${actions}</ul>` : ""}
            <div class="item-actions">
              <button class="btn btn-primary btn-sm" data-action="decision-status" data-id="${escapeHtml(d.id)}" data-status="APPLIED">Đánh dấu đã áp dụng</button>
              <button class="btn btn-secondary btn-sm" data-action="decision-status" data-id="${escapeHtml(d.id)}" data-status="ACKNOWLEDGED">Đã xem</button>
              <button class="btn btn-ghost btn-sm" data-action="decision-status" data-id="${escapeHtml(d.id)}" data-status="DISMISSED">Bỏ qua</button>
            </div>
          </article>
        `;
      }).join("");
    } catch (err) {
      container.innerHTML = `<div class="empty-box">Lỗi tải khuyến nghị AI: ${escapeHtml(err.message)}</div>`;
    }
  }

  async function loadActivity() {
    const feed = el("activityFeed");
    const qs = new URLSearchParams({ limit: "40" });
    if (state.activePageId) qs.set("page_id", state.activePageId);
    try {
      const data = await apiJson(`/api/ai/activity?${qs.toString()}`);
      const summary = data.summary || {};
      el("kpiAiOps24h").textContent = String(summary.last_24h_total || 0);
      el("kpiAiWrites24h").textContent = `${summary.last_24h_writes || 0} lệnh ghi · ${summary.last_24h_errors || 0} lỗi`;

      const items = data.activities || [];
      if (!items.length) {
        feed.innerHTML = '<div class="empty-box">Chưa có thao tác MCP nào. Khi AI gọi tool, nhật ký sẽ hiện trực tiếp tại đây.</div>';
        return;
      }
      feed.innerHTML = items.map((a) => `
        <div class="activity-row">
          <div class="activity-row-head">
            <code>${escapeHtml(a.tool_name)}</code>
            <span class="pill ${pillClass(a.status)}">${escapeHtml(a.status)}</span>
          </div>
          <div>${escapeHtml(a.summary)}</div>
          ${a.error_message ? `<div style="color:#b91c1c;margin-top:3px;">${escapeHtml(a.error_message)}</div>` : ""}
          <div class="activity-time">
            ${escapeHtml(a.actor)} · ${escapeHtml(a.access)}${a.duration_ms != null ? ` · ${a.duration_ms}ms` : ""} · ${escapeHtml(formatTime(a.timestamp))}
          </div>
        </div>
      `).join("");
    } catch (err) {
      feed.innerHTML = `<div class="empty-box">Lỗi tải nhật ký AI: ${escapeHtml(err.message)}</div>`;
    }
  }

  async function loadContentHubData() {
    const postsBox = el("hubPostsList");
    const fbBox = el("hubFeedbackList");
    const qs = new URLSearchParams({ limit: "20" });
    if (state.activePageId) qs.set("page_id", state.activePageId);

    try {
      const data = await apiJson(`/api/content-hub/posts?${qs.toString()}`);
      const posts = data.posts || [];
      if (!data.connected) {
        postsBox.innerHTML = `<div class="empty-box">${escapeHtml(data.message || "Content Hub chưa online.")}</div>`;
      } else if (!posts.length) {
        postsBox.innerHTML = '<div class="empty-box">Content Hub đang online nhưng chưa có bài khớp bộ lọc.</div>';
      } else {
        postsBox.innerHTML = posts.map((p) => `
          <div class="activity-row">
            <div class="activity-row-head">
              <strong>${escapeHtml(p.title || p.id || "Bài viết")}</strong>
              <span class="pill pill-info">${escapeHtml(p.status || p.platform || "fb")}</span>
            </div>
            <div>${escapeHtml((p.caption || "").slice(0, 140))}</div>
            ${p.post_url ? `<div class="activity-time"><a href="${escapeHtml(p.post_url)}" target="_blank" rel="noreferrer">Mở bài viết ↗</a></div>` : ""}
          </div>
        `).join("");
      }
    } catch (err) {
      postsBox.innerHTML = `<div class="empty-box">Không kéo được bài từ Content Hub: ${escapeHtml(err.message)}</div>`;
    }

    try {
      const fb = await apiJson(`/api/content-hub/feedback?${qs.toString()}`);
      const items = fb.items || [];
      el("kpiFeedbackCount").textContent = `${fb.total || 0} phản hồi về Content Hub`;
      if (!items.length) {
        fbBox.innerHTML = '<div class="empty-box">Chưa có phản hồi WINNER/LOSER nào được AI gửi về Hub.</div>';
      } else {
        fbBox.innerHTML = items.map((x) => `
          <div class="activity-row">
            <div class="activity-row-head">
              <span class="pill ${pillClass(x.verdict)}">${escapeHtml(x.verdict)}</span>
              <span class="activity-time">${escapeHtml(formatTime(x.created_at))}</span>
            </div>
            <div>${escapeHtml(x.summary)}</div>
            <div class="activity-time">${escapeHtml(x.hub_delivery_note || "")}</div>
          </div>
        `).join("");
      }
    } catch (err) {
      fbBox.innerHTML = `<div class="empty-box">Lỗi tải sổ phản hồi: ${escapeHtml(err.message)}</div>`;
    }
  }

  async function loadPageAudits() {
    const container = el("pageAuditsList");
    if (!container) return;
    const qs = new URLSearchParams({ limit: "10" });
    if (state.activePageId) qs.set("page_id", state.activePageId);
    try {
      const data = await apiJson(`/api/page-audits?${qs.toString()}`);
      const audits = data.audits || [];
      el("auditsCountPill").textContent = `${data.total || audits.length} phiên quét`;
      if (!audits.length) {
        container.innerHTML = '<div class="empty-box">Chưa có phiên quét Page nào. Dùng Chrome Extension <code>SCRAPE_PUBLISHED_POSTS</code> hoặc MCP <code>ingest_page_scan</code> để nạp bài.</div>';
        return;
      }
      container.innerHTML = audits.map((a) => {
        const st = String(a.status || "SCANNED").toUpperCase();
        const analysis = a.analysis || null;
        const topHtml = analysis && Array.isArray(analysis.top_posts_to_run) && analysis.top_posts_to_run.length
          ? `<ul class="action-list">${analysis.top_posts_to_run.slice(0, 6).map((p) => {
              const tp = p.tactical_plan || {};
              const tactic = tp.objective
                ? `<div class="item-card-meta">Chiến thuật: <strong>${escapeHtml(tp.objective)}</strong> · ${escapeHtml(tp.audience || "")} · Ngân sách: ${escapeHtml(tp.suggested_daily_budget || "")} · Mobile: ${escapeHtml(tp.mobile_layout_tip || "")}</div>`
                : "";
              return `<li><strong>[${escapeHtml(p.recommended_funnel)}] (${p.ads_score}đ · ${escapeHtml(p.media_type)}${p.image_count ? ` · ${p.image_count} ảnh` : ""})</strong> ${escapeHtml(p.caption_preview || p.post_url || p.post_id)}${p.ocr_preview ? ` — <em>OCR: ${escapeHtml(p.ocr_preview)}</em>` : ""}${tactic}</li>`;
            }).join("")}</ul>`
          : "";
        const gapsHtml = analysis && Array.isArray(analysis.content_gaps) && analysis.content_gaps.length
          ? `<p class="item-card-meta">Thiếu nội dung: ${escapeHtml(analysis.content_gaps.join(" | "))}</p>`
          : "";
        return `
          <article class="item-card">
            <div class="item-card-top">
              <span class="item-card-title">${escapeHtml(a.page_name || a.page_id || "Page")}</span>
              <span class="pill ${pillClass(st === "ANALYZED" ? "OK" : "PENDING")}">${escapeHtml(st)}</span>
            </div>
            <div class="item-card-meta">
              Scan: <code>${escapeHtml(a.id)}</code> · ${a.post_count || 0} bài · Nguồn: ${escapeHtml(a.source || "chrome")} · ${escapeHtml(formatTime(a.created_at))}
              ${analysis ? ` · OCR: <strong>${analysis.ocr_extracted_count || 0}</strong> · Nên chạy ngay: <strong>${analysis.run_now_count || 0}</strong>` : ""}
            </div>
            ${analysis ? `<p class="item-card-body"><strong>Hướng chạy AI đề xuất:</strong> ${escapeHtml(analysis.page_direction)}</p>` : ""}
            ${topHtml}
            ${gapsHtml}
            <div class="item-actions">
              <button class="btn btn-primary btn-sm" data-action="analyze-page-audit" data-id="${escapeHtml(a.id)}">${analysis ? "Chạy lại OCR & Phân tích" : "Chạy OCR & Phân tích ngay"}</button>
            </div>
          </article>
        `;
      }).join("");
    } catch (err) {
      container.innerHTML = `<div class="empty-box">Lỗi tải phiên quét Page: ${escapeHtml(err.message)}</div>`;
    }
  }

  async function refreshAll() {
    await Promise.all([
      loadStatus(),
      loadPageWorkspaces(),
      loadPageAudits(),
      loadReviews(),
      loadDecisions(),
      loadActivity(),
      loadContentHubData(),
    ]);
  }

  function bindEvents() {
    el("refreshAllBtn").addEventListener("click", () => {
      refreshAll();
      showToast("Đã làm mới toàn bộ dữ liệu AI Console.", "ok");
    });

    el("pullHubBtn").addEventListener("click", () => {
      loadContentHubData();
      showToast("Đã đồng bộ lại dữ liệu từ Content Hub.", "ok");
    });

    const scanMetaBtn = el("scanMetaPageBtn");
    if (scanMetaBtn) {
      scanMetaBtn.addEventListener("click", async () => {
        scanMetaBtn.disabled = true;
        scanMetaBtn.textContent = "Đang quét Meta API + OCR…";
        try {
          await postWithCsrf("/api/page-audits/scan-meta", {
            page_id: state.activePageId || "",
            limit: 15,
            auto_analyze: true,
            max_ocr_posts: 8,
            run_vision_ocr: true,
          });
          showToast("Đã quét xong Page qua Meta Graph API + OCR!", "ok");
          await Promise.all([loadPageAudits(), loadDecisions(), loadActivity()]);
        } catch (err) {
          showToast(err.message || "Không thể quét Page qua Meta API.", "err");
        } finally {
          scanMetaBtn.disabled = false;
          scanMetaBtn.textContent = "Quét Page Meta API + OCR";
        }
      });
    }

    el("decisionStatusFilter").addEventListener("change", loadDecisions);

    el("pageWorkspaceSelect").addEventListener("change", async (e) => {
      state.activePageId = e.target.value || "";
      if (state.activePageId) {
        try {
          await apiJson("/api/pages/workspaces/select", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ page_id: state.activePageId }),
          });
        } catch (_) {
          // ignore if env default
        }
      }
      await Promise.all([loadPageAudits(), loadDecisions(), loadActivity(), loadContentHubData()]);
    });

    el("togglePollBtn").addEventListener("click", () => {
      state.polling = !state.polling;
      el("togglePollBtn").textContent = state.polling ? "Tạm dừng" : "Tiếp tục";
    });

    document.addEventListener("click", async (e) => {
      const btn = e.target.closest("button[data-action]");
      if (!btn) return;
      const action = btn.getAttribute("data-action");
      const id = btn.getAttribute("data-id");
      btn.disabled = true;
      try {
        if (action === "approve-review") {
          await postWithCsrf(`/api/reviews/${encodeURIComponent(id)}/approve`, {});
          showToast(`Đã duyệt phiếu ${id}. Bạn có thể bấm Đẩy lên Meta (PAUSED).`, "ok");
          await loadReviews();
        } else if (action === "publish-review") {
          await postWithCsrf(`/api/reviews/${encodeURIComponent(id)}/publish`, {});
          showToast(`Đã đẩy phiếu ${id} lên Meta ở trạng thái PAUSED.`, "ok");
          await loadReviews();
        } else if (action === "decision-status") {
          const nextStatus = btn.getAttribute("data-status");
          await postWithCsrf(`/api/ai/decisions/${encodeURIComponent(id)}/status`, { status: nextStatus });
          showToast(`Đã cập nhật khuyến nghị sang ${nextStatus}.`, "ok");
          await loadDecisions();
        } else if (action === "analyze-page-audit") {
          await postWithCsrf(`/api/page-audits/${encodeURIComponent(id)}/analyze`, {});
          showToast(`Đã hoàn tất OCR & phân tích phiên quét ${id}.`, "ok");
          await Promise.all([loadPageAudits(), loadDecisions(), loadActivity()]);
        }
      } catch (err) {
        showToast(err.message || "Thao tác thất bại.", "err");
      } finally {
        btn.disabled = false;
      }
    });
  }

  function startPolling() {
    state.pollTimer = window.setInterval(() => {
      if (state.polling && !document.hidden) {
        loadActivity();
        loadReviews();
        loadDecisions();
      }
    }, 5000);
  }

  document.addEventListener("DOMContentLoaded", () => {
    bindEvents();
    refreshAll();
    startPolling();
  });
})();
