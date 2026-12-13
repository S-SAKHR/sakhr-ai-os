const el = (id) => document.getElementById(id);

let latestSummary = null;
let selectedProjectId = "";
let activeInspectorTab = "characters";

function escapeHtml(text) {
  return String(text ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function showToast(message, type = "info") {
  const container = el("toastContainer");
  const node = document.createElement("div");
  node.className = `toast ${type}`;
  node.innerHTML = `
    <span>${escapeHtml(message)}</span>
    <button class="toast-close" type="button" aria-label="Dismiss">&times;</button>
  `;
  node.querySelector(".toast-close").addEventListener("click", () => node.remove());
  container.appendChild(node);
  setTimeout(() => {
    if (node.parentNode) node.remove();
  }, 6000);
}

async function withButtonLoading(btn, label, fn) {
  if (!btn) return fn();
  const prevHtml = btn.innerHTML;
  btn.disabled = true;
  btn.innerHTML = `<span class="spinner" aria-hidden="true"></span><span>${escapeHtml(label)}</span>`;
  try {
    return await fn();
  } finally {
    btn.disabled = false;
    btn.innerHTML = prevHtml;
  }
}

async function fetchJson(url, options = {}) {
  const resp = await fetch(url, options);
  const text = await resp.text();
  let data = {};
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = { detail: text };
    }
  }
  if (!resp.ok) {
    throw new Error(data.detail || `HTTP ${resp.status}`);
  }
  return data;
}

function getOperatorId() {
  const val = (el("operatorIdInput")?.value || "").trim();
  return val.length >= 2 ? val : "studio_operator";
}

function getDurationSeconds() {
  const raw = Number(el("durationValueInput").value || 24);
  const unit = el("durationUnitSelect").value;
  const secs = unit === "minutes" ? Math.round(raw * 60) : Math.round(raw);
  return Math.max(15, Math.min(3600, secs));
}

function buildMoviePayload() {
  const title = el("movieTitleInput").value.trim();
  const prompt = el("moviePromptInput").value.trim();
  if (title.length < 2) {
    throw new Error("Movie Title must be at least 2 characters.");
  }
  if (prompt.length < 10) {
    throw new Error("Sci-Fi Prompt/Brief must be at least 10 characters.");
  }
  return {
    project_title: title,
    prompt,
    target_format: el("targetFormatSelect").value,
    target_duration_seconds: getDurationSeconds(),
  };
}

async function generateBlueprint(btn) {
  await withButtonLoading(btn, "Generating Blueprint…", async () => {
    try {
      const base = buildMoviePayload();
      const res = await fetchJson("/api/v1/creative/blueprints", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(base),
      });
      selectedProjectId = res.scene_database.manifest.project_id;
      showToast(
        `Blueprint generated: ${res.scene_database.manifest.title} (${res.scene_database.scenes.length} scenes)`,
        "ok"
      );
      await refresh(false);
    } catch (err) {
      showToast(`Blueprint failed: ${err.message}`, "error");
    }
  });
}

async function produceFullBundle(btn) {
  await withButtonLoading(btn, "Producing Video Bundle…", async () => {
    try {
      const base = buildMoviePayload();
      const commercialRequired = Boolean(el("commercialRequiredToggle").checked);
      const idempotencyKey = `console-${Date.now()}-${Math.random().toString(16).slice(2, 10)}`;
      const res = await fetchJson("/api/v1/production/bundles", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ...base,
          idempotency_key: idempotencyKey,
          commercial_required: commercialRequired,
          requested_by: getOperatorId(),
          require_human_approval: true,
        }),
      });
      if (res.project_id) selectedProjectId = res.project_id;
      const type = res.state === "FAILED" ? "error" : "ok";
      showToast(
        res.state === "FAILED"
          ? `Bundle ${res.bundle_job_id} failed: ${res.error_message || "QA error"}`
          : `Bundle ${res.bundle_job_id} staged (${res.state}, QA passed=${res.qa_passed})`,
        type
      );
      await refresh(false);
    } catch (err) {
      showToast(`Bundle production failed: ${err.message}`, "error");
    }
  });
}

