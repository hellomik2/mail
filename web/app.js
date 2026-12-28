const $ = (id) => document.getElementById(id);

let currentRaw = "";
let currentLabel = "";
let lastDraft = null;
let selectedMessageKey = "";

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function jsonBody(payload) {
  return {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  };
}

async function api(path, options) {
  const response = await fetch(path, options);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.error || `요청 실패(${response.status})`);
  }
  return data;
}

function setStatus(message, isError = false) {
  const status = $("status");
  status.textContent = message;
  status.className = isError ? "status error" : "status";
}

function badge(text, tone) {
  return `<span class="badge ${tone}">${escapeHtml(text)}</span>`;
}

function messageKey(message) {
  return `${message.account}\u0000${message.message_id}`;
}

function renderDetail(message) {
  const panel = $("message-detail");
  const list = $("message-detail-list");
  panel.hidden = false;
  const rows = [
    ["계정", message.account],
    ["발신자", message.sender],
    ["제목", message.subject || "(제목 없음)"],
    ["분류", `${message.category} · ${message.subtype || "-"}`],
    ["분류 근거", message.reason || "-"],
    [
      "초안 보류 사유",
      message.draft_block_reasons?.length
        ? message.draft_block_reasons.join(", ")
        : "-",
    ],
    ["초안 가능", message.draft_eligible ? "가능" : "불가"],
    [
      "예약 상태",
      message.reservation
        ? `${message.reservation.status} (${message.reservation.usage_date})`
        : "없음",
    ],
  ];
  list.replaceChildren(
    ...rows.map(([label, value]) => {
      const wrapper = document.createElement("div");
      const dt = document.createElement("dt");
      dt.textContent = label;
      const dd = document.createElement("dd");
      dd.textContent = value;
      wrapper.append(dt, dd);
      return wrapper;
    })
  );

  const actions = $("detail-actions");
  actions.replaceChildren();
  if (message.draft_eligible && message.body_status === "ready") {
    const draftButton = document.createElement("button");
    draftButton.type = "button";
    draftButton.textContent = "초안 만들기(임시 본문)";
    draftButton.addEventListener("click", () => draftFromBody(message));
    actions.appendChild(draftButton);
  } else if (message.draft_eligible) {
    const note = document.createElement("span");
    note.className = "muted";
    note.textContent =
      message.body_status === "expired"
        ? "임시 본문이 만료됐어요. 원본 .eml을 올려 확인해 주세요."
        : "임시 본문이 없어요. 원본 .eml을 올려 확인해 주세요.";
    actions.appendChild(note);
  }
}

function renderMessages(messages) {
  const body = $("messages");
  const empty = $("empty");
  body.replaceChildren();

  if (messages.length === 0) {
    empty.hidden = false;
    empty.textContent =
      "수집된 메일이 없어요. `python -B -m mailbot run-once --config config/settings.json`으로 수집한 뒤 새로고침해요.";
    selectedMessageKey = "";
    $("message-detail").hidden = true;
    return;
  }
  empty.hidden = true;

  for (const message of messages) {
    const row = document.createElement("tr");
    row.className = "selectable";
    if (messageKey(message) === selectedMessageKey) row.classList.add("selected");
    const reservation = message.reservation;
    const values = [
      message.account,
      message.sender,
      message.subject || "(제목 없음)",
      `${message.category} · ${message.subtype || "-"}`,
    ];
    for (const value of values) {
      const cell = document.createElement("td");
      cell.textContent = value;
      row.appendChild(cell);
    }
    const draftCell = document.createElement("td");
    const bodyReady = message.body_status === "ready";
    draftCell.innerHTML = message.draft_eligible
      ? bodyReady
        ? badge("후보 가능", "ok")
        : badge(
            message.body_status === "expired" ? "본문 만료" : "본문 없음",
            "warn",
          )
      : badge("보류", "warn");
    row.appendChild(draftCell);
    const reservationCell = document.createElement("td");
    reservationCell.textContent = reservation
      ? `${reservation.status} (${reservation.usage_date})`
      : "없음";
    row.appendChild(reservationCell);
    const selectCell = document.createElement("td");
    const selectButton = document.createElement("button");
    selectButton.type = "button";
    selectButton.textContent = "선택";
    selectButton.addEventListener("click", (event) => {
      event.stopPropagation();
      selectedMessageKey = messageKey(message);
      body.querySelectorAll("tr.selected").forEach((item) => item.classList.remove("selected"));
      row.classList.add("selected");
      renderDetail(message);
    });
    selectCell.appendChild(selectButton);
    row.appendChild(selectCell);
    row.title = "선택하면 분류 근거와 초안 보류 사유를 볼 수 있어요.";
    row.addEventListener("click", () => {
      selectedMessageKey = messageKey(message);
      body.querySelectorAll("tr.selected").forEach((item) => item.classList.remove("selected"));
      row.classList.add("selected");
      renderDetail(message);
    });
    body.appendChild(row);
  }

  const selected = messages.find((item) => messageKey(item) === selectedMessageKey);
  if (selected) {
    renderDetail(selected);
  } else {
    selectedMessageKey = "";
    $("message-detail").hidden = true;
  }
}

