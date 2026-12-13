const el = (id) => document.getElementById(id);

let activeChannelId = "";
let latestOverview = null;
let latestTrendReport = null;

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
  return val.length >= 2 ? val : "channel_operator";
}

async function connectSandboxChannel(ev) {
  ev.preventDefault();
  const btn = el("connectChannelBtn");
  await withButtonLoading(btn, "Connecting OAuth…", async () => {
    try {
      const title = el("channelTitleInput").value.trim();
      let handle = el("channelHandleInput").value.trim();
      if (!title) throw new Error("Channel Title is required.");
      if (handle.length < 2) throw new Error("Channel Handle must be at least 2 characters.");
      if (!handle.startsWith("@")) handle = `@${handle}`;

      const slug = handle
        .replace(/[^a-zA-Z0-9]+/g, "_")
        .replace(/^_+|_+$/g, "")
        .toUpperCase() || "SANDBOX";
      const channelId = `UC_${slug}_${Date.now().toString(36).slice(-4).toUpperCase()}`;

      const start = await fetchJson("/api/v1/youtube/channels/connect/start", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ channel_hint: slug.toLowerCase() }),
      });

      const channel = await fetchJson("/api/v1/youtube/channels/connect/callback", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          code: `sbx-code-${Date.now().toString(36)}`,
          state: start.state,
          channel_id: channelId,
          channel_title: title,
          handle,
          live_publish_allowed: false,
        }),
      });

      activeChannelId = channel.channel_id;
      el("channelTitleInput").value = "";
      el("channelHandleInput").value = "";
      showToast(`Connected sandbox channel ${channel.title} (${channel.handle})`, "ok");
      await refresh(false);
    } catch (err) {
      showToast(`Channel setup failed: ${err.message}`, "error");
    }
  });
}

async function discoverTrendsAndStrategy(ev) {
  ev.preventDefault();
  const btn = el("discoverTrendsBtn");
  await withButtonLoading(btn, "Analyzing Trends…", async () => {
    try {
      const seedDomain = el("seedDomainInput").value.trim();
      if (seedDomain.length < 3) throw new Error("Niche / Topic must be at least 3 characters.");
      const targetFormat = el("strategyFormatSelect").value;
      const targetDuration = Number(el("strategyDurationInput").value || 24);

      const res = await fetchJson("/api/v1/strategy/generate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          seed_domain: seedDomain,
          target_format: targetFormat,
          target_duration_seconds: Math.max(15, Math.min(3600, targetDuration)),
        }),
      });
      latestTrendReport = res.trend_report;
      showToast(
        `Discovered ${res.trend_report.signals.length} trend signals & created strategy "${res.strategy.working_title}"`,
        "ok"
      );
      await refresh(false);
    } catch (err) {
      showToast(`Trend & Strategy discovery failed: ${err.message}`, "error");
    }
  });
}

async function produceAndStage(payload, btn) {
  if (!activeChannelId) {
    showToast("Connect or select a channel before producing & staging a video.", "error");
    return;
  }
  await withButtonLoading(btn, "Producing & Staging…", async () => {
    try {
      const res = await fetchJson(
        `/api/v1/console/channels/${encodeURIComponent(activeChannelId)}/produce-and-stage`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            ...payload,
            desired_privacy: el("stagePrivacySelect").value,
            schedule_publish: Boolean(el("stageScheduleToggle").checked),
            commercial_required: true,
            reviewer: getOperatorId(),
          }),
        }
      );
      showToast(
        `Staged "${res.publishing_record.title}" (bundle ${res.bundle_status.bundle_job_id}) in Approval Center.`,
        "ok"
      );
      await refresh(false);
    } catch (err) {
      showToast(`Produce & Stage failed: ${err.message}`, "error");
    }
  });
}

async function handleManualStage(ev) {
  ev.preventDefault();
  const title = el("manualTitleInput").value.trim();
  const prompt = el("manualPromptInput").value.trim();
  if (title.length < 3 || prompt.length < 20) {
    showToast("Provide a working title (3+ chars) and studio prompt (20+ chars).", "error");
    return;
  }
  await produceAndStage(
    {
      manual_title: title,
      manual_prompt: prompt,
      target_format: el("strategyFormatSelect").value,
      target_duration_seconds: Math.max(15, Math.min(3600, Number(el("strategyDurationInput").value || 24))),
    },
    el("manualStageBtn")
  );
}