async function submitApproval(approveUrl, approved, btn) {
  await withButtonLoading(btn, approved ? "Approving…" : "Rejecting…", async () => {
    try {
      const reviewer = getOperatorId();
      const res = await fetchJson(approveUrl, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          approved,
          reviewer,
          decision_notes: approved ? "Approved via Studio Console" : "Rejected via Studio Console",
        }),
      });
      showToast(
        `${approved ? "Approved" : "Rejected"} (${res.state || res.status || "done"}) by ${reviewer}`,
        approved ? "ok" : "info"
      );
      await refresh(false);
    } catch (err) {
      showToast(`Approval action failed: ${err.message}`, "error");
    }
  });
}

function renderApprovals(queue) {
  const root = el("approvalQueue");
  if (!queue.length) {
    root.innerHTML = `<div class="meta">No pending jobs or bundles awaiting approval.</div>`;
    return;
  }
  root.innerHTML = queue
    .map(
      (item, idx) => `
      <div class="item">
        <div class="row">
          <strong>[${escapeHtml(item.kind.toUpperCase())}] ${escapeHtml(item.target_id)}</strong>
          <span class="pill warn">${escapeHtml(item.stage)}</span>
        </div>
        <div class="meta">${escapeHtml(item.approval.requested_action)}</div>
        <div class="actions">
          <button class="btn btn-approve btn-sm" data-idx="${idx}" data-approve="true" type="button">Approve</button>
          <button class="btn btn-reject btn-sm" data-idx="${idx}" data-approve="false" type="button">Reject</button>
        </div>
      </div>`
    )
    .join("");

  root.querySelectorAll("button[data-idx]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const entry = queue[Number(btn.dataset.idx)];
      submitApproval(entry.approve_url, btn.dataset.approve === "true", btn);
    });
  });
}

