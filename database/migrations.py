"""Small, idempotent schema upgrades for existing Flora databases."""

import csv
import math
import sqlite3
from pathlib import Path


# District assignments follow the Government of Nepal, National Statistics
# Office, Population Atlas of Nepal (2021), Administrative Division section.
PROVINCES = (
    (1, "Koshi"),
    (2, "Madhesh"),
    (3, "Bagmati"),
    (4, "Gandaki"),
    (5, "Lumbini"),
    (6, "Karnali"),
    (7, "Sudurpashchim"),
)

DISTRICT_PROVINCES = {
    "Taplejung": "Koshi",
    "Panchthar": "Koshi",
    "Ilam": "Koshi",
    "Jhapa": "Koshi",
    "Morang": "Koshi",
    "Sunsari": "Koshi",
    "Dhankuta": "Koshi",
    "Terhathum": "Koshi",
    "Sankhuwasabha": "Koshi",
    "Bhojpur": "Koshi",
    "Solukhumbu": "Koshi",
    "Okhaldhunga": "Koshi",
    "Khotang": "Koshi",
    "Udayapur": "Koshi",
    "Saptari": "Madhesh",
    "Siraha": "Madhesh",
    "Dhanusha": "Madhesh",
    "Mahottari": "Madhesh",
    "Sarlahi": "Madhesh",
    "Rautahat": "Madhesh",
    "Bara": "Madhesh",
    "Parsa": "Madhesh",
    "Dolakha": "Bagmati",
    "Sindhupalchok": "Bagmati",
    "Ramechhap": "Bagmati",
    "Sindhuli": "Bagmati",
    "Kavrepalanchok": "Bagmati",
    "Lalitpur": "Bagmati",
    "Bhaktapur": "Bagmati",
    "Kathmandu": "Bagmati",
    "Nuwakot": "Bagmati",
    "Rasuwa": "Bagmati",
    "Dhading": "Bagmati",
    "Makwanpur": "Bagmati",
    "Chitwan": "Bagmati",
    "Gorkha": "Gandaki",
    "Manang": "Gandaki",
    "Mustang": "Gandaki",
    "Myagdi": "Gandaki",
    "Kaski": "Gandaki",
    "Lamjung": "Gandaki",
    "Tanahu": "Gandaki",
    "Nawalpur": "Gandaki",
    "Syangja": "Gandaki",
    "Parbat": "Gandaki",
    "Baglung": "Gandaki",
    "Rukum East": "Lumbini",
    "Rolpa": "Lumbini",
    "Pyuthan": "Lumbini",
    "Gulmi": "Lumbini",
    "Arghakhanchi": "Lumbini",
    "Palpa": "Lumbini",
    "Parasi": "Lumbini",
    "Rupandehi": "Lumbini",
    "Kapilvastu": "Lumbini",
    "Dang": "Lumbini",
    "Banke": "Lumbini",
    "Bardiya": "Lumbini",
    "Rukum West": "Karnali",
    "Salyan": "Karnali",
    "Surkhet": "Karnali",
    "Dailekh": "Karnali",
    "Jajarkot": "Karnali",
    "Dolpa": "Karnali",
    "Jumla": "Karnali",
    "Kalikot": "Karnali",
    "Mugu": "Karnali",
    "Humla": "Karnali",
    "Bajura": "Sudurpashchim",
    "Bajhang": "Sudurpashchim",
    "Achham": "Sudurpashchim",
    "Doti": "Sudurpashchim",
    "Kailali": "Sudurpashchim",
    "Kanchanpur": "Sudurpashchim",
    "Dadeldhura": "Sudurpashchim",
    "Baitadi": "Sudurpashchim",
    "Darchula": "Sudurpashchim",
}

PROVINCE_ID_BY_NAME = {name: province_id for province_id, name in PROVINCES}

CLIMATE_FIELDS = (
    "Mean_Temp", "Max_Temp", "Min_Temp", "Total_Rainfall",
    "Mean_Humidity", "Total_Solar_Rad",
)
CLIMATE_CSV_HEADERS = (
    "District", "Ecological_Zone", "Year_BS", "Year_AD", "Month",
    *CLIMATE_FIELDS,
)


