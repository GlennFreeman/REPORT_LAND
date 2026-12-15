import datetime
import math
import os
import pathlib
import zoneinfo
from datetime import date, tzinfo
from pathlib import Path
from typing import Final, final

import ibis
import psutil
import pydoll
from dotenv import load_dotenv
from ibis.backends import BaseBackend
from msgspec import Struct
from pydoll import ChromiumOptions

load_dotenv()


# before constants as constants uses it for a const
def get_cpu_load_delay() -> float:
    print("Start CPU Load Profile, please wait 10s...")
    psutil.cpu_percent(interval=10)  # initial call to start cpu profile
    print("Getting load...")
    cpu_load: float = psutil.cpu_percent(interval=1)  # followup call to get cpu profile
    print(f"cpu_load = {cpu_load:.2f}%")
    # bounded between [0,100] outputs close to 1 at 0, close to 2.5 at 100
    # uses approxamate sigmoidal curve to tweak the ramp from 1 to 2.5
    cpu_load: float = (1.6 / (1 + math.exp(-0.0625 * (cpu_load - 45)))) + 0.938
    print(f"delay_factor = {cpu_load}")
    return cpu_load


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

    AMD_USERNAME: str = os.environ["AMD_USERNAME"]
    AMD_PASSWORD: str = os.environ["AMD_PASSWORD"]
    AMD_OFFICE_KEY: str = os.environ["AMD_USERNAME"]

    STMP_SERVER: Final[str] = os.environ["STMP_SERVER"]
    STMP_PORT: Final[int] = int(os.environ["STMP_PORT"])
    STMP_SENDER: Final[str] = os.environ["STMP_SENDER"]
    STMP_PASSWORD: Final[str] = os.environ["STMP_PASSWORD"]
    STMP_RECIVER: Final[str] = os.environ["STMP_RECIVER"]

    START_DATE: Final[date] = datetime.datetime.now(
        tz=TIMEZONE
    ).date() - datetime.timedelta(
        days=(datetime.datetime.now(tz=TIMEZONE).date().weekday() + 4)
    )
    END_DATE: Final[date] = datetime.datetime.now(
        tz=TIMEZONE
    ).date() - datetime.timedelta(180)

    DELAY: Final[float] = get_cpu_load_delay()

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


def initialize_pydoll() -> ChromiumOptions:
    options: ChromiumOptions = pydoll.ChromiumOptions()
    options.start_timeout = round(15 * CONST.DELAY)
    options.block_popups = False
    options.block_notifications = True
    options.password_manager_enabled = False
    options.add_argument("--start-maximized")
    options.add_argument("--disable-extensions")
    options.add_argument("--disable-gpu")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--disable-background-networking")
    options.add_argument("--disable-sync")
    options.add_argument("--disable-translate")
    options.set_default_download_directory(str(CONST.INPUT_DIR.resolve()))

    return options


def main() -> None:

    initialize_ibis()


if __name__ == "__main__":
    main()
