const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

async function api(path, options = {}) {
  const res = await fetch(path, options);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const detail = data.detail || data.message || res.statusText;
    throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  return data;
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;");
}

function setStatus(el, message, ok = true) {
  if (!el) return;
  el.className = ok ? "status ok" : "status error";
  el.textContent = message;
}

function pretty(content) {
  try {
    return JSON.stringify(JSON.parse(content), null, 2);
  } catch {
    return content;
  }
}

$$(".tab").forEach((btn) => {
  btn.addEventListener("click", () => {
    $$(".tab").forEach((b) => b.classList.remove("active"));
    $$(".panel").forEach((p) => p.classList.remove("active"));
    btn.classList.add("active");
    $(`#tab-${btn.dataset.tab}`).classList.add("active");
    if (btn.dataset.tab === "approvals") loadApprovals();
    if (btn.dataset.tab === "scheduler") loadSchedule();
    if (btn.dataset.tab === "documents") loadDocuments();
  });
});

async function loadTeacher() {
  const t = await api("/api/teacher");
  $("#teacher-line").textContent = `${t.name} · ${t.subject}`;
  const pill = $("#ai-pill");
  if (t.ai.configured) {
    pill.textContent = `Live AI · ${t.ai.provider} · ${t.ai.provider === "openai" ? t.ai.openai_model : t.ai.anthropic_model}`;
    pill.className = "ai-pill on";
  } else {
    pill.textContent = "AI offline · add OPENAI_API_KEY to .env";
    pill.className = "ai-pill off";
  }
}

async function loadBriefing() {
  const data = await api("/api/briefing");
  $("#brief-date").textContent = data.date;
  $("#narrative").textContent = data.narrative;
  $("#metrics").innerHTML = [
    ["Class size", data.class_size],
    ["At-risk", data.at_risk_count],
    ["Pending drafts", data.pending_approvals],
    ["Upcoming items", data.upcoming_items.length],
  ]
    .map(([label, value]) => `<div class="metric"><b>${value}</b><span>${label}</span></div>`)
    .join("");

  if (!data.at_risk_students.length) {
    $("#risk-table").innerHTML = "<p class='hint'>No flagged students yet. Upload a roster in Documents.</p>";
  } else {
    $("#risk-table").innerHTML = `
      <table>
        <thead><tr><th>Student</th><th>Grade</th><th>Attendance</th><th>Why flagged</th><th></th></tr></thead>
        <tbody>
          ${data.at_risk_students
            .map(
              (s) => `<tr>
                <td>${escapeHtml(s.name)}</td>
                <td class="flag">${s.numeric_grade.toFixed(1)} ${escapeHtml(s.letter_grade)}</td>
                <td>${s.attendance_pct.toFixed(1)}%</td>
                <td>${escapeHtml(s.flag_reasons)}</td>
                <td><button class="btn ghost" data-email="${s.id}">Draft parent email</button></td>
              </tr>`
            )
            .join("")}
        </tbody>
      </table>`;
    $$("#risk-table [data-email]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        btn.disabled = true;
        try {
          await api("/api/parent-email/draft", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ student_id: Number(btn.dataset.email), concern: "at-risk progress" }),
          });
          setStatus($("#narrative"), "Parent email parked in Approval Center. Nothing was sent.", true);
          loadApprovals();
        } catch (err) {
          alert(err.message);
        } finally {
          btn.disabled = false;
        }
      });
    });
  }

  if (!data.upcoming_items.length) {
    $("#upcoming").innerHTML = "<p class='hint'>Nothing scheduled yet.</p>";
  } else {
    $("#upcoming").innerHTML = `<ul>${data.upcoming_items
      .map((i) => `<li><strong>${escapeHtml(i.date)}</strong> · ${escapeHtml(i.type)} · ${escapeHtml(i.topic)} (${escapeHtml(i.status)})</li>`)
      .join("")}</ul>`;
  }
}

