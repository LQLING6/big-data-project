/* 课堂演示交互：移动导航、提示消息、画像快捷标签和管理员爬虫实时日志。 */
(function () {
  "use strict";

  function onReady(callback) {
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", callback);
    } else {
      callback();
    }
  }

  function initMobileMenu() {
    const button = document.getElementById("mobile-menu-button");
    const menu = document.getElementById("mobile-menu");
    if (!button || !menu) return;
    button.addEventListener("click", function () {
      const isHidden = menu.classList.toggle("hidden");
      button.setAttribute("aria-expanded", String(!isHidden));
    });
  }

  function initFlashMessages() {
    document.querySelectorAll(".flash-close").forEach(function (button) {
      button.addEventListener("click", function () {
        const box = button.closest(".flash-message");
        if (box) box.remove();
      });
    });
    window.setTimeout(function () {
      document.querySelectorAll(".flash-message").forEach(function (box) {
        box.style.transition = "opacity .25s ease";
        box.style.opacity = "0";
        window.setTimeout(function () { box.remove(); }, 300);
      });
    }, 7000);
  }

  function initDemoAccounts() {
    document.querySelectorAll(".demo-account").forEach(function (button) {
      button.addEventListener("click", function () {
        const username = document.getElementById("login-username");
        const password = document.getElementById("login-password");
        if (!username || !password) return;
        username.value = button.dataset.username || "";
        password.value = button.dataset.password || "";
        password.focus();
      });
    });
  }

  function initProfileStudio() {
    const form = document.getElementById("profile-form");
    if (!form) return;
    const hiddenSkills = document.getElementById("skills");
    const skillTags = document.getElementById("skill-tags");
    const skillInput = document.getElementById("skill-input");
    const skillAddButton = document.getElementById("skill-add-button");
    const optionLabels = Array.from(form.querySelectorAll(".chip-option"));
    const levelInputs = Array.from(form.querySelectorAll('input[name="preferred_levels"]'));
    if (!hiddenSkills || !skillTags) return;

    let skills = splitValues(hiddenSkills.value);

    function splitValues(value) {
      const result = [];
      String(value || "").split(/[,，、;；\n]/).forEach(function (item) {
        const cleaned = item.trim();
        if (cleaned && !result.includes(cleaned)) result.push(cleaned);
      });
      return result;
    }

    function syncChipState(label) {
      const input = label.querySelector("input");
      label.classList.toggle("chip-active", Boolean(input && input.checked));
    }

    function syncAllChips() {
      optionLabels.forEach(syncChipState);
    }

    function handleLevelExclusivity(input) {
      if (!levelInputs.includes(input)) return;
      if (input.checked && input.value === "不限") {
        levelInputs.forEach(function (other) {
          if (other !== input) other.checked = false;
        });
      } else if (input.checked) {
        levelInputs.forEach(function (other) {
          if (other.value === "不限") other.checked = false;
        });
      }
    }

    optionLabels.forEach(function (label) {
      const input = label.querySelector("input");
      if (!input) return;
      syncChipState(label);
      input.addEventListener("change", function () {
        handleLevelExclusivity(input);
        syncAllChips();
      });
    });

    function renderSkillTags() {
      skillTags.replaceChildren();
      if (!skills.length) {
        const empty = document.createElement("span");
        empty.id = "skill-empty";
        empty.className = "text-xs text-ink/35";
        empty.textContent = "还没有技能标签，从下面的建议里点选或自己输入。";
        skillTags.appendChild(empty);
      } else {
        skills.forEach(function (skill) {
          const chip = document.createElement("span");
          chip.className = "chip";
          chip.dataset.skill = skill;
          chip.appendChild(document.createTextNode(skill));
          const remove = document.createElement("button");
          remove.type = "button";
          remove.className = "skill-remove ml-1 text-ink/35 hover:text-ink";
          remove.setAttribute("aria-label", "移除 " + skill);
          remove.textContent = "×";
          remove.addEventListener("click", function () {
            skills = skills.filter(function (item) { return item !== skill; });
            renderSkillTags();
          });
          chip.appendChild(remove);
          skillTags.appendChild(chip);
        });
      }
      hiddenSkills.value = skills.join("、");
    }

    function addSkill(value) {
      const incoming = splitValues(value);
      if (!incoming.length) return;
      incoming.forEach(function (item) {
        if (skills.length < 12 && !skills.includes(item)) skills.push(item);
      });
      if (skillInput) skillInput.value = "";
      renderSkillTags();
    }

    if (skillAddButton) {
      skillAddButton.addEventListener("click", function () {
        addSkill(skillInput ? skillInput.value : "");
        if (skillInput) skillInput.focus();
      });
    }
    form.querySelectorAll(".skill-suggestion").forEach(function (button) {
      button.addEventListener("click", function () {
        addSkill(button.dataset.value || "");
        if (skillInput) skillInput.focus();
      });
    });
    if (skillInput) {
      skillInput.addEventListener("keydown", function (event) {
        if (event.isComposing) return;
        const triggerKeys = ["Enter", ",", "，", ";", "；"];
        if (triggerKeys.includes(event.key)) {
          event.preventDefault();
          addSkill(skillInput.value);
        }
      });
      skillInput.addEventListener("blur", function () {
        if (skillInput.value.trim()) addSkill(skillInput.value);
      });
    }
    form.addEventListener("submit", function () {
      if (skillInput && skillInput.value.trim()) addSkill(skillInput.value);
    });

    renderSkillTags();
  }

  function initLoadingForms() {
    document.querySelectorAll("form").forEach(function (form) {
      form.addEventListener("submit", function () {
        const button = form.querySelector("button[data-loading-text]");
        if (!button) return;
        button.disabled = true;
        button.dataset.originalText = button.textContent.trim();
        button.textContent = button.dataset.loadingText || "处理中…";
      });
    });
  }

  function logLevelClass(level) {
    if (level === "success") return "log-success";
    if (level === "warning") return "log-warning";
    if (level === "error") return "log-error";
    return "log-info";
  }

  function initCrawlPanel() {
    const configNode = document.getElementById("crawl-page-config");
    if (!configNode) return;
    let config;
    try {
      config = JSON.parse(configNode.textContent);
    } catch (_error) {
      return;
    }
    const startButton = document.getElementById("start-crawl-button");
    const terminal = document.getElementById("log-terminal");
    const badge = document.getElementById("crawl-status-badge");
    const progress = document.getElementById("crawl-progress");
    const errorBox = document.getElementById("crawl-error");
    if (!startButton || !terminal || !badge || !progress || !errorBox) return;

    const statusLabels = {
      running: "运行中",
      completed: "已完成",
      completed_with_errors: "完成但有错误",
      failed: "失败"
    };
    const statusClasses = {
      running: "bg-sky-100 text-sky-700",
      completed: "bg-moss-100 text-moss-700",
      completed_with_errors: "bg-amber-100 text-amber-700",
      failed: "bg-red-100 text-red-700"
    };
    let activeRunId = null;
    let pollTimer = null;
    let reloadAfterFinish = false;

    function setBadge(status) {
      badge.textContent = statusLabels[status] || status || "等待启动";
      badge.className = "rounded-full px-2.5 py-1 text-[10px] font-semibold "
        + (statusClasses[status] || "bg-white/10 text-white/60");
    }

    function clearTerminal(message) {
      terminal.replaceChildren();
      const placeholder = document.createElement("p");
      placeholder.className = "text-slate-500";
      placeholder.textContent = message;
      terminal.appendChild(placeholder);
    }

    function renderLogs(logs) {
      if (!logs || !logs.length) {
        clearTerminal("任务已创建，等待日志输出…");
        return;
      }
      terminal.replaceChildren();
      logs.forEach(function (log) {
        const line = document.createElement("div");
        line.className = "log-line " + logLevelClass(log.level || "info");
        const time = document.createElement("span");
        time.className = "text-slate-500";
        time.textContent = "[" + String(log.created_at || "").slice(11, 19) + "] ";
        const message = document.createElement("span");
        message.textContent = log.message || "";
        line.appendChild(time);
        line.appendChild(message);
        terminal.appendChild(line);
      });
      terminal.scrollTop = terminal.scrollHeight;
    }

    function showError(message) {
      errorBox.textContent = message;
      errorBox.classList.remove("hidden");
    }

    function clearError() {
      errorBox.textContent = "";
      errorBox.classList.add("hidden");
    }

    function setBusy(busy) {
      startButton.disabled = busy;
      document.querySelectorAll(".source-checkbox").forEach(function (box) {
        if (box.disabled) return;
        box.disabled = busy;
      });
    }

    function resetStartButton() {
      startButton.textContent = "手动启动爬虫";
    }

    async function fetchJson(url, options) {
      const requestOptions = Object.assign({}, options || {});
      const method = String(requestOptions.method || "GET").toUpperCase();
      if (method !== "GET" && method !== "HEAD" && method !== "OPTIONS") {
        const meta = document.querySelector('meta[name="csrf-token"]');
        const token = meta ? meta.getAttribute("content") : "";
        if (token) {
          requestOptions.headers = Object.assign({}, requestOptions.headers || {}, {
            "X-CSRFToken": token
          });
        }
      }
      const response = await fetch(url, requestOptions);
      const payload = await response.json().catch(function () {
        return { error: "服务返回了无法解析的响应" };
      });
      if (!response.ok) {
        throw new Error(payload.error || ("请求失败：" + response.status));
      }
      return payload;
    }

    function poll(runId) {
      window.clearTimeout(pollTimer);
      const statusUrl = config.statusUrl.replace(/0$/, String(runId));
      fetchJson(statusUrl)
        .then(function (data) {
          activeRunId = data.id;
          setBadge(data.status);
          renderLogs(data.logs);
          progress.textContent = "新增 " + data.new_count + " · 更新 " + data.updated_count + " · 重复 "
            + data.duplicate_count + " · 错误 " + data.error_count;
          if (data.status === "running") {
            setBusy(true);
            pollTimer = window.setTimeout(function () { poll(runId); }, 900);
          } else {
            setBusy(false);
            resetStartButton();
            progress.textContent = "批次 #" + data.id + " 已结束 · " + data.message;
            if (reloadAfterFinish) {
              window.setTimeout(function () { window.location.reload(); }, 1800);
            }
          }
        })
        .catch(function (error) {
          showError(error.message);
          setBusy(false);
          resetStartButton();
        });
    }

    startButton.addEventListener("click", function () {
      clearError();
      const sourceIds = Array.from(document.querySelectorAll(".source-checkbox:checked"))
        .map(function (box) { return box.value; });
      if (!sourceIds.length) {
        showError("请至少勾选一个已启用的来源。");
        return;
      }
      setBusy(true);
      setBadge("running");
      clearTerminal("正在创建后台抓取任务…");
      fetchJson(config.startUrl, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ source_ids: sourceIds })
      })
        .then(function (data) {
          reloadAfterFinish = true;
          activeRunId = data.run_id;
          startButton.textContent = "爬虫运行中…";
          poll(data.run_id);
        })
        .catch(function (error) {
          showError(error.message);
          setBusy(false);
          setBadge("failed");
          startButton.textContent = "手动启动爬虫";
        });
    });

    // 页面刷新时如果最新批次仍在运行，恢复轮询；已完成批次直接使用服务端
    // 渲染的日志，不再重复请求或自动刷新，避免循环。
    if (config.latestRunId && config.latestRunStatus === "running") {
      reloadAfterFinish = true;
      setBusy(true);
      poll(config.latestRunId);
    } else if (config.latestRunId) {
      setBadge(config.latestRunStatus);
    }
    // 服务端刷新后默认显示日志头部；自动滚到底部，优先看到最终结果。
    terminal.scrollTop = terminal.scrollHeight;
  }

  onReady(function () {
    initMobileMenu();
    initFlashMessages();
    initDemoAccounts();
    initProfileStudio();
    initLoadingForms();
    initCrawlPanel();
  });
})();
