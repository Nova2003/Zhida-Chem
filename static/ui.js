const paths = {
  clip: '<path d="m8 12 6-6a3 3 0 0 1 4 4l-8 8a5 5 0 0 1-7-7l8-8a7 7 0 0 1 10 10l-8 8"/>',
  molecule:
    '<path d="m12 2 8.7 5v10L12 22l-8.7-5V7z"/><circle cx="12" cy="12" r="4.8"/>',
  home: '<path d="m3 10 9-7 9 7v10a1 1 0 0 1-1 1h-5v-7H9v7H4a1 1 0 0 1-1-1z"/>',
  library: '<path d="M3 4h4v16H3zM10 4h4v16h-4zM16 5l3-1 4 15-3 1z"/>',
  scope:
    '<rect x="3" y="4" width="7" height="6" rx="1"/><path d="M6.5 10v8H13m-6.5-5H13"/><rect x="13" y="10" width="8" height="5" rx="1"/><rect x="13" y="17" width="8" height="5" rx="1"/>',
  chat: '<path d="M21 12a8 8 0 0 1-8 8H8l-5 2 1.5-5A8 8 0 0 1 3 12V9a6 6 0 0 1 6-6h6a6 6 0 0 1 6 6z"/><path d="M7 9h10M7 13h6"/>',
  practice: '<path d="M13 4H5v16h14v-7M11 14l1-4 7-7 3 3-7 7z"/>',
  notes: '<path d="M6 3h10l4 4v14H6zM15 3v5h5M9 12h8M9 16h6"/>',
  tasks:
    '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M8 3v4m8-4v4M7 14l3 3 7-7"/>',
  settings:
    '<path d="M4 7h5m4 0h7M4 17h9m4 0h3"/><circle cx="11" cy="7" r="2.2"/><circle cx="15" cy="17" r="2.2"/>',
  list: '<path d="M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01"/>',
  book: '<path d="M3 5c4-1.5 6-1.5 9 1 3-2.5 5-2.5 9-1v14c-4-1.5-6-1.5-9 1-3-2.5-5-2.5-9-1zM12 6v14"/>',
  stack: '<path d="m12 3 10 5-10 5L2 8zM3 12l9 5 9-5M3 16l9 5 9-5"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  close: '<path d="m5 5 14 14M19 5 5 19"/>',
  menu: '<path d="M3 6h18M3 12h18M3 18h18"/>',
  chevron: '<path d="m9 5 7 7-7 7"/>',
  down: '<path d="m5 9 7 7 7-7"/>',
  up: '<path d="m5 15 7-7 7 7"/>',
  upload: '<path d="M12 16V3m-5 5 5-5 5 5M4 15v5h16v-5"/>',
  send: '<path d="m3 3 19 9-19 9 4-9zM7 12h15"/>',
  bookmark: '<path d="M6 3h12v18l-6-4-6 4z"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 6v6l4 2"/>',
  file: '<path d="M5 3h9l5 5v13H5zM14 3v6h5"/>',
  more: '<circle cx="5" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/>',
  logout: '<path d="M11 4H4v16h7m4-13 5 5-5 5m-7-5h12"/>',
  check: '<path d="m4 12 5 5 11-11"/>',
  search: '<circle cx="10" cy="10" r="6"/><path d="m15 15 6 6"/>',
  leaf: '<path d="M4 20C2 5 12 4 21 3c0 11-4 19-16 16M5 19 16 8"/>',
  flask:
    '<path d="M9 3h6m-5 0v6L4 19c-.5 1 .15 2 1.4 2h13.2c1.2 0 1.9-1 1.4-2L14 9V3M7 15h10"/>',
  info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v6m0-10h.01"/>',
  trash: '<path d="M3 6h18M9 6V3h6v3m-10 0 1.5 15h11L19 6M10 10v7m4-7v7"/>',
  quote: '<path d="M4 14h4v5H3v-7c0-3 2-5 5-6m5 8h4v5h-5v-7c0-3 2-5 5-6"/>',
  layers: '<path d="m3 7 9-5 9 5-9 5zM3 12l9 5 9-5M3 17l9 5 9-5"/>',
  edit: '<path d="m4 16-1 5 5-1L21 7l-4-4zM14 6l4 4"/>',
  history: '<path d="M3 10a9 9 0 1 1 1.5 8M3 4v6h6m3-3v6l4 2"/>',
  light: '<path d="M7 12a6 6 0 1 1 10 0l-2 4H9zM9 19h6m-5 3h4"/>',
  folder: '<path d="M3 6h6l2 2h10v12H3z"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21v-2a8 8 0 0 1 16 0v2"/>',
  calendar:
    '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M7 3v4m10-4v4M3 10h18"/>',
};
export const icon = (name, size = 20) =>
  '<svg width="' +
  size +
  '" height="' +
  size +
  '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
  (paths[name] || "") +
  "</svg>";