function renderProjectInspector(projects) {
  const box = el("projectInspector");
  const project = projects.find((p) => p.project_id === selectedProjectId) || projects[0];
  if (!project) {
    box.innerHTML = `<div class="meta">No project selected. Generate a blueprint or produce a bundle to inspect continuity.</div>`;
    return;
  }
  selectedProjectId = project.project_id;

  const tabs = [
    { id: "characters", label: `Characters (${project.characters.length})` },
    { id: "environments", label: `Environments (${project.environments.length})` },
    { id: "scenes", label: `Scenes & Shots (${project.scenes.length})` },
    { id: "continuity", label: `Continuity Refs (${project.continuity_anchors.length})` },
  ];

  let tabBody = "";
  if (activeInspectorTab === "characters") {
    tabBody = project.characters
      .map(
        (c) => `
        <div class="item">
          <div class="row"><strong>${escapeHtml(c.name)}</strong><span class="pill ok">${escapeHtml(c.role)} • ${escapeHtml(c.archetype)}</span></div>
          <div class="meta">ID: ${escapeHtml(c.character_id)} • Voice: ${escapeHtml(c.voice_profile)}</div>
          <div class="meta">${escapeHtml(c.visual_description)}</div>
        </div>`
      )
      .join("");
  } else if (activeInspectorTab === "environments") {
    tabBody = project.environments
      .map(
        (e) => `
        <div class="item">
          <div class="row"><strong>${escapeHtml(e.name)}</strong><span class="pill">${escapeHtml(e.setting_type)}</span></div>
          <div class="meta">ID: ${escapeHtml(e.environment_id)} • Era: ${escapeHtml(e.era_or_tech_level)} • Lighting: ${escapeHtml(e.lighting_palette)}</div>
          <div class="meta">${escapeHtml(e.atmosphere)}</div>
        </div>`
      )
      .join("");
  } else if (activeInspectorTab === "scenes") {
    tabBody = project.scenes
      .map(
        (s) => `
        <div class="item">
          <div class="row">
            <strong>Scene ${s.scene_number}: ${escapeHtml(s.title)}</strong>
            <span class="pill ok">${s.shots.length} shots (${s.estimated_duration_seconds}s)</span>
          </div>
          <div class="meta">Env: ${escapeHtml(s.environment_id)} • Beat: ${escapeHtml(s.dramatic_beat)}</div>
          <div class="meta">${escapeHtml(s.summary)}</div>
          <div class="stack" style="margin-top:0.5rem;">
            ${s.shots
              .map(
                (sh) => `
                <div class="item">
                  <div class="row">
                    <strong>Shot ${sh.shot_number} (${escapeHtml(sh.shot_type)})</strong>
                    <span class="meta">${sh.duration_seconds}s • ${escapeHtml(sh.camera_movement)}</span>
                  </div>
                  <div class="meta">${escapeHtml(sh.visual_prompt)}</div>
                  ${sh.dialogue_or_narration ? `<div class="meta">Dialogue: "${escapeHtml(sh.dialogue_or_narration)}"</div>` : ""}
                </div>`
              )
              .join("")}
          </div>
        </div>`
      )
      .join("");
  } else {
    const refs = project.continuity_refs || {};
    const charBibles = refs.character_bibles || [];
    const envBibles = refs.environment_bibles || [];
    tabBody = `
      <div class="item">
        <strong>Bibles: ${charBibles.length} character refs • ${envBibles.length} environment refs</strong>
        <div class="meta">${charBibles.map((b) => `${b.entity_id}: ${b.canonical_prompt}`).join(" | ")}</div>
      </div>
      ${project.continuity_anchors
        .map(
          (a) => `
          <div class="item">
            <div class="row">
              <strong>#${a.global_index + 1} ${escapeHtml(a.shot_id)}</strong>
              <span class="meta">Env: ${escapeHtml(a.environment_id)}</span>
            </div>
            <div class="meta">Prev frame: ${escapeHtml(a.prev_shot_last_frame || "none")} • Next frame: ${escapeHtml(a.expected_last_frame_path)}</div>
            <div class="meta">${escapeHtml(a.canonical_environment_ref?.canonical_prompt || "")}</div>
          </div>`
        )
        .join("")}`;
  }

  box.innerHTML = `
    <div class="row">
      <strong>Inspector: ${escapeHtml(project.title)}</strong>
      <span class="meta">${escapeHtml(project.project_id)}</span>
    </div>
    ${project.research ? `<div class="meta" style="margin-top:0.25rem;">Premise: ${escapeHtml(project.research.core_premise)}</div>` : ""}
    <div class="tabs">
      ${tabs
        .map(
          (t) =>
            `<button class="tab-btn ${t.id === activeInspectorTab ? "active" : ""}" data-tab="${t.id}" type="button">${escapeHtml(t.label)}</button>`
        )
        .join("")}
    </div>
    <div class="stack">${tabBody || '<div class="meta">No items in this section.</div>'}</div>
  `;

  box.querySelectorAll("button[data-tab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      activeInspectorTab = btn.dataset.tab;
      renderProjectInspector(projects);
    });
  });
}

function renderProjects(projects) {
  const root = el("projectsList");
  if (!projects.length) {
    root.innerHTML = `<div class="meta">No projects persisted yet.</div>`;
    renderProjectInspector([]);
    return;
  }
  if (!selectedProjectId || !projects.some((p) => p.project_id === selectedProjectId)) {
    selectedProjectId = projects[0].project_id;
  }
  root.innerHTML = projects
    .map(
      (p) => `
      <div class="item clickable ${p.project_id === selectedProjectId ? "active" : ""}" data-project-id="${escapeHtml(p.project_id)}" tabindex="0" role="button">
        <div class="row">
          <strong>${escapeHtml(p.title)}</strong>
          <span class="pill ok">${p.scenes.length} scenes • ${p.continuity_anchors.length} anchors</span>
        </div>
        <div class="meta">${escapeHtml(p.project_id)} • ${escapeHtml(p.target_format)} (${p.target_duration_seconds}s)</div>
        <div class="meta">${escapeHtml(p.logline)}</div>
      </div>`
    )
    .join("");

  root.querySelectorAll("[data-project-id]").forEach((card) => {
    const select = () => {
      selectedProjectId = card.dataset.projectId;
      renderProjects(projects);
    };
    card.addEventListener("click", select);
    card.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter" || ev.key === " ") {
        ev.preventDefault();
        select();
      }
    });
  });

  renderProjectInspector(projects);
}

