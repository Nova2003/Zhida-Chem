"""Exercise examples are teaching derivations and are displayed separately from quotes."""

import re

import equations
import structures as molecules
from rdkit import Chem
from rdkit.Chem import rdMolDescriptors

EXAMPLE_FORMAT = """example 是一个有助于独立解答的简短类比、具体分子或应用情境，格式
{"setup":"这次以什么为例","structures":[{"label":"物质名称或角色","formula":"书写完整的结构简式或分子式","smiles":"可选的准确 SMILES"}],"reason":"说明如何从例子推到答案"}。
例子可从材料给的规则推导。概念题用实例或反例把定义应用一次。应用题用一个具体例子演示判断；涉及反应、官能团、增碳、异构等结构变化时，要给一至两个明确的小分子结构简式。优先选择能用这样的例子讲清的出题角度。
式中可用括号、上下标和键线短横，避免 R、Ph 等占位符。位置异构、环、分支、多个官能团和立体异构需要看连接关系时，尽量提供准确 SMILES 让程序画图。简单类比可用 structures:[]。考查碳原子数时在 example 中加 count_carbons:true。
example 内可另提供 equation 字段，仅在可以确定反应物、产物并配平时填写单行方程式。对照两个分子的结构可以直接使用 structures。
例子用最简单且符合前提的具体分子，优先选单官能团。直接说分子和变化，省略“本例只考查某概念”等套话。每个结构和结论应可独立阅读，避免只写“见第一个结构”之类的指代。涉及旋光性时交代样品需富含一个对映体，区分“支持”与“单凭观察就证明”；只在给出的条件内推理。"""
EXAMPLE_SPEC = (
    EXAMPLE_FORMAT
    + """
steps 用一到三句日常中文讲清看哪里、变了什么、为什么；必要时说清哪根键或哪个原子。用 **关键概念** 标记少量判断依据。不要重复选项或让学生回到文字里找答案。具体化学式放在 example，不在 steps 重写。pitfall 写出可能混淆的具体概念。"""
)


def clean_text(value, limit):
    return (
        value.strip()
        if isinstance(value, str) and 0 < len(value.strip()) <= limit
        else ""
    )


def example_view(value, *, drawings=False):
    """Keep the explanation if an optional formula or full equation cannot be validated."""
    if not isinstance(value, dict):
        return None
    setup = clean_text(value.get("setup"), 300)
    reason = clean_text(value.get("reason"), 450)
    if not drawings and (not setup or not reason):
        return None
    original = value.get("structures")
    structures = []
    if isinstance(original, list) and 1 <= len(original) <= 3:
        for item in original:
            if not isinstance(item, dict):
                break
            label = clean_text(item.get("label"), 45)
            mol = molecules.molecule(item.get("smiles"))
            formula = clean_text(item.get("formula"), 100)
            mol_formula = (
                rdMolDescriptors.CalcMolFormula(mol) if mol is not None else ""
            )
            formula = formula or mol_formula
            if not label or not formula or "\n" in formula:
                break
            try:
                atoms = equations.formula_counts(
                    equations.normalize(formula).replace(" ", "")
                )
                matches_molecule = bool(
                    mol_formula
                ) and atoms == equations.formula_counts(mol_formula)
            except ValueError:
                break
            structure = {
                "label": label,
                "formula": formula,
                "carbons": atoms.get("C", 0),
            }
            if mol is not None and matches_molecule:
                positions, branch = molecules.pyridine_positions(mol)
                label_position = re.search(r"([2346])[−–‑-]甲基吡啶", label)
                if not label_position or (
                    positions
                    and positions.index(branch[0]) + 1
                    == (2 if label_position[1] == "6" else int(label_position[1]))
                ):
                    structure["smiles"] = Chem.MolToSmiles(mol)
            structures.append(structure)
        if len(structures) != len(original):
            structures = []
    equation, _ = equations.checked_equation(value.get("equation"))
    if drawings and not any(s.get("smiles") for s in structures):
        return None
    if (
        not structures
        and not equation
        and re.search(
            r"第[一二三123]个结构|结构[一二三123]|见下图|如图|图[一二三123]",
            setup + reason,
        )
    ):
        return None
    return {
        "setup": setup,
        "structures": structures,
        "reason": reason,
        "equation": equation,
        "count_carbons": value.get("count_carbons") is True,
        **({"answer_diagram": True} if drawings else {}),
    }


