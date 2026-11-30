import {
  icon,
  esc,
  $,
  $$,
  notify,
  api,
  busy,
  empty,
  btn,
  glyph,
  link,
  pageHead,
  modal,
  confirmation,
  idEq,
} from "./ui.js";
import { answerContent } from "./chat-answer.js";
import { exerciseFeedback, optionLabel } from "./lesson.js";
const types = {
  paragraph: "段落",
  heading: "标题",
  list: "列表",
  todo: "待办",
  quote: "引用",
  toggle: "折叠块",
  table: "表格",
};
let session = null;
const safeType = (t) => (Object.hasOwn(types, t) ? t : "paragraph");
const list = (b) => (Array.isArray(b) ? b : []);
function newBlock(type = "paragraph") {
  return type === "table"
    ? {
        type,
        text: "",
        cells: [
          ["", ""],
          ["", ""],
        ],
      }
    : type === "toggle"
      ? { type, text: "", body: "", open: true }
      : { type, text: "", checked: false };
}
function runsHTML(b) {
  if (
    !Array.isArray(b.runs) ||
    b.runs.map((r) => r.text).join("") !== String(b.text ?? "")
  )
    return esc(b.text);
  return b.runs
    .map((r) => {
      let html = esc(r.text);
      if (r.b) html = "<strong>" + html + "</strong>";
      if (r.i) html = "<em>" + html + "</em>";
      if (r.u) html = "<u>" + html + "</u>";
      return html;
    })
    .join("");
}
function readRuns(el) {
  const runs = [];
  function add(text, style) {
    if (!text) return;
    const last = runs.at(-1);
    if (
      last &&
      ["b", "i", "u"].every((k) => Boolean(last[k]) === Boolean(style[k]))
    )
      last.text += text;
    else runs.push({ text, ...style });
  }
  function walk(n, style) {
    if (n.nodeType === Node.TEXT_NODE) {
      add(n.nodeValue, style);
      return;
    }
    if (n.nodeType !== Node.ELEMENT_NODE) return;
    const tag = n.tagName;
    if (tag === "BR") {
      add("\n", style);
      return;
    }
    const next = { ...style };
    if (["B", "STRONG"].includes(tag)) next.b = true;
    if (["I", "EM"].includes(tag)) next.i = true;
    if (tag === "U") next.u = true;
    for (const c of n.childNodes) walk(c, next);
  }
  for (const n of el.childNodes) walk(n, {});
  return runs;
}
function renderBlock(b, i) {
  let type = safeType(b.type);
  const content =
    '<div class="editable ' +
    type +
    '" data-edit="text" role="textbox" aria-label="' +
    types[type] +
    '内容" contenteditable="true" data-placeholder="' +
    (type === "heading"
      ? "小节标题"
      : type === "toggle"
        ? "折叠块标题"
        : "输入内容，输入 / 选择块类型") +
    '">' +
    runsHTML(b) +
    "</div>";
  let inner = content;
  if (type === "list")
    inner = '<span class="bullet" aria-hidden="true">•</span>' + content;
  if (type === "todo")
    inner =
      '<input data-edit="checked" type="checkbox" aria-label="笔记待办完成状态" ' +
      (b.checked ? "checked" : "") +
      ">" +
      content;
  if (type === "toggle")
    inner =
      '<div class="grow"><div class="toggle-line">' +
      glyph(
        b.open === false ? "展开" : "收起",
        "toggle",
        b.open === false ? "chevron" : "down",
      ) +
      content +
      '</div><textarea data-edit="body" aria-label="折叠块正文" placeholder="折叠的内容" ' +
      (b.open === false ? "hidden" : "") +
      ">" +
      esc(b.body) +
      "</textarea></div>";
  if (type === "table") {
    const rows = list(b.cells).length
      ? b.cells
      : [
          ["", ""],
          ["", ""],
        ];
    inner =
      '<div class="table-block"><div class="table-scroll"><table><tbody>' +
      rows
        .map(
          (r, y) =>
            "<tr>" +
            list(r)
              .map(
                (v, x) =>
                  '<td><input aria-label="第 ' +
                  (y + 1) +
                  " 行第 " +
                  (x + 1) +
                  ' 列" data-row="' +
                  y +
                  '" data-col="' +
                  x +
                  '" value="' +
                  esc(v) +
                  '"></td>',
              )
              .join("") +
            "</tr>",
        )
        .join("") +
      '</tbody></table></div><div class="table-ops">' +
      btn("添加行", "row", "plus", "textbtn") +
      btn("添加列", "col", "plus", "textbtn") +
      "</div></div>";
  }
  return (
    '<div class="block" data-idx="' +
    i +
    '"><div class="block-main">' +
    inner +
    '</div><div class="block-tools">' +
    glyph("块操作", "options", "more") +
    "</div></div>"
  );
}
function metaForm(s, cx, rerender) {
  const n = s.n;
  const descend = new Set([String(n.id)]);
  let count;
  do {
    count = descend.size;
    for (const x of cx.S.notes)
      if (descend.has(String(x.parent_id))) descend.add(String(x.id));
  } while (count !== descend.size);
  modal(
    "笔记属性",
    '<form><div class="fields"><label>上级页面<select name="parent_id"><option value="">工作区根目录</option>' +
      cx.S.notes
        .filter((x) => !descend.has(String(x.id)))
        .map(
          (x) =>
            '<option value="' +
            esc(x.id) +
            '" ' +
            (idEq(n.parent_id, x.id) ? "selected" : "") +
            ">" +
            esc(x.title) +
            "</option>",
        )
        .join("") +
      '</select></label><label>关联章节<select name="chapter_id">' +
      cx.chOptions(n.chapter_id, "未关联章节") +
      '</select></label><label>标签<input name="tags" value="' +
      esc((n.tags || []).join("，")) +
      '" placeholder="用逗号分隔多个标签"></label><label class="checkline"><input type="checkbox" name="favorite" ' +
      (n.favorite ? "checked" : "") +
      '>收藏这篇笔记</label></div><footer><button class="btn primary">保存属性</button></footer></form>',
    (d) => {
      $("form", d).onsubmit = (e) => {
        e.preventDefault();
        busy($("footer button", d), async () => {
          const data = Object.fromEntries(new FormData(e.target));
          Object.assign(n, {
            parent_id: data.parent_id || null,
            chapter_id: data.chapter_id || null,
            tags: data.tags
              .split(/[,，]/)
              .map((v) => v.trim())
              .filter(Boolean),
            favorite: !!data.favorite,
          });
          changed(s);
          await flushNotes();
          d.close();
          await rerender();
        });
      };
    },
  );
}
function indicator(text) {
  const node = $("#note-save");
  if (node) node.textContent = text;
}
function changed(s) {
  s.seq++;
  indicator("有未保存的修改");
  clearTimeout(s.timer);
  s.timer = setTimeout(
    () =>
      flushNotes().catch((err) => {
        indicator("保存失败，请重试或保存副本");
        notify(err.message);
      }),
    650,
  );
}
export async function flushNotes() {
  const s = session;
  if (!s) return;
  clearTimeout(s.timer);
  if (s.inflight) {
    await s.inflight;
    if (s.saved < s.seq) await flushNotes();
    return;
  }
  if (s.saved === s.seq) return;
  const seq = s.seq,
    n = s.n;
  indicator("正在保存…");
  const payload = {
    title: n.title.trim() || "无标题笔记",
    blocks: n.blocks,
    parent_id: n.parent_id ?? null,
    chapter_id: n.chapter_id ?? null,
    tags: n.tags || [],
    favorite: Boolean(n.favorite),
    revision: n.revision,
  };
  s.inflight = api("/notes/" + n.id, "PATCH", payload)
    .then((r) => {
      n.revision = r.revision;
      s.saved = seq;
      indicator("已自动保存");
      const side = document.querySelector(
        '.tree-link[href="#notes/' + CSS.escape(String(n.id)) + '"] span',
      );
      if (side) side.textContent = payload.title;
    })
    .finally(() => (s.inflight = null));
  await s.inflight;
  if (s.saved < s.seq) await flushNotes();
}
window.addEventListener("beforeunload", (e) => {
  if (session && session.seq !== session.saved) {
    e.preventDefault();
    e.returnValue = "";
  }
});
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "hidden") flushNotes().catch(() => {});
});
function renderBlocks(s, focus) {
  const box = $("#blocks");
  if (!box) return;
  box.innerHTML = s.n.blocks.map(renderBlock).join("");
  if (focus !== undefined)
    $(
      '[data-idx="' +
        focus +
        '"] [contenteditable], [data-idx="' +
        focus +
        '"] input:not([type=checkbox])',
      box,
    )?.focus();
}
function splitBlock(s, idx, editable) {
  const selection = window.getSelection();
  if (!selection.rangeCount) return;
  const selected = selection.getRangeAt(0);
  if (
    !editable.contains(selected.startContainer) ||
    !editable.contains(selected.endContainer)
  )
    return;
  const before = document.createRange(),
    after = document.createRange();
  before.selectNodeContents(editable);
  before.setEnd(selected.startContainer, selected.startOffset);
  after.selectNodeContents(editable);
  after.setStart(selected.endContainer, selected.endOffset);
  const current = s.n.blocks[idx];
  const next = newBlock(
    current.text && ["todo", "list"].includes(current.type)
      ? current.type
      : "paragraph",
  );
  for (const [range, block] of [
    [before, current],
    [after, next],
  ]) {
    block.runs = readRuns(range.cloneContents());
    block.text = block.runs.map((r) => r.text).join("");
  }
  s.n.blocks.splice(idx + 1, 0, next);
  changed(s);
  renderBlocks(s, idx + 1);
}
function replaceType(s, idx, type, append) {
  const bs = s.n.blocks;
  const old = bs[idx] || newBlock();
  if (append) {
    bs.splice(idx + 1, 0, newBlock(type));
    idx++;
  } else
    bs[idx] = {
      ...newBlock(type),
      text: old.text === "/" ? "" : old.text || "",
      ...(old.text !== "/" && old.runs ? { runs: old.runs } : {}),
    };
  changed(s);
  renderBlocks(s, idx);
}
function blockMenu(s, idx, append = false) {
  modal(
    append ? "添加内容块" : "块操作",
    '<div class="block-menu">' +
      Object.entries(types)
        .map(([k, v]) => btn(v, "type", "", "btn", 'data-type="' + k + '"'))
        .join("") +
      "</div>" +
      (!append
        ? '<div class="modal-actions">' +
          btn("上移", "up", "up") +
          btn("下移", "down", "down") +
          btn("下方插入", "append", "plus") +
          btn("删除块", "remove", "trash") +
          "</div>"
        : ""),
    (d) => {
      const bs = s.n.blocks;
      const by = (a) => $("[data-action=" + a + "]", d);
      if (by("up")) by("up").disabled = idx === 0;
      if (by("down")) by("down").disabled = idx >= bs.length - 1;
      $$("[data-type]", d).forEach(
        (b) =>
          (b.onclick = () => {
            d.close();
            replaceType(s, idx, b.dataset.type, append);
          }),
      );
      if (!append) {
        by("append").onclick = () => blockMenu(s, idx, true);
        by("up").onclick = () => {
          [bs[idx], bs[idx - 1]] = [bs[idx - 1], bs[idx]];
          changed(s);
          d.close();
          renderBlocks(s, idx - 1);
        };
        by("down").onclick = () => {
          [bs[idx], bs[idx + 1]] = [bs[idx + 1], bs[idx]];
          changed(s);
          d.close();
          renderBlocks(s, idx + 1);
        };
        by("remove").onclick = () => {
          bs.splice(idx, 1);
          if (!bs.length) bs.push(newBlock());
          changed(s);
          d.close();
          renderBlocks(s, Math.min(idx, bs.length - 1));
        };
      }
    },
  );
}
function cards(S) {
  return S.notes
    .map(
      (n) =>
        '<a class="card note-link" href="#notes/' +
        esc(n.id) +
        '"><span class="doc-icon">' +
        icon("notes", 20) +
        '</span><div class="grow"><strong>' +
        esc(n.title || "无标题笔记") +
        "</strong><small>" +
        esc(
          [n.favorite ? "已收藏" : "", ...(n.tags || [])]
            .filter(Boolean)
            .join(" · ") || "独立页面",
        ) +
        "</small></div>" +
        icon("chevron", 16) +
        "</a>",
    )
    .join("");
}

