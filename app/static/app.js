async function api(url, options = {}) {
  const res = await fetch(url, {
    credentials: "same-origin",
    ...options,
  });
  if (res.status === 401) {
    window.location.reload();
    throw new Error("No autorizado");
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.detail || "Error en la solicitud");
  }
  return data;
}

function showToast(msg) {
  const el = document.getElementById("toast");
  if (!el) return;
  el.textContent = msg;
  el.classList.remove("hidden");
  setTimeout(() => el.classList.add("hidden"), 3500);
}

// Login
const loginForm = document.getElementById("login-form");
if (loginForm) {
  loginForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const password = document.getElementById("login-password").value;
    const errEl = document.getElementById("login-error");
    errEl.classList.add("hidden");
    try {
      await api("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ password }),
      });
      window.location.reload();
    } catch (err) {
      errEl.textContent = err.message;
      errEl.classList.remove("hidden");
    }
  });
}

// Logout
const logoutBtn = document.getElementById("logout-btn");
if (logoutBtn) {
  logoutBtn.addEventListener("click", async () => {
    await api("/api/auth/logout", { method: "POST" });
    window.location.reload();
  });
}

// Tabs
document.querySelectorAll(".tab-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
    document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
    btn.classList.add("active");
    const panel = document.getElementById(`tab-${btn.dataset.tab}`);
    if (panel) panel.classList.add("active");
    if (btn.dataset.tab === "dashboard") loadDashboard();
    if (btn.dataset.tab === "campaigns") loadCampaigns();
    if (btn.dataset.tab === "subscribers") loadSubscribers();
    if (btn.dataset.tab === "settings") loadSettings();
  });
});

// Dashboard
async function loadDashboard() {
  if (!document.getElementById("stat-sent-today")) return;
  try {
    const data = await api("/api/dashboard");
    document.getElementById("stat-sent-today").textContent = `${data.sent_today} / ${data.daily_limit}`;
    document.getElementById("stat-remaining").textContent = `${data.remaining_today} disponibles hoy`;
    document.getElementById("stat-active-subs").textContent = data.active_subscribers;
    document.getElementById("stat-total-subs").textContent = `${data.total_subscribers} totales`;
    const camp = data.active_campaign;
    document.getElementById("stat-active-campaign").textContent = camp
      ? `${camp.title} (${camp.sent_count}/${camp.total_recipients})`
      : "Ninguna";

    const tbody = document.getElementById("logs-tbody");
    if (!data.recent_logs.length) {
      tbody.innerHTML = '<tr><td colspan="4" class="muted">Sin registros todavía.</td></tr>';
    } else {
      tbody.innerHTML = data.recent_logs
        .map(
          (l) => `
          <tr>
            <td>${(l.sent_at || "").slice(0, 19).replace("T", " ")}</td>
            <td>${l.email}</td>
            <td><span class="status-pill ${l.status}">${l.status}</span></td>
            <td class="muted small-text">${l.error_message || "-"}</td>
          </tr>`
        )
        .join("");
    }
  } catch (err) {
    showToast(err.message);
  }
}

const processNowBtn = document.getElementById("process-now-btn");
if (processNowBtn) {
  processNowBtn.addEventListener("click", async () => {
    try {
      const res = await api("/api/queue/process-now", { method: "POST" });
      showToast(`Cola: ${res.status} (enviados: ${res.sent || 0}, fallidos: ${res.failed || 0})`);
      loadDashboard();
    } catch (err) {
      showToast(err.message);
    }
  });
}

const refreshDashBtn = document.getElementById("refresh-dashboard-btn");
if (refreshDashBtn) refreshDashBtn.addEventListener("click", loadDashboard);

// Campaigns + Preview
const campHtml = document.getElementById("camp-html");
const previewIframe = document.getElementById("preview-iframe");
function updatePreview() {
  if (!previewIframe || !campHtml) return;
  const raw = campHtml.value || "<p style='color:#6b7280;font-family:sans-serif'>Escribe HTML para previsualizar...</p>";
  previewIframe.srcdoc = raw
    .replaceAll("{{nombre}}", "María")
    .replaceAll("{{name}}", "María")
    .replaceAll("{{email}}", "maria@ejemplo.com")
    .replaceAll("{{unsubscribe_url}}", "#baja");
}
if (campHtml) campHtml.addEventListener("input", updatePreview);

