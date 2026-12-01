import os
import hmac
import math
import csv
import io
import re
import secrets
import sqlite3
import time
from decimal import Decimal
from functools import wraps
from pathlib import Path

import click
from dotenv import load_dotenv
from flask import (
    Flask,
    jsonify,
    redirect,
    render_template,
    Response,
    request,
    session,
    url_for,
)
try:
    import mysql.connector as mysql_connector
    from mysql.connector import Error
except ModuleNotFoundError:
    mysql_connector = None

    class Error(Exception):
        """Placeholder so SQLite-only installs can run without the MySQL driver."""

from database.sqlite_fallback import ensure_sqlite_database
from database.migrations import migrate_mysql, migrate_sqlite
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")
app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.getenv("FLORA_SECRET_KEY") or secrets.token_hex(32),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.getenv("COOKIE_SECURE", "false").lower() == "true",
)

DB_ERRORS = (Error, sqlite3.Error)
_active_backend = None
_mysql_retry_after = 0.0
_mysql_schema_ready = False
_sqlite_schema_ready = False


def _sqlite_connection():
    global _sqlite_schema_ready
    configured_path = Path(
        os.getenv(
            "DB_SQLITE_PATH",
            str(BASE_DIR / "database" / "nepalagriculture.sqlite3"),
        )
    )
    if not configured_path.is_absolute():
        configured_path = BASE_DIR / configured_path
    ensure_sqlite_database(
        configured_path,
        BASE_DIR / "database" / "NepalAgriculture.sql",
    )
    connection = sqlite3.connect(configured_path, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    if not _sqlite_schema_ready:
        migrate_sqlite(connection)
        _sqlite_schema_ready = True
    return connection


# Use MySQL when it is available. The bundled SQL export keeps local installs
# usable when MySQL is not installed or is not running.
def get_db_connection():
    global _active_backend, _mysql_retry_after, _mysql_schema_ready
    backend = os.getenv("DB_BACKEND", "auto").strip().lower()
    if backend not in {"auto", "mysql", "sqlite"}:
        raise ValueError("DB_BACKEND must be auto, mysql, or sqlite.")
    if backend == "sqlite":
        _active_backend = "sqlite"
        return _sqlite_connection()
    if mysql_connector is None:
        if backend == "mysql":
            raise Error(
                "MySQL was selected but mysql-connector-python is not installed. "
                "Run: python -m pip install -r requirements.txt"
            )
        _active_backend = "sqlite"
        app.logger.warning("MySQL driver is not installed; using the bundled local dataset.")
        return _sqlite_connection()
    if backend == "auto" and time.monotonic() < _mysql_retry_after:
        _active_backend = "sqlite"
        return _sqlite_connection()

    try:
        connection = mysql_connector.connect(
            host=os.getenv("DB_HOST", "localhost"),
            port=int(os.getenv("DB_PORT", "3306")),
            user=os.getenv("DB_USER", "root"),
            password=os.getenv("DB_PASSWORD", ""),
            database=os.getenv("DB_NAME", "nepalagriculture"),
            connection_timeout=int(os.getenv("DB_CONNECT_TIMEOUT", "3")),
            autocommit=True,
        )
        if not _mysql_schema_ready:
            migrate_mysql(connection)
            _mysql_schema_ready = True
        _active_backend = "mysql"
        _mysql_retry_after = 0.0
        return connection
    except Error:
        try:
            connection.close()
        except (NameError, AttributeError):
            pass
        if backend == "mysql":
            raise
        _mysql_schema_ready = False
        _mysql_retry_after = time.monotonic() + 30
        _active_backend = "sqlite"
        app.logger.warning(
            "MySQL is unavailable; using the bundled local dataset instead."
        )
        return _sqlite_connection()

def clean(value):
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, dict):
        return {k: clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [clean(v) for v in value]
    return value

def query_db(sql, params=(), one=False):
    connection = None
    cursor = None
    try:
        connection = get_db_connection()
        using_sqlite = isinstance(connection, sqlite3.Connection)
        if using_sqlite:
            cursor = connection.cursor()
            if sql.strip().upper() == "SHOW TABLES":
                sql = (
                    "SELECT name AS table_name FROM sqlite_master "
                    "WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
                )
            else:
                sql = sql.replace("%s", "?")
        else:
            cursor = connection.cursor(dictionary=True)
        cursor.execute(sql, tuple(params))
        result = cursor.fetchone() if one else cursor.fetchall()
        if using_sqlite:
            if one:
                result = dict(result) if result is not None else None
            else:
                result = [dict(row) for row in result]
        return clean(result)
    except Error as error:
        if (
            os.getenv("DB_BACKEND", "auto").strip().lower() == "auto"
            and connection is not None
            and not isinstance(connection, sqlite3.Connection)
            and getattr(error, "errno", None) == 1146
        ):
            global _active_backend, _mysql_retry_after
            _active_backend = "sqlite"
            _mysql_retry_after = time.monotonic() + 30
            app.logger.warning(
                "The MySQL database is missing Flora tables; using the bundled local dataset."
            )
            return query_db(sql, params, one)
        raise
    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None:
            if isinstance(connection, sqlite3.Connection):
                connection.close()
            elif connection.is_connected():
                connection.close()


def execute_db(sql, params=()):
    """Execute one write query using the currently selected database."""
    connection = None
    cursor = None
    using_sqlite = False
    try:
        connection = get_db_connection()
        using_sqlite = isinstance(connection, sqlite3.Connection)
        cursor = connection.cursor() if using_sqlite else connection.cursor()
        if using_sqlite:
            sql = sql.replace("%s", "?")
        cursor.execute(sql, tuple(params))
        if using_sqlite:
            connection.commit()
        return {"lastrowid": cursor.lastrowid, "rowcount": cursor.rowcount}
    except Exception:
        if using_sqlite and connection is not None:
            connection.rollback()
        raise
    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None:
            if using_sqlite:
                connection.close()
            elif connection.is_connected():
                connection.close()


def api_error(error):
    app.logger.exception("Database/API request failed")
    return jsonify({"status": "error", "message": str(error)}), 500

@app.route("/")
def portal_page():
    return render_template("portal.html")


@app.route("/dashboard")
def dashboard_page():
    return render_template("index.html", page="dashboard")

@app.route("/statistics")
def statistics_redirect():
    return redirect("/trends", code=302)

@app.route("/<page>")
def content_page(page):
    allowed = {
        "dashboard",
        "trends",
        "comparison",
        "prediction",
        "climate",
        "regional",
        "districts",
        "about",
    }
    if page not in allowed:
        return render_template("index.html", page="dashboard"), 404
    return render_template("index.html", page=page)

@app.route("/api/health")
def health():
    return jsonify({"status": "success", "message": "Flora backend is running"})

@app.route("/api/db-test")
def db_test():
    try:
        tables = query_db("SHOW TABLES")
        return jsonify({"status": "success", "connection": "connected",
                        "backend": _active_backend,
                        "tables": [list(row.values())[0] for row in tables]})
    except DB_ERRORS as error:
        return api_error(error)


@app.route("/api/dashboard/filtered-summary")
def dashboard_filtered_summary():
    try:
        conditions, params = [], []
        for query_name, sql_name in (
            ("crop_id", "p.crop_id"), ("region_id", "d.region_id"),
            ("province_id", "d.province_id"), ("district_id", "d.district_id"),
        ):
            raw = request.args.get(query_name, "").strip()
            if raw:
                if not raw.isdigit():
                    return jsonify({"status": "error", "message": "Invalid filter value."}), 400
                conditions.append(sql_name + "=%s")
                params.append(int(raw))
        year = request.args.get("year", "").strip()
        if year:
            conditions.append("p.agricultural_year=%s")
            params.append(year[:10])
        where = " WHERE " + " AND ".join(conditions) if conditions else ""
        data = query_db(f"""
            SELECT COUNT(*) AS total_records,
                   COUNT(DISTINCT p.crop_id) AS total_crops,
                   COUNT(DISTINCT p.district_id) AS total_districts,
                   COALESCE(SUM(p.area_ha),0) AS total_area,
                   COALESCE(SUM(p.production_mt),0) AS total_production,
                   CASE WHEN SUM(p.area_ha)>0 THEN SUM(p.production_mt)*1000/SUM(p.area_ha) ELSE 0 END AS weighted_yield
            FROM productionrecord p JOIN district d ON d.district_id=p.district_id
            {where}
        """, params, one=True)
        return jsonify({"status": "success", "data": data})
    except DB_ERRORS as error:
        return api_error(error)

@app.route("/api/dashboard/summary")
def dashboard_summary():
    try:
        data = query_db("""
            SELECT COUNT(*) AS total_records,
                   COUNT(DISTINCT crop_id) AS total_crops,
                   COUNT(DISTINCT district_id) AS total_districts,
                   COALESCE(SUM(area_ha),0) AS total_area,
                   COALESCE(SUM(production_mt),0) AS total_production,
                   CASE WHEN SUM(area_ha)>0
                        THEN SUM(production_mt)*1000/SUM(area_ha) ELSE 0 END AS weighted_yield
            FROM productionrecord
        """, one=True)
        return jsonify({"status": "success", "data": data})
    except DB_ERRORS as error:
        return api_error(error)


@app.route("/api/statistics/coverage")
def statistics_coverage():
    try:
        summary = query_db("""
            SELECT COUNT(*) AS total_records,
                   COUNT(DISTINCT agricultural_year) AS total_years,
                   MIN(agricultural_year) AS first_year,
                   MAX(agricultural_year) AS latest_year,
                   COUNT(DISTINCT crop_id) AS total_crops,
                   COUNT(DISTINCT district_id) AS districts_with_records
            FROM productionrecord
        """, one=True)
        district_total = query_db("SELECT COUNT(*) AS total_districts FROM district", one=True)
        yearly = query_db("""
            SELECT agricultural_year AS production_year,
                   COUNT(*) AS total_records,
                   COUNT(DISTINCT crop_id) AS total_crops,
                   COUNT(DISTINCT district_id) AS total_districts
            FROM productionrecord
            GROUP BY agricultural_year
            ORDER BY agricultural_year
        """)
        regions = query_db("""
            SELECT r.region_id,r.region_name,
                   COUNT(DISTINCT d.district_id) AS districts_total,
                   COUNT(DISTINCT CASE WHEN p.production_id IS NOT NULL THEN d.district_id END) AS districts_with_records,
                   COUNT(DISTINCT p.crop_id) AS total_crops,
                   COUNT(p.production_id) AS total_records,
                   MIN(p.agricultural_year) AS first_year,
                   MAX(p.agricultural_year) AS latest_year
            FROM ecologicalregion r
            LEFT JOIN district d ON d.region_id=r.region_id
            LEFT JOIN productionrecord p ON p.district_id=d.district_id
            GROUP BY r.region_id,r.region_name
            ORDER BY r.region_id
        """)
        summary["total_districts"] = district_total["total_districts"]
        return jsonify({"status": "success", "summary": summary, "years": yearly, "regions": regions})
    except DB_ERRORS as error:
        return api_error(error)


@app.route("/api/dashboard/recent")
def dashboard_recent():
    try:
        data = query_db("""
            SELECT p.production_id,p.agricultural_year,d.district_name,
                   c.crop_name,p.area_ha,p.production_mt,
                   CASE WHEN p.area_ha>0
                        THEN p.production_mt*1000/p.area_ha ELSE NULL END AS yield_kg_ha
            FROM productionrecord p
            JOIN district d ON d.district_id=p.district_id
            JOIN crop c ON c.crop_id=p.crop_id
            ORDER BY p.agricultural_year DESC,p.production_id DESC
            LIMIT 10
        """)
        return jsonify({"status": "success", "data": data})
    except DB_ERRORS as error:
        return api_error(error)


@app.route("/api/search")
def search_records():
    term = request.args.get("q", "").strip()
    if len(term) < 2:
        return jsonify({"status": "success", "data": []})
    like = f"%{term[:80]}%"
    try:
        crops = query_db(
            "SELECT crop_id AS id,crop_name AS label,'crop' AS kind "
            "FROM crop WHERE crop_name LIKE %s ORDER BY crop_name LIMIT 5",
            [like],
        )
        districts = query_db(
            "SELECT district_id AS id,district_name AS label,'district' AS kind "
            "FROM district WHERE district_name LIKE %s ORDER BY district_name LIMIT 5",
            [like],
        )
        provinces = query_db(
            "SELECT province_id AS id,province_name AS label,'province' AS kind "
            "FROM province WHERE province_name LIKE %s ORDER BY province_name LIMIT 5",
            [like],
        )
        regions = query_db(
            "SELECT region_id AS id,region_name AS label,'region' AS kind "
            "FROM ecologicalregion WHERE region_name LIKE %s ORDER BY region_name LIMIT 5",
            [like],
        )
        return jsonify({
            "status": "success",
            "data": crops + districts + provinces + regions,
        })
    except DB_ERRORS as error:
        return api_error(error)

@app.route("/api/dashboard/filters")
def dashboard_filters():
    try:
        crops = query_db("""
            SELECT c.crop_id, c.crop_name FROM crop c
            WHERE EXISTS (SELECT 1 FROM productionrecord p WHERE p.crop_id=c.crop_id)
            ORDER BY c.crop_name
        """)
        years = query_db("""
            SELECT DISTINCT agricultural_year AS production_year
            FROM productionrecord ORDER BY agricultural_year
        """)
        regions = query_db(
            "SELECT region_id,region_name FROM ecologicalregion ORDER BY region_id"
        )
        provinces = query_db(
            "SELECT province_id,province_name FROM province ORDER BY province_id"
        )
        districts = query_db(
            "SELECT district_id,district_name,province_id,region_id "
            "FROM district ORDER BY district_name"
        )
        return jsonify({
            "status": "success",
            "crops": crops,
            "years": years,
            "regions": regions,
            "provinces": provinces,
            "districts": districts,
        })
    except DB_ERRORS as error:
        return api_error(error)

@app.route("/api/dashboard/filtered-trend")
def filtered_trend():
    try:
        crop_id = request.args.get("crop_id", type=int)
        region_id = request.args.get("region_id", type=int)
        province_id = request.args.get("province_id", type=int)
        district_id = request.args.get("district_id", type=int)
        year = request.args.get("year", type=str)
        year_from = request.args.get("year_from", type=str)
        year_to = request.args.get("year_to", type=str)
        sql = """
            SELECT p.agricultural_year AS production_year,
                   SUM(p.production_mt) AS total_production,
                   SUM(p.area_ha) AS total_area,
                   CASE WHEN SUM(p.area_ha)>0 THEN SUM(p.production_mt)*1000/SUM(p.area_ha) ELSE NULL END AS weighted_yield
            FROM productionrecord p
            JOIN district d ON d.district_id=p.district_id
        """
        conditions, params = [], []
        if crop_id is not None:
            conditions.append("p.crop_id=%s")
            params.append(crop_id)
        if region_id is not None:
            conditions.append("d.region_id=%s")
            params.append(region_id)
        if province_id is not None:
            conditions.append("d.province_id=%s")
            params.append(province_id)
        if district_id is not None:
            conditions.append("d.district_id=%s")
            params.append(district_id)
        if year:
            conditions.append("p.agricultural_year=%s")
            params.append(year)
        if year_from:
            conditions.append("p.agricultural_year>=%s")
            params.append(year_from[:10])
        if year_to:
            conditions.append("p.agricultural_year<=%s")
            params.append(year_to[:10])
        if conditions:
            sql += " WHERE " + " AND ".join(conditions)
        sql += " GROUP BY p.agricultural_year ORDER BY p.agricultural_year"
        return jsonify({"status": "success", "data": query_db(sql, params)})
    except DB_ERRORS as error:
        return api_error(error)

@app.route("/api/dashboard/filtered-crops")
def filtered_crops():
    try:
        year = request.args.get("year", type=str)
        region_id = request.args.get("region_id", type=int)
        province_id = request.args.get("province_id", type=int)
        district_id = request.args.get("district_id", type=int)
        crop_search = request.args.get("crop_search", "").strip()[:80]
        sql = """
            SELECT c.crop_name, SUM(p.production_mt) AS total_production,
                   SUM(p.area_ha) AS total_area,
                   CASE WHEN SUM(p.area_ha)>0 THEN SUM(p.production_mt)*1000/SUM(p.area_ha) ELSE NULL END AS weighted_yield
            FROM productionrecord p
            JOIN crop c ON c.crop_id=p.crop_id
            JOIN district d ON d.district_id=p.district_id
        """
        conditions, params = [], []
        if year:
            conditions.append("p.agricultural_year=%s")
            params.append(year)
        if region_id is not None:
            conditions.append("d.region_id=%s")
            params.append(region_id)
        if province_id is not None:
            conditions.append("d.province_id=%s")
            params.append(province_id)
        if district_id is not None:
            conditions.append("d.district_id=%s")
            params.append(district_id)
        if crop_search:
            conditions.append("LOWER(c.crop_name) LIKE LOWER(%s)")
            params.append(f"%{crop_search}%")
        if conditions:
            sql += " WHERE " + " AND ".join(conditions)
        sql += " GROUP BY c.crop_id,c.crop_name ORDER BY total_production DESC"
        return jsonify({"status": "success", "data": query_db(sql, params)})
    except DB_ERRORS as error:
        return api_error(error)

@app.route("/api/regional/summary")
def regional_summary():
    try:
        conditions, params = [], []
        for query_name, sql_name in (
            ("crop_id", "p.crop_id"), ("year", "p.agricultural_year"),
            ("region_id", "d.region_id"), ("province_id", "d.province_id"),
            ("district_id", "d.district_id"),
        ):
            raw = request.args.get(query_name, "").strip()
            if raw:
                if query_name in {"crop_id", "region_id", "province_id", "district_id"} and not raw.isdigit():
                    return jsonify({"status": "error", "message": "Invalid regional filter."}), 400
                conditions.append(sql_name + "=%s")
                params.append(raw if query_name == "year" else int(raw))
        where = " WHERE " + " AND ".join(conditions) if conditions else ""
        data = query_db("""
            SELECT r.region_id, r.region_name,
                   COUNT(DISTINCT d.district_id) AS total_districts,
                   COUNT(DISTINCT p.crop_id) AS total_crops,
                   COALESCE(SUM(p.production_mt),0) AS total_production,
                   COALESCE(SUM(p.area_ha),0) AS total_area,
                   CASE WHEN SUM(p.area_ha)>0
                        THEN SUM(p.production_mt)*1000/SUM(p.area_ha) ELSE 0 END AS weighted_yield
            FROM ecologicalregion r
            LEFT JOIN district d ON d.region_id=r.region_id
            LEFT JOIN productionrecord p ON p.district_id=d.district_id
            {where}
            GROUP BY r.region_id,r.region_name
            ORDER BY r.region_id
        """.format(where=where), params)
        return jsonify({"status": "success", "data": data})
    except DB_ERRORS as error:
        return api_error(error)


@app.route("/api/provinces/summary")
def province_summary():
    try:
        conditions, params = [], []
        for query_name, sql_name in (
            ("crop_id", "p.crop_id"), ("year", "p.agricultural_year"),
            ("region_id", "d.region_id"), ("province_id", "d.province_id"),
            ("district_id", "d.district_id"),
        ):
            raw = request.args.get(query_name, "").strip()
            if raw:
                if query_name in {"crop_id", "region_id", "province_id", "district_id"} and not raw.isdigit():
                    return jsonify({"status": "error", "message": "Invalid regional filter."}), 400
                conditions.append(sql_name + "=%s")
                params.append(raw if query_name == "year" else int(raw))
        where = " WHERE " + " AND ".join(conditions) if conditions else ""
        data = query_db("""
            SELECT pr.province_id,pr.province_name,
                   COUNT(DISTINCT d.district_id) AS total_districts,
                   COUNT(DISTINCT p.crop_id) AS total_crops,
                   COALESCE(SUM(p.production_mt),0) AS total_production,
                   COALESCE(SUM(p.area_ha),0) AS total_area,
                   CASE WHEN SUM(p.area_ha)>0
                        THEN SUM(p.production_mt)*1000/SUM(p.area_ha) ELSE 0 END AS weighted_yield
            FROM province pr
            LEFT JOIN district d ON d.province_id=pr.province_id
            LEFT JOIN productionrecord p ON p.district_id=d.district_id
            {where}
            GROUP BY pr.province_id,pr.province_name
            ORDER BY pr.province_id
        """.format(where=where), params)
        return jsonify({"status": "success", "data": data})
    except DB_ERRORS as error:
        return api_error(error)

@app.route("/api/districts/filters")
def district_filters():
    return dashboard_filters()

@app.route("/api/districts/analysis")
def district_analysis():
    try:
        crop_id = request.args.get("crop_id", type=int)
        year = request.args.get("year", type=str)
        region_id = request.args.get("region_id", type=int)
        province_id = request.args.get("province_id", type=int)
        district_id = request.args.get("district_id", type=int)
        conditions, params = [], []
        if crop_id is not None:
            conditions.append("p.crop_id=%s")
            params.append(crop_id)
        if year:
            conditions.append("p.agricultural_year=%s")
            params.append(year)
        if region_id is not None:
            conditions.append("d.region_id=%s")
            params.append(region_id)
        if province_id is not None:
            conditions.append("d.province_id=%s")
            params.append(province_id)
        if district_id is not None:
            conditions.append("d.district_id=%s")
            params.append(district_id)
        where = ("WHERE " + " AND ".join(conditions)) if conditions else ""
        data = query_db(f"""
            SELECT d.district_id,d.district_name,r.region_name,pr.province_name,
                   COUNT(DISTINCT p.crop_id) AS total_crops,
                   COALESCE(SUM(p.production_mt),0) AS total_production,
                   COALESCE(SUM(p.area_ha),0) AS total_area,
                   CASE WHEN SUM(p.area_ha)>0
                        THEN SUM(p.production_mt)*1000/SUM(p.area_ha) ELSE 0 END AS weighted_yield
            FROM district d
            JOIN ecologicalregion r ON r.region_id=d.region_id
            JOIN province pr ON pr.province_id=d.province_id
            LEFT JOIN productionrecord p ON p.district_id=d.district_id
            {where}
            GROUP BY d.district_id,d.district_name,r.region_name,pr.province_name
            ORDER BY total_production DESC,d.district_name
        """, params)
        return jsonify({"status": "success", "data": data})
    except DB_ERRORS as error:
        return api_error(error)

@app.route("/api/prediction/filters")
def prediction_filters():
    try:
        crops = query_db("SELECT crop_id,crop_name FROM crop ORDER BY crop_name")
        regions = query_db("SELECT region_id,region_name FROM ecologicalregion ORDER BY region_id")
        provinces = query_db("SELECT province_id,province_name FROM province ORDER BY province_id")
        districts = query_db(
            "SELECT district_id,district_name,province_id,region_id "
            "FROM district ORDER BY district_name"
        )
        return jsonify({
            "status": "success",
            "crops": crops,
            "regions": regions,
            "provinces": provinces,
            "districts": districts,
        })
    except DB_ERRORS as error:
        return api_error(error)

def bs_year_number(label):
    match = re.match(r"^\s*(\d{4})", str(label))
    return int(match.group(1)) if match else None


def environmental_yield_series(
    crop_id=None,
    region_id=None,
    province_id=None,
    district_id=None,
    year=None,
):
    """Match annual production to climate by district and Nepali BS year."""
    conditions, params = [], []
    if crop_id is not None:
        conditions.append("p.crop_id=%s")
        params.append(crop_id)
    if region_id is not None:
        conditions.append("d.region_id=%s")
        params.append(region_id)
    if province_id is not None:
        conditions.append("d.province_id=%s")
        params.append(province_id)
    if district_id is not None:
        conditions.append("d.district_id=%s")
        params.append(district_id)
    if year:
        conditions.append("p.agricultural_year=%s")
        params.append(year)
    production_sql = """
        SELECT p.agricultural_year AS year,p.crop_id,p.district_id,
               p.area_ha,p.production_mt
        FROM productionrecord p
        JOIN district d ON d.district_id=p.district_id
    """
    if conditions:
        production_sql += " WHERE " + " AND ".join(conditions)
    production_sql += " ORDER BY p.agricultural_year,p.district_id"
    production_rows = query_db(production_sql, params)
    climate_rows = query_db("""
        SELECT district_id,year_bs,
               SUM(total_rainfall) AS rainfall,
               AVG(mean_temp) AS mean_temperature,
               AVG(mean_humidity) AS mean_humidity,
               AVG(total_solar_rad) AS solar_radiation
        FROM climaterecord
        GROUP BY district_id,year_bs
    """)
    climate = {
        (int(row["district_id"]), int(row["year_bs"])): row
        for row in climate_rows
        if row["year_bs"] is not None
    }
    grouped = {}
    for row in production_rows:
        bs_year = bs_year_number(row["year"])
        weather = climate.get((int(row["district_id"]), bs_year)) if bs_year else None
        if weather is None:
            continue
        year_key = str(row["year"])
        bucket = grouped.setdefault(year_key, {
            "year": year_key,
            "year_bs": bs_year,
            "production": 0.0,
            "area": 0.0,
            "records": 0,
            "_weather": {},
        })
        area = float(row["area_ha"] or 0)
        production = float(row["production_mt"] or 0)
        weight = area if area > 0 else 1.0
        bucket["area"] += area
        bucket["production"] += production
        bucket["records"] += 1
        for name in (
            "rainfall",
            "mean_temperature",
            "mean_humidity",
            "solar_radiation",
        ):
            value = weather[name]
            if value is None:
                continue
            aggregate = bucket["_weather"].setdefault(name, [0.0, 0.0])
            aggregate[0] += float(value) * weight
            aggregate[1] += weight

    series = []
    for bucket in grouped.values():
        weather = {
            name: total / weight if weight else None
            for name, (total, weight) in bucket.pop("_weather").items()
        }
        area = bucket["area"]
        bucket["yield_value"] = (
            bucket["production"] * 1000 / area if area > 0 else None
        )
        bucket.update({
            "rainfall": weather.get("rainfall"),
            "mean_temperature": weather.get("mean_temperature"),
            "mean_humidity": weather.get("mean_humidity"),
            "solar_radiation": weather.get("solar_radiation"),
        })
        series.append(bucket)
    return sorted(series, key=lambda item: item["year_bs"])


def solve_linear_system(matrix, vector):
    """Solve a small regularized normal equation system with pivoting."""
    size = len(vector)
    augmented = [list(matrix[row]) + [vector[row]] for row in range(size)]
    for column in range(size):
        pivot = max(range(column, size), key=lambda row: abs(augmented[row][column]))
        if abs(augmented[pivot][column]) < 1e-12:
            return None
        augmented[column], augmented[pivot] = augmented[pivot], augmented[column]
        divisor = augmented[column][column]
        augmented[column] = [value / divisor for value in augmented[column]]
        for row in range(size):
            if row == column:
                continue
            factor = augmented[row][column]
            augmented[row] = [
                left - factor * right
                for left, right in zip(augmented[row], augmented[column])
            ]
    return [augmented[row][-1] for row in range(size)]


def fit_yield_model(history):
    """Fit a basic yield trend with rainfall and temperature predictors."""
    if len(history) < 4:
        return None
    dimensions = ("year_bs", "rainfall", "mean_temperature")
    means, scales = {}, {}
    for name in dimensions:
        values = [float(row[name]) for row in history]
        mean = sum(values) / len(values)
        variance = sum((value - mean) ** 2 for value in values) / len(values)
        means[name] = mean
        scales[name] = variance ** 0.5 or 1.0

    features = [
        [1.0] + [
            (float(row[name]) - means[name]) / scales[name]
            for name in dimensions
        ]
        for row in history
    ]
    targets = [float(row["yield_value"]) for row in history]
    size = len(features[0])
    matrix = [
        [sum(row[i] * row[j] for row in features) for j in range(size)]
        for i in range(size)
    ]
    vector = [
        sum(row[i] * target for row, target in zip(features, targets))
        for i in range(size)
    ]
    for index in range(1, size):
        matrix[index][index] += 1e-6
    coefficients = solve_linear_system(matrix, vector)
    return (coefficients, means, scales) if coefficients else None


@app.route("/api/environment-yield")
def environment_yield():
    try:
        crop_id = request.args.get("crop_id", type=int)
        region_id = request.args.get("region_id", type=int)
        province_id = request.args.get("province_id", type=int)
        district_id = request.args.get("district_id", type=int)
        year = request.args.get("year", type=str)
        data = environmental_yield_series(
            crop_id, region_id, province_id, district_id, year
        )
        return jsonify({"status": "success", "data": data})
    except DB_ERRORS as error:
        return api_error(error)


@app.route("/api/export.csv")
def export_csv():
    """Download the currently filtered comparison as an Excel-friendly CSV."""
    report = request.args.get("report", "").strip().lower()
    if report not in {"crops", "districts", "environment"}:
        return jsonify({"status": "error", "message": "Unknown export type."}), 400

    def optional_id(name):
        raw = request.args.get(name, "").strip()
        if not raw:
            return None
        if not raw.isdigit() or int(raw) <= 0:
            raise ValueError(f"Invalid {name.replace('_', ' ')} filter.")
        return int(raw)

    def csv_cell(value):
        if value is None:
            return ""
        if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@", "\t", "\r")):
            return "'" + value
        return value

    try:
        crop_id = optional_id("crop_id") if report in {"districts", "environment"} else None
        crop_search = request.args.get("crop_search", "").strip()[:80] if report == "crops" else ""
        region_id = optional_id("region_id")
        province_id = optional_id("province_id")
        district_id = optional_id("district_id")
        year = request.args.get("year", "").strip()
        if year and not re.fullmatch(r"\d{4}/\d{2,4}", year):
            raise ValueError("Year should look like 2081/82.")

        if report == "environment":
            data = environmental_yield_series(
                crop_id=crop_id, region_id=region_id, province_id=province_id,
                district_id=district_id, year=year or None,
            )
            headers = [
                "Year (BS)", "Production (tonnes)", "Area (hectares)",
                "Yield (kg/ha)", "Annual rainfall (mm)",
                "Mean temperature (C)", "Mean humidity (%)", "Solar radiation",
            ]
            rows = [[
                item["year"], item["production"], item["area"], item["yield_value"],
                item["rainfall"], item["mean_temperature"], item["mean_humidity"],
                item["solar_radiation"],
            ] for item in data]
        else:
            conditions, params = [], []
            if crop_id is not None and report == "districts":
                conditions.append("p.crop_id=%s")
                params.append(crop_id)
            if year:
                conditions.append("p.agricultural_year=%s")
                params.append(year)
            if region_id is not None:
                conditions.append("d.region_id=%s")
                params.append(region_id)
            if province_id is not None:
                conditions.append("d.province_id=%s")
                params.append(province_id)
            if district_id is not None:
                conditions.append("d.district_id=%s")
                params.append(district_id)
            if report == "crops" and crop_search:
                conditions.append("LOWER(c.crop_name) LIKE LOWER(%s)")
                params.append(f"%{crop_search}%")
            where = " WHERE " + " AND ".join(conditions) if conditions else ""
            if report == "crops":
                data = query_db(f"""
                    SELECT c.crop_name,SUM(p.production_mt) AS total_production,
                           SUM(p.area_ha) AS total_area,
                           CASE WHEN SUM(p.area_ha)>0 THEN SUM(p.production_mt)*1000/SUM(p.area_ha) ELSE NULL END AS weighted_yield
                    FROM productionrecord p JOIN crop c ON c.crop_id=p.crop_id
                    JOIN district d ON d.district_id=p.district_id
                    {where}
                    GROUP BY c.crop_id,c.crop_name ORDER BY total_production DESC
                """, params)
                headers = ["Crop", "Production (tonnes)", "Area (hectares)", "Yield (kg/ha)"]
                rows = [[row["crop_name"], row["total_production"], row["total_area"], row["weighted_yield"]] for row in data]
            else:
                data = query_db(f"""
                    SELECT d.district_name,pr.province_name,r.region_name,
                           COUNT(DISTINCT p.crop_id) AS total_crops,
                           COALESCE(SUM(p.production_mt),0) AS total_production,
                           COALESCE(SUM(p.area_ha),0) AS total_area,
                           CASE WHEN SUM(p.area_ha)>0 THEN SUM(p.production_mt)*1000/SUM(p.area_ha) ELSE NULL END AS weighted_yield
                    FROM district d JOIN province pr ON pr.province_id=d.province_id
                    JOIN ecologicalregion r ON r.region_id=d.region_id
                    LEFT JOIN productionrecord p ON p.district_id=d.district_id
                    {where}
                    GROUP BY d.district_id,d.district_name,pr.province_name,r.region_name
                    ORDER BY total_production DESC,d.district_name
                """, params)
                headers = ["District", "Province", "Ecological region", "Crop count", "Production (tonnes)", "Area (hectares)", "Yield (kg/ha)"]
                rows = [[row["district_name"], row["province_name"], row["region_name"], row["total_crops"], row["total_production"], row["total_area"], row["weighted_yield"]] for row in data]

        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(headers)
        writer.writerows([[csv_cell(value) for value in row] for row in rows])
        filename = f"flora-{report}-{time.strftime('%Y%m%d')}.csv"
        return Response(
            "\ufeff" + output.getvalue(), mimetype="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
                "Cache-Control": "no-store",
            },
        )
    except ValueError as error:
        return jsonify({"status": "error", "message": str(error)}), 400
    except DB_ERRORS as error:
        return api_error(error)