export const esc = (v) =>
  String(v ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
export const idEq = (a, b) => String(a) === String(b);
export const $ = (q, el = document) => el.querySelector(q);
export const $$ = (q, el = document) => Array.from(el.querySelectorAll(q));
export function notify(message) {
  const el = $("#notice");
  el.textContent = message;
  el.classList.add("visible");
  clearTimeout(notify.timer);
  notify.timer = setTimeout(() => el.classList.remove("visible"), 4000);
}
export class HttpError extends Error {
  constructor(status, message, data) {
    super(message);
    this.status = status;
    this.data = data;
  }
}
export async function api(path, method = "GET", body) {
  const opts = {
    method,
    credentials: "same-origin",
    headers: { Accept: "application/json" },
  };
  if (body instanceof FormData) opts.body = body;
  else if (body !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const res = await fetch("/api" + path, opts);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const err = data.error ?? data.detail ?? data.message;
    throw new HttpError(
      res.status,
      typeof err === "string" ? err : "请求失败（" + res.status + "）",
      data,
    );
  }
  return data;
}
export function upload(path, body, onProgress) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api" + path);
    xhr.responseType = "json";
    xhr.setRequestHeader("Accept", "application/json");
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable)
        onProgress(Math.round((100 * e.loaded) / e.total));
    };
    xhr.onload = () => {
      const data = xhr.response || {};
      if (xhr.status >= 200 && xhr.status < 300) resolve(data);
      else
        reject(
          new HttpError(xhr.status, data.detail || "上传失败，请重试", data),
        );
    };
    xhr.onerror = () =>
      reject(new Error("上传连接中断，请检查本机服务后重试。"));
    xhr.onabort = () => reject(new Error("上传已取消。"));
    xhr.send(body);
  });
}
export const busy = async (btn, fn) => {
  if (btn?.disabled) return;
  if (btn) {
    btn.disabled = true;
    btn.setAttribute("aria-busy", "true");
  }
  try {
    await fn();
  } catch (e) {
    notify(e.message || "操作失败，请重试");
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.removeAttribute("aria-busy");
    }
  }
};
export const logo = () =>
  '<span class="logo">' + icon("molecule", 27) + "</span>";
export const empty = (symbol, title, details = "") =>
  '<div class="empty">' +
  icon(symbol, 28) +
  "<strong>" +
  esc(title) +
  "</strong>" +
  (details ? "<p>" + esc(details) + "</p>" : "") +
  "</div>";
export const btn = (title, action, symbol = "", klass = "btn", attrs = "") =>
  '<button type="button" class="' +
  klass +
  '" data-action="' +
  action +
  '" ' +
  attrs +
  ">" +
  (symbol ? icon(symbol, 17) : "") +
  esc(title) +
  "</button>";
export const glyph = (title, action, symbol, attrs = "") =>
  '<button type="button" class="iconbtn" title="' +
  esc(title) +
  '" aria-label="' +
  esc(title) +
  '" data-action="' +
  action +
  '" ' +
  attrs +
  ">" +
  icon(symbol, 17) +
  "</button>";
export const link = (title, route, symbol = "", klass = "btn") =>
  '<a class="' +
  klass +
  '" href="#' +
  esc(route) +
  '">' +
  (symbol ? icon(symbol, 17) : "") +
  esc(title) +
  "</a>";
export const pageHead = (title, desc = "", action = "") =>
  '<div class="page-head"><div><h1>' +
  esc(title) +
  "</h1>" +
  (desc ? "<p>" + esc(desc) + "</p>" : "") +
  "</div>" +
  action +
  "</div>";
export function modal(title, html, onOpen) {
  const d = $("#dialog");
  if (d.open) d.close();
  d.innerHTML =
    "<header><h2>" +
    esc(title) +
    "</h2>" +
    glyph("关闭", "close", "close") +
    "</header>" +
    html;
  d.querySelector("[data-action=close]").onclick = () => d.close();
  d.showModal();
  onOpen?.(d);
  return d;
}
export function confirmation(title, details, action, fn) {
  modal(
    title,
    "<p>" +
      esc(details) +
      "</p><footer>" +
      btn("取消", "cancel") +
      btn(action, "confirm", "", "btn risk") +
      "</footer>",
    (d) => {
      d.querySelector("[data-action=cancel]").onclick = () => d.close();
      d.querySelector("[data-action=confirm]").onclick = (e) =>
        busy(e.currentTarget, async () => {
          await fn();
          d.close();
        });
    },
  );
}
export function art() {
  return '<div class="art" aria-hidden="true"><span class="orb orb-a"></span><span class="orb orb-b"></span><div class="paper back"></div><div class="paper front"><div class="paper-head"><span>有机化学</span><span>结构手记</span></div><canvas class="benzene" width="300" height="130"></canvas><div class="paper-footer"><span>苯</span><span>C₆H₆</span></div></div></div>';
}
export function drawArt() {
  $$(".benzene").forEach((c) => {
    const g = c.getContext("2d");
    if (!g) return;
    g.clearRect(0, 0, c.width, c.height);
    g.strokeStyle = "#285840";
    g.lineWidth = 3.2;
    g.lineCap = "round";
    const pts = Array.from({ length: 6 }, (_, i) => {
      let a = (Math.PI / 3) * i - Math.PI / 2;
      return [150 + Math.cos(a) * 51, 65 + Math.sin(a) * 51];
    });
    g.beginPath();
    pts.forEach(([x, y], i) => (i ? g.lineTo(x, y) : g.moveTo(x, y)));
    g.closePath();
    g.stroke();
    for (const i of [0, 2, 4]) {
      const a = pts[i],
        b = pts[(i + 1) % 6];
      g.beginPath();
      g.moveTo(150 + (a[0] - 150) * 0.78, 65 + (a[1] - 65) * 0.78);
      g.lineTo(150 + (b[0] - 150) * 0.78, 65 + (b[1] - 65) * 0.78);
      g.stroke();
    }
  });
}