document.querySelectorAll(".preview-mode").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".preview-mode").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    const wrap = document.getElementById("preview-frame-wrap");
    wrap.classList.toggle("mobile", btn.dataset.mode === "mobile");
    wrap.classList.toggle("desktop", btn.dataset.mode !== "mobile");
  });
});

const imageInput = document.getElementById("image-upload-input");
if (imageInput) {
  imageInput.addEventListener("change", async () => {
    if (!imageInput.files.length) return;
    const fd = new FormData();
    fd.append("file", imageInput.files[0]);
    try {
      const res = await api("/api/images/upload", { method: "POST", body: fd });
      document.getElementById("uploaded-image-url").textContent = res.url;
      campHtml.value += `\n<img src="${res.url}" alt="Imagen" style="max-width:100%;height:auto;" />`;
      updatePreview();
      showToast("Imagen subida e insertada en el HTML");
    } catch (err) {
      showToast(err.message);
    }
  });
}

function resetCampaignForm() {
  document.getElementById("camp-id").value = "";
  document.getElementById("campaign-form-title").textContent = "Nueva campaña";
  document.getElementById("campaign-form").reset();
  updatePreview();
}
const resetCampBtn = document.getElementById("reset-campaign-btn");
if (resetCampBtn) resetCampBtn.addEventListener("click", resetCampaignForm);

const campForm = document.getElementById("campaign-form");
const campTestBtn = document.getElementById("camp-test-btn");
if (campTestBtn) {
  campTestBtn.addEventListener("click", async () => {
    const toEmail = document.getElementById("camp-test-email").value.trim();
    if (!toEmail) return showToast("Escribe tu correo para enviar la prueba");
    try {
      const res = await api("/api/settings/test-email", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          to_email: toEmail,
          subject: document.getElementById("camp-subject").value || "Prueba de newsletter",
          html_content: campHtml.value,
        }),
      });
      showToast(res.message || "Prueba enviada");
    } catch (err) {
      showToast(err.message);
    }
  });
}
if (campForm) {
  campForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const id = document.getElementById("camp-id").value;
    const toIntOrNull = (val) => (val === "" ? null : parseInt(val, 10));
    const payload = {
      title: document.getElementById("camp-title").value,
      subject: document.getElementById("camp-subject").value,
      preheader: document.getElementById("camp-preheader").value,
      target_tag: document.getElementById("camp-target-tag").value,
      daily_limit_override: toIntOrNull(document.getElementById("camp-limit").value),
      interval_seconds_override: toIntOrNull(document.getElementById("camp-interval").value),
      batch_size_override: toIntOrNull(document.getElementById("camp-batch").value),
      html_content: campHtml.value,
    };
    try {
      if (id) {
        await api(`/api/campaigns/${id}`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        showToast("Campaña actualizada");
      } else {
        await api("/api/campaigns", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        showToast("Campaña creada");
      }
      resetCampaignForm();
      loadCampaigns();
    } catch (err) {
      showToast(err.message);
    }
  });
}

window._campaignsCache = [];
async function loadCampaigns() {
  const tbody = document.getElementById("campaigns-tbody");
  if (!tbody) return;
  try {
    const list = await api("/api/campaigns");
    window._campaignsCache = list;
    if (!list.length) {
      tbody.innerHTML = '<tr><td colspan="4" class="muted">Sin campañas creadas.</td></tr>';
      return;
    }
    tbody.innerHTML = list
      .map(
        (c) => `
        <tr>
          <td><strong>${c.title}</strong><br><span class="muted small-text">${c.subject}</span></td>
          <td><span class="status-pill ${c.status}">${c.status}</span></td>
          <td>${c.sent_count} / ${c.total_recipients} (err: ${c.failed_count})</td>
          <td class="row-actions">
            <button class="btn ghost small" onclick="showCampaignStats(${c.id})">Estadísticas</button>
            <button class="btn ghost small" onclick="editCampaign(${c.id})">Editar</button>
            ${c.status === "draft" ? `<button class="btn primary small" onclick="campAction(${c.id},'launch')">Lanzar</button>` : ""}
            ${c.status === "running" ? `<button class="btn ghost small" onclick="campAction(${c.id},'pause')">Pausar</button>` : ""}
            ${c.status === "paused" ? `<button class="btn primary small" onclick="campAction(${c.id},'resume')">Reanudar</button>` : ""}
            ${c.status === "running" || c.status === "paused" ? `<button class="btn danger small" onclick="campAction(${c.id},'cancel')">Cancelar</button>` : ""}
            <button class="btn ghost small" onclick="deleteCampaign(${c.id})">Eliminar</button>
          </td>
        </tr>`
      )
      .join("");
  } catch (err) {
    showToast(err.message);
  }
}