@app.route("/api/prediction/yield")
def predict_yield():
    try:
        crop_id = request.args.get("crop_id", type=int)
        region_id = request.args.get("region_id", type=int)
        province_id = request.args.get("province_id", type=int)
        district_id = request.args.get("district_id", type=int)
        if crop_id is None:
            return jsonify({"status": "error", "message": "Please select a crop."}), 400
        history = environmental_yield_series(
            crop_id=crop_id,
            region_id=region_id,
            province_id=province_id,
            district_id=district_id,
        )
        history = [
            row for row in history
            if row["yield_value"] is not None
            and row["rainfall"] is not None
            and row["mean_temperature"] is not None
        ]
        model = fit_yield_model(history)
        if model is None:
            return jsonify({
                "status": "success",
                "data": history,
                "prediction": None,
                "message": "At least four matched annual production and climate records are required.",
            })

        coefficients, means, scales = model
        recent = history[-3:]
        try:
            raw_rainfall = request.args.get("expected_rainfall", "").strip()
            raw_temperature = request.args.get("expected_temperature", "").strip()
            expected_rainfall = float(raw_rainfall) if raw_rainfall else None
            expected_temperature = float(raw_temperature) if raw_temperature else None
        except ValueError:
            return jsonify({"status": "error", "message": "Expected weather values must be numbers."}), 400
        if expected_rainfall is not None and (not math.isfinite(expected_rainfall) or expected_rainfall < 0):
            return jsonify({"status": "error", "message": "Expected rainfall must be a finite, non-negative number."}), 400
        if expected_temperature is not None and (not math.isfinite(expected_temperature) or not -50 <= expected_temperature <= 60):
            return jsonify({"status": "error", "message": "Expected temperature must be between -50 and 60 °C."}), 400
        expected_rainfall = (
            expected_rainfall
            if expected_rainfall is not None
            else sum(row["rainfall"] for row in recent) / len(recent)
        )
        expected_temperature = (
            expected_temperature
            if expected_temperature is not None
            else sum(row["mean_temperature"] for row in recent) / len(recent)
        )
        next_year = max(row["year_bs"] for row in history) + 1
        features = [
            1.0,
            (next_year - means["year_bs"]) / scales["year_bs"],
            (expected_rainfall - means["rainfall"]) / scales["rainfall"],
            (expected_temperature - means["mean_temperature"]) / scales["mean_temperature"],
        ]
        predicted = max(0.0, sum(a * b for a, b in zip(coefficients, features)))
        latest = history[-1]["yield_value"]
        change = ((predicted - latest) / latest * 100) if latest else None
        next_label = f"{next_year}/{str((next_year + 1) % 100).zfill(2)}"
        prediction = {
            "year": next_label,
            "yield": round(predicted, 2),
            "latest_yield": round(latest, 2),
            "change_percent": round(change, 2) if change is not None else None,
            "expected_rainfall": round(expected_rainfall, 2),
            "expected_temperature": round(expected_temperature, 2),
            "trend": "Increasing" if predicted > latest else ("Decreasing" if predicted < latest else "Stable"),
        }
        history_for_chart = [{
            **row,
            "yield": row["yield_value"],
        } for row in history]
        return jsonify({
            "status": "success",
            "data": history_for_chart,
            "prediction": prediction,
            "message": (
                "Basic regression using annual yield, rainfall, and mean temperature. "
                "Future climate defaults to the average of the latest three matched years."
            ),
        })
    except DB_ERRORS as error:
        return api_error(error)

