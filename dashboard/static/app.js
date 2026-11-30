/* Real-time AJAX controller for the Autonomous AI Job Application Dashboard */

let trendChartInstance = null;
let portalChartInstance = null;

const VIEW_TITLES = {
  overview: "Overview",
  jobs: "Jobs Table",
  emails: "Emails & HR Drip",
  report: "Daily HTML Summary Report",
  logs: "Live Pipeline Logs",
};

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function statusBadge(status) {
  const safe = escapeHtml(status || "new");
  return `<span class="badge badge-${safe}">${safe.replace("_", " ")}</span>`;
}

function initTheme() {
  const saved = localStorage.getItem("job_agent_theme") || "light";
  document.documentElement.setAttribute("data-theme", saved);
  document.getElementById("themeToggle").addEventListener("click", () => {
    const current = document.documentElement.getAttribute("data-theme");
    const next = current === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    localStorage.setItem("job_agent_theme", next);
  });
}

function initNavigation() {
  document.querySelectorAll(".nav-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = btn.dataset.view;
      document.querySelectorAll(".nav-btn").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".view").forEach((v) => v.classList.remove("active"));
      btn.classList.add("active");
      document.getElementById(`view-${target}`).classList.add("active");
      document.getElementById("viewTitle").textContent = VIEW_TITLES[target] || "Dashboard";

      if (target === "jobs") loadJobs();
      if (target === "emails") loadEmails();
      if (target === "report") loadReport();
      if (target === "logs") loadLogs();
    });
  });
}

async function loadOverview() {
  const [ovRes, trRes] = await Promise.all([fetch("/api/overview"), fetch("/api/trends?days=7")]);
  const ovData = await ovRes.json();
  const trData = await trRes.json();

  const today = ovData.metrics.today;
  const all = ovData.metrics.all_time;

  document.getElementById("kpiScraped").textContent = `${today.total_scraped} / ${all.total_scraped}`;
  document.getElementById("kpiApplied").textContent = `${today.total_applied} / ${all.total_applied}`;
  document.getElementById("kpiEmailed").textContent = `${today.total_emailed} / ${all.total_emailed}`;
  document.getElementById("kpiSuccessRate").textContent = `${all.success_rate}%`;

  const memList = document.getElementById("memoryList");
  if (!ovData.memories || ovData.memories.length === 0) {
    memList.innerHTML = `<li class="muted">No session memories yet. Click "Run Dry-Run Demo" to populate.</li>`;
  } else {
    memList.innerHTML = ovData.memories
      .map((m) => `<li><strong>[${escapeHtml(m.run_date)}]</strong> ${escapeHtml(m.summary)}</li>`)
      .join("");
  }

  renderCharts(trData.days || [], ovData.metrics.portal_counts || {});
}

function renderCharts(days, portalCounts) {
  if (typeof Chart === "undefined") return;

  const labels = days.map((d) => d.date.slice(5));
  const scraped = days.map((d) => d.total_scraped);
  const applied = days.map((d) => d.total_applied);
  const emailed = days.map((d) => d.total_emailed);

  const trendCtx = document.getElementById("trendChart").getContext("2d");
  if (trendChartInstance) trendChartInstance.destroy();
  trendChartInstance = new Chart(trendCtx, {
    type: "bar",
    data: {
      labels: labels.length ? labels : ["Today"],
      datasets: [
        { label: "Scraped", data: scraped.length ? scraped : [0], backgroundColor: "#94a3b8" },
        { label: "Applied", data: applied.length ? applied : [0], backgroundColor: "#10b981" },
        { label: "Emailed", data: emailed.length ? emailed : [0], backgroundColor: "#4f46e5" },
      ],
    },
    options: { responsive: true, scales: { y: { beginAtZero: true } } },
  });

  const portalLabels = Object.keys(portalCounts);
  const portalValues = Object.values(portalCounts);
  const portalCtx = document.getElementById("portalChart").getContext("2d");
  if (portalChartInstance) portalChartInstance.destroy();
  portalChartInstance = new Chart(portalCtx, {
    type: "doughnut",
    data: {
      labels: portalLabels.length ? portalLabels : ["No data"],
      datasets: [
        {
          data: portalValues.length ? portalValues : [1],
          backgroundColor: ["#4f46e5", "#10b981", "#0284c7", "#f59e0b", "#ec4899"],
        },
      ],
    },
    options: { responsive: true },
  });
}

