from importlib.metadata import version

import cartwise_pipelines


def test_package_is_installed_from_the_workspace() -> None:
    assert cartwise_pipelines.__doc__
    assert version("pipelines") == "0.1.0"