async function toggleSrtViewer(assetId, containerId, btn) {
  const box = el(containerId);
  if (!box) return;
  if (!box.hidden) {
    box.hidden = true;
    return;
  }
  await withButtonLoading(btn, "Loading SRT…", async () => {
    try {
      const resp = await fetch(`/api/v1/assets/${encodeURIComponent(assetId)}/content`);
      if (!resp.ok) {
        const err = await resp.json().catch(() => ({}));
        throw new Error(err.detail || `HTTP ${resp.status}`);
      }
      box.textContent = await resp.text();
      box.hidden = false;
      showToast("Loaded SRT subtitles.", "ok");
    } catch (err) {
      showToast(`Failed to load SRT: ${err.message}`, "error");
    }
  });
}

async function exportWorkerPacket(bundleJobId, btn) {
  await withButtonLoading(btn, "Exporting Packet…", async () => {
    try {
      const res = await fetchJson(
        `/api/v1/production/bundles/${encodeURIComponent(bundleJobId)}/worker-packet`,
        { method: "POST" }
      );
      const blob = new Blob([JSON.stringify(res.packet, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = `${res.packet.packet_id}.worker_packet.json`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
      showToast(
        `Exported GPU packet ${res.packet.packet_id} (${res.packet.tasks.length} tasks) -> ${res.output_path}`,
        "ok"
      );
    } catch (err) {
      showToast(`Worker packet export failed: ${err.message}`, "error");
    }
  });
}

function renderBundles(bundles) {
  const root = el("bundlesList");
  if (!bundles.length) {
    root.innerHTML = `<div class="meta">No production bundles run yet.</div>`;
    return;
  }
  root.innerHTML = bundles
    .map((b, idx) => {
      const cls = b.state === "COMPLETED" ? "ok" : b.state === "FAILED" ? "danger" : "warn";
      const videoUrl = b.video_asset ? `/api/v1/assets/${encodeURIComponent(b.video_asset.asset_id)}/content` : "";
      const thumbUrl = b.thumbnail_asset ? `/api/v1/assets/${encodeURIComponent(b.thumbnail_asset.asset_id)}/content` : "";
      const srtId = `srt-box-${idx}`;
      return `
      <div class="item">
        <div class="row">
          <strong>${escapeHtml(b.bundle_job_id)}</strong>
          <span class="pill ${cls}">${escapeHtml(b.state)}</span>
        </div>
        <div class="meta">Project: ${escapeHtml(b.project_id || "pending")} • Shots: ${b.shot_progress.completed_shots}/${b.shot_progress.total_shots} • QA passed: ${Boolean(b.qa_passed)}</div>
        ${b.error_message ? `<div class="meta" style="color:var(--danger);">${escapeHtml(b.error_message)}</div>` : ""}
        <div class="media-wrap">
          ${
            videoUrl
              ? `<video class="video-player" controls preload="metadata" playsinline ${thumbUrl ? `poster="${thumbUrl}"` : ""}>
                   <source src="${videoUrl}" type="video/mp4" />
                 </video>`
              : ""
          }
          ${thumbUrl ? `<img class="thumb-preview" src="${thumbUrl}" alt="Thumbnail for ${escapeHtml(b.bundle_job_id)}" loading="lazy" />` : ""}
          <div class="actions">
            ${
              b.subtitle_asset
                ? `<button class="btn btn-sm" data-srt-asset="${escapeHtml(b.subtitle_asset.asset_id)}" data-srt-target="${srtId}" type="button">View SRT</button>`
                : ""
            }
            ${
              b.project_id
                ? `<button class="btn btn-primary btn-sm" data-worker-bundle="${escapeHtml(b.bundle_job_id)}" type="button">Export GPU Worker Packet</button>`
                : ""
            }
          </div>
          ${b.subtitle_asset ? `<pre id="${srtId}" class="srt-viewer" hidden></pre>` : ""}
        </div>
      </div>`;
    })
    .join("");

  root.querySelectorAll("button[data-srt-asset]").forEach((btn) => {
    btn.addEventListener("click", () => {
      toggleSrtViewer(btn.dataset.srtAsset, btn.dataset.srtTarget, btn);
    });
  });
  root.querySelectorAll("button[data-worker-bundle]").forEach((btn) => {
    btn.addEventListener("click", () => {
      exportWorkerPacket(btn.dataset.workerBundle, btn);
    });
  });
}

function renderModels(models, usageList) {
  const usageMap = {};
  for (const u of usageList) {
    usageMap[u.model_id] = (usageMap[u.model_id] || 0) + u.request_count;
  }
  el("modelsTable").innerHTML = models
    .map(
      (m) => `
      <tr>
        <td>${escapeHtml(m.model_id)}</td>
        <td>${escapeHtml(m.modality)}</td>
        <td>${escapeHtml(m.license)}</td>
        <td>${m.commercial_allowed ? "Yes" : "Blocked"}</td>
        <td>${m.vram_required_gb}</td>
        <td>${m.enabled_in_milestone_2 ? "Enabled" : "Disabled"}</td>
        <td>${usageMap[m.model_id] || 0}</td>
      </tr>`
    )
    .join("");
}

async function inspectEngFiles(btn) {
  await withButtonLoading(btn, "Scanning…", async () => {
    try {
      const relDir = (el("engDirInput").value || ".").trim() || ".";
      const res = await fetchJson(`/api/v1/console/eng/files?rel_dir=${encodeURIComponent(relDir)}`);
      const root = el("engFilesList");
      if (!res.files.length) {
        root.innerHTML = `<div class="meta">No allow-listed files found in '${escapeHtml(relDir)}'.</div>`;
      } else {
        root.innerHTML = res.files
          .map(
            (f) => `<button class="file-btn" data-eng-file="${escapeHtml(f)}" type="button">${escapeHtml(f)}</button>`
          )
          .join("");
        root.querySelectorAll("button[data-eng-file]").forEach((fileBtn) => {
          fileBtn.addEventListener("click", () => readEngFile(fileBtn.dataset.engFile, fileBtn));
        });
      }
      showToast(`Listed ${res.files.length} allow-listed files in '${relDir}'.`, "ok");
    } catch (err) {
      showToast(`Repo inspect failed: ${err.message}`, "error");
    }
  });
}

async function readEngFile(path, btn) {
  await withButtonLoading(btn, "Reading…", async () => {
    try {
      const res = await fetchJson(`/api/v1/console/eng/file?path=${encodeURIComponent(path)}`);
      el("engFileTitle").textContent = `Source Viewer: ${res.path}`;
      el("engFileViewer").textContent = res.content;
      showToast(`Loaded ${res.path}`, "ok");
    } catch (err) {
      showToast(`File read blocked/failed: ${err.message}`, "error");
    }
  });
}

async function decidePatchProposal(proposalId, approved, btn) {
  await withButtonLoading(btn, approved ? "Approving…" : "Rejecting…", async () => {
    try {
      const reviewer = getOperatorId();
      await fetchJson(`/api/v1/console/eng/proposals/${encodeURIComponent(proposalId)}/decide`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          approved,
          reviewer,
          decision_notes: approved ? "Approved via Studio Console" : "Rejected via Studio Console",
        }),
      });
      showToast(`Patch ${proposalId} ${approved ? "approved" : "rejected"} by ${reviewer}.`, "ok");
      await loadEngProposals(null);
    } catch (err) {
      showToast(`Patch decision failed: ${err.message}`, "error");
    }
  });
}

