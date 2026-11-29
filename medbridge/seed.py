"""Invented, SIMULATED seed data: three hospitals in three Nigerian cities, common seasonal medicines,
28 days of dispensing history, a 14-day simulated weather forecast and simulated news signals.

Scenario (late November / December):
  Kano  - strong Harmattan: dusty, very dry, cold nights; plus a simulated cholera report
  Abuja - moderate Harmattan
  Lagos - humid, no Harmattan, but a simulated festive-season visitor surge from next week

Run:  python -m medbridge.seed
"""
from datetime import timedelta

from . import config, db
from .access import hash_password

DEMO_PASSWORD = "demo1234"   # demo only; hashed in the database

FACILITIES = [
    # code, name, city, lat, lon, size factor
    ("K", "Simulated Specialist Hospital, Kano", "Kano", 12.0022, 8.5920, 1.0),
    ("A", "Simulated General Hospital, Abuja", "Abuja", 9.0765, 7.3986, 0.8),
    ("L", "Simulated Teaching Hospital, Lagos", "Lagos", 6.5244, 3.3792, 1.2),
]

# id, name, unit, base daily demand (before facility size factor)
ITEMS = [
    (1, "Vitamin C 100mg tablets", "pack of 10", 20),
    (2, "Paracetamol 500mg tablets", "pack of 10", 40),
    (3, "Cough syrup (dextromethorphan) 100ml", "bottle", 12),
    (4, "Loratadine 10mg tablets (antihistamine)", "pack of 10", 10),
    (5, "Salbutamol 100mcg inhaler", "inhaler", 3),
    (6, "Lubricating eye drops 10ml", "bottle", 5),
    (7, "Oral rehydration salts (ORS)", "sachet", 15),
    (8, "Zinc 20mg dispersible tablets", "pack of 10", 10),
    (9, "Artemether-Lumefantrine 20/120mg tablets", "pack of 24", 12),
]

# days of stock on hand per facility/item (default 30). Lower values are what the signals will expose.
STOCK_DAYS = {
    ("K", 1): 17, ("K", 3): 16, ("K", 5): 18, ("K", 6): 15, ("K", 7): 16, ("K", 8): 15,
    ("A", 1): 18, ("A", 3): 17, ("A", 4): 16,
    ("L", 2): 15, ("L", 7): 15, ("L", 9): 15,
}

USERS = [
    ("pharm_k", "Pharm. Aisha Bello (Kano)", "pharmacist", "K"),
    ("pharm_a", "Pharm. Tunde Okon (Abuja)", "pharmacist", "A"),
    ("pharm_l", "Pharm. Ngozi Eze (Lagos)", "pharmacist", "L"),
    ("admin_k", "Mr. Sani Musa (Kano admin)", "facility_admin", "K"),
    ("platform", "Platform Admin", "platform_admin", None),
]


def sim_weather(city, k):
    """Simulated daily forecast for day k (1..14): tmax, tmin, rh_min, precip, dust (ug/m3)."""
    if city == "Kano":
        return (31 - k % 3, 13 - (k % 4) * 0.5, 12 + k % 3, 0.0, 260 + 20 * (k % 5))
    if city == "Abuja":
        return (33, 17 - (k % 3), 22 + k % 4, 0.0, 150 + 10 * (k % 4))
    return (32, 24, 58 - k % 5, 1.5 if k % 4 else 6.0, 55 + 5 * (k % 3))   # Lagos


def sim_news(t):
    d = lambda n: (t + timedelta(days=n)).isoformat()
    return [
        ("NiMet: Harmattan dust haze to intensify across northern states over the next two weeks",
         "Simulated NiMet advisory", "Kano", "harmattan_advisory", None, d(0), d(14)),
        ("NiMet: Harmattan dust haze to intensify across northern states over the next two weeks",
         "Simulated NiMet advisory", "Abuja", "harmattan_advisory", None, d(0), d(14)),
        ("Lagos expects surge of December visitors for the festive season",
         "Simulated news report", "Lagos", "population_inflow", 25, d(7), d(40)),
        ("NCDC: rise in suspected cholera cases reported in some Kano LGAs",
         "Simulated NCDC situation report", "Kano", "cholera_outbreak", None, d(0), d(21)),
    ]


def seed(conn, today=None):
    t = today or config.today()
    db.init_schema(conn)
    if conn.execute("SELECT COUNT(*) c FROM facilities").fetchone()["c"]:
        raise RuntimeError("Database already has data; delete the DB file to reseed.")
    with db.tx(conn):
        fid = {}
        for code, name, city, lat, lon, _ in FACILITIES:
            fid[code] = conn.execute("INSERT INTO facilities (code,name,city,lat,lon) VALUES (?,?,?,?,?)",
                                     (code, name, city, lat, lon)).lastrowid
        for iid, name, unit, _ in ITEMS:
            conn.execute("INSERT INTO items (id,name,unit) VALUES (?,?,?)", (iid, name, unit))
        for u, full, role, fcode in USERS:
            conn.execute("INSERT INTO users (username,full_name,password_hash,role,facility_id) VALUES (?,?,?,?,?)",
                         (u, full, hash_password(DEMO_PASSWORD), role, fid.get(fcode)))
        for code, _, city, _, _, size in FACILITIES:
            for iid, name, unit, base in ITEMS:
                daily = round(base * size)
                qty = daily * STOCK_DAYS.get((code, iid), 30)
                conn.execute("INSERT INTO batches (item_id,facility_id,batch_no,expiry,nafdac_no,quantity) "
                             "VALUES (?,?,?,?,?,?)", (iid, fid[code], f"{code}-{iid:02d}-2611",
                                                     (t + timedelta(days=300)).isoformat(), f"SIM-{iid:02d}-{code}", qty))
                for k in range(1, config.FORECAST_WINDOW_DAYS + 1):
                    conn.execute("INSERT INTO dispensing_records VALUES (?,?,?,?,0)",
                                 (fid[code], iid, (t - timedelta(days=k)).isoformat(), daily))
                conn.execute("INSERT INTO facility_item_settings VALUES (?,?,?,?,?,?,?)",
                             (fid[code], iid, config.DEFAULT_LEAD_TIME_DAYS, config.DEFAULT_SAFETY_DAYS, 1.0, 0, None))
            for k in range(0, 15):
                tmax, tmin, rh, pr, dust = sim_weather(city, k)
                conn.execute("INSERT INTO weather_daily (city,day,tmax,tmin,rh_min,precip,dust,source) "
                             "VALUES (?,?,?,?,?,?,?,'simulated')", (city, (t + timedelta(days=k)).isoformat(),
                                                                   tmax, tmin, rh, pr, dust))
        for row in sim_news(t):
            conn.execute("INSERT INTO news_signals (headline,source,city,signal,uplift_pct,start_day,end_day,simulated)"
                         " VALUES (?,?,?,?,?,?,?,1)", row)
        db.audit(conn, "seed", detail="Simulated demo data loaded", actor="system")
    return fid


if __name__ == "__main__":
    import os
    if os.path.exists(config.DB_PATH):
        os.remove(config.DB_PATH)
    c = db.connect()
    seed(c)
    print(f"Seeded simulated data into {os.path.abspath(config.DB_PATH)}. Demo password for all users: {DEMO_PASSWORD}")