def answer_diagram(claim, example, count):
    data = example if isinstance(example, dict) else {}
    structures = claim.get("structures") or data.get("structures")
    if not structures:
        # A qualified SMILES in prose can be drawn when the model missed the JSON field.
        codes = re.findall(
            r"SMILES\s*[：:]\s*`?([A-Za-z0-9#%=+@/\\()\[\]-]+)",
            claim.get("claim", ""),
            re.I,
        )
        codes = list(
            dict.fromkeys(
                code.rstrip(")")
                if code.endswith(")") and code.count(")") > code.count("(")
                else code
                for code in codes
            )
        )
        structures = []
        for i, code in enumerate(codes[:3], 1):
            mol = molecules.molecule(code)
            if mol is None:
                continue
            stereo = {b.GetStereo() for b in mol.GetBonds()}
            label = (
                "Z 构型"
                if Chem.BondStereo.STEREOZ in stereo
                else "E 构型"
                if Chem.BondStereo.STEREOE in stereo
                else f"结构 {i}"
            )
            structures.append({"label": label, "smiles": code})
    diagram = example_view({**data, "structures": structures}, drawings=True)
    if not diagram:
        return None
    drawn = [s for s in diagram["structures"] if s.get("smiles")]
    if len(drawn) < count or (
        count == 2 and not molecules.stereo_pair([s["smiles"] for s in drawn])
    ):
        return None
    diagram["structures"] = drawn
    return diagram


def butene_stereo_solution(text, first, second):
    normal = re.sub(r"\s+", "", equations.normalize(text))
    formula = re.search(
        r"分子式(?:为|是)C(4H8(?![0-9])|[4a]H[。.](?=的))", normal, re.IGNORECASE
    )
    if not (
        formula
        and re.search(r"链状|开链", normal)
        and re.search(r"溴[^。！？]*?褪色", normal)
        and "顺反异构" in normal
        and molecules.drawings_requested(first) == 2
        and re.search(r"酸性\s*(?:高锰酸钾|KMnO₄|KMnO4)", second)
        and "产物" in second
    ):
        return ()
    prefix = (
        "附件转写的分子式未辨清，下面按 **C₄H₈** 作答。" if formula[1] != "4H8" else ""
    )
    return (
        {
            "claim": "**2‑丁烯（CH₃–CH=CH–CH₃）**\n"
            + prefix
            + "双键的每个碳都连着一个甲基和一个氢。**顺式**的两个甲基在双键同侧，**反式**的两个甲基在异侧。",
            "structures": [
                {
                    "label": "顺‑2‑丁烯（Z）· 两个甲基同侧",
                    "formula": "CH₃–CH=CH–CH₃",
                    "smiles": r"C/C=C\C",
                },
                {
                    "label": "反‑2‑丁烯（E）· 两个甲基异侧",
                    "formula": "CH₃–CH=CH–CH₃",
                    "smiles": "C/C=C/C",
                },
            ],
        },
        {
            "claim": "**现象**　酸性高锰酸钾溶液紫色褪去。\n**产物**　按双键氧化断裂判断，1 mol 2‑丁烯生成 **2 mol 乙酸（CH₃COOH）**。双键两端各有一个氢，断开后各形成一个羧基，顺式与反式的产物相同。",
        },
    )