function renderPatchProposals(proposals) {
  const root = el("engProposalsList");
  if (!proposals.length) {
    root.innerHTML = `<div class="meta">No patch proposals recorded yet.</div>`;
    return;
  }
  root.innerHTML = proposals
    .map(
      (p) => `
      <div class="item">
        <div class="row">
          <strong>${escapeHtml(p.proposal_id)} → ${escapeHtml(p.target_path)}</strong>
          <span class="pill ${p.status === "APPLIED" || p.status === "APPROVED" ? "ok" : p.status === "REJECTED" ? "danger" : "warn"}">${escapeHtml(p.status)}</span>
        </div>
        <div class="meta">Risk: ${escapeHtml(p.risk_level)} • Hash: ${escapeHtml((p.proposal_hash || "").slice(0, 16))}…</div>
        <div class="meta">${escapeHtml(p.rationale)}</div>
        <pre class="code-viewer">${escapeHtml(p.unified_diff || "(no diff)")}</pre>
        ${
          p.status === "AWAITING_APPROVAL"
            ? `<div class="actions">
                <button class="btn btn-approve btn-sm" data-patch-id="${escapeHtml(p.proposal_id)}" data-patch-approve="true" type="button">Approve Patch</button>
                <button class="btn btn-reject btn-sm" data-patch-id="${escapeHtml(p.proposal_id)}" data-patch-approve="false" type="button">Reject Patch</button>
              </div>`
            : ""
        }
      </div>`
    )
    .join("");

  root.querySelectorAll("button[data-patch-id]").forEach((btn) => {
    btn.addEventListener("click", () => {
      decidePatchProposal(btn.dataset.patchId, btn.dataset.patchApprove === "true", btn);
    });
  });
}

