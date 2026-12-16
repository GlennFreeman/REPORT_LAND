import asyncio
import datetime
import email
import email.utils
import math
import os
import pathlib
import smtplib
import zoneinfo
from collections.abc import Sequence
from datetime import date, timedelta, tzinfo
from email.message import EmailMessage
from pathlib import Path
from smtplib import SMTPException
from typing import Final, SupportsInt, cast, final

import ibis
import psutil
import pyarrow
import pydirectinput as pdi
import pydoll
import xlsxwriter
from dotenv import load_dotenv
from ibis.backends import BaseBackend
from ibis.expr.api import Table
from ibis.expr.types import IntegerScalar
from msgspec import Struct
from pydoll import Chrome, ChromiumOptions, Tab
from pydoll.browser.chromium.base import Browser
from pydoll.elements.web_element import WebElement
from pydoll.exceptions import BrowserNotRunning, ElementNotFound, WaitElementTimeout
from xlsxwriter import Workbook
from xlsxwriter.format import Format
from xlsxwriter.worksheet import Worksheet

load_dotenv()


# before constants as constants uses it for a const
def get_cpu_load_delay() -> float:
    INTERVAL: float = 2.5
    print(f"Start CPU Load Profile, please wait {INTERVAL}s...")
    psutil.cpu_percent(interval=INTERVAL)  # initial call to start cpu profile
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
    AMD_OFFICE_KEY: str = os.environ["AMD_OFFICE_KEY"]

    RED: Final[str] = "#FF5747"
    GREEN: Final[str] = "#EFFAC7"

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


class TabNotFound(Exception): ...


class ReportGenerationFailed(Exception): ...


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


def initialize_browser_options() -> ChromiumOptions:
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


async def find_tab_by_url(
    browser: Browser, url: str, attempts: int = 5, delay: float = 1.0
) -> Tab:
    for i in range(attempts):
        for t in await browser.get_opened_tabs():
            t_url: str = await t.current_url()
            if t_url == url:
                print(f"Found {url} after {i} attempts.")
                return t
        print(f"attempt {i} for finding: {url}")
        await asyncio.sleep(delay)
    raise TabNotFound(f"Tab '{url}' not found.")


async def login_to_amd(tab: Tab) -> None:
    await tab.go_to(r"https://static-100.advancedmd.com/apps/login/#/login")

    await asyncio.sleep(0.5 * CONST.DELAY)

    login: WebElement = await tab.find(id="loginName", timeout=round(8 * CONST.DELAY))
    await login.type_text(CONST.AMD_USERNAME)

    password: WebElement = await tab.find(id="password")
    await password.type_text(CONST.AMD_PASSWORD)

    office_key: WebElement = await tab.find(id="officeKey")
    await office_key.type_text(CONST.AMD_OFFICE_KEY)

    button: WebElement = await tab.find(tag_name="button", type="submit")
    await button.click()

    try:
        snooze: WebElement | None = await tab.find(
            text=" Snooze all ", timeout=round(8 * CONST.DELAY)
        )
        if snooze:
            await snooze.click()
    except (ElementNotFound, WaitElementTimeout) as e:
        print(e, "\nno snooze found")


async def open_reports_window(tab: Tab) -> None:
    reports: WebElement = await tab.find(
        tag_name="a", text="Reports", timeout=round(10 * CONST.DELAY)
    )
    await reports.click()

    await asyncio.sleep(1 * CONST.DELAY)

    report_center: WebElement = await tab.find(
        text="Report Center", timeout=round(0.5 * CONST.DELAY)
    )
    await report_center.click()
    await asyncio.sleep(2.5 * CONST.DELAY)


async def open_report(tab: Tab, report_title: str) -> None:
    report_text_field: WebElement = await tab.find(placeholder="Find a Report...")
    await report_text_field.type_text(report_title)

    report_line_item: WebElement = await tab.find(
        tag_name="span",
        text=report_title,
        timeout=round(2.5 * CONST.DELAY),
    )
    await report_line_item.click()

    await asyncio.sleep(1 * CONST.DELAY)


