"""An invented catalogue shaped like the client's: same four divisions, the same kinds of parts
(contacts, springs, screws, labels, moulded plastic parts), assemblies that share parts, and
vendors, customers and raw materials. Every name and code here is made up.

It produces the same structures the Excel importer produces, so the demo data is built by the
same code whether it comes from files or from here.
"""

from __future__ import annotations

import random

from .importer import AF9, KIT, PLASTIC, RHD, Parsed, ParsedPart, ParsedPlastic, ParsedProduct

IN_HOUSE = "In-House"

# (part type, vendor group, is it made in-house)
AF9_TYPES = [
    ("Moving contact", "metal"), ("Fixed contact N/O", "metal"), ("Fixed contact N/C", "metal"),
    ("Contact carrier", "metal"), ("Coil terminal cover", IN_HOUSE), ("Arc chute", "metal"),
    ("Compression spring", "spring"), ("Terminal screw", "fastener"), ("Link plate", "metal"),
    ("Auxiliary lever", "metal"), ("Return spring", "spring"), ("Contact clip", "metal"),
    ("Insulation barrier", "metal"), ("Armature", "metal"), ("Coil bobbin", "metal"),
    ("Shading ring", "metal"), ("Mounting foot", "metal"), ("Latch pin", "fastener"),
    ("Cover clip", IN_HOUSE), ("Wiring set", IN_HOUSE),
]
KIT_TYPES = [
    ("Starter screw", "fastener"), ("Washer", "fastener"), ("Nut", "fastener"),
    ("Retaining clip", "metal"), ("Bracket", "metal"), ("Instruction sheet", "print"),
    ("Polythene bag", "print"), ("Grease tube", "print"), ("Adhesive label", "print"),
    ("Carton box", "print"), ("Lever adapter", IN_HOUSE), ("Spacer", "metal"),
    ("Locking pin", "fastener"), ("Support spring", "spring"),
]
RHD_TYPES = [
    ("Rod stopper", "metal"), ("Rotary shaft", "metal"), ("Self-tapping screw", "fastener"),
    ("Washer", "fastener"), ("Nut", "fastener"), ("Bearing bush", "metal"),
    ("Rubber ring", "rubber"), ("Weight label", "print"), ("Seal ring", "rubber"),
    ("Packing carton", "print"), ("Handle spring", "spring"), ("Cam follower", IN_HOUSE),
]
PLASTIC_TYPES = ["Cover", "Base", "Housing", "Lever", "Button", "Terminal block", "Barrier",
                 "Carrier", "Cap", "Spacer", "Window", "Latch", "Guide", "Frame"]
SERIES = ["Nova", "Orion", "Vega", "Lyra", "Atlas", "Helio", "Terra", "Zephyr", "Cirrus",
          "Aurora"]
VARIANTS = ["S10", "S20", "S30", "S40", "S50", "S60", "S80", "S90"]
SIZES = ["M3", "M3.5", "M4", "M5", "M6", "M8", "4x10", "5x12"]

VENDORS = {
    "metal": ["Brightline Components", "Cobalt Precision", "Fulcrum Electronics",
              "Redwood Stamping", "Quarry Metals", "Summit Tools"],
    "spring": ["Granite Springs", "Ironwood Springs"],
    "fastener": ["Evergreen Fasteners", "Pinnacle Fasteners"],
    "print": ["Lumen Labels", "Maple Printing", "Northgate Packaging"],
    "rubber": ["Orchid Rubber"],
}
RESIN_SUPPLIERS = ["Alder Polymers", "Bayside Resins", "Crestline Chemicals", "Dunmore Polymers"]
RESINS = ["Clearon C100 clear", "Nylopro N66 grey", "Duralen D40 black", "Polyshield PS20 white",
          "Flexon F12 natural", "Tenax T30 grey"]
CUSTOMERS = ["Northfield Controls", "Bluewater Panels", "Kestrel Switchgear",
             "Ridgeway Automation", "Maple Industrial", "Quartz Drives", "Summit Drives",
             "Harbor Electric"]

AF9_FGS = 14
KIT_FGS = 10
RHD_FGS = 6
PLASTIC_PARTS = 120
SHARED = 45


def _pick(rng: random.Random, group: str) -> str:
    return IN_HOUSE if group == IN_HOUSE else rng.choice(VENDORS[group])


def _qpu(rng: random.Random) -> int:
    return rng.choice([1, 1, 1, 2, 2, 4, 6])