window.editCampaign = function (id) {
  const c = window._campaignsCache.find((x) => x.id === id);
  if (!c) return;
  document.getElementById("camp-id").value = c.id;
  document.getElementById("campaign-form-title").textContent = `Editando: ${c.title}`;
  document.getElementById("camp-title").value = c.title || "";
  document.getElementById("camp-subject").value = c.subject || "";
  document.getElementById("camp-preheader").value = c.preheader || "";
  document.getElementById("camp-target-tag").value = c.target_tag || "";
  document.getElementById("camp-limit").value = c.daily_limit_override ?? "";
  document.getElementById("camp-interval").value = c.interval_seconds_override ?? "";
  document.getElementById("camp-batch").value = c.batch_size_override ?? "";
  campHtml.value = c.html_content || "";
  updatePreview();
};

window.campAction = async function (id, action) {
  try {
    await api(`/api/campaigns/${id}/${action}`, { method: "POST" });
    showToast(`Campaña: ${action}`);
    loadCampaigns();
  } catch (err) {
    showToast(err.message);
  }
};

window.deleteCampaign = async function (id) {
  try {
    await api(`/api/campaigns/${id}`, { method: "DELETE" });
    showToast("Campaña eliminada");
    if (window._activeStatsCampaignId === id) {
      document.getElementById("campaign-stats-card").classList.add("hidden");
    }
    loadCampaigns();
  } catch (err) {
    showToast(err.message);
  }
};

function formatDuration(sec) {
  if (sec === null || sec === undefined) return "-";
  if (sec < 60) return `${sec}s`;
  const m = Math.floor(sec / 60);
  if (m < 60) return `${m} min`;
  const h = Math.floor(m / 60);
  const remM = m % 60;
  return `${h}h ${remM}m`;
}

