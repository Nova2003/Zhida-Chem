import {
  icon,
  esc,
  idEq,
  $,
  $$,
  notify,
  api,
  upload,
  busy,
  logo,
  empty,
  btn,
  glyph,
  link,
  pageHead,
  modal,
  confirmation,
  art,
  drawArt,
} from "./ui.js";
import { notesView, flushNotes } from "./notes.js";
import { answerContent } from "./chat-answer.js";
import { exerciseFeedback, optionLabel } from "./lesson.js";
import { isQuestionAttachment, pastedAttachments, questionFileTypes } from "./question-clipboard.js";
const labels = {
  home: "学习首页",
  library: "教材与资料库",
  scope: "课程范围",
  chat: "课程问答",
  practice: "练习与错题",
  notes: "学习笔记",
  tasks: "学习任务",
  settings: "空间设置",
};
const kinds = {
  textbook: "基础教材",
  teacher: "教师资料",
  personal: "个人资料",
  ai: "系统生成",
};
const levels = ["重点", "常规", "带过", "不涉及"];
const S = {
  user: null,
  chapters: [],
  docs: [],
  tasks: [],
  notes: [],
  threads: [],
  exercises: [],
  suggestion: "",
  questionFiles: [],
  attachmentUpload: false,
  firstRun: "",
  libraryFilter: "all",
  practiceFilter: "all",
  practiceSelection: null,
  redo: new Set(),
  expanded: new Set(),
};
let renderId = 0,
  poll = 0,
  register = false,
  previousRoute = "";
const view = () => $("#view");
const keyOf = (obj, id) => obj.find((x) => idEq(x.id, id));
const chapterTitle = (c) =>
  !c
    ? ""
    : (/^\d+(?:\.\d+)*$/.test(String(c.id))
        ? c.parent_id
          ? c.id + "　"
          : "第 " + c.id + " 章　"
        : "") + c.title;
