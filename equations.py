"""Check elemental and charge balance for explicit, condensed classroom equations."""

from collections import Counter
import re
import unicodedata

ARROW = re.compile(r"(<=>|<->|--?>|⇌|⇄|⟷|↔|⟶|→|＝>|=>|(?<=\s)=(?=\s))")
SUPERSCRIPT_CHARGE = re.compile(r"([⁰¹²³⁴⁵⁶⁷⁸⁹]*)([⁺⁻])")
ELEMENTS = set(
    "H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co Ni Cu Zn Ga Ge As Se Br Kr "
    "Rb Sr Y Zr Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb Te I Xe Cs Ba La Ce Pr Nd Pm Sm Eu Gd Tb Dy Ho Er "
    "Tm Yb Lu Hf Ta W Re Os Ir Pt Au Hg Tl Pb Bi Po At Rn Fr Ra Ac Th Pa U Np Pu".split()
)
TOKEN = re.compile(r"[A-Z][a-z]?|[0-9]+|[()\[\]#≡=\-]")
COEFFICIENT = re.compile(r"([1-9][0-9]*)\s*(?=[A-Z(\[])")
CHARGE = re.compile(r"(?:\^([1-9][0-9]*)?)?([+-])$")


def requested(question):
    return bool(
        re.search(r"方程(?:式)?|(?:反应|化学)式|配平|(?<!\S)(?:->|→|⇌)(?!\S)", question)
    )


def verbatim(question):
    return bool(re.search(r"逐字|照抄|抄写|原样|原文的(?:方程式|反应式)", question))


def normalize(text):
    text = SUPERSCRIPT_CHARGE.sub(
        lambda m: "^" + unicodedata.normalize("NFKC", m[0]), text
    )
    return unicodedata.normalize("NFKC", text).translate(str.maketrans("−–—", "---"))


def amount(s):
    number = int(s)
    if not 1 <= number <= 1000:
        raise ValueError("系数超出支持范围")
    return number


def formula_counts(formula):
    tokens = TOKEN.findall(formula)
    if "".join(tokens) != formula:
        raise ValueError("分子式包含不可核验的写法")
    stack: list[tuple[str, Counter]] = [("", Counter())]
    can_bond = False
    i = 0
    while i < len(tokens):
        t = tokens[i]
        i += 1
        total = stack[-1][1]
        if t in ("(", "["):
            if len(stack) == 12:
                raise ValueError("公式嵌套过深")
            stack.append((t, Counter()))
            # A condensed branch can state its attachment bond, as in C(=O).
            if can_bond and i < len(tokens) and tokens[i] in ("-", "=", "#", "≡"):
                i += 1
            can_bond = False
            continue
        if t in ("-", "=", "#", "≡"):
            if not can_bond:
                raise ValueError("键的位置不明确")
            can_bond = False
            continue
        if t in (")", "]"):
            if (
                len(stack) == 1
                or stack[-1][0] != {")": "(", "]": "["}[t]
                or not can_bond
            ):
                raise ValueError("分组括号不匹配")
            _, group = stack.pop()
            total = stack[-1][1]
        elif t in ELEMENTS:
            group = Counter({t: 1})
        else:
            raise ValueError("分子式含未知元素或占位符")
        multiplier = 1
        if i < len(tokens) and tokens[i].isdigit():
            multiplier = amount(tokens[i])
            i += 1
        total.update({atom: n * multiplier for atom, n in group.items()})
        can_bond = True
    if len(stack) != 1 or not can_bond:
        raise ValueError("分子式不完整")
    return stack[0][1]


def side_counts(side):
    pieces = re.split(r"\s+\+\s+", side.strip())
    if not 1 <= len(pieces) <= 24:
        raise ValueError("物种过多")
    atoms: Counter = Counter()
    charge = 0
    for part in pieces:
        part = re.sub(r"\((aq|s|l|g)\)$", "", part.strip().rstrip("↑↓").strip()).strip()
        match = COEFFICIENT.match(part)
        n = amount(match[1]) if match else 1
        if match:
            part = part[match.end() :]
        ion = CHARGE.search(part)
        if ion:
            formula = part[: ion.start()]
            if "^" not in ion[0] and re.fullmatch(r"[A-Z][a-z]?[0-9]+", formula):
                raise ValueError("单原子离子电荷请用上标或 ^ 标记")
            charge += n * amount(ion[1] or "1") * (1 if ion[2] == "+" else -1)
            part = formula
        counts = formula_counts(part)
        atoms.update({atom: n * total for atom, total in counts.items()})
    return atoms, charge


def checked_equation(text):
    """Return a displayable equation and a failure category. Balance does not identify products."""
    if not isinstance(text, str) or not 3 <= len(text) <= 480 or "\n" in text:
        return "", "unsupported"
    parts = ARROW.split(normalize(text), maxsplit=1)
    if len(parts) != 3:
        return "", "unsupported"
    left, arrow, right = parts
    try:
        inputs = side_counts(left)
        outputs = side_counts(right)
    except ValueError:
        return "", "unsupported"
    if re.sub(r"\s+", "", left) == re.sub(r"\s+", "", right):
        return "", "unsupported"
    if inputs != outputs:
        return "", "unbalanced"
    original = ARROW.split(text, maxsplit=1)
    if len(original) == 3:
        left, _, right = original
    separator = "⇌" if arrow in {"<=>", "<->", "⇌", "⇄", "⟷", "↔"} else "→"
    return f"{left.strip()} {separator} {right.strip()}", ""


def inline_candidate(text):
    """Recover one equation from a Chinese explanation if the model omitted its JSON field."""
    for fragment in re.split(r"[\u3400-\u9fff，。；：！？、,;:!?`\n]", text):
        candidate = fragment.strip(" $*")
        if ARROW.search(candidate):
            equation, issue = checked_equation(candidate)
            if equation or issue == "unbalanced":
                return candidate
    return ""
