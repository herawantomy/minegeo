"""Database (stage A): read collar, survey and assay tables straight from a database (DuckDB, SQLite, Access or
ODBC, read-only), and make import-ready files for a drillhole database - profile its schema and code lists, write
Excel import templates from the profile, export MineGeo tables through a mapping, and check files against the
profile. MineGeo never writes to the database itself.
"""

from minegeo.database.check import CheckResult, check_file, check_table
from minegeo.database.export import export_file, export_table, load_mapping
from minegeo.database.profile import build_profile, load_profile, profile_from_catalog, save_profile
from minegeo.database.source import (
    Source,
    check_select,
    load_source,
    read_source,
    source_from_dict,
    write_source_tables,
)
from minegeo.database.template import template_columns, write_import_template

__all__ = ["CheckResult", "Source", "build_profile", "check_file", "check_select", "check_table", "export_file",
           "export_table", "load_mapping", "load_profile", "load_source", "profile_from_catalog", "read_source",
           "save_profile", "source_from_dict", "template_columns", "write_import_template",
           "write_source_tables"]