window._activeStatsCampaignId = null;
window.showCampaignStats = async function (id) {
  window._activeStatsCampaignId = id;
  const card = document.getElementById("campaign-stats-card");
  try {
    const data = await api(`/api/campaigns/${id}/stats`);
    const c = data.campaign;
    const s = data.summary;
    card.classList.remove("hidden");
    document.getElementById("stats-title").textContent = `Estadísticas: ${c.title}`;
    document.getElementById("stats-subtitle").textContent = `Estado: ${c.status} · Asunto: ${c.subject}`;

    const total = s.total_recipients || 1;
    document.getElementById("stats-bar-sent").style.width = `${(s.sent / total) * 100}%`;
    document.getElementById("stats-bar-failed").style.width = `${(s.failed / total) * 100}%`;
    document.getElementById("stats-bar-skipped").style.width = `${((s.skipped + s.cancelled) / total) * 100}%`;

    document.getElementById("stats-progress").textContent = `${s.progress_pct}%`;
    document.getElementById("stats-total-recipients").textContent = `${s.total_recipients} destinatarios totales`;
    document.getElementById("stats-sent").textContent = s.sent;
    document.getElementById("stats-success-rate").textContent = `${s.success_rate_pct}% de éxito`;
    document.getElementById("stats-opens").textContent = `${s.unique_opens || 0} (${s.open_rate_pct || 0}%)`;
    document.getElementById("stats-total-opens").textContent = `${s.total_opens || 0} aperturas totales`;
    document.getElementById("stats-clicks").textContent = `${s.unique_clicks || 0} (${s.click_rate_pct || 0}%)`;
    document.getElementById("stats-total-clicks").textContent = `${s.total_clicks || 0} clics totales`;
    document.getElementById("stats-pending").textContent = s.pending;
    document.getElementById("stats-eta").textContent = s.pending > 0
      ? `Estimado restante: ~${formatDuration(s.estimated_remaining_seconds)}`
      : "Cola finalizada";
    document.getElementById("stats-failed").textContent = s.failed;
    document.getElementById("stats-skipped").textContent = s.skipped + s.cancelled;
    document.getElementById("stats-duration").textContent = formatDuration(s.duration_seconds);
    document.getElementById("stats-rules").textContent = `Lote ${s.effective_batch_size} · cada ${s.effective_interval_seconds}s · máx ${s.effective_daily_limit}/día`;

    const insightsList = document.getElementById("stats-insights-list");
    if (insightsList) {
      const ins = data.insights || [];
      insightsList.innerHTML = ins.length
        ? ins.map((txt) => `<li>${txt}</li>`).join("")
        : "<li>Sin datos suficientes todavía.</li>";
    }

    const domainBody = document.getElementById("stats-domain-tbody");
    if (domainBody) {
      const doms = data.domain_breakdown || [];
      domainBody.innerHTML = doms.length
        ? doms
            .map(
              (d) => `
              <tr>
                <td><strong>${d.provider}</strong></td>
                <td>${d.sent}</td>
                <td>${d.opens} (${d.open_rate_pct}%)</td>
                <td>${d.clicks}</td>
                <td>${d.failed}</td>
              </tr>`
            )
            .join("")
        : '<tr><td colspan="5" class="muted">Sin datos por dominio.</td></tr>';
    }

    const engagedBody = document.getElementById("stats-engaged-tbody");
    if (engagedBody) {
      const eng = data.engaged_items || [];
      engagedBody.innerHTML = eng.length
        ? eng
            .map(
              (e) => `
              <tr>
                <td>${e.email}</td>
                <td>${e.open_count || 0}</td>
                <td><strong>${e.click_count || 0}</strong></td>
                <td class="muted small-text">${(e.first_opened_at || "-").slice(0, 19).replace("T", " ")}</td>
                <td class="muted small-text">${(e.first_clicked_at || "-").slice(0, 19).replace("T", " ")}</td>
              </tr>`
            )
            .join("")
        : '<tr><td colspan="5" class="muted">Todavía no se registraron aperturas ni clics en esta campaña.</td></tr>';
    }

    const failedSec = document.getElementById("stats-failed-section");
    const failedBody = document.getElementById("stats-failed-tbody");
    if (data.failed_items && data.failed_items.length) {
      failedSec.classList.remove("hidden");
      failedBody.innerHTML = data.failed_items
        .map((f) => `<tr><td>${f.email}</td><td>${f.attempts}</td><td class="muted small-text">${f.last_error || "-"}</td></tr>`)
        .join("");
    } else {
      failedSec.classList.add("hidden");
    }

    const logsBody = document.getElementById("stats-logs-tbody");
    if (data.recent_logs && data.recent_logs.length) {
      logsBody.innerHTML = data.recent_logs
        .map(
          (l) => `
          <tr>
            <td>${(l.sent_at || "").slice(0, 19).replace("T", " ")}</td>
            <td>${l.email}</td>
            <td><span class="status-pill ${l.status}">${l.status}</span></td>
            <td class="muted small-text">${l.error_message || "-"}</td>
          </tr>`
        )
        .join("");
    } else {
      logsBody.innerHTML = '<tr><td colspan="4" class="muted">Aún no hay envíos registrados en esta campaña.</td></tr>';
    }
    card.scrollIntoView({ behavior: "smooth", block: "nearest" });
  } catch (err) {
    showToast(err.message);
  }
};

const refreshStatsBtn = document.getElementById("refresh-stats-btn");
if (refreshStatsBtn) {
  refreshStatsBtn.addEventListener("click", () => {
    if (window._activeStatsCampaignId) window.showCampaignStats(window._activeStatsCampaignId);
  });
}
const closeStatsBtn = document.getElementById("close-stats-btn");
if (closeStatsBtn) {
  closeStatsBtn.addEventListener("click", () => {
    document.getElementById("campaign-stats-card").classList.add("hidden");
  });
}

// Subscribers
async function loadSubscribers() {
  const tbody = document.getElementById("subscribers-tbody");
  if (!tbody) return;
  const search = document.getElementById("sub-search").value;
  const status = document.getElementById("sub-status-filter").value;
  const params = new URLSearchParams();
  if (status && status !== "all") params.set("status", status);
  if (search) params.set("search", search);
  try {
    const list = await api(`/api/subscribers?${params.toString()}`);
    if (!list.length) {
      tbody.innerHTML = '<tr><td colspan="7" class="muted">Sin suscriptores.</td></tr>';
      return;
    }
    tbody.innerHTML = list
      .map((s, idx) => {
        const rawPhone = (s.phone || "").trim();
        const waDigits = rawPhone.replace(/[^\d]/g, "");
        const phoneHtml = rawPhone
          ? `<a href="https://wa.me/${waDigits}" target="_blank" rel="noopener" style="color:var(--primary);text-decoration:none;">${rawPhone}</a>`
          : "-";
        return `
        <tr>
          <td class="muted small-text">${idx + 1}</td>
          <td>${s.email}</td>
          <td>${s.name || "-"}</td>
          <td style="white-space:nowrap;">${phoneHtml}</td>
          <td>${s.tags || "-"}</td>
          <td><span class="status-pill ${s.status}">${s.status}</span></td>
          <td class="row-actions">
            <button class="btn ghost small" onclick="toggleSubStatus(${s.id}, '${s.status}')">
              ${s.status === "active" ? "Dar de baja" : "Reactivar"}
            </button>
            <button class="btn ghost small" onclick="deleteSub(${s.id})">Eliminar</button>
          </td>
        </tr>`;
      })
      .join("");
  } catch (err) {
    showToast(err.message);
  }
}