# Climate source rows are monthly. Annual rainfall is SUM(monthly rainfall);
# annual temperature/humidity/solar radiation are averages of monthly observations.
@app.route("/api/climate/summary")
def climate_summary():
    try:
        data = query_db("""
            SELECT COUNT(*) AS total_records,
                   COUNT(DISTINCT district_id) AS total_districts,
                   COUNT(DISTINCT year_ad) AS total_years,
                   MIN(year_ad) AS first_year, MAX(year_ad) AS latest_year,
                   AVG(total_rainfall) AS average_rainfall,
                   AVG(mean_temp) AS average_temperature,
                   AVG(mean_humidity) AS average_humidity,
                   AVG(total_solar_rad) AS average_solar_radiation
            FROM climaterecord
        """, one=True)
        return jsonify({"status": "success", "data": data})
    except DB_ERRORS as error:
        return api_error(error)

@app.route("/api/climate/trends")
def climate_trends():
    try:
        data = query_db("""
            SELECT year_ad AS climate_year,
                   AVG(annual_rainfall) AS average_rainfall,
                   AVG(average_temperature) AS average_temperature,
                   AVG(average_humidity) AS average_humidity,
                   AVG(average_solar_radiation) AS average_solar_radiation,
                   SUM(month_count) AS total_records
            FROM (
                SELECT district_id,year_ad,
                       SUM(total_rainfall) AS annual_rainfall,
                       AVG(mean_temp) AS average_temperature,
                       AVG(mean_humidity) AS average_humidity,
                       AVG(total_solar_rad) AS average_solar_radiation,
                       COUNT(*) AS month_count
                FROM climaterecord
                GROUP BY district_id,year_ad
            ) annual
            GROUP BY year_ad ORDER BY year_ad
        """)
        return jsonify({"status": "success", "data": data})
    except DB_ERRORS as error:
        return api_error(error)