const chapterName = (id) => chapterTitle(keyOf(S.chapters, id)) || "未关联章节";
const dat = (k, v) => "data-" + k + '="' + esc(v) + '"';
const goto = (path) => {
  if (location.hash === "#" + path) render();
  else location.hash = path;
};
function noteTree() {
  const seen = new Set();
  function loop(parent, depth) {
    return S.notes
      .filter((x) => idEq(x.parent_id ?? "", parent))
      .map((n) => {
        if (seen.has(n.id)) return "";
        seen.add(n.id);
        return (
          '<a href="#notes/' +
          esc(n.id) +
          '" class="tree-link" style="--depth:' +
          Math.min(depth, 4) +
          '">' +
          icon("notes", 15) +
          "<span>" +
          esc(n.title || "无标题") +
          "</span></a>" +
          loop(n.id, depth + 1)
        );
      })
      .join("");
  }
  return loop("", 0);
}
function nav(name) {
  return (
    '<a class="navitem" data-page="' +
    name +
    '" href="#' +
    name +
    '">' +
    icon(name, 19) +
    "<span>" +
    labels[name] +
    "</span></a>"
  );
}
function shell() {
  $("#root").innerHTML =
    '<div class="shell"><div class="scrim" data-action="hide-menu"></div><aside class="sidebar"><a class="brand" href="#home">' +
    logo() +
    '<span>知答 <small>RAG</small></span></a><div class="course"><i class="course-icon">' +
    icon("flask", 18) +
    '</i><div><small>当前课程</small><strong>有机化学</strong></div></div><div class="side-scroll"><nav aria-label="学习导航">' +
    ["home", "library", "scope", "chat", "practice", "notes", "tasks"]
      .map(nav)
      .join("") +
    '</nav><div class="tree-head"><span>我的页面</span>' +
    glyph("新建笔记", "quick-note", "plus") +
    '</div><div id="side-tree" class="side-tree"></div></div><div class="side-bottom">' +
    nav("settings") +
    '<div class="account"><span class="avatar">' +
    esc(S.user.username.slice(0, 1).toUpperCase()) +
    "</span><span><strong>" +
    esc(S.user.username) +
    "</strong><small>个人学习空间</small></span>" +
    glyph("退出登录", "logout", "logout") +
    '</div></div></aside><div class="workspace"><header class="bar">' +
    glyph("打开导航", "menu", "menu") +
    '<span class="bread">' +
    icon("layers", 16) +
    '<span>学习空间</span><i>/</i><b id="crumb"></b></span><div class="bar-course">' +
    icon("book", 15) +
    '有机化学</div></header><main id="view" tabindex="-1"></main></div></div>';
  $("#side-tree").innerHTML =
    noteTree() ||
    '<a class="tree-placeholder" href="#notes">创建第一篇笔记</a>';
}
async function load(...keys) {
  const endpoints = {
    chapters: "/chapters",
    docs: "/docs",
    tasks: "/tasks",
    notes: "/notes",
    threads: "/threads",
    exercises: "/exercises",
  };
  await Promise.all(keys.map(async (k) => (S[k] = await api(endpoints[k]))));
}
function auth(error = "") {
  S.user = null;
  S.questionFiles = [];
  S.attachmentUpload = false;
  $("#root").innerHTML =
    '<main class="auth"><section class="auth-art"><a class="brand" href="#home">' +
    logo() +
    '<span>知答 <small>RAG</small></span></a><div class="auth-copy"><span class="course-pill">' +
    icon("book", 16) +
    "有机化学</span><h1>你的有机化学<br>学习空间</h1><p>从教材和课堂资料中寻找依据，<br>把每次提问整理成自己的笔记。</p></div>" +
    art() +
    '</section><section class="auth-panel"><form id="authform" class="authform"><h2>' +
    (register ? "创建学习账户" : "登录学习空间") +
    "</h2><p>" +
    (register
      ? "创建账户后，即可设置本学期的课程范围。"
      : "继续使用你的资料、笔记和学习记录。") +
    '</p><label>用户名<input name="username" autocomplete="username" required maxlength="40" placeholder="输入用户名"></label><label>密码<input name="password" type="password" autocomplete="' +
    (register ? "new-password" : "current-password") +
    '" required maxlength="256" placeholder="' +
    (register ? "至少 8 个字符" : "输入密码") +
    '"></label><p class="error" role="alert">' +
    esc(error) +
    '</p><button class="btn primary wide">' +
    (register ? "创建账户" : "登录") +
    '</button><div class="auth-switch">' +
    (register ? "已有账户？" : "第一次使用知答？") +
    btn(register ? "去登录" : "注册账户", "switch-auth", "", "textbtn") +
    "</div></form></section></main>";
  drawArt();
  $("#authform").onsubmit = async (e) => {
    e.preventDefault();
    const f = e.currentTarget;
    const err = $(".error", f);
    err.textContent = "";
    const b = $("button:not([type=button])", f);
    b.disabled = true;
    try {
      const values = Object.fromEntries(new FormData(f));
      await api(register ? "/register" : "/login", "POST", values);
      const first = register;
      register = false;
      await start(first);
    } catch (exc) {
      err.textContent = exc.message;
    } finally {
      b.disabled = false;
    }
  };
}
async function start(first = false) {
  try {
    S.user = await api("/me");
    await load("notes");
    shell();
    S.firstRun = first ? "scope" : "";
    if (first) {
      location.hash = "scope";
    }
    await render();
  } catch (e) {
    if (e.status === 401 || e.status === 403) {
      auth();
      return;
    }
    $("#root").innerHTML =
      '<div class="startup">' +
      esc(e.message) +
      " " +
      btn("重新连接", "reload") +
      "</div>";
  }
}
function hero() {
  return (
    '<section class="hero"><div class="hero-copy"><span class="course-pill">' +
    icon("book", 15) +
    '本学期课程</span><h2>有机化学</h2><p>从课本的一个概念开始，找到有出处的答案。</p><a href="#chat" class="hero-btn">' +
    icon("chat", 17) +
    "开始提问</a></div>" +
    art() +
    "</section>"
  );
}
function tile(name, title, sub, shade) {
  return (
    '<a class="tile ' +
    shade +
    '" href="#' +
    name +
    '"><i>' +
    icon(name, 23) +
    "</i><div><strong>" +
    title +
    "</strong><small>" +
    sub +
    "</small></div>" +
    icon("chevron", 15) +
    "</a>"
  );
}
function sectionTitle(title, extra = "") {
  return (
    '<div class="section-head"><h2>' + esc(title) + "</h2>" + extra + "</div>"
  );
}
function materialRow(d, detail = false) {
  const meta = [
    kinds[d.kind] || d.kind,
    "版本 " + (d.version ?? 1),
    d.pages ? d.pages + " 页" : "",
  ]
    .filter(Boolean)
    .join(" · ");
  return (
    '<div class="doc-row"><span class="doc-icon ' +
    (d.kind === "textbook" ? "bookish" : "") +
    '">' +
    icon(d.kind === "textbook" ? "book" : "file") +
    '</span><div class="grow"><strong>' +
    esc(d.name) +
    "</strong><small>" +
    esc(meta) +
    "</small>" +
    (detail
      ? "<small>" +
        esc(
          (d.chapters || []).map(chapterName).join("、") ||
            (d.readonly
              ? "基础教材 · 按原目录编入章节"
              : "未归类 · 确认章节后参与问答"),
        ) +
        "</small>"
      : "") +
    "</div>" +
    (detail
      ? btn("详情", "doc-info", "", "btn subtle", dat("id", d.id))
      : glyph("查看资料", "doc-info", "chevron", dat("id", d.id))) +
    "</div>"
  );
}
function taskRow(t, full = false) {
  return (
    '<div class="task-row"><label class="task-check"><input type="checkbox" data-task="' +
    esc(t.id) +
    '" ' +
    (t.done ? "checked" : "") +
    "><span>" +
    esc(t.title) +
    "</span></label>" +
    (full
      ? "<small>" +
        esc(t.chapter_id ? chapterName(t.chapter_id) : "") +
        "</small>" +
        glyph("删除任务", "task-delete", "trash", dat("id", t.id))
      : "") +
    "</div>"
  );
}
function home() {
  const tasks = S.tasks.filter((t) => !t.done);
  return (
    pageHead(
      "学习工作台",
      "",
      '<span class="today">' +
        icon("calendar", 16) +
        new Intl.DateTimeFormat("zh-CN", {
          month: "long",
          day: "numeric",
          weekday: "long",
        }).format(new Date()) +
        "</span>",
    ) +
    hero() +
    sectionTitle("开始学习") +
    '<div class="tiles">' +
    tile("library", "教材与资料库", "导入并整理学习材料", "sage") +
    tile("practice", "练习与错题", "按章节练习与复习", "peach") +
    tile("notes", "学习笔记", "整理想法与知识依据", "lavender") +
    '</div><div class="home-bottom"><section>' +
    sectionTitle("课程资料", link("查看全部", "library", "", "textbtn")) +
    '<div class="card">' +
    (S.docs.length
      ? S.docs
          .slice(0, 3)
          .map((d) => materialRow(d))
          .join("")
      : empty("book", "资料库还是空的", "上传老师的课件或自己的笔记。")) +
    "</div></section><section>" +
    sectionTitle("待办任务", glyph("添加任务", "task-new", "plus")) +
    '<div class="card task-card">' +
    (tasks.length
      ? tasks
          .slice(0, 4)
          .map((t) => taskRow(t))
          .join("")
      : empty("tasks", "暂无待办任务", "把下一次复习记在这里。")) +
    "</div></section></div>"
  );
}
const statusLabels = {
  ready: "已索引",
  indexed: "已索引",
  complete: "已完成",
  completed: "已完成",
  processing: "处理中",
  queued: "排队中",
  pending: "等待处理",
  failed: "处理失败",
  partial: "部分待核对",
  review: "待核对",
  error: "处理失败",
};
const statusOf = (d) => statusLabels[d.status] || d.status || "等待处理";
function library() {
  const filtered = S.docs.filter(
    (x) => S.libraryFilter === "all" || x.kind === S.libraryFilter,
  );
  return (
    pageHead(
      labels.library,
      "基础教材与个人上传的课堂资料共享一份课程目录。",
      btn("上传资料", "doc-new", "upload", "btn primary"),
    ) +
    '<div class="tabs wrap">' +
    Object.entries({
      all: "全部",
      textbook: "基础教材",
      teacher: "教师资料",
      personal: "个人资料",
    })
      .map(([k, v]) =>
        btn(
          v,
          "library-filter",
          "",
          k === S.libraryFilter ? "tab active" : "tab",
          dat("id", k),
        ),
      )
      .join("") +
    '</div><div class="doc-list">' +
    (filtered.length
      ? filtered
          .map(
            (d) =>
              '<article class="card material">' +
              materialRow(d, true) +
              '<div class="doc-foot"><span class="pill">' +
              esc(
                statusOf(d) +
                  (d.status === "processing"
                    ? " · " + (d.progress ?? 0) + "%"
                    : ""),
              ) +
              "</span><small>" +
              esc(d.detail || "") +
              "</small></div></article>",
          )
          .join("")
      : empty(
          "library",
          "这里还没有资料",
          "支持 PDF、PPTX、DOCX、Markdown 和 TXT。每份最多 32 MiB，纯文本最多 8 MiB。",
        )) +
    "</div>"
  );
}
const chOptions = (selected, blank = "请选择章节") =>
  '<option value="">' +
  blank +
  "</option>" +
  S.chapters
    .map(
      (c) =>
        '<option value="' +
        esc(c.id) +
        '" ' +
        (idEq(selected, c.id) ? "selected" : "") +
        ">" +
        esc((c.parent_id ? "　" : "") + chapterTitle(c)) +
        "</option>",
    )
    .join("");