def _bara_climate_rows(region_name):
    """Read and validate the supplied Bara monthly observations."""
    source_path = Path(__file__).with_name("Bara_Climate_132_Rows.csv")
    with source_path.open("r", encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        if tuple(reader.fieldnames or ()) != CLIMATE_CSV_HEADERS:
            raise ValueError("Bara climate CSV headers do not match the expected format.")
        source_rows = list(reader)

    if len(source_rows) != 132:
        raise ValueError(f"Expected 132 Bara climate rows; found {len(source_rows)}.")

    rows = []
    seen = set()
    region_aliases = {"terai": "tarai"}
    expected_region = region_aliases.get(region_name.strip().casefold(), region_name.strip().casefold())
    for row_number, source_row in enumerate(source_rows, start=2):
        supplied_region = source_row["Ecological_Zone"].strip().casefold()
        supplied_region = region_aliases.get(supplied_region, supplied_region)
        if (source_row["District"].strip().casefold() != "bara" or
                supplied_region != expected_region):
            raise ValueError(f"Unexpected district or ecological region on CSV row {row_number}.")
        try:
            year_bs = int(source_row["Year_BS"])
            year_ad = int(source_row["Year_AD"])
            month = int(source_row["Month"])
            if year_bs < 1 or year_ad < 1 or month < 1 or month > 12:
                raise ValueError
            values = []
            for field in CLIMATE_FIELDS:
                raw_value = source_row[field].strip()
                numeric_value = float(raw_value)
                if not math.isfinite(numeric_value):
                    raise ValueError
                values.append(raw_value)
        except (AttributeError, TypeError, ValueError):
            raise ValueError(f"Invalid climate values on CSV row {row_number}.") from None

        key = (year_bs, month)
        if key in seen:
            raise ValueError(f"Duplicate Bara climate year/month on CSV row {row_number}.")
        seen.add(key)
        rows.append((year_bs, year_ad, month, *values))
    return rows


def _append_bara_climate_rows(connection, placeholder, cursor=None):
    """Append missing Bara keys while leaving all existing climate rows intact."""
    execute = cursor.execute if cursor is not None else connection.execute
    district = execute(
        "SELECT d.district_id,r.region_name FROM district d "
        "JOIN ecologicalregion r ON r.region_id=d.region_id "
        "WHERE LOWER(d.district_name)=LOWER(?)" if placeholder == "?" else
        "SELECT d.district_id,r.region_name FROM district d "
        "JOIN ecologicalregion r ON r.region_id=d.region_id "
        "WHERE LOWER(d.district_name)=LOWER(%s)",
        ("Bara",),
    ).fetchone()
    if not district:
        raise ValueError("The existing Bara district record was not found.")
    district_id, region_name = district[0], district[1]
    incoming_rows = _bara_climate_rows(region_name)

    existing = execute(
        "SELECT year_bs,month FROM climaterecord WHERE district_id=" + placeholder,
        (district_id,),
    ).fetchall()
    existing_keys = {(int(row[0]), int(row[1])) for row in existing}
    missing_rows = [
        row for row in incoming_rows if (row[0], row[2]) not in existing_keys
    ]
    if missing_rows:
        sql = (
            "INSERT INTO climaterecord "
            "(district_id,year_bs,year_ad,month,mean_temp,max_temp,min_temp,"
            "total_rainfall,mean_humidity,total_solar_rad) VALUES (" +
            ",".join([placeholder] * 10) + ")"
        )
        values = [(district_id, *row) for row in missing_rows]
        if cursor is not None:
            cursor.executemany(sql, values)
        else:
            connection.executemany(sql, values)
    return len(missing_rows)


def migrate_sqlite(connection):
    """Add province relationships and supporting indexes to a SQLite copy."""
    connection.execute(
        "CREATE TABLE IF NOT EXISTS province ("
        "province_id INTEGER PRIMARY KEY, "
        "province_name TEXT NOT NULL UNIQUE)"
    )
    connection.executemany(
        "INSERT OR IGNORE INTO province (province_id, province_name) VALUES (?, ?)",
        PROVINCES,
    )
    columns = {
        row[1] for row in connection.execute("PRAGMA table_info(district)").fetchall()
    }
    if "province_id" not in columns:
        connection.execute("ALTER TABLE district ADD COLUMN province_id INTEGER")

    connection.executemany(
        "UPDATE district SET province_id = ? WHERE district_name = ? AND province_id IS NULL",
        [
            (PROVINCE_ID_BY_NAME[province_name], district_name)
            for district_name, province_name in DISTRICT_PROVINCES.items()
        ],
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_district_province_id ON district(province_id)"
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_production_district_crop_year "
        "ON productionrecord(district_id, crop_id, agricultural_year)"
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_production_year_crop_district "
        "ON productionrecord(agricultural_year, crop_id, district_id)"
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_climate_district_year "
        "ON climaterecord(district_id, year_bs)"
    )
    connection.executescript("""
        CREATE TRIGGER IF NOT EXISTS district_province_insert
        BEFORE INSERT ON district
        WHEN NEW.province_id IS NULL OR NOT EXISTS (
            SELECT 1 FROM province WHERE province_id=NEW.province_id
        )
        BEGIN SELECT RAISE(ABORT, 'district province is required'); END;
        CREATE TRIGGER IF NOT EXISTS district_province_update
        BEFORE UPDATE OF province_id ON district
        WHEN NEW.province_id IS NULL OR NOT EXISTS (
            SELECT 1 FROM province WHERE province_id=NEW.province_id
        )
        BEGIN SELECT RAISE(ABORT, 'district province is required'); END;
        CREATE TRIGGER IF NOT EXISTS province_restrict_delete
        BEFORE DELETE ON province
        WHEN EXISTS (SELECT 1 FROM district WHERE province_id=OLD.province_id)
        BEGIN SELECT RAISE(ABORT, 'province is used by a district'); END;
    """)
    _append_bara_climate_rows(connection, "?")
    connection.commit()


def migrate_mysql(connection):
    """Add province relationships and indexes to an existing MySQL schema."""
    cursor = connection.cursor()
    try:
        cursor.execute(
            "CREATE TABLE IF NOT EXISTS province ("
            "province_id INT NOT NULL AUTO_INCREMENT PRIMARY KEY, "
            "province_name VARCHAR(50) NOT NULL UNIQUE"
            ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4"
        )
        cursor.executemany(
            "INSERT IGNORE INTO province (province_id, province_name) VALUES (%s, %s)",
            PROVINCES,
        )
        cursor.execute("SHOW COLUMNS FROM province LIKE 'province_id'")
        province_column = cursor.fetchone()
        if province_column and "auto_increment" not in str(province_column[5]).lower():
            cursor.execute(
                "ALTER TABLE province MODIFY province_id INT NOT NULL AUTO_INCREMENT"
            )
        cursor.execute("SHOW COLUMNS FROM district LIKE 'province_id'")
        if not cursor.fetchall():
            cursor.execute("ALTER TABLE district ADD COLUMN province_id INT NULL")

        cursor.executemany(
            "UPDATE district SET province_id = %s WHERE district_name = %s AND province_id IS NULL",
            [
                (PROVINCE_ID_BY_NAME[province_name], district_name)
                for district_name, province_name in DISTRICT_PROVINCES.items()
            ],
        )
        cursor.execute(
            "SELECT COUNT(*) FROM district WHERE province_id IS NULL"
        )
        if cursor.fetchone()[0] == 0:
            cursor.execute("ALTER TABLE district MODIFY province_id INT NOT NULL")

        cursor.execute(
            "SELECT COUNT(*) FROM information_schema.STATISTICS "
            "WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='district' "
            "AND INDEX_NAME='idx_district_province_id'"
        )
        if cursor.fetchone()[0] == 0:
            cursor.execute(
                "ALTER TABLE district ADD INDEX idx_district_province_id (province_id)"
            )

        cursor.execute(
            "SELECT COUNT(*) FROM information_schema.KEY_COLUMN_USAGE "
            "WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='district' "
            "AND COLUMN_NAME='province_id' AND REFERENCED_TABLE_NAME='province'"
        )
        if cursor.fetchone()[0] == 0:
            cursor.execute(
                "ALTER TABLE district ADD CONSTRAINT fk_district_province "
                "FOREIGN KEY (province_id) REFERENCES province(province_id)"
            )

        cursor.execute(
            "SELECT COUNT(*) FROM information_schema.STATISTICS "
            "WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='productionrecord' "
            "AND INDEX_NAME='idx_production_district_crop_year'"
        )
        if cursor.fetchone()[0] == 0:
            cursor.execute(
                "ALTER TABLE productionrecord ADD INDEX "
                "idx_production_district_crop_year "
                "(district_id, crop_id, agricultural_year)"
            )

        cursor.execute(
            "SELECT COUNT(*) FROM information_schema.STATISTICS "
            "WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='productionrecord' "
            "AND INDEX_NAME='idx_production_year_crop_district'"
        )
        if cursor.fetchone()[0] == 0:
            cursor.execute(
                "ALTER TABLE productionrecord ADD INDEX "
                "idx_production_year_crop_district "
                "(agricultural_year, crop_id, district_id)"
            )

        cursor.execute(
            "SELECT COUNT(*) FROM information_schema.STATISTICS "
            "WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='climaterecord' "
            "AND INDEX_NAME='idx_climate_district_year'"
        )
        if cursor.fetchone()[0] == 0:
            cursor.execute(
                "ALTER TABLE climaterecord ADD INDEX idx_climate_district_year "
                "(district_id, year_bs)"
            )
        _append_bara_climate_rows(connection, "%s", cursor=cursor)
        connection.commit()
    finally:
        cursor.close()
