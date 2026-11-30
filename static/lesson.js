import { esc, icon } from "./ui.js";

export const emphasis = (text) => esc(text).replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>");

export function workedExample(example) {
  if (!example) return "";
  const structures = (example.structures || []).map(structure =>
    '<figure class="example-structure"><figcaption><strong>' + esc(structure.label) + '</strong></figcaption>' +
    (structure.smiles ? '<img alt="' + esc(structure.label) + '的键线图" src="/api/structure.png?smiles=' +
      encodeURIComponent(structure.smiles) + '" width="380" height="250" loading="lazy" decoding="async">' : '') +
    '<code aria-label="化学式">' + esc(structure.formula) + '</code>' +
    (example.count_carbons ? '<span>碳原子 ' + esc(structure.carbons) + ' 个</span>' : '') + '</figure>'
  ).join("");
  const title = example.answer_diagram ? "结构式" : "看一个具体例子";
  return '<section class="worked-example" tabindex="-1" aria-label="' +
    (example.answer_diagram ? "结构式" : "教学示例") + '">' +
    '<h4>' + title + '</h4>' + (example.setup ? '<p>' + emphasis(example.setup) + '</p>' : '') +
    (structures ? '<div class="example-structures">' + structures + '</div>' : '') +
    (example.equation ? '<code class="example-equation" aria-label="反应方程式">' + esc(example.equation) + '</code>' : '') +
    (example.reason ? '<p>' + emphasis(example.reason) + '</p>' : '') + '</section>';
}

export function optionLabel(item, value) {
  const index = item.options?.indexOf(value) ?? -1;
  const letter = item.type === "选择题" ? "ABCD"[index] : null;
  if (!letter) return value;
  const text = value.replace(/^\s*[A-Da-dＡ-Ｄａ-ｄ]\s*[.．、)）:：]\s*/u, "");
  return letter + ". " + text;
}

export function exerciseFeedback(item, evidence) {
  const grade = item.grade === "需复习" ? "错误" : item.grade;
  const style = grade === "正确" ? "correct" : grade === "错误" ? "incorrect" : "neutral";
  const symbol = style === "correct" ? "check" : style === "incorrect" ? "close" : "info";
  const answerLabel = item.type === "概念简答" ? "参考答案" : "答案";
  const steps = Array.isArray(item.steps) ? item.steps.join("\n") : item.steps;
  return '<div class="solution">' +
    (grade ? '<h4 class="attempt-result ' + style + '" tabindex="-1">' + icon(symbol, 21) +
      '<span>' + esc(grade) + '</span></h4>' : '') +
    '<p class="solution-answer"><strong>' + answerLabel + '：' + esc(optionLabel(item, item.answer)) + '</strong></p>' +
    (item.response ? '<p class="your-choice">你的作答　' + esc(optionLabel(item, item.response)) + '</p>' : '') +
    (steps ? '<p><strong>怎么判断</strong>　' + emphasis(steps) + '</p>' : '') +
    workedExample(item.example) +
    (item.pitfall ? '<p><strong>易错点</strong>　' + emphasis(item.pitfall) + '</p>' : '') +
    evidence(item.evidence) + '</div>';
}