async function loadDocuments() {
  const docs = await api("/api/documents");
  if (!docs.length) {
    $("#doc-list").innerHTML = "<p class='hint'>No documents yet.</p>";
    return;
  }
  $("#doc-list").innerHTML = `<table>
    <thead><tr><th>File</th><th>Category</th><th>Pages</th><th>Characters</th></tr></thead>
    <tbody>${docs
      .map(
        (d) => `<tr><td>${escapeHtml(d.name)}</td><td>${escapeHtml(d.category)}</td><td>${d.pages}</td><td>${d.characters}</td></tr>`
      )
      .join("")}</tbody></table>`;
}
async function clearDocuments() {
  if (!confirm("Are you sure you want to clear all indexed files?")) return;
  try {
    await api("/api/documents", { method: "DELETE" });
    loadDocuments();
  } catch (err) {
    alert(err.message);
  }
}

$("#doc-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const file = e.target.file.files[0];
  if (!file) return;
  const body = new FormData();
  body.append("file", file);
  body.append("category", "curriculum");
  const btn = e.target.querySelector("button");
  btn.disabled = true;
  try {
    const result = await api("/api/documents/upload", { method: "POST", body });
    setStatus($("#doc-status"), `Indexed ${result.name}: ${result.chunks} chunks, ${result.characters} characters.`);
    loadDocuments();
  } catch (err) {
    setStatus($("#doc-status"), err.message, false);
  } finally {
    btn.disabled = false;
  }
});

$("#roster-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const file = e.target.file.files[0];
  const body = new FormData();
  body.append("file", file);
  const btn = e.target.querySelector("button");
  btn.disabled = true;
  try {
    const result = await api("/api/roster/upload", { method: "POST", body });
    setStatus(
      $("#roster-status"),
      `Parsed ${result.parsed} students. Flagged ${result.flagged} (grade < ${result.thresholds.grade_below}% or attendance < ${result.thresholds.attendance_below}%).`
    );
    loadBriefing();
  } catch (err) {
    setStatus($("#roster-status"), err.message, false);
  } finally {
    btn.disabled = false;
  }
});

$("#search-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const q = $("#search-q").value.trim();
  if (!q) return;
  try {
    const hits = await api(`/api/documents/search?q=${encodeURIComponent(q)}`);
    if (!hits.length) {
      $("#search-results").innerHTML = "<p class='hint'>No matches in the index.</p>";
      return;
    }
    $("#search-results").innerHTML = hits
      .map(
        (h) => `<article class="card"><strong>${escapeHtml(h.filename)}</strong><p>${escapeHtml(h.excerpt)}</p></article>`
      )
      .join("");
  } catch (err) {
    $("#search-results").innerHTML = `<p class="error">${escapeHtml(err.message)}</p>`;
  }
});

$("#chat-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const input = $("#chat-input");
  const message = input.value.trim();
  if (!message) return;
  const log = $("#chat-log");
  log.insertAdjacentHTML("beforeend", `<p class="bubble user">${escapeHtml(message)}</p>`);
  input.value = "";
  const btn = e.target.querySelector("button");
  btn.disabled = true;
  try {
    const data = await api("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message }),
    });
    const sources = (data.sources || []).map((s) => s.filename).join(", ");
    log.insertAdjacentHTML(
      "beforeend",
      `<div class="bubble assistant">${escapeHtml(data.reply)}${sources ? `<div class="sources">Sources: ${escapeHtml(sources)}</div>` : ""}</div>`
    );
    log.scrollTop = log.scrollHeight;
  } catch (err) {
    log.insertAdjacentHTML("beforeend", `<p class="error">${escapeHtml(err.message)}</p>`);
  } finally {
    btn.disabled = false;
  }
});

$("#schedule-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const form = new FormData(e.target);
  const btn = e.target.querySelector("button");
  btn.disabled = true;
  setStatus($("#schedule-status"), "Calling live AI and writing a draft…");
  try {
    const data = await api("/api/schedule", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        item_date: form.get("item_date"),
        topic: form.get("topic"),
        item_type: form.get("item_type"),
      }),
    });
    setStatus($("#schedule-status"), `Draft ${data.scheduled.type} created and sent to Approval Center (#${data.approval.id}).`);
    loadSchedule();
  } catch (err) {
    setStatus($("#schedule-status"), err.message, false);
  } finally {
    btn.disabled = false;
  }
});

