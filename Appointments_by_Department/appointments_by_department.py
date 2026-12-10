import pathlib
import zoneinfo
from collections.abc import Iterable
from datetime import date, datetime, timedelta, tzinfo
from pathlib import Path
from typing import Final, final

import ibis
from ibis import _
from ibis.backends import BaseBackend
from ibis.expr.api import Table
from msgspec import Struct
from polars import DataFrame
from xlsxwriter import Workbook
from xlsxwriter.format import Format
from xlsxwriter.worksheet import Worksheet


@final
class _Constants(Struct, frozen=True, kw_only=True):
    FILE_NAME: Final[str] = pathlib.Path(__file__).name
    DIRECTORY: Final[Path] = pathlib.Path(__file__).parent
    TIMEZONE: Final[tzinfo] = datetime.now().astimezone().tzinfo or zoneinfo.ZoneInfo(
        "America/New_York"
    )
    START_TIME: Final[str] = datetime.now(TIMEZONE).strftime(
        "📆 %Y／%m／%d ⋯ ⏰ %H：%M：%S"
    )
    LOG_FILE: Final[Path] = DIRECTORY / "_0_LOGS" / f"🗐{START_TIME}.log"
    INPUT_DIR: Final[Path] = DIRECTORY / "_1_INPUTS"
    OUTPUT_DIR: Final[Path] = DIRECTORY / "_2_OUTPUTS"

    DEPARTMENTS: frozendict[str, Iterable[str]] = frozendict(
        {
            "PSYCHIATRY": (
                "TELEHEALTH C&A EVALUATION & MANAGEMENT",
                "EVALUATION & MANAGEMENT",
                "TELEHEALTH EVALUATION & MANAGEMENT",
                "APRN E&M",
            ),
            "THERAPY": (
                "TELEHEALTH INDIVIDUAL PSYCHOTHERAPY",
                "INDIVIDUAL PSYCHOTHERAPY",
            ),
            "ASSESSMENTS": (
                "INITIAL ADULT BHA",
                "ADULT BHA AFTER-CARE INTAKE",
                "ADULT BHA RE-ASSESSMENT",
                "C&A BHA",
                "ADULT BHA, INITIAL SERVICE PLAN",
                "INITIAL C&A BHA",
                "TELEHEALTH ADULT BHA INTAKE",
                "ADULT BHA",
                "INITIAL SERVICE PLAN",
                "TELEHEALTH SERVICE PLAN",
                "SERVICE PLAN DEVELOPMENT",
                "ADDICTIVE DISEASE, INITIAL SERVICE PLAN",
            ),
            "NURSING": (
                "NURSING SERVICES",
                "NURSING ASSESSMENT & HEALTH SERVICE",
                "MEDICATION ADMINISTRATION",
            ),
            "PSR GROUP": ("MH GROUP TRAINING",),
            "ADDICTIVE DISEASES": (
                "ADDICTIVE DISEASE",
                "ADDICTIVE DISEASE, INITIAL SERVICE PLAN",
            ),
            "CASE MANGEMENT": (
                "CASE MANAGEMENT",
                "PSR INDIVIDUAL",
                "CASE MANAGEMENT COLLATERAL",
            ),
            "RESIDENTIAL": ("INDEPENDENT RESIDENTIAL SERVICE",),
            "SUPPORTIVE EMPLOYMENT": (
                "SE JOB PLACEMENT",
                "SE JOB DEVELOPMENT",
            ),
            "IDD": (
                "IDD COMMUNITY ACCESS GROUP",
                "IDD COMMUNITY ACCESS INDIVIDUAL SERVICE",
                "IDD HOST HOME",
            ),
        }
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
    ibis.options.repr.interactive.max_rows = 50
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


def split_table_into_departments(table) -> list[DataFrame]:
    table: Table = table.mutate(department=ibis.null().cast("string"))
    for department, department_appointments in CONST.DEPARTMENTS.items():
        table: Table = table.mutate(
            department=ibis.cases(
                (_.appointment.isin(department_appointments), department),
                else_=_.department,
            )
        )

    order_map: dict[str, int] = {
        dept: idx for idx, dept in enumerate(CONST.DEPARTMENTS)
    }

    sorted_table: Table = table.order_by(
        _.department.substitute(order_map, else_=len(order_map))
    )

    df: DataFrame = sorted_table.to_polars()

    return df.partition_by("department")


def get_file_date(file: Path) -> date:
    creation_time: datetime = datetime.fromtimestamp(file.stat().st_birthtime)
    return creation_time.date()


def generate_report(categories: list[DataFrame]) -> None:
    wb: Workbook = Workbook(
        CONST.OUTPUT_DIR / f"{CONST.START_TIME} Clients Scheduled per Department.xlsx"
    )
    try:
        header_format: Format = wb.add_format()
        header_format.set_bold()
        header_format.set_align("center")
        header_format.set_align("vcenter")
        header_format.set_font_size(18)

        subheader_format: Format = wb.add_format()
        subheader_format.set_bold()
        subheader_format.set_align("center")
        subheader_format.set_align("vcenter")

        date_format: Format = wb.add_format()
        date_format.set_num_format("yyyy/mm/dd")

        summary_sheet: Worksheet = wb.add_worksheet("Summary")
        summary_sheet.merge_range(
            0, 0, 0, 1, "Clients Scheduled per Department", header_format
        )
        end_date: date = get_file_date(most_recent_file(CONST.INPUT_DIR))
        start_date: date = end_date - timedelta(days=180)
        summary_sheet.merge_range(
            1,
            0,
            1,
            1,
            f"Date range: {start_date:%d/%m/%Y} through {end_date:%d/%m/%Y}",
            subheader_format,
        )

        data: list[list[str | int]] = []
        for df in categories:
            data_row: list[str | int] = []
            department: str = df.item(0, "department")
            department: str = department if department else "Uncategorized"
            data_row.append(department)
            data_row.append(df.height)
            data.append(data_row)

            # df_sheet: Worksheet = wb.add_worksheet(department)
            # df_sheet.add_table(
            #     0,
            #     0,
            #     df.height,
            #     df.width - 2,
            #     options={
            #         "data": list(df.drop("department").iter_rows()),
            #         "columns": [
            #             {"header": "Visit Number"},
            #             {"header": "Appointment Type"},
            #             {"header": "Appointment Date", "format": date_format},
            #         ],
            #     },
            # )
            # df_sheet.autofit()

        total: int = sum([x[-1] for x in data if isinstance(x[-1], int)])

        summary_sheet.add_table(
            1,
            0,
            len(categories) + 2,
            1,
            options={
                "columns": [
                    {
                        "header": "Department",
                        "total_string": "Total Booked Appointments",
                    },
                    {"header": "Appointments Booked", "total_string": f"{total}"},
                ],
                "data": data,
                "total_row": True,
            },
        )

        summary_sheet.autofit()
    finally:
        wb.close()


def main() -> None:
    con: BaseBackend = initialize_ibis()
    file: Path = most_recent_file(CONST.INPUT_DIR)
    table: Table = load_files_into_table(con, file)
    try:
        build_appointments_list(table)
    except OSError as e:
        print(e)
    categories: list[DataFrame] = split_table_into_departments(table)
    generate_report(categories)


if __name__ == "__main__":
    main()
