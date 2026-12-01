"""Dump contents of provided URL to text file. Crudely."""  # ruff: ignore[INP001]
from pathlib import Path
import re
import sys

from legion import ensure_utf8_output, excepthook, get_logger

from sacamantecas import detect_html_charset, retrieve_url, Url


@ensure_utf8_output
def main(*args: Url) -> int:
    """."""
    logger = get_logger(__name__)
    logger.config()

    exitcode = 0
    for url in args:
        logger.info('Retrieving %s', url)
        contents = retrieve_url(url)

        detected_charset = detect_html_charset(contents.encode('utf-8'))
        logger.info('Detected encoding: %s', detected_charset)

        output_path = Path(re.sub(r'\W', '_', url)).with_suffix('.html')
        logger.info('Dumping web page to %s', output_path)
        try:
            output_path.write_bytes(contents.encode(detected_charset))
        except LookupError:
            logger.error('Unknown encoding %r detected for %s', detected_charset, url)  # ruff: ignore[TRY400]
            exitcode = 1
            continue
        except UnicodeEncodeError as error:
            logger.error('Cannot encode %s as %s: %s', url, detected_charset, error)  # ruff: ignore[TRY400]
            exitcode = 1
            continue

    return exitcode


if __name__ == '__main__':
    sys.excepthook = excepthook
    sys.exit(main(*sys.argv[1:]))
