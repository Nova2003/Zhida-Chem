"""Original-page illustrations checked against a specific textbook edition."""

import re
from typing import NamedTuple

import pymupdf

from materials_layout import UPPER_SHA


class Figure(NamedTuple):
    number: str
    page: int
    box: tuple[float, float, float, float]


# Normalized crop coordinates exclude captions that can disclose the answer.
FIGURES = {
    (UPPER_SHA, 154, "5-19"): Figure("5-19", 154, (0.32, 0.405, 0.858, 0.632)),
    (UPPER_SHA, 87, "3-12"): Figure("3-12", 87, (0.44, 0.435, 0.77, 0.600)),
}
NUMBER = re.compile(
    r"(?:图|Fig(?:ure)?\.?)[ \t]*(\d+)(?:[ \t]*[-－—–−.][ \t]*(\d+))?", re.I
)
POINTER = re.compile(
    r"下图|上图|左图|右图|附图|如图|图中|图示|图所示|下列(?:谱图|结构图)|以下(?:谱图|结构图)"
)


def numbers(text):
    return {f"{a}-{b}" if b else a for a, b in NUMBER.findall(text)}


def needs_figure(text):
    return bool(NUMBER.search(text) or POINTER.search(text))


def lookup(text, document_sha, page, excerpt):
    refs = numbers(text)
    if len(refs) != 1 or not refs <= numbers(excerpt):
        return None
    return FIGURES.get((document_sha, page, next(iter(refs))))


def render(path, figure):
    with pymupdf.open(path) as pdf:
        page = pdf[figure.page - 1]
        width, height = page.rect.width, page.rect.height
        x0, y0, x1, y1 = figure.box
        clip = pymupdf.Rect(x0 * width, y0 * height, x1 * width, y1 * height)
        return page.get_pixmap(matrix=pymupdf.Matrix(3, 3), clip=clip).tobytes("png")