function chapterPicker(chapters = []) {
  return (
    '<details class="picker"><summary>关联章节（可多选）</summary><input class="ch-search" placeholder="查找章节" aria-label="查找章节"><div class="ch-picks">' +
    S.chapters
      .map(
        (c) =>
          '<label class="checkline" data-search="' +
          esc(c.title.toLowerCase()) +
          '"><input type="checkbox" name="chapters" value="' +
          esc(c.id) +
          '" ' +
          (chapters.some((x) => idEq(x, c.id)) ? "checked" : "") +
          ">" +
          esc(chapterTitle(c)) +
          "</label>",
      )
      .join("") +
    "</div></details>"
  );
}
function suggestions(d) {
  const ids = d.suggested_chapters || [];
  return ids.length
    ? '<div class="suggestions"><small>系统建议归属　' +
        esc(ids.map(chapterName).join("、")) +
        "</small>" +
        btn("选用建议章节", "use-suggestions", "", "textbtn") +
        "</div>"
    : "";
}
function handlePick(d) {
  const input = $(".ch-search", d);
  if (input)
    input.oninput = () =>
      $$("[data-search]", d).forEach(
        (row) =>
          (row.hidden = !row.dataset.search.includes(
            input.value.toLowerCase(),
          )),
      );
}
const docStatusProgress = (d) =>
  '<div class="detail-list"><div><span>处理状态</span><b>' +
  esc(statusOf(d)) +
  "</b></div><div><span>已登记页数</span><b>" +
  esc(d.pages ?? "未知") +
  "</b></div><div><span>索引片段</span><b>" +
  esc(d.chunks ?? "未知") +
  "</b></div>" +
  (d.progress != null
    ? "<div><span>处理进度</span><b>" +
      esc(typeof d.progress === "number" ? d.progress + "%" : d.progress) +
      "</b></div>"
    : "") +
  "</div>";
