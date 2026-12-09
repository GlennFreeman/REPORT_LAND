import datetime
import pathlib
import zoneinfo
from datetime import tzinfo
from pathlib import Path
from typing import Final, final

import ibis
from ibis import _
from ibis.backends import BaseBackend
from ibis.expr.api import Table
from ibis.expr.types.groupby import GroupedTable
from msgspec import Struct


@final
class _Constants(Struct, frozen=True, kw_only=True):
    FILE_NAME: Final[str] = pathlib.Path(__file__).name
    DIRECTORY: Final[Path] = pathlib.Path(__file__).parent
    TIMEZONE: Final[tzinfo] = (
        datetime.datetime.now().astimezone().tzinfo
        or zoneinfo.ZoneInfo("America/New_York")
    )
    START_TIME: Final[str] = datetime.datetime.now(TIMEZONE).strftime(
        "📆 %Y／%m／%d ⋯ ⏰ %H：%M：%S"
    )
    LOG_FILE: Final[Path] = DIRECTORY / "_0_LOGS" / f"🗐{START_TIME}.log"
    INPUT_DIR: Final[Path] = DIRECTORY / "_1_INPUTS"
    OUTPUT_DIR: Final[Path] = DIRECTORY / "_2_OUTPUTS"

    CLINICAL: Final[frozenset[str]] = frozenset(
        (
            "NURSING SERVICES",
            "SE JOB DEVELOPMENT",
            "TELEHEALTH INDIVIDUAL PSYCHOTHERAPY",
            "INDEPENDENT RESIDENTIAL SERVICE",
            "TELEHEALTH C&A EVALUATION & MANAGEMENT",
            "CASE MANAGEMENT COLLATERAL",
            "EVALUATION & MANAGEMENT",
            "PSR INDIVIDUAL",
            "IDD COMMUNITY ACCESS INDIVIDUAL SERVICE",
            "APRN E&M",
            "MEDICATION ADMINISTRATION",
            "MH GROUP TRAINING",
            "CASE MANAGEMENT",
            "INDIVIDUAL PSYCHOTHERAPY",
            "NURSING ASSESSMENT & HEALTH SERVICE",
            "IDD COMMUNITY ACCESS GROUP",
            "SE JOB PLACEMENT",
            "TELEHEALTH EVALUATION & MANAGEMENT",
            "ADDICTIVE DISEASE",
        )
    )

    @final
    def __post_init__(self):
        self.LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        self.INPUT_DIR.mkdir(parents=True, exist_ok=True)
        self.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    @final
    def __repr__(self) -> str:
        return f"<_Constants file='{self.FILE_NAME}' start='{self.START_TIME}'>"

    @final
    def __str__(self) -> str:
        return self.__repr__()


CONST: Final[_Constants] = _Constants()


def most_recent_file(dir: Path, stem: str | Path | None = None) -> Path:
    match stem:
        case str():
            return max(
                dir.glob(f"*{stem}*"),
                key=lambda x: x.stat().st_mtime_ns,
            )
        case Path():
            return max(
                dir.glob(f"*{stem.stem}*"),
                key=lambda x: x.stat().st_mtime_ns,
            )
        case _:
            return max(
                (f for f in dir.iterdir() if f.is_file()),
                key=lambda x: x.stat().st_mtime_ns,
            )


def initialize_ibis() -> BaseBackend:
    ibis.options.interactive = True
    ibis.options.verbose = False
    return ibis.duckdb.connect()


def load_files_into_table(con: BaseBackend, file: Path) -> Table:
    t: Table = (
        con.read_csv(file, encoding="utf-16")
        .drop("Last 6 Months")
        .rename(
            visit_number="Visit Number",
            appointment="Appointment Type",
            appointment_date="Appointment Start Date",
        )
    )
    return t


def build_appointments_list(table: Table) -> None:
    table: Table = table.drop("appointment_date", "visit_number")
    data: str = "\n".join([*x for x in table.distinct().to_polars().iter_rows()])
    (CONST.OUTPUT_DIR / "appointments.txt").write_text(data)


def split_table_into_categories(table) -> GroupedTable:
    t: Table = table.mutate(
        department=ibis.ifelse(_.appointment.isin(CONST.CLINICAL), "Clinical", "")
    )

    t_group: GroupedTable = t.group_by("appointment")

    return t_group


def main() -> None:
    con: BaseBackend = initialize_ibis()
    file: Path = most_recent_file(CONST.INPUT_DIR)
    table: Table = load_files_into_table(con, file)
    print(table)
    try:
        build_appointments_list(table)
    except OSError as e:
        print(e)
    categories: GroupedTable = split_table_into_categories(table)
    print(categories)


if __name__ == "__main__":
    main()