def curated(item):
    """Use a checked structural comparison when a textbook rule directly supports it."""
    q = item["question"]
    if pyridine_topic(q) and any(
        e.get("available", True)
        and all(x in re.sub(r"\s+", "", e["quote"]) for x in ("C2", "C3", "C4", "缩合"))
        for e in item["evidence"]
    ):
        return {
            "steps": "先把环上的 N 编为 1。**C2、C6 与 N 相邻，C4 位于 N 对面**。这些位置的侧链失去 α‑H 后，负电荷可通过共振分散到环氮上，因此题设条件下更容易发生缩合。**C3 侧链缺少这项共振稳定**。",
            "pitfall": "α‑H 是侧链上紧挨吡啶环的碳所带的氢。比较的是**题设的相同反应条件**。",
            "example": pyridine_example(),
        }
    if not (
        re.search(r"arndt.{0,4}eistert", q, re.I)
        and re.search(r"增碳|碳原子数|几个碳|多少个碳|碳数", q)
    ):
        return {}
    if not any(
        e.get("available", True)
        and re.search(r"Arndt.{0,4}Eistert|Wolff", e["quote"], re.I)
        and re.search(r"(?:多|增加|增)一(?:个)?\s*碳", e["quote"])
        for e in item["evidence"]
    ):
        return {}
    return {
        "steps": "记住两个位置：原羧酸的羰基碳仍是产物的羧基碳。重氮甲烷提供的碳在 Wolff 重排并形成羧酸后，成为紧挨羧基的一个 –CH₂–。所以总碳数增加一。",
        "pitfall": "数碳时要把 –COOH 中的碳算进去。多出来的是羧基旁的 –CH₂–，而羧基仍只有一个。",
        "example": example_view(
            {
                "setup": "以丙酸变成丁酸为例，沿着碳链数一遍。",
                "count_carbons": True,
                "structures": [
                    {
                        "label": "原料 · 丙酸",
                        "formula": "CH₃–CH₂–C(=O)–OH",
                        "smiles": "CCC(=O)O",
                    },
                    {
                        "label": "产物 · 丁酸",
                        "formula": "CH₃–CH₂–CH₂–C(=O)–OH",
                        "smiles": "CCCC(=O)O",
                    },
                ],
                "reason": "丙酸有 3 个碳，丁酸有 4 个碳。对照两条链，羧基旁多出来的一个 –CH₂– 就是新增的碳。",
            }
        ),
    }


def pyridine_topic(question):
    return (
        "吡啶" in question
        and bool(re.search(r"C\s*[2346]|[2346][‑–−-]甲基", question, re.I))
        and bool(re.search(r"侧链|酸性|缩合|α", question))
    )


def pyridine_example():
    return example_view(
        {
            "setup": "从环上的 N（1 位）开始编号。图中着色的是连接甲基的环碳和侧链甲基。",
            "structures": [
                {"label": "2‑甲基吡啶 · 甲基连在 C2", "smiles": "Cc1ccccn1"},
                {"label": "3‑甲基吡啶 · 甲基连在 C3", "smiles": "Cc1cccnc1"},
            ],
            "reason": "**2‑甲基吡啶**的甲基连在与 N 相邻的 **C2**。失去一个 H 后，负电荷可沿共轭体系分散到 **N**。**3‑甲基吡啶**的甲基连在 **C3**，其侧链阴离子缺少这项稳定，题设条件下较难参与这类缩合。两个分子的 α‑H 都指 **CH₃ 上的氢**。",
        }
    )


def concept_lesson(question):
    if re.fullmatch(
        r"(?:请)?用乙烷(?:和|与|、)乙烯的(?:结构图|键线图|结构式)(?:说明|解释|对比)"
        r"(?:碳碳)?单键(?:和|与|、)(?:碳碳)?双键的区别(?:[，,]只讲这两个分子)?[。？！?!]*",
        question,
    ):
        return (
            "乙烷的 **C–C 单键**由一根 σ 键构成。乙烯的 **C=C 双键**由一根 σ 键和一根 π 键构成。转动乙烯的双键会破坏形成 π 键的侧向重叠，因此双键不能自由旋转。",
            example_view(
                {
                    "setup": "比较两张结构图中连接两个碳的线。",
                    "structures": [
                        {
                            "label": "乙烷 · 碳碳单键",
                            "formula": "CH₃–CH₃",
                            "smiles": "CC",
                        },
                        {
                            "label": "乙烯 · 碳碳双键",
                            "formula": "CH₂=CH₂",
                            "smiles": "C=C",
                        },
                    ],
                    "reason": "乙烷画**一条线**。每个碳还连着三个氢。乙烯画**两条线**。每个碳还连着两个氢。",
                }
            ),
        )
    if not re.fullmatch(
        r"(?:请)?(?:什么是|什么叫|解释|讲解|说明)(?:一下)?官能团异构(?:体)?[？?。！!]*"
        r"(?:[ \t]*(?:选两个简单分子|用简单分子)?(?:举个例子|举例)"
        r"(?:[，,、 ]*画(?:键线图|结构式|图)(?:帮助我理解)?)?[。！!]*)?",
        question,
    ):
        return None
    return (
        "**官能团异构体**具有相同的**分子式**，但官能团的种类不同。",
        example_view(
            {
                "setup": "数一数乙醇和二甲醚的原子，再找氧原子连接的对象。",
                "structures": [
                    {"label": "乙醇", "formula": "CH₃CH₂OH", "smiles": "CCO"},
                    {"label": "二甲醚", "formula": "CH₃OCH₃", "smiles": "COC"},
                ],
                "reason": "两者都是 **C₂H₆O**。乙醇的氧连着一个碳和一个氢，形成 **羟基 –OH**。二甲醚的氧连着两个碳，形成 **醚键 C–O–C**。分子式相同，官能团不同，所以它们互为官能团异构体。",
            }
        ),
    )