@app.route("/api/climate/regions")
def climate_regions():
    try:
        data = query_db("""
            SELECT r.region_id,r.region_name,
                   COUNT(DISTINCT annual.district_id) AS total_districts,
                   SUM(annual.month_count) AS total_records,
                   AVG(annual.annual_rainfall) AS average_rainfall,
                   AVG(annual.average_temperature) AS average_temperature,
                   AVG(annual.average_humidity) AS average_humidity,
                   AVG(annual.average_solar_radiation) AS average_solar_radiation
            FROM ecologicalregion r
            LEFT JOIN district d ON d.region_id=r.region_id
            LEFT JOIN (
                SELECT district_id,year_bs,
                       SUM(total_rainfall) AS annual_rainfall,
                       AVG(mean_temp) AS average_temperature,
                       AVG(mean_humidity) AS average_humidity,
                       AVG(total_solar_rad) AS average_solar_radiation,
                       COUNT(*) AS month_count
                FROM climaterecord GROUP BY district_id,year_bs
            ) annual ON annual.district_id=d.district_id
            GROUP BY r.region_id,r.region_name ORDER BY r.region_id
        """)
        return jsonify({"status": "success", "data": data})
    except DB_ERRORS as error:
        return api_error(error)

@app.route("/api/meta")
def meta():
    return jsonify({"status":"success","data":{
        "production_unit":"metric tonnes","area_unit":"hectares",
        "yield_unit":"kg/hectare","climate_note":"Climate observations are monthly; annual rainfall is summed and annual temperature is averaged. Bara has no climate records in the supplied dataset.",
        "season_note":"The production table does not contain a season field, so seasonal comparisons are not available from this dataset."
    }})


