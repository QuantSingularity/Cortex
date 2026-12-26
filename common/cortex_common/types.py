"""Validated string types used in request bodies and Kafka events."""

from typing import Annotated

from pydantic import Field, StringConstraints

NAME_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$"

Name = Annotated[str, StringConstraints(pattern=NAME_PATTERN)]
Version = Annotated[str, StringConstraints(pattern=NAME_PATTERN, max_length=64)]
# PostgreSQL cannot store NUL characters, so reject them at the edge.
EntityId = Annotated[
    str, StringConstraints(pattern=r"^[^\x00]+$", min_length=1, max_length=256)
]
Sha256 = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
FiniteFloat = Annotated[float, Field(allow_inf_nan=False)]
