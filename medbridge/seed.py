"""Invented, SIMULATED seed data. Three hospitals in Lagos, a few malaria items.

Reproduces the PRD worked example (10-day lead time, 4 safety days):
  Hospital R: available 60, forecast 10 -> 6 days of cover, needs 80
  Hospital A: available 150, forecast 10 -> safe to share 10
  Hospital B: available 300, forecast 8  -> safe to share 188

Run:  python -m medbridge.seed
"""
from datetime import timedelta

from . import config, db
from .access import hash_password

DEMO_PASSWORD = "demo1234"   # demo only; hashed in the database

FACILITIES = [
    # code, name, lat, lon   (sample coordinates; straight-line distance only)
    ("R", "Hospital R - Simulated General Hospital (Lagos Island)", 6.4549, 3.3941),
    ("A", "Hospital A - Simulated Teaching Hospital (Yaba)", 6.5095, 3.3711),
    ("B", "Hospital B - Simulated Specialist Hospital (Ikeja)", 6.6018, 3.3515),
]

ITEMS = [
    # name, unit, controlled, temp_sensitive
    ("Artemether-Lumefantrine 20/120mg tablets", "pack of 24", 0, 0),          # 1: shortage demo
    ("Sulfadoxine-Pyrimethamine 500/25mg tablets", "pack of 3", 0, 0),          # 2: expiry rescue demo
    ("Malaria rapid diagnostic test kit", "kit", 0, 0),                          # 3: storage confirmed by staff
    ("Artesunate 60mg injection", "vial", 0, 1),                                 # 4: blocked (temperature-sensitive, demo rule)
    ("Pentazocine 30mg injection", "ampoule", 1, 0),                             # 5: blocked (controlled)
]

USERS = [
    # username, full name, role, facility code
    ("pharm_r", "Pharm. Ada Okafor (R)", "pharmacist", "R"),
    ("pharm_a", "Pharm. Tunde Bello (A)", "pharmacist", "A"),
    ("pharm_b", "Pharm. Ngozi Eze (B)", "pharmacist", "B"),
    ("admin_r", "Mr. Kola Adeyemi (R admin)", "facility_admin", "R"),
    ("waste_r", "Mrs. Halima Musa (R waste officer)", "waste_officer", "R"),
    ("platform", "Platform Admin", "platform_admin", None),
]

HANDLERS = [
    ("PLACEHOLDER Regulated Pharmaceutical Waste Handler (demo)", "regulated_disposal"),
    ("PLACEHOLDER Clinical Waste Contractor (demo)", "clinical_waste"),
    ("PLACEHOLDER Recycler (demo)", "recycling"),
]


def _batches(t):
    d = lambda n: (t + timedelta(days=n)).isoformat()
    # facility, item, batch_no, expiry, nafdac, qty, recalled, storage_ok
    return [
        # Hospital R: 60 usable AL, plus one expired batch (disposition demo)
        ("R", 1, "AL-R-2401", d(120), "SIM-A4-1001", 40, 0, 1),
        ("R", 1, "AL-R-2405", d(210), "SIM-A4-1001", 20, 0, 1),
        ("R", 1, "AL-R-2311", d(-5), "SIM-A4-1001", 30, 0, 1),
        ("R", 2, "SP-R-2402", d(300), "SIM-A4-2002", 20, 0, 1),
        ("R", 3, "RDT-R-2403", d(240), "SIM-03-3003", 400, 0, 1),
        # Hospital A: 150 usable AL (+ a recalled batch that must never be offered)
        ("A", 1, "AL-A-2402", d(150), "SIM-A4-1001", 100, 0, 1),
        ("A", 1, "AL-A-2406", d(260), "SIM-A4-1001", 50, 0, 1),
        ("A", 1, "AL-A-2399", d(90), "SIM-A4-1001", 25, 1, 1),
        ("A", 2, "SP-A-2404", d(280), "SIM-A4-2002", 50, 0, 1),
        ("A", 3, "RDT-A-2401", d(200), "SIM-03-3003", 300, 0, 1),
        ("A", 4, "ART-A-2401", d(300), "SIM-A4-4004", 200, 0, 1),
        # Hospital B: 300 usable AL, plus SP that will expire unused (expiry rescue demo)
        ("B", 1, "AL-B-2403", d(160), "SIM-A4-1001", 100, 0, 1),
        ("B", 1, "AL-B-2407", d(300), "SIM-A4-1001", 200, 0, 1),
        ("B", 2, "SP-B-2312", d(45), "SIM-A4-2002", 400, 0, 1),
        ("B", 3, "RDT-B-2402", d(180), "SIM-03-3003", 350, 0, 1),
        ("B", 5, "PZ-B-2401", d(400), "SIM-B4-5005", 300, 0, 1),
    ]


