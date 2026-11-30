"""Independent enumeration for the smallest acyclic alkanes."""

import re
import unicodedata

# The isomers are in descending boiling-point order when multiple isomers exist.
SKELETONS = {
    1: (("甲烷", "CH₄"),),
    2: (("乙烷", "CH₃–CH₃"),),
    3: (("丙烷", "CH₃–CH₂–CH₃"),),
    4: (("正丁烷", "CH₃–CH₂–CH₂–CH₃"), ("异丁烷（2-甲基丙烷）", "CH₃–CH(CH₃)–CH₃")),
    5: (
        ("正戊烷", "CH₃–CH₂–CH₂–CH₂–CH₃"),
        ("异戊烷（2-甲基丁烷）", "CH₃–CH(CH₃)–CH₂–CH₃"),
        ("新戊烷（2,2-二甲基丙烷）", "C(CH₃)₄"),
    ),
    6: (
        ("正己烷", "CH₃–CH₂–CH₂–CH₂–CH₂–CH₃"),
        ("3-甲基戊烷", "CH₃–CH₂–CH(CH₃)–CH₂–CH₃"),
        ("2-甲基戊烷", "CH₃–CH(CH₃)–CH₂–CH₂–CH₃"),
        ("2,3-二甲基丁烷", "CH₃–CH(CH₃)–CH(CH₃)–CH₃"),
        ("2,2-二甲基丁烷", "CH₃–C(CH₃)₂–CH₂–CH₃"),
    ),
}
TOKEN = re.compile(r"(?<![A-Za-z0-9])(?:C\d*H\d+)+(?![A-Za-z0-9])")


def example(question):
    normal = unicodedata.normalize("NFKC", question)
    if not re.search(r"异构(?:体)?|碳架|骨架", normal):
        return None
    # Standalone exercises about a single formula. Defer more involved subquestions to the tutor.
    if re.search(
        "反应|氯代|溴代|机理|产物|氢谱|磁共振|手性|构象|熔点|密度|实验|热量|燃烧",
        normal,
    ):
        return None
    formulas = TOKEN.findall(normal)
    if not formulas:
        return None
    unique = set()
    count = 0
    for token in formulas:
        terms = re.findall(r"C(\d*)H(\d+)", token)
        if not terms:
            return None
        for c, h in terms:
            if len(c) > 2 or len(h) > 3:
                return None
            n = int(c or "1")
            if n not in SKELETONS or int(h) != 2 * n + 2:
                return None
            unique.add(n)
            count += 1
    if len(unique) != 1:
        return None
    n = unique.pop()
    if n == 6 and "沸点" in normal:
        return None
    formula = "C" + (str(n) if n > 1 else "") + "H" + str(2 * n + 2)
    formula = formula.translate(str.maketrans("0123456789", "₀₁₂₃₄₅₆₇₈₉"))
    lines = []
    if count > 1:
        lines.append(f"题干里的 {formula} 重复出现，下面按 {formula} 作答。")
    skeleton = SKELETONS[n]
    lines.append(f"{formula} 的烷烃有 {len(skeleton)} 种碳骨架异构体。")
    lines.append(
        "\n".join(
            f"{idx}. {name}　{structure}"
            for idx, (name, structure) in enumerate(skeleton, 1)
        )
    )
    if n == 4:
        lines.append(
            "四个碳可以接成一条直链，也可以让一个碳连着另外三个碳。换个方向画，碳的连接关系仍相同，所以只有这两种。"
        )
    if n == 5:
        lines.append("最长碳链可以是 5 个碳、4 个碳或 3 个碳，分别对应上面三种结构。")
    if n == 6:
        lines.append(
            "按最长碳链数：6 碳链 1 种，5 碳链上的一个甲基放在 2 位或 3 位共 2 种，4 碳链上的两个甲基放在 2、2 位或 2、3 位共 2 种。若最长链只有 3 个碳，剩余的三个碳只能全挂在中间碳上，但中间碳只有两个空余的键，因此不可能。"
        )
    boiling = "沸点" in normal
    if boiling and n < 4:
        lines.append("只有一种碳骨架，没有同分异构体可比较沸点。")
    elif boiling:
        order = " > ".join(name.split("（")[0] for name, _ in skeleton)
        lines.append(
            f"沸点由高到低：{order}。这组异构体的分子式相同，直链分子较易与相邻分子接触，分子间的色散作用较强。"
        )
    return "\n\n".join(lines), boiling and n >= 4
