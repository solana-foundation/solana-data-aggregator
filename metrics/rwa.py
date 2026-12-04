"""Real-world asset (RWA) metric models."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import Enum
from numbers import Real

from metrics.base import BaseMetric


class RwaMetricType(str, Enum):
    """Supported RWA metric categories."""

    TOTAL_VALUE = "total_value"
    HOLDERS = "holders"
    TRANSFER_VOLUME = "transfer_volume"


_METRIC_METADATA: dict[RwaMetricType, dict[str, str]] = {
    RwaMetricType.TOTAL_VALUE: {
        "name": "Total RWA Value",
        "unit": "USD",
        "description": "Total value of tokenized real-world assets on Solana in USD, excluding stablecoins",
    },
    RwaMetricType.HOLDERS: {
        "name": "RWA Holders",
        "unit": "Count",
        "description": "Number of addresses holding tokenized real-world assets on Solana, excluding stablecoins",
    },
    RwaMetricType.TRANSFER_VOLUME: {
        "name": "RWA Transfer Volume",
        "unit": "USD",
        "description": "Daily transfer volume of tokenized real-world assets on Solana in USD, excluding stablecoins",
    },
}


@dataclass
class Rwa(BaseMetric):
    """Concrete metric model for RWA datasets."""

    metric_type: RwaMetricType

    @classmethod
    def from_metric_type(
        cls,
        metric_type: RwaMetricType,
        date: date,
        value: Real,
    ) -> "Rwa":
        """Build an RWA metric using canonical metadata."""
        metadata = _METRIC_METADATA[metric_type]
        return cls(
            metric_type=metric_type,
            name=metadata["name"],
            unit=metadata["unit"],
            description=metadata["description"],
            date=date,
            value=value,
        )