function renderClassification(result) {
  const rows = [
    ["발신자", result.sender],
    ["제목", result.subject || "(제목 없음)"],
    ["범주", result.category],
    ["하위 유형", result.subtype || "-"],
    ["행동", result.action],
    ["신뢰도", result.confidence],
    ["고위험 사유", result.high_risk_reasons.join(", ") || "-"],
    ["첨부 표시", result.attachment_flag || "-"],
    ["초안 가능", result.draft_eligible ? "가능" : "불가"],
    ["초안 보류 사유", result.draft_block_reasons.join(", ") || "-"],
    ["분류 근거", result.reason],
  ];
  $("classification").replaceChildren(
    ...rows.map(([label, value]) => {
      const wrapper = document.createElement("div");
      const dt = document.createElement("dt");
      dt.textContent = label;
      const dd = document.createElement("dd");
      dd.textContent = value;
      wrapper.append(dt, dd);
      return wrapper;
    })
  );
}

async function copyDraftText() {
  if (!lastDraft?.draft?.text) {
    setStatus("복사할 초안이 없어요.", true);
    return;
  }
  const text = lastDraft.draft.text;
  try {
    if (!navigator.clipboard?.writeText) {
      throw new Error("clipboard unavailable");
    }
    await navigator.clipboard.writeText(text);
    lastDraft = { ...lastDraft, reservation_status: "복사됨" };
    setStatus("초안을 복사했어요. 예약 상태는 그대로예요.");
    renderDraft(lastDraft);
  } catch (error) {
    const pre = $("draft-area").querySelector(".draft-text");
    if (pre) {
      const range = document.createRange();
      range.selectNodeContents(pre);
      const selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
    }
    setStatus("자동 복사가 안 됐어요. 표시된 초안을 직접 선택해 복사해 주세요.", true);
  }
}

async function draftFromBody(message) {
  setStatus("임시 본문으로 초안을 만드는 중...");
  try {
    const data = await api(
      "/api/draft-from-body",
      jsonBody({
        account: message.account,
        message_id: message.message_id,
      }),
    );
    lastDraft = data;
    $("draft").hidden = true;
    $("result").hidden = false;
    renderClassification(data.result);
    renderDraft(data);
    setStatus("임시 본문으로 초안을 만들었어요. 내용을 확인한 뒤 승인이나 취소를 눌러요.");
  } catch (error) {
    setStatus(error.message, true);
  }
}

function renderDraft(data) {
  const area = $("draft-area");
  area.replaceChildren();

  if (!data.allowed || !data.draft) {
    const paragraph = document.createElement("p");
    paragraph.className = "warn-text";
    paragraph.textContent =
      data.reasons.length > 0
        ? `초안을 만들 수 없어요: ${data.reasons.join(", ")}`
        : "초안 조건을 만족하지 않았어요.";
    area.appendChild(paragraph);
    return;
  }

  const draft = data.draft;
  const status = data.reservation_status || draft.status;
  const heading = document.createElement("h4");
  heading.textContent = `초안 (${status}) · 예약 ${draft.reservation_id ?? "-"}`;
  area.appendChild(heading);

  if (status === "approved" || status === "cancelled") {
    const note = document.createElement("p");
    note.textContent =
      status === "approved"
        ? "예약이 승인됐어요. 발송은 하지 않아요."
        : "예약이 취소됐어요.";
    area.appendChild(note);
  }

  const pre = document.createElement("pre");
  pre.className = "draft-text";
  pre.textContent = draft.text;
  area.appendChild(pre);

  const evidenceTitle = document.createElement("h5");
  evidenceTitle.textContent = "원문 근거";
  area.appendChild(evidenceTitle);
  const evidence = document.createElement("ul");
  for (const item of draft.evidence) {
    const li = document.createElement("li");
    li.textContent = item;
    evidence.appendChild(li);
  }
  area.appendChild(evidence);

  const checksTitle = document.createElement("h5");
  checksTitle.textContent = "검사";
  area.appendChild(checksTitle);
  const checks = document.createElement("ul");
  for (const check of draft.checks) {
    const li = document.createElement("li");
    li.textContent = `${check.name}: ${check.passed ? "통과" : "실패"}`;
    li.className = check.passed ? "ok" : "error";
    checks.appendChild(li);
  }
  area.appendChild(checks);

  if (status === "초안" || status === "복사됨") {
    const actions = document.createElement("div");
    actions.className = "actions";
    const copy = document.createElement("button");
    copy.type = "button";
    copy.textContent = "초안 복사";
    copy.addEventListener("click", copyDraftText);
    const approve = document.createElement("button");
    approve.type = "button";
    approve.textContent = "예약 승인";
    approve.addEventListener("click", () => changeReservation("approve"));
    const cancel = document.createElement("button");
    cancel.type = "button";
    cancel.textContent = "예약 취소";
    cancel.addEventListener("click", () => changeReservation("cancel"));
    actions.append(copy, approve, cancel);
    area.appendChild(actions);
  }
}

