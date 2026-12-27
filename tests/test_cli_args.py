"""cli.SUBCOMMANDS drives the bare-text-to-search route, and cli_args.build_parser defines the real
subcommands (typed-boundaries D4). The two must name the same set."""

import argparse

from session_index import cli, cli_args


def _noop(_args: argparse.Namespace) -> None:
    return None


def _top_level_choices(parser: argparse.ArgumentParser) -> set[str]:
    subparsers = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))  # pyright: ignore[reportPrivateUsage]
    return set(subparsers.choices)


def test_subcommands_match_parser_choices() -> None:
    leaves = {"search", "audit first-tool", "report memory", "archive status", "archive verify", "doctor format"}
    handlers = {key: _noop for key in cli.SUBCOMMANDS | leaves}
    assert _top_level_choices(cli_args.build_parser(handlers)) == cli.SUBCOMMANDS
