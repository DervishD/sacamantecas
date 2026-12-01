"""Test suite for running the package as a script."""
import atexit
import runpy
import sys
from typing import cast, TYPE_CHECKING

from legion import excepthook, wait_for_keypress
import pytest

from sacamantecas import ExitCodes, lowercase_first_letter, Messages, Paths

if TYPE_CHECKING:
    from functools import partial

PACKAGE_NAME = Paths.__module__.partition('.')[0]


@pytest.fixture(name='exit_callbacks')
# pylint: disable-next=unused-variable
def exit_callbacks_fixture(monkeypatch: pytest.MonkeyPatch) -> list[partial[object]]:
    """Isolate the side effects of running the package as a script.

    Running the script registers replaces `sys.excepthook` and registers
    an exit callback, both for the whole process. They are replaced here
    so they do not outlive the test.

    Return the list where the registered exit callbacks are collected.
    """
    exit_callbacks: list[partial[object]] = []

    monkeypatch.setattr(atexit, 'register', exit_callbacks.append)
    monkeypatch.setattr(sys, 'excepthook', sys.excepthook)
    monkeypatch.setattr(Paths, 'MAIN_LOG', None)
    monkeypatch.setattr(Paths, 'FULL_LOG', None)
    monkeypatch.setattr(sys, 'argv', [PACKAGE_NAME])

    return exit_callbacks


@pytest.mark.usefixtures('exit_callbacks')
# pylint: disable-next=unused-variable
def test_script_run(capsys: pytest.CaptureFixture[str]) -> None:
    """Test running the module instead of importing it."""
    with pytest.raises(SystemExit) as excinfo:
        runpy.run_module(PACKAGE_NAME)
    assert excinfo.value.code == ExitCodes.NO_ARGUMENTS

    captured = capsys.readouterr()
    assert captured.out.strip().endswith(Messages.PROCESS_DONE)
    assert ' '.join(lowercase_first_letter(Messages.ERROR_NO_ARGUMENTS).split()) in ' '.join(captured.err.split())


# pylint: disable-next=unused-variable
def test_script_hooks(exit_callbacks: list[partial[object]]) -> None:
    """Test running the module installs the correct hooks.

    It should install the exit and the unhandled exception hooks.
    """
    with pytest.raises(SystemExit):
        runpy.run_module(PACKAGE_NAME)

    assert len(exit_callbacks) == 1

    exit_callback = exit_callbacks[0]
    assert exit_callback.func is wait_for_keypress
    assert exit_callback.args == (Messages.PRESS_ANY_KEY,)
    assert exit_callback.keywords == {}

    unhandled_exception_hook = cast('partial[object]', sys.excepthook)
    assert unhandled_exception_hook.func is excepthook
    assert unhandled_exception_hook.args == ()
    assert unhandled_exception_hook.keywords == {'heading': Messages.ERROR_UNHANDLED_EXCEPTION}