# daily dispensing per facility/item over the last 28 days
DISPENSING = {
    ("R", 1): 10, ("A", 1): 10, ("B", 1): 8,
    ("R", 2): 6, ("A", 2): 4, ("B", 2): 3,
    ("R", 3): 12, ("A", 3): 9, ("B", 3): 10,
    ("A", 4): 2, ("B", 5): 1,
}
STOCKOUT_DAYS = {("R", 1): {3, 4}}   # R ran out of AL for 2 days: recorded 0, excluded from forecast
QTY_PER_CASE = {1: 1, 2: 1, 3: 1}    # pharmacist-set quantities per case (supply readiness)


def seed(conn, today=None):
    t = today or config.today()
    db.init_schema(conn)
    for tbl in ("facilities", "users", "items", "batches", "dispensing_records", "facility_item_settings",
                "handlers"):
        if conn.execute(f"SELECT COUNT(*) c FROM {tbl}").fetchone()["c"]:
            raise RuntimeError(f"Database already has data in {tbl}; delete the DB file to reseed.")
    with db.tx(conn):
        fid = {}
        for code, name, lat, lon in FACILITIES:
            fid[code] = conn.execute("INSERT INTO facilities (code,name,lat,lon) VALUES (?,?,?,?)",
                                     (code, name, lat, lon)).lastrowid
        for i, (name, unit, ctrl, temp) in enumerate(ITEMS, start=1):
            conn.execute("INSERT INTO items (id,name,unit,controlled,temp_sensitive) VALUES (?,?,?,?,?)",
                         (i, name, unit, ctrl, temp))
        for u, full, role, fcode in USERS:
            conn.execute("INSERT INTO users (username,full_name,password_hash,role,facility_id) VALUES (?,?,?,?,?)",
                         (u, full, hash_password(DEMO_PASSWORD), role, fid.get(fcode)))
        for fcode, item, bno, exp, nafdac, qty, recalled, storage in _batches(t):
            bid = conn.execute(
                """INSERT INTO batches (item_id,facility_id,batch_no,expiry,nafdac_no,storage_ok,recalled,quantity)
                   VALUES (?,?,?,?,?,?,?,?)""", (item, fid[fcode], bno, exp, nafdac, storage, recalled, qty)).lastrowid
            conn.execute("INSERT INTO stock_movements (batch_id,delta,reason) VALUES (?,?,?)",
                         (bid, qty, "seed: opening balance (simulated)"))
        for (fcode, item), per_day in DISPENSING.items():
            out = STOCKOUT_DAYS.get((fcode, item), set())
            for k in range(1, config.FORECAST_WINDOW_DAYS + 1):
                so = k in out
                conn.execute("INSERT INTO dispensing_records VALUES (?,?,?,?,?)",
                             (fid[fcode], item, (t - timedelta(days=k)).isoformat(), 0 if so else per_day, int(so)))
            conn.execute("INSERT INTO facility_item_settings VALUES (?,?,?,?,?,?,?)",
                         (fid[fcode], item, config.DEFAULT_LEAD_TIME_DAYS, config.DEFAULT_SAFETY_DAYS, 1.0, 0,
                          QTY_PER_CASE.get(item)))
        for name, kind in HANDLERS:
            conn.execute("INSERT INTO handlers (name,kind,placeholder) VALUES (?,?,1)", (name, kind))
        db.audit(conn, "seed", detail="Simulated demo data loaded", actor="system")
    return fid


if __name__ == "__main__":
    import os
    if os.path.exists(config.DB_PATH):
        os.remove(config.DB_PATH)
    c = db.connect()
    seed(c)
    print(f"Seeded simulated data into {os.path.abspath(config.DB_PATH)}. Demo password for all users: {DEMO_PASSWORD}")