async function decideApproval(channelId, approvalId, approved, btn) {
  await withButtonLoading(btn, approved ? "Approving…" : "Rejecting…", async () => {
    try {
      const reviewer = getOperatorId();
      await fetchJson(
        `/api/v1/console/channels/${encodeURIComponent(channelId)}/approvals/${encodeURIComponent(approvalId)}`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            approved,
            reviewer,
            decision_notes: approved ? "Approved via Console" : "Rejected via Console",
          }),
        }
      );
      showToast(`${approved ? "Approved" : "Rejected"} release by ${reviewer}.`, approved ? "ok" : "info");
      await refresh(false);
    } catch (err) {
      showToast(`Approval error: ${err.message}`, "error");
    }
  });
}

async function approveAndExecutePublish(channelId, recordId, videoPath, btn) {
  await withButtonLoading(btn, "Publishing (Sandbox)…", async () => {
    try {
      const reviewer = getOperatorId();
      const res = await fetchJson(
        `/api/v1/console/channels/${encodeURIComponent(channelId)}/publish/${encodeURIComponent(recordId)}/approve-and-execute`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            reviewer,
            decision_notes: "Approved & executed via YouTube Manager Console",
            video_path: videoPath || null,
          }),
        }
      );
      showToast(
        `Sandbox publish complete: ${res.youtube_video_id} (${res.publishing_record.status}, mode=${res.mode})`,
        "ok"
      );
      await refresh(false);
    } catch (err) {
      showToast(`Sandbox publish failed: ${err.message}`, "error");
    }
  });
}

async function ingestSandboxAnalytics(videoId, btn) {
  if (!activeChannelId) {
    showToast("Select a connected channel first.", "error");
    return;
  }
  let targetVideoId = videoId;
  if (!targetVideoId && latestOverview) {
    const uploaded = (latestOverview.publishing_records || []).find((r) => Boolean(r.youtube_video_id));
    if (uploaded) targetVideoId = uploaded.youtube_video_id;
  }
  if (!targetVideoId) {
    showToast("Publish a sandbox video first so there is a YouTube video ID to ingest analytics for.", "error");
    return;
  }
  await withButtonLoading(btn, "Ingesting Analytics…", async () => {
    try {
      const snap = await fetchJson("/api/v1/youtube/analytics/ingest", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          channel_id: activeChannelId,
          youtube_video_id: targetVideoId,
        }),
      });
      showToast(
        `Ingested sandbox analytics for ${snap.youtube_video_id}: ${snap.views} views, CTR ${snap.ctr ?? "n/a"}%`,
        "ok"
      );
      await refresh(false);
    } catch (err) {
      showToast(`Analytics ingest failed: ${err.message}`, "error");
    }
  });
}

async function runLearningCycle(btn) {
  if (!activeChannelId) {
    showToast("Select a connected channel first.", "error");
    return;
  }
  await withButtonLoading(btn, "Running Learning…", async () => {
    try {
      const rec = await fetchJson("/api/v1/youtube/learning/analyze", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          channel_id: activeChannelId,
          cycle_label: `console_${new Date().toISOString().slice(0, 10)}`,
        }),
      });
      showToast(`Learning cycle "${rec.cycle_label}" complete (N=${rec.findings.sample_size ?? 0}).`, "ok");
      await refresh(false);
    } catch (err) {
      showToast(`Learning cycle failed: ${err.message}`, "error");
    }
  });
}

function renderChannels(channels, active) {
  const select = el("channelSelect");
  if (!channels.length) {
    select.innerHTML = `<option value="">No connected channels</option>`;
    activeChannelId = "";
    return;
  }
  activeChannelId = active ? active.channel_id : channels[0].channel_id;
  select.innerHTML = channels
    .map(
      (c) =>
        `<option value="${escapeHtml(c.channel_id)}" ${c.channel_id === activeChannelId ? "selected" : ""}>${escapeHtml(c.title)} (${escapeHtml(c.handle)})</option>`
    )
    .join("");
}

