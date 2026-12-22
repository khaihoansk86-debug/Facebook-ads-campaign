(function () {
  "use strict";

  function esc(v) {
    return String(v || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function fmtTime(iso) {
    if (!iso) return "";
    const d = new Date(iso);
    return Number.isNaN(d.getTime()) ? iso : d.toLocaleString("vi-VN", { hour12: false });
  }

  async function apiGet(url) {
    const r = await fetch(url);
    const j = await r.json().catch(() => ({}));
    if (!r.ok || j.ok === false) throw new Error(j.error || `HTTP ${r.status}`);
    return j;
  }

  async function postWithCsrf(url, body) {
    const me = await apiGet("/api/auth/me");
    const r = await fetch(url, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": me.csrf_token || "",
      },
      body: JSON.stringify(body || {}),
    });
    const j = await r.json().catch(() => ({}));
    if (!r.ok || j.ok === false) throw new Error(j.error || `HTTP ${r.status}`);
    return j;
  }

  function badgeClass(status) {
    const s = String(status || "").toUpperCase();
    if (["ANALYZED", "OK", "APPLIED", "APPROVED", "META_READY", "META_PUBLISHED", "WINNER"].includes(s)) {
      return "handoff-badge ready";
    }
    if (["ERROR", "DISMISSED", "LOSER", "REJECTED", "NEEDS_ATTENTION"].includes(s)) {
      return "handoff-badge changes";
    }
    return "handoff-badge";
  }

  function shortStatus(status) {
    const s = String(status || "").toUpperCase();
    const map = {
      NEW: "Chờ duyệt",
      PENDING: "Chờ duyệt",
      PENDING_REVIEW: "Chờ duyệt",
      APPROVED: "Đã duyệt · Chờ đẩy Meta",
      META_PUBLISHED: "Đã đẩy Meta (PAUSED)",
      META_READY: "Sẵn sàng",
      NEEDS_CHANGES: "Cần chỉnh",
      ANALYZED: "Đã phân tích",
    };
    return map[s] || s;
  }

  function funnelLabel(code) {
    const c = String(code || "").toUpperCase();
    if (c.includes("T3")) return "T3 · Chốt đơn / Tin nhắn nóng";
    if (c.includes("T2")) return "T2 · Tin nhắn tệp ấm";
    if (c.includes("T1") && c.includes("VIDEO")) return "T1 · Video / ThruPlay khách lạnh";
    if (c.includes("T1")) return "T1 · Tương tác khách lạnh";
    return code || "Chạy Ads";
  }

  function flowSummaryLine(flow, idx) {
    const camp = flow.campaign_code || "";
    const adset = flow.adset_code || "";
    const aud = Array.isArray(flow.audience_codes) ? flow.audience_codes.join(", ") : "";
    const links = Array.isArray(flow.link_urls) ? flow.link_urls : [];
    const linkItems = links
      .map((u) => `<li><a href="${esc(u)}" target="_blank" rel="noreferrer">${esc(u)}</a></li>`)
      .join("");
    return `
      <div class="ai-brief-flow">
        <div class="ai-brief-flow-title">Nhóm ${idx + 1}: <strong>${esc(adset || camp)}</strong>${aud ? ` · Đối tượng: <span>${esc(aud)}</span>` : ""}</div>
        ${linkItems ? `<ul class="ai-brief-links">${linkItems}</ul>` : '<div class="ai-ops-meta">Chưa gắn link bài</div>'}
      </div>
    `;
  }

  async function loadAiOpsView() {
    const pageFilter = document.getElementById("aiOpsPageFilter");
    const pageId = pageFilter ? pageFilter.value : "";
    const qs = new URLSearchParams({ limit: "15" });
    if (pageId) qs.set("page_id", pageId);

    let defaultPageName = "Page Khải Hoàn";
    if (pageFilter) {
      try {
        const ws = await apiGet("/api/pages/workspaces");
        const pages = ws.pages || [];
        if (pages.length) {
          defaultPageName = pages[0].page_name || pages[0].page_id || defaultPageName;
        }
        if (pageFilter.options.length <= 1 && pages.length) {
          const opts = ['<option value="">Tất cả Page</option>'];
          pages.forEach((p) => {
            opts.push(`<option value="${esc(p.page_id)}">${esc(p.page_name || p.page_id)}</option>`);
          });
          pageFilter.innerHTML = opts.join("");
        }
      } catch (_) {}
    }

    let pendingCount = 0;
    let latestPage = defaultPageName;
    let latestPostsCount = 0;

    // 1. Kế hoạch (Page + Nghiệp vụ + Link các bài)
    const revBox = document.getElementById("aiOpsReviewsList");
    if (revBox) {
      try {
        const data = await apiGet("/api/reviews");
        const reviews = Array.isArray(data.reviews) ? data.reviews : [];
        pendingCount = reviews.filter((r) => ["NEW", "PENDING", "PENDING_REVIEW", "APPROVED"].includes(String(r.status || "").toUpperCase())).length;

        if (!reviews.length) {
          revBox.innerHTML = '<div class="empty-state">Chưa có kế hoạch nào do AI tạo.</div>';
        } else {
          revBox.classList.remove("empty-state");
          const details = await Promise.all(
            reviews.slice(0, 6).map(async (r) => {
              try {
                const full = await apiGet(`/api/reviews/${encodeURIComponent(r.id)}`);
                return full.review || r;
              } catch (_) {
                return r;
              }
            })
          );

          revBox.innerHTML = details.map((r) => {
            const st = String(r.status || "NEW").toUpperCase();
            const canApprove = ["NEW", "PENDING", "PENDING_REVIEW", "NEEDS_CHANGES"].includes(st);
            const canPublish = st === "APPROVED";
            const payload = r.payload || {};
            const flows = Array.isArray(payload.flows) ? payload.flows : (Array.isArray(r.flows) ? r.flows : []);
            const links = Array.isArray(payload.links) ? payload.links : (Array.isArray(r.links) ? r.links : []);
            const metaPages = (payload.link_metadata && Object.values(payload.link_metadata).map((m) => m.page_name).filter(Boolean)) || [];
            const pageLabel = [...new Set(metaPages)].join(", ") || defaultPageName;

            const bodyHtml = flows.length
              ? flows.map((f, i) => flowSummaryLine(f, i)).join("")
              : (links.length
                  ? `<ul class="ai-brief-links">${links.map((u) => `<li><a href="${esc(u)}" target="_blank" rel="noreferrer">${esc(u)}</a></li>`).join("")}</ul>`
                  : "");

            return `
              <article class="ai-ops-card">
                <div class="ai-ops-row-head">
                  <strong>${esc(r.plan_name || r.id)}</strong>
                  <span class="${badgeClass(st)}">${esc(shortStatus(st))}</span>
                </div>
                <div class="ai-ops-meta">Page: <strong>${esc(pageLabel)}</strong> · ${flows.length || r.flow_count || 0} nghiệp vụ · ${links.length || r.link_count || 0} bài · ${esc(fmtTime(r.created_at))}</div>
                ${bodyHtml}
                <div class="ai-ops-card-actions">
                  ${canApprove ? `<button class="button primary" type="button" data-ai-rev-action="approve" data-ai-rev-id="${esc(r.id)}">Duyệt kế hoạch</button>` : ""}
                  ${canPublish ? `<button class="button primary" type="button" data-ai-rev-action="publish" data-ai-rev-id="${esc(r.id)}">Đẩy lên Meta (PAUSED)</button>` : ""}
                  <button class="button secondary" type="button" data-ai-open-review="${esc(r.id)}">Xem chi tiết</button>
                </div>
              </article>
            `;
          }).join("");
        }
      } catch (err) {
        revBox.innerHTML = `<div class="empty-state">Lỗi tải kế hoạch: ${esc(err.message)}</div>`;
      }
    }

    // 2. Danh sách bài AI vừa chọn theo Page & Nghiệp vụ
    const auditsBox = document.getElementById("aiOpsAuditsList");
    if (auditsBox) {
      try {
        const data = await apiGet(`/api/page-audits?${qs.toString()}`);
        const audits = data.audits || [];
        if (audits.length) {
          latestPage = audits[0].page_name || latestPage;
          latestPostsCount = audits[0].post_count || 0;
        }
        if (!audits.length) {
          auditsBox.innerHTML = '<div class="empty-state">Chưa có phiên quét Page nào. Bấm "Quét lại Page" ở trên.</div>';
        } else {
          auditsBox.classList.remove("empty-state");
          const latest = audits[0];
          const an = latest.analysis || {};
          const picks = Array.isArray(an.top_posts_to_run) ? an.top_posts_to_run : [];
          const rowsHtml = picks.length
            ? `
              <table class="ai-brief-table">
                <thead>
                  <tr><th>Nghiệp vụ đề xuất</th><th>Bài viết (Link)</th><th>Điểm</th></tr>
                </thead>
                <tbody>
                  ${picks.slice(0, 8).map((p) => `
                    <tr>
                      <td><strong>${esc(funnelLabel(p.recommended_funnel))}</strong></td>
                      <td>
                        <a href="${esc(p.post_url || "#")}" target="_blank" rel="noreferrer">${esc(p.caption_preview || p.post_url || p.post_id)}</a>
                      </td>
                      <td><strong>${p.ads_score || 0}đ</strong></td>
                    </tr>
                  `).join("")}
                </tbody>
              </table>
            `
            : '<div class="empty-state">Phiên quét chưa có bài đề xuất.</div>';
          auditsBox.innerHTML = `
            <article class="ai-ops-card">
              <div class="ai-ops-row-head">
                <strong>Page: ${esc(latest.page_name || latest.page_id)}</strong>
                <span class="${badgeClass(latest.status)}">${esc(shortStatus(latest.status))}</span>
              </div>
              <div class="ai-ops-meta">${latest.post_count || 0} bài đã đọc · Quét lúc ${esc(fmtTime(latest.created_at))}</div>
              ${an.page_direction ? `<div class="ai-ops-direction">${esc(an.page_direction)}</div>` : ""}
              ${rowsHtml}
            </article>
          `;
        }
      } catch (err) {
        auditsBox.innerHTML = `<div class="empty-state">Lỗi tải bài Page: ${esc(err.message)}</div>`;
      }
    }

    const headline = document.getElementById("aiOpsHeadline");
    if (headline) {
      headline.textContent = `Page: ${latestPage} · ${pendingCount} kế hoạch chờ duyệt · ${latestPostsCount} bài vừa đọc`;
    }

    // Technical details inside collapsed <details>
    const decBox = document.getElementById("aiOpsDecisionsList");
    if (decBox) {
      try {
        const data = await apiGet(`/api/ai/decisions?${qs.toString()}`);
        const items = data.decisions || [];
        if (!items.length) {
          decBox.innerHTML = '<div class="empty-state">Chưa có khuyến nghị.</div>';
        } else {
          decBox.classList.remove("empty-state");
          decBox.innerHTML = items.slice(0, 5).map((d) => `
            <div class="ai-ops-post-row">
              <div class="ai-ops-row-head"><strong>[${esc(d.decision_type)}] ${esc(d.title)}</strong><span class="${badgeClass(d.status)}">${esc(d.status)}</span></div>
              <div class="ai-ops-meta">${esc(d.summary)}</div>
            </div>
          `).join("");
        }
      } catch (_) {}
    }

    const actBox = document.getElementById("aiOpsActivityList");
    if (actBox) {
      try {
        const data = await apiGet(`/api/ai/activity?${qs.toString()}`);
        const items = data.activities || [];
        if (!items.length) {
          actBox.innerHTML = '<div class="empty-state">Chưa có nhật ký.</div>';
        } else {
          actBox.classList.remove("empty-state");
          actBox.innerHTML = items.slice(0, 12).map((a) => `
            <div class="ai-ops-post-row">
              <div class="ai-ops-row-head"><code>${esc(a.tool_name)}</code><span class="${badgeClass(a.status)}">${esc(a.status)}</span></div>
              <div class="ai-ops-meta">${esc(a.actor)} · ${esc(fmtTime(a.timestamp))}</div>
            </div>
          `).join("");
        }
      } catch (_) {}
    }
  }

  window.loadAiOpsView = loadAiOpsView;

  document.addEventListener("DOMContentLoaded", () => {
    const refreshBtn = document.getElementById("aiOpsRefreshBtn");
    if (refreshBtn) refreshBtn.addEventListener("click", loadAiOpsView);

    const pageFilter = document.getElementById("aiOpsPageFilter");
    if (pageFilter) pageFilter.addEventListener("change", loadAiOpsView);

    const scanBtn = document.getElementById("aiOpsScanMetaBtn");
    if (scanBtn) {
      scanBtn.addEventListener("click", async () => {
        scanBtn.disabled = true;
        scanBtn.textContent = "Đang quét Page…";
        try {
          const pid = pageFilter ? pageFilter.value : "";
          await postWithCsrf("/api/page-audits/scan-meta", {
            page_id: pid,
            limit: 10,
            auto_analyze: true,
            max_ocr_posts: 5,
            run_vision_ocr: true,
          });
          await loadAiOpsView();
        } catch (err) {
          alert(err.message || "Không thể quét Page qua Meta API.");
        } finally {
          scanBtn.disabled = false;
          scanBtn.textContent = "Quét lại Page";
        }
      });
    }

    document.addEventListener("click", async (e) => {
      const revBtn = e.target.closest("button[data-ai-rev-action]");
      if (revBtn) {
        const rid = revBtn.dataset.aiRevId;
        const act = revBtn.dataset.aiRevAction;
        revBtn.disabled = true;
        try {
          await postWithCsrf(`/api/reviews/${encodeURIComponent(rid)}/${act}`, {});
          await loadAiOpsView();
        } catch (err) {
          alert(err.message || "Thao tác trên phiếu thất bại.");
        } finally {
          revBtn.disabled = false;
        }
        return;
      }

      const openRev = e.target.closest("button[data-ai-open-review]");
      if (openRev) {
        const rid = openRev.dataset.aiOpenReview;
        if (typeof window.showAppView === "function") {
          await window.showAppView("reviews");
        }
        if (typeof window.selectReview === "function") {
          await window.selectReview(rid);
        }
      }
    });
  });
})();
