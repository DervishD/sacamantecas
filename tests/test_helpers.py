"""Test suite for the pure helpers."""
import pytest

from sacamantecas import is_url, lowercase_first_letter, Url


@pytest.mark.parametrize('url', [
    pytest.param('abcd://', id='baseline'),
    pytest.param('ABCD://', id='uppercase'),
    pytest.param('ab://', id='two_chars_scheme'),
    pytest.param('a+cd://', id='plus_sign'),
    pytest.param('a1cd://', id='digit'),
    pytest.param('a.cd://', id='period'),
    pytest.param('a-cd://', id='hyphen'),
    pytest.param('abcd:// shape only', id='shape_only'),
])
# pylint: disable-next=unused-variable
def test_is_url_accepts(url: Url) -> None:
    """Test accepted URLs."""
    assert is_url(url)


@pytest.mark.parametrize('url', [
    pytest.param('\u017fbcd://', id='non_ascii_first'),
    pytest.param('a\u017fcd://', id='non_ascii_mid'),
    pytest.param('a://foo', id='short_scheme'),
    pytest.param('C:\\dir\\file.ext', id='drive_and_path'),
    pytest.param('abcd:/x', id='one_slash'),
    pytest.param('abcd//x', id='no_colon'),
    pytest.param('://x', id='no_scheme'),
    pytest.param('1bcd://x', id='leading_digit'),
    pytest.param('-bcd://x', id='leading_hyphen'),
    pytest.param(' abcd://', id='leading_whitespace'),
    pytest.param('+bcd://x', id='leading_plus'),
    pytest.param('.bcd://x', id='leading_period'),
    pytest.param('ab_cd://x', id='underscore_in_scheme'),
    pytest.param('see abcd://x', id='embedded_url'),
    pytest.param('', id='empty_url'),
])
# pylint: disable-next=unused-variable
def test_is_url_rejects(url: Url) -> None:
    """Test rejected URLs."""
    assert not is_url(url)


@pytest.mark.parametrize(('message', 'expected'), [
    pytest.param('ßOther', 'ßOther', id='first_has_no_lowercase'),
    pytest.param('Ñabc', 'ñabc', id='lower_non_ASCII'),
    pytest.param('aOther', 'aOther', id='first_already_lower'),
    pytest.param('42 Other', '42 other', id='letter_not_first'),
    pytest.param('X', 'x', id='single_letter'),
    pytest.param('1', '1', id='single_non_letter'),
    pytest.param('HTTP', 'hTTP', id='lower_acronyms_too'),
    pytest.param('\u0130Other', 'i\u0307Other', id='lower_may_expand_chars'),
    pytest.param('', '', id='empty_string'),
    pytest.param('42 ... 7', '42 ... 7', id='no_letters'),
])
# pylint: disable-next=unused-variable
def test_lowercase_first_letter(message: str, expected: str) -> None:
    """Test `lowercase_first_letter()`."""
    assert lowercase_first_letter(message) == expected
