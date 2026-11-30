import { esc } from "./ui.js";
import { emphasis, workedExample } from "./lesson.js";

const unwrap = (line) => line.replace(/^\*\*([^*]+)\*\*/, "$1");
const heading = /^(题目[ \t]*[0-9]{1,2}(?![0-9])(?:[ \t]*（[0-9]{1,2}）)?|（[0-9]{1,2}）)[ \t]*[：:]?[ \t]*(.*)$/;
const provenance = /^(?:题干推导|通用有机化学|根据(?:题干与)?资料推导|资料明确记载)\s*[｜|]\s*/;
const choice = /^(?:正确)?答案(?:是|[：:])\s*[A-H](?![a-zA-Z0-9])/i;
const option = /^([A-H](?:\s*[.．、]\s*|\s*)(?:正确|错误))\s*[：:][ \t]*(.*)$/;
const inlineOption = /([。！？；;])[ \t]*(?=(?:\*\*)?[A-H][ \t]*[.．、]?[ \t]*(?:正确|错误)(?:\*\*)?[ \t]*[：:])/g;
const reaction = /^(?:(?:答案|反应类型)\s*[：:]\s*)?((?:自由基取代|亲核取代|亲电取代|亲核加成|亲电加成|取代|加成|消去|氧化|还原|酯化)(?:反应)?(?:\s*[（(][^()（）\n]{1,24}[）)])?)(?:\s*([：:。])\s*(.*)|$)/u;
const concept = /分子式相同[，、且而及与\s]*结构不同|分子式相同|结构不同|结构相似|官能团(?:的)?(?:种类和数目)相同|同素异形体|同分异构体|同系物|自由基取代|取代反应|加成反应|消去反应|氧化反应|酯化反应|皂化反应|分子内脱水|催化加氢|不饱和碳原子|共振稳定|共轭体系|氢键|羧基|羟基/gu;

function emphasizeConcepts(text) {
  if (/\*\*[^*\n]+\*\*/.test(text)) return emphasis(text);
  const highlighted = new Set();
  return esc(text).replace(concept, (term) => {
    if (highlighted.size >= 3 || highlighted.has(term)) return term;
    highlighted.add(term);
    return "<strong>" + term + "</strong>";
  });
}

function answerParagraphs(lines) {
  const blocks = [];
  let prose = [];
  let options = [];
  const flushProse = () => {
    if (prose.length) blocks.push("<p>" + emphasizeConcepts(prose.join("\n")) + "</p>");
    prose = [];
  };
  const flushOptions = () => {
    if (options.length) blocks.push('<ul class="answer-options">' + options.join("") + "</ul>");
    options = [];
  };
  const rows = lines.flatMap(line => line.trim().replace(provenance, "").replace(inlineOption, "$1\n").split("\n"));
  for (const plain of rows) {
    if (!plain) {
      flushProse();
      continue;
    }
    const content = unwrap(plain.replace(/^[-•]\s+/, ""));
    const item = option.exec(content);
    if (item) {
      flushProse();
      options.push("<li><strong>" + esc(item[1]) + "：</strong>" + emphasizeConcepts(item[2]) + "</li>");
      continue;
    }
    flushOptions();
    const answer = content.replace(/\*\*([^*]+)\*\*/g, "$1");
    const typed = reaction.exec(content.replace(/^((?:答案|反应类型)\s*[：:]\s*)\*\*([^*]+)\*\*/, "$1$2"));
    if (choice.test(answer)) {
      flushProse();
      blocks.push('<p class="answer-choice"><strong>' + esc(answer) + "</strong></p>");
    } else if (typed) {
      flushProse();
      blocks.push("<p><strong>" + esc(typed[1] + (typed[2] || "")) + "</strong>" +
        (typed[3] ? " " + emphasizeConcepts(typed[3]) : "") + "</p>");
    } else {
      prose.push(plain);
    }
  }
  flushOptions();
  flushProse();
  return blocks.join("");
}

export function answerContent(text, examples = []) {
  const blocks = [];
  const byPart = new Map(examples.map(item => [item.part, item.example]));
  let title = "";
  let lines = [];
  const flush = () => {
    const content = answerParagraphs(lines);
    if (title) {
      const numbers = title.match(/\d+/g);
      const number = numbers.length === 2 ? numbers.join(".") : Number(numbers[0]);
      blocks.push('<section class="answer-part"><h3>' + esc(title) + "</h3>" +
        content + workedExample(byPart.get(number)) + "</section>");
    } else if (content) {
      blocks.push(content);
    }
    lines = [];
  };
  for (const line of String(text ?? "").split(/\r?\n/)) {
    const part = heading.exec(unwrap(line.trim()));
    if (part) {
      flush();
      title = part[1];
      if (part[2]) lines.push(part[2]);
    } else {
      lines.push(line);
    }
  }
  flush();
  return blocks.join("") + workedExample(byPart.get(null));
}