def generate(rng: random.Random) -> list[Parsed]:
    counter = [0]

    def code(prefix: str) -> str:
        counter[0] += 1
        return f"{prefix}-{1000 + counter[0] * 7}"

    # moulded plastic parts, each with a customer, a resin and moulding details
    plastics = []
    for i in range(PLASTIC_PARTS):
        kind = PLASTIC_TYPES[i % len(PLASTIC_TYPES)]
        series = SERIES[(i // len(PLASTIC_TYPES)) % len(SERIES)]
        cavity = rng.choice([1, 2, 2, 4, 4, 8])
        plastics.append(ParsedPlastic(
            code=code("PM"), name=f"{series} {kind} {VARIANTS[i % len(VARIANTS)]}",
            customer=rng.choice(CUSTOMERS), raw_material=rng.choice(RESINS),
            supplier=rng.choice(RESIN_SUPPLIERS), cavity=cavity,
            cycle_seconds=round(rng.uniform(15, 55), 1),
            machine_tonnes=rng.choice([50, 60, 80, 100, 150, 200, 250]),
            shot_weight=round(rng.uniform(0.6, 70), 2),
            runner_weight=round(rng.uniform(0.2, 9), 2)))

    # generic hardware used by more than one division
    shared: list[ParsedPart] = []
    for i in range(SHARED):
        kind, group = rng.choice([("Washer", "fastener"), ("Screw", "fastener"),
                                  ("Nut", "fastener"), ("Spring", "spring"),
                                  ("Polythene bag", "print"), ("Grease tube", "print"),
                                  ("Adhesive label", "print"), ("Clip", "metal")])
        shared.append(ParsedPart(code=code("HW"), name=f"{kind} {SIZES[i % len(SIZES)]}",
                                 vendor=_pick(rng, group),
                                 origin=rng.choice(["import", "local", "local"])))

    def division_parts(types, prefix, count, origins=False):
        parts = []
        for i in range(count):
            kind, group = types[i % len(types)]
            variant = VARIANTS[(i // len(types)) % len(VARIANTS)]
            origin = rng.choice(["import", "local", "local"]) if origins else None
            parts.append(ParsedPart(code=code(prefix), name=f"{kind} {variant}",
                                    vendor=_pick(rng, group), origin=origin))
        return parts

    def assemblies(prefix, count, label, parts, rng):
        """Every part is used by at least one assembly, plus shared hardware and plastic parts."""
        products = [ParsedProduct(code=f"{prefix}-{n + 1:02d}", name=f"{label} {n + 1}")
                    for n in range(count)]
        for position, part in enumerate(parts):
            products[position % count].bom[part.code] = _qpu(rng)
        for product in products:
            for part in rng.sample(parts, min(len(parts), rng.randint(4, 7))):
                product.bom.setdefault(part.code, _qpu(rng))
        return products

    af9 = Parsed(division=AF9, source="demo")
    af9.parts = {p.code: p for p in division_parts(AF9_TYPES, "AX", 100)}
    kit = Parsed(division=KIT, source="demo")
    kit.parts = {p.code: p for p in division_parts(KIT_TYPES, "KT", 70)}
    rhd = Parsed(division=RHD, source="demo")
    rhd.parts = {p.code: p for p in division_parts(RHD_TYPES, "RH", 60, origins=True)}

    for block, count, prefix, label in ((af9, AF9_FGS, "AF", "Nova contactor"),
                                        (kit, KIT_FGS, "KT", "Starter kit"),
                                        (rhd, RHD_FGS, "RH", "Rotary handle")):
        block.products = assemblies(prefix, count, label, list(block.parts.values()), rng)
        # hardware and moulded parts shared with other divisions
        for part in rng.sample(shared, rng.randint(18, 28)):
            block.parts[part.code] = part
            for product in rng.sample(block.products, rng.randint(1, 3)):
                product.bom.setdefault(part.code, _qpu(rng))
        if block is not rhd:
            for plastic in rng.sample(plastics, rng.randint(14, 20)):
                block.parts.setdefault(plastic.code, ParsedPart(
                    code=plastic.code, name=plastic.name, vendor=plastic.supplier))
                for product in rng.sample(block.products, rng.randint(1, 2)):
                    product.bom.setdefault(plastic.code, _qpu(rng))

    moulding = Parsed(division=PLASTIC, source="demo", plastics=plastics)
    return [af9, kit, rhd, moulding]
