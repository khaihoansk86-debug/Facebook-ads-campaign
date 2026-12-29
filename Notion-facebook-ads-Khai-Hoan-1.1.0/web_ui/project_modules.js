(() => {
  const csrfToken = () => window.__khCsrfToken || document.cookie.match(/(?:^|;\s*)kh_csrf=([^;]+)/)?.[1] || "";

  async function postJson(url, body) {
    let hdr = decodeURIComponent(csrfToken());
    if (!hdr) {
      const auth = await fetch("/api/auth/me", { credentials: "same-origin" }).then((r) => r.json()).catch(() => ({}));
      hdr = String(auth?.csrf_token || "");
    }
    const res = await fetch(url, {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", ...(hdr ? { "X-CSRF-Token": hdr } : {}) },
      body: JSON.stringify(body || {}),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || data.ok === false) {
      throw new Error(data.error || `HTTP ${res.status}`);
    }
    return data;
  }

  async function getJson(url) {
    const res = await fetch(url, { credentials: "same-origin" });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || data.ok === false) {
      throw new Error(data.error || `HTTP ${res.status}`);
    }
    return data;
  }

  function toast(msg, kind) {
    if (typeof window.showToast === "function") {
      window.showToast(msg, kind || "ok");
    } else {
      alert(msg);
    }
  }

  let cachedModulesDoc = null;
  let currentModuleObj = null;

  async function loadModulesDoc(force = false) {
    if (!cachedModulesDoc || force) {
      cachedModulesDoc = await getJson("/api/meta/projects/modules");
    }
    return cachedModulesDoc;
  }

  function escHtml(s) {
    return String(s ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function switchPmTab(tabName) {
    document.querySelectorAll("#pmSubTabs .pm-subtab").forEach((b) => {
      b.classList.toggle("active", b.dataset.pmTab === tabName);
    });
    document.querySelectorAll("#projectModuleDialog .pm-pane").forEach((p) => {
      p.classList.toggle("hidden", p.dataset.pmPane !== tabName);
    });
  }

  function renderHistoryList(mod) {
    const box = document.getElementById("pmHistoryList");
    if (!box) return;
    const hist = mod?.history || [];
    if (!hist.length) {
      box.innerHTML = `<div class="empty">Chưa có bản sao lưu trước đó cho dự án này.</div>`;
      return;
    }
    box.innerHTML = hist
      .map(
        (h) => `
      <div class="pm-history-item">
        <div>
          <strong>${escHtml(h.saved_at || h.snapshot_id)}</strong>
          <div class="muted" style="font-size:11.5px;">Người sửa: ${escHtml(h.actor || "Nhân viên")} · Lý do: ${escHtml(h.reason || "update")} · Tệp: ${escHtml((h.files || []).join(", "))}</div>
        </div>
        <button class="btn btn-secondary btn-xs js-pm-rollback" type="button" data-snapshot-id="${escHtml(h.snapshot_id)}">Khôi phục bản này</button>
      </div>`
      )
      .join("");
  }

  function decorateProjectCards(modules) {
    const byId = new Map((modules || []).map((m) => [m.project_id, m]));
    const cards = document.querySelectorAll("#resourceProjectsList .resource-proj-card");
    cards.forEach((card) => {
      const btn = card.querySelector(".js-open-folder-from-assets, .js-edit-proj-res, [data-project]");
      const pid = btn?.dataset?.project || "";
      const mod = byId.get(pid);
      if (!mod) return;

      const footEl = card.querySelector(".resource-proj-foot, .resource-proj-actions");
      if (!card.querySelector(".pm-badges-row")) {
        const f = mod.files || {};
        const badges = document.createElement("div");
        badges.className = "chip-row pm-badges-row";
        badges.style.marginTop = "6px";
        badges.innerHTML = [
          `<span class="chip ${f.knowledge_manual ? "ok" : ""}">Kiến thức Q&amp;A ${f.knowledge_manual ? "✓" : "—"}</span>`,
          `<span class="chip ${f.voice_learned ? "ok" : ""}">Giọng văn ${f.voice_learned ? "✓" : "—"}</span>`,
          `<span class="chip ${f.ads_playbook ? "ok" : ""}">Dữ liệu Ads ${f.ads_playbook ? "✓" : "—"}</span>`,
          `<span class="chip">${mod.geo_mode === "nationwide" ? "Toàn quốc" : "Khóa vùng"}</span>`,
        ].join("");
        if (footEl && footEl.parentElement === card) {
          card.insertBefore(badges, footEl);
        } else {
          card.appendChild(badges);
        }
      }

      if (footEl && !footEl.querySelector(".js-open-proj-module")) {
        const modBtn = document.createElement("button");
        modBtn.type = "button";
        modBtn.className = "btn btn-primary btn-xs js-open-proj-module";
        modBtn.dataset.project = pid;
        modBtn.textContent = "Cấu hình & Kỹ năng AI";
        const folderBtn = footEl.querySelector(".js-open-folder-from-assets");
        if (folderBtn) {
          footEl.insertBefore(modBtn, folderBtn);
        } else {
          footEl.appendChild(modBtn);
        }
      }
    });
  }

  async function refreshCards() {
    try {
      const doc = await loadModulesDoc(true);
      decorateProjectCards(doc.modules || []);
    } catch (_) {}
  }

  async function openModuleDialog(projectId = "", initialTab = "assets") {
    const dlg = document.getElementById("projectModuleDialog");
    if (!dlg) return;
    try {
      const [modDoc, cockpit] = await Promise.all([loadModulesDoc(true), getJson("/api/meta/cockpit")]);
      const mod = (modDoc.modules || []).find((m) => m.project_id === projectId) || null;
      currentModuleObj = mod;
      const man = mod?.manifest || {};

      document.getElementById("pmModalTitle").textContent = mod ? `Cổng Cấu hình Dự án: ${mod.name}` : "Thêm Dự án & Kỹ năng AI mới (Nhân viên)";
      document.getElementById("pmProjectIdInput").value = mod ? mod.project_id : "";
      document.getElementById("pmProjectIdInput").readOnly = Boolean(mod);
      document.getElementById("pmNameInput").value = mod ? mod.name : "";
      document.getElementById("pmModelSelect").value = mod ? mod.model : "SPA_MESSAGING";
      document.getElementById("pmGeoModeSelect").value = mod ? mod.geo_mode : "locked_radius";
      document.getElementById("pmBudgetInput").value = String(man.monthly_budget_vnd || 0);
      document.getElementById("pmDatasetInput").value = String(man.dataset_id || (man.pixel_ids || [])[0] || "");
      document.getElementById("pmKeywordsInput").value = (man.keywords || []).join(", ");
      document.getElementById("pmAutoReplyCheck").checked = man.auto_reply_enabled !== false;
      document.getElementById("pmAutoCapiCheck").checked = Boolean(man.auto_capi_enabled);
      document.getElementById("pmManualKnowledgeInput").value = mod?.knowledge_manual_md || "";
      document.getElementById("pmVoiceInput").value = mod?.voice_learned_md || "";
      document.getElementById("pmAdsPlaybookInput").value = mod?.ads_playbook_md || "";

      const testOut = document.getElementById("pmTestReplyResult");
      if (testOut) {
        testOut.classList.add("hidden");
        testOut.textContent = "";
      }

      const accBox = document.getElementById("pmAccountsCheck");
      const selAccs = new Set(man.ad_account_ids || []);
      accBox.innerHTML = (cockpit.accounts || [])
        .map(
          (a) =>
            `<label class="proj-check-item"><input type="checkbox" value="${escHtml(a.id)}" ${selAccs.has(a.id) ? "checked" : ""}> <span>${escHtml(a.name || a.id)} (${escHtml(a.currency || "")})</span></label>`
        )
        .join("") || `<span class="muted">Chưa thấy TKQC</span>`;

      const pgBox = document.getElementById("pmPagesCheck");
      const selPages = new Set(man.page_ids || []);
      pgBox.innerHTML = (cockpit.pages || [])
        .map(
          (p) =>
            `<label class="proj-check-item"><input type="checkbox" value="${escHtml(p.id)}" ${selPages.has(p.id) ? "checked" : ""}> <span>${escHtml(p.name || p.id)}</span></label>`
        )
        .join("") || `<span class="muted">Chưa thấy Fanpage</span>`;

      renderHistoryList(mod);
      switchPmTab(initialTab);
      dlg.showModal();
    } catch (err) {
      toast("Không mở được Cổng Dự án: " + err.message, "err");
    }
  }

  const SNIPPETS = {
    price: "\n\n## Bảng giá & Ưu đãi cập nhật\n- Dịch vụ / Sản phẩm A: XXX.000đ (Ưu đãi: ...)\n",
    address: "\n\n## Địa chỉ & Giờ mở cửa\n- Địa chỉ: ...\n- Giờ làm việc: 08:00 - 20:30 hằng ngày\n",
    policy: "\n\n## Chính sách & Bảo hành\n- Cam kết: ...\n- Giao hàng / Đổi trả: ...\n",
    escalate: "\n\n## Quy tắc đẩy Nhân viên xử lý\n- Khách hỏi ca bệnh lý nặng / thuốc uống kê đơn / khiếu nại -> đẩy nhân viên chuyên môn.\n",
  };

  document.addEventListener("DOMContentLoaded", () => {
    const target = document.getElementById("resourceProjectsList");
    if (target) {
      const obs = new MutationObserver(() => {
        if (cachedModulesDoc?.modules) decorateProjectCards(cachedModulesDoc.modules);
        else refreshCards();
      });
      obs.observe(target, { childList: true });
      refreshCards();
    }

    document.getElementById("openNewProjectModuleBtn")?.addEventListener("click", () => openModuleDialog("", "assets"));
    document.getElementById("cancelPmBtn")?.addEventListener("click", () => document.getElementById("projectModuleDialog")?.close());

    document.getElementById("pmSubTabs")?.addEventListener("click", (e) => {
      const btn = e.target.closest(".pm-subtab");
      if (!btn) return;
      switchPmTab(btn.dataset.pmTab || "assets");
    });

    document.getElementById("resourceProjectsList")?.addEventListener("click", (e) => {
      const btn = e.target.closest(".js-open-proj-module");
      if (!btn) return;
      openModuleDialog(btn.dataset.project || "", "assets");
    });

    document.querySelectorAll(".js-pm-snippet").forEach((btn) => {
      btn.addEventListener("click", () => {
        const key = btn.dataset.snippet || "";
        const ta = document.getElementById("pmManualKnowledgeInput");
        if (!ta || !SNIPPETS[key]) return;
        ta.value = (ta.value || "").trimEnd() + SNIPPETS[key];
        ta.focus();
      });
    });

    document.getElementById("pmRunTestReplyBtn")?.addEventListener("click", async () => {
      const qInp = document.getElementById("pmTestQuestionInput");
      const outBox = document.getElementById("pmTestReplyResult");
      const pid = String(document.getElementById("pmProjectIdInput")?.value || "").trim();
      const checkedPages = Array.from(document.querySelectorAll("#pmPagesCheck input[type=checkbox]:checked")).map((el) => el.value);
      const q = String(qInp?.value || "").trim();
      if (!q) {
        toast("Nhập câu hỏi khách thử trước.", "err");
        return;
      }
      if (outBox) {
        outBox.classList.remove("hidden");
        outBox.textContent = "Đang chạy thử theo kiến thức hiện tại (lưu trước nếu vừa sửa)...";
      }
      try {
        const res = await postJson("/api/meta/messenger-test-reply", {
          project_id: pid,
          page_id: checkedPages[0] || "",
          question: q,
        });
        if (outBox) {
          outBox.textContent = res.answered
            ? `✅ AI sẽ trả lời (${res.source} | ${res.closing_stage}):\n"${res.reply_text}"`
            : `⚠️ Hệ thống sẽ nhường Nhân viên xử lý (${res.source}) — chưa có câu trả lời chắc chắn trong file Kiến thức.`;
        }
      } catch (err) {
        if (outBox) outBox.textContent = "Lỗi test: " + err.message;
      }
    });

    document.getElementById("pmRebuildKbBtn")?.addEventListener("click", async () => {
      const pid = String(document.getElementById("pmProjectIdInput")?.value || "").trim();
      try {
        await postJson("/api/meta/project-reply-knowledge/build", { project_id: pid || "ALL" });
        toast("Đã cập nhật bộ nhớ Q&A từ file Kiến thức & Inbox!", "ok");
      } catch (err) {
        toast("Lỗi cập nhật bộ nhớ: " + err.message, "err");
      }
    });

    document.getElementById("pmHistoryList")?.addEventListener("click", async (e) => {
      const btn = e.target.closest(".js-pm-rollback");
      if (!btn) return;
      const snapId = btn.dataset.snapshotId || "";
      const pid = String(document.getElementById("pmProjectIdInput")?.value || "").trim();
      if (!pid || !snapId) return;
      try {
        const res = await postJson("/api/meta/projects/rollback", { project_id: pid, snapshot_id: snapId });
        toast(`Đã khôi phục dự án '${pid}' về bản ${snapId}.`, "ok");
        if (res.module) {
          await openModuleDialog(pid, "history");
        }
      } catch (err) {
        toast("Khôi phục thất bại: " + err.message, "err");
      }
    });

    document.getElementById("pmModelSelect")?.addEventListener("change", (e) => {
      const geoSel = document.getElementById("pmGeoModeSelect");
      if (!geoSel) return;
      geoSel.value = e.target.value === "PIXEL_ECOM" ? "nationwide" : "locked_radius";
    });

    document.getElementById("projectModuleForm")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const btn = document.getElementById("savePmBtn");
      if (btn) btn.disabled = true;
      try {
        const payload = {
          project_id: document.getElementById("pmProjectIdInput").value.trim(),
          name: document.getElementById("pmNameInput").value.trim(),
          model: document.getElementById("pmModelSelect").value,
          geo_mode: document.getElementById("pmGeoModeSelect").value,
          dataset_id: document.getElementById("pmDatasetInput").value.trim(),
          monthly_budget_vnd: Number(document.getElementById("pmBudgetInput").value || 0),
          keywords: document.getElementById("pmKeywordsInput").value.trim(),
          auto_reply_enabled: document.getElementById("pmAutoReplyCheck").checked,
          auto_capi_enabled: document.getElementById("pmAutoCapiCheck").checked,
          ad_account_ids: Array.from(document.querySelectorAll("#pmAccountsCheck input[type=checkbox]:checked")).map((el) => el.value),
          page_ids: Array.from(document.querySelectorAll("#pmPagesCheck input[type=checkbox]:checked")).map((el) => el.value),
          knowledge_manual_md: document.getElementById("pmManualKnowledgeInput").value,
          voice_learned_md: document.getElementById("pmVoiceInput").value,
          ads_playbook_md: document.getElementById("pmAdsPlaybookInput").value,
        };
        const res = await postJson("/api/meta/projects/module", payload);
        await loadModulesDoc(true);
        document.getElementById("projectModuleDialog").close();
        toast(`Đã lưu Dự án '${res.module?.name || payload.name}' & tự tạo bản sao lưu khôi phục!`, "ok");
        if (typeof window.loadCockpit === "function") await window.loadCockpit();
        await refreshCards();
      } catch (err) {
        toast("Lưu cấu hình thất bại: " + err.message, "err");
      } finally {
        if (btn) btn.disabled = false;
      }
    });
  });
})();