async def set_export_to_csv(tab: Tab) -> None:
    export_checkbox: WebElement = await tab.find(
        tag_name="input",
        type="checkbox",
        class_name="export-checkbox",
        timeout=round(3.33333 * CONST.DELAY),
    )
    await export_checkbox.click()

    await asyncio.sleep(1 * CONST.DELAY)

    export_dropdown: WebElement = await tab.find(
        tag_name="select", class_name="export-select"
    )
    await export_dropdown.click()

    export_line_item: WebElement = await tab.find(
        text="CSV(COMMA DELIMITED)", timeout=round(5 * CONST.DELAY)
    )
    await export_line_item.click()

    await asyncio.sleep(0.125 * CONST.DELAY)

    pdi.press("up")
    pdi.press("space")

    await asyncio.sleep(0.125 * CONST.DELAY)


async def set_other_providers_checkbox_to_on() -> None:
    pdi.press("tab", 15, 0.125)

    await asyncio.sleep(0.1 * CONST.DELAY)
    pdi.press("space")
    await asyncio.sleep(0.1 * CONST.DELAY)


async def bring_date_textfields_into_view() -> None:
    pdi.press("tab", 12, 0.125)
    await asyncio.sleep(0.1 * CONST.DELAY)


async def get_report_csvs(tab: Tab) -> list[Path]:
    files: list[Path] = []
    high_date: date = CONST.START_DATE
    low_date: date = CONST.END_DATE
    interval: timedelta = datetime.timedelta(59)
    day: timedelta = datetime.timedelta(1)
    intermediate_date: date = max(high_date - interval, low_date)
    date_format = "%m/%d/%Y"
    i = 1
    while high_date >= low_date:
        date_low_input: WebElement = await tab.find(id="dtpLow")
        await date_low_input.click()
        await tab.keyboard.hotkey(pydoll.Key.CONTROL, pydoll.Key.A)
        await tab.keyboard.press(pydoll.Key.BACKSPACE)
        await asyncio.sleep(0.1 * CONST.DELAY)

        await tab.keyboard.type_text(intermediate_date.strftime(date_format))
        date_high_input = await tab.find(id="dtpHigh")
        await date_high_input.click()
        await tab.keyboard.hotkey(pydoll.Key.CONTROL, pydoll.Key.A)
        await tab.keyboard.press(pydoll.Key.BACKSPACE)
        await asyncio.sleep(0.1 * CONST.DELAY)
        await tab.keyboard.type_text(high_date.strftime(date_format))

        high_date = intermediate_date - day
        intermediate_date = max(high_date - interval, low_date)

        await asyncio.sleep(1.5 * CONST.DELAY)
        run_report: WebElement = await tab.find(tag_name="button", text="Run Report")

        async with tab.expect_download(CONST.INPUT_DIR):
            await run_report.click()

        await asyncio.sleep(2.5 * CONST.DELAY)
        back_button: WebElement = await tab.find(tag_name="button", text="Back")
        await back_button.click()
        await asyncio.sleep(3 * CONST.DELAY)
        file: Path = most_recent_file(CONST.INPUT_DIR)
        file: Path = file.rename(file.with_stem(f"{i}_{CONST.START_TIME}"))
        print(file)
        files.append(file)
        i += 1
    return files


async def get_files_from_amd(browser: Chrome, use_old: bool = False) -> list[Path]:
    if use_old:
        report_files: list[Path] = sorted(
            (f for f in CONST.INPUT_DIR.iterdir() if f.is_file()),
            key=lambda f: f.stat().st_mtime,
            reverse=True,
        )[:3]
        return report_files

    login_tab: Tab = await browser.start()
    await login_to_amd(login_tab)

    app_tab: Tab = await find_tab_by_url(
        browser,
        r"https://static-100.advancedmd.com/amds/pm/app/index.html#/",
        10,
        1 * CONST.DELAY,
    )
    await open_reports_window(app_tab)

    reports_tab: Tab = await find_tab_by_url(
        browser,
        r"https://static-100.advancedmd.com/practicemanager/reportcenter/#/main/home",
        5,
        0.5 * CONST.DELAY,
    )
    await open_report(reports_tab, "Unsigned Chart Items")
    await set_export_to_csv(reports_tab)
    await set_other_providers_checkbox_to_on()
    await bring_date_textfields_into_view()
    return await get_report_csvs(reports_tab)


