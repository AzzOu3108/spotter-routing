import pytest

from spa.build import is_hashed_asset


@pytest.mark.parametrize(
    "url",
    [
        "/assets/index-CSMgiIuT.js",
        "/assets/maplibre-gl-worker-B7DgJ1_R.js",
        "/assets/index-2DIGCUv7.css",
        "/assets/maplibre-hcNJr8Ol.js",
    ],
)
def test_vite_hashed_files_never_change(url: str) -> None:
    assert is_hashed_asset("", url)


@pytest.mark.parametrize(
    "url",
    [
        "/index.html",
        "/favicon.svg",
        "/assets/logo.svg",  # no hash
        "/assets/index-CSMgiIu.js",  # 7 characters: not Vite's hash
        "/assets/index-CSMgiIuTx.js",  # 9 characters
        "/other/index-CSMgiIuT.js",  # outside assets/
        "/assets/index-CSMgiIuT.js.map",  # not one extension
    ],
)
def test_other_files_may_change(url: str) -> None:
    assert not is_hashed_asset("", url)
