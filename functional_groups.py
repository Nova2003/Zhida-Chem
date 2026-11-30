"""Recognize a small grammar of explicit, linear condensed structures for introductory questions."""

from dataclasses import dataclass
import re
import unicodedata


# Left and right alkyl chains are written in opposite directions around the group.
LEFT = r"CH3(?:CH2){0,24}"
RIGHT = r"(?:CH2){0,24}CH3"
FORMULA = re.compile(r"(?<![A-Za-z0-9(])[A-Z][A-Za-z0-9()+=#\-]{2,}(?![A-Za-z0-9)])")
DASHES = str.maketrans("‐‑–—−", "-----")


@dataclass(frozen=True)
class Group:
    structure: re.Pattern
    label: str
    fragment: str
    definition: re.Pattern


GROUPS = tuple(
    Group(re.compile(structure), label, fragment, re.compile(definition))
    for structure, label, fragment, definition in (
        (
            rf"{LEFT}COOH",
            "羧基",
            "–C(=O)–OH",
            r"(?:分子中具有羧基[^。]{0,110}称为羧酸[^。]{0,70}。)?羧基是羧酸的官能团[。；]?",
        ),
        (
            rf"{LEFT}COO{RIGHT}",
            "酯基",
            "–C(=O)–O–",
            r"酰基[^。]{0,45}与烃氧基相连称为羧酸\s*酯",
        ),
        (rf"{LEFT}OH", "羟基", "–OH", r"羟基是醇的官能团[。；]?"),
        (
            rf"{LEFT}O{RIGHT}",
            "醚键",
            "–O–",
            r"醚基是醚的官能团|醚键[（(]醚的官能团[）)]",
        ),
        (
            rf"{LEFT}CHO",
            "醛基",
            "–C(=O)H",
            r"羰基是醛[、，和及]酮的官能团|醛类[^。]{0,36}醛基|含有醛基[^。]{0,30}称为醛",
        ),
        (rf"{LEFT}CO{RIGHT}", "酮羰基", "–C(=O)–", r"羰基是醛[、，和及]酮的官能团"),
    )
)


def structures(text):
    text = unicodedata.normalize("NFKC", text).translate(DASHES)
    return list(dict.fromkeys(FORMULA.findall(text)))


def identify(question):
    """Return all recognized examples only for a direct identify-the-group question."""
    if "官能团" not in question or not re.search(
        r"指出|标出|识别|判断|找出|含有|有什么|是什么|哪些|哪种|分别|写出", question
    ):
        return []
    if re.search(
        r"机理|反应|合成|命名|产物|制备|步骤|排序|鉴别|是否相同|关系|性质|多少|并|同时|此外|[＋+]",
        question,
    ):
        return []
    compounds = structures(question)
    if not 1 <= len(compounds) <= 12:
        return []
    matches = []
    for formula in compounds:
        # A complete match avoids treating ambiguous molecular formulae and mixtures as structures.
        compact = re.sub(r"(?<=[0-9HO])-(?=[CHO])", "", formula)
        group = next((g for g in GROUPS if g.structure.fullmatch(compact)), None)
        if group is None or formula.endswith("-"):
            return []
        matches.append((formula, group))
    return matches


def supporting_excerpt(group, rows):
    for row in rows:
        match = group.definition.search(row["text"][:1300])
        if match:
            return row, match.group()
    return None
