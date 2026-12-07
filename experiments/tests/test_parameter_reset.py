from aiops_experiments.runner.parameters import reset_parameter_names


def test_default_parameter_is_always_included() -> None:
    assert reset_parameter_names(None, "/pool") == {"/pool"}
    assert reset_parameter_names(["/timeout"], "/pool") == {"/pool", "/timeout"}
    assert reset_parameter_names(["/a", "/b"], "/pool") == {"/pool", "/a", "/b"}
