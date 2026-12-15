from typing import Annotated

from pydantic import BaseModel, Field, field_validator

from app.core.bands import SUPPORTED_BAND_IDS


class BandSelection(BaseModel):
    band_ids: Annotated[list[str], Field(min_length=1)]

    @field_validator("band_ids")
    @classmethod
    def validate_band_ids(cls, band_ids: list[str]) -> list[str]:
        if any(not isinstance(identifier, str) or not identifier.strip() for identifier in band_ids):
            raise ValueError("Band identifiers must be non-empty strings")

        normalized = [identifier.strip() for identifier in band_ids]
        unsupported = sorted(set(normalized) - SUPPORTED_BAND_IDS)
        if unsupported:
            raise ValueError(
                f"Unsupported band identifier(s): {', '.join(unsupported)}"
            )

        if len(normalized) != len(set(normalized)):
            raise ValueError("Duplicate band identifiers are not allowed")

        return normalized


class BandOption(BaseModel):
    identifier: str
    display_label: str


class ControlSimConfig(BaseModel):
    bands: list[BandOption]
    max_session_duration_seconds: int