async function loadJobs() {
  const search = encodeURIComponent(document.getElementById("jobSearch").value || "");
  const status = encodeURIComponent(document.getElementById("jobStatusFilter").value || "all");
  const portal = encodeURIComponent(document.getElementById("jobPortalFilter").value || "all");
  const res = await fetch(`/api/jobs?search=${search}&status=${status}&portal=${portal}`);
  const data = await res.json();
  const tbody = document.getElementById("jobsTableBody");

  if (!data.jobs || data.jobs.length === 0) {
    tbody.innerHTML = `<tr><td colspan="7" class="muted">No matching job listings found.</td></tr>`;
    return;
  }

  tbody.innerHTML = data.jobs
    .map(
      (j) => `
      <tr>
        <td><a href="${escapeHtml(j.job_url)}" target="_blank" rel="noopener">${escapeHtml(j.job_title)}</a></td>
        <td>${escapeHtml(j.company)}</td>
        <td>${escapeHtml(j.portal)}</td>
        <td><span class="score-pill">${Number(j.relevance_score || 0).toFixed(1)}</span></td>
        <td>${statusBadge(j.status)}</td>
        <td>${escapeHtml(j.applied_date || "—")}</td>
        <td class="muted">${escapeHtml(j.notes || "")}</td>
      </tr>`
    )
    .join("");
}

async function loadEmails() {
  const res = await fetch("/api/emails");
  const data = await res.json();

  const coldBody = document.getElementById("coldEmailsBody");
  coldBody.innerHTML = data.cold_emails.length
    ? data.cold_emails
        .map(
          (e) => `
          <tr>
            <td>${escapeHtml(e.company)}</td>
            <td>${escapeHtml(e.job_title)}</td>
            <td>${escapeHtml(e.hr_email || "—")}</td>
            <td>${escapeHtml(e.applied_date || "—")}</td>
            <td class="muted">${escapeHtml(e.notes || "")}</td>
          </tr>`
        )
        .join("")
    : `<tr><td colspan="5" class="muted">No job cold emails sent yet.</td></tr>`;

  const dripBody = document.getElementById("dripTableBody");
  dripBody.innerHTML = data.drip_contacts.length
    ? data.drip_contacts
        .map(
          (d) => `
          <tr>
            <td>${escapeHtml(d.name || "—")}</td>
            <td>${escapeHtml(d.email)}</td>
            <td>${escapeHtml(d.company || "—")}</td>
            <td>${escapeHtml(d.designation || "—")}</td>
            <td>${statusBadge(d.status)}</td>
            <td>${escapeHtml(d.sent_date || "—")}</td>
          </tr>`
        )
        .join("")
    : `<tr><td colspan="6" class="muted">No HR drip contacts synced yet.</td></tr>`;

  const repBody = document.getElementById("repliesTableBody");
  repBody.innerHTML = data.replies.length
    ? data.replies
        .map(
          (r) => `
          <tr>
            <td>${escapeHtml(r.sender)}</td>
            <td>${escapeHtml(r.subject)}</td>
            <td>${statusBadge(r.classification)}</td>
            <td>${escapeHtml(r.received_at || "—")}</td>
          </tr>`
        )
        .join("")
    : `<tr><td colspan="4" class="muted">No IMAP recruiter replies recorded yet.</td></tr>`;
}

async function loadReport() {
  const res = await fetch("/api/report");
  const data = await res.json();
  document.getElementById("reportFrame").srcdoc = data.html;
}

async function loadLogs() {
  const res = await fetch("/api/logs?limit=250");
  const data = await res.json();
  document.getElementById("logsContainer").textContent = (data.lines || []).join("\n");
}

async function refreshAll() {
  await Promise.all([loadOverview(), loadJobs(), loadEmails(), loadReport(), loadLogs()]);
}

async function triggerDemoRun() {
  const btn = document.getElementById("runDemoBtn");
  const badge = document.getElementById("runStatusBadge");
  btn.disabled = true;
  badge.className = "badge badge-running";
  badge.textContent = "Running...";
  try {
    const res = await fetch("/api/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ dry_run: true, demo_mode: true }),
    });
    await res.json();
    await refreshAll();
    badge.className = "badge badge-applied";
    badge.textContent = "Completed";
  } catch (err) {
    badge.className = "badge badge-failed";
    badge.textContent = "Error";
  } finally {
    btn.disabled = false;
  }
}

document.addEventListener("DOMContentLoaded", () => {
  initTheme();
  initNavigation();
  document.getElementById("refreshAllBtn").addEventListener("click", refreshAll);
  document.getElementById("runDemoBtn").addEventListener("click", triggerDemoRun);
  document.getElementById("jobSearch").addEventListener("input", loadJobs);
  document.getElementById("jobStatusFilter").addEventListener("change", loadJobs);
  document.getElementById("jobPortalFilter").addEventListener("change", loadJobs);
  refreshAll();
});