$("#lesson-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const form = new FormData(e.target);
  const btn = e.target.querySelector("button");
  btn.disabled = true;
  try {
    const data = await api("/api/lessons/generate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        topic: form.get("topic"),
        duration_minutes: Number(form.get("duration_minutes")),
        class_period: form.get("class_period"),
      }),
    });
    setStatus($("#lesson-status"), `Lesson parked as draft #${data.approval.id}.`);
  } catch (err) {
    setStatus($("#lesson-status"), err.message, false);
  } finally {
    btn.disabled = false;
  }
});

async function loadSchedule() {
  const items = await api("/api/schedule");
  if (!items.length) {
    $("#schedule-list").innerHTML = "<p class='hint'>No scheduled items yet.</p>";
    return;
  }
  $("#schedule-list").innerHTML = items
    .map(
      (s) => `<div class="approval">
        <span class="badge ${escapeHtml(s.status)}">${escapeHtml(s.status)}</span>
        <strong>${escapeHtml(s.date)}</strong> · ${escapeHtml(s.type)} · ${escapeHtml(s.topic)}
        <pre>${escapeHtml(pretty(s.content).slice(0, 1800))}</pre>
      </div>`
    )
    .join("");
}

let approvalFilter = "draft";
$$("[data-filter]").forEach((btn) => {
  btn.addEventListener("click", () => {
    approvalFilter = btn.dataset.filter;
    loadApprovals();
  });
});

async function loadApprovals() {
  const q = approvalFilter ? `?status=${encodeURIComponent(approvalFilter)}` : "";
  const items = await api(`/api/approvals${q}`);
  if (!items.length) {
    $("#approval-list").innerHTML = "<p class='hint'>Nothing in this queue.</p>";
    return;
  }
  $("#approval-list").innerHTML = items
    .map(
      (a) => `<article class="approval" data-id="${a.id}">
        <p><span class="badge ${escapeHtml(a.status)}">${escapeHtml(a.status)}</span>
        <span class="badge">${escapeHtml(a.item_type)}</span>
        <strong>${escapeHtml(a.title)}</strong></p>
        <p class="hint">${escapeHtml(a.created_at || "")}</p>
        <pre>${escapeHtml(pretty(a.content))}</pre>
        ${
          a.status === "draft"
            ? `<div class="row">
                <button class="btn" data-act="approve">Approve for classroom use</button>
                <button class="btn ghost" data-act="reject">Reject</button>
              </div>`
            : `<p class="hint">${escapeHtml(a.teacher_note || "Reviewed. EduAgent did not send email or edit grades.")}</p>`
        }
      </article>`
    )
    .join("");

  $$("#approval-list [data-act]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const id = btn.closest(".approval").dataset.id;
      const act = btn.dataset.act;
      btn.disabled = true;
      try {
        await api(`/api/approvals/${id}/${act}`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ note: act === "approve" ? "Approved by Ms. Sarah Ahmed. Not sent automatically." : "Rejected." }),
        });
        loadApprovals();
        loadBriefing();
      } catch (err) {
        alert(err.message);
      }
    });
  });
}
async function clearDocuments() {
  if (!confirm("Are you sure you want to clear all indexed files?")) return;
  try {
    await api("/api/documents", { method: "DELETE" });
    loadDocuments();
  } catch (err) {
    alert(err.message);
  }
}

$("#refresh-briefing").addEventListener("click", () => loadBriefing());
async function clearDocuments() {
  if (!confirm("Are you sure you want to clear all indexed files?")) return;
  try {
    await api("/api/documents", { method: "DELETE" });
    loadDocuments();
  } catch (err) {
    alert(err.message);
  }
}
(async function init() {
  const dateInput = $("[name=item_date]");
  if (dateInput) dateInput.value = new Date().toISOString().slice(0, 10);
  try {
    await loadTeacher();
    await loadBriefing();
    await loadDocuments();
    
    // Hook up the clear button here
    const clearBtn = $("#clear-docs-btn");
    if (clearBtn) clearBtn.addEventListener("click", clearDocuments);
  } catch (err) {
    $("#narrative").textContent = err.message;
  }
})();
