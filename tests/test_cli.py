import pytest

from draupnir.cli import build_parser


def test_command_required():
    with pytest.raises(SystemExit):
        build_parser().parse_args([])


def test_serve_defaults():
    args = build_parser().parse_args(["serve"])
    assert args.port == 5000 and not args.debug


def test_all_defaults():
    args = build_parser().parse_args(["all"])
    assert args.port == 5000 and args.handler.__name__ == "_all"