def initialize_ibis() -> BaseBackend:
    ibis.options.interactive = True
    ibis.options.verbose = False
    return ibis.duckdb.connect()


def ingest_files(con: BaseBackend, files: Sequence[Path]) -> Table:
    # duckdb can read multiple csv at a time from a list
    table: Table = con.read_csv(files)  # ty: ignore[invalid-argument-type]
    table: Table = table.drop(
        "DaterangeParam",
        "LicenseKey",
        "DepartmentParam",
        "ItemStatusAndTypeParam",
        "ProviderProfilesParam",
        "IncludeProvidersParams",
        "ProviderTotalItems",
        "Textbox73",
        "Status",
        "Details",
        "TotalItems",
    ).rename(
        provider_name="Textbox115",
        client_name="PatientName",
        item_type="ItemType",
        item_title="ChartItem",
        item_date="CreationDate",
    )
    table: Table = (
        table.filter(table.item_type.isin(["NOTE", "CHARGE SLIP"]))
        .filter(
            ~table.item_title.isin(["System_VitalsGhostNote", "System_Flowsheet_9"])
        )
        .mutate(provider_name=table.provider_name.re_replace(r"^.+ (.+)$", r"\1"))
        .order_by("item_date")
    )
    print(table)
    return table


def get_number_of_providers(table: Table) -> int:
    num: IntegerScalar = table.provider_name.nunique()
    number_of_providers: int = int(cast(SupportsInt, num.execute()))
    print(f"{number_of_providers = }")
    return number_of_providers


def get_number_of_items(table: Table) -> int:
    num: IntegerScalar = table.count()
    number_of_items: int = int(cast(SupportsInt, num.execute()))
    print(f"{number_of_items = }")
    return number_of_items


