"""Integration test: `main()` from INI file to sink file."""
import inspect
from typing import TYPE_CHECKING

from sacamantecas import ExitCodes, Gateway, main, Paths, Settings, TextFileGateway, Url

if TYPE_CHECKING:

    from pathlib import Path

    import pytest


SAMPLE_K_CLASS = 'sample_k_class'
SAMPLE_V_CLASS = 'sample_v_class'
SAMPLE_INI = f"""\
# Redirections are limited to one hop, so a chain of two must fail.
max_url_redirections = 1

[sample]
url = \\.html$
k_class = ^{SAMPLE_K_CLASS}$
v_class = ^{SAMPLE_V_CLASS}$
"""

METADATA_KEY = 'Metadata key'
METADATA_VALUE = 'Metadata value'
FINAL_PAGE_CONTENTS = f"""<p>
    <span class="{SAMPLE_K_CLASS}">{METADATA_KEY}</span>
    <span class="{SAMPLE_V_CLASS}">{METADATA_VALUE}</span>
</p>"""
META_REDIRECTION = '<meta http-equiv="refresh" content="0; url={}">'


def create_page(page_path: Path, contents: str) -> Url:
    """Write an HTML page in *path*, containing *contents*.

    Return its `file:` URL.
    """
    page_path.write_text(contents, encoding='utf-8')
    return page_path.as_uri()


def expected_record(url: Url) -> str:
    """Return the sink record expected for *url*."""
    return (
        TextFileGateway.METADATA_HEADER.format(url)
        + TextFileGateway.METADATA_PAIR.format(METADATA_KEY, METADATA_VALUE)
        + TextFileGateway.METADATA_FOOTER
    )


# pylint: disable-next=unused-variable
def test_main_end_to_end(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Test `main()` processes a text file source using no mocks.

    The source lists, in this order:
    - a page with metadata.
    - a missing page.
    - a page which redirects once to the first one.
    - a page which needs two redirections (not allowed by the INI file).
    - the first page again.

    Only the pages which can be retrieved get a record, in source order
    and once each. The run ends with a warning for the other ones.
    """
    ini_path = tmp_path / 'sample.ini'
    ini_path.write_text(SAMPLE_INI, encoding='utf-8')

    monkeypatch.setattr(Paths, 'INIFILE', ini_path)
    monkeypatch.setattr('sacamantecas.program_settings', Settings())

    final_page_url = create_page(tmp_path / 'final_page.html', FINAL_PAGE_CONTENTS)
    redirect_once_url = create_page(tmp_path / 'r1.html', META_REDIRECTION.format(final_page_url))
    redirect_twice_url = create_page(tmp_path / 'r2.html', META_REDIRECTION.format(redirect_once_url))

    missing_url = (tmp_path / 'missing.html').as_uri()

    source_path = tmp_path / 'urls.txt'
    sink_path = source_path.with_stem(f'{source_path.stem}{Gateway.SINK_STEM}')
    source_path.write_text(
        f'{final_page_url}\n{missing_url}\n{redirect_once_url}\n{redirect_twice_url}\n{final_page_url}',
        encoding='utf-8',
    )

    exit_code = inspect.unwrap(main)(str(source_path))  # Run the undecorated version.
    sink_text = sink_path.read_text(encoding='utf-8')

    assert exit_code == ExitCodes.WARNING
    assert sink_text == expected_record(final_page_url) + expected_record(redirect_once_url)