async function loadEngProposals(btn) {
  await withButtonLoading(btn, "Loading…", async () => {
    try {
      const proposals = await fetchJson("/api/v1/console/eng/proposals");
      renderPatchProposals(proposals);
      if (btn) showToast(`Loaded ${proposals.length} patch proposals.`, "ok");
    } catch (err) {
      showToast(`Failed to load patch proposals: ${err.message}`, "error");
    }
  });
}

async function refresh(notify = false) {
  const btn = el("refreshBtn");
  const run = async () => {
    try {
      const data = await fetchJson("/api/v1/console/summary");
      latestSummary = data;
      renderApprovals(data.approval_queue || []);
      renderProjects(data.projects || []);
      renderBundles(data.bundles || []);
      renderModels(data.models || [], data.model_quota_usage || []);
      renderPatchProposals(data.patch_proposals || []);
      if (notify) {
        showToast(
          `Synced: ${(data.projects || []).length} projects, ${(data.bundles || []).length} bundles, ${(data.approval_queue || []).length} pending approvals.`,
          "ok"
        );
      }
    } catch (err) {
      showToast(`Refresh failed: ${err.message}`, "error");
    }
  };
  if (notify) {
    await withButtonLoading(btn, "Refreshing…", run);
  } else {
    await run();
  }
}

el("refreshBtn").addEventListener("click", () => refresh(true));
el("generateBlueprintBtn").addEventListener("click", (ev) => generateBlueprint(ev.currentTarget));
el("produceBundleBtn").addEventListener("click", (ev) => produceFullBundle(ev.currentTarget));
el("engListFilesBtn").addEventListener("click", (ev) => inspectEngFiles(ev.currentTarget));
el("engLoadProposalsBtn").addEventListener("click", (ev) => loadEngProposals(ev.currentTarget));

refresh(false);
