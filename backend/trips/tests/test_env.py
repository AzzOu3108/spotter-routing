import pytest

from config.env import env_bool, env_int, env_list, env_str


class TestEnvBool:
    @pytest.mark.parametrize("raw", ["1", "true", "TRUE", " yes ", "on"])
    def test_truthy(self, raw: str) -> None:
        assert env_bool({"X": raw}, "X", default=False) is True

    @pytest.mark.parametrize("raw", ["0", "false", "No", "off"])
    def test_falsy(self, raw: str) -> None:
        assert env_bool({"X": raw}, "X", default=True) is False

    @pytest.mark.parametrize("env", [{}, {"X": ""}, {"X": "   "}])
    def test_missing_or_blank_uses_default(self, env: dict[str, str]) -> None:
        assert env_bool(env, "X", default=True) is True

    def test_unknown_value_raises_instead_of_guessing(self) -> None:
        with pytest.raises(ValueError, match="X must be one of"):
            env_bool({"X": "maybe"}, "X", default=False)


class TestEnvList:
    def test_comma_separated_with_spaces(self) -> None:
        env = {"HOSTS": " example.com , api.example.com,, "}
        assert env_list(env, "HOSTS", default=[]) == ["example.com", "api.example.com"]

    def test_missing_uses_default_copy(self) -> None:
        default = ["localhost"]
        result = env_list({}, "HOSTS", default=default)
        assert result == ["localhost"]
        assert result is not default


class TestEnvIntAndStr:
    def test_int_parses(self) -> None:
        assert env_int({"N": " 250 "}, "N", default=1) == 250

    def test_int_blank_uses_default(self) -> None:
        assert env_int({"N": ""}, "N", default=7) == 7

    def test_int_invalid_raises(self) -> None:
        with pytest.raises(ValueError, match="N must be an integer"):
            env_int({"N": "lots"}, "N", default=1)

    def test_str_trims_and_defaults(self) -> None:
        assert env_str({"S": "  tomtom "}, "S") == "tomtom"
        assert env_str({"S": "  "}, "S", default="fixture") == "fixture"
