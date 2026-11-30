const imageExtensions = new Map([
  ["image/png", ".png"],
  ["image/jpeg", ".jpg"],
  ["image/webp", ".webp"],
  ["image/tiff", ".tiff"],
  ["image/x-png", ".png"],
  ["image/jpg", ".jpg"],
  ["image/pjpeg", ".jpg"],
  ["image/x-tiff", ".tiff"],
]);

const documentExtensions = new Map([
  ["application/pdf", ".pdf"],
  ["application/x-pdf", ".pdf"],
  ["application/vnd.openxmlformats-officedocument.wordprocessingml.document", ".docx"],
  ["application/vnd.openxmlformats-officedocument.presentationml.presentation", ".pptx"],
  ["text/plain", ".txt"],
  ["text/markdown", ".md"],
]);

export const questionFileTypes = ".pdf,.docx,.pptx,.txt,.md,.png,.jpg,.jpeg,.webp,.tif,.tiff";
const allowedExtensions = new Set(questionFileTypes.split(","));
const maxClipboardBytes = 10 * 1024 * 1024;

const suffix = name => name?.match(/\.[^.]+$/)?.[0].toLowerCase();
export const isQuestionAttachment = file => allowedExtensions.has(suffix(file.name));

function attachmentFile(blob) {
  if (isQuestionAttachment(blob)) return blob;
  if (suffix(blob.name)) return null;
  const type = blob.type.toLowerCase();
  const image = imageExtensions.get(type);
  const ext = image || documentExtensions.get(type);
  return ext ? new File([blob], (image ? "粘贴图片" : "粘贴附件") + ext, { type }) : null;
}

export function pastedAttachments(transfer) {
  const supplied = Array.from(transfer.files || []);
  const files = supplied.length ? supplied : Array.from(transfer.items || [])
    .filter(item => item.kind === "file")
    .map(item => item.getAsFile())
    .filter(Boolean);
  if (files.length) {
    const attachments = files.map(attachmentFile);
    if (attachments.some(file => !file))
      throw new Error("请粘贴支持的文件格式。旧版 Word（.doc）可先另存为 .docx。");
    return attachments;
  }

  const html = transfer.getData?.("text/html");
  if (!html || !html.includes("data:image/")) return [];
  // Parse inline clipboard images without loading third-party URLs or file paths.
  const fragment = document.createElement("template");
  fragment.innerHTML = html;
  if (fragment.content.textContent.trim()) return [];
  return Array.from(fragment.content.querySelectorAll("img[src]")).flatMap(img => {
    const local = /^data:(image\/[a-z-]+);base64,([A-Za-z0-9+/=\s]+)$/i.exec(img.getAttribute("src"));
    if (!local || !imageExtensions.has(local[1].toLowerCase())) return [];
    if (local[2].length > Math.ceil(maxClipboardBytes / 3) * 4)
      throw new Error("粘贴的图片最多 10 MiB。");
    const bytes = Uint8Array.from(atob(local[2]), char => char.charCodeAt(0));
    return [attachmentFile(new Blob([bytes], { type: local[1] }))];
  });
}
