import collections
import datetime
import itertools
import os
import pathlib
import pickle
import time
import zoneinfo
from collections import Counter
from collections.abc import Iterator
from datetime import tzinfo
from pathlib import Path
from typing import Final, final

import ibis
import xlsxwriter
from dotenv import load_dotenv
from ibis.backends import BaseBackend
from ibis.expr.api import Table
from msgspec import Struct
from opencage.geocoder import OpenCageGeocode, RateLimitExceededError
from xlsxwriter import Workbook
from xlsxwriter.format import Format
from xlsxwriter.worksheet import Worksheet

load_dotenv()
ibis.options.interactive = True
con: BaseBackend = ibis.duckdb.connect()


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
    PICKLE_FILE: Final[Path] = INPUT_DIR / "data.pkl"

    OPEN_CAGE_GEOCODE_CYCLE: Final[Iterator[OpenCageGeocode]] = itertools.cycle(
        [
            OpenCageGeocode(os.environ["OPEN_CAGE_API_KEY_1"]),
            OpenCageGeocode(os.environ["OPEN_CAGE_API_KEY_2"]),
            OpenCageGeocode(os.environ["OPEN_CAGE_API_KEY_3"]),
        ]
    )

    # Terminal ANSI codes
    CYAN: Final[str] = "\033[36m"
    GREEN: Final[str] = "\033[32m"
    YELLOW: Final[str] = "\033[33m"
    RED: Final[str] = "\033[31m"
    RESET: Final[str] = "\033[0m"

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


def load_pickle() -> tuple[set[str], dict[str, str], Counter[str]]:
    if CONST.PICKLE_FILE.exists():
        with CONST.PICKLE_FILE.open("rb") as file:
            return pickle.load(file)
    else:
        return (set(), {}, collections.Counter())


def save_pickle(PATIENT_CACHE, LOCATION_CACHE, COUNTY_COUNTER) -> None:
    with CONST.PICKLE_FILE.open("wb") as file:
        pickle.dump((PATIENT_CACHE, LOCATION_CACHE, COUNTY_COUNTER), file)


def output_results(county_count: Counter) -> None:
    total: int = county_count.total()
    wb: Workbook = xlsxwriter.Workbook(
        CONST.OUTPUT_DIR / (CONST.START_TIME + " Patients by County.xlsx")
    )

    header_format: Format = wb.add_format(
        {
            "font_size": 32,
            "bold": 1,
            "border": 1,
            "align": "center",
            "valign": "vcenter",
        }
    )

    percentage_format: Format = wb.add_format({"num_format": "0.00%"})

    ws: Worksheet = wb.add_worksheet("Summary")
    ws.merge_range(0, 0, 0, 2, "Patients By County", header_format)
    ws.write(1, 0, "County")
    ws.write(1, 1, "Number of Patients")
    ws.write(1, 2, "Percentage of Patients")

    for row, (county, count) in enumerate(county_count.items(), 2):
        ws.write(row, 0, county)
        ws.write(row, 1, count)
        ws.write(row, 2, count / total, percentage_format)

    ws.autofit()
    wb.close()


def build_query(patient: Iterator) -> str:
    address: list[str] = list(patient)
    query: list[str] = [address[1].strip()]
    if address[2].strip() not in (0, "NULL", "0", None):
        query.append(address[2].strip())
    if address[3].strip() not in (0, "NULL", "0", None):
        query.append(address[3].strip())
    if address[4].strip() not in (0, "NULL", "0", "", None):
        query.append(address[4].strip())
    return ", ".join(query).title()


def count_patient_counties(
    PATIENT_CACHE, LOCATION_CACHE, COUNTY_COUNTER, patients: Iterator
):
    for i, patient in enumerate(patients, 1):
        if "".join(patient) in PATIENT_CACHE:
            print(
                f"{CONST.CYAN}{i:04}| {CONST.RED}{patient[0]: <4}{CONST.RESET} already processed."
            )
            continue
        try:
            open_cage_query: str = build_query(patient)
            if open_cage_query not in LOCATION_CACHE:
                # rate limit is 1s, split amongst 3 keys = 0.33s, .04 added as a buffer
                time.sleep(0.37)
                print(
                    f"{CONST.CYAN}{i:04}|{CONST.RESET} {open_cage_query: <60}\t",
                    end="",
                    flush=True,
                )
                result: dict = next(
                    CONST.OPEN_CAGE_GEOCODE_CYCLE
                ).geocode(
                    open_cage_query,
                    bounds="-125.46387,24.92629,-66.44531,49.15297",  # rough box containing usa (no alaska or hawaii)
                    countrycode="us",
                    language="en",
                    no_annotations=1,
                    proximity="33.719065,-84.771100",  # geolocation of dops)
                )

                try:
                    county: str = (
                        result[0]["components"]["county"]
                        .title()
                        .replace("County", "")
                        .strip()
                    )
                except IndexError:
                    county: str = "Unknown"

                COUNTY_COUNTER[county] += 1
                LOCATION_CACHE[open_cage_query] = county
                PATIENT_CACHE.add("".join(patient))

                print(f"{CONST.GREEN}{county: <12}{CONST.RESET}")

                if "https://opencagedata.com/pricing" in result:
                    break

            else:
                county: str = LOCATION_CACHE[open_cage_query]
                COUNTY_COUNTER[county] += 1
                PATIENT_CACHE.add("".join(patient))
                print(
                    f"{CONST.CYAN}{i:04}|{CONST.RESET} {open_cage_query: <60}\t{CONST.GREEN}{county: <12}\t{CONST.YELLOW}Cache Hit!{CONST.RESET}"
                )

        except RateLimitExceededError as e:
            print(f"""{CONST.RED}\
                === === === === ===
                !RATE LIMIT EXCEEDED!
                === === === === ===
                {e}
                {CONST.RESET}""")
            break
    return COUNTY_COUNTER


def get_patients_from_csv(file: Path) -> Iterator:
    t: Table = con.read_csv(file, encoding="utf-16")

    return t.to_polars().iter_rows()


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


def main() -> None:
    county_count: Counter = collections.Counter()
    try:
        PATIENT_CACHE, LOCATION_CACHE, COUNTY_COUNTER = load_pickle()
        print(PATIENT_CACHE, LOCATION_CACHE, COUNTY_COUNTER)
        patients: Iterator = get_patients_from_csv(
            most_recent_file(CONST.INPUT_DIR, "patient by county pre fetch")
        )
        county_count: Counter = count_patient_counties(
            PATIENT_CACHE, LOCATION_CACHE, COUNTY_COUNTER, patients
        )
    finally:
        save_pickle(PATIENT_CACHE, LOCATION_CACHE, COUNTY_COUNTER)
        output_results(county_count)


if __name__ == "__main__":
    main()
