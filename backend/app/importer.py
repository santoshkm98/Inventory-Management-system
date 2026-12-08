"""Loads parts, vendors, bills of materials and forecasts from the client's Excel files.

It runs at seed time only (`tasks.py seed --from-excel <folder>`). The files are read from the
folder you point to and are never copied into the project. The importer knows layouts, not
names: it finds each layout by its headers and each division by a keyword in the file or sheet
name. Stock on hand and every movement are invented, and so is any forecast the files lack.
"""

from __future__ import annotations

import random
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

import openpyxl
from sqlalchemy.orm import Session

from app import models
from app.timeutil import ist_date

AF9 = "AF9 Accessories Assembly"
KIT = "Kit Assembly"
RHD = "RHD / RHE Assembly"
PLASTIC = "Plastic Parts"

MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
MONTH_LABEL = re.compile(r"^([A-Za-z]{3})'?\s?(\d{2})$")
CONSUMABLE_WORDS = (
    "bag", "box", "label", "sheet", "instruction", "grease", "solvent", "tape", "polythene",
    "carton", "packing", "wrapper", "sticker", "manual", "document", "leaflet", "fomblin",
    "galden", "documentation", "documentazione",
)
# Share of each division's parts that are Out and Low. A working plant has a few parts out and
# about one in ten low, not hundreds short.
SHORT_SHARES = {AF9: (0.03, 0.09), KIT: (0.02, 0.07), RHD: (0.02, 0.06), PLASTIC: (0.01, 0.04)}


class ImportProblem(Exception):
    """The folder or a workbook cannot be used. The message says what to fix."""


@dataclass
class ParsedPart:
    code: str
    name: str
    vendor: str | None
    origin: str | None = None


@dataclass
class ParsedProduct:
    code: str
    name: str
    bom: dict[str, int] = field(default_factory=dict)
    forecast: dict[date, int] = field(default_factory=dict)


@dataclass
class ParsedPlastic:
    code: str
    name: str
    customer: str | None
    raw_material: str | None
    supplier: str | None
    cavity: int | None
    cycle_seconds: float | None
    machine_tonnes: int | None
    shot_weight: float | None
    runner_weight: float | None


@dataclass
class Parsed:
    division: str
    source: str
    parts: dict[str, ParsedPart] = field(default_factory=dict)
    products: list[ParsedProduct] = field(default_factory=list)
    plastics: list[ParsedPlastic] = field(default_factory=list)


# ---------- reading ----------


def norm(value) -> str:
    return re.sub(r"\s+", " ", str(value)).strip().lower() if value is not None else ""


def clean(value) -> str | None:
    text = re.sub(r"\s+", " ", str(value)).strip() if value is not None else ""
    return text or None


NO_VENDOR = {"0", "-", "--", "na", "n/a", "nil", "none"}


def clean_vendor(value) -> str | None:
    """A vendor name as written in the file, or None when the cell says there is none."""
    text = clean(value)
    return None if text is None or text.lower() in NO_VENDOR else text


def display_vendor(name: str) -> str:
    """ALL CAPITALS become Title Case, except a short acronym such as a three-letter name."""
    return name.title() if name.isupper() and (len(name) > 3 or " " in name) else name


