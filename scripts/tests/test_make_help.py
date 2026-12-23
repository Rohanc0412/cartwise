from make_help import list_targets


def test_lists_only_described_targets() -> None:
    makefile = "SHELL := bash\nhelp: ## List targets\nlint: a b ## Check style\nhidden:\n\tnpm ci\n"

    assert list_targets(makefile) == [("help", "List targets"), ("lint", "Check style")]