function savedQuestion(source) {
  const files = source.question_attachments || [];
  const onlyAttachments = files.length &&
    /^请(?:解答附件中的题目|回答附件中的问题)。$/.test(source.question);
  const question = onlyAttachments ? "" : esc(source.question).replace(
    /^([ \t]*)([A-HＡ-Ｈ][.．、:：)）])/gm,
    "$1<strong>$2</strong>",
  );
  if (!question && !files.length) return "";
  return '<section class="note-question"><h3>原题</h3>' +
    (question ? '<p class="note-question-text">' + question + '</p>' : '') +
    files.map(file => '<details class="note-attachment"' + (onlyAttachments ? ' open' : '') +
      '><summary>' + esc(file.name) + '</summary><p class="note-question-text">' +
      esc(file.preview) + '</p><a href="/api/question-attachments/' + encodeURIComponent(file.id) +
      '/file" download>下载原件</a></details>').join("") + '</section>';
}

export function notesView(S, id, ctx) {
  const cx = { ...ctx, S };
  const existing = S.notes.find((n) => idEq(n.id, id));
  if (!id || !existing) {
    session = null;
    return {
      html:
        pageHead(
          "学习笔记",
          "将课堂想法、问答和错题整理为自己的页面。",
          btn("新建笔记", "quick-note", "plus", "btn primary"),
        ) +
        '<div class="note-list">' +
        (cards(S) ||
          empty(
            "notes",
            "还没有笔记",
            "点击“新建笔记”，或在问答和练习中选择“存为笔记”。",
          )) +
        "</div>",
    };
  }
  const n = structuredClone(existing);
  if (!Array.isArray(n.blocks) || !n.blocks.length) n.blocks = [newBlock()];
  const s = { n, seq: 0, saved: 0, inflight: null, timer: 0 };
  session = s;
  const src = n.source;
  const review = src?.review;
  const sourceCard = !src ? "" : '<section class="note-source" aria-label="学习记录">' +
    (review
      ? (review.question === n.title ? '' : '<h3>' + esc(review.question) + '</h3>') +
        (review.type === "选择题" && review.options?.length
          ? '<ul class="note-options">' + review.options.map(option => {
            const label = esc(optionLabel(review, option));
            return '<li>' + (option === review.answer ? '<strong>' + label + '</strong>' : label) + '</li>';
          }).join("") + '</ul>'
          : '') +
        exerciseFeedback({ ...review, evidence: src.evidence }, ctx.evidence)
      : savedQuestion(src) +
        '<section class="note-explanation"><h3>答案与知识点</h3><div class="answer-text">' +
        answerContent(src.text, src.examples) + '</div>' + ctx.evidence(src.evidence) + '</section>') +
    "</section>";
  const body =
    '<div class="note-toolbar">' +
    link("所有笔记", "notes", "notes", "textbtn") +
    '<span id="note-save" role="status">已保存</span>' +
    glyph("笔记属性", "meta", "settings") +
    glyph("更多笔记操作", "note-more", "more") +
    '</div><div class="note-heading"><div class="note-title-field"><span id="note-title-size" aria-hidden="true">' +
    esc(n.title) +
    '</span><textarea id="note-title" aria-label="笔记标题" rows="1" maxlength="160" placeholder="无标题笔记">' +
    esc(n.title) +
    '</textarea></div><p>' +
    esc(
      [
        n.chapter_id ? ctx.chapterName(n.chapter_id) : "",
        n.favorite ? "已收藏" : "",
        ...(n.tags || []),
      ]
        .filter(Boolean)
        .join(" · "),
    ) +
    "</p></div>" +
    sourceCard +
    (src ? '<h3 class="note-writing-title">我的笔记</h3>' : '') +
    '<div class="formatbar" aria-label="选中文字格式"><span>文本格式</span><button type="button" title="加粗" aria-label="加粗" data-format="bold"><b>B</b></button><button type="button" title="斜体" aria-label="斜体" data-format="italic"><i>I</i></button><button type="button" title="下划线" aria-label="下划线" data-format="underline"><u>U</u></button></div><div id="blocks">' +
    n.blocks.map(renderBlock).join("") +
    "</div>" +
    btn("添加内容块", "new-block", "plus", "btn subtle") +
    '<p class="editor-tip">输入 / 打开块菜单。选中文字可调整格式。</p>';
  return {
    html: '<section data-notes class="editor">' + body + "</section>",
    setup: () => {
      const wrapper = $("[data-notes]");
      $("#note-title").oninput = (e) => {
        n.title = e.target.value.replace(/[\r\n]+/g, " ");
        if (e.target.value !== n.title) e.target.value = n.title;
        $("#note-title-size").textContent = n.title;
        changed(s);
      };
      $("#note-title").onkeydown = (e) => {
        if (e.key === "Enter" && !e.isComposing) e.preventDefault();
      };
      wrapper.addEventListener("paste", (e) => {
        if (e.target.closest("[contenteditable]")) {
          e.preventDefault();
          document.execCommand(
            "insertText",
            false,
            e.clipboardData.getData("text/plain"),
          );
        }
      });
      wrapper.addEventListener("drop", (e) => {
        if (e.target.closest("[contenteditable]")) e.preventDefault();
      });
      wrapper.addEventListener("keydown", (e) => {
        const editable = e.target.closest("[contenteditable]");
        if (!editable) return;
        const idx = Number(editable.closest("[data-idx]").dataset.idx);
        if (
          e.key === "/" &&
          editable.textContent.trim() === "" &&
          !e.isComposing
        ) {
          e.preventDefault();
          blockMenu(s, idx);
          return;
        }
        if (
          e.key === "Enter" &&
          !e.shiftKey &&
          !e.isComposing &&
          e.keyCode !== 229
        ) {
          e.preventDefault();
          splitBlock(s, idx, editable);
        }
      });
      wrapper.addEventListener("input", (e) => {
        const row = e.target.closest("[data-idx]");
        if (!row) return;
        const idx = Number(row.dataset.idx),
          b = n.blocks[idx];
        if (e.target.dataset.edit === "text") {
          const runs = readRuns(e.target);
          b.text = runs.map((r) => r.text).join("");
          b.runs = runs;
        } else if (e.target.dataset.edit === "body") b.body = e.target.value;
        else if (e.target.dataset.edit === "checked")
          b.checked = e.target.checked;
        else if (e.target.hasAttribute("data-row")) {
          b.cells[Number(e.target.dataset.row)][Number(e.target.dataset.col)] =
            e.target.value;
          b.text = b.cells.map((r) => r.join(" | ")).join("\n");
        } else return;
        changed(s);
      });
      wrapper.addEventListener("mousedown", (e) => {
        if (e.target.closest("[data-format]")) e.preventDefault();
      });
      wrapper.addEventListener("click", (e) => {
        const fmt = e.target.closest("[data-format]");
        if (fmt) {
          const sel = window.getSelection();
          const editing =
            sel.anchorNode?.parentElement?.closest("[contenteditable]");
          if (!editing || !wrapper.contains(editing) || sel.isCollapsed) {
            notify("请先在内容块中选中文字");
            return;
          }
          document.execCommand(fmt.dataset.format, false);
          return;
        }
        const b = e.target.closest("[data-action]");
        if (!b) return;
        const a = b.dataset.action,
          idx = Number(b.closest("[data-idx]")?.dataset.idx ?? 0);
        busy(b, async () => {
          if (a === "meta") metaForm(s, cx, ctx.refresh);
          if (a === "note-more")
            modal(
              "笔记操作",
              '<div class="modal-actions">' +
                btn("立即保存", "save", "check") +
                btn("保存一份副本", "copy", "notes") +
                btn("删除笔记", "delete", "trash", "btn risk") +
                "</div>",
              (d) => {
                $("[data-action=save]", d).onclick = (e) =>
                  busy(e.currentTarget, async () => {
                    await flushNotes();
                    d.close();
                    notify("已保存");
                  });
                $("[data-action=copy]", d).onclick = (e) =>
                  busy(e.currentTarget, async () => {
                    const copy = await api("/notes", "POST", {
                      title: n.title + "（副本）",
                      blocks: n.blocks,
                      parent_id: n.parent_id,
                      chapter_id: n.chapter_id,
                      tags: n.tags,
                      ...(n.source ? { source: { note_id: n.id } } : {}),
                    });
                    s.saved = s.seq;
                    d.close();
                    ctx.go("notes/" + copy.id);
                  });
                $("[data-action=delete]", d).onclick = () =>
                  confirmation(
                    "删除笔记",
                    "子页面会保留在工作区根目录。",
                    "删除笔记",
                    async () => {
                      await flushNotes();
                      await api("/notes/" + n.id, "DELETE");
                      session = null;
                      ctx.go("notes");
                    },
                  );
              },
            );
          if (a === "options") blockMenu(s, idx);
          if (a === "new-block") blockMenu(s, n.blocks.length - 1, true);
          if (a === "toggle") {
            const blk = n.blocks[idx];
            blk.open = blk.open === false;
            changed(s);
            renderBlocks(s);
          }
          if (a === "row" || a === "col") {
            const blk = n.blocks[idx];
            if (!blk.cells?.length)
              blk.cells = [
                ["", ""],
                ["", ""],
              ];
            if (a === "row")
              blk.cells.push(new Array(blk.cells[0].length).fill(""));
            else blk.cells.forEach((r) => r.push(""));
            changed(s);
            renderBlocks(s);
          }
        });
      });
    },
  };
}