def make_excel_report(table: Table) -> Path:
    total_items: int = get_number_of_items(table)
    offset: int = 0

    excel_path: Path = (
        CONST.OUTPUT_DIR / f"Unsigned Items 180-day report {CONST.START_TIME}.xlsx"
    )
    wb: Workbook = xlsxwriter.Workbook(excel_path)

    title_format: Format = wb.add_format()
    title_format.set_bold()
    title_format.set_font_size(18)
    title_format.set_border()

    total_format: Format = wb.add_format()
    total_format.set_bold()
    total_format.set_font_size(18)
    total_format.set_border()
    total_format.set_align("right")

    date_format: Format = wb.add_format()
    date_format.set_num_format("YYYY-MM-DD")

    ws: Worksheet = wb.add_worksheet("ALL")
    ws.set_default_row(hide_unused_rows=True)
    ws.set_landscape()
    ws.center_horizontally()
    ws.repeat_rows(0, 1)
    ws.set_header(
        f"&LDCCSB DBA OCHS&CUnsigned Items {(datetime.datetime.now(CONST.TIMEZONE).date() - CONST.END_DATE).days}-day Report {CONST.START_DATE:%m/%d/%Y} - {CONST.END_DATE:%m/%d/%Y} &RProvider: &A"
    )
    ws.set_footer(
        f"&LGenerated: {datetime.datetime.now(CONST.TIMEZONE).date()}&Rpage &P of &N"
    )

    ws.merge_range(
        offset,
        0,
        offset,
        3,
        "Unsigned Items 180-day Report: All Providers",
        title_format,
    )
    ws.write(offset, 4, f"Total: {total_items}", total_format)
    offset += 1

    data: pyarrow.Table = table.to_pyarrow()
    headers: list[dict[str, str] | dict[str, str | Format]] = [
        {"header": name.replace("_", " ").title(), "format": date_format}
        if name == "item_date"
        else {"header": name.replace("_", " ").title()}
        for name in data.column_names
    ]
    rows: list[tuple[str, str, str, str, date]] = list(
        zip(*[col.to_pylist() for col in data.columns])
    )
    ws.add_table(
        offset,
        0,
        total_items + offset,
        len(table.columns) - 1,
        {
            "name": "AllProviders",
            "style": "Table Style Medium 15",
            "data": rows,
            "columns": headers,
        },
    )

    ws.conditional_format(
        offset,
        4,
        offset + total_items,
        4,
        {
            "type": "2_color_scale",
            "min_type": "formula",
            "min_value": f"=DATE({CONST.END_DATE:%Y,%m,%d})",
            "min_color": CONST.RED,
            "max_type": "formula",
            "max_value": f"=DATE({CONST.START_DATE:%Y,%m,%d})",
            "max_color": CONST.GREEN,
        },
    )

    ws.set_column(6, 16383, None, None, {"hidden": True})
    ws.autofit()
    ws.set_column_pixels(0, 0, 185)
    ws.set_column_pixels(4, 4, 95)
    ws.set_column_pixels(5, 5, 1)
    ws.freeze_panes(2, 0)
    ws.set_tab_color("#433a3f")

    for df in table.to_polars().partition_by("provider_name"):
        df_offset: int = 0
        max_row, max_col = df.shape
        provider_name: str = (
            " ".join(
                reversed(
                    [
                        x
                        for x in df.row(0, named=True)["provider_name"].partition(",")
                        if x != ","
                    ]
                )
            )
        ).title()
        df_ws: Worksheet = wb.add_worksheet(provider_name)
        df_ws.set_default_row(hide_unused_rows=True)
        df_ws.set_landscape()
        df_ws.center_horizontally()
        df_ws.repeat_rows(0, 1)
        df_ws.set_header(
            f"&LDCCSB DBA OCHS&CUnsigned Items {(datetime.datetime.now(CONST.TIMEZONE).date() - CONST.END_DATE).days}-day Report {CONST.START_DATE:%m/%d/%Y} - {CONST.END_DATE:%m/%d/%Y} &RProvider: &A"
        )
        df_ws.set_footer(
            f"&LGenerated: {datetime.datetime.now(CONST.TIMEZONE).date()}&Rpage &P of &N"
        )

        df_ws.merge_range(
            df_offset,
            0,
            df_offset,
            3,
            f"Unsigned Items 180-day Report: {provider_name}",
            title_format,
        )
        df_ws.write(df_offset, 4, f"Total: {max_row}", total_format)
        df_offset += 1

        df_ws.add_table(
            df_offset,
            0,
            max_row + df_offset,
            max_col - 1,
            {
                "name": provider_name.replace(" ", ""),
                "style": "Table Style Medium 15",
                "data": df.rows(),
                "columns": [
                    {"header": "Provider Name"},
                    {"header": "Client Name"},
                    {"header": "Item Type"},
                    {"header": "Item Title"},
                    {"header": "Item Date", "format": date_format},
                ],
            },
        )

        df_ws.conditional_format(
            df_offset,
            4,
            df_offset + max_row,
            4,
            {
                "type": "2_color_scale",
                "min_type": "formula",
                "min_value": f"=DATE({CONST.END_DATE:%Y,%m,%d})",
                "min_color": CONST.RED,
                "max_type": "formula",
                "max_value": f"=DATE({CONST.START_DATE:%Y,%m,%d})",
                "max_color": CONST.GREEN,
            },
        )

        df_ws.set_column(6, 16383, None, None, {"hidden": True})
        df_ws.autofit()
        df_ws.set_column_pixels(0, 0, 185)
        df_ws.set_column_pixels(4, 4, 95)
        df_ws.set_column_pixels(5, 5, 1)
        df_ws.freeze_panes(2, 0)

    wb.close()
    if excel_path.exists():
        return excel_path
    raise ReportGenerationFailed("Excel report failed to generate.")


