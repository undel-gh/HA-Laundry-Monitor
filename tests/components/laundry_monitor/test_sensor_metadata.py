"""Test Laundry Monitor sensor metadata."""

from homeassistant import const as ha_const
from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, UnitOfPower, UnitOfTime

from custom_components.laundry_monitor.sensor import (
    SENSOR_DESCRIPTIONS,
    TRACKING_SENSOR_DESCRIPTIONS,
)


def test_sensor_descriptions_use_typed_home_assistant_constants() -> None:
    """Test units and state classes use Home Assistant enums."""
    descriptions = {description.key: description for description in SENSOR_DESCRIPTIONS}

    current_power = descriptions["current_power"]
    assert current_power.native_unit_of_measurement is UnitOfPower.WATT
    assert current_power.state_class is SensorStateClass.MEASUREMENT

    cycle_started = descriptions["cycle_started_at"]
    assert cycle_started.device_class is SensorDeviceClass.TIMESTAMP
    assert cycle_started.entity_registry_enabled_default is True
    duration = descriptions["current_cycle_duration"]
    assert duration.entity_registry_enabled_default is False

    assert (
        descriptions["final_spin_confidence"].native_unit_of_measurement == PERCENTAGE
    )
    assert (
        descriptions["finish_remaining"].native_unit_of_measurement
        is UnitOfTime.SECONDS
    )


def test_tracking_sensor_is_timestamp() -> None:
    """Test last_unloaded_at is described as a timestamp sensor."""
    assert len(TRACKING_SENSOR_DESCRIPTIONS) == 1
    description = TRACKING_SENSOR_DESCRIPTIONS[0]

    assert description.key == "last_unloaded_at"
    assert description.device_class is SensorDeviceClass.TIMESTAMP


def test_confidence_percentage_unit_preserves_core_api_identity() -> None:
    """Check both real Core APIs via the supported version matrix."""
    description = next(
        item for item in SENSOR_DESCRIPTIONS if item.key == "final_spin_confidence"
    )
    unit = description.native_unit_of_measurement
    core_version = tuple(int(part) for part in ha_const.__version__.split(".")[:2])

    assert unit == "%"
    if core_version < (2026, 7):
        assert not hasattr(ha_const, "UnitOfRatio")
        assert unit is PERCENTAGE
    else:
        # Equality alone cannot distinguish StrEnum from the legacy string.
        assert unit is ha_const.UnitOfRatio.PERCENTAGE
        assert isinstance(unit, ha_const.UnitOfRatio)