async function changeReservation(action) {
  if (!lastDraft) return;
  try {
    const data = await api(`/api/${action}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        account: lastDraft.account,
        message_id: lastDraft.result.message_id,
        usage_date: lastDraft.usage_date,
      }),
    });
    setStatus(`예약 상태: ${data.status ?? "변경 없어요"}`);
    if (data.ok && data.status) {
      lastDraft = { ...lastDraft, reservation_status: data.status };
      renderDraft(lastDraft);
    }
    await loadState();
  } catch (error) {
    setStatus(error.message, true);
  }
}

function resetResult() {
  lastDraft = null;
  $("draft").hidden = true;
  $("draft-area").replaceChildren();
  $("result").hidden = true;
}

async function ensureRaw() {
  if (currentRaw) return true;
  const path = $("sample").value;
  if (!path) return false;
  const data = await api(`/api/sample?path=${encodeURIComponent(path)}`);
  currentRaw = data.raw_base64;
  currentLabel = path.split("/").pop();
  return true;
}

async function classifyCurrent() {
  if (!(await ensureRaw())) {
    setStatus("샘플이나 .eml 파일을 먼저 선택해 주세요.", true);
    return;
  }
  setStatus("분류하는 중...");
  try {
    const data = await api("/api/classify", jsonBody({
      raw_base64: currentRaw,
      account: $("account").value,
    }));
    lastDraft = null;
    $("draft").hidden = !data.result.draft_eligible;
    $("draft-area").replaceChildren();
    $("result").hidden = false;
    renderClassification(data.result);
    setStatus(
      data.result.draft_eligible
        ? "분류 결과예요. 필요하면 초안을 만들어요."
        : "분류 결과예요. 초안 보류 사유가 있어요."
    );
  } catch (error) {
    setStatus(error.message, true);
  }
}

async function makeDraft() {
  if (!(await ensureRaw())) {
    setStatus("샘플이나 .eml 파일을 먼저 선택해 주세요.", true);
    return;
  }
  setStatus("초안을 만드는 중...");
  try {
    const data = await api("/api/draft", jsonBody({
      raw_base64: currentRaw,
      account: $("account").value,
    }));
    lastDraft = data;
    $("draft").hidden = true;
    $("result").hidden = false;
    renderClassification(data.result);
    renderDraft(data);
    setStatus(
      data.allowed
        ? "초안을 만들었어요. 내용을 확인한 뒤 승인이나 취소를 눌러요."
        : "초안을 만들지 못했어요. 사유를 확인해요."
    );
  } catch (error) {
    setStatus(error.message, true);
  }
}

function readFile(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const value = String(reader.result);
      const comma = value.indexOf(",");
      resolve(comma >= 0 ? value.slice(comma + 1) : value);
    };
    reader.onerror = () => reject(new Error("파일을 읽지 못했어요."));
    reader.readAsDataURL(file);
  });
}

async function loadSamples() {
  const data = await api("/api/samples");
  const select = $("sample");
  select.replaceChildren();
  const placeholder = document.createElement("option");
  placeholder.value = "";
  placeholder.textContent = "샘플 선택";
  select.appendChild(placeholder);
  for (const sample of data.samples) {
    const option = document.createElement("option");
    option.value = sample.path;
    option.textContent = sample.label;
    select.appendChild(option);
  }
}

async function loadState() {
  const data = await api("/api/state");
  $("db-note").textContent =
    `DB: ${data.db} · 수집 ${data.counts.messages}건 · 활성 예약 ${data.counts.active_reservations}건`;
  const account = $("account");
  const selected = account.value;
  account.replaceChildren();
  for (const item of data.accounts) {
    const option = document.createElement("option");
    option.value = item.id;
    option.textContent = `${item.id} (${item.address}) · 허용 ${item.allowed_count}명`;
    account.appendChild(option);
  }
  if (selected && [...account.options].some((option) => option.value === selected)) {
    account.value = selected;
  }
  renderMessages(data.messages);
}

async function collectNow() {
  const collectStatus = $("collect-status");
  collectStatus.textContent = "수집 중...";
  setStatus("수집 중...");
  try {
    const data = await api("/api/collect", jsonBody({}));
    const parts = [];
    for (const [account, status] of Object.entries(data.account_status || {})) {
      const counts = data.account_counts?.[account] || {};
      parts.push(
        `${account}: ${status} (처리 ${counts.processed || 0}, 중복 ${counts.duplicates || 0}, 실패 ${counts.failures || 0})`,
      );
    }
    collectStatus.textContent = `수집 완료 — ${parts.join(" · ") || "계정 결과 없음"}`;
    setStatus("수집을 마쳤어요. 목록을 새로고침했어요.");
    await loadState();
  } catch (error) {
    collectStatus.textContent = error.message;
    setStatus(error.message, true);
  }
}

function renderDemoResult(data) {
  const output = $("demo-result");
  const results = data.results || [];
  if (!results.length) {
    output.innerHTML = "<p class='muted'>아직 실행하지 않았어요. 데모 발송을 눌러 보세요.</p>";
    return;
  }
  output.innerHTML = results.map((item) => {
    const classification = item.classification || {};
    const status = item.send_status === "sent"
      ? "<span class='ok'>발송 완료</span>"
      : item.send_status === "failed"
        ? "<span class='warn'>발송 실패</span>"
        : item.draft
          ? "<span class='warn'>초안 생성, 보류</span>"
          : "<span class='muted'>답장 없음</span>";
    const sentFile = item.sent_file
      ? `<div class="muted">로컬 저장: ${escapeHtml(item.sent_file)}</div>`
      : "";
    const error = item.send_error
      ? `<div class="warn">${escapeHtml(item.send_error)}</div>`
      : "";
    return `<div class="demo-item">
      <strong>${escapeHtml(item.account)} · ${escapeHtml(item.label)}</strong>
      <div>분류: ${escapeHtml(classification.category || "-")} / ${escapeHtml(classification.subtype || "-")}</div>
      <div>상태: ${status}</div>
      ${sentFile}
      ${error}
    </div>`;
  }).join("") + `<div class="demo-item"><strong>텔레그램</strong><p>${(data.telegram && data.telegram.configured) ? escapeHtml(data.telegram.status) : "텔레그램 미설정"}</p></div>`;
}

async function loadDemoResult() {
  try {
    renderDemoResult(await api("/api/demo/result"));
  } catch (error) {
    $("demo-result").innerHTML = `<p class="warn">${escapeHtml(error.message)}</p>`;
  }
}

async function sendDemo() {
  const button = $("btn-demo-send");
  button.disabled = true;
  button.textContent = "발송 중...";
  try {
    const data = await api("/api/demo/send", jsonBody({}));
    renderDemoResult(data);
  } catch (error) {
    $("demo-result").innerHTML = `<p class="warn">${escapeHtml(error.message)}</p>`;
  } finally {
    button.disabled = false;
    button.textContent = "데모 발송";
  }
}

async function init() {
  $("refresh").addEventListener("click", () => loadState().catch((error) => setStatus(error.message, true)));
  $("collect").addEventListener("click", collectNow);
  $("classify").addEventListener("click", classifyCurrent);
  $("draft").addEventListener("click", makeDraft);
  $("btn-demo-send").addEventListener("click", sendDemo);
  $("file").addEventListener("change", async (event) => {
    const file = event.target.files?.[0];
    if (!file) return;
    try {
      currentRaw = await readFile(file);
      currentLabel = file.name;
      $("sample").value = "";
      resetResult();
      setStatus(`${file.name} 선택됨. 분류 결과를 볼 수 있어요.`);
    } catch (error) {
      setStatus(error.message, true);
    }
  });
  $("sample").addEventListener("change", async (event) => {
    const path = event.target.value;
    if (!path) return;
    try {
      const data = await api(`/api/sample?path=${encodeURIComponent(path)}`);
      currentRaw = data.raw_base64;
      currentLabel = path.split("/").pop();
      $("file").value = "";
      resetResult();
      setStatus(`${currentLabel} 선택됨. 분류 결과를 볼 수 있어요.`);
    } catch (error) {
      setStatus(error.message, true);
    }
  });

  try {
    await loadState();
    await loadSamples();
    await loadDemoResult();
  } catch (error) {
    setStatus(error.message, true);
  }
}

init();