def email_report(
    excel_report: Path, number_of_providers: int, number_of_items: int
) -> None:
    message: EmailMessage = email.message.EmailMessage()
    message["From"] = CONST.STMP_SENDER
    message["To"] = CONST.STMP_RECIVER
    message["Subject"] = f"📝Unsigned Items 180-day Report {CONST.START_TIME}"

    # 1. Plain-text fallback
    message.set_content(f"""
    📝Unsigned Items 180-day Report {CONST.START_TIME}
    Date Range: {CONST.START_DATE} through {CONST.END_DATE}
    Number of providers: {number_of_providers}
    Number of items: {number_of_items}
    ----------------------------------------------
    Be aware of the color scale:
    RED means the item is about to expire and needs immediate attention.
    GREEN is still important as we want to work this report down to 0 providers and 0 items.
    ----------------------------------------------
    ONE Community Health Solution IT Department
    """)

    # 2. Generate a unique Content-ID
    image_cid: str = email.utils.make_msgid()
    print(f"{image_cid = }")
    message.add_alternative(
        f"""
    <html>
    <h1>📝Unsigned Items 180-day Report {CONST.START_TIME}</h1>
    <p>Date Range: <b>{CONST.START_DATE}</b> through <b>{CONST.END_DATE}</b></p>
    <p>Number of providers: <b>{number_of_providers}</b>
    <p>Number of items: <b>{number_of_items}</b>
    <hr/>
    <h2>Be aware of the color scale:</h2>
    <p style="background-color: {CONST.RED};"><b>RED</b> means the item is about to expire and needs immediate attention.</p>
    <p style="background-color: {CONST.GREEN};"><b>GREEN</b> is still important as we want to work this report down to 0 providers and 0 items.</p>
    <hr/>
    <h3>ONE Community Health Solution IT Department</h3>
    <img
        src=cid:{image_cid[1:-1]}
        alt="ONE Community Health Solution Logo"
        width="400"
        style="width: 400px; max-width: 100%; height: auto; display: block;"
    />
    </html>
    """,
        subtype="html",
    )

    html_part = message.get_body(preferencelist=("html",))
    if html_part is not None:
        with (CONST.INPUT_DIR / "logo.png").open("rb") as image:
            html_part.add_related(
                image.read(),
                maintype="image",
                subtype="png",
                cid=image_cid[1:-1],
            )

    with excel_report.open("rb") as f:
        message.add_attachment(
            f.read(),
            maintype="application",
            subtype="vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            filename=excel_report.name,
        )

    try:
        results: list[tuple[int, bytes] | dict[str, tuple[int, bytes]]] = []
        with smtplib.SMTP(CONST.STMP_SERVER, CONST.STMP_PORT) as server:
            res: tuple[int, bytes] = server.starttls()
            results.append(res)
            res: tuple[int, bytes] = server.login(
                CONST.STMP_SENDER, CONST.STMP_PASSWORD
            )
            results.append(res)
            res: dict[str, tuple[int, bytes]] = server.sendmail(
                CONST.STMP_SENDER, CONST.STMP_RECIVER, message.as_string()
            )
            results.append(res)
        print(f"{results}")
    except SMTPException as e:
        # Catches protocol errors (wrong passwords, invalid email addresses, etc.)
        print(f"SMTP protocol error: {e}")
    except OSError as e:
        # Catches connection problems (wrong port, offline, server timeout)
        print(f"Network or connection error: {e}")


async def main() -> None:
    try:
        browser: Chrome = pydoll.Chrome(initialize_browser_options())
        report_files: list[Path] = await get_files_from_amd(browser, True)
        con: BaseBackend = initialize_ibis()
        table: Table = ingest_files(con, report_files)
        number_of_providers: int = get_number_of_providers(table)
        number_of_items: int = get_number_of_items(table)
        excel_report: Path = make_excel_report(table)
        email_report(excel_report, number_of_providers, number_of_items)
    except ReportGenerationFailed as e:
        print(e)
    finally:
        try:
            if con:
                con.disconnect()
        except UnboundLocalError as e:
            print(e)
        try:
            if browser:
                await browser.stop()
        except BrowserNotRunning as e:
            print(e)


if __name__ == "__main__":
    asyncio.run(main())