window.toggleSubStatus = async function (id, current) {
  const next = current === "active" ? "unsubscribed" : "active";
  await api(`/api/subscribers/${id}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ status: next }),
  });
  loadSubscribers();
};

window.deleteSub = async function (id) {
  await api(`/api/subscribers/${id}`, { method: "DELETE" });
  loadSubscribers();
};

const subForm = document.getElementById("subscriber-form");
if (subForm) {
  subForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api("/api/subscribers", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          email: document.getElementById("sub-email").value,
          name: document.getElementById("sub-name").value,
          phone: document.getElementById("sub-phone").value,
          tags: document.getElementById("sub-tags").value,
        }),
      });
      subForm.reset();
      showToast("Suscriptor guardado");
      loadSubscribers();
    } catch (err) {
      showToast(err.message);
    }
  });
}

const importCsvBtn = document.getElementById("import-csv-btn");
if (importCsvBtn) {
  importCsvBtn.addEventListener("click", async () => {
    const fileInput = document.getElementById("csv-file-input");
    const statusEl = document.getElementById("csv-import-status");
    if (!fileInput.files.length) return showToast("Selecciona un archivo CSV");

    const file = fileInput.files[0];
    const defaultTag = (document.getElementById("csv-default-tag")?.value || "").trim();
    const rawText = await file.text();
    const lines = rawText.split(/\r?\n/).filter((l) => l.trim().length > 0);
    if (lines.length < 2) return showToast("El CSV está vacío o no tiene filas");

    const header = lines[0];
    const dataLines = lines.slice(1);
    const chunkSize = 35;
    const totalChunks = Math.ceil(dataLines.length / chunkSize);

    importCsvBtn.disabled = true;
    importCsvBtn.textContent = "Importando...";
    if (statusEl) {
      statusEl.classList.remove("hidden");
      statusEl.textContent = `Iniciando importación de ${dataLines.length} filas...`;
    }

    let totalCreated = 0;
    let totalUpdated = 0;
    let totalSkipped = 0;

    try {
      for (let i = 0; i < totalChunks; i++) {
        const slice = dataLines.slice(i * chunkSize, (i + 1) * chunkSize);
        const chunkText = [header, ...slice].join("\n");
        const fd = new FormData();
        fd.append("file", new Blob([chunkText], { type: "text/csv" }), file.name);
        if (defaultTag) fd.append("default_tag", defaultTag);

        if (statusEl) {
          const doneRows = Math.min((i + 1) * chunkSize, dataLines.length);
          statusEl.textContent = `Importando lote ${i + 1} de ${totalChunks} (${doneRows} / ${dataLines.length} filas)...`;
        }
        const res = await api("/api/subscribers/import-csv", { method: "POST", body: fd });
        totalCreated += res.created || 0;
        totalUpdated += res.updated || 0;
        totalSkipped += res.skipped || 0;
      }
      const summary = `Importación completa: ${totalCreated} nuevos, ${totalUpdated} actualizados, ${totalSkipped} omitidos.`;
      if (statusEl) statusEl.textContent = summary;
      showToast(summary);
      loadSubscribers();
    } catch (err) {
      if (statusEl) statusEl.textContent = `Error: ${err.message} (se procesaron ${totalCreated} nuevos, ${totalUpdated} actualizados hasta el error)`;
      showToast(err.message);
    } finally {
      importCsvBtn.disabled = false;
      importCsvBtn.textContent = "Importar CSV";
    }
  });
}

const bulkTagBtn = document.getElementById("bulk-tag-btn");
if (bulkTagBtn) {
  bulkTagBtn.addEventListener("click", async () => {
    const tag = (document.getElementById("bulk-tag-input")?.value || "").trim();
    if (!tag) return showToast("Escribe la etiqueta (ej: suscriptores mac)");
    try {
      const res = await api("/api/subscribers/bulk-tag", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ tag, only_empty: true }),
      });
      showToast(`Etiqueta "${res.tag}" aplicada a ${res.updated} suscriptores`);
      loadSubscribers();
    } catch (err) {
      showToast(err.message);
    }
  });
}

const subSearch = document.getElementById("sub-search");
const subFilter = document.getElementById("sub-status-filter");
if (subSearch) subSearch.addEventListener("input", loadSubscribers);
if (subFilter) subFilter.addEventListener("change", loadSubscribers);

// Settings
const providerSelect = document.getElementById("set-provider");
function toggleProviderFields() {
  if (!providerSelect) return;
  const isBrevo = providerSelect.value === "brevo_api";
  document.getElementById("smtp-fields").classList.toggle("hidden", isBrevo);
  document.getElementById("brevo-fields").classList.toggle("hidden", !isBrevo);
}
if (providerSelect) providerSelect.addEventListener("change", toggleProviderFields);

async function loadSettings() {
  if (!providerSelect) return;
  try {
    const s = await api("/api/settings");
    providerSelect.value = s.provider || "smtp";
    document.getElementById("set-smtp-host").value = s.smtp_host || "";
    document.getElementById("set-smtp-port").value = s.smtp_port || 587;
    document.getElementById("set-smtp-security").value = s.smtp_security || "tls";
    document.getElementById("set-smtp-user").value = s.smtp_user || "";
    document.getElementById("set-smtp-password").value = s.smtp_password || "";
    document.getElementById("set-brevo-key").value = s.brevo_api_key || "";
    document.getElementById("set-from-name").value = s.from_name || "";
    document.getElementById("set-from-email").value = s.from_email || "";
    document.getElementById("set-reply-to").value = s.reply_to || "";
    document.getElementById("set-daily-limit").value = s.daily_limit ?? 80;
    document.getElementById("set-min-interval").value = s.min_interval_seconds ?? 300;
    document.getElementById("set-batch-size").value = s.batch_size ?? 3;
    document.getElementById("set-window-start").value = s.send_window_start ?? 8;
    document.getElementById("set-window-end").value = s.send_window_end ?? 22;
    document.getElementById("set-tz-offset").value = s.timezone_offset_minutes ?? -180;
    document.getElementById("set-public-url").value = s.public_base_url || "";
    toggleProviderFields();
  } catch (err) {
    showToast(err.message);
  }
}

const settingsForm = document.getElementById("settings-form");
if (settingsForm) {
  settingsForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const payload = {
      provider: providerSelect.value,
      smtp_host: document.getElementById("set-smtp-host").value,
      smtp_port: parseInt(document.getElementById("set-smtp-port").value || "587", 10),
      smtp_security: document.getElementById("set-smtp-security").value,
      smtp_user: document.getElementById("set-smtp-user").value,
      smtp_password: document.getElementById("set-smtp-password").value,
      brevo_api_key: document.getElementById("set-brevo-key").value,
      from_name: document.getElementById("set-from-name").value,
      from_email: document.getElementById("set-from-email").value,
      reply_to: document.getElementById("set-reply-to").value,
      daily_limit: parseInt(document.getElementById("set-daily-limit").value || "80", 10),
      min_interval_seconds: parseInt(document.getElementById("set-min-interval").value || "300", 10),
      batch_size: parseInt(document.getElementById("set-batch-size").value || "3", 10),
      send_window_start: parseInt(document.getElementById("set-window-start").value || "8", 10),
      send_window_end: parseInt(document.getElementById("set-window-end").value || "22", 10),
      timezone_offset_minutes: parseInt(document.getElementById("set-tz-offset").value || "-180", 10),
      public_base_url: document.getElementById("set-public-url").value,
    };
    try {
      await api("/api/settings", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      showToast("Configuración guardada");
    } catch (err) {
      showToast(err.message);
    }
  });
}

const testEmailForm = document.getElementById("test-email-form");
if (testEmailForm) {
  testEmailForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const res = await api("/api/settings/test-email", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ to_email: document.getElementById("test-to-email").value }),
      });
      showToast(res.message || "Correo de prueba enviado");
    } catch (err) {
      showToast(err.message);
    }
  });
}

// Initial load
loadDashboard();
updatePreview();