# Administrator access and data maintenance
ADMIN_ENTITIES = {
    "crops": {
        "table": "crop", "id": "crop_id", "label": "Crop",
        "fields": [("crop_name", "Crop name", "text", True)],
        "text_fields": {"crop_name": 50},
    },
    "provinces": {
        "table": "province", "id": "province_id", "label": "Province",
        "fields": [("province_name", "Province name", "text", True)],
        "text_fields": {"province_name": 50},
    },
    "regions": {
        "table": "ecologicalregion", "id": "region_id", "label": "Ecological region",
        "fields": [("region_name", "Region name", "text", True)],
        "text_fields": {"region_name": 20},
    },
    "districts": {
        "table": "district", "id": "district_id", "label": "District",
        "fields": [
            ("district_name", "District name", "text", True),
            ("region_id", "Ecological region", "region", True),
            ("province_id", "Province", "province", True),
        ],
        "text_fields": {"district_name": 50},
    },
    "production": {
        "table": "productionrecord", "id": "production_id", "label": "Production record",
        "fields": [
            ("district_id", "District", "district", True),
            ("crop_id", "Crop", "crop", True),
            ("agricultural_year", "Agricultural year (BS)", "year", True),
            ("area_ha", "Area (hectares)", "nonnegative", True),
            ("production_mt", "Production (tonnes)", "nonnegative", True),
            ("reported_yield_mt_ha", "Reported yield (tonnes/hectare)", "optional_nonnegative", False),
        ],
        "text_fields": {"agricultural_year": 10},
    },
    "climate": {
        "table": "climaterecord", "id": "climate_id", "label": "Climate record",
        "fields": [
            ("district_id", "District", "district", True),
            ("year_bs", "Year (BS)", "integer", True),
            ("year_ad", "Year (AD)", "optional_integer", False),
            ("month", "Month (1–12)", "month", True),
            ("mean_temp", "Mean temperature (°C)", "optional_number", False),
            ("max_temp", "Maximum temperature (°C)", "optional_number", False),
            ("min_temp", "Minimum temperature (°C)", "optional_number", False),
            ("total_rainfall", "Rainfall (mm)", "optional_nonnegative", False),
            ("mean_humidity", "Humidity (%)", "optional_percentage", False),
            ("total_solar_rad", "Solar radiation", "optional_nonnegative", False),
        ],
        "text_fields": {},
    },
}