function renderTrendsAndStrategies(reports, strategies) {
  const report = latestTrendReport || (reports && reports[0]) || null;
  const trendsRoot = el("trendsList");
  if (!report || !report.signals || !report.signals.length) {
    trendsRoot.innerHTML = `<div class="meta">No trend signals discovered yet. Enter a topic above and click Discover Trends &amp; Strategy.</div>`;
  } else {
    trendsRoot.innerHTML = report.signals
      .map(
        (sig, idx) => `
        <div class="item clickable" data-signal-idx="${idx}" tabindex="0" role="button">
          <div class="row">
            <strong>${escapeHtml(sig.topic)}</strong>
            <span class="pill ok">Demand ${(sig.demand_score * 100).toFixed(0)}% • ${escapeHtml(sig.competition_level)}</span>
          </div>
          <div class="meta">${escapeHtml(sig.rationale)}</div>
          <div class="meta" style="margin-top:0.25rem;">Hooks: ${escapeHtml((sig.hook_angles || []).join(" • "))}</div>
        </div>`
      )
      .join("");

    trendsRoot.querySelectorAll("[data-signal-idx]").forEach((card) => {
      const applySignal = () => {
        const sig = report.signals[Number(card.dataset.signalIdx)];
        el("seedDomainInput").value = sig.topic;
        el("manualTitleInput").value = sig.topic.slice(0, 100);
        el("manualPromptInput").value = `${sig.topic}: ${sig.rationale} Hook: ${(sig.hook_angles || [])[0] || ""}`.slice(0, 2900);
        showToast(`Loaded topic "${sig.topic}" into Trend Lab & Manual Brief.`, "info");
      };
      card.addEventListener("click", applySignal);
      card.addEventListener("keydown", (ev) => {
        if (ev.key === "Enter" || ev.key === " ") {
          ev.preventDefault();
          applySignal();
        }
      });
    });
  }

  const stratRoot = el("strategiesList");
  if (!strategies.length) {
    stratRoot.innerHTML = `<div class="meta">No strategy briefs generated yet.</div>`;
    return;
  }
  stratRoot.innerHTML = strategies
    .slice(0, 6)
    .map(
      (s) => `
      <div class="item">
        <div class="row">
          <strong>${escapeHtml(s.working_title)}</strong>
          <span class="pill">${escapeHtml(s.target_format)} • ${s.target_duration_seconds}s</span>
        </div>
        <div class="meta">Hook: ${escapeHtml(s.audience_hook)}</div>
        <div class="meta">Prompt: ${escapeHtml(s.studio_prompt)}</div>
        <div class="actions">
          <button class="btn btn-approve btn-sm" data-produce-strategy="${escapeHtml(s.strategy_id)}" type="button">Produce &amp; Stage Video</button>
        </div>
      </div>`
    )
    .join("");

  stratRoot.querySelectorAll("button[data-produce-strategy]").forEach((btn) => {
    btn.addEventListener("click", () => {
      produceAndStage({ strategy_id: btn.dataset.produceStrategy }, btn);
    });
  });
}

function renderApprovals(items) {
  const root = el("approvalCenter");
  if (!items.length) {
    root.innerHTML = `<div class="meta">No pending releases for this channel.</div>`;
    return;
  }
  root.innerHTML = items
    .map(
      (item, idx) => `
      <div class="item">
        <div class="row">
          <strong>${escapeHtml(item.title)}</strong>
          <span class="pill warn">${escapeHtml(item.privacy_status)} • ${escapeHtml(item.scheduled_publish_at || "unscheduled")}</span>
        </div>
        <div class="meta">${escapeHtml(item.approval.requested_action)}</div>
        <div class="meta">Record: ${escapeHtml(item.record_id)} • Bundle: ${escapeHtml(item.bundle_id || "manual")}</div>
        <label class="field" style="margin-top:0.5rem;">
          <span>Local Video Path (for Sandbox Upload)</span>
          <input id="video-path-${idx}" type="text" value="${escapeHtml(item.video_path || "")}" placeholder="/path/to/final_assembly.mp4" />
        </label>
        <div class="actions">
          <button class="btn btn-primary btn-sm" data-exec-idx="${idx}" type="button">Approve &amp; Execute Sandbox Publish</button>
          <button class="btn btn-approve btn-sm" data-idx="${idx}" data-approve="true" type="button">Approve Only</button>
          <button class="btn btn-reject btn-sm" data-idx="${idx}" data-approve="false" type="button">Reject</button>
        </div>
      </div>`
    )
    .join("");

  root.querySelectorAll("button[data-exec-idx]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const idx = Number(btn.dataset.execIdx);
      const entry = items[idx];
      const vpath = el(`video-path-${idx}`)?.value?.trim() || "";
      approveAndExecutePublish(entry.channel_id, entry.record_id, vpath, btn);
    });
  });

  root.querySelectorAll("button[data-idx]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const entry = items[Number(btn.dataset.idx)];
      decideApproval(entry.channel_id, entry.approval.approval_id, btn.dataset.approve === "true", btn);
    });
  });
}

