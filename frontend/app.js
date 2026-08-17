(() => {
  "use strict";

  // ---- 场景标签映射 ----
  const SCENARIO_LABELS = {
    plan_itinerary: "行程规划",
    recommend_food: "美食推荐",
    recommend_attractions: "景点推荐",
    arrange_accommodation: "住房安排",
    plan_transport: "交通路线",
  };

  const SCENARIO_ICONS = {
    plan_itinerary: "📅",
    recommend_food: "🍜",
    recommend_attractions: "🏛️",
    arrange_accommodation: "🏨",
    plan_transport: "🚗",
  };

  const chatEl = document.getElementById("chat");
  const chatScrollEl = document.getElementById("chat-scroll");
  const inputEl = document.getElementById("input");
  const sendBtn = document.getElementById("send");
  const newSessionBtn = document.getElementById("new-session");
  const scrollBottomBtn = document.getElementById("scroll-bottom");
  const sessionListEl = document.getElementById("session-list");
  const authOverlayEl = document.getElementById("auth-overlay");
  const authFormEl = document.getElementById("auth-form");
  const authEmailEl = document.getElementById("auth-email");
  const authPasswordEl = document.getElementById("auth-password");
  const authErrorEl = document.getElementById("auth-error");
  const authSubmitEl = document.getElementById("auth-submit");
  const authModeHintEl = document.getElementById("auth-mode-hint");
  const authModeLinkEl = document.getElementById("auth-mode-link");
  const userEmailEl = document.getElementById("sidebar-user");
  const logoutBtn = document.getElementById("logout");
  const authUsernameEl = document.getElementById("auth-username");
  const authSignupFieldsEl = document.getElementById("auth-signup-fields");
  const authDividerEl = document.getElementById("auth-divider");
  const authToggleEl = document.getElementById("auth-toggle");
  const authGithubBtn = document.getElementById("auth-github");
  const authForgotLinkEl = document.getElementById("auth-forgot-link");
  const forgotFormEl = document.getElementById("forgot-form");
  const forgotEmailEl = document.getElementById("forgot-email");
  const forgotErrorEl = document.getElementById("forgot-error");
  const forgotSubmitEl = document.getElementById("forgot-submit");
  const forgotBackEl = document.getElementById("forgot-back");
  const resetFormEl = document.getElementById("reset-form");
  const resetPasswordEl = document.getElementById("reset-password");
  const resetConfirmEl = document.getElementById("reset-confirm");
  const resetErrorEl = document.getElementById("reset-error");
  const resetSubmitEl = document.getElementById("reset-submit");
  const composerWrapEl = document.getElementById("composer-wrap");
  const planCustomEl = document.getElementById("plan-custom");
  const planOkEl = document.getElementById("plan-ok");
  const planNoEl = document.getElementById("plan-no");
  const planOtherEl = document.getElementById("plan-other");
  const planInputEl = document.getElementById("plan-input");
  const planSendEl = document.getElementById("plan-send");
  const lightboxEl = document.getElementById("lightbox");
  const lightboxImgEl = document.getElementById("lightbox-img");
  const lightboxCloseEl = document.getElementById("lightbox-close");
  const historyListEl = document.getElementById("history-list");
  const historyTipEl = document.getElementById("history-tip");

  const DEFAULT_PLACEHOLDER = inputEl.placeholder; // 默认占位提示，快捷回复「其他」后还原

  // ---- 存储键 ----
  const CURRENT_KEY = "travel_assistant_current_v1";
  const LAST_UNLOAD_KEY = "travel_assistant_last_unload_v1";

  // ---- 全局状态 ----
  let supabase = null;         // Supabase 客户端
  let authUser = null;         // 当前登录用户
  let authMode = "signin";     // "signin" | "signup"
  let sessions = [];           // 会话列表 [{id, title}]
  let currentId = null;        // 当前会话 id（BIGINT）或 null（草稿）
  let currentMessages = [];    // 当前会话的消息 [{role, content}]
  let isSending = false;       // 发送中（防重复提交）
  let planActive = false;      // 是否处于「逐项规划」一问一答流程
  let planStep = 0;            // 当前环节序号
  let planTotal = 0;           // 环节总数
  let planTask = "";           // 当前环节场景 key（交通环节切换快捷按钮用）
  let profileUsername = null;  // 当前用户资料里的用户名
  let switchingMode = false;   // 登录/注册切换中（防连点）
  let pendingRecovery = false; // 从重置链接返回，等待设置新密码
  let thinkTimer = null;       // 超时文案计时器
  let abortCtrl = null;        // 中止当前流式响应

  function rememberCurrent() {
    try {
      localStorage.setItem(CURRENT_KEY, currentId == null ? "" : String(currentId));
    } catch (e) { /* 忽略 */ }
  }

  // 卸载时记录时间戳：刷新和关闭标签页都会触发 pagehide
  window.addEventListener("pagehide", () => {
    try {
      localStorage.setItem(LAST_UNLOAD_KEY, String(Date.now()));
    } catch (e) { /* 忽略 */ }
  });

  // 刷新 = 卸载后极短时间内重新加载；关闭后重新进入则间隔较长
  function wasRefresh() {
    try {
      const last = Number(localStorage.getItem(LAST_UNLOAD_KEY));
      return !!last && (Date.now() - last) < 2000;
    } catch (e) {
      return false;
    }
  }

  // ---- 渲染辅助 ----
  function scrollToBottom(smooth) {
    chatScrollEl.scrollTo({ top: chatScrollEl.scrollHeight, behavior: smooth ? "smooth" : "auto" });
  }

  function label(sc) {
    return SCENARIO_LABELS[sc] || sc;
  }

  // ---- Markdown 渲染（前端仅支持：**加粗** / [文字](链接) / ![描述](图片) / - 列表 / 换行）----
  function escapeHtml(s) {
    return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  }

  function renderInline(text, images) {
    let s = escapeHtml(text);
    // 图片优先于链接处理；流式过程中 images=false，图片降级为描述文字
    s = s.replace(/!\[([^\]]*)\]\(([^)\s]+)\)/g, (m, alt, url) => {
      if (images && /^https?:\/\//i.test(url)) {
        return '<img class="md-img" src="' + url + '" alt="' + (alt || "图片") + '" loading="lazy" referrerpolicy="no-referrer">';
      }
      return alt || "图片";
    });
    s = s.replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
    s = s.replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>");
    return s;
  }

  function renderTable(rows, images) {
    let html = "<table>";
    let headerDone = false;
    for (const row of rows) {
      const cells = row.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => c.trim());
      // 分隔行（| --- | --- |）跳过
      if (cells.every((c) => /^:?-{2,}:?$/.test(c))) { headerDone = true; continue; }
      const tag = headerDone ? "td" : "th";
      html += "<tr>" + cells.map((c) => "<" + tag + ">" + renderInline(c, images) + "</" + tag + ">").join("") + "</tr>";
      headerDone = true;
    }
    html += "</table>";
    return html;
  }

  function renderMarkdown(text, images) {
    const lines = String(text == null ? "" : text).split("\n");
    let html = "";
    let i = 0;
    while (i < lines.length) {
      const line = lines[i];

      // 表格：连续的 | ... | 行
      if (line.trim().startsWith("|") && line.trim().endsWith("|")) {
        const rows = [];
        while (i < lines.length && lines[i].trim().startsWith("|") && lines[i].trim().endsWith("|")) {
          rows.push(lines[i]);
          i++;
        }
        html += renderTable(rows, images);
        continue;
      }

      // 图片行：连续的「![…](…)」合并成一行横向排布（同一物品的照片并排）
      if (/^\s*(!\[[^\]]*\]\([^)\s]+\)\s*)+$/.test(line)) {
        html += '<div class="md-img-row">';
        while (i < lines.length && /^\s*(!\[[^\]]*\]\([^)\s]+\)\s*)+$/.test(lines[i])) {
          html += renderInline(lines[i], images);
          i++;
        }
        html += '</div>';
        continue;
      }

      // 标题：### / ## / # —— 加黑放大
      const heading = line.match(/^\s{0,3}(#{1,6})\s+(.*)$/);
      if (heading) {
        const tag = "h" + heading[1].length;
        html += "<" + tag + ">" + renderInline(heading[2], images) + "</" + tag + ">";
        i++;
        continue;
      }

      // 列表
      const bullet = line.match(/^\s*[-*]\s+(.*)$/);
      if (bullet) {
        html += "<ul>";
        while (i < lines.length) {
          const b = lines[i].match(/^\s*[-*]\s+(.*)$/);
          if (!b) break;
          html += "<li>" + renderInline(b[1], images) + "</li>";
          i++;
        }
        html += "</ul>";
        continue;
      }

      if (line.trim() === "") { html += "<br>"; i++; continue; }
      html += "<p>" + renderInline(line, images) + "</p>";
      i++;
    }
    return html;
  }

  function addUser(text) {
    const wrap = document.createElement("div");
    wrap.className = "msg user";
    wrap.id = "msg-" + currentMessages.length;
    const bubble = document.createElement("div");
    bubble.className = "bubble";
    bubble.textContent = text;
    wrap.appendChild(bubble);
    chatEl.appendChild(wrap);
    scrollToBottom();
  }

  function addAssistant() {
    const wrap = document.createElement("div");
    wrap.className = "msg assistant";
    wrap.id = "msg-" + currentMessages.length;
    const chips = document.createElement("div");
    chips.className = "chips";
    const bubble = document.createElement("div");
    bubble.className = "bubble";
    const thinking = document.createElement("span");
    thinking.className = "thinking";
    thinking.innerHTML = '<span class="spinner"></span> 思考中…';
    bubble.appendChild(thinking);
    wrap.appendChild(chips);
    wrap.appendChild(bubble);
    chatEl.appendChild(wrap);
    scrollToBottom();
    return { chips, bubble, thinking };
  }

  function addChip(chips, kind, text) {
    const chip = document.createElement("span");
    chip.className = "chip " + kind;
    chip.textContent = text;
    chips.appendChild(chip);
    scrollToBottom();
  }

  function clearThinking(ctx) {
    if (ctx.thinking) {
      if (ctx.thinking.parentNode) ctx.thinking.remove();
      ctx.thinking = null;
    }
  }

  function clearThinkTimer() {
    if (thinkTimer) { clearInterval(thinkTimer); thinkTimer = null; }
  }

  function autoResize() {
    inputEl.style.height = "auto";
    inputEl.style.height = Math.min(inputEl.scrollHeight, 160) + "px";
  }

  function renderMessage(role, content, index) {
    const wrap = document.createElement("div");
    wrap.className = "msg " + role;
    if (index != null) wrap.id = "msg-" + index;
    const bubble = document.createElement("div");
    bubble.className = "bubble";
    if (role === "assistant") {
      bubble.innerHTML = renderMarkdown(content, true);
    } else {
      bubble.textContent = content;
    }
    wrap.appendChild(bubble);
    chatEl.appendChild(wrap);
  }

  // ---- 逐项规划：底部输入框 ↔「可以/不可以/其他」切换 ----
  function setPlanMode(on) {
    composerWrapEl.classList.toggle("planning", on);
    if (!on) planCustomEl.classList.remove("open");
  }

  // 交通环节常因缺出发地/日期无法完成：快捷按钮换成「下一步/补充」
  function updatePlanButtons() {
    const isTransport = planTask === "plan_transport";
    planOkEl.textContent = isTransport ? "下一步" : "可以";
    planNoEl.style.display = isTransport ? "none" : "";
    planOtherEl.textContent = isTransport ? "补充" : "其他";
  }

  function openPlanCustom() {
    planCustomEl.classList.add("open");
    planInputEl.focus();
  }

  function showWelcome() {
    const welcome = document.createElement("div");
    welcome.className = "welcome";
    const img = document.createElement("img");
    img.className = "welcome-logo";
    img.src = "/frontend/logo.png";
    img.alt = "智旅";
    const text = document.createElement("p");
    text.className = "welcome-text";
    text.textContent = "你好呀！我是你的旅行规划助手 👋";
    welcome.appendChild(img);
    welcome.appendChild(text);
    chatEl.appendChild(welcome);
  }

  function appendError(msg) {
    const wrap = document.createElement("div");
    wrap.className = "msg assistant";
    const bubble = document.createElement("div");
    bubble.className = "bubble";
    bubble.textContent = "⚠️ " + msg;
    wrap.appendChild(bubble);
    chatEl.appendChild(wrap);
    scrollToBottom();
  }

  // ---- 认证 ----
  function showAuth() {
    authOverlayEl.classList.remove("hidden");
  }

  function hideAuth() {
    authOverlayEl.classList.add("hidden");
  }

  function showAuthError(msg) {
    authErrorEl.textContent = msg || "";
  }

  function setAuthLoading(loading, text) {
    authSubmitEl.disabled = loading;
    if (loading) {
      authSubmitEl.textContent = text || "请稍候…";
    } else {
      authSubmitEl.textContent = authMode === "signin" ? "登录" : "注册";
    }
  }

  function sleep(ms) {
    return new Promise((resolve) => setTimeout(resolve, ms));
  }

  async function loadProfile() {
    if (!authUser || !supabase) return;
    const { data, error } = await supabase
      .from("profiles")
      .select("username, gender")
      .eq("id", authUser.id)
      .single();
    if (!error && data) profileUsername = data.username || null;
  }

  function renderUserInfo() {
    userEmailEl.textContent = profileUsername || (authUser ? authUser.email : "");
  }

  function getSelectedGender() {
    const el = document.querySelector('input[name="gender"]:checked');
    return el ? el.value : "男";
  }

  function applyAuthMode() {
    if (authMode === "signin") {
      authSubmitEl.textContent = "登录";
      authModeHintEl.textContent = "还没有账号？";
      authModeLinkEl.textContent = "注册";
    } else {
      authSubmitEl.textContent = "注册";
      authModeHintEl.textContent = "已有账号？";
      authModeLinkEl.textContent = "登录";
    }
    authSignupFieldsEl.classList.toggle("hidden", authMode !== "signup");
    authForgotLinkEl.classList.toggle("hidden", authMode !== "signin");
  }

  // 认证卡片视图切换：main（登录/注册）| forgot（忘记密码）| reset（设置新密码）
  function showAuthView(view) {
    const isMain = view === "main";
    authFormEl.classList.toggle("hidden", !isMain);
    authDividerEl.classList.toggle("hidden", !isMain);
    authGithubBtn.classList.toggle("hidden", !isMain);
    authToggleEl.classList.toggle("hidden", !isMain);
    forgotFormEl.classList.toggle("hidden", view !== "forgot");
    resetFormEl.classList.toggle("hidden", view !== "reset");
    showAuthError("");
    forgotErrorEl.textContent = "";
    resetErrorEl.textContent = "";
  }

  async function handleGithubLogin() {
    showAuthError("");
    try {
      const { error } = await supabase.auth.signInWithOAuth({
        provider: "github",
        options: { redirectTo: window.location.origin + "/" },
      });
      if (error) throw error;
      // 无 error 时浏览器会跳转到 GitHub 授权页，回跳后由 init 完成登录
    } catch (err) {
      showAuthError(err.message || "GitHub 登录失败，请重试");
    }
  }

  async function handleForgotSubmit(e) {
    e.preventDefault();
    const email = forgotEmailEl.value.trim();
    if (!email) return;
    forgotErrorEl.textContent = "";
    forgotSubmitEl.disabled = true;
    forgotSubmitEl.textContent = "发送中…";
    try {
      const { error } = await supabase.auth.resetPasswordForEmail(email, {
        redirectTo: window.location.origin + "/auth/reset",
      });
      if (error) throw error;
      forgotEmailEl.value = "";
      forgotErrorEl.textContent = "✅ 重置邮件已发送，请查收邮箱并点击其中的链接。";
    } catch (err) {
      forgotErrorEl.textContent = err.message || "发送失败，请重试";
    } finally {
      forgotSubmitEl.disabled = false;
      forgotSubmitEl.textContent = "发送重置邮件";
    }
  }

  async function handleResetSubmit(e) {
    e.preventDefault();
    const pwd = resetPasswordEl.value;
    if (!pwd || pwd.length < 6) {
      resetErrorEl.textContent = "密码至少 6 位";
      return;
    }
    if (pwd !== resetConfirmEl.value) {
      resetErrorEl.textContent = "两次输入的密码不一致";
      return;
    }
    resetErrorEl.textContent = "";
    resetSubmitEl.disabled = true;
    resetSubmitEl.textContent = "更新中…";
    try {
      const { error } = await supabase.auth.updateUser({ password: pwd });
      if (error) throw error;
      resetErrorEl.textContent = "✅ 密码已更新，即将返回登录…";
      resetPasswordEl.value = "";
      resetConfirmEl.value = "";
      await sleep(1200);
      await supabase.auth.signOut(); // 触发 SIGNED_OUT → cleanupOnLogout（回到登录页）
    } catch (err) {
      resetErrorEl.textContent = err.message || "更新失败，请重试";
    } finally {
      resetSubmitEl.disabled = false;
      resetSubmitEl.textContent = "更新密码";
    }
  }

  async function handleAuthSubmit(e) {
    e.preventDefault();
    const email = authEmailEl.value.trim();
    const password = authPasswordEl.value;
    if (!email || !password) return;

    let username = null;
    const gender = getSelectedGender();
    if (authMode === "signup") {
      username = authUsernameEl.value.trim();
      if (!username) {
        showAuthError("请填写用户名");
        return;
      }
    }

    showAuthError("");
    setAuthLoading(true, authMode === "signin" ? "登录中…" : "注册中…");

    let user = null;
    try {
      if (authMode === "signin") {
        const { data, error } = await supabase.auth.signInWithPassword({ email, password });
        if (error) throw error;
        user = data.user;
      } else {
        const { data, error } = await supabase.auth.signUp({
          email,
          password,
          options: { data: { username, gender } },
        });
        if (error) throw error;
        if (!data.session) {
          setAuthLoading(false);
          showAuthError("注册成功，请检查邮箱完成验证后再登录。");
          return;
        }
        user = data.user;
      }
    } catch (err) {
      setAuthLoading(false);
      showAuthError(err.message || "操作失败，请重试");
      return;
    }

    // 登录成功：加一点延迟，提升体验
    await sleep(1500);
    authUser = user;
    await loadProfile();
    renderUserInfo();
    hideAuth();
    await bootApp();
    setAuthLoading(false);
  }

  async function handleLogout() {
    await supabase.auth.signOut();
    // SIGNED_OUT 事件触发 cleanupOnLogout
  }

  // 登出清理：保证每次登录都是干净状态
  function cleanupOnLogout() {
    authUser = null;
    profileUsername = null;
    sessions = [];
    currentId = null;
    currentMessages = [];
    chatEl.innerHTML = "";
    try {
      localStorage.removeItem(CURRENT_KEY);
      localStorage.removeItem(LAST_UNLOAD_KEY);
    } catch (e) { /* 忽略 */ }
    renderSessionList();
    renderChat();
    renderUserInfo();
    authMode = "signin";
    applyAuthMode();
    showAuthView("main");
    showAuth();
  }

  // ---- Supabase 数据访问 ----
  async function loadSessions() {
    const { data, error } = await supabase
      .from("sessions")
      .select("id,title,updated_at")
      .eq("user_id", authUser.id)
      .order("updated_at", { ascending: false });
    if (error) {
      console.warn("加载会话失败", error.message);
      return [];
    }
    return (data || []).map((s) => ({ id: Number(s.id), title: s.title || "新会话", updated_at: s.updated_at }));
  }

  async function loadMessages(sessionId) {
    const { data, error } = await supabase
      .from("messages")
      .select("role,content")
      .eq("session_id", sessionId)
      .order("created_at", { ascending: true });
    if (error) {
      console.warn("加载消息失败", error.message);
      return [];
    }
    return data || [];
  }

  async function insertMessage(sessionId, role, content) {
    const { error } = await supabase
      .from("messages")
      .insert({ session_id: sessionId, role, content });
    if (error) console.warn("写入消息失败", error.message);
    return !error;
  }

  async function touchSession(sessionId) {
    // updated_at 表示「用户信息成功写入的瞬间」，用于会话列表按最新活动排序
    const now = new Date().toISOString();
    const { error } = await supabase
      .from("sessions")
      .update({ updated_at: now })
      .eq("id", sessionId);
    if (error) { console.warn("更新会话时间失败", error.message); return; }
    const s = sessions.find((x) => x.id === sessionId);
    if (s) {
      s.updated_at = now;
      sessions.sort((a, b) => (b.updated_at || "").localeCompare(a.updated_at || ""));
      renderSessionList();
    }
  }

  async function createSession(title) {
    const { data, error } = await supabase
      .from("sessions")
      .insert({ user_id: authUser.id, title })
      .select()
      .single();
    if (error) throw new Error("创建会话失败：" + error.message);
    const id = Number(data.id);
    sessions.unshift({ id, title: data.title || title, updated_at: data.updated_at || new Date().toISOString() });
    currentId = id;
    rememberCurrent();
    renderSessionList();
    return id;
  }

  async function persistTrip(data) {
    try {
      // 入库前校验：必须有 destination，且 itinerary 为非空数组
      if (!data || typeof data.destination !== "string" || !Array.isArray(data.itinerary) || data.itinerary.length === 0) {
        console.warn("行程数据校验失败，跳过入库", data);
        return;
      }
      const { data: trip, error: tripErr } = await supabase
        .from("trips")
        .insert({
          user_id: authUser.id,
          session_id: currentId,
          destination: data.destination,
          companions: data.travelers || null,
          preferences: { preferences: data.preferences || null },
        })
        .select()
        .single();
      if (tripErr) {
        console.warn("行程入库失败", tripErr.message);
        return;
      }

      const items = [];
      data.itinerary.forEach((day, i) => {
        (day.schedule || []).forEach((item, j) => {
          items.push({
            trip_id: trip.id,
            day_number: i + 1,
            time: item.time || null,
            activity: item.activity || "",
            location: item.place || null,
            notes: item.transport || null,
            sort_order: j,
          });
        });
      });
      if (items.length) {
        const { error } = await supabase.from("itinerary_items").insert(items);
        if (error) console.warn("行程明细入库失败", error.message);
      }
    } catch (e) {
      console.warn("行程入库异常", e);
    }
  }

  // ---- 会话视图 ----
  function updateNewSessionButton() {
    newSessionBtn.disabled = currentId == null && currentMessages.length === 0;
  }

  function cleanText(text) {
    return String(text == null ? "" : text)
      .replace(/!\[[^\]]*\]\([^)]*\)/g, "")
      .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
      .replace(/[*#>`|]/g, "")
      .replace(/\s+/g, " ")
      .trim();
  }

  function previewOf(text) {
    return cleanText(text).slice(0, 30);
  }

  function scrollToMessage(i) {
    const el = document.getElementById("msg-" + i);
    if (!el) return;
    el.scrollIntoView({ behavior: "smooth", block: "center" });
    el.classList.remove("flash");
    void el.offsetWidth; // 重排以重新触发高亮动画
    el.classList.add("flash");
    setTimeout(() => el.classList.remove("flash"), 1600);
  }

  function hideHistoryTip() {
    historyTipEl.classList.add("hidden");
  }

  function showHistoryTip(item, text) {
    const body = historyTipEl.querySelector(".tip-body");
    body.textContent = text || "";
    body.classList.toggle("long", (text || "").length > 60);
    historyTipEl.classList.remove("hidden");
    const r = item.getBoundingClientRect();
    historyTipEl.style.top = r.top + "px";
    historyTipEl.style.left = (r.right + 12) + "px";
  }

  function renderHistory() {
    hideHistoryTip();
    historyListEl.innerHTML = "";
    if (!currentMessages.length) {
      const empty = document.createElement("div");
      empty.className = "history-empty";
      empty.textContent = "暂无对话记录";
      historyListEl.appendChild(empty);
      return;
    }
    currentMessages.forEach((m, i) => {
      const item = document.createElement("div");
      item.className = "history-item";
      const tag = document.createElement("span");
      tag.className = "history-tag " + (m.role === "user" ? "user" : "ai");
      tag.textContent = m.role === "user" ? "你" : "AI";
      const title = document.createElement("span");
      title.className = "history-item-title";
      title.textContent = previewOf(m.content) || "（空）";
      item.appendChild(tag);
      item.appendChild(title);
      item.addEventListener("click", () => scrollToMessage(i));
      item.addEventListener("mouseenter", () => showHistoryTip(item, cleanText(m.content)));
      item.addEventListener("mouseleave", hideHistoryTip);
      historyListEl.appendChild(item);
    });
    historyListEl.scrollTop = historyListEl.scrollHeight;
  }

  function renderSessionList() {
    sessionListEl.innerHTML = "";
    sessions.forEach((s) => {
      const item = document.createElement("div");
      item.className = "session-item" + (s.id === currentId ? " active" : "");
      const labelEl = document.createElement("span");
      labelEl.className = "session-item-title";
      labelEl.textContent = s.title || "新会话";
      labelEl.title = s.title || "新会话";
      const del = document.createElement("button");
      del.className = "session-delete";
      del.title = "删除会话";
      del.innerHTML = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"><line x1="6" y1="6" x2="18" y2="18"/><line x1="18" y1="6" x2="6" y2="18"/></svg>';
      del.addEventListener("click", (e) => {
        e.stopPropagation();
        deleteSession(s.id);
      });
      item.appendChild(labelEl);
      item.appendChild(del);
      item.addEventListener("click", () => switchSession(s.id));
      sessionListEl.appendChild(item);
    });
    updateNewSessionButton();
  }

  async function deleteSession(id) {
    if (isSending) return;
    const { error } = await supabase.from("sessions").delete().eq("id", id);
    if (error) {
      console.warn("删除会话失败", error.message);
      return;
    }
    sessions = sessions.filter((s) => s.id !== id);
    if (currentId === id) {
      currentId = null;
      currentMessages = [];
      rememberCurrent();
    }
    renderSessionList();
    renderChat();
  }

  function renderChat() {
    chatEl.innerHTML = "";
    if (!currentMessages || currentMessages.length === 0) {
      showWelcome();
    } else {
      currentMessages.forEach((m, i) => renderMessage(m.role, m.content, i));
    }
    scrollToBottom();
    updateNewSessionButton();
    renderHistory();
  }

  async function switchSession(id) {
    if (isSending || id === currentId) return;
    // 先清空再填充，避免弱网下旧消息一闪而过
    chatEl.innerHTML = "";
    currentMessages = [];
    currentId = id;
    rememberCurrent();
    renderSessionList();
    currentMessages = await loadMessages(id);
    renderChat();
    inputEl.focus();
  }

  function newSession() {
    if (isSending) return;
    if (currentId == null && currentMessages.length === 0) return; // 已是空草稿
    currentId = null;
    currentMessages = [];
    rememberCurrent();
    renderSessionList();
    renderChat();
    inputEl.focus();
  }

  // ---- SSE 事件处理 ----
  function handleEvent(data, ctx) {
    switch (data.type) {
      case "plan_step": {
        planActive = true;
        planStep = data.step || 0;
        planTotal = data.total || 0;
        planTask = data.task || "";
        updatePlanButtons();
        addChip(ctx.chips, "agent", "📋 步骤 " + data.step + "/" + data.total + " · " + (data.label || ""));
        break;
      }
      case "plan_done": {
        planActive = false;
        break;
      }
      case "agent": {
        addChip(ctx.chips, "agent", SCENARIO_ICONS[data.name] + " 子 agent：" + label(data.name));
        break;
      }
      case "supervisor": {
        addChip(ctx.chips, "supervisor", "🧠 Supervisor 汇总 " + (data.count || "") + " 个子结果…");
        break;
      }
      case "trip": {
        persistTrip(data.data);
        break;
      }
      case "thinking": {
        // 读取中断、后端正在整段重试：清空已显示文本并换文案，重试会从头重发
        const msg = data.text || "进入深度思考中🤔";
        ctx.text = "";
        ctx.bubble.innerHTML = "";
        const t = document.createElement("span");
        t.className = "thinking";
        t.innerHTML = '<span class="spinner"></span> ' + msg;
        ctx.bubble.appendChild(t);
        ctx.thinking = t;
        scrollToBottom();
        break;
      }
      case "text": {
        clearThinking(ctx);
        ctx.text += data.text;
        ctx.bubble.innerHTML = renderMarkdown(ctx.text, false);
        scrollToBottom();
        break;
      }
      case "error": {
        clearThinking(ctx);
        ctx.text += "\n⚠️ " + data.message;
        ctx.bubble.innerHTML = renderMarkdown(ctx.text, false);
        scrollToBottom();
        break;
      }
      case "done":
        // 流结束：用完整文本重新渲染，此时才真正加载图片
        if (ctx.text) ctx.bubble.innerHTML = renderMarkdown(ctx.text, true);
        break;
    }
  }

  // ---- 发送 ----
  const SEND_ICON = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><polyline points="18 15 12 9 6 15"/></svg>';

  function updateComposer() {
    const hasText = inputEl.value.trim().length > 0;
    if (isSending) {
      sendBtn.disabled = false;      // 允许点击以停止生成
      sendBtn.classList.add("sending", "stop");
      sendBtn.title = "停止生成";
      sendBtn.innerHTML = "停止";
    } else {
      sendBtn.disabled = !hasText;
      sendBtn.classList.remove("sending", "stop");
      sendBtn.title = "发送";
      sendBtn.innerHTML = SEND_ICON;
    }
    // 逐项规划按钮：发送中一律禁用
    planOkEl.disabled = isSending;
    planNoEl.disabled = isSending;
    planOtherEl.disabled = isSending;
    planSendEl.disabled = isSending || planInputEl.value.trim().length === 0;
  }

  async function send() {
    const text = inputEl.value.trim();
    if (!text || isSending) return;

    isSending = true;
    updateComposer();
    setPlanMode(false);
    planActive = false;
    planStep = 0;
    planTotal = 0;
    planTask = "";
    updatePlanButtons();
    inputEl.placeholder = DEFAULT_PLACEHOLDER;

    // 立即清空输入框，避免消息已上屏但输入框还残留文本
    inputEl.value = "";
    autoResize();
    updateComposer();

    // 懒建会话：首次消息时才真正写库
    try {
      if (currentId == null) {
        await createSession(text.length > 200 ? text.slice(0, 200) : text);
      }
    } catch (err) {
      // 会话创建失败，恢复输入内容让用户重试
      inputEl.value = text;
      autoResize();
      isSending = false;
      updateComposer();
      appendError(err.message);
      return;
    }

    addUser(text);
    currentMessages.push({ role: "user", content: text });
    renderHistory();
    await insertMessage(currentId, "user", text);
    await touchSession(currentId);

    const ctx = addAssistant();
    ctx.text = "";
    updateComposer();

    // 超时文案递进：10s「深度搜索中」→ 25s「马上有结果」
    clearThinkTimer();
    const thinkStart = Date.now();
    thinkTimer = setInterval(() => {
      if (!ctx.thinking) return;
      const t = Date.now() - thinkStart;
      if (t >= 25000) ctx.thinking.innerHTML = '<span class="spinner"></span> 马上有结果😅';
      else if (t >= 10000) ctx.thinking.innerHTML = '<span class="spinner"></span> 深度搜索中🤔';
    }, 1000);

    abortCtrl = new AbortController();
    try {
      const res = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ messages: currentMessages, session_id: String(currentId), user_id: authUser ? authUser.id : "" }),
        signal: abortCtrl.signal,
      });
      if (!res.ok || !res.body) throw new Error("请求失败（HTTP " + res.status + "）");

      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buf = "";

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buf += decoder.decode(value, { stream: true });

        let idx;
        while ((idx = buf.indexOf("\n\n")) !== -1) {
          const chunk = buf.slice(0, idx);
          buf = buf.slice(idx + 2);
          const dataLine = chunk.split("\n").find((l) => l.startsWith("data: "));
          if (dataLine) {
            try {
              handleEvent(JSON.parse(dataLine.slice(6)), ctx);
            } catch (e) { /* 忽略无法解析的块 */ }
          }
        }
      }
    } catch (err) {
      clearThinking(ctx);
      if (!(err && err.name === "AbortError")) {
        ctx.text += "\n⚠️ " + err.message;
        ctx.bubble.innerHTML = renderMarkdown(ctx.text, true);
      }
    } finally {
      clearThinkTimer();
      clearThinking(ctx);
      if (ctx.text) {
        ctx.bubble.innerHTML = renderMarkdown(ctx.text, true);
        if (planActive) setPlanMode(true);
        currentMessages.push({ role: "assistant", content: ctx.text });
        renderHistory();
        await insertMessage(currentId, "assistant", ctx.text);
        await touchSession(currentId);
      }
      isSending = false;
      updateComposer();
      updateNewSessionButton();
      scrollToBottom();
    }
  }

  // ---- 事件绑定 ----
  newSessionBtn.addEventListener("click", newSession);
  scrollBottomBtn.addEventListener("click", () => scrollToBottom(true));
  sendBtn.addEventListener("click", () => {
    if (isSending) {
      if (abortCtrl) abortCtrl.abort();
      return;
    }
    send();
  });
  inputEl.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      send();
    }
  });
  inputEl.addEventListener("input", () => {
    autoResize();
    updateComposer();
  });

  // 逐项规划：可以 / 不可以 / 其他
  planOkEl.addEventListener("click", () => {
    if (isSending) return;
    inputEl.value = (planTask === "plan_transport") ? "下一步" : "可以";
    send();
  });
  planNoEl.addEventListener("click", () => {
    if (isSending) return;
    inputEl.value = "换一批";
    send();
  });
  planOtherEl.addEventListener("click", () => {
    if (isSending) return;
    openPlanCustom();
  });
  planSendEl.addEventListener("click", () => {
    const t = planInputEl.value.trim();
    if (!t || isSending) return;
    planInputEl.value = "";
    inputEl.value = t;
    send();
  });
  planInputEl.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      planSendEl.click();
    }
  });
  planInputEl.addEventListener("input", () => updateComposer());

  // 图片点击放大查看
  chatEl.addEventListener("click", (e) => {
    const img = e.target.closest(".md-img");
    if (!img) return;
    lightboxImgEl.src = img.src;
    lightboxEl.classList.remove("hidden");
  });
  lightboxCloseEl.addEventListener("click", () => lightboxEl.classList.add("hidden"));
  lightboxEl.addEventListener("click", (e) => {
    if (e.target === lightboxEl) lightboxEl.classList.add("hidden");
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") lightboxEl.classList.add("hidden");
  });

  authFormEl.addEventListener("submit", handleAuthSubmit);
  logoutBtn.addEventListener("click", handleLogout);
  authModeLinkEl.addEventListener("click", async (e) => {
    e.preventDefault();
    if (switchingMode) return;
    switchingMode = true;
    authModeLinkEl.style.opacity = "0.5";
    await sleep(500); // 登录/注册切换加 0.5s 延迟，提升体验
    authMode = authMode === "signin" ? "signup" : "signin";
    applyAuthMode();
    showAuthError("");
    authModeLinkEl.style.opacity = "";
    switchingMode = false;
  });

  // 忘记密码 / 返回登录 / GitHub 登录
  authForgotLinkEl.addEventListener("click", (e) => {
    e.preventDefault();
    showAuthView("forgot");
  });
  forgotBackEl.addEventListener("click", (e) => {
    e.preventDefault();
    showAuthView("main");
  });
  forgotFormEl.addEventListener("submit", handleForgotSubmit);
  resetFormEl.addEventListener("submit", handleResetSubmit);
  authGithubBtn.addEventListener("click", handleGithubLogin);

  // ---- 初始化 ----
  (async function init() {
    const loadingEl = document.getElementById("app-loading");
    try {
      const cfg = await fetch("/api/supabase-config").then((r) => r.json());
      if (!cfg.url || !cfg.anonKey) {
        showAuth();
        showAuthError("未配置 Supabase，请在 .env 中填写 SUPABASE_URL 与 SUPABASE_ANON_KEY 后重启服务。");
        return;
      }
      supabase = window.supabase.createClient(cfg.url, cfg.anonKey, {
        auth: {
          persistSession: true,      // 本地持久化，刷新不丢登录态
          autoRefreshToken: true,    // 令牌临近过期自动续期
          detectSessionInUrl: true,  // GitHub 授权 / 密码重置回跳自动识别
        },
      });

      // 从邮件重置链接跳回时，URL hash 里带 type=recovery（在 getSession 前先记录）
      const recoveryFromUrl = /type=recovery/.test(window.location.hash);

      // 登录态变化：登出清理；密码重置链接进入「设置新密码」视图
      supabase.auth.onAuthStateChange((event, session) => {
        if (event === "SIGNED_OUT") {
          cleanupOnLogout();
        } else if (event === "PASSWORD_RECOVERY") {
          pendingRecovery = true;
        }
      });

      // 初始会话（页面刷新时恢复；GitHub 授权回跳也走这里）
      const { data } = await supabase.auth.getSession();
      if (data && data.session) {
        if (pendingRecovery || recoveryFromUrl) {
          // 密码重置：不进入主界面，直接显示设置新密码表单
          showAuth();
          showAuthView("reset");
          return;
        }
        authUser = data.session.user;
        await loadProfile();
        renderUserInfo();
        hideAuth();
        await bootApp();
      } else {
        showAuth();
      }
      updateComposer();
    } catch (e) {
      console.warn("初始化失败", e);
      showAuth();
      showAuthError("初始化失败，请刷新重试。");
    } finally {
      if (loadingEl) loadingEl.classList.add("hidden");
    }
  })();

  // 登录后加载会话，并按「刷新恢复 / 重开新建」决定当前会话
  async function bootApp() {
    sessions = await loadSessions();

    const raw = localStorage.getItem(CURRENT_KEY);
    const rememberedId = raw ? Number(raw) : null;
    if (wasRefresh() && rememberedId != null && sessions.some((s) => s.id === rememberedId)) {
      currentId = rememberedId;
      currentMessages = await loadMessages(rememberedId);
    } else {
      currentId = null;
      currentMessages = [];
    }
    rememberCurrent();
    renderSessionList();
    renderChat();
    updateComposer();
  }
})();