def example_text(example):
    if not example:
        return ""
    lines = [
        example["setup"],
        *(f"{s['label']} {s['formula']}" for s in example["structures"]),
    ]
    if example["equation"]:
        lines.append(example["equation"])
    return "\n".join([*lines, example["reason"]])


def judgement_statement(question):
    """A correct/incorrect question needs a proposition or an explicit yes/no phrasing."""
    shown = question.strip()
    reading_prompt = re.match(
        r"^(?:下面这段文字明确使用了|判断下面这段文字是否明确使用了)“[^”]+”一词。",
        shown,
    )
    stem = reading_prompt[0] if reading_prompt else " ".join(shown.split())
    if not stem or re.fullmatch(
        r"(?:(?:请)?判断(?:题|这句话|下列说法|以下说法)?|正确|错误|对|错)[：:。]?", stem
    ):
        return False
    open_prompt = r"是什么|有何|是何物|叫什么|为什么|为何|如何|怎么|哪(?:个|种|些|一项|一类)|多少|几(?:个|种|元)(?:碳|环|产物|化合物)|\b(?:what|which|why|how)\b"
    if (
        re.search(open_prompt, stem, re.I)
        or re.match(r"^(?:请)?(?:写出|给出|列举|说明|简述|计算|填空)", stem)
        or re.search(r"_{2,}|【\s*】", stem)
    ):
        return False
    alternatives = re.sub(r"对还是错|真还是假|正确还是错误", "", stem)
    if "还是" in alternatives:
        return False
    if "？" in stem or "?" in stem:
        return bool(
            re.search(
                r"(?:是否|能否|可否|对吗|正确吗|成立吗|有误吗|对还是错|真还是假|正确还是错误)",
                stem,
            )
        )
    return True


def judgement_usable(item):
    if item["type"] != "判断题":
        return True
    opts = item.get("options", [])
    return (
        judgement_statement(item["question"])
        and isinstance(opts, list)
        and all(isinstance(x, str) for x in opts)
        and len(opts) == 2
        and set(opts) == {"正确", "错误"}
        and item.get("answer") in opts
    )


def ring_expansion(item):
    q = item["question"]
    if not ("亚甲基卡宾" in q and "苯" in q and re.search(r"环扩大|扩环|环扩", q)):
        return {}
    if not any(
        e.get("available", True)
        and e["kind"] == "textbook"
        and re.search(
            r"环(?:扩大|扩张|扩环)得到环庚三烯", re.sub(r"\s+", "", e["quote"])
        )
        for e in item["evidence"]
    ):
        return {}
    return {
        "steps": "苯的环原本有六个碳。亚甲基卡宾带来一个碳，扩环时这个碳进入环内。得到七元环，产物叫环庚三烯。",
        "pitfall": "区分环庚三烯和环庚烷。两者都是七元环，环庚三烯还有三个双键。",
        "example": example_view(
            {
                "setup": "先把苯的六个环碳数出来，再把卡宾提供的一个碳计入七元环。",
                "structures": [
                    {"label": "苯 · 六元环", "formula": "C₆H₆", "smiles": "c1ccccc1"},
                    {
                        "label": "环庚三烯 · 七元环",
                        "formula": "C₇H₈",
                        "smiles": "C1=CC=CC=CC1",
                    },
                ],
                "count_carbons": True,
                "equation": "C₆H₆ + CH₂ → C₇H₈",
                "reason": "碳数是 6 + 1 = 7，氢数是 6 + 2 = 8。分子式能核对原子数，产物的环大小和双键数由扩环反应确定。",
            }
        ),
    }


def repair_judgement(item):
    if item["type"] != "判断题" or judgement_usable(item):
        return {}
    lesson = ring_expansion(item)
    if not lesson:
        return {}
    return {
        "question": "单线态亚甲基卡宾与苯发生加成并扩环，得到环庚三烯。",
        "options": ["正确", "错误"],
        "answer": "正确",
        **lesson,
    }