function docInfo(id) {
  const d = keyOf(S.docs, id);
  if (!d) return;
  modal(
    "资料详情",
    "<h3>" +
      esc(d.name) +
      "</h3><p>" +
      esc(kinds[d.kind] || d.kind) +
      " · 版本 " +
      esc(d.version) +
      "</p>" +
      docStatusProgress(d) +
      "<p>" +
      esc(d.detail || "") +
      '</p><div class="modal-actions"><a class="btn" href="/api/docs/' +
      encodeURIComponent(d.id) +
      '/file" download>' +
      icon("file", 16) +
      "下载原文件</a>" +
      (!d.readonly
        ? btn("编辑资料", "edit", "edit") +
          btn("更新文件版本", "version", "upload") +
          (d.status === "failed" ||
          d.status === "error" ||
          d.status === "partial"
            ? btn("重试处理", "retry", "history")
            : "") +
          btn("删除", "del", "trash", "btn risk")
        : "") +
      "</div>",
    (dlg) => {
      const action = (a, fn) => {
        const b = $("[data-action=" + a + "]", dlg);
        if (b) b.onclick = (e) => busy(e.currentTarget, fn);
      };
      action("edit", () => docForm("edit", d));
      action("version", () => docForm("version", d));
      action("retry", async () => {
        await api("/docs/" + d.id + "/retry", "POST", {});
        dlg.close();
        await render();
      });
      action("del", () =>
        confirmation(
          "删除资料",
          "这份资料将退出检索。历史答案会保留原版本的标记。",
          "删除资料",
          async () => {
            await api("/docs/" + d.id, "DELETE");
            await render();
          },
        ),
      );
    },
  );
}
function docForm(mode, d = {}) {
  const edit = mode === "edit",
    version = mode === "version";
  modal(
    edit ? "编辑资料" : version ? "更新文件版本" : "上传资料",
    '<form><div class="fields">' +
      (!edit
        ? '<label>选择文件<input type="file" name="file" required accept=".pdf,.pptx,.docx,.md,.txt"></label><small>PDF、PPTX、DOCX 最大 32 MiB；Markdown、TXT 最大 8 MiB。旧版 PPT 请先转存。</small>'
        : '<label>资料名称<input name="name" required maxlength="200" value="' +
          esc(d.name) +
          '"></label>') +
      (!edit && !version
        ? '<label>来源类型<select name="kind"><option value="teacher">教师资料</option><option value="personal">个人笔记或资料</option></select></label>'
        : "") +
      (!version ? chapterPicker(d.chapters) + suggestions(d) : "") +
      '<p class="muted">' +
      (version
        ? "旧答案保留原版本依据。"
        : "未归类的个人材料需先确认归属，才能用于课程问答。") +
      '</p></div><div role="status" class="form-status"></div><footer><button class="btn primary">' +
      (edit ? "保存" : version ? "更新版本" : "上传并处理") +
      "</button></footer></form>",
    (dlg) => {
      handlePick(dlg);
      const sug = $("[data-action=use-suggestions]", dlg);
      if (sug)
        sug.onclick = () => {
          const ids = new Set((d.suggested_chapters || []).map(String));
          $$("input[name=chapters]", dlg).forEach((n) => {
            if (ids.has(n.value)) n.checked = true;
          });
          $(".picker", dlg).open = true;
        };
      const f = $("form", dlg);
      f.onsubmit = (e) => {
        e.preventDefault();
        busy($("footer button", dlg), async () => {
          const data = new FormData(f);
          const chapters = data.getAll("chapters");
          const file = data.get("file");
          if (file && /\.ppt$/i.test(file.name))
            throw new Error("请将旧版 PPT 转存为 PPTX 或 PDF。");
          $(".form-status", f).textContent = edit
            ? "正在保存…"
            : "正在上传并处理文件…";
          try {
            if (edit)
              await api("/docs/" + d.id, "PATCH", {
                name: data.get("name"),
                chapters,
              });
            else {
              data.set("chapters", JSON.stringify(chapters));
              if (!/\.(?:pdf|pptx|docx|md|txt)$/i.test(file?.name || ""))
                throw new Error("支持 PDF、PPTX、DOCX、Markdown 和 TXT。");
              const maxMiB = /\.(?:md|txt)$/i.test(file.name) ? 8 : 32;
              if (file.size > maxMiB * 1024 * 1024)
                throw new Error("该文件类型每份最大 " + maxMiB + " MiB。");
              await upload(
                version ? "/docs/" + d.id + "/version" : "/docs",
                data,
                (percent) => {
                  $(".form-status", f).textContent =
                    percent < 100
                      ? "正在上传 " + percent + "%"
                      : "上传完成，正在登记处理任务…";
                },
              );
            }
            dlg.close();
            notify("资料已保存");
            await render();
          } catch (ex) {
            $(".form-status", f).textContent = ex.message;
            throw ex;
          }
        });
      };
    },
  );
}
function scope() {
  const childMap = {};
  for (const c of S.chapters) {
    (childMap[c.parent_id ?? ""] ??= []).push(c);
  }
  const select = (c) =>
    '<select class="level-select" aria-label="' +
    esc(c.title) +
    ' 范围" data-level="' +
    esc(c.id) +
    '">' +
    levels
      .map(
        (x) =>
          "<option " +
          (c.level === x ? "selected" : "") +
          ">" +
          x +
          "</option>",
      )
      .join("") +
    "</select>";
  function row(c, depth = 0, seen = new Set()) {
    if (seen.has(c.id)) return "";
    const children = childMap[c.id] || [];
    const level = select(c);
    const entry =
      '<div class="scope-row"><label><input type="checkbox" data-scope-check="' +
      esc(c.id) +
      '"><span>' +
      esc(chapterTitle(c)) +
      "</span></label>" +
      level +
      "</div>";
    if (!children.length) return entry;
    return (
      '<div class="scope-branch"><div class="scope-root">' +
      glyph(
        S.expanded.has(c.id) ? "收起章节" : "展开小节",
        "scope-toggle",
        S.expanded.has(c.id) ? "down" : "chevron",
        dat("id", c.id),
      ) +
      entry +
      '</div><div class="scope-children" data-parent="' +
      esc(c.id) +
      '" ' +
      (S.expanded.has(c.id) ? "" : "hidden") +
      ">" +
      children
        .map((n) => row(n, depth + 1, new Set([...seen, c.id])))
        .join("") +
      "</div></div>"
    );
  }
  const roots = S.chapters.filter(
    (x) => !x.parent_id || !keyOf(S.chapters, x.parent_id),
  );
  return (
    pageHead(
      labels.scope,
      "按本学期的考试要求调整章节和小节。",
      btn("保存范围", "scope-save", "check", "btn primary"),
    ) +
    (S.firstRun
      ? '<aside class="onboarding">' +
        icon("leaf", 21) +
        "<div><strong>" +
        (S.firstRun === "saved" ? "课程范围已就绪" : "设置本学期的学习范围") +
        "</strong><p>" +
        (S.firstRun === "saved"
          ? "接下来可以导入课件，或直接向教材提问。"
          : "勾选章节可批量调整，展开章名可单独设置小节。完成后点击“保存范围”。") +
        "</p></div>" +
        (S.firstRun === "saved"
          ? link("导入课件", "library", "upload") +
            link("向教材提问", "chat", "chat")
          : "") +
        "</aside>"
      : "") +
    '<div class="scope-guide">' +
    [
      ["重点", "详细讲解，多练习"],
      ["常规", "正常讲解与练习"],
      ["带过", "概念概览与基础练习"],
      ["不涉及", "从默认问答与练习中排除"],
    ]
      .map(
        ([t, s], i) =>
          '<div><i class="level-dot d' +
          i +
          '"></i><strong>' +
          t +
          "</strong><small>" +
          s +
          "</small></div>",
      )
      .join("") +
    '</div><div class="batch"><label class="checkline"><input type="checkbox" id="check-all">全选</label><select id="batch-level" aria-label="批量范围">' +
    levels.map((x) => "<option>" + x + "</option>").join("") +
    "</select>" +
    btn("应用到选中项", "scope-batch") +
    '<span id="scope-state" role="status"></span></div><div class="card scope-list">' +
    (roots.length
      ? roots.map((c) => row(c)).join("")
      : empty(
          "scope",
          "尚无教材目录",
          "导入基础教材后，可在这里设定课程范围。",
        )) +
    "</div>"
  );
}
function connectScope() {
  function descendants(id) {
    return S.chapters
      .filter((c) => idEq(c.parent_id, id))
      .flatMap((c) => [String(c.id), ...descendants(c.id)]);
  }
  $("#check-all").onchange = (e) =>
    $$("[data-scope-check]").forEach((n) => (n.checked = e.target.checked));
  view().onchange = (e) => {
    if (e.target.matches("[data-scope-check]")) {
      const ids = new Set(descendants(e.target.dataset.scopeCheck));
      $$("[data-scope-check]")
        .filter((n) => ids.has(n.dataset.scopeCheck))
        .forEach((n) => (n.checked = e.target.checked));
    }
    if (e.target.matches("[data-level]"))
      $("#scope-state").textContent = "有未保存的调整";
  };
}
export function evidence(evs = []) {
  if (!Array.isArray(evs) || !evs.length) return "";
  return (
    '<div class="evidences">' +
    evs
      .map(
        (v, i) =>
          '<details class="evidence"><summary>' +
          icon("quote", 15) +
          "依据 " +
          esc(v.n ?? i + 1) +
          "<b>" +
          esc(kinds[v.kind] || v.kind || "资料") +
          "</b>" +
          icon("down", 14) +
          "</summary><div><strong>" +
          esc(v.name || "资料") +
          "</strong><small>" +
          esc(
            [v.version ? "版本 " + v.version : "", v.location]
              .filter(Boolean)
              .join(" · "),
          ) +
          "</small>" +
          (v.quote
            ? "<blockquote>" + esc(v.quote) + "</blockquote>"
            : "<p>本位置没有可确认的文字摘录。</p>") +
          (v.support ? "<p>支持内容　" + esc(v.support) + "</p>" : "") +
          (v.quality ? "<small>" + esc(v.quality) + "</small>" : "") +
          (v.available === false
            ? '<span class="warning">原版本已不可用</span>'
            : "") +
          "</div></details>",
      )
      .join("") +
    "</div>"
  );
}
const answerLabels = {
  partial: "部分问题已解答",
  insufficient: "资料依据不足",
  scope: "超出当前课程范围",
  model_unavailable: "模型暂不可用",
  review: "需要进一步核对",
};
const maxQuestionFiles = 3;
function questionFileList(files = [], draft = false) {
  return files.map(file =>
    '<div class="question-file"><details><summary>' + icon("clip", 14) +
    '<span>' + esc(file.name) + '</span></summary><div class="question-file-preview">' +
    (file.warning ? '<p>' + esc(file.warning) + '</p>' : '') +
    '<pre aria-label="提取的题目文字">' + esc(file.preview || "") + '</pre>' +
    (file.preview_more ? '<small>此处仅显示开头，答题会读取已提取的完整文字。</small>' : '') +
    (draft && file.ocr ? btn("把预览填入题框", "question-copy-preview", "", "btn subtle", dat("id", file.id)) : '') +
    ' <a href="/api/question-attachments/' + encodeURIComponent(file.id) + '/file" download>下载原件</a></div></details>' +
    (draft ? btn("移除", "question-file-delete", "", "btn subtle", dat("id", file.id)) : '') +
    '</div>'
  ).join("");
}
function refreshQuestionFiles() {
  const list = $("#question-files");
  if (list) list.innerHTML = questionFileList(S.questionFiles, true);
  const answering = $("#askform")?.getAttribute("aria-busy") === "true";
  const picker = $("#question-pick");
  if (picker) picker.disabled = answering || S.attachmentUpload || S.questionFiles.length >= maxQuestionFiles;
  const send = $("#ask-send");
  if (send) send.disabled = answering || S.attachmentUpload;
}
async function chooseQuestionFiles(files) {
  if (!files.length) return;
  if ($("#askform")?.getAttribute("aria-busy") === "true") {
    notify("回答生成后即可添加新附件。");
    return;
  }
  if (S.attachmentUpload) {
    notify("请等当前附件提取完成再添加。");
    return;
  }
  if (files.length > maxQuestionFiles - S.questionFiles.length) {
    notify("每次最多附上 3 个题目文件。");
    return;
  }
  if (files.some(f => !isQuestionAttachment(f) || f.size > 10 * 1024 * 1024)) {
    notify("请选择支持的格式，单个附件最多 10 MiB。");
    return;
  }
  const owner = S.user?.id;
  S.attachmentUpload = true;
  refreshQuestionFiles();
  const progress = (text) => {
    const node = $("#question-upload-state");
    if (node) node.textContent = text;
  };
  try {
    for (const file of files) {
      if (S.user?.id !== owner) break;
      progress("正在上传并提取 " + file.name);
      const body = new FormData();
      body.set("file", file);
      try {
        const attached = await api("/question-attachments", "POST", body);
        if (S.user?.id !== owner) return;
        S.questionFiles.push(attached);
        refreshQuestionFiles();
      } catch (err) {
        if (S.user?.id !== owner) return;
        notify(file.name + " · " + err.message);
      }
    }
  } finally {
    if (S.user?.id === owner) {
      S.attachmentUpload = false;
      progress("");
      refreshQuestionFiles();
    }
  }
}
function pasteQuestionAttachments(event) {
  if (!event.clipboardData) return;
  try {
    const files = pastedAttachments(event.clipboardData);
    if (!files.length) return;
    event.preventDefault();
    void chooseQuestionFiles(files);
  } catch (error) {
    event.preventDefault();
    notify(error.message);
  }
}
function chat(thread) {
  const ms = thread?.messages || [];
  S.activeThread = thread;
  const history = S.threads
    .map(
      (t) =>
        '<a href="#chat/' +
        esc(t.id) +
        '" class="history-row">' +
        icon("chat", 17) +
        esc(t.title || "新对话") +
        "</a>",
    )
    .join("");
  const composer =
    '<form id="askform" class="composer"><label class="sr" for="question">输入问题或题目</label><textarea name="question" id="question" rows="3" maxlength="4000" placeholder="输入问题或题目，也可粘贴截图、Word 或 PDF…">' +
    esc(S.suggestion) +
    '</textarea><div id="question-files" class="question-files">' + questionFileList(S.questionFiles, true) +
    '</div><span class="status" id="question-upload-state" role="status"></span><div class="compose-foot"><div class="question-actions">' +
    '<input type="file" id="question-upload" accept="' + questionFileTypes + '" multiple hidden>' +
    '<button type="button" class="btn subtle" id="question-pick" title="PDF、DOCX、PPTX、TXT、Markdown、PNG、JPG、WebP、TIFF，每份最多 10 MiB">' +
    icon("clip", 16) + '添加附件</button></div><button class="btn primary" id="ask-send">' +
    icon("send", 16) +
    '发送</button></div><p class="status" id="ask-state" role="status"></p></form>';
  const msgs = ms
    .map((m, i) =>
      m.role === "user"
        ? '<div class="question-msg"><small>我的提问</small><p>' +
          esc(m.text) +
          "</p>" + questionFileList(m.attachments) + "</div>"
        : '<article class="response"><div class="msg-head"><span class="symbol">' +
          icon("molecule", 17) +
          "</span><strong>知答</strong>" +
          (answerLabels[m.status]
            ? '<span class="pill">' + esc(answerLabels[m.status]) + "</span>"
            : "") +
          '</div><div class="answer-text">' +
          answerContent(m.text, m.examples) +
          "</div>" +
          evidence(m.evidence) +
          '<div class="msg-actions">' +
          btn("存为笔记", "save-answer", "notes", "btn subtle", dat("idx", i)) +
          (m.status === "scope" && i === ms.length - 1
            ? btn("仅本次扩大范围", "expand", "scope", "btn", dat("idx", i))
            : "") +
          (i === ms.length - 1 && ((m.status === "review" && !m.evidence?.length) || m.status === "partial" || m.status === "model_unavailable" || (m.status === "answered" && m.missing_numbers?.length))
            ? btn("用原题重试", "retry-ask", "history", "btn", dat("idx", i))
            : "") +
          "</div></article>",
    )
    .join("");
  return (
    pageHead(
      "课程问答",
      "可以直接解题，也可以核对教材和课堂资料。",
      link("新对话", "chat", "plus"),
    ) +
    '<details class="history"><summary>' +
    icon("history", 17) +
    "历史对话 <small>" +
    S.threads.length +
    "</small></summary><div>" +
    (history || '<p class="muted">还没有对话。</p>') +
    "</div></details>" +
    (ms.length
      ? msgs
      : '<section class="chat-start"><div class="big-icon">' +
        icon("chat", 26) +
        "</div><h2>想一起弄懂什么？</h2><p>提出一个概念、一道习题，或粘贴一段需要解释的原文。</p></section>") +
    composer
  );
}
async function ask(question, expand = false, files = S.questionFiles) {
  const q = question.trim();
  if (!q && !files.length) throw new Error("请输入题目或添加附件。");
  if (S.attachmentUpload) throw new Error("请等附件提取完成。");
  const form = $("#askform");
  if (form?.getAttribute("aria-busy") === "true") return;
  const status = $("#ask-state");
  if (status) status.textContent = "正在处理你的问题…";
  if (form) form.setAttribute("aria-busy", "true");
  refreshQuestionFiles();
  const thread = S.activeThread?.id;
  const route = location.hash;
  const submittedTop = window.scrollY;
  try {
    const a = await api("/ask", "POST", {
      question: q,
      ...(files.length ? { attachment_ids: files.map(f => f.id) } : {}),
      ...(thread ? { thread_id: thread } : {}),
      expand,
    });
    S.suggestion = "";
    if (files === S.questionFiles) S.questionFiles = [];
    if (route === location.hash) {
      if (a.thread_id) {
        const threadHash = "#chat/" + encodeURIComponent(a.thread_id);
        if (location.hash !== threadHash) history.pushState(null, "", threadHash);
        await render({ replyFrom: submittedTop });
      } else {
        notify(a.text || "暂时没有获得答案");
        await render();
      }
    }
  } catch (err) {
    if (status) status.textContent = err.message;
    throw err;
  } finally {
    if (form) form.removeAttribute("aria-busy");
    if (form === $("#askform")) refreshQuestionFiles();
  }
}
function practice() {
  const inScope = S.chapters.filter((c) => c.level !== "不涉及");
  const select =
    '<select name="chapter_id" aria-label="练习章节"><option value="">按课程权重选择</option>' +
    inScope
      .map(
        (c) =>
          '<option value="' +
          esc(c.id) +
          '">' +
          esc(chapterTitle(c)) +
          "</option>",
      )
      .join("") +
    "</select>";
  const types = ["选择题", "判断题", "概念简答"];
  const exs = S.exercises.filter(
    (x) => S.practiceFilter !== "wrong" || x.wrong,
  );
  return (
    pageHead(labels.practice, "依据选定章节生成基础练习，作答后查看解析。") +
    '<section class="card gen-card"><span class="tile-icon peach">' +
    icon("practice", 24) +
    '</span><div class="grow"><h2>生成章节练习</h2><form id="gen-form">' +
    select +
    '<select name="type" aria-label="题型">' +
    types.map((x) => "<option>" + x + "</option>").join("") +
    '</select><button class="btn primary">' +
    icon("plus", 16) +
    '生成一题</button></form></div></section><div class="tabs">' +
    btn(
      "全部练习",
      "ex-filter",
      "",
      "tab " + (S.practiceFilter === "all" ? "active" : ""),
      dat("id", "all"),
    ) +
    btn(
      "错题本",
      "ex-filter",
      "",
      "tab " + (S.practiceFilter === "wrong" ? "active" : ""),
      dat("id", "wrong"),
    ) +
    "</div>" +
    (exs.length
      ? exs.map(exercise).join("")
      : empty(
          "practice",
          S.practiceFilter === "wrong" ? "错题本还是空的" : "还没有练习",
          "可按知识点生成练习，也可到课程问答中输入题目。",
        ))
  );
}
function exercise(x) {
  const show = x.attempted && !S.redo.has(String(x.id));
  return (
    '<article class="card exercise" data-ex="' +
    esc(x.id) +
    '"><div class="ex-meta"><span class="pill">' +
    esc(x.type) +
    "</span>" +
    (x.origin?.includes("本地原文辨析") ? '<span class="pill">本地原文辨析</span>' : "") +
    "<small>" +
    esc((x.origin || "系统生成题").replace(/\s*·\s*本地原文辨析$/, "")) +
    " · " +
    esc(chapterName(x.chapter_id)) +
    "</small></div>" +
    (x.generation_note
      ? '<p class="muted">' + esc(x.generation_note) + "</p>"
      : "") +
    "<h3>" +
    esc(x.question) +
    "</h3>" +
    (x.figure
      ? '<figure class="exercise-figure"><img src="' + esc(x.figure.url) + '" alt="' +
        esc(x.figure.label) + ' 教材原图" loading="lazy"><figcaption>' + esc(x.figure.label) +
        ' · 教材原图</figcaption></figure>'
      : "") +
    (x.stem_issue
      ? '<div class="solution"><p>' + esc(x.stem_issue) + '</p>' +
        btn("按本节重出判断题", "ex-replace-judgement", "plus", "btn", dat("id", x.id)) +
        '</div>'
      : show
      ? exerciseFeedback(x, evidence)
      : '<form class="attempt" ' +
        dat("id", x.id) +
        ">" +
        ((x.options || []).length
          ? x.options
              .map(
                (o) =>
                  '<label class="choice"><input type="radio" required name="response" value="' +
                  esc(o) +
                  '">' +
                  "<span>" + esc(optionLabel(x, o)) + "</span></label>",
              )
              .join("")
          : '<textarea name="response" required rows="3" maxlength="4000" placeholder="写下你的回答"></textarea>') +
        '<button class="btn primary">提交并查看解析</button></form>') +
    '<div class="ex-actions">' +
    btn(
      x.wrong ? "移出错题本" : "加入错题本",
      "ex-wrong",
      "bookmark",
      "btn subtle",
      dat("id", x.id),
    ) +
    (show
      ? (!x.example && x.grade !== "需核对原页" && (x.evidence || []).some(e => e.available !== false)
          ? btn("用例子讲解", "ex-explain", "chat", "btn", dat("id", x.id))
          : "") +
        btn("再次练习", "ex-redo", "history", "btn subtle", dat("id", x.id)) +
        btn("存为笔记", "ex-save", "notes", "btn subtle", dat("id", x.id))
      : "") +
    "</div></article>"
  );
}
function replaceExerciseCard(card, updated) {
  S.exercises = S.exercises.map(item => idEq(item.id, updated.id) ? updated : item);
  if (!card?.isConnected) return null;
  card.outerHTML = exercise(updated);
  return $('article[data-ex="' + CSS.escape(String(updated.id)) + '"]');
}
function taskForm() {
  modal(
    "添加学习任务",
    '<form><div class="fields"><label>任务内容<input name="title" required maxlength="160" placeholder="例如：复习本周讲解的概念"></label><label>关联章节<select name="chapter_id">' +
      chOptions(null, "无") +
      '</select></label></div><footer><button class="btn primary">保存任务</button></footer></form>',
    (d) => {
      $("form", d).onsubmit = (e) => {
        e.preventDefault();
        busy($("footer button", d), async () => {
          const val = Object.fromEntries(new FormData(e.target));
          await api("/tasks", "POST", {
            title: val.title,
            ...(val.chapter_id ? { chapter_id: val.chapter_id } : {}),
          });
          d.close();
          await render();
        });
      };
    },
  );
}
function tasks() {
  const todo = S.tasks.filter((t) => !t.done),
    done = S.tasks.filter((t) => t.done);
  return (
    pageHead(
      labels.tasks,
      "随时记下要复习的章节与待完成的学习安排。",
      btn("添加任务", "task-new", "plus", "btn primary"),
    ) +
    sectionTitle("待完成 · " + todo.length) +
    '<div class="card">' +
    (todo.length
      ? todo.map((t) => taskRow(t, true)).join("")
      : empty("tasks", "暂无待完成的任务")) +
    "</div>" +
    sectionTitle("已完成 · " + done.length) +
    '<div class="card">' +
    (done.length
      ? done.map((t) => taskRow(t, true)).join("")
      : empty("check", "完成的任务会显示在这里")) +
    "</div>"
  );
}
function settings(conf) {
  const vals = [
    ["当前账户", S.user.username],
    ["课程", conf.course || "有机化学"],
    ["配置的课程范围", String(conf.scope_count ?? 0) + " 项"],
    ["可访问资料", String(conf.docs_count ?? 0) + " 份"],
    ["问答模型", conf.model],
    ["资料检索", conf.retrieval],
    ["模型调用状态", conf.billing_status],
  ];
  return (
    pageHead(labels.settings) +
    '<section class="card settings-card"><h2>账户与课程</h2><div class="detail-list">' +
    vals
      .map(
        ([k, v]) =>
          "<div><span>" +
          esc(k) +
          "</span><b>" +
          esc(v ?? "未配置") +
          "</b></div>",
      )
      .join("") +
    "</div>" +
    btn("退出登录", "logout", "logout") +
    "</section>"
  );
}
async function render({ replyFrom = null } = {}) {
  if (!S.user) return;
  const ticket = ++renderId;
  clearTimeout(poll);
  const path = location.hash.slice(1) || "home";
  const [requested, id] = path.split("/");
  const page = Object.hasOwn(labels, requested) ? requested : "home";
  const appendingReply = page === "chat" && replyFrom !== null;
  if (previousRoute.startsWith("notes") && previousRoute !== path) {
    try {
      await flushNotes();
    } catch (e) {
      notify("笔记保存失败：" + e.message);
      history.replaceState(null, "", "#" + previousRoute);
      return;
    }
  }
  if (ticket !== renderId) return;
  if (page !== "practice") S.practiceSelection = null;
  else if (!S.practiceSelection || previousRoute !== path)
    S.practiceSelection = { chapter_id: "", type: "选择题" };
  previousRoute = path;
  $("#root").classList.remove("menu-open");
  $("#crumb").textContent = labels[page];
  $$(".navitem").forEach((n) => {
    n.classList.toggle("active", n.dataset.page === page);
    if (n.dataset.page === page) n.setAttribute("aria-current", "page");
    else n.removeAttribute("aria-current");
  });
  view().onchange = null;
  view().onsubmit = null;
  if (!appendingReply) view().innerHTML = '<div class="loading">正在读取…</div>';
  try {
    const needed = {
      home: ["docs", "tasks", "chapters"],
      library: ["docs", "chapters"],
      scope: ["chapters"],
      chat: ["threads"],
      practice: ["exercises", "chapters"],
      notes: ["notes", "chapters"],
      tasks: ["tasks", "chapters"],
      settings: [],
    };
    await load(...needed[page]);
    if (ticket !== renderId) return;
    let html = "",
      setup;
    if (page === "home") html = home();
    if (page === "library") html = library();
    if (page === "scope") {
      html = scope();
      setup = connectScope;
    }
    if (page === "chat") {
      const thread = id
        ? await api("/threads/" + encodeURIComponent(id))
        : null;
      if (ticket !== renderId) return;
      html = chat(thread);
      setup = () => {
        const picker = $("#question-upload");
        $("#question-pick").onclick = () => picker.click();
        picker.onchange = () => {
          const files = [...picker.files];
          picker.value = "";
          chooseQuestionFiles(files);
        };
        $("#askform").onpaste = pasteQuestionAttachments;
        refreshQuestionFiles();
        $("#askform").onsubmit = (e) => {
          e.preventDefault();
          busy($("#ask-send"), () => ask($("#question").value));
        };
      };
    }
    if (page === "practice") {
      html = practice();
      setup = () => {
        const selection = S.practiceSelection;
        const form = $("#gen-form");
        const chapter = form.elements.chapter_id;
        if ([...chapter.options].some(option => option.value === selection.chapter_id))
          chapter.value = selection.chapter_id;
        form.elements.type.value = selection.type;
        form.onchange = () => Object.assign(selection, Object.fromEntries(new FormData(form)));
        view().onsubmit = (e) => {
          e.preventDefault();
          const f = e.target;
          const vals = Object.fromEntries(new FormData(f));
          if (f === form) Object.assign(selection, vals);
          if (!vals.chapter_id) delete vals.chapter_id;
          busy($("button", f), async () => {
            if (f.id === "gen-form") {
              await api("/exercises", "POST", vals);
              if (selection !== S.practiceSelection) return;
              S.practiceFilter = "all";
              notify("新练习已生成");
              await render();
            } else {
              const card = f.closest("article[data-ex]");
              const updated = await api("/exercises/" + f.dataset.id + "/attempt", "POST", vals);
              S.redo.delete(String(f.dataset.id));
              const replacement = replaceExerciseCard(card, updated);
              const result = replacement?.querySelector(".attempt-result");
              result?.focus({ preventScroll: true });
              result?.scrollIntoView({ block: "nearest" });
            }
          });
        };
      };
    }
    if (page === "notes") {
      const result = notesView(S, id, {
        go: goto,
        refresh: render,
        evidence,
        chapterName,
        chOptions,
        noteTree,
      });
      html = result.html;
      setup = result.setup;
    }
    if (page === "tasks") html = tasks();
    if (page === "settings") html = settings(await api("/settings"));
    if (ticket !== renderId) return;
    const scrollTop = window.scrollY;
    view().innerHTML = html;
    $("#side-tree").innerHTML =
      noteTree() ||
      '<a class="tree-placeholder" href="#notes">创建第一篇笔记</a>';
    setup?.();
    if (appendingReply) {
      // Keep the reading position if the student scrolled back while waiting.
      if (scrollTop < replyFrom - 64) {
        window.scrollTo(0, scrollTop);
      } else {
        $(".response:last-of-type", view())?.scrollIntoView({ block: "start" });
      }
    }
    drawArt();
    document.title = labels[page] + " · 知答 RAG";
    if (
      page === "library" &&
      S.docs.some((d) =>
        [
          "processing",
          "queued",
          "pending",
          "indexing",
          "处理中",
          "排队中",
        ].includes(d.status),
      )
    )
      poll = setTimeout(() => {
        if (!$("#dialog").open) render();
        else poll = setTimeout(render, 6500);
      }, 5500);
  } catch (e) {
    if (ticket !== renderId) return;
    if (e.status === 401) {
      auth();
      return;
    }
    view().innerHTML =
      empty("info", "暂时无法打开页面", e.message) +
      btn("重新加载", "refresh", "history");
  }
}
async function saveFrom(source, title) {
  const n = await api("/notes", "POST", {
    ...(title ? { title: String(title).slice(0, 100) } : {}),
    source,
    blocks: [],
  });
  goto("notes/" + n.id);
}
async function act(a, node) {
  const id = node.dataset.id;
  if (a === "switch-auth") {
    register = !register;
    auth();
  }
  if (a === "reload") location.reload();
  if (a === "refresh") await render();
  if (a === "menu") $("#root").classList.add("menu-open");
  if (a === "hide-menu") $("#root").classList.remove("menu-open");
  if (a === "logout")
    confirmation(
      "退出学习空间",
      "学习记录已保存在当前账户。",
      "退出登录",
      async () => {
        await flushNotes();
        await api("/logout", "POST", {});
        S.notes = [];
        S.suggestion = "";
        S.activeThread = null;
        S.redo.clear();
        S.expanded.clear();
        previousRoute = "";
        location.hash = "home";
        auth();
      },
    );
  if (a === "quick-note") {
    await flushNotes();
    const n = await api("/notes", "POST", {
      title: "无标题笔记",
      blocks: [{ type: "paragraph", text: "" }],
    });
    goto("notes/" + n.id);
  }
  if (a === "library-filter") {
    S.libraryFilter = id;
    await render();
  }
  if (a === "doc-info") docInfo(id);
  if (a === "doc-new") docForm("new");
  if (a === "scope-toggle") {
    const c = keyOf(S.chapters, id);
    const open = !S.expanded.has(c.id);
    if (open) S.expanded.add(c.id);
    else S.expanded.delete(c.id);
    const panel = node
      .closest(".scope-branch")
      .querySelector(":scope > .scope-children");
    panel.hidden = !open;
    node.innerHTML = icon(open ? "down" : "chevron", 17);
    node.setAttribute("aria-label", open ? "收起章节" : "展开小节");
  }
  if (a === "scope-batch") {
    const ids = new Set(
      $$("[data-scope-check]:checked").map((n) => n.dataset.scopeCheck),
    );
    if (!ids.size) {
      notify("请先选中章节");
      return;
    }
    $$("[data-level]")
      .filter((n) => ids.has(n.dataset.level))
      .forEach((n) => (n.value = $("#batch-level").value));
    $("#scope-state").textContent = "有未保存的调整";
  }
  if (a === "scope-save") {
    const changes = {};
    $$("[data-level]").forEach((n) => {
      if (keyOf(S.chapters, n.dataset.level)?.level !== n.value)
        changes[n.dataset.level] = n.value;
    });
    if (Object.keys(changes).length)
      await api("/scope", "PUT", { levels: changes });
    if (S.firstRun) S.firstRun = "saved";
    await render();
    notify("课程范围已保存");
  }
  if (a === "task-new") taskForm();
  if (a === "task-delete")
    confirmation(
      "删除学习任务",
      "此任务将从列表中移除。",
      "删除任务",
      async () => {
        await api("/tasks/" + id, "DELETE");
        await render();
      },
    );
  if (a === "question-file-delete") {
    await api("/question-attachments/" + id, "DELETE");
    S.questionFiles = S.questionFiles.filter(f => !idEq(f.id, id));
    refreshQuestionFiles();
  }
  if (a === "question-copy-preview") {
    const file = keyOf(S.questionFiles, id);
    const target = $("#question");
    if (file && target) {
      const combined = [target.value, file.preview].filter(Boolean).join("\n\n");
      if (combined.length > target.maxLength) throw new Error("题框空间不足，请复制需要核对的那一段。");
      target.value = combined;
      target.focus();
      notify("请核对填入的文字，再发送。");
    }
  }
  if (a === "expand" || a === "retry-ask") {
    const ms = S.activeThread?.messages || [];
    const q = ms
      .slice(0, Number(node.dataset.idx))
      .reverse()
      .find((m) => m.role === "user");
    if (q) await ask(q.text, a === "expand", q.attachments || []);
  }
  if (a === "save-answer") {
    await saveFrom({ thread_id: S.activeThread.id, message_index: Number(node.dataset.idx) });
  }
  if (a === "ex-filter") {
    S.practiceFilter = id;
    await render();
  }
  if (a === "ex-replace-judgement") {
    const item = keyOf(S.exercises, id);
    const created = await api("/exercises", "POST", { type: "判断题", chapter_id: item.chapter_id });
    S.practiceFilter = "all";
    await render();
    $('article[data-ex="' + CSS.escape(String(created.id)) + '"]')?.scrollIntoView({ block: "start" });
  }
  if (a === "ex-wrong") {
    const item = keyOf(S.exercises, id);
    await api("/exercises/" + id, "PATCH", { wrong: !item.wrong });
    await render();
  }
  if (a === "ex-redo") {
    S.redo.add(String(id));
    await render();
  }
  if (a === "ex-explain") {
    const card = node.closest("article[data-ex]");
    const updated = await api("/exercises/" + id + "/explain", "POST", {});
    replaceExerciseCard(card, updated)?.querySelector(".worked-example")?.focus();
  }
  if (a === "ex-save") {
    const x = keyOf(S.exercises, id);
    await saveFrom({ exercise_id: x.id }, x.question);
  }
}
document.addEventListener("click", (e) => {
  const node = e.target.closest("[data-action]");
  if (node && !node.closest("#dialog") && !node.closest("[data-notes]"))
    busy(node, () => act(node.dataset.action, node));
});
document.addEventListener("keydown", (e) => {
  if (!(e.metaKey || e.ctrlKey) || e.key.toLowerCase() !== "v" || e.defaultPrevented)
    return;
  if (!e.target.closest("textarea, input, [contenteditable], dialog"))
    $("#question")?.focus({ preventScroll: true });
});
document.addEventListener("change", (e) => {
  const input = e.target;
  if (input.matches("[data-task]"))
    busy(input, async () => {
      try {
        await api("/tasks/" + input.dataset.task, "PATCH", {
          done: input.checked,
        });
        await render();
      } catch (ex) {
        input.checked = !input.checked;
        throw ex;
      }
    });
});
window.addEventListener("hashchange", () => {
  window.scrollTo(0, 0);
  render();
});
start();
