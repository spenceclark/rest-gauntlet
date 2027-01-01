import pytest

from rest_gauntlet.legacy.__main__ import main


def test_build_will_not_guess_which_copy_to_replace() -> None:
    with pytest.raises(SystemExit):
        main(["build"])


def test_an_unknown_command_is_refused(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["nonsense"]) == 2
    assert "usage" in capsys.readouterr().out
