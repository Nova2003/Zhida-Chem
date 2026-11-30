"""Recognize numbered prompts and keep the model's conclusions tied to their original numbers."""

import re
import unicodedata

CHINESE = dict(zip("一二三四五六七八九十", range(1, 11)))
CIRCLED = dict(zip("①②③④⑤⑥⑦⑧⑨⑩⑪⑫", range(1, 13)))
MARKER = re.compile(
    r"^[ \t]*(?:题目|題目)[ \t]*(?P<title>[0-9０-９]{1,2})(?![0-9０-９])"
    r"|^[ \t]*第[ \t]*(?P<chapter>[0-9０-９]{1,2})[ \t]*[题題]"
    r"|[（(][ \t]*(?P<paren>[0-9０-９]{1,2}|[一二三四五六七八九十])[ \t]*[）)]"
    r"|(?P<circled>[①②③④⑤⑥⑦⑧⑨⑩⑪⑫])"
    r"|^[ \t]*(?P<ordinal>[0-9０-９]{1,2})[.．、](?![0-9０-９])",
    re.MULTILINE,
)


def number(value):
    if type(value) is int:
        return value if 1 <= value <= 99 else None
    if not isinstance(value, str):
        return None
    value = value.strip()
    if match := MARKER.fullmatch(value):
        value = next(v for v in match.groups() if v is not None)
    if value in CHINESE:
        return CHINESE[value]
    if value in CIRCLED:
        return CIRCLED[value]
    value = unicodedata.normalize("NFKC", value)
    return int(value) if re.fullmatch("[1-9][0-9]?", value) else None


def part_key(value):
    if isinstance(value, str):
        value = unicodedata.normalize("NFKC", value).strip()
        if re.fullmatch(r"[1-9][0-9]?\.[1-9][0-9]?", value):
            return value
    return number(value)


def top_questions(question):
    titles = {}
    for mark in MARKER.finditer(question):
        if (mark["title"] or mark["chapter"]) and (n := number(mark[0])) is not None:
            titles.setdefault(n, mark)
    return _blocks(question, list(titles.items()))


def _blocks(text, marks):
    parts = {}
    for i, (n, match) in enumerate(marks):
        end = marks[i + 1][1].start() if i + 1 < len(marks) else len(text)
        if body := text[match.end() : end].strip():
            parts[n] = body
    return parts


def _small_questions(question):
    marks: list[tuple[int, re.Match[str]]] = []
    for match in MARKER.finditer(question):
        if match["title"] or match["chapter"]:
            continue
        n = number(match[0])
        if n is not None and (not marks or n == marks[-1][0] + 1):
            marks.append((n, match))
    parts = _blocks(question, marks)
    return parts if len(parts) >= 2 else {}


def partition(question):
    # Explicitly selecting one question takes precedence over a copied full exercise.
    if re.search(
        r"(?:只|仅)(?:做|回答|解答|写出|求解)[ \t]*(?:第|题目|[（(])", question
    ):
        return {}, False
    titles = top_questions(question)
    if len(titles) < 2:
        return _small_questions(question), False
    parts = {}
    for n, text in sorted(titles.items()):
        small = _small_questions(text)
        if small:
            parts.update({f"{n}.{s}": body for s, body in small.items()})
        else:
            parts[n] = text
    return parts, True


def split(question):
    return partition(question)[0]


def heading(part, titled):
    if isinstance(part, str):
        parent, child = part.split(".")
        return f"题目 {parent}（{child}）"
    return f"题目 {part}" if titled else f"（{part}）"


def prompt_text(question, attachments=()):
    if (
        attachments
        and not split(question)
        and not re.search(
            r"第\s*[0-9一二两三四五六七八九十]+\s*[问题]|(?:只|仅)(?:做|回答|解答|写出|求解)",
            question,
        )
    ):
        return "\n\n".join(attachments)
    return question


def align(claim, parts):
    """Use a part number from JSON or an explicit label at the start of the answer."""
    if not isinstance(claim, dict) or not parts:
        return None, claim
    item = claim
    tagged = part_key(item.get("part"))
    text = item.get("claim")
    plain = text.lstrip() if isinstance(text, str) else ""
    match = MARKER.match(plain)
    if match:
        prefix = number(match[0])
        rest = plain[match.end() :].lstrip(" \t")
        if match["title"] or match["chapter"]:
            child = MARKER.match(rest)
            if child and (child["paren"] or child["circled"]):
                prefix = f"{prefix}.{number(child[0])}"
                rest = rest[child.end() :]
            elif isinstance(tagged, str) and tagged.startswith(f"{prefix}."):
                prefix = tagged
        else:
            candidate = f"{tagged}.{prefix}"
            if candidate in parts:
                prefix = candidate
            elif isinstance(tagged, str) and tagged.endswith(f".{prefix}"):
                prefix = tagged
        compatible = (
            tagged is None
            or tagged == prefix
            or (isinstance(prefix, str) and prefix.startswith(f"{tagged}."))
        )
        tagged = prefix if compatible else None
        if tagged in parts:
            item = {**claim, "claim": rest.lstrip(" \t：:、")}
    return tagged if tagged in parts else None, item


def restore_supplemented_parts(question, answer):
    """Restore explicitly numbered claims misplaced by the old title parser."""
    main, marker, supplement = answer.partition("\n\n补充说明\n")
    if not marker:
        return answer
    parts, titled = partition(question)
    if not parts or titled:
        return answer
    headings = list(re.finditer(r"(?m)^（([1-9][0-9]?)）(?=\n|这一问)", main))
    if not headings or headings[0].start() != 0:
        return answer
    groups = {}
    for i, heading in enumerate(headings):
        n = int(heading[1])
        if n not in parts or n in groups:
            return answer
        end = headings[i + 1].start() if i + 1 < len(headings) else len(main)
        groups[n] = main[heading.start() : end].strip()
    remaining = []
    moved = False
    for paragraph in supplement.split("\n\n"):
        provenance, pipe, text = paragraph.partition("｜")
        plain = text.lstrip()
        match = (
            MARKER.match(plain)
            if pipe
            and provenance
            in {
                "题干推导",
                "通用有机化学",
                "根据资料推导",
                "资料明确记载",
                "需要进一步核对",
            }
            else None
        )
        if match and (n := number(match[0])) in parts and n not in groups:
            content = plain[match.end() :].lstrip(" \t：:、")
            if content:
                groups[n] = f"（{n}）\n{provenance}｜{content}"
                moved = True
                continue
        remaining.append(paragraph)
    if not moved:
        return answer
    ordered = "\n\n".join(groups[n] for n in parts if n in groups)
    return ordered + (marker + "\n\n".join(remaining) if remaining else "")


def omitted(question, answer):
    parts, titled = partition(question)
    seen = set()
    for line in answer.splitlines():
        if match := re.match(r"^题目 (\d+)（(\d+)）", line):
            seen.add(f"{match[1]}.{match[2]}")
        elif match := MARKER.match(line):
            if titled == bool(match["title"] or match["chapter"]):
                seen.add(number(match[0]))
        elif not titled and (match := re.match(r"^[^｜\n]+｜[ \t]*", line)):
            if mark := MARKER.match(line[match.end() :]):
                seen.add(number(mark[0]))
    return [n for n in parts if n not in seen]
