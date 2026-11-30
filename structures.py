"""Validate small molecules and draw their bond connectivity locally."""

from functools import lru_cache
import re

from rdkit import Chem, Geometry, rdBase
from rdkit.Chem import rdDepictor, rdMolDescriptors
from rdkit.Chem.Draw import rdMolDraw2D

MAX_SMILES = 140


def drawings_requested(text):
    request = re.sub(
        r"(?:不用|无需|不需要|不要|不必)(?:画|绘制|绘出)[^，,。；;！？\n]*", "", text
    )
    if not re.search(
        r"(?:画|绘制|绘出)[^\n。！？]{0,48}(?:结构(?:简式|[式图])|碳骨架|键线|顺式|反式)",
        request,
    ):
        return 0
    request = re.sub(r"(?:不考虑|无需区分|不区分)顺反(?:异构)?", "", request)
    return (
        2 if re.search(r"顺反|顺[、/与和及]?反|顺式[^。！？]{0,34}反式", request) else 1
    )


def stereo_pair(smiles):
    if len(smiles) != 2:
        return False
    mols = [molecule(value) for value in smiles]
    if any(mol is None for mol in mols):
        return False
    geometry = [{bond.GetStereo() for bond in mol.GetBonds()} for mol in mols]
    ez = {Chem.BondStereo.STEREOE, Chem.BondStereo.STEREOZ}
    return Chem.MolToSmiles(mols[0], isomericSmiles=False) == Chem.MolToSmiles(
        mols[1], isomericSmiles=False
    ) and {frozenset(g & ez) for g in geometry} == {frozenset({value}) for value in ez}


def molecule(smiles):
    if (
        not isinstance(smiles, str)
        or len(smiles) > MAX_SMILES
        or not re.fullmatch(r"[A-Za-z0-9#%=+@/\\()\[\]-]+", smiles)
    ):
        return None
    params = Chem.SmilesParserParams()
    params.allowCXSMILES = False
    params.parseName = False
    with rdBase.BlockLogs():
        mol = Chem.MolFromSmiles(smiles, params)
    if mol is None or not 1 <= mol.GetNumAtoms() <= 40:
        return None
    if (
        any(atom.GetAtomicNum() == 0 for atom in mol.GetAtoms())
        or len(Chem.GetMolFrags(mol)) != 1
    ):
        return None
    return mol


def pyridine_positions(mol):
    """Map a single picoline ring, numbering from N towards the substituent."""
    if rdMolDescriptors.CalcMolFormula(mol) != "C6H7N":
        return (), ()
    for ring in mol.GetRingInfo().AtomRings():
        if len(ring) != 6:
            continue
        ringset = set(ring)
        atoms = [mol.GetAtomWithIdx(i) for i in ring]
        if not all(a.GetIsAromatic() and a.GetAtomicNum() in (6, 7) for a in atoms):
            continue
        nitrogens = [a.GetIdx() for a in atoms if a.GetAtomicNum() == 7]
        branches = [
            (a.GetIdx(), b.GetIdx())
            for a in atoms
            for b in a.GetNeighbors()
            if b.GetIdx() not in ringset
            and b.GetAtomicNum() == 6
            and b.GetTotalNumHs() == 3
        ]
        if len(nitrogens) == len(branches) == 1:
            start = ring.index(nitrogens[0])
            numbering = ring[start:] + ring[:start]
            if numbering.index(branches[0][0]) > 3:
                numbering = numbering[:1] + numbering[:0:-1]
            return numbering, branches[0]
    return (), ()


@lru_cache(maxsize=96)
def diagram(smiles):
    mol = molecule(smiles)
    if mol is None:
        return b""
    numbering, branch = pyridine_positions(mol)
    if numbering:
        ring = [
            (-0.75, -1.30),
            (0.75, -1.30),
            (1.50, 0),
            (0.75, 1.30),
            (-0.75, 1.30),
            (-1.50, 0),
        ]
        rdDepictor.Compute2DCoords(
            mol,
            canonOrient=False,
            coordMap={
                idx: Geometry.Point2D(x, y) for idx, (x, y) in zip(numbering, ring)
            },
        )
    for index, atom in enumerate(numbering, 1):
        mol.GetAtomWithIdx(atom).SetProp("atomNote", str(index))
    drawer = rdMolDraw2D.MolDraw2DCairo(380, 250)
    opts = drawer.drawOptions()
    opts.explicitMethyl = True
    opts.annotationFontScale = 0.75
    opts.setHighlightColour((0.72, 0.88, 0.80))
    drawer.DrawMolecule(mol, highlightAtoms=list(branch))
    drawer.FinishDrawing()
    return drawer.GetDrawingText()