def number(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def code_of(value) -> str | None:
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return clean(value)


def whole(value, minimum: int = 1) -> int:
    return max(minimum, round(value))


def division_for(*names: str) -> str | None:
    text = " ".join(norm(n) for n in names)
    if "af9" in text:
        return AF9
    if "rhd" in text or "rhe" in text:
        return RHD
    if "plastic" in text:
        return PLASTIC
    if "kit" in text:
        return KIT
    return None


def parse_folder(folder: Path | str, now: datetime) -> list[Parsed]:
    folder = Path(folder)
    if not folder.is_dir():
        raise ImportProblem(f"The folder {folder} does not exist.")
    files = sorted(p for p in folder.glob("*.xlsx") if not p.name.startswith("~$"))
    if not files:
        raise ImportProblem(f"No Excel workbooks (.xlsx) were found in {folder}.")
    found: list[Parsed] = []
    for path in files:
        found += parse_workbook(path, now)
    if not found:
        raise ImportProblem(
            "None of the sheets looked like a bill of materials, a requirement sheet or a "
            "plastic part master, or their file or sheet names carry no division keyword.")
    return found


def parse_workbook(path: Path, now: datetime) -> list[Parsed]:
    book = openpyxl.load_workbook(path, data_only=True)
    found = []
    for sheet in book.worksheets:
        division = division_for(path.stem, sheet.title)
        if division is None:
            continue
        rows = [list(row) for row in sheet.iter_rows(values_only=True)]
        parsed = (_plastic(rows, division, path.name) or _matrix(rows, division, path.name)
                  or _paired(rows, division, path.name, sheet.title, now))
        if parsed is not None:
            found.append(parsed)
    return found


def _month_of(label) -> date | None:
    match = MONTH_LABEL.match(clean(label) or "")
    if not match or match.group(1).lower() not in MONTHS:
        return None
    return date(2000 + int(match.group(2)), MONTHS.index(match.group(1).lower()) + 1, 1)


def _find(rows, test, limit: int = 30) -> int | None:
    for index, row in enumerate(rows[:limit]):
        if test(row):
            return index
    return None


def _cell(row, column):
    return row[column] if column < len(row) else None


def _matrix(rows, division, source) -> Parsed | None:
    head = _find(rows, lambda r: norm(_cell(r, 0)) == "item code"
                 and norm(_cell(r, 1)) == "description")
    if head is None:
        return None
    header = rows[head]
    vendor_col = next((i for i, v in enumerate(header) if i > 1 and norm(v) == "vendor"), None)
    if vendor_col is None:
        return None
    columns = [i for i in range(2, vendor_col) if clean(header[i])]
    products = [ParsedProduct(code=code_of(header[i]), name=code_of(header[i])) for i in columns]

    above = rows[head - 1] if head else []
    names = [_cell(above, i) for i in columns]
    if head and not clean(_cell(above, 1)) and any(isinstance(n, str) and clean(n) for n in names):
        for product, name in zip(products, names, strict=True):
            product.name = clean(name) or product.code
    for row in rows[:head]:
        month = _month_of(_cell(row, 1))
        if month is None:
            continue
        for product, i in zip(products, columns, strict=True):
            qty = number(_cell(row, i))
            if qty and qty > 0:
                product.forecast[month] = whole(qty)

    parsed = Parsed(division=division, source=source, products=products)
    for row in rows[head + 1:]:
        code = code_of(_cell(row, 0))
        if not code:
            continue
        parsed.parts[code] = ParsedPart(code=code, name=clean(_cell(row, 1)) or code,
                                        vendor=clean_vendor(_cell(row, vendor_col)))
        for product, i in zip(products, columns, strict=True):
            qty = number(_cell(row, i))
            if qty and qty > 0:
                product.bom[code] = whole(qty)
    return parsed


def _paired(rows, division, source, title, now) -> Parsed | None:
    head = _find(rows, lambda r: norm(_cell(r, 1)) == "item code"
                 and norm(_cell(r, 2)) == "description"
                 and norm(_cell(r, 3)).startswith("import"))
    if head is None:
        return None
    header = rows[head]
    end = next((i for i, v in enumerate(header) if i > 4 and norm(v).startswith("total")),
               len(header))
    columns = [i for i in range(5, end, 2) if clean(header[i])]
    names = rows[head - 1] if head else []
    month = _sheet_month(title, now)
    products = []
    for i in columns:
        product = ParsedProduct(code=code_of(header[i]),
                                name=clean(_cell(names, i)) or code_of(header[i]))
        qty = number(_cell(header, i + 1))
        if month and qty and qty > 0:
            product.forecast[month] = whole(qty)
        products.append(product)
    parsed = Parsed(division=division, source=source, products=products)
    for row in rows[head + 1:]:
        code = code_of(_cell(row, 1))
        if not code:
            continue
        origin = norm(_cell(row, 3))
        parsed.parts[code] = ParsedPart(
            code=code, name=clean(_cell(row, 2)) or code, vendor=clean_vendor(_cell(row, 4)),
            origin=origin if origin in ("import", "local") else None)
        for product, i in zip(products, columns, strict=True):
            qty = number(_cell(row, i))
            if qty and qty > 0:
                product.bom[code] = whole(qty)
    return parsed


def _sheet_month(title: str, now: datetime) -> date | None:
    text = norm(title)
    for index, name in enumerate(MONTHS):
        if name in text:
            return date(ist_date(now).year, index + 1, 1)
    return None


def _plastic(rows, division, source) -> Parsed | None:
    head = _find(rows, lambda r: {"part no", "description", "raw material"}
                 <= {norm(v) for v in r})
    if head is None:
        return None
    header = [norm(v) for v in rows[head]]

    def column(*labels):
        return next((header.index(label) for label in labels if label in header), None)

    c = {"customer": column("customer name"), "code": column("part no"),
         "name": column("description"), "material": column("raw material"),
         "supplier": column("rm supplier name"), "cavity": column("cavity"),
         "cycle": column("cycle"), "machine": column("machine"),
         "shot": column("shot weight"), "runner": column("runner weight")}
    parsed = Parsed(division=division, source=source)
    for row in rows[head + 1:]:
        code = code_of(_cell(row, c["code"]))
        if not code:
            continue

        def pick(key, row=row):
            return _cell(row, c[key]) if c[key] is not None else None

        cavity, machine = number(pick("cavity")), number(pick("machine"))
        parsed.plastics.append(ParsedPlastic(
            code=code, name=clean(pick("name")) or code, customer=clean(pick("customer")),
            raw_material=clean(pick("material")), supplier=clean_vendor(pick("supplier")),
            cavity=round(cavity) if cavity else None, cycle_seconds=number(pick("cycle")),
            machine_tonnes=round(machine) if machine else None,
            shot_weight=number(pick("shot")), runner_weight=number(pick("runner"))))
    return parsed


# ---------- types ----------


def classify(name: str, vendor: str | None, plastic: bool) -> str:
    """Moulded plastic parts are finished goods; packing and printed matter are consumables;
    parts made in-house are sub-assemblies; every other bought-in part is a raw material."""
    if plastic:
        return "finished_good"
    words = re.findall(r"[a-z]+", norm(name))
    if any(w in (c, c + "s", c + "es") for w in words for c in CONSUMABLE_WORDS):
        return "consumable"
    if re.sub(r"[\s-]", "", norm(vendor)).startswith("inhouse"):
        return "sub_assembly"
    return "raw_material"


# ---------- building the catalogue in the database ----------


def add_months(day: date, months: int) -> date:
    index = day.year * 12 + day.month - 1 + months
    return date(index // 12, index % 12 + 1, 1)


def _varied(rng: random.Random, base: float) -> int:
    return max(10, round(base * (0.85 + rng.random() * 0.3) / 10) * 10)


def build_catalogue(session: Session, parsed: list[Parsed], rng_seed: int, now: datetime,
                    make_rec: Callable) -> tuple[list, list[dict], list[str]]:
    """Writes suppliers, parts, assemblies, bills of materials and forecasts. Returns the parts
    and assemblies in the shape the demo-data builder needs, and the customers to use."""
    rng = random.Random(rng_seed + 11)
    window = [add_months(ist_date(now), k) for k in range(-2, 4)]

    # parts: moulded plastic parts first, so their division and details win
    parts: dict[str, dict] = {}
    customers: list[str] = []
    for block in parsed:
        for plastic in block.plastics:
            parts.setdefault(plastic.code, {
                "code": plastic.code, "name": plastic.name, "division": PLASTIC,
                "vendor": plastic.supplier, "origin": None, "plastic": plastic})
            if plastic.customer and plastic.customer not in customers:
                customers.append(plastic.customer)
    for block in parsed:
        for part in block.parts.values():
            mine = parts.setdefault(part.code, {
                "code": part.code, "name": part.name, "division": block.division,
                "vendor": part.vendor, "origin": part.origin, "plastic": None})
            mine["origin"] = mine["origin"] or part.origin
            mine["vendor"] = mine["vendor"] or part.vendor

    products: dict[str, tuple[str, ParsedProduct]] = {}
    for block in parsed:
        for product in block.products:
            products.setdefault(product.code, (block.division, product))
    used = {code for _d, p in products.values() for code in p.bom}

    # forecasts: the file's own numbers, and invented ones for any month the file lacks
    forecasts: dict[str, dict[date, int]] = {}
    for code, (_division, product) in products.items():
        real = sorted(product.forecast.values())
        base = real[len(real) // 2] if real else rng.choice([100, 200, 300, 500, 800, 1000, 1500])
        forecasts[code] = {m: product.forecast.get(m) or _varied(rng, base) for m in window}
    direct: dict[str, dict[date, int]] = {}
    for code, part in parts.items():
        if part["plastic"] is not None and code not in used:
            base = rng.choice([500, 1000, 1500, 3000, 5000])
            direct[code] = {m: _varied(rng, base) for m in window}

    monthly: dict[str, float] = {code: 0.0 for code in parts}
    for code, (_division, product) in products.items():
        for part_code, qpu in product.bom.items():
            monthly[part_code] += qpu * sum(forecasts[code].values()) / len(window)
    for code, series in direct.items():
        monthly[code] += sum(series.values()) / len(window)

    # which parts end up Out, Low or OK, by division
    classes = _classes(parts, rng_seed)

    # one supplier per vendor, even when the files write the name in different cases
    shown: dict[str, str] = {}
    for part in parts.values():
        if part["vendor"]:
            shown.setdefault(part["vendor"].lower(), display_vendor(part["vendor"]))
    for part in parts.values():
        part["vendor"] = shown[part["vendor"].lower()] if part["vendor"] else None
    suppliers: dict[str, models.Supplier] = {}
    for name in sorted({p["vendor"] or "Unassigned" for p in parts.values()}):
        suppliers[name] = models.Supplier(name=name)
        session.add(suppliers[name])
    session.flush()

    recs, by_code = [], {}
    for code, part in parts.items():
        plastic = part["plastic"]
        average = monthly[code]
        if average > 0:
            min_level = max(10, round(average * 0.8 / 10) * 10)
        else:
            min_level = round((250 + rng.random() * 1750) / 50) * 50
        cls = classes[code]
        if cls == "out":
            target = 0
        elif cls == "low":
            target = max(1, round(min_level * (0.15 + rng.random() * 0.8)))
        elif average > 0:
            # most OK parts cover the three-month window, a few cover only one or two months
            months = 2.0 + rng.random() * 1.6 if rng.random() < 0.93 else 1.2 + rng.random() * 0.8
            target = round(max(min_level * 1.2, average * months))
        else:
            target = round(min_level * (1.15 + rng.random() * 1.6))
        extra = {}
        if plastic is not None:
            extra = {"customer": plastic.customer, "raw_material": plastic.raw_material,
                     "cavity": plastic.cavity, "cycle_seconds": plastic.cycle_seconds,
                     "machine_tonnes": plastic.machine_tonnes, "shot_weight": plastic.shot_weight,
                     "runner_weight": plastic.runner_weight}
        item = models.Item(
            code=code, name=part["name"], division=part["division"],
            supplier_id=suppliers[part["vendor"] or "Unassigned"].id, uom="pcs",
            min_level=min_level, kind=classify(part["name"], part["vendor"], plastic is not None),
            origin=part["origin"], **extra)
        session.add(item)
        by_code[code] = make_rec(item, cls, target)
        recs.append(by_code[code])
    session.flush()

    built = []
    for code, (division, product) in products.items():
        row = models.Product(code=code, name=product.name, division=division)
        session.add(row)
        built.append((row, product))
    session.flush()
    out_products = []
    for row, product in built:
        bom = []
        for part_code, qpu in product.bom.items():
            session.add(models.ProductItem(product_id=row.id, item_id=by_code[part_code].obj.id,
                                           qty_per_unit=qpu))
            bom.append((by_code[part_code], qpu))
        for month, qty in forecasts[row.code].items():
            session.add(models.ProductForecast(product_id=row.id, month=month, qty=qty))
        out_products.append({"obj": row, "recs": [r for r, _q in bom], "bom": bom})
    for code, series in direct.items():
        for month, qty in series.items():
            session.add(models.ItemForecast(item_id=by_code[code].obj.id, month=month, qty=qty))
    session.flush()
    return recs, out_products, customers


def _classes(parts: dict[str, dict], rng_seed: int) -> dict[str, str]:
    """Out, Low or OK for every part. Each division gets the share of shortages the reference
    dashboard shows, and there is always at least one Out and one Low part."""
    rng = random.Random(rng_seed + 13)
    classes: dict[str, str] = {}
    for division, (out_share, low_share) in SHORT_SHARES.items():
        codes = sorted(c for c, p in parts.items() if p["division"] == division)
        rng.shuffle(codes)
        n_out, n_low = round(out_share * len(codes)), round(low_share * len(codes))
        for position, code in enumerate(codes):
            classes[code] = ("out" if position < n_out else "low" if position < n_out + n_low
                             else "ok")
    ordered = sorted(classes)
    for wanted in ("out", "low"):
        if wanted not in classes.values():
            classes[next(c for c in ordered if classes[c] == "ok")] = wanted
    return classes
