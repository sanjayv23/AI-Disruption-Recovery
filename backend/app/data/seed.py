"""Deterministic seed dataset for the demo operating day.

Everything here is generated from a fixed random seed so every launch (and every
test run) produces the same network, schedule, crews, assets and bookings.
The data is synthetic; no real carrier or operator data is used.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

from ..models import Asset, Booking, Crew, Node, Service

SEED = 2026
START_CLOCK = 7 * 60 + 30  # 07:30

NODES: list[Node] = [
    Node(id="JFK", name="New York JFK", kind="airport", city="NYC", lat=40.64, lon=-73.78, hub=True, terminal_capacity=2600),
    Node(id="BOS", name="Boston Logan", kind="airport", city="BOS", lat=42.36, lon=-71.01, terminal_capacity=1500),
    Node(id="PHL", name="Philadelphia Intl", kind="airport", city="PHL", lat=39.87, lon=-75.24, hub=True, terminal_capacity=2000),
    Node(id="BWI", name="Baltimore/Washington", kind="airport", city="BAL", lat=39.18, lon=-76.67, terminal_capacity=1400),
    Node(id="DCA", name="Washington National", kind="airport", city="WAS", lat=38.85, lon=-77.04, terminal_capacity=1400),
    Node(id="ORD", name="Chicago O'Hare", kind="airport", city="CHI", lat=41.98, lon=-87.90, hub=True, terminal_capacity=3000),
    Node(id="ATL", name="Atlanta Hartsfield", kind="airport", city="ATL", lat=33.64, lon=-84.43, hub=True, terminal_capacity=3000),
    Node(id="CLT", name="Charlotte Douglas", kind="airport", city="CLT", lat=35.21, lon=-80.94, hub=True, terminal_capacity=1800),
    Node(id="BOSS", name="Boston South Station", kind="station", city="BOS", lat=42.35, lon=-71.06, terminal_capacity=1600),
    Node(id="PVD", name="Providence Station", kind="station", city="PVD", lat=41.83, lon=-71.41, terminal_capacity=900),
    Node(id="NYP", name="New York Penn Station", kind="station", city="NYC", lat=40.75, lon=-73.99, hub=True, terminal_capacity=2400),
    Node(id="PHL30", name="Philadelphia 30th St", kind="station", city="PHL", lat=39.96, lon=-75.18, terminal_capacity=1500),
    Node(id="BALP", name="Baltimore Penn", kind="station", city="BAL", lat=39.31, lon=-76.62, terminal_capacity=1100),
    Node(id="WASU", name="Washington Union", kind="station", city="WAS", lat=38.90, lon=-77.01, hub=True, terminal_capacity=2200),
]
NODE_BY_ID = {n.id: n for n in NODES}
AIRPORTS = [n.id for n in NODES if n.kind == "airport"]
CORRIDOR = ["BOSS", "PVD", "NYP", "PHL30", "BALP", "WASU"]
SEGMENT_MIN = [45, 105, 70, 65, 40]  # minutes between consecutive corridor stations


def haversine_km(a: Node, b: Node) -> float:
    r = 6371.0
    p1, p2 = math.radians(a.lat), math.radians(b.lat)
    dphi = p2 - p1
    dl = math.radians(b.lon - a.lon)
    h = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def flight_minutes(o: str, d: str) -> int:
    return int(38 + haversine_km(NODE_BY_ID[o], NODE_BY_ID[d]) / 760 * 60)


def corridor_minutes(o: str, d: str) -> int:
    i, j = sorted((CORRIDOR.index(o), CORRIDOR.index(d)))
    return sum(SEGMENT_MIN[i:j])


def corridor_blocks(o: str, d: str) -> list[str]:
    i, j = sorted((CORRIDOR.index(o), CORRIDOR.index(d)))
    return [f"SIG-{CORRIDOR[k]}-{CORRIDOR[k + 1]}" for k in range(i, j)]


FIRST = {
    "en": ["James", "Emily", "Michael", "Sarah", "David", "Olivia", "Daniel", "Grace", "Ryan", "Hannah", "Marcus", "Chloe", "Ethan", "Natalie", "Aaron", "Megan"],
    "es": ["Carlos", "Lucia", "Mateo", "Sofia", "Diego", "Valentina", "Javier", "Camila", "Andres", "Elena"],
    "fr": ["Louis", "Camille", "Hugo", "Manon", "Julien", "Claire", "Antoine", "Ines"],
    "de": ["Lukas", "Anna", "Jonas", "Lena", "Felix", "Marie", "Maximilian", "Greta"],
    "hi": ["Arjun", "Priya", "Rohan", "Ananya", "Vikram", "Neha", "Aditya", "Kavya", "Rahul", "Isha"],
}
LAST = {
    "en": ["Walker", "Harris", "Bennett", "Cooper", "Morgan", "Reed", "Foster", "Hughes", "Brooks", "Turner", "Price", "Ward"],
    "es": ["Garcia", "Martinez", "Lopez", "Hernandez", "Rodriguez", "Navarro"],
    "fr": ["Dubois", "Laurent", "Moreau", "Girard", "Fontaine"],
    "de": ["Schneider", "Fischer", "Weber", "Becker", "Hoffmann"],
    "hi": ["Sharma", "Patel", "Iyer", "Mehta", "Reddy", "Kapoor", "Nair"],
}
LANG_WEIGHTS = [("en", 55), ("es", 15), ("fr", 7), ("de", 8), ("hi", 15)]


@dataclass
class SeedData:
    nodes: list[Node]
    assets: dict[str, Asset]
    services: dict[str, Service]
    crews: dict[str, Crew]
    bookings: dict[str, Booking]
    coaches_available: int = 6
    meta: dict = field(default_factory=dict)


def _weighted(rng: random.Random, pairs):
    total = sum(w for _, w in pairs)
    r = rng.uniform(0, total)
    acc = 0.0
    for v, w in pairs:
        acc += w
        if r <= acc:
            return v
    return pairs[-1][0]


def build_seed() -> SeedData:
    rng = random.Random(SEED)
    assets: dict[str, Asset] = {}
    services: dict[str, Service] = {}
    crews: dict[str, Crew] = {}

    # ---------------------------------------------------------------- assets
    rwy_names = {"JFK": ("04L/22R", "13R/31L"), "BOS": ("04R/22L", "09/27"), "PHL": ("09R/27L", "17/35"),
                 "BWI": ("10/28", "15R/33L"), "DCA": ("01/19", "15/33"), "ORD": ("10L/28R", "09C/27C"),
                 "ATL": ("08L/26R", "09R/27L"), "CLT": ("18C/36C", "05/23")}
    for ap in AIRPORTS:
        for suffix, rn in zip("AB", rwy_names[ap]):
            assets[f"RWY-{ap}-{suffix}"] = Asset(id=f"RWY-{ap}-{suffix}", name=f"{ap} Runway {rn}", kind="runway", node_id=ap)
        assets[f"GATE-{ap}"] = Asset(id=f"GATE-{ap}", name=f"{ap} Gate complex", kind="gate_area", node_id=ap, health=rng.randint(88, 99))
        assets[f"BAG-{ap}"] = Asset(id=f"BAG-{ap}", name=f"{ap} Baggage handling system", kind="baggage_system", node_id=ap, health=rng.randint(86, 99))
    for st in CORRIDOR:
        assets[f"PLT-{st}"] = Asset(id=f"PLT-{st}", name=f"{NODE_BY_ID[st].name} platforms", kind="platform", node_id=st, health=rng.randint(90, 99))
        assets[f"ESC-{st}"] = Asset(id=f"ESC-{st}", name=f"{NODE_BY_ID[st].name} escalators", kind="escalator", node_id=st, health=rng.randint(84, 98))
        assets[f"SW-{st}"] = Asset(id=f"SW-{st}", name=f"{NODE_BY_ID[st].name} track switches", kind="track_switch", node_id=st, health=rng.randint(86, 99))
    for a, b in zip(CORRIDOR, CORRIDOR[1:]):
        assets[f"SIG-{a}-{b}"] = Asset(id=f"SIG-{a}-{b}", name=f"Signal block {a}-{b}", kind="signal_block", node_id=a, span_to=b, health=rng.randint(90, 99))
    # Pre-existing wear that drives preventive work orders
    for aid, h, note in [("ESC-NYP", 58, "Drive chain wear above threshold"), ("SW-PHL30", 64, "Intermittent point-machine fault"),
                         ("BAG-ATL", 66, "Sorter belt motor temperature trend"), ("GATE-BWI", 71, "Boarding bridge hydraulic seepage")]:
        assets[aid].health, assets[aid].status, assets[aid].notes = h, "degraded", note

    n_aircraft = 16
    for i in range(n_aircraft):
        aid = f"AC-{101 + i}"
        assets[aid] = Asset(id=aid, name=f"Aircraft {aid} (regional jet)", kind="aircraft", health=rng.randint(90, 99))
    for i, node in enumerate(["JFK", "ORD"]):
        aid = f"AC-S{i + 1}"
        assets[aid] = Asset(id=aid, name=f"Spare aircraft {aid}", kind="aircraft", node_id=node, health=97, spare=True, notes="Hot spare, crewed by standby pool")
    for i in range(13):
        aid = f"TS-{i + 1:02d}"
        assets[aid] = Asset(id=aid, name=f"Trainset {aid}", kind="trainset", health=rng.randint(90, 99))
    assets["TS-S1"] = Asset(id="TS-S1", name="Spare trainset TS-S1", kind="trainset", node_id="NYP", health=96, spare=True)

    # -------------------------------------------------------------- flights
    flight_no = 410
    start_nodes = ["JFK", "ORD", "ATL", "CLT", "PHL", "BOS", "DCA", "BWI", "JFK", "ORD", "ATL", "CLT", "PHL", "JFK", "BOS", "ORD"]
    dest_weights = {a: (10 if a == 'ORD' else 7 if NODE_BY_ID[a].hub else 1) for a in AIRPORTS}
    for i in range(n_aircraft):
        ac = f"AC-{101 + i}"
        node = start_nodes[i]
        t = 6 * 60 + 15 + int(i * 11) + rng.randint(0, 8)
        crew_id = f"CR-F{i + 1:02d}"
        first_dep = t
        legs: list[Service] = []
        for leg in range(4):
            dest = _weighted(rng, [(a, w) for a, w in dest_weights.items() if a != node])
            dur = flight_minutes(node, dest)
            flight_no += rng.randint(1, 7)
            sid = f"F{flight_no}"
            ra, rb = rng.choice("AB"), rng.choice("AB")
            svc = Service(
                id=sid, number=f"AX{flight_no}", mode="flight", origin=node, dest=dest,
                sched_dep=t, sched_arr=t + dur, vehicle_id=ac, crew_ids=[crew_id], capacity=0,
                asset_ids=[ac, f"RWY-{node}-{ra}", f"RWY-{dest}-{rb}"],
            )
            services[sid] = svc
            legs.append(svc)
            t = t + dur + 45 + rng.randint(0, 20)
            node = dest
        extra = 0 if rng.random() < 0.7 else rng.choice([30, 60, 90, 120])
        extra = min(extra, max(0, 780 - 120 - (legs[-1].sched_arr + 30 - (first_dep - 60))))
        crews[crew_id] = Crew(
            id=crew_id, name=f"{rng.choice(LAST['en'] + LAST['es'] + LAST['de'])} / {rng.choice(LAST['en'] + LAST['hi'])} (flight deck)",
            kind="flight_deck", base=legs[0].origin, duty_start=first_dep - 60 - extra, max_duty=780,
        )

    # ---------------------------------------------------------------- trains
    train_no = 120
    for i in range(13):
        ts = f"TS-{i + 1:02d}"
        crew_id = f"CR-T{i + 1:02d}"
        a, b = rng.choice([("BOSS", "NYP"), ("NYP", "WASU"), ("BOSS", "PHL30"), ("PVD", "WASU"), ("NYP", "BALP"), ("PHL30", "BOSS"), ("WASU", "NYP"), ("BALP", "PVD"), ("NYP", "BOSS"), ("PHL30", "WASU")])
        t = 5 * 60 + 45 + i * 38 + rng.randint(0, 12)
        first_dep = t
        n_legs = 2 if i < 12 else 1
        for leg in range(n_legs):
            train_no += rng.randint(1, 9)
            dur = corridor_minutes(a, b)
            sid = f"T{train_no}"
            services[sid] = Service(
                id=sid, number=f"NE{train_no}", mode="train", origin=a, dest=b, sched_dep=t, sched_arr=t + dur,
                vehicle_id=ts, crew_ids=[crew_id], capacity=0, asset_ids=[ts] + corridor_blocks(a, b),
            )
            t = t + dur + 30 + rng.randint(0, 15)
            a, b = b, a
        t_extra = 0 if rng.random() < 0.65 else rng.choice([60, 90, 120])
        t_extra = min(t_extra, max(0, 720 - 120 - (t - 30 - (first_dep - 45))))
        crews[crew_id] = Crew(
            id=crew_id, name=f"{rng.choice(LAST['en'] + LAST['fr'])} / {rng.choice(LAST['en'] + LAST['hi'])} (train crew)",
            kind="train_crew", base=services[[s for s in services if services[s].vehicle_id == ts][0]].origin,
            duty_start=first_dep - 45 - t_extra, max_duty=720,
        )

    # Standby crews (no services until assigned)
    for i, node in enumerate(["JFK", "JFK", "ORD", "ATL", "PHL"]):
        crews[f"SB-F{i + 1}"] = Crew(id=f"SB-F{i + 1}", name=f"Standby flight deck {i + 1}", kind="flight_deck", base=node, duty_start=10 ** 6, max_duty=780, standby=True)
    for i, node in enumerate(["NYP", "WASU"]):
        crews[f"SB-T{i + 1}"] = Crew(id=f"SB-T{i + 1}", name=f"Standby train crew {i + 1}", kind="train_crew", base=node, duty_start=10 ** 6, max_duty=720, standby=True)

    # -------------------------------------------------------------- bookings
    bookings: dict[str, Booking] = {}
    load: dict[str, int] = {s: 0 for s in services}
    target = {s: (rng.randint(28, 60) if v.mode == "flight" else rng.randint(52, 100)) for s, v in services.items()}
    counter = 0

    def make_booking(legs_ids: list[str]) -> None:
        nonlocal counter
        counter += 1
        lang = _weighted(rng, LANG_WEIGHTS)
        first, last = rng.choice(FIRST[lang]), rng.choice(LAST[lang])
        pax = _weighted(rng, [(1, 60), (2, 25), (3, 10), (4, 5)])
        tier = _weighted(rng, [("platinum", 4), ("gold", 10), ("silver", 20), ("standard", 66)])
        needs: list[str] = []
        r = rng.random()
        if r < 0.06:
            needs.append("wheelchair")
        elif r < 0.08:
            needs.append("medical")
        elif r < 0.095:
            needs.append("unaccompanied_minor")
            pax = 1
        elif r < 0.13 and pax > 1:
            needs.append("infant")
        bid = f"BK{counter:05d}"
        pnr = "".join(rng.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(6))
        bookings[bid] = Booking(
            id=bid, pnr=pnr, name=f"{first} {last}", tier=tier, language=lang, needs=needs,
            email=f"{first}.{last}.{counter}@example.com".lower(), phone=f"+1-555-01{counter % 100:02d}",
            pax_count=pax, fare=_weighted(rng, [("flex", 20), ("standard", 50), ("basic", 30)]),
            legs=list(legs_ids), original_legs=list(legs_ids), planned_arrival=services[legs_ids[-1]].sched_arr,
        )
        for sid in legs_ids:
            load[sid] += pax

    # connecting itineraries (flight-flight, train-train, and a few cross-mode)
    svc_list = list(services.values())
    pairs: list[tuple[str, str]] = []
    for a in svc_list:
        for b in svc_list:
            if a.id == b.id or a.vehicle_id == b.vehicle_id:
                continue
            gap = b.sched_dep - a.sched_arr
            if a.dest == b.origin and 45 <= gap <= 180 and a.origin != b.dest:
                pairs.append((a.id, b.id))
            elif NODE_BY_ID[a.dest].city == NODE_BY_ID[b.origin].city and a.dest != b.origin and a.mode != b.mode and 120 <= gap <= 240 and NODE_BY_ID[a.origin].city != NODE_BY_ID[b.dest].city:
                pairs.append((a.id, b.id))
    rng.shuffle(pairs)
    for _rep in range(8):
        for a_id, b_id in pairs:
            if load[a_id] < target[a_id] * 0.8 and load[b_id] < target[b_id] * 0.8:
                make_booking([a_id, b_id])
    for sid in services:
        while load[sid] < target[sid]:
            make_booking([sid])

    for sid, s in services.items():
        lf = rng.uniform(0.62, 0.86)
        s.capacity = max(20, int(math.ceil(load[sid] / lf / 5.0) * 5))
        s.booked = load[sid]

    # a few ordinary coach-free seats are already "available" simply via capacity - booked
    return SeedData(nodes=NODES, assets=assets, services=services, crews=crews, bookings=bookings,
                    meta={"seed": SEED, "bookings": len(bookings), "services": len(services)})





