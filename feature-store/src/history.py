"""Point-in-time correct reads from the offline store.

For each (entity, timestamp) row every feature takes its latest value at or
before that timestamp, so training data never sees the future.
"""

from typing import Any, Dict, List, Optional

from cortex_common.events import as_utc
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from .schemas import TrainingRow

_AS_OF = text(
    """
    SELECT r.idx, f.name, v.feature_value
    FROM unnest(CAST(:entities AS text[]), CAST(:times AS timestamptz[]))
         WITH ORDINALITY AS r(entity_id, as_of, idx)
    CROSS JOIN unnest(CAST(:names AS text[])) AS f(name)
    JOIN LATERAL (
        SELECT feature_value FROM feature_values
        WHERE feature_group = :group
          AND entity_id = r.entity_id
          AND feature_name = f.name
          AND event_timestamp <= r.as_of
          AND (CAST(:max_age AS double precision) IS NULL
               OR event_timestamp >= r.as_of
                  - make_interval(secs => CAST(:max_age AS double precision)))
          AND (NOT CAST(:exclude_late AS boolean) OR created_at <= r.as_of)
        ORDER BY event_timestamp DESC
        LIMIT 1
    ) AS v ON TRUE
    """
)


def _typed(dtype: str, value: str) -> Any:
    """History is stored as text. Values that no longer fit become null."""
    try:
        if dtype == "int":
            return int(value)
        if dtype == "float":
            return float(value)
    except ValueError:
        return None
    if dtype == "bool":
        return {"True": True, "False": False}.get(value)
    return value


async def training_rows(
    db: AsyncSession,
    group: str,
    dtypes: Dict[str, str],
    rows: List[TrainingRow],
    max_age_seconds: Optional[int],
    exclude_late_arrivals: bool,
) -> List[dict]:
    result = await db.execute(
        _AS_OF,
        {
            "group": group,
            "entities": [row.entity_id for row in rows],
            "times": [as_utc(row.timestamp) for row in rows],
            "names": list(dtypes),
            "max_age": max_age_seconds,
            "exclude_late": exclude_late_arrivals,
        },
    )
    values: List[Dict[str, Any]] = [dict.fromkeys(dtypes) for _ in rows]
    for index, name, value in result:
        values[index - 1][name] = _typed(dtypes[name], value)
    return [
        {"entity_id": row.entity_id, "timestamp": row.timestamp, "features": found}
        for row, found in zip(rows, values)
    ]