def csrf_value():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


def verify_csrf():
    supplied = request.headers.get("X-CSRF-Token") or request.form.get("csrf_token", "")
    expected = session.get("csrf_token", "")
    return bool(expected and supplied and hmac.compare_digest(expected, supplied))


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("admin_id"):
            if request.path.startswith("/api/"):
                return jsonify({"status": "error", "message": "Administrator login required."}), 401
            return redirect(url_for("admin_login", next=request.path))
        return view(*args, **kwargs)
    return wrapped


@app.route("/admin", methods=["GET", "POST"])
@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if session.get("admin_id"):
        return redirect(url_for("admin_dashboard"))
    error = None
    token = csrf_value()
    if request.method == "POST":
        if not verify_csrf():
            error = "Your session expired. Refresh the page and try again."
        else:
            username = request.form.get("username", "").strip()[:50]
            password = request.form.get("password", "")
            try:
                admin = query_db(
                    "SELECT admin_id,username,password_hash FROM administrator WHERE username=%s",
                    [username], one=True,
                )
                if admin and check_password_hash(admin["password_hash"], password):
                    session.clear()
                    session["admin_id"] = admin["admin_id"]
                    session["admin_username"] = admin["username"]
                    csrf_value()
                    destination = request.args.get("next", "")
                    if not destination.startswith("/") or destination.startswith("//"):
                        destination = url_for("admin_dashboard")
                    return redirect(destination)
                error = "The username or password was not recognized."
            except DB_ERRORS:
                app.logger.exception("Administrator login could not reach the database")
                error = "The database is unavailable. Start the app again and retry."
    return render_template("portal.html", mode="admin_login", error=error, csrf_token=token)


