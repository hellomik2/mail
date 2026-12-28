(() => {
  const toggle = document.getElementById("mail-demo-overlay-toggle");
  const panel = document.getElementById("mail-demo-overlay");
  const result = document.getElementById("md-result");
  const send = document.getElementById("md-send");
  const close = document.getElementById("md-close");
  if (!toggle || !panel || !result || !send || !close) return;

  function escapeHtml(value) {
    return String(value ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;");
  }

  function render(data) {
    const items = data.results || [];
    if (!items.length) {
      result.innerHTML = "<p class='md-muted'>아직 실행하지 않았어요.</p>";
      return;
    }
    result.innerHTML = items
      .map((item) => {
        const classification = item.classification || {};
        const status = item.send_status === "sent"
          ? "<span class='md-ok'>발송 완료</span>"
          : item.send_status === "failed"
            ? "<span class='md-warn'>발송 실패</span>"
            : item.draft
              ? "<span class='md-warn'>초안 생성, 보류</span>"
              : "<span class='md-muted'>답장 없음</span>";
        const sentFile = item.sent_file
          ? `<div class="md-muted">로컬 저장: ${escapeHtml(item.sent_file)}</div>`
          : "";
        const sentRef = item.sent_ref
          ? `<div class="md-muted">발송: ${escapeHtml(item.sent_channel)} / ${escapeHtml(item.sent_ref)}</div>`
          : "";
        const error = item.send_error
          ? `<div class="md-warn">${escapeHtml(item.send_error)}</div>`
          : "";
        return `<div class="md-item">
          <strong>${escapeHtml(item.account)} · ${escapeHtml(item.label)}</strong>
          <div>분류: ${escapeHtml(classification.category || "-")} / ${escapeHtml(classification.subtype || "-")}</div>
          <div>상태: ${status}</div>
          ${sentFile}
          ${sentRef}
          ${error}
        </div>`;
      })
      .join("") + `<div class="md-item"><strong>텔레그램</strong><p>${(data.telegram && data.telegram.configured) ? escapeHtml(data.telegram.status) : "텔레그램 미설정"}</p></div>`;
  }

  async function loadResult() {
    try {
      const response = await fetch("/api/demo/result", { method: "GET" });
      render(await response.json());
    } catch (error) {
      result.innerHTML = `<p class="md-warn">${escapeHtml(error.message)}</p>`;
    }
  }

  async function sendDemo() {
    send.disabled = true;
    send.textContent = "발송 중...";
    result.innerHTML = "<p class='md-muted'>데모 메일을 분류하는 중이에요...</p>";
    try {
      const response = await fetch("/api/demo/send", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: "{}",
      });
      render(await response.json());
    } catch (error) {
      result.innerHTML = `<p class="md-warn">${escapeHtml(error.message)}</p>`;
    } finally {
      send.disabled = false;
      send.textContent = "데모 발송";
    }
  }

  toggle.addEventListener("click", () => {
    const hidden = panel.hidden;
    panel.hidden = !hidden;
    if (hidden) loadResult();
  });
  close.addEventListener("click", () => {
    panel.hidden = true;
  });
  send.addEventListener("click", sendDemo);
  loadResult();
})();
