"""Course-scope matching and filtered hybrid retrieval."""

import collections
import math
import re
import unicodedata

import equations
import materials
import vectors

LEVELS = ("重点", "常规", "带过", "不涉及")
NOISE = set(
    "什么 如何 为什么 为什么是 有哪些 下列 资料 材料 教材 老师 课程 解释 根据 告诉 这里 我想 知道 问题 简述 区别 请问 有机化学 这个 之间 是否".split()
)


def chapters(conn, uid):
    saved = dict(
        conn.execute("SELECT chapter,level FROM scope WHERE uid=?", (uid,)).fetchall()
    )
    result = []
    source = materials.list_chapters(conn)
    parents = {str(item["id"]): str(item["parent_id"] or "") for item in source}
    for item in source:
        cid = str(item["id"])
        base = cid
        while base and base not in saved:
            base = parents.get(base, "")
        result.append({**item, "id": cid, "level": saved.get(base, "常规")})
    return result


def descendants(tree, chapter):
    ids = {str(chapter)}
    for _ in range(5):
        before = len(ids)
        ids.update(x["id"] for x in tree if str(x["parent_id"]) in ids)
        if before == len(ids):
            break
    return ids


def clean_title(name):
    return re.sub(
        r"^(?:第[一二三四五六七八九十百\d]+[章节]|[\d.．、\-]+)\s*", "", name
    ).strip()


def scope_set(tree, expand=False):
    return {x["id"] for x in tree if expand or x["level"] != "不涉及"}


def excluded_terms(tree):
    terms = {}
    generic = {
        "概念",
        "分类",
        "性质",
        "方法",
        "反应",
        "作用",
        "定义",
        "结构",
        "表示方式",
        "研究",
        "化合物",
        "有机化合物",
        "简介",
        "应用",
    }
    for c in tree:
        if c["level"] != "不涉及":
            continue
        title = clean_title(c["title"])
        parts = [title, *re.split(r"[、，：:（）()；与和及]|的", title)]
        for name in parts:
            name = unicodedata.normalize("NFKC", name).strip().lower()
            if len(name) >= 2 and name not in NOISE | generic:
                terms[name] = title
        terms["第" + str(c["id"]) + ("节" if c["parent_id"] else "章")] = title
    return terms


def excluded_topic(query, tree):
    text = unicodedata.normalize("NFKC", query).lower().replace(" ", "")
    return next(
        (title for term, title in excluded_terms(tree).items() if term in text), None
    )


def grams(text):
    text = unicodedata.normalize("NFKC", text).lower()
    tokens: list[str] = []
    for word in re.findall(r"[a-z0-9][a-z0-9+\-]*|[\u3400-\u9fff]+", text):
        if "\u3400" <= word[0] <= "\u9fff":
            tokens.extend(word[i : i + 2] for i in range(len(word) - 1))
            if len(word) == 1:
                tokens.append(word)
        else:
            tokens.append(word)
    return [t for t in tokens if t not in NOISE]


def safe_rows(conn, uid, tree, expand=False, chapter=None):
    allowed = scope_set(tree, expand)
    if chapter:
        allowed &= descendants(tree, chapter)
    # A private file attributed to a broad parent cannot introduce excluded child sections.
    broad = set()
    if not expand:
        by_id = {c["id"]: c for c in tree}
        for c in tree:
            if c["level"] == "不涉及":
                parent = c["parent_id"]
                while parent and str(parent) in by_id:
                    broad.add(str(parent))
                    parent = by_id[str(parent)]["parent_id"]
    terms = excluded_terms(tree) if not expand else {}
    named = re.compile("|".join(re.escape(x) for x in terms), re.I) if terms else None
    rows = []
    for r in materials.candidates(conn, uid, allowed):
        if broad.intersection(map(str, r["chapters"])):
            continue
        # Also withhold an otherwise eligible excerpt when it directly names excluded prerequisites.
        if named and named.search(
            unicodedata.normalize("NFKC", r["text"]).replace(" ", "")
        ):
            continue
        rows.append(r)
    return rows


