const app = document.querySelector("#app");

let model = null;
let teamState = null;
let activeTeamTab = "checkpoints";
let storyOrder = [];
let pollTimer = null;
let clockTimer = null;
let toastTimer = null;
let lastTeamFingerprint = "";
let lastAlertFingerprint = "";
let lastReviewFingerprint = "";
let lastAdminFingerprint = "";
let pollInFlight = false;
let activeConfirmationClose = null;
let reviewerPaused = false;
let teamServerOffset = 0;
let prioritizedCheckpointId = null;
let playerWelcomeSeen = false;
let rulesPageIndex = 0;
let rulesReadTimer = null;

const PLAYER_RULES_READ_SECONDS = 30;

const PLAYER_WELCOME_PARAGRAPHS = [
  "欢迎来到社会学系迎新定向越野活动。",
  "游戏开始前，请确保加入队伍群，并确认队长可以使用报名时填写的姓名和学号登录活动网页。比赛期间仍建议由队长统一提交，其他成员协助观察和提醒。",
];

const PLAYER_GAME_RULES = [
  "全员到齐并听完规则后，由队长在集合点扫描起点二维码。系统将以服务器时间自动开始计时，游玩过程中若不慎关闭网页，重新打开并用队长信息登录即可恢复队伍进度。",
  "每小组根据地图信息和手册描述需要到达6个必过点位，顺序不限。到达每个点位后，请按“答对观察题——上传全队在该点位的合照——展开剧情——前往下一个点位”的流程在网页操作。合照上传成功后即可解锁剧情并继续跑点；照片会进入共享审核池，由系统自动分配给后台工作人员审核。只有合照审核通过后，该点位才正式完成并计分。",
  "合照需满足：点位可辨认、全体队员出镜、画面清晰、不是重复照片。若合照被驳回，小队需返回点位重新拍摄并上传。",
  "每小组根据地图信息和手册图片可以到达3个隐藏点位（选做），顺序不限。隐藏点位同样需要先在网页答对观察题，再上传全队在该点位的合照；合照审核通过后即可获得加分。若已经提交的隐藏点位合照仍在审核中或被驳回，小队可等待通过或重新上传，也可在扫码结束前于网页主动放弃该点积分。",
  "所有题目答错均不扣分，但会触发全队15秒冷却；冷却期间，所有题目都不能提交，倒计时结束后可继续尝试。",
  "在必经之路上有明显的游戏点位（位置提示见“游戏”部分），路过的玩家可选择是否参与。若参加，则在游戏点位工作人员的指导下进行游戏，每组参加同一种游戏最多只能进行两次，最终每项只记录一次成绩。由游戏点位工作人员进行成功或失败的纸质盖章。",
  "在某个范围内，有移动的NPC。路过的玩家可以通过辨认出NPC（位置和辨认方式见“NPC”部分），并在NPC带领下完成任务，由NPC进行完成或未完成的纸质盖章。",
  "完成游戏或NPC任务并确认纸质手册已经盖章后，可在网页“游戏与NPC”页面中为该项打勾。网页勾选只用于整理待办，不直接计分，最终成绩仍以纸质盖章为准，由总控核对后录入。",
  "六个必过点位全部完成“答对观察题＋合照审核通过”的双重核验，且已提交的隐藏点位合照均已处理或主动放弃后，请全队返回终点，扫描现场终点二维码。系统将以服务器时间自动停表并显示在点位中获得的分数。请带好盖章册，供工作人员核对并录入最终分数。",
  "若小队自愿终止游戏，请返回终点联系总控，并按未完赛队伍处理。12:00整，活动自动截止新答题、新照片上传和新的游戏/NPC任务记录；尚未完赛的队伍以12:00计算用时，并排在已完赛队伍之后，按得分单独列队。",
];

const PLAYER_SCORE_RULES = [
  "在必过点位答对观察题，并上传全队在该点位的合照；合照经工作人员审核通过后，每个点位加2分，共12分；",
  "在隐藏点位答对观察题，并上传全队在该点位的合照；合照经工作人员审核通过后，每个点位加3分，共9分；",
  "每个游戏点位/NPC点位，若成功或完成并盖章，加2分；若失败或未完成并盖章，加1分。6个项目最高共12分。网页中的待办勾选不直接计分，最终以纸质盖章和总控录入为准；",
  "每在一个必过点位成功上传合照，可解锁一段剧情。六段剧情正确排列出时间先后顺序，加2分；发现剧情中的隐藏彩蛋，再加1分。",
];

const PLAYER_RESULT_RULES = [
  "本次定向越野最终的评判规则为：完赛队伍按总分高低排名（分数高者优先），若总分相同，则用时短者优先。未完赛队伍将排在全部完赛队伍之后，其内部排名也按总分高低计算（分数高者优先），总分相同则用时短者优先。分数与用时完全相同则并列。",
  "所有队伍的成绩将在活动结束、总控核对完照片审核和纸质盖章记录后统一发布。",
  "奖品以小队为单位进行发放，排名靠前者优先挑选。每支参赛队伍都将获得参与奖一份。奖品多多，机不可失！",
];

const PLAYER_NOTICE_RULES = [
  "定向越野活动全程需步行完成，禁止使用自行车等交通工具，被发现或举报将面临扣分；活动中请遵守现场人员调度，遵守定向越野及点位游戏的游戏规则，我们一起快乐公平参赛。",
  "为提高游戏体验，参赛队员可以提前熟悉各项目比赛规则，在比赛中占得先机。",
  "安全第一安全第一安全第一！活动中若有伤病情况，请立即告诉工作人员，不要硬撑。我们是你坚强的后盾。",
  "活动中注意自觉爱护校园环境，不乱扔垃圾、破坏公物、攀折花木。",
  "名次固然重要，但更重要的是：我们一起努力、一起欢笑、一起成为更好的团队。",
  "本活动相关规则最终由社会学系学生会解释。如有疑问，请随时联系我们！",
  "如有紧急情况，请及时联系社会学系学生会，必要时向保卫部求助。",
];

const PLAYER_RULE_PAGES = [
  {
    eyebrow: "规则 · 01",
    title: "游戏规则",
    lede: "",
    kind: "paragraphs",
    content: PLAYER_GAME_RULES,
  },
  {
    eyebrow: "规则 · 02",
    title: "计分规则",
    lede: "最终各队伍分数由以下四部分组成，满分36分",
    kind: "scores",
    content: PLAYER_SCORE_RULES,
  },
  {
    eyebrow: "规则 · 03",
    title: "结果评定",
    lede: "",
    kind: "paragraphs",
    content: PLAYER_RESULT_RULES,
  },
  {
    eyebrow: "规则 · 04",
    title: "注意事项",
    lede: "",
    kind: "notices",
    content: PLAYER_NOTICE_RULES,
  },
];

const statusText = {
  none: "未答题",
  pending: "审核中",
  approved: "已通过",
  rejected: "需重拍",
  abandoned: "已放弃",
};

function h(tag, attrs = {}, children = []) {
  const element = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "class") element.className = value;
    else if (key === "text") element.textContent = value;
    else if (key === "dataset") Object.assign(element.dataset, value);
    else if (key.startsWith("on") && typeof value === "function") element.addEventListener(key.slice(2), value);
    else if (key in element && !["form", "list"].includes(key)) element[key] = value;
    else element.setAttribute(key, value === true ? "" : String(value));
  }
  for (const child of Array.isArray(children) ? children : [children]) {
    if (child === null || child === undefined || child === false) continue;
    element.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return element;
}