@app.route("/admin/recovery", methods=["GET", "POST"])
def admin_recovery():
    error = None
    success = None
    token = csrf_value()
    reset_token = os.getenv("ADMIN_RESET_TOKEN", "")
    if request.method == "POST":
        if not verify_csrf():
            error = "Your session expired. Refresh the page and try again."
        elif not reset_token:
            error = "Password recovery is not enabled. Configure ADMIN_RESET_TOKEN or use the reset-admin-password command."
        elif not hmac.compare_digest(request.form.get("reset_token", ""), reset_token):
            error = "The recovery token was not recognized."
        else:
            username = request.form.get("username", "").strip()[:50]
            password = request.form.get("new_password", "")
            confirm = request.form.get("confirm_password", "")
            if len(password) < 12:
                error = "Use a new password with at least 12 characters."
            elif password != confirm:
                error = "The new passwords do not match."
            else:
                try:
                    row = query_db(
                        "SELECT admin_id FROM administrator WHERE username=%s",
                        [username], one=True,
                    )
                    if not row:
                        error = "The administrator account was not found."
                    else:
                        execute_db(
                            "UPDATE administrator SET password_hash=%s WHERE admin_id=%s",
                            [generate_password_hash(password), row["admin_id"]],
                        )
                        success = "Password updated. You can now sign in."
                except DB_ERRORS:
                    app.logger.exception("Administrator password recovery failed")
                    error = "The database is unavailable. Please retry."
    return render_template(
        "portal.html", mode="admin_recovery", error=error,
        success=success, csrf_token=token, recovery_enabled=bool(reset_token),
    )


@app.route("/admin/dashboard")
@admin_required
def admin_dashboard():
    return render_template(
        "admin.html", admin_username=session.get("admin_username", "Administrator"),
        csrf_token=csrf_value(),
    )


@app.post("/admin/logout")
@admin_required
def admin_logout():
    if not verify_csrf():
        return "Invalid session token. Refresh and try again.", 400
    session.clear()
    return redirect(url_for("admin_login"))


@app.cli.command("create-admin")
@click.option("--username", prompt=True, help="Administrator username")
def create_admin_command(username):
    """Create an administrator account without storing a plain-text password."""
    username = username.strip()[:50]
    password = click.prompt("Password (at least 12 characters)", hide_input=True, confirmation_prompt=True)
    if not username or len(password) < 12:
        raise click.ClickException("Provide a username and a password with at least 12 characters.")
    try:
        execute_db(
            "INSERT INTO administrator (username,password_hash) VALUES (%s,%s)",
            [username, generate_password_hash(password)],
        )
    except DB_ERRORS as error:
        raise click.ClickException(f"Could not create administrator: {error}") from error
    click.echo(f"Administrator '{username}' created.")


@app.cli.command("reset-admin-password")
@click.option("--username", prompt=True, help="Administrator username")
def reset_admin_password_command(username):
    """Reset a local administrator password from the project terminal."""
    username = username.strip()[:50]
    password = click.prompt("New password (at least 12 characters)", hide_input=True, confirmation_prompt=True)
    if len(password) < 12:
        raise click.ClickException("Use a password with at least 12 characters.")
    try:
        result = execute_db(
            "UPDATE administrator SET password_hash=%s WHERE username=%s",
            [generate_password_hash(password), username],
        )
        if not result["rowcount"]:
            raise click.ClickException(f"Administrator '{username}' was not found.")
    except DB_ERRORS as error:
        raise click.ClickException(f"Could not reset password: {error}") from error
    click.echo(f"Password reset for '{username}'.")


def admin_field_specs(entity):
    return ADMIN_ENTITIES[entity]


@app.get("/api/admin/schema")
@admin_required
def admin_schema():
    return jsonify({
        "status": "success",
        "entities": {
            key: {"label": value["label"], "id": value["id"],
                  "fields": [{"name": name, "label": label, "type": kind, "required": required}
                             for name, label, kind, required in value["fields"]]}
            for key, value in ADMIN_ENTITIES.items()
        },
    })


@app.get("/api/admin/options")
@admin_required
def admin_options():
    try:
        return jsonify({
            "status": "success",
            "crops": query_db("SELECT crop_id AS id,crop_name AS label FROM crop ORDER BY crop_name"),
            "regions": query_db("SELECT region_id AS id,region_name AS label FROM ecologicalregion ORDER BY region_name"),
            "provinces": query_db("SELECT province_id AS id,province_name AS label FROM province ORDER BY province_name"),
            "districts": query_db("SELECT district_id AS id,district_name AS label FROM district ORDER BY district_name"),
        })
    except DB_ERRORS as error:
        return api_error(error)


