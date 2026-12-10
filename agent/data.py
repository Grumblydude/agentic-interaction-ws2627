"""Read access to the mock data under DATA_BASE_URL."""
import json
import urllib.error
import urllib.request
from typing import Any, Callable, Protocol


class DataError(Exception):
    """The data could not be fetched or read: network problem, HTTP error other than 404, bad JSON."""


class DataSource(Protocol):
    """Where tools get their data from. Tests use an in-memory fake instead of HTTP."""

    def get_json(self, path: str) -> Any | None:
        """Returns the JSON document at `path`, or None if there is no data (HTTP 404)."""
        ...

    def get_text(self, path: str) -> str | None:
        """Returns the text document at `path` (e.g. a note), or None if there is no data."""
        ...


class HttpDataSource:
    """Fetches JSON and text documents relative to DATA_BASE_URL."""

    def __init__(self, base_url: str, timeout: float = 15, opener: Callable = urllib.request.urlopen):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._open = opener

    def get_json(self, path: str) -> Any | None:
        return self._fetch(path, json.load, "No valid JSON")

    def get_text(self, path: str) -> str | None:
        return self._fetch(path, lambda response: response.read().decode("utf-8"), "No UTF-8 text")

    def _fetch(self, path: str, parse: Callable, invalid: str) -> Any | None:
        url = f"{self.base_url}/{path.lstrip('/')}"
        try:
            with self._open(url, timeout=self.timeout) as response:
                return parse(response)
        except urllib.error.HTTPError as err:  # subclass of URLError, so it must come first
            if err.code == 404:
                return None
            raise DataError(f"HTTP {err.code} for {url}") from err
        except urllib.error.URLError as err:
            raise DataError(f"Could not reach {url}: {err.reason}") from err
        except TimeoutError as err:
            raise DataError(f"Timed out reading {url}") from err
        except (json.JSONDecodeError, UnicodeDecodeError) as err:
            raise DataError(f"{invalid} at {url}") from err
