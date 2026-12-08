"""Builds small invented Excel workbooks in the three layouts the importer understands.

Nothing here comes from any real file. File and sheet names carry only the division keyword.
"""

from __future__ import annotations

from pathlib import Path

import openpyxl

VENDORS = ["Alder Polymers", "Brightline Components", "Cobalt Precision", "In-House"]

# Parts used by the matrix workbooks: (code, description, vendor)
AF9_PARTS = [
    ("P-100", "Contact spring", "Alder Polymers"),
    ("P-101", "Fixed contact", "Brightline Components"),
    ("P-102", "Cover clip", "In-House"),
    ("P-103", "Instruction sheet", "Cobalt Precision"),
    ("P-104", "Terminal screw", "ALDER POLYMERS"),
]
KIT_PARTS = [
    ("P-100", "Contact spring", "Alder Polymers"),
    ("P-200", "Plastic bag", "Brightline Components"),
    ("P-201", "Moving lever", "In-House"),
    ("P-202", "Washer", "Cobalt Precision"),
    ("P-203", "Grease tube", "Alder Polymers"),
]
RHD_PARTS = [
    ("P-100", "Contact spring", "LOCAL", "Alder Polymers"),
    ("P-300", "Self tapping screw", "IMPORT", "Brightline Components"),
    ("P-301", "Rod stopper", "LOCAL", "Cobalt Precision"),
    ("P-302", "Label weight print", "LOCAL", "In-House"),
]
PLASTIC_ROWS = [
    # customer, part no, description, raw material, rm supplier,
    # cavity, cycle, machine, shot weight, runner weight
    ("Northfield Controls", "PL-1", "Clear shield", "Clear granules", "Alder Polymers",
     2, 32, 100, 4.4, 2.2),
    ("Bluewater Panels", "PL-2", "Hood panel", "Grey granules", "Brightline Components",
     4, 28.5, 60, 3.25, 5),
    ("Northfield Controls", "P-201", "Moving lever", "Grey granules", "Alder Polymers",
     2, 40, 150, 6.5, 1.3),
]


def _cell_rows(path: Path, sheet: str, rows: list[list]) -> None:
    book = openpyxl.Workbook()
    book.active.title = sheet
    for row in rows:
        book.active.append(row)
    book.save(path)


def matrix_rows(fgs, parts, boms, forecast=None, req_columns=0, names=True, title=True):
    """The matrix layout: a month block, a names row, a header row, then the parts."""
    blank = [None] * len(fgs)
    rows = []
    if title:
        rows += [[None, "DEMO STOCK DETAILS"], [None, "AUG-2026"], []]
    rows.append([None, "Total"] + [0] * len(fgs))
    for label in ["Sep'26", "Oct'26", "Nov'26", "Dec'26", "Jan'27"]:
        values = (forecast or {}).get(label, blank)
        rows.append([None, label] + list(values))
    if names:
        rows.append([None, None] + [name for _code, name in fgs])
    header = ["Item code", "Description"] + [code for code, _name in fgs] + ["Vendor"]
    header += [f"M{n} req" for n in range(req_columns)]
    rows.append(header)
    for code, desc, vendor in parts:
        rows.append([code, desc] + [boms.get((code, fg), None) for fg, _n in fgs] + [vendor])
    return rows


def make_af9(folder: Path) -> Path:
    fgs = [("FG-A1", "Alpha 10"), ("FG-A2", "Alpha 20"), ("FG-A3", "Alpha 30")]
    boms = {("P-100", "FG-A1"): 2, ("P-100", "FG-A2"): 4, ("P-101", "FG-A1"): 1,
            ("P-101", "FG-A3"): 6, ("P-102", "FG-A2"): 1, ("P-103", "FG-A1"): 1,
            ("P-103", "FG-A2"): 1, ("P-104", "FG-A3"): 8}
    path = folder / "Demo-AF9_Accessories.xlsx"
    _cell_rows(path, "Demo-AF9", matrix_rows(fgs, AF9_PARTS, boms))
    return path


def make_erp(folder: Path) -> Path:
    fgs = [("FG-K1", "Kappa 1"), ("FG-K2", "Kappa 2"), ("FG-K3", "Kappa 3")]
    boms = {("P-100", "FG-K1"): 1, ("P-200", "FG-K1"): 1, ("P-200", "FG-K2"): 1,
            ("P-201", "FG-K2"): 2, ("P-201", "FG-K3"): 2, ("P-202", "FG-K1"): 4,
            ("P-203", "FG-K3"): 1}
    forecast = {"Sep'26": [1000, 2000, 300], "Oct'26": [1100, 2100, 310],
                "Nov'26": [1200, 2200, 320], "Dec'26": [1300, 2300, 330],
                "Jan'27": [1400, 2400, 340]}
    book = openpyxl.Workbook()
    kit = book.active
    kit.title = "Kit Assembly "
    for row in matrix_rows(fgs, KIT_PARTS, boms, forecast, req_columns=5, names=False,
                           title=False):
        kit.append(row)
    plastic = book.create_sheet("Plastic part ")
    plastic.append([])
    plastic.append([None, "SL NO", "Customer Name ", "Part No", "Description", "Raw Material",
                    "RM supplier Name ", "CAVITY", "CYCLE", "MACHINE ", "SHOT WEIGHT ",
                    "RUNNER WEIGHT ", "Shot weight"])
    for number, row in enumerate(PLASTIC_ROWS, start=1):
        customer, code, desc, material, supplier, cavity, cycle, machine, shot, runner = row
        plastic.append([None, number, customer + " ", code, desc, material, supplier + " ",
                        cavity, cycle, machine, shot, runner, shot + runner])
    path = folder / "Demo_ERP.xlsx"
    book.save(path)
    return path


def make_rhd(folder: Path) -> Path:
    rows = [
        [],
        [None, None, None, None, None, "R1 RHD", None, "R1 RHE", None, "R2 RHD", None],
        [None, "Item Code", "Description", "Import/ Local", "Vendor Name", "FG-R1D", 100,
         "FG-R1E", 4000, "FG-R2D", 1000, "Total Required Qty "],
    ]
    boms = {"P-100": (4, 4, 4), "P-300": (0, 2, 0), "P-301": (1, 1, 1), "P-302": (1, 1, 1)}
    for number, (code, desc, origin, vendor) in enumerate(RHD_PARTS, start=1):
        a, b, c = boms[code]
        rows.append([number, code, desc, origin, vendor, a, a * 100, b, b * 4000, c, c * 1000,
                     a * 100 + b * 4000 + c * 1000])
    path = folder / "Demo_RHD_RHE.xlsx"
    book = openpyxl.Workbook()
    book.active.title = "September Requirements"
    for row in rows:
        book.active.append(row)
    book.save(path)
    return path


def make_folder(folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    make_af9(folder)
    make_erp(folder)
    make_rhd(folder)
    return folder