def validate_admin_payload(entity, payload):
    if not isinstance(payload, dict):
        raise ValueError("Send the record as a JSON object.")
    spec = admin_field_specs(entity)
    result = {}
    for name, label, kind, required in spec["fields"]:
        value = payload.get(name)
        if value is None or (isinstance(value, str) and not value.strip()):
            if required:
                raise ValueError(f"{label} is required.")
            result[name] = None
            continue
        if kind == "text":
            value = str(value).strip()
            if len(value) > spec["text_fields"][name]:
                raise ValueError(f"{label} must be {spec['text_fields'][name]} characters or fewer.")
        elif kind == "year":
            value = str(value).strip()
            if not re.fullmatch(r"\d{4}/\d{2,4}", value):
                raise ValueError("Agricultural year should look like 2081/82.")
        elif kind in {"integer", "optional_integer", "month", "region", "province", "district", "crop"}:
            try:
                value = int(value)
            except (TypeError, ValueError):
                raise ValueError(f"{label} must be a whole number.")
            if kind == "integer" and value <= 0:
                raise ValueError(f"{label} must be a positive whole number.")
            if kind == "optional_integer" and value < 0:
                raise ValueError(f"{label} cannot be negative.")
            if kind == "month" and not 1 <= value <= 12:
                raise ValueError("Month must be from 1 to 12.")
            if kind in {"region", "province", "district", "crop"} and value <= 0:
                raise ValueError(f"Select a valid {label.lower()}.")
        elif kind in {"nonnegative", "optional_nonnegative", "optional_number", "optional_percentage"}:
            try:
                value = float(value)
            except (TypeError, ValueError):
                raise ValueError(f"{label} must be a number.")
            if not math.isfinite(value):
                raise ValueError(f"{label} must be a finite number.")
            if not (-100 <= value <= 100 if kind == "optional_percentage" else value >= 0 if kind in {"nonnegative", "optional_nonnegative"} else True):
                raise ValueError(f"{label} is outside the allowed range.")
            if name in {"mean_temp", "max_temp", "min_temp"} and not -80 <= value <= 65:
                raise ValueError(f"{label} must be between -80 and 65 °C.")
            if name == "mean_humidity" and not 0 <= value <= 100:
                raise ValueError("Humidity must be between 0 and 100 percent.")
            if abs(value) > 1e12:
                raise ValueError(f"{label} is too large.")
        result[name] = value
    if entity == "climate":
        if result.get("min_temp") is not None and result.get("max_temp") is not None and result["min_temp"] > result["max_temp"]:
            raise ValueError("Minimum temperature cannot be greater than maximum temperature.")
        if result.get("mean_temp") is not None and result.get("min_temp") is not None and result["mean_temp"] < result["min_temp"]:
            raise ValueError("Mean temperature cannot be below minimum temperature.")
        if result.get("mean_temp") is not None and result.get("max_temp") is not None and result["mean_temp"] > result["max_temp"]:
            raise ValueError("Mean temperature cannot be above maximum temperature.")
    return result


def validate_admin_uniqueness(entity, values, record_id=None):
    spec = admin_field_specs(entity)
    unique_fields = {
        "production": ("district_id", "crop_id", "agricultural_year"),
        "climate": ("district_id", "year_bs", "month"),
    }.get(entity)
    if not unique_fields:
        return
    clauses = [f"{field}=%s" for field in unique_fields]
    params = [values[field] for field in unique_fields]
    if record_id is not None:
        clauses.append(f"{spec['id']}<>%s")
        params.append(record_id)
    duplicate = query_db(
        f"SELECT {spec['id']} FROM {spec['table']} WHERE " + " AND ".join(clauses) + " LIMIT 1",
        params, one=True,
    )
    if duplicate:
        raise ValueError("A record already exists for this crop, district and year." if entity == "production" else "A climate record already exists for this district, month and year.")


def validate_admin_references(entity, values):
    reference_fields = {
        "region_id": ("ecologicalregion", "region_id"),
        "province_id": ("province", "province_id"),
        "district_id": ("district", "district_id"),
        "crop_id": ("crop", "crop_id"),
    }
    for field, (table, identifier) in reference_fields.items():
        if field in values and values[field] is not None:
            row = query_db(f"SELECT {identifier} FROM {table} WHERE {identifier}=%s", [values[field]], one=True)
            if not row:
                raise ValueError(f"The selected {field.replace('_id', '')} does not exist.")


@app.route("/api/admin/<entity>", methods=["GET", "POST"])
@admin_required
def admin_collection(entity):
    if entity not in ADMIN_ENTITIES:
        return jsonify({"status": "error", "message": "Unknown data type."}), 404
    if request.method == "POST" and not verify_csrf():
        return jsonify({"status": "error", "message": "Session expired. Refresh the page."}), 400
    spec = admin_field_specs(entity)
    table, id_column = spec["table"], spec["id"]
    try:
        if request.method == "GET":
            limit = min(max(request.args.get("limit", 200, type=int) or 200, 1), 1000)
            offset = max(request.args.get("offset", 0, type=int) or 0, 0)
            query = request.args.get("q", "").strip()[:80]
            where, params = "", []
            searchable = [field for field, _, kind, _ in spec["fields"] if kind == "text" or kind == "year"]
            if query and searchable:
                where = " WHERE " + " OR ".join(f"CAST({field} AS CHAR) LIKE %s" for field in searchable)
                params.extend([f"%{query}%"] * len(searchable))
            rows = query_db(
                f"SELECT * FROM {table}{where} ORDER BY {id_column} DESC LIMIT %s OFFSET %s",
                params + [limit, offset],
            )
            count = query_db(f"SELECT COUNT(*) AS total FROM {table}{where}", params, one=True)
            return jsonify({"status": "success", "data": rows, "total": count["total"]})
        values = validate_admin_payload(entity, request.get_json(silent=True))
        validate_admin_references(entity, values)
        validate_admin_uniqueness(entity, values)
        names = list(values)
        placeholders = ",".join(["%s"] * len(names))
        result = execute_db(
            f"INSERT INTO {table} ({','.join(names)}) VALUES ({placeholders})",
            [values[name] for name in names],
        )
        return jsonify({"status": "success", "id": result["lastrowid"], "message": "Record added."}), 201
    except ValueError as error:
        return jsonify({"status": "error", "message": str(error)}), 400
    except DB_ERRORS as error:
        if getattr(error, "errno", None) == 1062 or "UNIQUE constraint failed" in str(error):
            return jsonify({"status": "error", "message": "A record with that unique name already exists."}), 409
        return api_error(error)


@app.route("/api/admin/<entity>/<int:record_id>", methods=["PUT", "DELETE"])
@admin_required
def admin_record(entity, record_id):
    if entity not in ADMIN_ENTITIES:
        return jsonify({"status": "error", "message": "Unknown data type."}), 404
    if not verify_csrf():
        return jsonify({"status": "error", "message": "Session expired. Refresh the page."}), 400
    spec = admin_field_specs(entity)
    table, id_column = spec["table"], spec["id"]
    try:
        if request.method == "DELETE":
            result = execute_db(f"DELETE FROM {table} WHERE {id_column}=%s", [record_id])
            if not result["rowcount"]:
                return jsonify({"status": "error", "message": "Record not found."}), 404
            return jsonify({"status": "success", "message": "Record deleted."})
        values = validate_admin_payload(entity, request.get_json(silent=True))
        validate_admin_references(entity, values)
        validate_admin_uniqueness(entity, values, record_id)
        assignments = ",".join(f"{name}=%s" for name in values)
        result = execute_db(
            f"UPDATE {table} SET {assignments} WHERE {id_column}=%s",
            [*values.values(), record_id],
        )
        return jsonify({"status": "success", "message": "Record updated.", "rowcount": result["rowcount"]})
    except ValueError as error:
        return jsonify({"status": "error", "message": str(error)}), 400
    except DB_ERRORS as error:
        message = str(error)
        if (getattr(error, "errno", None) == 1451
                or "FOREIGN KEY constraint failed" in message
                or "province is used by a district" in message):
            return jsonify({"status": "error", "message": "This record is still used by related production or climate records. Remove those related records first."}), 409
        if getattr(error, "errno", None) == 1062 or "UNIQUE constraint failed" in message:
            return jsonify({"status": "error", "message": "A record with that unique name already exists."}), 409
        return api_error(error)

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.getenv("PORT","5000")), debug=False)
