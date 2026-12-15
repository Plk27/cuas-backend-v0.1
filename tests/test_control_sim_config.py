import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.main import app
from app.schemas.control_sim import BandSelection


def test_available_band_retrieval():
    with TestClient(app) as client:
        response = client.get("/api/v1/control-sim/config")

    assert response.status_code == 200
    body = response.json()
    assert body["max_session_duration_seconds"] == 30
    assert len(body["bands"]) == 6
    assert body["bands"][0] == {
        "identifier": "band_420_450",
        "display_label": "420-450 MHz",
    }


@pytest.mark.parametrize(
    "payload",
    [
        {"band_ids": []},
        {"band_ids": ["unknown_band"]},
        {"band_ids": [""]},
        {"band_ids": ["band_420_450", "band_420_450"]},
        {"band_ids": [123]},
    ],
)
def test_invalid_band_selection(payload):
    with pytest.raises(ValidationError):
        BandSelection.model_validate(payload)


def test_valid_band_selection_is_normalized():
    selection = BandSelection.model_validate(
        {"band_ids": [" band_420_450 ", "band_2400_2500"]}
    )
    assert selection.band_ids == ["band_420_450", "band_2400_2500"]