function renderQuotas(quotas) {
  const root = el("quotaBars");
  if (!quotas.length) {
    root.innerHTML = `<div class="meta">No quota usage recorded yet.</div>`;
    return;
  }
  root.innerHTML = quotas
    .map((q) => {
      const pct = Math.min(100, Math.round((q.units_used / Math.max(1, q.daily_limit)) * 100));
      return `
      <div class="item">
        <div class="row">
          <strong>${escapeHtml(q.bucket_name)}</strong>
          <span class="meta">${q.units_used} / ${q.daily_limit} (${pct}%)</span>
        </div>
        <div class="bar-bg"><div class="bar-fill" style="width:${pct}%"></div></div>
      </div>`;
    })
    .join("");
}

function renderLearning(recs, snapshots) {
  el("analyticsSummary").textContent = `${snapshots.length} analytics snapshot(s) recorded for active channel.`;
  const root = el("learningPanel");
  if (!recs.length) {
    root.innerHTML = `<div class="meta">No cohort learning recommendations generated for this channel yet.</div>`;
    return;
  }
  root.innerHTML = recs
    .slice(0, 4)
    .map(
      (r) => `
      <div class="item">
        <div class="row"><strong>${escapeHtml(r.cycle_label)}</strong><span class="pill ok">N=${r.findings.sample_size ?? 0}</span></div>
        <div class="meta">${escapeHtml(r.confidence_note)}</div>
      </div>`
    )
    .join("");
}

function renderSchedule(records) {
  const tbody = el("scheduleTable");
  if (!records.length) {
    tbody.innerHTML = `<tr><td colspan="7" class="meta">No publishing records for this channel yet.</td></tr>`;
    return;
  }
  tbody.innerHTML = records
    .map(
      (r) => `
      <tr>
        <td>${escapeHtml(r.id)}</td>
        <td>${escapeHtml(r.title)}</td>
        <td>${escapeHtml(r.privacy_status)}</td>
        <td>${escapeHtml(r.scheduled_publish_at || "—")}</td>
        <td>${escapeHtml(r.status)}</td>
        <td>${escapeHtml(r.youtube_video_id || "—")}</td>
        <td>
          ${
            r.youtube_video_id
              ? `<button class="btn btn-sm" data-ingest-vid="${escapeHtml(r.youtube_video_id)}" type="button">Ingest Analytics</button>`
              : `<span class="meta">Pending upload</span>`
          }
        </td>
      </tr>`
    )
    .join("");

  tbody.querySelectorAll("button[data-ingest-vid]").forEach((btn) => {
    btn.addEventListener("click", () => ingestSandboxAnalytics(btn.dataset.ingestVid, btn));
  });
}

async function refresh(notify = false) {
  const btn = el("refreshBtn");
  const run = async () => {
    try {
      const query = activeChannelId ? `?channel_id=${encodeURIComponent(activeChannelId)}` : "";
      const data = await fetchJson(`/api/v1/console/overview${query}`);
      latestOverview = data;
      renderChannels(data.channels || [], data.active_channel);
      renderTrendsAndStrategies(data.trend_reports || [], data.strategies || []);
      renderApprovals(data.pending_approvals || []);
      renderQuotas(data.quotas || []);
      renderLearning(data.recommendations || [], data.analytics_snapshots || []);
      renderSchedule(data.publishing_records || []);
      if (notify) {
        showToast(
          `Synced channel ${data.active_channel ? data.active_channel.title : "none"}: ${(data.pending_approvals || []).length} pending approvals.`,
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

el("channelSelect").addEventListener("change", (ev) => {
  activeChannelId = ev.target.value;
  refresh(true);
});
el("refreshBtn").addEventListener("click", () => refresh(true));
el("channelSetupForm").addEventListener("submit", connectSandboxChannel);
el("trendLabForm").addEventListener("submit", discoverTrendsAndStrategy);
el("manualStageForm").addEventListener("submit", handleManualStage);
el("ingestAnalyticsBtn").addEventListener("click", (ev) => ingestSandboxAnalytics("", ev.currentTarget));
el("runLearningBtn").addEventListener("click", (ev) => runLearningCycle(ev.currentTarget));

refresh(false);
