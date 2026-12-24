from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
import logging
from pathlib import Path
import re
from typing import List, Optional, Union
from bs4 import BeautifulSoup
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

logger = logging.getLogger(__name__)

BCRD_HISTORICO_URL = "https://www.bancentral.gov.do/SectorExterno/HistoricoTasas"

SPANISH_MONTHS = {
    "enero": 1,
    "febrero": 2,
    "marzo": 3,
    "abril": 4,
    "mayo": 5,
    "junio": 6,
    "julio": 7,
    "agosto": 8,
    "septiembre": 9,
    "setiembre": 9,
    "octubre": 10,
    "noviembre": 11,
    "diciembre": 12,
}


@dataclass(frozen=True)
class BcrdRateRow:
    source_name: str
    rate_date: date
    base_currency: str
    quote_currency: str
    buy_rate: Decimal
    sell_rate: Decimal
    scraped_at: datetime


def parse_bcrd_date(raw_date: str) -> date:
    """Parse Spanish text dates or numeric dates (DD/MM/YYYY or YYYY-MM-DD) into a date."""
    cleaned = raw_date.strip()

    # Format 1: '17 de diciembre de 2026'
    match = re.search(
        r"(\d{1,2})\s+de\s+([a-záéíóúñ]+)\s+de\s+(\d{4})",
        cleaned.lower(),
    )
    if match:
        day = int(match.group(1))
        month_name = match.group(2)
        year = int(match.group(3))
        if month_name in SPANISH_MONTHS:
            return date(year, SPANISH_MONTHS[month_name], day)

    # Format 2: '17/12/2026' or '17-12-2026'
    slash_match = re.match(r"^(\d{1,2})[/-](\d{1,2})[/-](\d{4})$", cleaned)
    if slash_match:
        day, month, year = map(int, slash_match.groups())
        return date(year, month, day)

    # Format 3: ISO '2026-12-17'
    return date.fromisoformat(cleaned)


def _to_decimal(raw_val: str, field_name: str) -> Decimal:
    cleaned = raw_val.strip().replace(",", "")
    try:
        val = Decimal(cleaned)
    except InvalidOperation as exc:
        raise ValueError(f"Invalid decimal for {field_name}: '{raw_val}'") from exc
    if val <= 0:
        raise ValueError(f"Non-positive value for {field_name}: '{val}'")
    return val


def _fetch_rendered_html_with_playwright(
    url: str,
    table_id: str,
    timeout_ms: int = 30000,
) -> str:
    """Render page in headless Chromium and wait for table rows to populate."""
    logger.info("Rendering URL with Playwright: %s", url)
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.goto(url, wait_until="networkidle", timeout=timeout_ms)
            try:
                page.wait_for_selector(
                    f"table#{table_id} tbody tr td",
                    timeout=timeout_ms,
                )
            except PlaywrightTimeoutError as exc:
                raise RuntimeError(
                    f"Timed out waiting for rows inside table#{table_id} at {url}."
                ) from exc
            return page.content()
        finally:
            browser.close()


def _load_html(
    source: Union[str, Path],
    table_id: str,
    timeout: int = 30,
) -> tuple[str, str]:
    source_str = str(source).strip()
    path = Path(source_str)

    if path.exists() and path.is_file():
        return path.read_text(encoding="utf-8"), f"local_html:{path.name}"

    if source_str.startswith(("http://", "https://")):
        html = _fetch_rendered_html_with_playwright(
            url=source_str,
            table_id=table_id,
            timeout_ms=timeout * 1000,
        )
        return html, source_str

    raise ValueError(f"Source must be an existing file or HTTP(S) URL: '{source_str}'")


def scrape_bcrd_usd_dop_rates(
    source: Union[str, Path] = BCRD_HISTORICO_URL,
    table_id: str = "historicalRateTable",
    limit: Optional[int] = 10,
    timeout: int = 30,
) -> List[BcrdRateRow]:
    """
    Scrape historical USD/DOP buy and sell rates from BCRD's historicalRateTable.
    Expected columns in <td>:
      [0]: Fecha | [1]: Compra | ... | [4]: Venta
    """
    html_text, source_label = _load_html(
        source=source,
        table_id=table_id,
        timeout=timeout,
    )
    soup = BeautifulSoup(html_text, "html.parser")

    table = soup.find("table", id=table_id)
    if table is None:
        raise RuntimeError(
            f"Table with id={table_id!r} not found in {source_label}."
        )

    scraped_at = datetime.now(timezone.utc)
    parsed_rows: List[BcrdRateRow] = []

    for tr in table.find_all("tr"):
        cells = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
        if len(cells) < 5:
            continue

        try:
            rate_dt = parse_bcrd_date(cells[0])
            buy_rate = _to_decimal(cells[1], "buy_rate")
            sell_rate = _to_decimal(cells[4], "sell_rate")
        except ValueError:
            continue

        parsed_rows.append(
            BcrdRateRow(
                source_name="bcrd_historico_tasas",
                rate_date=rate_dt,
                base_currency="USD",
                quote_currency="DOP",
                buy_rate=buy_rate,
                sell_rate=sell_rate,
                scraped_at=scraped_at,
            )
        )

        if limit is not None and len(parsed_rows) >= limit:
            break

    if not parsed_rows:
        raise RuntimeError(
            f"No valid USD/DOP rows parsed from #{table_id} in {source_label}."
        )

    logger.info("Parsed %d BCRD USD/DOP rows from %s", len(parsed_rows), source_label)
    return parsed_rows