function operationId(prefix = "op") {
  const id = crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(36).slice(2)}`;
  return `${prefix}:${id}`;
}

function pageSessionContext(pathname = location.pathname) {
  if (pathname.startsWith("/staff")) return "staff";
  if (pathname.startsWith("/admin")) return "admin";
  if (pathname.startsWith("/test")) return "tester";
  return "team";
}

async function api(path, options = {}) {
  const method = options.method || "GET";
  const headers = { ...(options.headers || {}) };
  const requestUrl = new URL(path, location.origin);
  const sessionContext = requestUrl.searchParams.get("context")
    || model?.session?.actor_type
    || pageSessionContext();
  headers["X-Session-Context"] = sessionContext;
  let body = options.body;
  if (options.json !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(options.json);
  }
  if (model?.session?.csrf_token && method !== "GET") headers["X-CSRF-Token"] = model.session.csrf_token;
  if (options.operationId) headers["X-Operation-Id"] = options.operationId;
  try {
    const response = await fetch(path, { method, headers, body, credentials: "same-origin" });
    const contentType = response.headers.get("content-type") || "";
    const data = contentType.includes("json") ? await response.json() : await response.text();
    if (!response.ok) {
      const error = new Error(data?.error || "请求失败，请稍后重试。");
      error.status = response.status;
      error.data = data;
      throw error;
    }
    return data;
  } catch (error) {
    if (error instanceof TypeError) error.network = true;
    throw error;
  }
}

function setView(children, {
  wide = false,
  title = "燕园逐迹·社启新章",
  animate = true,
  preserveScroll = false,
} = {}) {
  const scrollTop = preserveScroll ? window.scrollY : null;
  document.title = title;
  app.classList.toggle("wide", wide);
  app.classList.remove("page-enter");
  const nodes = (Array.isArray(children) ? children : [children]).filter(
    (child) => child !== null && child !== undefined && child !== false
  );
  app.replaceChildren(...nodes);
  if (animate) {
    void app.offsetWidth;
    app.classList.add("page-enter");
  }
  if (scrollTop !== null) requestAnimationFrame(() => window.scrollTo(0, scrollTop));
}

function showToast(message, kind = "ok") {
  let toast = document.querySelector(".toast");
  if (!toast) {
    toast = h("div", { class: "toast", role: "status" });
    document.body.append(toast);
  }
  toast.className = `toast ${kind} visible`;
  toast.textContent = message;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toast.classList.remove("visible"), 3200);
}

function confirmInApp({ title, message, confirmLabel = "确认", danger = false }) {
  if (activeConfirmationClose) activeConfirmationClose(false);
  return new Promise((resolve) => {
    const headingId = `confirm-${Date.now()}-${Math.random().toString(36).slice(2)}`;
    const cancel = h("button", { class: "secondary-btn", type: "button" }, "取消");
    const confirm = h("button", {
      class: danger ? "primary-small danger-solid" : "primary-small",
      type: "button",
    }, confirmLabel);
    const card = h("section", {
      class: "app-confirm-card",
      role: "dialog",
      "aria-modal": "true",
      "aria-labelledby": headingId,
    }, [
      h("span", { class: danger ? "app-confirm-icon danger" : "app-confirm-icon" }, danger ? "!" : "·"),
      h("h2", { id: headingId }, title),
      h("p", {}, message),
      h("div", { class: "app-confirm-actions" }, [cancel, confirm]),
    ]);
    const layer = h("div", { class: "app-confirm-layer" }, card);
    let settled = false;
    const finish = (accepted) => {
      if (settled) return;
      settled = true;
      document.removeEventListener("keydown", onKeydown);
      layer.classList.remove("visible");
      setTimeout(() => layer.remove(), 180);
      if (activeConfirmationClose === finish) activeConfirmationClose = null;
      resolve(accepted);
    };
    const onKeydown = (event) => {
      if (event.key === "Escape") finish(false);
    };
    cancel.addEventListener("click", () => finish(false));
    confirm.addEventListener("click", () => finish(true));
    layer.addEventListener("click", (event) => {
      if (event.target === layer) finish(false);
    });
    document.addEventListener("keydown", onKeydown);
    activeConfirmationClose = finish;
    document.body.append(layer);
    requestAnimationFrame(() => {
      layer.classList.add("visible");
      cancel.focus({ preventScroll: true });
    });
  });
}

function formatDuration(total) {
  if (total === null || total === undefined) return "--:--:--";
  const seconds = Math.max(0, Math.floor(total));
  const hours = String(Math.floor(seconds / 3600)).padStart(2, "0");
  const minutes = String(Math.floor((seconds % 3600) / 60)).padStart(2, "0");
  const remain = String(seconds % 60).padStart(2, "0");
  return `${hours}:${minutes}:${remain}`;
}

function formatTime(timestamp, withDate = false) {
  if (!timestamp) return "—";
  return new Date(timestamp * 1000).toLocaleString("zh-CN", {
    ...(withDate ? { month: "2-digit", day: "2-digit" } : {}),
    hour: "2-digit", minute: "2-digit", second: "2-digit", timeZone: "Asia/Shanghai",
  });
}

function formatShortAge(seconds) {
  if (seconds < 60) return `${seconds}秒`;
  return `${Math.floor(seconds / 60)}分${seconds % 60}秒`;
}

function headerBar(label = "燕园逐迹", {
  showRules = false,
  backToTeam = false,
  showLogout = true,
} = {}) {
  const actions = [];
  if (showRules) {
    actions.push(h("button", {
      class: "text-btn rules-shortcut",
      type: "button",
      onclick: () => {
        rulesPageIndex = 0;
        navigate("/rules");
      },
    }, "查看规则"));
  }
  if (backToTeam) {
    actions.push(h("button", {
      class: "text-btn",
      type: "button",
      onclick: () => navigate("/"),
    }, "返回游戏"));
  }
  if (model?.session && showLogout) {
    actions.push(h("button", { class: "text-btn", type: "button", onclick: logout }, "退出"));
  }
  return h("header", { class: "topbar" }, [
    h("a", { class: "brand", href: "/" }, [h("span", { class: "brand-mark" }, "社"), label]),
    actions.length ? h("div", { class: "topbar-actions" }, actions) : null,
  ]);
}

function sectionHead(eyebrow, title, lede = "") {
  return h("section", { class: "section-head" }, [
    h("p", { class: "eyebrow" }, eyebrow),
    h("h1", {}, title),
    lede ? h("p", { class: "lede" }, lede) : null,
  ]);
}

function footer() {
  return h("footer", { class: "page-footer" }, [
    h("img", { src: "/static/assets/mascot-qunyang-transparent.png", alt: "" }),
    h("p", {}, "社会学系 丨 迎新定向"),
  ]);
}

function renderPlayerWelcome(event) {
  stopPolling();
  const enter = h("button", {
    class: "primary-btn welcome-enter-btn",
    type: "button",
    onclick: () => {
      playerWelcomeSeen = true;
      renderLogin(event);
    },
  }, "进入队长登录");
  setView([
    headerBar("燕园逐迹"),
    h("main", { class: "player-welcome-page" }, [
      h("section", { class: "player-welcome-card", "aria-labelledby": "player-welcome-title" }, [
        h("div", { class: "welcome-letter-mark", "aria-hidden": "true" }, "启"),
        h("p", { class: "eyebrow" }, event.subtitle || "社会学系迎新定向"),
        h("h1", { id: "player-welcome-title" }, "亲爱的玩家："),
        h("div", { class: "welcome-letter-copy" }, PLAYER_WELCOME_PARAGRAPHS.map((paragraph) => h("p", {}, paragraph))),
        h("div", { class: "welcome-signoff" }, [
          h("p", {}, "事不宜迟，请快开始吧，"),
          h("strong", {}, "祝你好运，亲爱的社系人。"),
        ]),
        enter,
        h("img", { class: "welcome-mascot", src: "/static/assets/mascot-sheep.png", alt: "社会学系吉祥物社羲" }),
      ]),
    ]),
    footer(),
  ], { title: `${event.title} · 玩家欢迎页` });
}

function playerServerNow() {
  return Date.now() / 1000 + teamServerOffset;
}

function requiredRulesRemaining() {
  const createdAt = Number(model?.session?.created_at || 0);
  if (!createdAt) return 0;
  return Math.max(0, Math.ceil(createdAt + PLAYER_RULES_READ_SECONDS - playerServerNow()));
}

function shouldRequireInitialRules() {
  return Boolean(
    model?.session?.actor_type === "team"
    && teamState?.run?.status === "ready"
    && requiredRulesRemaining() > 0
  );
}

function renderRequiredRulesReading() {
  stopPolling();
  // Calibrate once against the bootstrap response. Recalibrating on every
  // tick would keep anchoring the clock to the same (now stale) server_time.
  syncTeamServerClock();
  const path = location.pathname;
  const countdown = h("strong", { class: "rules-read-countdown", role: "status", "aria-live": "polite" });
  const progress = h("span");
  const continueButton = h("button", { class: "primary-btn rules-read-continue", type: "button", disabled: true });
  const update = () => {
    const remaining = requiredRulesRemaining();
    const elapsed = Math.max(0, Math.min(PLAYER_RULES_READ_SECONDS, PLAYER_RULES_READ_SECONDS - remaining));
    progress.style.width = `${elapsed / PLAYER_RULES_READ_SECONDS * 100}%`;
    continueButton.disabled = remaining > 0;
    if (remaining > 0) {
      countdown.textContent = `请阅读规则，${remaining}秒后可以继续`;
      continueButton.textContent = `${remaining}秒后继续`;
      return;
    }
    countdown.textContent = "已完成30秒规则阅读";
    if (path === "/scan/start") continueButton.textContent = "已阅读，进入游戏";
    else if (path === "/scan/finish") continueButton.textContent = "已阅读，检查完赛";
    else if (path === "/rules") continueButton.textContent = "继续查看完整规则";
    else if (teamState?.run?.status === "ready") continueButton.textContent = "已阅读，去扫描起点码";
    else if (teamState?.run?.status === "running") continueButton.textContent = "已阅读，返回游戏";
    else continueButton.textContent = "已阅读，查看队伍结果";
    clearInterval(rulesReadTimer);
    rulesReadTimer = null;
  };
  continueButton.addEventListener("click", async () => {
    if (requiredRulesRemaining() > 0) return;
    continueButton.disabled = true;
    await routeAfterBootstrap();
  });
  setView([
    headerBar("燕园逐迹"),
    h("main", { class: "required-rules-page" }, [
      h("section", { class: "required-rules-card", "aria-labelledby": "required-rules-title" }, [
        h("p", { class: "eyebrow" }, "出发前必读"),
        h("h1", { id: "required-rules-title" }, "游戏规则"),
        h("div", { class: "rules-read-status" }, [
          countdown,
          h("div", { class: "rules-read-progress", "aria-hidden": "true" }, progress),
        ]),
        h("div", { class: "required-rules-copy" }, PLAYER_GAME_RULES.map((paragraph) => h("p", {}, paragraph))),
        h("div", { class: "rules-read-finish" }, [
          h("p", {}, "那么现在，请去扫码吧！"),
          continueButton,
        ]),
      ]),
    ]),
    footer(),
  ], { title: `出发前必读 · ${model.event.title}`, animate: true });
  update();
  rulesReadTimer = setInterval(update, 250);
}

function renderRulesPageBody(page) {
  if (page.kind === "scores") {
    const numerals = ["①", "②", "③", "④"];
    return h("div", { class: "rules-score-list" }, page.content.map((item, index) => h("article", {}, [
      h("span", { "aria-hidden": "true" }, numerals[index]),
      h("p", {}, item),
    ])));
  }
  if (page.kind === "notices") {
    return h("div", {}, [
      h("ol", { class: "rules-notice-list" }, page.content.map((item) => h("li", {}, item))),
      h("aside", { class: "rules-phone" }, [h("span", {}, "燕园保卫部电话"), h("strong", {}, "62755110")]),
    ]);
  }
  return h("div", { class: "rules-prose" }, page.content.map((paragraph) => h("p", {}, paragraph)));
}

function renderRulesReader({ animate = true } = {}) {
  stopPolling();
  rulesPageIndex = Math.max(0, Math.min(PLAYER_RULE_PAGES.length - 1, rulesPageIndex));
  const page = PLAYER_RULE_PAGES[rulesPageIndex];
  const previous = h("button", {
    class: "secondary-btn",
    type: "button",
    disabled: rulesPageIndex === 0,
    onclick: () => {
      rulesPageIndex -= 1;
      renderRulesReader({ animate: false });
      window.scrollTo({ top: 0, behavior: "smooth" });
    },
  }, "上一章");
  const next = h("button", {
    class: "primary-small",
    type: "button",
    onclick: () => {
      if (rulesPageIndex === PLAYER_RULE_PAGES.length - 1) {
        navigate("/");
        return;
      }
      rulesPageIndex += 1;
      renderRulesReader({ animate: false });
      window.scrollTo({ top: 0, behavior: "smooth" });
    },
  }, rulesPageIndex === PLAYER_RULE_PAGES.length - 1 ? "返回游戏" : "下一章");
  setView([
    headerBar("燕园逐迹", { backToTeam: true, showLogout: false }),
    h("main", { class: "rules-reader", "aria-label": "玩家规则" }, [
      h("section", { class: "rules-reader-card", "aria-labelledby": "rules-reader-title" }, [
        h("header", { class: "rules-reader-head" }, [
          h("p", { class: "eyebrow" }, page.eyebrow),
          h("h1", { id: "rules-reader-title" }, page.title),
          page.lede ? h("p", {}, page.lede) : null,
        ]),
        h("div", { class: "rules-reader-body" }, renderRulesPageBody(page)),
        h("nav", { class: "rules-pagination", "aria-label": "规则章节翻页" }, [
          previous,
          h("div", { class: "rules-page-indicator", "aria-label": `第${rulesPageIndex + 1}章，共${PLAYER_RULE_PAGES.length}章` }, [
            h("strong", {}, String(rulesPageIndex + 1).padStart(2, "0")),
            h("span", {}, `/ ${String(PLAYER_RULE_PAGES.length).padStart(2, "0")}`),
          ]),
          next,
        ]),
      ]),
    ]),
    footer(),
  ], { title: `${page.title} · 玩家规则`, animate });
}

async function logout() {
  try {
    await api("/api/logout", { method: "POST", json: {} });
  } catch (_) {
    // 即使服务端会话已失效，也清回入口。
  }
  model = null;
  teamState = null;
  teamServerOffset = 0;
  reviewerPaused = false;
  playerWelcomeSeen = false;
  rulesPageIndex = 0;
  stopPolling();
  history.replaceState(null, "", "/");
  boot();
}

function stopPolling() {
  clearInterval(pollTimer);
  clearInterval(clockTimer);
  clearInterval(rulesReadTimer);
  pollTimer = null;
  clockTimer = null;
  rulesReadTimer = null;
  pollInFlight = false;
}

function currentPath() {
  return `${location.pathname}${location.search}`;
}

function navigate(path) {
  history.pushState(null, "", path);
  boot();
}

window.addEventListener("popstate", boot);

function renderLogin(event, notice = "") {
  stopPolling();
  const message = h("p", { class: "form-message", role: "alert" }, notice);
  const captainName = h("input", {
    name: "captain_name", autocomplete: "name",
    placeholder: "请输入队长姓名", maxLength: 32, required: true,
  });
  const studentId = h("input", {
    name: "student_id", inputMode: "numeric", autocomplete: "username",
    placeholder: "请输入队长学号", maxLength: 20, required: true,
  });
  const submit = h("button", { class: "primary-btn", type: "submit" }, "进入队伍");
  const form = h("form", {
    class: "panel",
    onsubmit: async (evt) => {
      evt.preventDefault();
      submit.disabled = true;
      submit.textContent = "正在匹配队伍…";
      message.textContent = "";
      try {
        model = await api("/api/team/login", {
          method: "POST",
          json: { captain_name: captainName.value, student_id: studentId.value },
        });
        teamState = model.team_state;
        syncTeamServerClock();
        await routeAfterBootstrap();
      } catch (error) {
        message.textContent = error.message;
      } finally {
        submit.disabled = false;
        submit.textContent = "进入队伍";
      }
    },
  }, [
    h("h2", {}, "队长登录"),
    h("p", { class: "panel-lede" }, "使用报名表中的队长姓名与学号匹配队伍；微信和浏览器可同时登录并同步状态。比赛期间仍建议只由队长统一提交。"),
    h("label", { class: "field" }, [h("span", {}, "队长姓名"), captainName]),
    h("label", { class: "field" }, [h("span", {}, "队长学号"), studentId]),
    submit,
    message,
  ]);
  setView([
    h("section", { class: "entry-hero" }, [
      h("p", { class: "entry-eyebrow" }, event.subtitle),
      h("h1", {}, event.title),
      h("p", { class: "entry-subtitle" }, "触摸九处燕园印记，遇见神秘游戏和神秘来客，解锁一场智力与体力的较量。"),
      h("img", { class: "entry-mascot", src: "/static/assets/mascot-sheep.png", alt: "社会学系吉祥物社羲" }),
    ]),
    form,
    h("footer", { class: "entry-meta" }, [
      h("span", {}, event.location || "北京大学社会学系"),
      h("a", { href: "/results" }, model?.results_published ? "查看赛后榜单" : "9月5日 · 9:00—12:00"),
    ]),
  ]);
}

function renderRoleLogin(kind, notice = "") {
  stopPolling();
  const isAdmin = kind === "admin";
  const title = isAdmin ? "总控登录" : "工作人员登录";
  const message = h("p", { class: "form-message", role: "alert" }, notice);
  const nickname = h("input", { name: "nickname", placeholder: isAdmin ? "总控昵称" : "工作人员昵称", required: true, autocomplete: "name" });
  const secret = h("input", {
    name: isAdmin ? "password" : "code",
    type: "password",
    placeholder: isAdmin ? "总控密码" : "岗位码",
    required: true,
    autocomplete: "current-password",
  });
  const form = h("form", {
    class: "panel role-login",
    onsubmit: async (evt) => {
      evt.preventDefault();
      const button = evt.currentTarget.querySelector("button");
      button.disabled = true;
      message.textContent = "";
      try {
        model = await api(isAdmin ? "/api/admin/login" : "/api/staff/login", {
          method: "POST",
          json: isAdmin
            ? { nickname: nickname.value, password: secret.value }
            : { nickname: nickname.value, code: secret.value },
        });
        await routeAfterBootstrap();
      } catch (error) {
        message.textContent = error.message;
      } finally {
        button.disabled = false;
      }
    },
  }, [
    h("div", { class: "role-seal" }, isAdmin ? "控" : "审"),
    h("h1", {}, title),
    h("p", { class: "panel-lede" }, isAdmin ? "实时查看全场进度、补录与发布成绩。" : "线上工作人员端仅用于合照审核，所有操作都会留痕。"),
    h("label", { class: "field" }, [h("span", {}, "昵称"), nickname]),
    h("label", { class: "field" }, [h("span", {}, isAdmin ? "总控密码" : "岗位码"), secret]),
    h("button", { class: "primary-btn", type: "submit" }, "进入工作台"),
    message,
  ]);
  setView([headerBar("迎新定向"), form, h("a", { class: "back-link", href: "/" }, "← 返回玩家入口")]);
}

function renderTestLogin(event, notice = "") {
  stopPolling();
  const message = h("p", { class: "form-message", role: "alert" }, notice);
  const nickname = h("input", { name: "nickname", placeholder: "例如：手机端测试甲", required: true, autocomplete: "name", maxLength: 24 });
  const code = h("input", { name: "code", type: "password", placeholder: "测试通道码", required: true, autocomplete: "current-password" });
  const submit = h("button", { class: "primary-btn", type: "submit" }, "进入测试中心");
  const form = h("form", {
    class: "panel role-login",
    onsubmit: async (evt) => {
      evt.preventDefault();
      submit.disabled = true;
      message.textContent = "";
      try {
        model = await api("/api/test/login", {
          method: "POST",
          json: { nickname: nickname.value, code: code.value },
        });
        await routeAfterBootstrap();
      } catch (error) {
        message.textContent = error.message;
      } finally {
        submit.disabled = false;
      }
    },
  }, [
    h("div", { class: "role-seal test-seal" }, "测"),
    h("p", { class: "test-mode-chip" }, "TESTING MODE"),
    h("h1", {}, "测试人员通道"),
    h("p", { class: "panel-lede" }, "集中查看演示账号、合照审核岗位码、起终点链接与验收路径。该入口只在演练模式开放。"),
    h("label", { class: "field" }, [h("span", {}, "测试人员昵称"), nickname]),
    h("label", { class: "field" }, [h("span", {}, "测试通道码"), code]),
    submit,
    message,
  ]);
  setView([
    headerBar("测试通道"),
    form,
    h("p", { class: "test-login-note" }, "请勿在正式报名数据库中进行破坏性演练。玩家、审核员、总控和测试身份已相互隔离，可以在同一浏览器的不同标签页并行测试。"),
    h("a", { class: "back-link", href: "/" }, `← 返回${event.title}`),
  ], { title: "测试人员通道 · 燕园逐迹" });
}

function testMetric(label, value, note) {
  return h("article", { class: "test-metric" }, [h("span", {}, label), h("strong", {}, value), h("small", {}, note)]);
}

async function enterTestTeam(teamCode, startImmediately, button) {
  const startUrl = model.test_dashboard.start_url;
  button.disabled = true;
  try {
    const nextModel = await api(`/api/test/teams/${encodeURIComponent(teamCode)}/enter`, {
      method: "POST",
      json: {},
    });
    model = nextModel;
    teamState = nextModel.team_state;
    const destination = startImmediately ? new URL(startUrl) : new URL("/", location.origin);
    history.replaceState(null, "", `${destination.pathname}${destination.search}`);
    await routeAfterBootstrap();
  } catch (error) {
    button.disabled = false;
    showToast(error.message, "error");
  }
}

function renderTestDashboard() {
  stopPolling();
  const data = model.test_dashboard;
  const stats = data.stats;
  const testSteps = [
    ["01", "登录与会话", "队长登录后刷新恢复；同一队伍在微信、Safari或Chrome同时登录时，各端都应保持有效并同步已提交状态。"],
    ["02", "计时与判答", "扫码起点后才可提交；任一题答错后，全队所有题目统一冷却15秒；答对后上传合照才能展开剧情。"],
    ["03", "照片闭环", "断网上传进入待传队列；恢复后续传，并分别验证驳回重拍与审核通过。"],
    ["04", "盖章与补录", "游戏/NPC完成后核对纸质盖章；总控按手册补录1分或2分，同一项目不得重复补录。"],
    ["05", "剧情与隐藏点", "六段剧情出现后测试排序；隐藏点答错可重试、待审时可主动放弃。"],
    ["06", "终点阻塞", "必过点未双通过时不能停表；全部满足后终点扫码应以服务器时间停表。"],
    ["07", "排名与截止", "核对完赛优先、分数降序、用时升序和完全相同并列；检查12:00截止。"],
    ["08", "隐私与恢复", "公开榜单不得出现姓名、学号、手机号或照片；检查备份、纸面补录与审计。"],
  ];
  const teamRows = data.teams.length
    ? data.teams.map((team) => {
      const enterButton = h("button", { class: "mini-btn", type: "button" }, "进入队长端");
      const startButton = h("button", { class: "secondary-btn", type: "button" }, "进入并模拟起点");
      enterButton.addEventListener("click", () => enterTestTeam(team.team_code, false, enterButton));
      startButton.addEventListener("click", () => enterTestTeam(team.team_code, true, startButton));
      return h("tr", {}, [
      h("td", {}, [h("strong", {}, team.team_code), h("small", {}, team.name)]),
      h("td", {}, team.captain_name),
      h("td", {}, h("code", {}, team.captain_student_id)),
      h("td", {}, `${team.member_count}人`),
      h("td", {}, h("div", { class: "test-team-actions" }, [enterButton, startButton])),
      ]);
    })
    : [h("tr", {}, h("td", { colSpan: 5 }, "私有配置中的测试队伍尚未导入。"))];
  const roleRows = data.staff_roles.map((role) => h("tr", {}, [
    h("td", {}, [h("strong", {}, role.label), h("small", {}, "照片审核")]),
    h("td", {}, h("code", {}, role.code)),
    h("td", {}, "自动派单、通过、驳回"),
  ]));
  setView([
    headerBar("测试通道"),
    sectionHead("TESTING MODE", "现场测试中心", `当前身份：${model.session.actor_label}。这里显示的是受控演练凭据，不包含题目答案和总控密码。`),
    h("section", { class: "test-banner" }, [
      h("div", {}, [h("span", { class: "test-live-dot" }), h("strong", {}, "演练通道已开启")]),
      h("p", {}, `服务器时间 ${formatTime(data.server_time, true)} · 活动开关 ${data.gate}`),
      h("button", { class: "secondary-btn", type: "button", onclick: refreshTestDashboard }, "刷新现场数据"),
    ]),
    h("section", { class: "test-metrics" }, [
      testMetric("队伍", stats.teams, `${stats.running}支进行中`),
      testMetric("已完赛", stats.finished, `${stats.timed_out}支超时`),
      testMetric("待审照片", stats.pending_photos, `${stats.rejected_photos}张被驳回`),
      testMetric("盖章补录", stats.activity_results, "每队每项仅一次"),
    ]),
    h("section", { class: "test-launch-grid" }, [
      h("article", {}, [h("p", { class: "eyebrow" }, "PLAYER"), h("h2", {}, "玩家流程"), h("p", {}, "先打开起点链接并使用下方演示队伍登录；完成条件满足后再打开终点链接。"), h("div", { class: "test-link-row" }, [h("a", { class: "primary-small link-btn", href: data.start_url }, "模拟扫起点"), h("a", { class: "secondary-btn link-btn", href: data.finish_url }, "模拟扫终点")])]),
      h("article", {}, [h("p", { class: "eyebrow" }, "REVIEW"), h("h2", {}, "合照审核流程"), h("p", {}, "线上工作人员端只保留合照审核。游戏与NPC由现场人员在纸质手册盖章。"), h("a", { class: "secondary-btn link-btn", href: "/staff" }, "进入合照审核页")]),
      h("article", {}, [h("p", { class: "eyebrow" }, "CONTROL"), h("h2", {}, "总控流程"), h("p", {}, "总控密码继续单独保管；测试发布、纠错、补录和导出时向总控领取。"), h("a", { class: "secondary-btn link-btn", href: "/admin" }, "进入总控页")]),
    ]),
    h("section", { class: "test-section" }, [
      h("div", { class: "test-section-head" }, [h("div", {}, [h("p", { class: "eyebrow" }, "DEMO TEAMS"), h("h2", {}, "演示队伍账号")]), h("span", {}, "只列出私有配置指定队伍")]),
      h("div", { class: "table-scroll" }, h("table", { class: "admin-table test-table" }, [h("thead", {}, h("tr", {}, [h("th", {}, "队伍"), h("th", {}, "队长姓名"), h("th", {}, "队长学号"), h("th", {}, "成员"), h("th", {}, "快捷进入")])) , h("tbody", {}, teamRows)])),
    ]),
    h("section", { class: "test-section" }, [
      h("div", { class: "test-section-head" }, [h("div", {}, [h("p", { class: "eyebrow" }, "REVIEW ROLE"), h("h2", {}, "审核测试凭据")]), h("span", {}, "不提供游戏/NPC线上岗位码")]),
      h("div", { class: "table-scroll" }, h("table", { class: "admin-table test-table" }, [h("thead", {}, h("tr", {}, [h("th", {}, "岗位"), h("th", {}, "岗位码"), h("th", {}, "应有权限")])) , h("tbody", {}, roleRows)])),
    ]),
    h("section", { class: "test-section" }, [
      h("div", { class: "test-section-head" }, [h("div", {}, [h("p", { class: "eyebrow" }, "TEST PATH"), h("h2", {}, "建议按此顺序跑一遍")]), h("span", {}, "异常步骤也要记录")]),
      h("ol", { class: "test-path" }, testSteps.map(([number, title, description]) => h("li", {}, [h("span", {}, number), h("div", {}, [h("strong", {}, title), h("p", {}, description)])]))),
    ]),
    h("aside", { class: "test-report-note" }, [h("strong", {}, "发现问题时至少记录"), h("p", {}, "发生时间、测试人、设备与浏览器、队伍/岗位、网络状态、操作步骤、预期结果、实际结果、是否可复现，以及截图或报错文字。不要只写“打不开”或“没反应”。")]),
    footer(),
  ], { wide: true, title: "现场测试中心 · 燕园逐迹" });
}

async function refreshTestDashboard() {
  try {
    const data = await api("/api/test/dashboard");
    model.test_dashboard = data.test_dashboard;
    renderTestDashboard();
  } catch (error) {
    if (error.status === 401) boot(); else showToast(error.message, "error");
  }
}

function runStatusLabel(status) {
  return ({ ready: "等待起跑", running: "比赛中", finished: "已完赛", timed_out: "时间到" })[status] || status;
}

function syncTeamServerClock(state = teamState) {
  if (state?.server_time) teamServerOffset = state.server_time - Date.now() / 1000;
}

function teamAnswerCooldown(state = teamState) {
  const cooldown = state?.answer_cooldown || {};
  return {
    until: Number(cooldown.until || 0),
    remaining: Number(cooldown.remaining || 0),
  };
}

function cooldownControlAttrs(until, remaining, {
  baseDisabled = false,
  label = null,
  suffix = "秒后再试",
} = {}) {
  const dataset = {
    cooldownUntil: String(until || 0),
    cooldownBaseDisabled: baseDisabled ? "1" : "0",
  };
  if (label !== null) {
    dataset.cooldownLabel = label;
    dataset.cooldownSuffix = suffix;
  }
  return {
    disabled: baseDisabled || remaining > 0,
    dataset,
  };
}

function updateCooldownControls(serverNow = Date.now() / 1000 + teamServerOffset) {
  document.querySelectorAll("[data-cooldown-until]").forEach((element) => {
    const until = Number(element.dataset.cooldownUntil || 0);
    const remaining = until > 0 ? Math.max(0, Math.ceil(until - serverNow)) : 0;
    element.dataset.cooldownRemaining = String(remaining);
    if ("disabled" in element) {
      element.disabled = element.dataset.cooldownBaseDisabled === "1"
        || element.dataset.cooldownBusy === "1"
        || remaining > 0;
    }
    if (element.dataset.cooldownLabel !== undefined) {
      element.textContent = remaining > 0
        ? `${remaining}${element.dataset.cooldownSuffix || "秒后再试"}`
        : element.dataset.cooldownLabel;
    }
    if (element.dataset.cooldownLivePrefix !== undefined) {
      element.hidden = remaining <= 0;
      element.textContent = remaining > 0
        ? `${element.dataset.cooldownLivePrefix}${remaining}${element.dataset.cooldownLiveSuffix || ""}`
        : "";
    }
    if (element.dataset.cooldownHideAtZero === "1") element.hidden = remaining <= 0;
  });
}

function startClock() {
  clearInterval(clockTimer);
  syncTeamServerClock();
  const update = () => {
    const serverNow = Date.now() / 1000 + teamServerOffset;
    const target = document.querySelector("#liveTimer");
    if (target && teamState) {
      const run = teamState.run;
      if (!run.started_at) target.textContent = "--:--:--";
      else if (run.finished_at || run.timed_out_at) target.textContent = formatDuration(run.duration_seconds);
      else target.textContent = formatDuration(serverNow - run.started_at);
    }
    const fieldTestRemaining = document.querySelector("[data-field-test-until]");
    if (fieldTestRemaining) {
      const until = Number(fieldTestRemaining.dataset.fieldTestUntil || 0);
      const remaining = Math.max(0, Math.ceil(until - serverNow));
      fieldTestRemaining.textContent = remaining > 0
        ? `剩余 ${formatDuration(remaining)}`
        : "测试窗口已到期";
    }
    updateCooldownControls(serverNow);
  };
  update();
  clockTimer = setInterval(update, 1000);
}

function teamFingerprint(state) {
  return JSON.stringify({
    score: state.score,
    fieldTest: [Boolean(state.field_test?.active), state.field_test?.until || null],
    run: [state.run.status, state.run.started_at, state.run.finished_at, state.run.timed_out_at],
    answerCooldownUntil: state.answer_cooldown?.until || null,
    checkpoints: state.checkpoints.map((item) => [
      item.id,
      item.answer_correct,
      item.cooldown_until,
      item.photo_status,
      item.points_awarded,
      item.abandoned,
    ]),
    activities: state.activities.map((item) => [item.id, item.todo_checked, item.points_awarded]),
    story: [
      [state.story.order.unlocked, state.story.order.completed, state.story.order.attempts, state.story.order.cooldown_until],
      [state.story.easter.unlocked, state.story.easter.completed, state.story.easter.attempts, state.story.easter.cooldown_until],
      state.story.cards.map((item) => item.id),
    ],
    blockers: state.finish.blockers,
  });
}

function reviewFingerprint(queue = [], reasons = []) {
  return JSON.stringify({
    reasons,
    queue: queue.map((item) => [
      item.id,
      item.team_code,
      item.checkpoint_id,
      item.version,
      item.claimed_by,
      item.claim_expired,
      item.over_target,
    ]),
  });
}

function reviewerAssignmentFingerprint() {
  const item = model?.review_assignment;
  return JSON.stringify({
    paused: Boolean(model?.review_paused),
    total: Number(model?.review_total_pending || 0),
    waiting: Number(model?.review_waiting_count || 0),
    assignment: item ? [item.id, item.team_code, item.checkpoint_id, item.version, item.over_target] : null,
    reasons: model?.review_reasons || [],
  });
}

function adminFingerprint(dashboard, queue = [], archive = [], reasons = model?.review_reasons || []) {
  return JSON.stringify({
    gate: dashboard.gate,
    fieldTest: [
      Boolean(dashboard.field_test?.active),
      dashboard.field_test?.team_code || null,
      dashboard.field_test?.until || null,
    ],
    resultsPublished: dashboard.results_published,
    counts: [dashboard.team_count, dashboard.running_count, dashboard.finished_count, dashboard.pending_photos],
    ranking: dashboard.ranking.map((item) => [
      item.team_code,
      item.rank,
      item.status,
      item.score,
      item.started_at,
      item.finished_at,
    ]),
    review: reviewFingerprint(queue, reasons),
    archive: archive.map((item) => [
      item.id,
      item.selected,
      item.consented_count,
      item.member_count,
      item.all_consented,
    ]),
    audit: dashboard.recent_audit.map((item) => [item.id, item.action, item.actor_type, item.actor_id, item.created_at]),
  });
}

function updateReviewAges(queue = []) {
  for (const item of queue) {
    const card = document.querySelector(`[data-review-photo="${item.id}"]`);
    const age = document.querySelector(`[data-review-age="${item.id}"]`);
    if (age) {
      age.textContent = formatShortAge(item.age_seconds);
      age.className = item.over_target ? "age overdue" : "age";
    }
    card?.classList.toggle("overdue", Boolean(item.over_target));
  }
}

function updateAdminLiveFields(dashboard, queue = []) {
  for (const item of dashboard.ranking) {
    const duration = document.querySelector(`[data-admin-duration="${item.team_code}"]`);
    if (duration) duration.textContent = formatDuration(item.duration_seconds);
  }
  const oldest = document.querySelector("[data-admin-oldest] small");
  if (oldest) oldest.textContent = dashboard.oldest_pending_seconds
    ? `最久 ${formatShortAge(dashboard.oldest_pending_seconds)}`
    : "队列已清空";
  updateReviewAges(queue);
}

function beginTeamPolling() {
  clearInterval(pollTimer);
  pollTimer = setInterval(async () => {
    if (document.hidden || pollInFlight || !teamState || !model?.session || model.session.actor_type !== "team") return;
    pollInFlight = true;
    try {
      const data = await api("/api/team/state");
      const fingerprint = teamFingerprint(data.state);
      const alertFingerprint = JSON.stringify(data.state.alerts);
      if (alertFingerprint !== lastAlertFingerprint && data.state.alerts.length) {
        navigator.vibrate?.([120, 80, 120]);
        showToast("有合照未通过，请查看红色提醒。", "error");
      }
      lastAlertFingerprint = alertFingerprint;
      syncTeamServerClock(data.state);
      teamState = data.state;
      const selectedFile = [...document.querySelectorAll('input[type="file"]')]
        .some((input) => input.files?.length);
      if (fingerprint !== lastTeamFingerprint && !selectedFile) {
        const draft = captureTeamDraft();
        renderTeam({ animate: false, preserveScroll: true });
        restoreTeamDraft(draft);
      }
      await retryQueuedUploads();
    } catch (error) {
      if (error.status === 401) boot();
    } finally {
      pollInFlight = false;
    }
  }, 3000);
}

function captureTeamDraft() {
  const fields = [...document.querySelectorAll("[data-team-draft-key]")];
  const active = document.activeElement;
  return {
    values: Object.fromEntries(fields.map((field) => [field.dataset.teamDraftKey, field.value])),
    activeKey: active?.dataset?.teamDraftKey || null,
    selectionStart: active?.selectionStart ?? null,
    selectionEnd: active?.selectionEnd ?? null,
  };
}

function restoreTeamDraft(draft) {
  if (!draft) return;
  document.querySelectorAll("[data-team-draft-key]").forEach((field) => {
    const key = field.dataset.teamDraftKey;
    if (Object.prototype.hasOwnProperty.call(draft.values, key)) field.value = draft.values[key];
  });
  if (!draft.activeKey) return;
  const active = [...document.querySelectorAll("[data-team-draft-key]")]
    .find((field) => field.dataset.teamDraftKey === draft.activeKey);
  if (!active || active.disabled) return;
  active.focus({ preventScroll: true });
  if (draft.selectionStart !== null && active.setSelectionRange) {
    active.setSelectionRange(draft.selectionStart, draft.selectionEnd);
  }
}

function summaryCard(state) {
  const mandatoryDone = state.checkpoints.filter((item) => item.kind === "mandatory" && item.completed).length;
  const pending = state.checkpoints.filter((item) => item.photo_status === "pending").length;
  return h("section", { class: "summary-card" }, [
    h("div", { class: "summary-top" }, [
      h("div", {}, [
        h("p", { class: "summary-label" }, state.team.name),
        h("p", { class: "team-code" }, `${state.team.code} · ${state.team.members.join(" / ")}`),
      ]),
      h("span", { class: `run-chip ${state.run.status}` }, runStatusLabel(state.run.status)),
    ]),
    h("div", { class: "metric-grid" }, [
      h("div", { class: "metric" }, [h("span", {}, "用时"), h("strong", { id: "liveTimer" }, formatDuration(state.run.duration_seconds))]),
      h("div", { class: "metric" }, [h("span", {}, "确认分数"), h("strong", {}, `${state.score}`), h("small", {}, "/ 36")]),
      h("div", { class: "metric" }, [h("span", {}, "必过点"), h("strong", {}, `${mandatoryDone}`), h("small", {}, "/ 6")]),
    ]),
    h("div", { class: `progress-line done-${mandatoryDone}` }, [h("span")]),
    pending ? h("p", { class: "summary-note" }, `${pending} 张合照正在审核；可以继续前往其他点位。`) : null,
  ]);
}

function globalAnswerCooldownNotice() {
  const cooldown = teamAnswerCooldown();
  if (cooldown.remaining <= 0) return null;
  return h("section", {
    class: "global-cooldown-notice",
    role: "status",
    dataset: {
      cooldownUntil: String(cooldown.until),
      cooldownHideAtZero: "1",
    },
  }, [
    h("span", { class: "global-cooldown-icon", "aria-hidden": "true" }, "⏱"),
    h("div", {}, [
      h("strong", {}, "全队答题冷却中"),
      h("p", {
        dataset: {
          cooldownUntil: String(cooldown.until),
          cooldownLivePrefix: "所有题目暂时锁定，",
          cooldownLiveSuffix: "秒后自动恢复。",
        },
      }, `所有题目暂时锁定，${cooldown.remaining}秒后自动恢复。`),
    ]),
  ]);
}

function alertCards(alerts) {
  if (!alerts.length) return null;
  return h("section", { class: "alert-stack" }, alerts.map((item) =>
    h("article", { class: "alert-card" }, [
      h("strong", {}, `${item.title} · 合照未通过`),
      h("p", {}, item.reason),
      item.note ? h("p", { class: "small" }, `审核备注：${item.note}`) : null,
      h("button", {
        class: "alert-reupload-btn",
        type: "button",
        onclick: () => {
          prioritizedCheckpointId = item.checkpoint_id;
          activeTeamTab = "checkpoints";
          renderTeam({ animate: false, preserveScroll: false });
          requestAnimationFrame(() => requestAnimationFrame(() => {
            document.querySelector(`[data-checkpoint='${item.checkpoint_id}']`)
              ?.scrollIntoView({ behavior: "smooth", block: "start" });
          }));
        },
      }, [h("span", { "aria-hidden": "true" }, "↻"), "去重新上传"]),
    ])
  ));
}

function teamTabs() {
  const activitiesRemaining = teamState.activities.filter((item) => !item.todo_checked).length;
  const tabs = [
    ["checkpoints", "点位", "9"],
    ["story", "剧情", teamState.story.cards.length],
    ["activities", "游戏与NPC", String(activitiesRemaining)],
    ["finish", "终点", teamState.finish.blockers.length || ""],
  ];
  return h("nav", { class: "tabbar", ariaLabel: "队伍页面" }, tabs.map(([id, label, count]) =>
    h("button", {
      class: activeTeamTab === id ? "active" : "",
      type: "button",
      onclick: () => { activeTeamTab = id; renderTeam(); window.scrollTo({ top: 0, behavior: "smooth" }); },
    }, [h("span", {}, label), count !== "" ? h("small", {}, count) : null])
  ));
}

function checkpointStatus(item) {
  if (item.completed) return ["approved", "已通过"];
  if (item.abandoned) return ["abandoned", "已放弃"];
  if (item.photo_status === "rejected") return ["rejected", "需重拍"];
  if (item.photo_status === "pending") return ["pending", "审核中"];
  if (item.answer_correct) return ["answered", "待合照"];
  return ["none", "未答题"];
}

function renderQuestionImages(images) {
  if (!Array.isArray(images) || !images.length) return null;
  return h("div", { class: `question-image-gallery ${images.length > 1 ? "multiple" : "single"}` }, images.map((image, index) => {
    const loadStatus = h("span", { class: "question-image-load-status", role: "status" }, "正在载入题图…");
    const img = h("img", {
      src: image.src,
      alt: image.alt || "",
      loading: "lazy",
      decoding: "async",
      onload: () => {
        img.classList.add("loaded");
        loadStatus.hidden = true;
      },
      onerror: () => {
        img.hidden = true;
        loadStatus.textContent = "题图载入失败，请刷新后重试";
        loadStatus.classList.add("failed");
      },
    });
    const button = h("button", {
      class: `question-image-button fit-${image.fit === "cover" ? "cover" : "contain"}`,
      type: "button",
      "aria-label": image.alt ? `查看题图大图：${image.alt}` : "查看题图大图",
      onclick: () => openQuestionImage(images, index),
    }, [img, loadStatus, h("span", { class: "question-image-zoom-hint", "aria-hidden": "true" }, "⌕ 查看大图")]);
    return h("figure", { class: "question-image" }, [
      button,
      image.caption ? h("figcaption", {}, image.caption) : null,
    ]);
  }));
}

function openQuestionImage(images, startIndex = 0) {
  const gallery = images.filter((image) => image?.src);
  if (!gallery.length) return;
  let currentIndex = Math.min(Math.max(startIndex, 0), gallery.length - 1);
  let zoomStep = 0;
  const zoomLevels = [1, 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 1.8, 1.9, 2];
  const dialog = h("dialog", {
    class: "question-image-dialog",
    "aria-label": "题图大图查看器",
  });
  const fullImage = h("img", { class: "question-image-full", decoding: "async", draggable: false });
  const stage = h("div", { class: "question-image-stage" }, fullImage);
  const caption = h("p");
  const previous = h("button", { type: "button" }, "上一张");
  const next = h("button", { type: "button" }, "下一张");
  const zoomOut = h("button", { type: "button", "aria-label": "缩小题图" }, "−");
  const zoomLabel = h("span");
  const zoomIn = h("button", { type: "button", "aria-label": "放大题图" }, "+");
  let activePan = null;

  const hasPanRoom = () => (
    stage.scrollWidth > stage.clientWidth || stage.scrollHeight > stage.clientHeight
  );

  const endPan = (kind = null, id = null) => {
    if (!activePan) return;
    if (kind && (activePan.kind !== kind || (id !== null && activePan.id !== id))) return;
    try {
      if (activePan.kind === "pointer" && stage.hasPointerCapture?.(activePan.id)) {
        stage.releasePointerCapture(activePan.id);
      }
    } catch (_) {
      // The pointer may already have been released by the browser.
    }
    activePan = null;
    stage.classList.remove("is-panning");
  };

  const beginPan = (kind, id, clientX, clientY, event) => {
    if (activePan || !hasPanRoom()) return false;
    activePan = {
      kind,
      id,
      clientX,
      clientY,
      scrollLeft: stage.scrollLeft,
      scrollTop: stage.scrollTop,
    };
    if (kind === "pointer") {
      try { stage.setPointerCapture?.(id); } catch (_) { /* Older WebKit may not support capture here. */ }
    }
    stage.classList.add("is-panning");
    if (event?.cancelable) event.preventDefault();
    return true;
  };

  const movePan = (kind, id, clientX, clientY, event) => {
    if (!activePan || activePan.kind !== kind || activePan.id !== id) return;
    stage.scrollLeft = activePan.scrollLeft - (clientX - activePan.clientX);
    stage.scrollTop = activePan.scrollTop - (clientY - activePan.clientY);
    if (event?.cancelable) event.preventDefault();
  };

  const findTouch = (touches, id) => {
    for (let index = 0; index < touches.length; index += 1) {
      if (touches[index].identifier === id) return touches[index];
    }
    return null;
  };

  const applyZoom = (preserveCenter = false) => {
    const level = zoomLevels[zoomStep];
    stage.classList.toggle("is-zoomed", zoomStep > 0);
    if (zoomStep === 0) endPan();
    zoomOut.disabled = zoomStep === 0;
    zoomIn.disabled = zoomStep === zoomLevels.length - 1;
    zoomLabel.textContent = zoomStep === 0 ? "适应" : `${Math.round(level * 100)}%`;
    if (!fullImage.naturalWidth || !fullImage.naturalHeight || !stage.clientWidth || !stage.clientHeight) return;
    const centerX = preserveCenter && stage.scrollWidth
      ? (stage.scrollLeft + stage.clientWidth / 2) / stage.scrollWidth
      : .5;
    const centerY = preserveCenter && stage.scrollHeight
      ? (stage.scrollTop + stage.clientHeight / 2) / stage.scrollHeight
      : .5;
    const style = getComputedStyle(stage);
    const innerWidth = stage.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
    const innerHeight = stage.clientHeight - parseFloat(style.paddingTop) - parseFloat(style.paddingBottom);
    const fit = Math.min(1, innerWidth / fullImage.naturalWidth, innerHeight / fullImage.naturalHeight);
    fullImage.style.width = `${Math.max(1, Math.round(fullImage.naturalWidth * fit * level))}px`;
    fullImage.style.height = `${Math.max(1, Math.round(fullImage.naturalHeight * fit * level))}px`;
    fullImage.style.maxWidth = "none";
    fullImage.style.maxHeight = "none";
    requestAnimationFrame(() => {
      stage.scrollLeft = Math.max(0, stage.scrollWidth * centerX - stage.clientWidth / 2);
      stage.scrollTop = Math.max(0, stage.scrollHeight * centerY - stage.clientHeight / 2);
    });
  };

  const loadCurrentImage = () => {
    const image = gallery[currentIndex];
    endPan();
    const initialZoom = Math.max(1, Math.min(zoomLevels[zoomLevels.length - 1], Number(image.initialZoom) || 1));
    zoomStep = zoomLevels.reduce((best, level, index) => (
      Math.abs(level - initialZoom) < Math.abs(zoomLevels[best] - initialZoom) ? index : best
    ), 0);
    fullImage.alt = image.alt || "";
    fullImage.onload = () => {
      stage.scrollTo(0, 0);
      applyZoom(false);
    };
    fullImage.src = image.src;
    const baseCaption = image.caption
      ? image.caption.replace(/\s*·\s*点击查看大图$/, "")
      : "使用右侧按钮以 10% 的步进缩放题图";
    caption.textContent = `${baseCaption} · 放大后可拖动查看细节`;
    previous.hidden = gallery.length <= 1;
    next.hidden = gallery.length <= 1;
    previous.disabled = currentIndex === 0;
    next.disabled = currentIndex === gallery.length - 1;
    applyZoom(false);
  };

  previous.addEventListener("click", () => {
    if (currentIndex > 0) {
      currentIndex -= 1;
      loadCurrentImage();
    }
  });
  next.addEventListener("click", () => {
    if (currentIndex < gallery.length - 1) {
      currentIndex += 1;
      loadCurrentImage();
    }
  });
  zoomOut.addEventListener("click", () => {
    if (zoomStep > 0) {
      zoomStep -= 1;
      applyZoom(true);
    }
  });
  zoomIn.addEventListener("click", () => {
    if (zoomStep < zoomLevels.length - 1) {
      zoomStep += 1;
      applyZoom(true);
    }
  });
  stage.addEventListener("pointerdown", (event) => {
    if (event.isPrimary === false || (event.pointerType === "mouse" && event.button !== 0)) return;
    beginPan("pointer", event.pointerId, event.clientX, event.clientY, event);
  });
  stage.addEventListener("pointermove", (event) => {
    movePan("pointer", event.pointerId, event.clientX, event.clientY, event);
  });
  stage.addEventListener("pointerup", (event) => endPan("pointer", event.pointerId));
  stage.addEventListener("pointercancel", (event) => endPan("pointer", event.pointerId));
  stage.addEventListener("lostpointercapture", (event) => endPan("pointer", event.pointerId));

  // Some WeChat and older Safari webviews expose incomplete pointer events.
  // Keep touch and mouse fallbacks so a zoomed image can always be dragged.
  stage.addEventListener("touchstart", (event) => {
    if (event.touches.length !== 1) return;
    if (activePan?.kind === "pointer") endPan("pointer", activePan.id);
    if (activePan) return;
    const touch = event.touches[0];
    beginPan("touch", touch.identifier, touch.clientX, touch.clientY, event);
  }, { passive: false });
  stage.addEventListener("touchmove", (event) => {
    if (!activePan || activePan.kind !== "touch") return;
    const touch = findTouch(event.touches, activePan.id);
    if (touch) movePan("touch", touch.identifier, touch.clientX, touch.clientY, event);
  }, { passive: false });
  stage.addEventListener("touchend", (event) => {
    if (!activePan || activePan.kind !== "touch") return;
    const stillActive = Boolean(findTouch(event.touches, activePan.id));
    if (!stillActive) endPan("touch", activePan.id);
  });
  stage.addEventListener("touchcancel", () => {
    if (activePan?.kind === "touch") endPan("touch", activePan.id);
  });

  stage.addEventListener("mousedown", (event) => {
    if (event.button !== 0) return;
    if (activePan?.kind === "pointer") endPan("pointer", activePan.id);
    if (activePan) return;
    beginPan("mouse", "mouse", event.clientX, event.clientY, event);
  });
  const onMouseMove = (event) => movePan("mouse", "mouse", event.clientX, event.clientY, event);
  const onMouseUp = () => {
    if (activePan?.kind === "mouse") endPan("mouse", "mouse");
  };
  window.addEventListener("mousemove", onMouseMove);
  window.addEventListener("mouseup", onMouseUp);

  dialog.append(
    h("header", { class: "question-image-dialog-head" }, [
      h("button", { class: "image-dialog-close", type: "button", onclick: () => dialog.close(), "aria-label": "关闭题图大图" }, "关闭"),
    ]),
    stage,
    h("footer", { class: "question-image-dialog-foot" }, [
      h("div", { class: "image-dialog-paging" }, [previous, next]),
      caption,
      h("div", { class: "image-dialog-zoom", "aria-label": "图片缩放" }, [zoomOut, zoomLabel, zoomIn]),
    ])
  );

  dialog.addEventListener("click", (event) => {
    if (event.target === dialog) dialog.close();
  });
  const onResize = () => requestAnimationFrame(() => applyZoom(false));
  window.addEventListener("resize", onResize);
  dialog.addEventListener("close", () => {
    endPan();
    window.removeEventListener("resize", onResize);
    window.removeEventListener("mousemove", onMouseMove);
    window.removeEventListener("mouseup", onMouseUp);
    dialog.remove();
  }, { once: true });
  loadCurrentImage();
  document.body.append(dialog);
  dialog.showModal();
}

function checkpointCard(item) {
  const [status, label] = checkpointStatus(item);
  const message = h("p", { class: "inline-message", role: "status" }, "");
  const content = [
    h("div", { class: "checkpoint-head" }, [
      h("div", {}, [
        h("p", { class: "checkpoint-id" }, `${item.kind === "mandatory" ? "必过" : "隐藏"} · ${item.id}`),
        h("h3", {}, item.title),
      ]),
      h("span", { class: `status-chip ${status}` }, label),
    ]),
    h("p", { class: "location-hint" }, item.location_hint),
    h("div", { class: "prompt-box" }, h("p", {}, item.prompt)),
    renderQuestionImages(item.images),
  ];

  const canAct = teamState.run.status === "running";
  const answerCooldown = teamAnswerCooldown();
  if (!item.answer_correct) {
    const answer = h("input", {
      placeholder: "输入现场观察到的答案",
      autocomplete: "off",
      ...cooldownControlAttrs(answerCooldown.until, answerCooldown.remaining, { baseDisabled: !canAct }),
    });
    answer.dataset.teamDraftKey = `checkpoint-answer:${item.id}`;
    const submit = h("button", {
      class: "mini-btn",
      type: "submit",
      ...cooldownControlAttrs(answerCooldown.until, answerCooldown.remaining, {
        baseDisabled: !canAct,
        label: "提交答案",
      }),
    }, answerCooldown.remaining ? `${answerCooldown.remaining}秒后再试` : "提交答案");
    const form = h("form", {
      class: "answer-row",
      onsubmit: async (evt) => {
        evt.preventDefault();
        submit.dataset.cooldownBusy = "1";
        submit.disabled = true;
        message.textContent = "正在判答…";
        try {
          const data = await api(`/api/team/checkpoints/${item.id}/answer`, {
            method: "POST",
            json: { answer: answer.value },
            operationId: operationId(`answer-${item.id}`),
          });
          teamState = data.state;
          showToast(data.result.message, data.result.correct ? "ok" : "error");
          renderTeam();
        } catch (error) {
          message.textContent = error.message;
          if (error.data?.cooldown_remaining) await refreshTeamState();
        } finally {
          delete submit.dataset.cooldownBusy;
          if (submit.isConnected) updateCooldownControls();
        }
      },
    }, [answer, submit]);
    content.push(form);
  } else {
    content.push(h("div", { class: "answer-pass" }, [h("span", {}, "✓"), h("p", {}, item.story ? "合照已上传，剧情可以展开；点位分数将在审核通过后确认。" : "观察题已通过，请上传全队合照后展开剧情；点位分数将在审核通过后确认。") ]));
  }

  if (item.story) {
    content.push(h("details", { class: "story-slip" }, [
      h("summary", {}, "展开这一段社羲日记"),
      h("p", {}, item.story),
    ]));
  }

  if (item.answer_correct && !item.completed && canAct && item.photo_status !== "pending") {
    const fileInput = h("input", { type: "file", accept: "image/*", capture: "environment", required: true });
    const upload = h("button", { class: "photo-btn", type: "submit" }, item.photo_status === "rejected" ? "重新上传全队合照" : "上传全队合照");
    const photoForm = h("form", {
      class: "photo-form",
      onsubmit: async (evt) => {
        evt.preventDefault();
        const file = fileInput.files?.[0];
        if (!file) return;
        upload.disabled = true;
        upload.textContent = "正在压缩照片…";
        const op = operationId(`photo-${item.id}`);
        try {
          const blob = await compressImage(file);
          upload.textContent = "正在上传…";
          const data = await uploadPhoto(item.id, blob, op);
          teamState = data.state;
          showToast("合照已进入审核队列，剧情已经解锁，可以继续前往下一点。", "ok");
          renderTeam();
        } catch (error) {
          if (error.network || (error.status && error.status >= 500)) {
            try {
              const blob = await compressImage(file);
              await queuePhotoUpload(item.id, blob, op);
              showToast("网络中断，照片已保存在本机并会自动续传。", "warn");
              message.textContent = "照片已进入本机待传队列，请不要清理浏览器数据。";
            } catch (queueError) {
              message.textContent = queueError.message;
            }
          } else {
            message.textContent = error.message;
          }
        } finally {
          upload.disabled = false;
          upload.textContent = item.photo_status === "rejected" ? "重新上传全队合照" : "上传全队合照";
        }
      },
    }, [fileInput, upload, h("p", { class: "photo-hint" }, "请确保点位可辨、全员入镜、画面清晰。")]);
    content.push(photoForm);
  }

  if (item.photo_status === "pending") {
    content.push(h("div", { class: "review-state pending" }, [h("span", { class: "pulse-dot" }), h("div", {}, [h("strong", {}, "合照审核中"), h("p", {}, "目标2分钟内处理；队伍可以继续跑点。")])]));
  }
  if (item.photo_status === "rejected" && item.photo) {
    content.push(h("div", { class: "review-state rejected" }, [
      h("strong", {}, `未通过：${item.photo.rejection_reason || "请重新拍摄"}`),
      item.photo.rejection_note ? h("p", {}, item.photo.rejection_note) : null,
    ]));
  }
  if (item.completed) {
    content.push(h("div", { class: "review-state approved" }, [h("span", {}, "✓"), h("strong", {}, `双重核验通过 · +${item.points_awarded}分`)]));
  }
  if (item.kind === "hidden" && ["pending", "rejected"].includes(item.photo_status) && canAct) {
    content.push(h("div", { class: "abandon-choice" }, [
      h("p", {}, "你们也可以选择……"),
      h("button", {
        class: "abandon-point-btn",
        type: "button",
        onclick: () => abandonCheckpoint(item),
      }, "不等待此选做点，放弃本次积分"),
    ]));
  }
  if (item.abandoned) {
    content.push(h("p", { class: "abandoned-note" }, "此隐藏点已放弃，不阻塞终点；仍可重新上传合照恢复挑战。"));
  }
  content.push(message);
  return h("article", { class: `checkpoint-card ${item.kind} status-${status}`, dataset: { checkpoint: item.id } }, content);
}

async function abandonCheckpoint(item) {
  const accepted = await confirmInApp({
    title: `放弃“${item.title}”？`,
    message: "该隐藏点将不计分，但不再阻塞终点。",
    confirmLabel: "确认放弃",
    danger: true,
  });
  if (!accepted) return;
  try {
    const data = await api(`/api/team/checkpoints/${item.id}/abandon`, {
      method: "POST", json: {}, operationId: operationId(`abandon-${item.id}`),
    });
    teamState = data.state;
    showToast("已放弃该隐藏点。", "warn");
    renderTeam({ animate: false, preserveScroll: true });
  } catch (error) {
    showToast(error.message, "error");
  }
}

function checkpointMapCard() {
  const mapImage = {
    src: "/static/assets/questions/mandatory-checkpoints-map.png",
    alt: "标注遥感楼、慈济寺、石雕五供、翻尾石鱼、李大钊像和蔡元培像的必过点位地图",
    caption: "必过点位地图 · 点击查看大图",
    fit: "contain",
    initialZoom: 1.5,
  };
  return h("section", { class: "checkpoint-map-card", "aria-label": "必过点位地图" }, [
    h("div", { class: "checkpoint-map-head" }, [
      h("div", {}, [
        h("p", { class: "eyebrow" }, "路线参考"),
        h("h2", {}, "必过点位地图"),
        h("p", {}, "点击后会自动放大，可直接拖动、缩放查看细节。"),
      ]),
      h("span", {}, "6 个必过点"),
    ]),
    renderQuestionImages([mapImage]),
  ]);
}

function renderCheckpoints() {
  let priority = teamState.checkpoints.find((item) => item.id === prioritizedCheckpointId);
  if (!priority || priority.photo_status !== "rejected") {
    prioritizedCheckpointId = null;
    priority = null;
  }
  const remaining = teamState.checkpoints.filter((item) => item.id !== priority?.id);
  const mandatory = remaining.filter((item) => item.kind === "mandatory");
  const hidden = remaining.filter((item) => item.kind === "hidden");
  return h("section", { class: "team-section" }, [
    sectionHead("顺序不限", "九处燕园印记", "答对观察题——上传全队在该点位的合照——展开剧情——前往下一个点位。合照审核通过后计入得分。"),
    priority ? h("section", { class: "checkpoint-priority", ariaLabel: "优先处理的驳回点位" }, [
      h("div", { class: "checkpoint-priority-head" }, [
        h("span", { "aria-hidden": "true" }, "↻"),
        h("div", {}, [
          h("strong", {}, "补拍 清单"),
        ]),
      ]),
      checkpointCard(priority),
    ]) : null,
    checkpointMapCard(),
    h("div", { class: "checkpoint-list" }, mandatory.map(checkpointCard)),
    h("div", { class: "subsection-head" }, [h("div", {}, [h("p", { class: "eyebrow" }, "选做加分"), h("h2", {}, "隐藏点位")]), h("span", {}, "每处 3 分")]),
    h("div", { class: "checkpoint-list" }, hidden.map(checkpointCard)),
  ]);
}

function renderStory() {
  const cards = teamState.story.cards;
  const orderState = teamState.story.order;
  const answerCooldown = teamAnswerCooldown();
  storyOrder = storyOrder.filter((id) => cards.some((card) => card.id === id));
  const selected = new Map(storyOrder.map((id, index) => [id, index + 1]));
  const cardNodes = cards.map((card) => h("button", {
    class: `story-card ${selected.has(card.id) ? "selected" : ""}`,
    type: "button",
    ...cooldownControlAttrs(answerCooldown.until, answerCooldown.remaining, {
      baseDisabled: orderState.completed,
    }),
    onclick: () => {
      if (selected.has(card.id)) storyOrder = storyOrder.filter((id) => id !== card.id);
      else storyOrder.push(card.id);
      renderTeam();
    },
  }, [
    h("span", { class: "story-number" }, selected.get(card.id) || "·"),
    h("span", { class: "story-copy" }, card.text),
  ]));
  const orderMessage = h("p", { class: "inline-message" }, "");
  const orderPanel = !orderState.unlocked
    ? h("section", { class: "bonus-panel collection-panel" }, [
        h("div", { class: "bonus-title" }, [
          h("span", {}, `${cards.length}/6`),
          h("div", {}, h("h3", {}, "已收集的社羲日记")),
        ]),
        cards.length
          ? h("div", { class: "story-grid" }, cards.map((card) => h("article", { class: "story-card collected" }, [
              h("span", { class: "story-number" }, "·"),
              h("span", { class: "story-copy" }, card.text),
            ])))
          : null,
        h("p", { class: "collection-lock" }, "集齐六段后开放时间排序与剧情彩蛋。"),
      ])
    : h("section", { class: `bonus-panel ${orderState.completed ? "complete" : ""}` }, [
        h("div", { class: "bonus-title" }, [h("span", {}, "+2"), h("div", {}, [h("h3", {}, "为六段日记排出时间顺序"), h("p", {}, "按你认为的先后顺序依次点击卡片。")])]),
        h("div", { class: "story-grid" }, cardNodes),
        orderState.completed
          ? h("p", { class: "success-line" }, "✓ 排序正确，已获得2分")
          : h("div", { class: "bonus-actions" }, [
              h("button", {
                class: "secondary-btn",
                type: "button",
                ...cooldownControlAttrs(answerCooldown.until, answerCooldown.remaining),
                onclick: () => { storyOrder = []; renderTeam(); },
              }, "重置"),
              h("button", {
                class: "primary-small",
                type: "button",
                ...cooldownControlAttrs(answerCooldown.until, answerCooldown.remaining, {
                  baseDisabled: storyOrder.length !== 6,
                  label: "提交排序",
                }),
                onclick: async (event) => {
                  const button = event.currentTarget;
                  button.dataset.cooldownBusy = "1";
                  button.disabled = true;
                  try {
                    const data = await api("/api/team/story/order", {
                      method: "POST", json: { order: storyOrder }, operationId: operationId("story-order"),
                    });
                    teamState = data.state;
                    showToast(data.result.message, data.result.correct ? "ok" : "error");
                    renderTeam();
                  } catch (error) {
                    orderMessage.textContent = error.message;
                    if (error.data?.cooldown_remaining) await refreshTeamState();
                  } finally {
                    delete button.dataset.cooldownBusy;
                    if (button.isConnected) updateCooldownControls();
                  }
                },
              }, answerCooldown.remaining ? `${answerCooldown.remaining}秒后再试` : "提交排序"),
            ]),
        answerCooldown.remaining > 0 ? h("p", {
          class: "cooldown-lock",
          role: "status",
          dataset: {
            cooldownUntil: String(answerCooldown.until || 0),
            cooldownLivePrefix: "全队答题冷却中，",
            cooldownLiveSuffix: "秒后可重新调整排序。",
          },
        }, `全队答题冷却中，${answerCooldown.remaining}秒后可重新调整排序。`) : null,
        orderMessage,
      ]);

  const easterMessage = h("p", { class: "inline-message" }, "");
  const easterState = teamState.story.easter;
  const easterInput = h("input", {
    placeholder: "输入你发现的隐藏文字",
    autocomplete: "off",
    ...cooldownControlAttrs(answerCooldown.until, answerCooldown.remaining, {
      baseDisabled: easterState.completed,
    }),
  });
  easterInput.dataset.teamDraftKey = "story-easter-answer";
  const easterSubmit = h("button", {
    class: "mini-btn",
    type: "submit",
    ...cooldownControlAttrs(answerCooldown.until, answerCooldown.remaining, {
      baseDisabled: easterState.completed,
      label: "提交彩蛋",
    }),
  }, answerCooldown.remaining ? `${answerCooldown.remaining}秒后再试` : "提交彩蛋");
  const easterPanel = easterState.unlocked ? h("section", { class: `bonus-panel brass ${easterState.completed ? "complete" : ""}` }, [
    h("div", { class: "bonus-title" }, [h("span", {}, "+1"), h("div", {}, h("h3", {}, "剧情里还藏着一句话"))]),
    easterState.completed
      ? h("p", { class: "success-line" }, "✓ 彩蛋正确，已获得1分")
      : h("form", {
          class: "answer-row",
          onsubmit: async (evt) => {
            evt.preventDefault();
            easterSubmit.dataset.cooldownBusy = "1";
            easterSubmit.disabled = true;
            try {
              const data = await api("/api/team/story/easter", {
                method: "POST", json: { answer: easterInput.value }, operationId: operationId("story-easter"),
              });
              teamState = data.state;
              showToast(data.result.message, data.result.correct ? "ok" : "error");
              renderTeam();
            } catch (error) {
              easterMessage.textContent = error.message;
              if (error.data?.cooldown_remaining) await refreshTeamState();
            } finally {
              delete easterSubmit.dataset.cooldownBusy;
              if (easterSubmit.isConnected) updateCooldownControls();
            }
          },
        }, [easterInput, easterSubmit]),
    answerCooldown.remaining > 0 ? h("p", {
      class: "cooldown-lock",
      role: "status",
      dataset: {
        cooldownUntil: String(answerCooldown.until || 0),
        cooldownLivePrefix: "全队答题冷却中，",
        cooldownLiveSuffix: "秒后可重试彩蛋。",
      },
    }, `全队答题冷却中，${answerCooldown.remaining}秒后可重试彩蛋。`) : null,
    easterMessage,
  ]) : null;

  return h("section", { class: "team-section" }, [
    sectionHead("燕园拾迹", "社羲的一天", "合照上传成功后，剧情会收入这里。"),
    orderPanel,
    easterPanel,
  ]);
}

async function toggleActivityTodo(item, button) {
  button.disabled = true;
  try {
    const data = await api(`/api/team/activities/${item.id}/todo`, {
      method: "POST",
      json: { checked: !item.todo_checked },
      operationId: operationId(`activity-todo-${item.id}`),
    });
    teamState = data.state;
    showToast(data.result.message, data.result.checked ? "ok" : "warn");
    renderTeam({ animate: false, preserveScroll: true });
    requestAnimationFrame(() => {
      document.querySelector(`[data-activity='${item.id}'] .activity-todo-toggle`)
        ?.focus({ preventScroll: true });
    });
  } catch (error) {
    button.disabled = false;
    showToast(error.message, "error");
  }
}

function activityTodoCard(item) {
  const checked = Boolean(item.todo_checked);
  const canToggle = teamState.run.status === "running" && !item.completed;
  const checkLabel = item.completed
    ? "总控已补录"
    : checked
      ? "已确认盖章"
      : "盖章后打勾";
  const toggle = h("button", {
    class: `activity-todo-toggle ${checked ? "checked" : ""}`,
    type: "button",
    "aria-pressed": checked ? "true" : "false",
    "aria-label": `${item.title}：${checkLabel}`,
    disabled: !canToggle,
    onclick: () => toggleActivityTodo(item, toggle),
  }, [
    h("span", { class: "activity-checkmark", "aria-hidden": "true" }, checked ? "✓" : ""),
    h("span", { class: "activity-check-label" }, checkLabel),
  ]);
  return h("article", {
    class: `activity-card ${checked ? "todo-checked" : ""} ${item.completed ? "complete" : ""}`,
    dataset: { activity: item.id },
  }, [
    h("div", { class: "activity-icon" }, item.kind === "npc" ? "NPC" : "GAME"),
    h("div", { class: "activity-copy" }, [
      h("p", { class: "checkpoint-id" }, item.kind === "npc" ? "神秘来客" : "定点游戏"),
      h("h3", {}, item.title),
      h("p", {}, item.location),
      item.success_label ? h("small", {}, item.success_label) : null,
    ]),
    h("div", { class: "activity-action" }, [
      toggle,
      item.completed ? h("span", { class: "activity-score-note" }, `成绩 +${item.points_awarded}`) : null,
    ]),
    renderQuestionImages(item.images),
  ]);
}

function renderActivities() {
  const identity = teamState.event.npc_identity || {};
  const indexed = teamState.activities.map((item, index) => ({ item, index }));
  indexed.sort((left, right) => (
    Number(Boolean(left.item.todo_checked)) - Number(Boolean(right.item.todo_checked))
    || left.index - right.index
  ));
  const activities = indexed.map(({ item }) => item);
  const checkedCount = teamState.activities.filter((item) => item.todo_checked).length;
  return h("section", { class: "team-section" }, [
    sectionHead("现场互动", "游戏与神秘来客", "完成并确认纸质手册已经盖章后，在网页中打勾。未完成项目会自动排在最上面；勾选只用于整理待办，不直接计分。"),
    h("section", { class: "activity-todo-summary", ariaLabel: "线下项目待办进度" }, [
      h("div", {}, [
        h("span", {}, "线下盖章待办"),
        h("strong", {}, `${checkedCount} / ${teamState.activities.length}`),
      ]),
      h("div", { class: "activity-todo-progress" }, [
        h("span", { style: `width:${teamState.activities.length ? checkedCount / teamState.activities.length * 100 : 0}%` }),
      ]),
      h("p", {}, checkedCount === teamState.activities.length ? "全部项目都已确认盖章。" : `还有 ${teamState.activities.length - checkedCount} 项待完成。`),
    ]),
    h("article", { class: "npc-callout" }, [
      h("img", { src: "/static/assets/mascot-sheep.png", alt: "社羲" }),
      h("div", {}, [
        h("p", { class: "eyebrow" }, "NPC识别方式"),
        h("h3", {}, `寻找身穿${identity.clothing || "系衫"}的人`),
        h("dl", {}, [
          h("div", {}, [h("dt", {}, "你问"), h("dd", {}, `“${identity.player_phrase || "这里有社会吗？"}”`)]),
          h("div", {}, [h("dt", {}, "对方答"), h("dd", {}, `“${identity.npc_reply || "有人就有！"}”`)]),
        ]),
      ]),
    ]),
    h("div", { class: "activity-list" }, activities.map(activityTodoCard)),
    h("aside", { class: "paper-fallback" }, [
      h("strong", {}, "网页勾选不等于获得分数"),
      h("p", {}, "最终仍以纸质手册上的盖章为准。到达终点后由总控核对并补录1分或2分；补录后该项目会锁定为完成。"),
    ]),
  ]);
}

function renderFinish() {
  const run = teamState.run;
  if (run.status === "finished") {
    return h("section", { class: "team-section" }, [
      sectionHead("燕园归来", "本队已经完赛", "成绩将在所有队伍结算后统一发布。"),
      h("article", { class: "finish-ticket" }, [
        h("img", { src: "/static/assets/mascot-sheep.png", alt: "社羲" }),
        h("p", { class: "eyebrow" }, "完成凭证"),
        h("h2", {}, teamState.team.name),
        h("div", { class: "ticket-metrics" }, [
          h("div", {}, [h("span", {}, "总分"), h("strong", {}, `${teamState.score} / 36`)]),
          h("div", {}, [h("span", {}, "用时"), h("strong", {}, formatDuration(run.duration_seconds))]),
        ]),
        teamState.personal_result
          ? h("div", { class: "personal-result" }, [
              h("span", {}, "赛后名次"),
              h("strong", {}, `第 ${teamState.personal_result.rank} 名`),
              h("a", { href: "/results" }, "查看完整公开榜单 →"),
            ])
          : h("p", { class: "result-wait" }, "排名将在总控核验并发布后显示。"),
        h("p", { class: "finish-time" }, `停表时间 ${formatTime(run.finished_at, true)}`),
        h("p", { class: "finish-signature" }, "lynn & wishingcat"),
      ]),
    ]);
  }
  const blockers = teamState.finish.blockers;
  return h("section", { class: "team-section" }, [
      sectionHead("返回集合点", "终点检查", "全部照片审核通过后，扫描现场终点二维码才能停表。你也可以完成必过点位后放弃隐藏点位，直接停表。"),
    h("article", { class: `finish-panel ${teamState.finish.allowed ? "ready" : "blocked"}` }, [
      h("div", { class: "finish-symbol" }, teamState.finish.allowed ? "✓" : blockers.length),
      h("h2", {}, teamState.finish.allowed ? "已具备停表条件" : "还有项目需要处理"),
      h("p", {}, teamState.finish.allowed ? "请全队回到终点，扫描现场二维码完成停表。" : "系统会列出所有阻塞项；隐藏点可选择放弃。"),
      blockers.length ? h("ul", { class: "blocker-list" }, blockers.map((item) => h("li", {}, [
        h("div", {}, [h("strong", {}, item.title), h("span", {}, item.message)]),
        item.message.includes("主动放弃") ? h("button", { class: "mini-btn danger", type: "button", onclick: () => abandonCheckpoint(teamState.checkpoints.find((point) => point.id === item.checkpoint_id)) }, "放弃") : null,
      ]))) : null,
    ]),
    h("article", { class: "paper-fallback" }, [
      h("strong", {}, "带好盖章手册"),
      h("p", {}, "游戏和 NPC 项目以纸质盖章为准；到达终点后由工作人员统分。"),
    ]),
  ]);
}

function renderReadyState() {
  return h("section", { class: "team-section" }, [
    sectionHead("队伍已匹配", teamState.team.name, "全员到齐并听完规则后，由队长扫描集合点的起点二维码。扫码成功后服务器自动记录出发时间。"),
    h("article", { class: "ready-card" }, [
      h("span", { class: "ready-rings" }, "◎"),
      h("h2", {}, "等待扫描起点码"),
      h("p", {}, `${teamState.team.code} · ${teamState.team.members.join(" / ")}`),
      h("div", { class: "rule-grid" }, [
        h("div", {}, [h("strong", {}, "6"), h("span", {}, "必过点")]),
        h("div", {}, [h("strong", {}, "3"), h("span", {}, "隐藏点")]),
        h("div", {}, [h("strong", {}, "36"), h("span", {}, "满分")]),
      ]),
    ]),
    h("aside", { class: "paper-fallback" }, [
      h("strong", {}, "为确保信息同步，比赛期间建议只由队长操作网页和提交答案，其他成员协助观察和提醒。"),
    ]),
    h("article", { class: "npc-callout compact" }, [
      h("img", { src: "/static/assets/mascot-sheep.png", alt: "社羲" }),
      h("div", {}, [
        h("p", { class: "eyebrow" }, "今天的神秘来客"),
        h("p", {}, [
          "TA 身穿系衫，",
          h("br"),
          "当你问出“这里有社会吗？”，",
          h("br"),
          "TA 就会回答“有人就有！”",
        ]),
      ]),
    ]),
  ]);
}

function fieldTestBanner() {
  const test = teamState?.field_test;
  if (!test?.active) return null;
  return h("section", { class: "field-test-banner", role: "status" }, [
    h("span", { class: "field-test-badge" }, "现场测试"),
    h("div", {}, [
      h("strong", {}, "当前记录属于测试流程"),
      h("p", {}, "仅本队可在正式活动时段外操作；窗口关闭或到期后将恢复正式时段限制。"),
    ]),
    h("span", {
      class: "field-test-remaining",
      dataset: { fieldTestUntil: String(test.until || 0) },
    }, `剩余 ${formatDuration(test.remaining_seconds || 0)}`),
  ]);
}

function renderTeam({ animate = false, preserveScroll = true } = {}) {
  if (!teamState) return;
  const main = teamState.run.status === "ready"
    ? renderReadyState()
    : ({ checkpoints: renderCheckpoints, story: renderStory, activities: renderActivities, finish: renderFinish })[activeTeamTab]();
  setView([
    headerBar("燕园逐迹", { showRules: teamState.run.status !== "ready" }),
    fieldTestBanner(),
    alertCards(teamState.alerts),
    teamState.run.status !== "ready" ? summaryCard(teamState) : null,
    teamState.run.status !== "ready" ? globalAnswerCooldownNotice() : null,
    teamState.run.status !== "ready" ? teamTabs() : null,
    main,
    footer(),
  ], { animate, preserveScroll });
  lastTeamFingerprint = teamFingerprint(teamState);
  lastAlertFingerprint = JSON.stringify(teamState.alerts);
  startClock();
  beginTeamPolling();
}

async function refreshTeamState() {
  try {
    const data = await api("/api/team/state");
    teamState = data.state;
    renderTeam({ animate: false, preserveScroll: true });
  } catch (error) {
    showToast(error.message, "error");
  }
}

async function processScan(kind, token) {
  if (!model?.session || model.session.actor_type !== "team") return false;
  try {
    const data = await api(`/api/team/${kind}`, {
      method: "POST",
      json: { token },
      operationId: operationId(`scan-${kind}`),
    });
    teamState = data.state;
    history.replaceState(null, "", "/");
    activeTeamTab = kind === "finish" ? "finish" : "checkpoints";
    if (kind === "finish" && data.result === "timed_out") {
      showToast("活动已于12:00截止，本队按截止时间计算用时。", "warn");
    } else {
      showToast(kind === "start" ? "计时开始，祝你们玩得开心！" : "停表成功，辛苦了！", "ok");
    }
    return true;
  } catch (error) {
    if (error.data?.blockers) {
      teamState.finish.blockers = error.data.blockers;
      activeTeamTab = "finish";
      history.replaceState(null, "", "/");
      showToast(error.message, "error");
      return true;
    }
    showToast(error.message, "error");
    return true;
  }
}

function openUploadDb() {
  return new Promise((resolve, reject) => {
    if (!window.indexedDB) return reject(new Error("当前浏览器不支持本机续传。"));
    const request = indexedDB.open("yanyuan-photo-queue", 1);
    request.onupgradeneeded = () => request.result.createObjectStore("uploads", { keyPath: "operationId" });
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

async function queuePhotoUpload(checkpointId, blob, operation) {
  const db = await openUploadDb();
  await new Promise((resolve, reject) => {
    const tx = db.transaction("uploads", "readwrite");
    tx.objectStore("uploads").put({
      operationId: operation,
      checkpointId,
      teamCode: teamState?.team?.code || "",
      blob,
      createdAt: Date.now(),
    });
    tx.oncomplete = resolve;
    tx.onerror = () => reject(tx.error);
  });
  db.close();
}

async function queuedPhotoUploads() {
  try {
    const db = await openUploadDb();
    const items = await new Promise((resolve, reject) => {
      const request = db.transaction("uploads", "readonly").objectStore("uploads").getAll();
      request.onsuccess = () => resolve(request.result || []);
      request.onerror = () => reject(request.error);
    });
    db.close();
    return items;
  } catch (_) {
    return [];
  }
}

async function deleteQueuedUpload(operation) {
  const db = await openUploadDb();
  await new Promise((resolve, reject) => {
    const tx = db.transaction("uploads", "readwrite");
    tx.objectStore("uploads").delete(operation);
    tx.oncomplete = resolve;
    tx.onerror = () => reject(tx.error);
  });
  db.close();
}

async function uploadPhoto(checkpointId, blob, operation) {
  const form = new FormData();
  form.append("photo", blob, "team-photo.jpg");
  form.append("operation_id", operation);
  return api(`/api/team/checkpoints/${checkpointId}/photo`, { method: "POST", body: form, operationId: operation });
}

async function retryQueuedUploads() {
  if (!model?.session || model.session.actor_type !== "team" || !teamState || teamState.run.status !== "running") return;
  for (const item of await queuedPhotoUploads()) {
    if (!item.teamCode || item.teamCode !== teamState.team.code) continue;
    try {
      const data = await uploadPhoto(item.checkpointId, item.blob, item.operationId);
      await deleteQueuedUpload(item.operationId);
      teamState = data.state;
      showToast(`${item.checkpointId} 合照已自动续传成功。`, "ok");
    } catch (error) {
      if (!error.network && error.status && error.status < 500) await deleteQueuedUpload(item.operationId);
      break;
    }
  }
}

async function compressImage(file) {
  if (file.type && !file.type.startsWith("image/")) throw new Error("请选择照片文件。");
  let bitmap = null;
  if (window.createImageBitmap) {
    try {
      bitmap = await createImageBitmap(file, { imageOrientation: "from-image" });
    } catch (_) {
      // Some older WebKit builds expose createImageBitmap but reject its options.
    }
  }
  if (!bitmap) {
    bitmap = await new Promise((resolve, reject) => {
      const image = new Image();
      const url = URL.createObjectURL(file);
      image.onload = () => { URL.revokeObjectURL(url); resolve(image); };
      image.onerror = () => { URL.revokeObjectURL(url); reject(new Error("无法读取这张照片，请直接使用相机重拍。")); };
      image.src = url;
    });
  }
  const scale = Math.min(1, 1600 / Math.max(bitmap.width, bitmap.height));
  const width = Math.max(1, Math.round(bitmap.width * scale));
  const height = Math.max(1, Math.round(bitmap.height * scale));
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  canvas.getContext("2d", { alpha: false }).drawImage(bitmap, 0, 0, width, height);
  bitmap.close?.();
  const encode = (target, quality) => new Promise((resolve) => target.toBlob(resolve, "image/jpeg", quality));
  for (const quality of [.82, .7, .58]) {
    const blob = await encode(canvas, quality);
    if (blob && blob.size <= 2 * 1024 * 1024) return blob;
  }
  const smallerScale = Math.min(1, 1280 / Math.max(canvas.width, canvas.height));
  const smaller = document.createElement("canvas");
  smaller.width = Math.max(1, Math.round(canvas.width * smallerScale));
  smaller.height = Math.max(1, Math.round(canvas.height * smallerScale));
  smaller.getContext("2d", { alpha: false }).drawImage(canvas, 0, 0, smaller.width, smaller.height);
  for (const quality of [.68, .52]) {
    const blob = await encode(smaller, quality);
    if (blob && blob.size <= 2 * 1024 * 1024) return blob;
  }
  throw new Error("照片压缩后仍超过2MB，请换一个角度重新拍摄。");
}

function renderReviewWorkspace(queue, reasons, { admin = false, auto = false } = {}) {
  if (!queue.length) {
    return h("section", { class: "empty-state" }, [h("span", {}, "✓"), h("h2", {}, "审核队列已清空"), h("p", {}, "新照片会自动出现在这里。")]);
  }
  return h("div", { class: `review-grid ${auto ? "review-grid-auto" : ""}` }, queue.map((item) => {
    const reviewerKey = model?.session ? `${model.session.actor_id}:${model.session.actor_label}` : "";
    const mine = item.claimed_by === reviewerKey;
    const canDecide = admin || auto || mine;
    const reason = h("select", {}, [h("option", { value: "" }, "选择驳回原因"), ...reasons.map((value) => h("option", { value }, value))]);
    const note = h("textarea", { placeholder: "可选：给队长的具体说明", rows: 2 });
    const photoContext = admin ? "admin" : "staff";
    const photoUrl = `${item.photo_url}${item.photo_url.includes("?") ? "&" : "?"}context=${photoContext}`;
    const message = h("p", { class: "inline-message" }, "");
    let controls = null;
    const decide = async (decision) => {
      if (decision === "reject" && !reason.value) {
        message.textContent = "请先选择驳回原因。";
        return;
      }
      const buttons = controls?.querySelectorAll("button") || [];
      buttons.forEach((button) => { button.disabled = true; });
      message.textContent = "正在提交审核结果…";
      try {
        await api(`/api/review/photos/${item.id}/decision`, {
          method: "POST",
          json: { decision, reason: reason.value, note: note.value },
          operationId: operationId(`review-${item.id}`),
        });
        showToast(decision === "approve" ? "已通过并为队伍计分。" : "已驳回并通知队长。", decision === "approve" ? "ok" : "warn");
        if (admin) await refreshAdmin();
        else await refreshReviewerAssignment({ force: true });
      } catch (error) {
        message.textContent = error.message;
        buttons.forEach((button) => { button.disabled = false; });
      }
    };
    controls = h("div", { class: "review-controls" }, [
      canDecide ? reason : null,
      canDecide ? note : null,
      canDecide ? h("div", { class: "button-row" }, [
        h("button", { class: "secondary-btn danger review-reject", type: "button", onclick: () => decide("reject") }, "驳回重拍"),
        h("button", { class: "primary-small review-approve", type: "button", onclick: () => decide("approve") }, "通过并计分"),
      ]) : null,
      message,
    ]);
    return h("article", {
      class: `review-card ${auto ? "review-card-mobile" : ""} ${item.over_target ? "overdue" : ""}`,
      dataset: { reviewPhoto: item.id },
    }, [
      h("div", { class: "review-meta" }, [
        h("div", {}, [h("strong", {}, item.team_name), h("span", {}, `${item.team_code} · ${item.checkpoint_title}`)]),
        h("div", { class: "review-flags" }, [
          auto ? h("span", { class: "claim-badge mine" }, "当前任务") : null,
          admin && item.claimed_by ? h("span", { class: item.claim_expired ? "claim-badge" : "claim-badge mine" }, item.claim_expired ? "租约已过期" : "审核员处理中") : null,
          h("span", {
            class: item.over_target ? "age overdue" : "age",
            dataset: { reviewAge: item.id },
          }, formatShortAge(item.age_seconds)),
        ]),
      ]),
      h("button", {
        class: "review-photo-button",
        type: "button",
        "aria-label": `放大查看${item.team_name}在${item.checkpoint_title}的合照`,
        onclick: () => openQuestionImage([{
          src: photoUrl,
          alt: `${item.team_name}在${item.checkpoint_title}的合照`,
          caption: "合照审核 · 点击查看大图",
          fit: "contain",
        }]),
      }, [
        h("img", {
          src: photoUrl,
          alt: `${item.team_name}在${item.checkpoint_title}的合照`,
          loading: auto ? "eager" : "lazy",
        }),
        h("span", { class: "review-photo-hint", "aria-hidden": "true" }, "⌕ 点按放大"),
      ]),
      controls,
    ]);
  }));
}

function beginStaffPolling(kind) {
  clearInterval(pollTimer);
  pollTimer = setInterval(async () => {
    if (document.hidden || pollInFlight) return;
    const editing = Boolean(document.activeElement?.matches("input,textarea,select"));
    if (kind === "admin" && editing) return;
    pollInFlight = true;
    try {
      if (kind === "review") await refreshReviewerAssignment({ allowRender: !editing });
      else if (kind === "admin") await refreshAdmin();
    } finally {
      pollInFlight = false;
    }
  }, kind === "review" ? 5000 : 8000);
}

async function refreshReviewerAssignment({ force = false, allowRender = true } = {}) {
  try {
    const data = await api("/api/review/assignment", {
      method: "POST",
      json: { paused: reviewerPaused },
    });
    model.review_assignment = data.assignment;
    model.review_paused = data.paused;
    model.review_total_pending = data.total_pending;
    model.review_waiting_count = data.waiting_count;
    model.review_active_assignments = data.active_assignments;
    model.review_lease_seconds = data.lease_seconds;
    model.review_reasons = data.reasons;
    const fingerprint = reviewerAssignmentFingerprint();
    if (allowRender && (force || fingerprint !== lastReviewFingerprint)) {
      renderReviewer({ animate: false, preserveScroll: true });
    } else if (data.assignment) {
      updateReviewAges([data.assignment]);
    }
    return true;
  } catch (error) {
    if (error.status === 401) boot();
    else showToast(error.message, "error");
    return false;
  }
}

function renderReviewer({ animate = true, preserveScroll = false } = {}) {
  const assignment = model.review_assignment;
  const paused = Boolean(model.review_paused);
  const total = Number(model.review_total_pending || 0);
  const pauseButton = h("button", {
    class: paused ? "primary-small" : "secondary-btn",
    type: "button",
    onclick: async (event) => {
      const button = event.currentTarget;
      button.disabled = true;
      const previous = reviewerPaused;
      reviewerPaused = !paused;
      try {
        const succeeded = await refreshReviewerAssignment({ force: true });
        if (succeeded) {
          showToast(reviewerPaused ? "已暂停接单，当前任务已释放。" : "已恢复自动接单。", reviewerPaused ? "warn" : "ok");
        } else {
          reviewerPaused = previous;
        }
      } finally {
        button.disabled = false;
      }
    },
  }, paused ? "继续接单" : "暂停接单");
  const control = h("section", { class: "review-dispatch" }, [
    h("div", {}, [
      h("p", { class: "eyebrow" }, paused ? "PAUSED" : "AUTO DISPATCH"),
      h("h2", {}, paused ? "自动派单已暂停" : assignment ? "系统已分配 1 张合照" : "正在等待新合照"),
      h("p", {}, paused
        ? "继续接单后，系统会从最早上传的待审照片开始分配。"
        : `全池待审 ${total} 张；每名审核员同时只处理 1 张，3分钟无心跳会自动释放。`),
    ]),
    pauseButton,
  ]);
  let workspace = null;
  if (paused) {
    workspace = h("section", { class: "empty-state review-waiting" }, [h("span", {}, "Ⅱ"), h("h2", {}, "已暂停接单"), h("p", {}, "你当前没有占用照片；准备好后点击“继续接单”。")]);
  } else if (assignment) {
    workspace = renderReviewWorkspace([assignment], model.review_reasons || [], { auto: true });
  } else {
    workspace = h("section", { class: "empty-state review-waiting" }, [h("span", {}, "✓"), h("h2", {}, "暂时没有待审合照"), h("p", {}, "无需手动刷新，系统每5秒自动检查一次。")]);
  }
  const heading = sectionHead("自动派单工作台", "合照审核", "点位可辨 · 全员出镜 · 画面清晰 · 非重复照片；红框表示等待超过2分钟。");
  heading.classList.add("reviewer-section-head");
  setView([
    headerBar("合照审核"),
    heading,
    control,
    workspace,
    footer(),
  ], { wide: false, title: "合照审核 · 燕园逐迹", animate, preserveScroll });
  lastReviewFingerprint = reviewerAssignmentFingerprint();
  beginStaffPolling("review");
}

function metricPanel(label, value, sub = "", attrs = {}) {
  return h("article", { class: "admin-metric", ...attrs }, [h("span", {}, label), h("strong", {}, value), sub ? h("small", {}, sub) : null]);
}

async function showAdminTeamDetail(teamCode) {
  try {
    const data = await api(`/api/admin/teams/${encodeURIComponent(teamCode)}`);
    const state = data.state;
    const dialog = h("dialog", { class: "team-dialog" }, [
      h("div", { class: "dialog-head" }, [
        h("div", {}, [h("p", { class: "eyebrow" }, `${state.team.code} · ${runStatusLabel(state.run.status)}`), h("h2", {}, state.team.name)]),
        h("button", { class: "text-btn", type: "button", onclick: () => dialog.close() }, "关闭"),
      ]),
      h("p", { class: "dialog-members" }, state.team.members.join(" / ")),
      h("div", { class: "dialog-metrics" }, [
        metricPanel("确认分数", `${state.score} / 36`),
        metricPanel("当前用时", formatDuration(state.run.duration_seconds)),
        metricPanel("终点阻塞", state.finish.blockers.length),
      ]),
      h("div", { class: "detail-columns" }, [
        h("section", {}, [
          h("h3", {}, "点位双核验"),
          h("ul", { class: "detail-list" }, state.checkpoints.map((item) => h("li", {}, [
            h("span", {}, `${item.id} · ${item.title}`),
            h("strong", { class: `detail-${checkpointStatus(item)[0]}` }, checkpointStatus(item)[1]),
          ]))),
        ]),
        h("section", {}, [
          h("h3", {}, "游戏与 NPC"),
          h("ul", { class: "detail-list" }, state.activities.map((item) => h("li", {}, [
            h("span", {}, `${item.id} · ${item.title}`),
            h("strong", {}, item.completed ? `+${item.points_awarded}` : "未记分"),
          ]))),
        ]),
      ]),
      data.adjustments.length ? h("section", { class: "adjustment-history" }, [
        h("h3", {}, "人工补录"),
        ...data.adjustments.map((item) => h("p", {}, `${item.points > 0 ? "+" : ""}${item.points} · ${item.reason}`)),
      ]) : null,
    ]);
    document.body.append(dialog);
    dialog.addEventListener("close", () => dialog.remove(), { once: true });
    dialog.showModal();
  } catch (error) { showToast(error.message, "error"); }
}

function renderArchiveCandidates(items) {
  if (!items.length) return h("p", { class: "empty-inline" }, "暂无审核通过的候选照片。");
  return h("div", { class: "archive-grid" }, items.map((item) => h("article", { class: `archive-card ${item.selected ? "selected" : ""}` }, [
    h("img", { src: item.photo_url, alt: `${item.team_name}宣传留档候选`, loading: "lazy" }),
    h("div", {}, [
      h("strong", {}, `${item.team_name} · ${item.checkpoint_id}`),
      h("span", { class: item.all_consented ? "consent-ok" : "consent-wait" }, `追认 ${item.consented_count}/${item.member_count}`),
      h("button", {
        class: item.selected ? "secondary-btn danger" : "primary-small",
        type: "button",
        onclick: () => adminSimpleAction(`/api/admin/photos/${item.id}/archive-selection`, { selected: !item.selected }, `archive-${item.id}`, item.selected ? "已取消留档选择。" : "已加入宣传留档候选。"),
      }, item.selected ? "取消选择" : "选为留档候选"),
    ]),
  ])));
}

async function adminSimpleAction(path, payload, prefix, success) {
  try {
    const result = await api(path, { method: "POST", json: payload, operationId: operationId(prefix) });
    showToast(result.message || success, "ok");
    await refreshAdmin();
  } catch (error) { showToast(error.message, "error"); }
}

function adminUploadForm(title, description, endpoint, accept = ".csv") {
  const input = h("input", { type: "file", accept, required: true });
  const message = h("p", { class: "inline-message" }, "");
  return h("form", {
    class: "admin-tool",
    onsubmit: async (evt) => {
      evt.preventDefault();
      const form = new FormData();
      form.append("file", input.files[0]);
      try {
        const data = await api(endpoint, { method: "POST", body: form, operationId: operationId("csv-import") });
        showToast(data.message || `已处理 ${data.count} 条记录。`, "ok");
        await refreshAdmin();
      } catch (error) { message.textContent = error.message; }
    },
  }, [h("h3", {}, title), h("p", {}, description), input, h("button", { class: "secondary-btn", type: "submit" }, "上传 CSV"), message]);
}

function renderAdmin({ animate = true, preserveScroll = false } = {}) {
  const data = model.admin;
  const gateLabels = { setup: "准备中", open: "已开放", locked: "已锁定" };
  const fieldTest = data.field_test || {};
  const fieldTestCode = h("select", { "aria-label": "测试队伍" }, [
    h("option", { value: "" }, "选择测试队伍"),
    ...data.ranking.map((item) => h("option", {
      value: item.team_code,
      selected: item.team_code === fieldTest.team_code,
    }, `${item.team_code} · ${item.team_name}`)),
  ]);
  const fieldTestDuration = h("select", { "aria-label": "测试窗口时长" }, [
    h("option", { value: "15" }, "15 分钟"),
    h("option", { value: "30", selected: true }, "30 分钟"),
    h("option", { value: "60" }, "60 分钟"),
    h("option", { value: "120" }, "120 分钟"),
  ]);
  const adjustCode = h("input", { placeholder: "队伍码" });
  const adjustPoints = h("input", { type: "number", min: -36, max: 36, placeholder: "+1 / -1" });
  const adjustReason = h("input", { placeholder: "纸质记录或调整原因" });
  const paperCheckpointCode = h("input", { placeholder: "队伍码" });
  const paperCheckpoint = h("select", {}, [h("option", { value: "" }, "选择点位"), ...data.checkpoints.map((item) => h("option", { value: item.id }, `${item.id} · ${item.title}`))]);
  const paperCheckpointReason = h("input", { placeholder: "纸质记录、工作人员及签字" });
  const paperActivityCode = h("input", { placeholder: "队伍码" });
  const paperActivity = h("select", {}, [h("option", { value: "" }, "选择游戏或 NPC 项目"), ...data.activities.map((item) => h("option", { value: item.id }, `${item.id} · ${item.title}`))]);
  const paperActivityPoints = h("select", {}, [h("option", { value: "1" }, "纸面结果 1 分"), h("option", { value: "2" }, "纸面结果 2 分")]);
  const paperActivityReason = h("input", { placeholder: "纸质记录、工作人员及签字" });
  const correctionCode = h("input", { placeholder: "队伍码" });
  const correctionActivity = h("select", {}, [h("option", { value: "" }, "选择游戏或 NPC 项目"), ...data.activities.map((item) => h("option", { value: item.id }, `${item.id} · ${item.title}`))]);
  const correctionPoints = h("select", {}, [h("option", { value: "1" }, "改为 1 分"), h("option", { value: "2" }, "改为 2 分")]);
  const correctionReason = h("input", { placeholder: "核查记录与纠错原因" });
  const backfillCode = h("input", { placeholder: "队伍码" });
  const backfillStart = h("input", { type: "datetime-local" });
  const backfillFinish = h("input", { type: "datetime-local" });
  const backfillReason = h("input", { placeholder: "必须填写补录原因" });
  const rankingRows = data.ranking.map((item) => h("tr", {}, [
    h("td", {}, item.rank),
    h("td", {}, [h("button", { class: "team-detail-link", type: "button", onclick: () => showAdminTeamDetail(item.team_code) }, item.team_name), h("small", {}, item.team_code)]),
    h("td", {}, runStatusLabel(item.status)),
    h("td", {}, item.score),
    h("td", { dataset: { adminDuration: item.team_code } }, formatDuration(item.duration_seconds)),
  ]));
  const auditRows = data.recent_audit.slice(0, 12).map((item) => h("li", {}, [
    h("strong", {}, item.action),
    h("span", {}, `${item.actor_type}:${item.actor_id} · ${formatTime(item.created_at, true)}`),
  ]));
  setView([
    headerBar("总控台"),
    sectionHead("全场只对总控可见", "运行与结算", `当前活动状态：${gateLabels[data.gate]} · 成绩${data.results_published ? "已发布" : "未发布"}`),
    h("section", { class: "admin-metrics" }, [
      metricPanel("队伍", data.team_count),
      metricPanel("比赛中", data.running_count),
      metricPanel("已完赛", data.finished_count),
      metricPanel("待审照片", data.pending_photos, data.oldest_pending_seconds ? `最久 ${formatShortAge(data.oldest_pending_seconds)}` : "队列已清空", { dataset: { adminOldest: "true" } }),
    ]),
    h("section", { class: "admin-actions-panel" }, [
      h("div", {}, [h("h2", {}, "活动开关"), h("div", { class: "button-row wrap" }, [
        h("button", { class: "secondary-btn", type: "button", onclick: () => adminSimpleAction("/api/admin/gate", { gate: "setup" }, "gate", "已切换为准备中。") }, "准备中"),
        h("button", { class: "primary-small", type: "button", onclick: () => adminSimpleAction("/api/admin/gate", { gate: "open" }, "gate", "已开放起跑和提交。") }, "开放活动"),
        h("button", { class: "secondary-btn danger", type: "button", onclick: () => adminSimpleAction("/api/admin/gate", { gate: "locked" }, "gate", "已锁定活动。") }, "锁定活动"),
      ])]),
      h("div", {}, [h("h2", {}, "赛后发布"), h("div", { class: "button-row wrap" }, [
        h("button", { class: "primary-small brass", type: "button", onclick: () => adminSimpleAction("/api/admin/results/publish", { published: !data.results_published }, "publish", data.results_published ? "已撤下公开榜单。" : "赛后榜单已发布。") }, data.results_published ? "撤下榜单" : "发布榜单"),
        h("a", { class: "secondary-btn", href: "/api/admin/results.csv" }, "导出成绩 CSV"),
      ])]),
    ]),
    h("section", { class: `field-test-admin ${fieldTest.active ? "active" : ""}` }, [
      h("div", { class: "field-test-admin-copy" }, [
        h("p", { class: "eyebrow" }, "FIELD TEST"),
        h("h2", {}, fieldTest.active ? "现场测试窗口已开启" : "现场测试窗口"),
        h("p", {}, fieldTest.active
          ? `${fieldTest.team_code} 可在正式活动时段外完成全流程；预计于 ${formatTime(fieldTest.until, true)} 自动关闭。`
          : "临时放行一支测试队，不改变正式活动时间，也不放行其他队伍。"),
      ]),
      h("div", { class: "field-test-admin-controls" }, [
        fieldTestCode,
        fieldTestDuration,
        h("button", {
          class: "primary-small",
          type: "button",
          onclick: () => adminSimpleAction("/api/admin/field-test-window", {
            enabled: true,
            team_code: fieldTestCode.value,
            duration_minutes: Number(fieldTestDuration.value),
          }, "field-test-open", "现场测试窗口已开启。"),
        }, fieldTest.active ? "续开测试窗口" : "开启测试窗口"),
        h("button", {
          class: "secondary-btn",
          type: "button",
          disabled: !fieldTest.active,
          onclick: () => adminSimpleAction("/api/admin/field-test-window", {
            enabled: false,
          }, "field-test-close", "现场测试窗口已关闭。"),
        }, "立即关闭"),
        h("button", {
          class: "secondary-btn danger",
          type: "button",
          disabled: !fieldTest.team_code,
          onclick: async () => {
            const code = fieldTestCode.value || fieldTest.team_code;
            const accepted = await confirmInApp({
              title: `清空 ${code} 的测试记录？`,
              message: "该队将恢复为尚未起跑；作答、照片、剧情、待办、积分与队长登录会话都会清空。操作会保留审计记录。",
              confirmLabel: "确认清空",
              danger: true,
            });
            if (accepted) await adminSimpleAction("/api/admin/field-test-reset", {
              team_code: code,
            }, "field-test-reset", `${code} 已恢复为尚未起跑。`);
          },
        }, "清空本队测试记录"),
      ]),
    ]),
    h("section", { class: "qr-print-grid" }, [
      h("article", {}, [h("p", { class: "eyebrow" }, "集合点"), h("h2", {}, "起点二维码"), h("img", { src: "/api/admin/event-qr/start.png", alt: "起点二维码" }), h("button", { class: "text-btn", type: "button", onclick: () => window.print() }, "打印二维码")]),
      h("article", {}, [h("p", { class: "eyebrow" }, "终点"), h("h2", {}, "终点二维码"), h("img", { src: "/api/admin/event-qr/finish.png", alt: "终点二维码" }), h("button", { class: "text-btn", type: "button", onclick: () => window.print() }, "打印二维码")]),
    ]),
    h("section", { class: "admin-section" }, [
      h("div", { class: "subsection-head" }, [h("div", {}, [h("p", { class: "eyebrow" }, "内部实时榜"), h("h2", {}, "队伍状态")]), h("span", {}, "完成度 → 分数 → 用时")]),
      h("div", { class: "table-scroll" }, [h("table", { class: "admin-table" }, [
        h("thead", {}, h("tr", {}, ["排名", "队伍", "状态", "分数", "用时"].map((value) => h("th", {}, value)))),
        h("tbody", {}, rankingRows),
      ])]),
    ]),
    h("details", { class: "admin-details", open: data.pending_photos > 0 }, [
      h("summary", {}, `合照审核池 · ${data.pending_photos} 张`),
      renderReviewWorkspace(model.review_queue || [], model.review_reasons || [], { admin: true }),
    ]),
    h("details", { class: "admin-details" }, [
      h("summary", {}, `宣传留档候选 · ${(model.archive_photos || []).length} 张已通过照片`),
      h("p", { class: "admin-help" }, "先选择候选，再导入全体成员追认。清理时只有“已选择 + 全员同意”会保留。"),
      renderArchiveCandidates(model.archive_photos || []),
    ]),
    h("section", { class: "admin-tools-grid" }, [
      adminUploadForm("导入分组表", "活动开始前导入，members 列第一位须为队长姓名；已有队伍开跑后会自动锁定。", "/api/admin/teams/import"),
      adminUploadForm("导入赛后追认", "列为 team_code、member_name、consent。", "/api/admin/consents/import"),
      h("form", {
        class: "admin-tool",
        onsubmit: async (evt) => {
          evt.preventDefault();
          await adminSimpleAction("/api/admin/checkpoints/backfill", {
            team_code: paperCheckpointCode.value,
            checkpoint_id: paperCheckpoint.value,
            reason: paperCheckpointReason.value,
          }, "checkpoint-backfill", "纸面点位记录已补录。")
        },
      }, [h("h3", {}, "纸面点位补录"), h("p", {}, "用于断网时已完成的观察题与合照核验；按该点标准分计入。"), paperCheckpointCode, paperCheckpoint, paperCheckpointReason, h("button", { class: "secondary-btn", type: "submit" }, "补录点位")]),
      h("form", {
        class: "admin-tool",
        onsubmit: async (evt) => {
          evt.preventDefault();
          await adminSimpleAction("/api/admin/activity-results/backfill", {
            team_code: paperActivityCode.value,
            activity_id: paperActivity.value,
            points: Number(paperActivityPoints.value),
            reason: paperActivityReason.value,
          }, "activity-backfill", "纸面项目记录已补录。")
        },
      }, [h("h3", {}, "线下盖章补录"), h("p", {}, "在终点核对纸质手册的项目、1/2分结果与工作人员签名，再录入成绩；每队每项只能一次。"), paperActivityCode, paperActivity, paperActivityPoints, paperActivityReason, h("button", { class: "secondary-btn", type: "submit" }, "补录盖章成绩")]),
      h("form", {
        class: "admin-tool",
        onsubmit: async (evt) => {
          evt.preventDefault();
          await adminSimpleAction("/api/admin/score-adjustments", { team_code: adjustCode.value, points: Number(adjustPoints.value), reason: adjustReason.value }, "adjust", "分数已审计补录。");
        },
      }, [h("h3", {}, "特殊分数调整"), h("p", {}, "仅用于无法归入点位或岗位的特殊情况；总分保持在0–36。"), adjustCode, adjustPoints, adjustReason, h("button", { class: "secondary-btn", type: "submit" }, "记录调整")]),
      h("form", {
        class: "admin-tool",
        onsubmit: async (evt) => {
          evt.preventDefault();
          await adminSimpleAction("/api/admin/activity-results/correct", {
            team_code: correctionCode.value,
            activity_id: correctionActivity.value,
            points: Number(correctionPoints.value),
            reason: correctionReason.value,
          }, "activity-correct", "盖章成绩已留痕纠错。");
        },
      }, [h("h3", {}, "盖章成绩纠错"), h("p", {}, "只修改已经按纸质手册补录的游戏/NPC记录，并保留原值与原因。"), correctionCode, correctionActivity, correctionPoints, correctionReason, h("button", { class: "secondary-btn", type: "submit" }, "确认纠错")]),
      h("form", {
        class: "admin-tool",
        onsubmit: async (evt) => {
          evt.preventDefault();
          await adminSimpleAction(`/api/admin/runs/${backfillCode.value.trim().toUpperCase()}/backfill`, {
            started_at: backfillStart.value || null,
            finished_at: backfillFinish.value || null,
            reason: backfillReason.value,
          }, "backfill", "计时记录已审计补录。");
        },
      }, [h("h3", {}, "纸面计时补录"), h("p", {}, "可只填开始或结束时间。"), backfillCode, backfillStart, backfillFinish, backfillReason, h("button", { class: "secondary-btn", type: "submit" }, "补录计时")]),
    ]),
    h("section", { class: "privacy-panel" }, [
      h("div", {}, [h("h2", {}, "照片留档与清理"), h("p", {}, "只有被选中且全体成员赛后追认同意的照片会保留；其余在7天窗口结束后删除。")]),
      h("button", { class: "secondary-btn danger", type: "button", onclick: async () => {
        const accepted = await confirmInApp({
          title: "按追认结果清理照片？",
          message: "未满足“已选择且全员同意”的照片将被删除，且无法恢复。",
          confirmLabel: "确认清理",
          danger: true,
        });
        if (accepted) await adminSimpleAction("/api/admin/photos/cleanup", { force: false }, "cleanup", "照片清理完成。");
      } }, "按规则清理照片"),
    ]),
    h("details", { class: "admin-details" }, [h("summary", {}, "最近操作日志"), h("ul", { class: "audit-list" }, auditRows)]),
    footer(),
  ], { wide: true, title: "总控台 · 燕园逐迹", animate, preserveScroll });
  lastAdminFingerprint = adminFingerprint(data, model.review_queue || [], model.archive_photos || [], model.review_reasons || []);
  beginStaffPolling("admin");
}

async function refreshAdmin() {
  try {
    const [dashboard, queue, archive] = await Promise.all([
      api("/api/admin/dashboard"),
      api("/api/review/queue"),
      api("/api/admin/photos/archive-candidates"),
    ]);
    const fingerprint = adminFingerprint(dashboard, queue.queue, archive.photos, queue.reasons);
    model.admin = dashboard;
    model.review_queue = queue.queue;
    model.review_reasons = queue.reasons;
    model.archive_photos = archive.photos;
    if (fingerprint !== lastAdminFingerprint) {
      renderAdmin({ animate: false, preserveScroll: true });
    } else {
      updateAdminLiveFields(dashboard, queue.queue);
    }
  } catch (error) { if (error.status === 401) boot(); else showToast(error.message, "error"); }
}

async function renderResults() {
  stopPolling();
  try {
    const data = await api("/api/results");
    const podium = data.results.slice(0, 3);
    setView([
      headerBar("赛后榜单"),
      sectionHead("成绩已发布", data.event.title, "仅公开队名、完成状态、总分与用时；成员个人信息和照片不会出现在榜单。"),
      h("section", { class: "podium" }, podium.map((item, index) => h("article", { class: `place-${index + 1}` }, [
        h("span", {}, `${item.rank}`), h("strong", {}, item.team_name), h("p", {}, `${item.score}分 · ${formatDuration(item.duration_seconds)}`),
      ]))),
      h("section", { class: "result-list" }, data.results.map((item) => h("article", {}, [
        h("span", { class: "result-rank" }, item.rank),
        h("div", {}, [h("strong", {}, item.team_name), h("small", {}, item.finished ? "完成全部必过点" : "未完成全部必过点")]),
        h("div", { class: "result-score" }, [h("strong", {}, `${item.score}分`), h("span", {}, formatDuration(item.duration_seconds))]),
      ]))),
      footer(),
    ], { title: "赛后榜单 · 燕园逐迹" });
  } catch (error) {
    setView([headerBar("赛后榜单"), sectionHead("尚未发布", "成绩还在结算", "所有队伍照片和纸面记录核验完成后，总控会统一发布。"), h("a", { class: "primary-btn link-btn", href: "/" }, "返回活动入口"), footer()]);
  }
}

async function routeAfterBootstrap() {
  stopPolling();
  const path = location.pathname;
  const session = model?.session;
  if (path === "/results") return renderResults();
  if (path === "/test") {
    if (!model.test_channel_available) {
      return setView([headerBar("燕园逐迹"), sectionHead("404", "测试通道未开放", "正式环境不会提供测试账号与岗位凭据。"), h("a", { class: "primary-btn link-btn", href: "/" }, "返回活动入口")]);
    }
    if (session?.actor_type === "tester") {
      if (!model.test_dashboard) return refreshTestDashboard();
      return renderTestDashboard();
    }
    return renderTestLogin(model.event);
  }
  if (path === "/admin") {
    if (session?.actor_type === "admin") {
      if (!model.archive_photos) return refreshAdmin();
      return renderAdmin();
    }
    return renderRoleLogin("admin");
  }
  if (path.startsWith("/staff")) {
    if (session?.actor_type !== "staff") return renderRoleLogin("staff");
    reviewerPaused = false;
    return refreshReviewerAssignment({ force: true });
  }
  if (session?.actor_type === "team") {
    teamState = model.team_state || teamState;
    if (shouldRequireInitialRules()) return renderRequiredRulesReading();
    if (path === "/rules") return renderRulesReader();
    const scan = path.match(/^\/scan\/(start|finish)$/);
    if (scan) {
      const token = new URLSearchParams(location.search).get("token") || "";
      await processScan(scan[1], token);
    }
    renderTeam({ animate: true, preserveScroll: false });
    retryQueuedUploads();
    return;
  }
  if (!playerWelcomeSeen) return renderPlayerWelcome(model.event);
  renderLogin(model.event);
}

async function boot() {
  try {
    model = await api(`/api/bootstrap?context=${pageSessionContext()}`);
    teamState = model.team_state || null;
    syncTeamServerClock();
    await routeAfterBootstrap();
  } catch (error) {
    setView([h("section", { class: "panel fatal-panel" }, [h("div", { class: "role-seal" }, "!"), h("h1", {}, "暂时无法进入燕园"), h("p", { class: "panel-lede" }, error.message), h("button", { class: "primary-btn", type: "button", onclick: boot }, "重新连接")])]);
  }
}

boot();