def rank(conn, question, rows, tree, limit=8):
    course_source = re.search("大纲|教学安排|教师资料|老师的?课件|教师课件", question)
    both = re.search(
        "教材|课本|个人笔记|我的笔记|比较.{0,6}(来源|说法)|冲突|矛盾", question
    )
    if course_source and not both:
        rows = [r for r in rows if r["kind"] == "teacher"]
    if not rows:
        return []
    titles = {c["id"]: clean_title(c["title"]) for c in tree}
    equation_query = equations.requested(question)
    matching_reactions = (
        {
            cid
            for cid, title in titles.items()
            if "." in cid
            and title.endswith("反应")
            and len(title) >= 4
            and title[:-2] in question
        }
        if equation_query
        else set()
    )
    terms = set(
        grams(
            re.sub(r"写出|配平|反应方程式|化学方程式|方程式|反应式", " ", question)
            if equation_query
            else question
        )
    )
    corpus = [
        unicodedata.normalize(
            "NFKC",
            r["text"] + " " + " ".join(titles.get(str(k), "") for k in r["chapters"]),
        ).lower()
        for r in rows
    ]
    lexical = [0.0] * len(rows)
    for term in terms:
        hits = [(idx, t.count(term)) for idx, t in enumerate(corpus) if term in t]
        idf = math.log1p((len(rows) - len(hits) + 0.5) / (len(hits) + 0.5))
        for idx, tf in hits:
            lexical[idx] += idf * tf / (tf + 0.9 + 0.0015 * len(corpus[idx]))
    order = sorted(range(len(rows)), key=lexical.__getitem__, reverse=True)
    dense = vectors.scores(conn, question, rows, order)
    max_lex = max(lexical) or 1
    levels = {c["id"]: c["level"] for c in tree}
    # Introductory definitions often include an English gloss between the term and the predicate.
    topic = re.search(
        r"^(?:请问)?([\u3400-\u9fffA-Za-z]{2,14}?)(?:的定义|是指什么|是什么|研究哪|研究什么)",
        question.strip(),
    )
    if not topic:
        topic = re.search(
            r"(?:什么是|何谓)([\u3400-\u9fffA-Za-z]{2,14})(?:[？?。，,]|$)", question
        )
    definition = None
    if topic:
        definition = re.compile(
            re.escape(topic[1])
            + r"\s*(?:[（(][^）)]{1,55}[）)]\s*)?(?:是|指|是指|研究|称为)"
        )
    ranked = []
    for i, row in enumerate(rows):
        sim = dense.get(row["id"], 0)
        word = lexical[i] / max_lex
        if not lexical[i] and sim < 0.55:
            continue
        score = 0.50 * word + 0.50 * sim if dense else word
        if definition and definition.search(row["text"]):
            score += 0.32
        if equation_query:
            snippet = row["text"].lstrip()
            if re.match(r"(?:思考|问题|写出|分别写出|例题|练习|画出|对比)", snippet):
                score *= 0.70
            elif str(row["chapter_id"]) in matching_reactions:
                score += 0.12
                if re.search(
                    r"生成[^。]{1,35}(?:的反应|称为)|(?:在|经)[^。]{1,15}催化下[^。]{1,25}生成",
                    snippet,
                ):
                    score += 0.24
        level = levels.get(str(row["chapter_id"]), "常规")
        score *= {"重点": 1.09, "带过": 0.94}.get(level, 1)
        if row["kind"] == "teacher" and re.search(
            "老师|教师|大纲|学时|考试|教学", question
        ):
            score *= 1.35
        ranked.append((score, i))
    ranked.sort(reverse=True)
    if both and re.search("比较|差异|冲突|矛盾|一致", question):
        # Reserve a place for each relevant source type in a cross-source comparison.
        first: dict[str, tuple[float, int]] = {}
        for pair in ranked:
            row = rows[pair[1]]
            if pair[0] >= 0.28:
                first.setdefault(row["kind"], pair)
        selected_ids = {pair[1] for pair in first.values()}
        ranked = [
            *first.values(),
            *(pair for pair in ranked if pair[1] not in selected_ids),
        ]
    selected = []
    per_page: collections.Counter[tuple] = collections.Counter()
    seen = set()
    for score, i in ranked:
        r = rows[i]
        key = (r["doc_id"], r["page"] or r["parent_id"])
        if per_page[key] >= 2 or r["sha256"] in seen:
            continue
        per_page[key] += 1
        seen.add(r["sha256"])
        selected.append({**r, "score": round(score, 4)})
        if len(selected) == limit:
            break
    return selected
