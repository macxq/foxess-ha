"""Tests for FoxESS sensor setup and multi-inverter handling."""

from datetime import timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.config_entries import SOURCE_IMPORT
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import UpdateFailed
from custom_components.foxess import sensor


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_auth_errno_constants():
    """Verify _AUTH_ERRNO contains only true FoxESS OpenAPI authentication failure codes."""
    assert 40256 not in sensor._AUTH_ERRNO
    assert 41808 in sensor._AUTH_ERRNO
    assert 41809 in sensor._AUTH_ERRNO


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_multiple_inverters_timeslice_preserved(hass: HomeAssistant):
    """Setting up a second inverter must not reset the timeslice dictionary."""
    config1 = {
        sensor.CONF_NAME: "Inverter 1",
        sensor.CONF_DEVICEID: "DEV1",
        sensor.CONF_DEVICESN: "SN1",
        sensor.CONF_APIKEY: "key1",
    }
    config2 = {
        sensor.CONF_NAME: "Inverter 2",
        sensor.CONF_DEVICEID: "DEV2",
        sensor.CONF_DEVICESN: "SN2",
        sensor.CONF_APIKEY: "key2",
    }
    mock_add_entities = MagicMock()
    with patch(
        "custom_components.foxess.sensor.DataUpdateCoordinator.async_refresh",
        new_callable=AsyncMock,
    ):
        await sensor._async_setup_foxess(hass, config1, mock_add_entities)
        assert "SN1" in sensor.timeslice
        assert sensor.timeslice["SN1"] == sensor.RETRY_NEXT_SLOT

        await sensor._async_setup_foxess(hass, config2, mock_add_entities)
        assert "SN1" in sensor.timeslice
        assert "SN2" in sensor.timeslice
        assert sensor.timeslice["SN1"] == sensor.RETRY_NEXT_SLOT
        assert sensor.timeslice["SN2"] == sensor.RETRY_NEXT_SLOT


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_async_setup_platform_triggers_import(hass: HomeAssistant):
    """When a device is not yet in ConfigEntries, async_setup_platform triggers import."""
    config = {
        sensor.CONF_NAME: "YAML Inverter",
        sensor.CONF_DEVICEID: "DEV1",
        sensor.CONF_DEVICESN: "SN1",
        sensor.CONF_APIKEY: "key1",
    }
    mock_add_entities = MagicMock()
    with patch.object(
        hass.config_entries.flow, "async_init", new_callable=AsyncMock
    ) as mock_flow_init:
        await sensor.async_setup_platform(hass, config, mock_add_entities)
        mock_flow_init.assert_called_once_with(
            "foxess",
            context={"source": SOURCE_IMPORT},
            data=config,
        )
    mock_add_entities.assert_not_called()


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_async_setup_platform_skips_if_entry_exists(hass: HomeAssistant):
    """When a device already has a ConfigEntry, async_setup_platform does nothing."""
    entry = MockConfigEntry(
        domain="foxess",
        unique_id="SN1",
        data={sensor.CONF_DEVICESN: "SN1", sensor.CONF_APIKEY: "key1"},
    )
    entry.add_to_hass(hass)

    config = {
        sensor.CONF_NAME: "YAML Inverter",
        sensor.CONF_DEVICEID: "DEV1",
        sensor.CONF_DEVICESN: "SN1",
        sensor.CONF_APIKEY: "key1",
    }
    mock_add_entities = MagicMock()
    with patch.object(
        hass.config_entries.flow, "async_init", new_callable=AsyncMock
    ) as mock_flow_init:
        await sensor.async_setup_platform(hass, config, mock_add_entities)
        mock_flow_init.assert_not_called()
    mock_add_entities.assert_not_called()


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_device_info_on_foxess_entity():
    """Verify FoxESSEntity correctly builds DeviceInfo from coordinator."""
    coordinator = MagicMock()
    coordinator.devicesn = "SN_TEST_123"
    coordinator.inverter_name = "My Solar Inverter"
    coordinator.data = {
        "addressbook": {
            sensor.ATTR_DEVICE_TYPE: "H1-3.7-E",
            sensor.ATTR_MASTER: "1.54",
        }
    }

    entity = sensor.FoxESSEntity(coordinator=coordinator)
    dev_info = entity.device_info

    assert dev_info is not None
    assert dev_info["identifiers"] == {(sensor.DOMAIN, "SN_TEST_123")}
    assert dev_info["name"] == "My Solar Inverter"
    assert dev_info["manufacturer"] == "FoxESS"
    assert dev_info["model"] == "H1-3.7-E"
    assert dev_info["sw_version"] == "1.54"
    assert dev_info["serial_number"] == "SN_TEST_123"
    assert dev_info["configuration_url"] == sensor._ENDPOINT_OA_DOMAIN


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_device_info_fallback_and_none():
    """Verify FoxESSEntity fallback to _deviceID and None when missing."""
    # Fallback to _deviceID if coordinator has no devicesn
    coordinator = MagicMock()
    coordinator.devicesn = None
    coordinator.inverter_name = None
    coordinator.data = {}

    entity = sensor.FoxESSEntity(coordinator=coordinator)
    entity._deviceID = "DEV_FALLBACK"
    assert entity.device_info["identifiers"] == {(sensor.DOMAIN, "DEV_FALLBACK")}

    # Return None if no devicesn or _deviceID
    entity._deviceID = None
    assert entity.device_info is None


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_async_setup_foxess_populates_device_info_on_all_entities(hass: HomeAssistant):
    """Verify all entities registered during setup have valid DeviceInfo grouping."""
    config = {
        sensor.CONF_NAME: "Dom",
        sensor.CONF_DEVICEID: "DEV1",
        sensor.CONF_DEVICESN: "662T602014NC048",
        sensor.CONF_APIKEY: "testkey",
    }
    mock_add_entities = MagicMock()
    with patch(
        "custom_components.foxess.sensor.DataUpdateCoordinator.async_refresh",
        new_callable=AsyncMock,
    ):
        await sensor._async_setup_foxess(hass, config, mock_add_entities)

    assert mock_add_entities.call_count >= 1
    # Check all entities passed to async_add_entities
    for call in mock_add_entities.call_args_list:
        entities = call[0][0]
        assert len(entities) > 0
        for ent in entities:
            assert isinstance(ent, sensor.FoxESSEntity)
            assert ent.device_info is not None
            assert ent.device_info["identifiers"] == {(sensor.DOMAIN, "662T602014NC048")}
            assert ent.device_info["name"] == "Dom"
            assert ent.device_info["manufacturer"] == "FoxESS"
            assert ent.device_info["serial_number"] == "662T602014NC048"


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_all_entities_ha_core_state_calculation_emits_no_warnings(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
):
    """Verify that when Home Assistant Core calculates states for all entities, no warnings are emitted (#390)."""
    import logging
    config = {
        sensor.CONF_NAME: "Dom",
        sensor.CONF_DEVICEID: "DEV1",
        sensor.CONF_DEVICESN: "662T602014NC048",
        sensor.CONF_APIKEY: "testkey",
    }
    mock_add_entities = MagicMock()
    with patch(
        "custom_components.foxess.sensor.DataUpdateCoordinator.async_refresh",
        new_callable=AsyncMock,
    ):
        await sensor._async_setup_foxess(hass, config, mock_add_entities)

    caplog.clear()
    sample_data = {
        "online": True,
        "raw": {
            "ResidualEnergy": 5.2,
            "pv1Current": 2.1,
            "pv1Power": 0.5,
            "pv1Volt": 230.0,
            "gridFreqR": 50.0,
            "ambientTemperation": 25.0,
            "SoC": 80,
            "reactivePower": 100,
            "powerFactor": 99,
        },
        "report": {
            "loads": 1.0,
            "chargeEnergyToTal": 2.0,
            "feedin": 0.5,
            "gridConsumption": 1.0,
            "dischargeEnergyToTal": 0.5,
        },
        "reportDailyGeneration": {"value": 10.0, "month": 150.0, "cumulative": 1000.0},
        "battery": {"minSoc": 10, "minSocOnGrid": 15},
        "addressbook": {},
    }
    for call in mock_add_entities.call_args_list:
        entities = call[0][0]
        for ent in entities:
            ent.coordinator.data = sample_data
            ent.hass = hass
            ent.entity_id = f"sensor.foxess_{ent.unique_id.replace('-', '_')}"
            ent._async_calculate_state()

    sensor_warnings = [
        record.getMessage()
        for record in caplog.records
        if record.levelno >= logging.WARNING and record.name == "homeassistant.components.sensor"
    ]
    assert not sensor_warnings, f"Home Assistant emitted sensor warnings: {sensor_warnings}"



@pytest.mark.usefixtures("enable_custom_integrations")
def test_measurement_sensors_have_state_class():
    """Verify sensors requiring statistics/Energy Dashboard have SensorStateClass.MEASUREMENT."""
    from homeassistant.components.sensor import SensorStateClass

    coordinator = MagicMock()
    for cls in [
        sensor.FoxESSBatSoC,
        sensor.FoxESSTemp,
        sensor.FoxESSBatMinSoC,
        sensor.FoxESSBatMinSoConGrid,
        sensor.FoxESSResidualEnergy,
        sensor.FoxESSResponseTime,
    ]:
        try:
            entity = cls(coordinator, "Inverter", "DEV1", "NameVal", "uniq", "key")
        except TypeError:
            entity = cls(coordinator, "Inverter", "DEV1")

        assert entity.state_class == SensorStateClass.MEASUREMENT, f"{cls.__name__} missing MEASUREMENT state_class"


@pytest.mark.usefixtures("enable_custom_integrations")
def test_residual_energy_device_class_compatibility():
    """Verify FoxESSResidualEnergy uses ENERGY_STORAGE or valid measurement device class (#390)."""
    from homeassistant.components.sensor import (
        DEVICE_CLASS_STATE_CLASSES,
        SensorDeviceClass,
        SensorStateClass,
    )

    coordinator = MagicMock()
    entity = sensor.FoxESSResidualEnergy(coordinator, "Inverter", "DEV1")

    # ENERGY_STORAGE is the proper class for residual battery storage in kWh
    expected_dc = getattr(SensorDeviceClass, "ENERGY_STORAGE", None)
    assert entity.device_class == expected_dc, (
        f"FoxESSResidualEnergy device_class should be {expected_dc}, got {entity.device_class}"
    )

    if entity.device_class:
        valid_states = DEVICE_CLASS_STATE_CLASSES.get(entity.device_class, set())
        assert entity.state_class in valid_states, (
            f"State class {entity.state_class} is not valid for {entity.device_class}. Valid: {valid_states}"
        )


@pytest.mark.usefixtures("enable_custom_integrations")
def test_all_foxess_entities_comply_with_ha_device_class_and_state_class_rules():
    """Audit all FoxESS entity classes against Home Assistant Core device class rules."""
    from homeassistant.components.sensor import (
        DEVICE_CLASS_STATE_CLASSES,
        DEVICE_CLASS_UNITS,
    )

    coordinator = MagicMock()
    coordinator.devicesn = "TEST_SN"
    coordinator.inverter_name = "Test Inverter"
    coordinator.data = {
        "addressbook": {},
        "online": True,
        "raw": {},
        "report": {},
        "reportDailyGeneration": {},
        "battery": {},
    }

    entities = [
        sensor.FoxESSCurrent(coordinator, "Inv", "DEV1", "PV1 Current", "pv1-current", "pv1Current"),
        sensor.FoxESSPower(coordinator, "Inv", "DEV1", "PV1 Power", "pv1-power", "pv1Power"),
        sensor.FoxESSVolt(coordinator, "Inv", "DEV1", "PV1 Volt", "pv1-volt", "pv1Volt"),
        sensor.FoxESSReactivePower(coordinator, "Inv", "DEV1"),
        sensor.FoxESSPowerFactor(coordinator, "Inv", "DEV1"),
        sensor.FoxESSFreq(coordinator, "Inv", "DEV1", "Grid Freq", "grid-freq-r", "gridFreqR"),
        sensor.FoxESSEnergyGenerated(coordinator, "Inv", "DEV1", "Energy Generated", "energy-generated", "value"),
        sensor.FoxESSEnergyThroughput(coordinator, "Inv", "DEV1"),
        sensor.FoxESSEnergyGridConsumption(coordinator, "Inv", "DEV1"),
        sensor.FoxESSEnergyFeedin(coordinator, "Inv", "DEV1"),
        sensor.FoxESSEnergyBatCharge(coordinator, "Inv", "DEV1"),
        sensor.FoxESSEnergyBatDischarge(coordinator, "Inv", "DEV1"),
        sensor.FoxESSEnergyLoad(coordinator, "Inv", "DEV1"),
        sensor.FoxESSEnergySolar(coordinator, "Inv", "DEV1"),
        sensor.FoxESSMaxBatChargeCurrent(coordinator, "Inv", "DEV1"),
        sensor.FoxESSMaxBatDischargeCurrent(coordinator, "Inv", "DEV1"),
        sensor.FoxESSPVEnergyTotal(coordinator, "Inv", "DEV1"),
        sensor.FoxESSInverter(coordinator, "Inv", "DEV1"),
        sensor.FoxESSRunningState(coordinator, "Inv", "DEV1", "Inv State", "inv-state", "invState"),
        sensor.FoxESSSolarPower(coordinator, "Inv", "DEV1"),
        sensor.FoxESSBatSoC(coordinator, "Inv", "DEV1", "Bat SoC", "bat-soc", "SoC"),
        sensor.FoxESSBatMinSoC(coordinator, "Inv", "DEV1"),
        sensor.FoxESSBatMinSoConGrid(coordinator, "Inv", "DEV1"),
        sensor.FoxESSTemp(coordinator, "Inv", "DEV1", "Inv Temp", "inv-temp", "ambientTemperation"),
        sensor.FoxESSResidualEnergy(coordinator, "Inv", "DEV1"),
        sensor.FoxESSResponseTime(coordinator, "Inv", "DEV1"),
        sensor.FoxESSPowerString(coordinator, "Inv", "DEV1", "Gen Power", "gen-pwr", "generationPower"),
    ]

    for ent in entities:
        dc = ent.device_class
        sc = ent.state_class
        unit = ent.native_unit_of_measurement
        name = type(ent).__name__

        if dc and sc:
            valid_sc = DEVICE_CLASS_STATE_CLASSES.get(dc, set())
            assert sc in valid_sc, (
                f"{name} ({ent.name}): state_class '{sc}' is invalid for device_class '{dc}'. Valid: {valid_sc}"
            )

        if dc and unit:
            valid_units = DEVICE_CLASS_UNITS.get(dc, set())
            assert unit in valid_units, (
                f"{name} ({ent.name}): unit '{unit}' is invalid for device_class '{dc}'. Valid: {valid_units}"
            )




@pytest.mark.usefixtures("enable_custom_integrations")
def test_energy_generated_sanity_check():
    """Verify daily Energy Generated entity ignores spikes exceeding threshold."""
    coordinator = MagicMock()
    daily_entity = sensor.FoxESSEnergyGenerated(
        coordinator, "Inverter", "DEV1", "Energy Generated", "energy-generated", "value", max_value=100.0
    )
    cumul_entity = sensor.FoxESSEnergyGenerated(
        coordinator, "Inverter", "DEV1", "Energy Generated Cumulative", "energy-generated-cumulative", "cumulative"
    )

    # Normal daily reading
    coordinator.data = {"reportDailyGeneration": {"value": 25.4, "cumulative": 1500.0}}
    assert daily_entity.native_value == 25.4
    assert cumul_entity.native_value == 1500.0

    # Spurious spike (e.g. 33 MWh sent by cloud instead of daily value)
    coordinator.data = {"reportDailyGeneration": {"value": 33000.0, "cumulative": 33000.0}}
    assert daily_entity.native_value is None  # Daily entity ignores spike
    assert cumul_entity.native_value == 33000.0  # Cumulative entity is not capped


@pytest.mark.usefixtures("enable_custom_integrations")
def test_energy_solar_monotonic_ratchet_and_sanity():
    """Verify FoxESSEnergySolar ratchets within a day and ignores spikes."""
    import datetime
    coordinator = MagicMock()
    solar_entity = sensor.FoxESSEnergySolar(
        coordinator, "Inverter", "DEV1", max_value=100.0
    )

    day1 = datetime.date(2026, 6, 1)
    day2 = datetime.date(2026, 6, 2)

    with patch("homeassistant.util.dt.now") as mock_now:
        mock_now.return_value.date.return_value = day1

        # Midday reading: 10 + 5 + 1 - 2 - 4 = 10 kWh
        coordinator.data = {
            "report": {
                "loads": 10.0,
                "chargeEnergyToTal": 5.0,
                "feedin": 1.0,
                "gridConsumption": 2.0,
                "dischargeEnergyToTal": 4.0,
            }
        }
        assert solar_entity.native_value == 10.0

        # Further increase in afternoon: loads increases to 15 -> formula = 15 kWh
        coordinator.data["report"]["loads"] = 15.0
        assert solar_entity.native_value == 15.0

        # Evening drop / calculation drift: loads drops to 14.5 -> formula = 14.5 kWh
        # Ratchet must preserve 15.0 to prevent negative stats in Energy Dashboard
        coordinator.data["report"]["loads"] = 14.5
        assert solar_entity.native_value == 15.0

        # Erroneous spike: formula yields 500 kWh (> 100.0 max_value)
        coordinator.data["report"]["loads"] = 500.0
        assert solar_entity.native_value == 15.0  # spike ignored, returns holding value

        # Next day rollover: formula resets to 0.5 kWh
        mock_now.return_value.date.return_value = day2
        coordinator.data["report"]["loads"] = 0.5
        coordinator.data["report"]["chargeEnergyToTal"] = 0.0
        coordinator.data["report"]["feedin"] = 0.0
        coordinator.data["report"]["gridConsumption"] = 0.0
        coordinator.data["report"]["dischargeEnergyToTal"] = 0.0
        assert solar_entity.native_value == 0.5


@pytest.mark.usefixtures("enable_custom_integrations")
def test_energy_solar_should_ignore_stale_report_after_midnight():
    """A cached report from yesterday must not re-seed the ratchet after rollover."""
    import datetime
    coordinator = MagicMock()
    solar_entity = sensor.FoxESSEnergySolar(coordinator, "Inverter", "DEV1")

    day1 = datetime.date(2026, 10, 26)
    day2 = datetime.date(2026, 10, 27)

    def report(loads):
        return {
            "loads": loads,
            "chargeEnergyToTal": 0.0,
            "feedin": 0.0,
            "gridConsumption": 0.0,
            "dischargeEnergyToTal": 0.0,
        }

    with patch("homeassistant.util.dt.now") as mock_now:
        mock_now.return_value.date.return_value = day1
        coordinator.data = {"report": report(22.1), "report_date": day1}
        assert solar_entity.native_value == 22.1

        mock_now.return_value.date.return_value = day2
        assert solar_entity.native_value == 0.0

        coordinator.data = {"report": report(0.3), "report_date": day2}
        assert solar_entity.native_value == 0.3

        coordinator.data = {"report": report(7.7), "report_date": day2}
        assert solar_entity.native_value == 7.7


def _cumulative_entity(coordinator, max_daily_increase=None):
    return sensor.FoxESSEnergyGenerated(
        coordinator,
        "Inverter",
        "DEV1",
        "Energy Generated Cumulative",
        "energy-generated-cumulative",
        "cumulative",
        max_daily_increase=max_daily_increase,
    )


@pytest.mark.usefixtures("enable_custom_integrations")
def test_energy_generated_cumulative_rejects_nighttime_drop():
    """A too low cumulative reading must not reach HA as a meter reset (#404)."""
    import datetime

    coordinator = MagicMock()
    entity = _cumulative_entity(coordinator, max_daily_increase=100.0)
    start = datetime.datetime(2026, 10, 26, 3, 0, tzinfo=datetime.timezone.utc)

    with patch("homeassistant.util.dt.utcnow") as mock_utcnow:
        mock_utcnow.return_value = start
        coordinator.data = {"reportDailyGeneration": {"cumulative": 165.0}}
        assert entity.native_value == 165.0

        # Cloud glitch at night: 0 / 0.3 kWh instead of the lifetime total
        mock_utcnow.return_value = start + datetime.timedelta(hours=1)
        coordinator.data = {"reportDailyGeneration": {"cumulative": 0}}
        assert entity.native_value is None
        coordinator.data = {"reportDailyGeneration": {"cumulative": 0.3}}
        assert entity.native_value is None

        # Real value returns and normal production continues
        mock_utcnow.return_value = start + datetime.timedelta(hours=4)
        coordinator.data = {"reportDailyGeneration": {"cumulative": 165.2}}
        assert entity.native_value == 165.2
        mock_utcnow.return_value = start + datetime.timedelta(hours=8)
        coordinator.data = {"reportDailyGeneration": {"cumulative": 170.0}}
        assert entity.native_value == 170.0


@pytest.mark.usefixtures("enable_custom_integrations")
def test_energy_generated_cumulative_drop_holds_value_with_show_unknown_zero():
    """With show_unknown_zero a rejected reading keeps the last accepted value."""
    coordinator = MagicMock()
    coordinator.config = {"show_unknown_zero": True}
    entity = _cumulative_entity(coordinator)

    coordinator.data = {"reportDailyGeneration": {"cumulative": 165.0}}
    assert entity.native_value == 165.0
    coordinator.data = {"reportDailyGeneration": {"cumulative": 0.3}}
    assert entity.native_value == 165.0


@pytest.mark.usefixtures("enable_custom_integrations")
def test_energy_generated_cumulative_accepts_persistent_reset():
    """A lower value that persists for 24 h is accepted as a genuine reset."""
    import datetime

    coordinator = MagicMock()
    entity = _cumulative_entity(coordinator)
    start = datetime.datetime(2026, 10, 26, 3, 0, tzinfo=datetime.timezone.utc)

    with patch("homeassistant.util.dt.utcnow") as mock_utcnow:
        mock_utcnow.return_value = start
        coordinator.data = {"reportDailyGeneration": {"cumulative": 165.0}}
        assert entity.native_value == 165.0

        coordinator.data = {"reportDailyGeneration": {"cumulative": 2.0}}
        mock_utcnow.return_value = start + datetime.timedelta(hours=1)
        assert entity.native_value is None
        mock_utcnow.return_value = start + datetime.timedelta(hours=24, minutes=30)
        assert entity.native_value is None
        mock_utcnow.return_value = start + datetime.timedelta(hours=25, minutes=1)
        assert entity.native_value == 2.0


@pytest.mark.usefixtures("enable_custom_integrations")
def test_energy_generated_cumulative_rejects_spike_until_time_allows():
    """Increases above the daily threshold per elapsed day are ignored."""
    import datetime

    coordinator = MagicMock()
    entity = _cumulative_entity(coordinator, max_daily_increase=100.0)
    start = datetime.datetime(2026, 6, 1, 6, 0, tzinfo=datetime.timezone.utc)

    with patch("homeassistant.util.dt.utcnow") as mock_utcnow:
        mock_utcnow.return_value = start
        coordinator.data = {"reportDailyGeneration": {"cumulative": 1500.0}}
        assert entity.native_value == 1500.0

        # Spike (e.g. 33 MWh) within one day
        mock_utcnow.return_value = start + datetime.timedelta(hours=2)
        coordinator.data = {"reportDailyGeneration": {"cumulative": 33000.0}}
        assert entity.native_value is None

        # Up to one daily threshold is always allowed
        coordinator.data = {"reportDailyGeneration": {"cumulative": 1560.0}}
        assert entity.native_value == 1560.0

        # After a three day outage, up to 3 x 100 kWh is plausible
        mock_utcnow.return_value = start + datetime.timedelta(days=3, hours=2)
        coordinator.data = {"reportDailyGeneration": {"cumulative": 1800.0}}
        assert entity.native_value == 1800.0


@pytest.mark.usefixtures("enable_custom_integrations")
def test_energy_generated_daily_and_month_are_not_guarded():
    """Daily and monthly values reset by design and must not be held back."""
    coordinator = MagicMock()
    month_entity = sensor.FoxESSEnergyGenerated(
        coordinator, "Inverter", "DEV1", "Energy Generated Month", "energy-generated-month", "month"
    )
    coordinator.data = {"reportDailyGeneration": {"month": 300.0}}
    assert month_entity.native_value == 300.0
    coordinator.data = {"reportDailyGeneration": {"month": 2.5}}
    assert month_entity.native_value == 2.5
    assert month_entity.extra_restore_state_data is None


def test_cumulative_guard_data_round_trip():
    """The persisted baseline survives serialisation; broken data is ignored."""
    import datetime

    at = datetime.datetime(2026, 10, 26, 3, 0, tzinfo=datetime.timezone.utc)
    data = sensor.CumulativeGuardData(165.0, at)
    restored = sensor.CumulativeGuardData.from_dict(data.as_dict())
    assert restored == data
    assert sensor.CumulativeGuardData.from_dict({}) is None
    assert sensor.CumulativeGuardData.from_dict({"last_valid": "abc"}) is None


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_energy_generated_cumulative_restores_baseline(hass: HomeAssistant):
    """After a restart during a cloud glitch the old baseline still applies."""
    import datetime

    coordinator = MagicMock()
    entity = _cumulative_entity(coordinator)
    entity.hass = hass
    entity.entity_id = "sensor.inverter_energy_generated_cumulative"
    at = datetime.datetime(2026, 10, 26, 3, 0, tzinfo=datetime.timezone.utc)

    with patch.object(
        entity,
        "async_get_last_extra_data",
        new_callable=AsyncMock,
        return_value=sensor.CumulativeGuardData(165.0, at),
    ):
        await entity.async_added_to_hass()

    coordinator.data = {"reportDailyGeneration": {"cumulative": 0.3}}
    assert entity.native_value is None
    coordinator.data = {"reportDailyGeneration": {"cumulative": 165.2}}
    assert entity.native_value == 165.2
    assert entity.extra_restore_state_data.last_valid == 165.2


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_energy_generated_cumulative_restores_baseline_from_last_state(hass: HomeAssistant):
    """Fallback to async_get_last_state when upgrading from version without extra_data."""
    coordinator = MagicMock()
    entity = _cumulative_entity(coordinator)
    entity.hass = hass
    entity.entity_id = "sensor.inverter_energy_generated_cumulative"

    with patch.object(
        entity,
        "async_get_last_extra_data",
        new_callable=AsyncMock,
        return_value=None,
    ), patch.object(
        entity,
        "async_get_last_state",
        new_callable=AsyncMock,
        return_value=MagicMock(state="165.0", last_updated=None),
    ):
        await entity.async_added_to_hass()

    coordinator.data = {"reportDailyGeneration": {"cumulative": 0.3}}
    assert entity.native_value is None
    coordinator.data = {"reportDailyGeneration": {"cumulative": 165.2}}
    assert entity.native_value == 165.2


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_get_raw_age_check_respects_reduce_api_calls(hass: HomeAssistant):
    """Verify getRaw tolerates older samples (up to 661s) when reduce_api_calls is True."""
    import time
    import datetime
    import json

    now = time.time()
    zulu = datetime.datetime.now().astimezone().strftime("%z")
    sample_time = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now - 450)) + f" GMT{zulu}"

    payload = {
        "errno": 0,
        "msg": "success",
        "result": [
            {
                "time": sample_time,
                "datas": [
                    {"variable": "runningState", "value": "161"},
                    {"variable": "generationPower", "value": 1.5},
                ],
            }
        ],
    }

    mock_rest = MagicMock()
    mock_rest.data = json.dumps(payload)
    mock_rest.last_exception = None
    mock_rest.async_update = AsyncMock()

    all_data_standard = {"raw": {}, "addressbook": {"hasBattery": False}, "online": True}
    with patch.object(
        sensor.FoxESSApiClient, "async_get_real_data", new_callable=AsyncMock, return_value=(sensor.FetchResult.OK, payload, 50)
    ):
        # In standard mode (max_age=361), age=450 exceeds threshold -> online becomes False
        res = await sensor.getRaw(hass, all_data_standard, "api_key", "DEV_SN", reduce_api_calls=False)
        assert res == sensor.FetchResult.OK
        assert all_data_standard["online"] is False

    all_data_reduced = {"raw": {}, "addressbook": {"hasBattery": False}, "online": True}
    with patch.object(
        sensor.FoxESSApiClient, "async_get_real_data", new_callable=AsyncMock, return_value=(sensor.FetchResult.OK, payload, 50)
    ):
        # In reduced mode (max_age=661), age=450 is within threshold -> online remains True
        res = await sensor.getRaw(hass, all_data_reduced, "api_key", "DEV_SN", reduce_api_calls=True)
        assert res == sensor.FetchResult.OK
        assert all_data_reduced["online"] is True


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_get_raw_missing_or_invalid_timestamp(hass: HomeAssistant):
    """Verify getRaw handles missing or unparseable timestamps gracefully."""
    import json

    payload = {
        "errno": 0,
        "msg": "success",
        "result": [
            {
                "time": "invalid_timestamp",
                "datas": [
                    {"variable": "runningState", "value": "161"},
                ],
            }
        ],
    }

    all_data = {"raw": {}, "addressbook": {"hasBattery": False}, "online": True}
    with patch.object(
        sensor.FoxESSApiClient, "async_get_real_data", new_callable=AsyncMock, return_value=(sensor.FetchResult.OK, payload, 50)
    ):
        res = await sensor.getRaw(hass, all_data, "api_key", "DEV_SN", reduce_api_calls=True)
        assert res == sensor.FetchResult.OK
        assert all_data["online"] is True


@pytest.mark.usefixtures("enable_custom_integrations")
def test_foxess_inverter_device_detail_timeout_no_key_error():
    """Verify FoxESSInverter does not raise KeyError: 'deviceSN' when device detail timed out."""
    coordinator = MagicMock()
    # State when device detail times out or on initial startup
    coordinator.data = {
        "addressbook": {"hasBattery": False, "status": "3"},
        "online": False,
    }

    inverter = sensor.FoxESSInverter(coordinator, "Fox Inverter", "DEV1")

    # native_value must safely return "off-line" without raising KeyError or ValueError
    assert inverter.native_value == "off-line"

    # extra_state_attributes must return None safely instead of KeyError: 'deviceSN' (#378)
    assert inverter.extra_state_attributes is None


@pytest.mark.usefixtures("enable_custom_integrations")
def test_foxess_inverter_empty_or_missing_status():
    """Verify FoxESSInverter handles empty or non-numeric addressbook status gracefully."""
    coordinator = MagicMock()
    inverter = sensor.FoxESSInverter(coordinator, "Fox Inverter", "DEV1")

    # Empty addressbook
    coordinator.data = {"addressbook": {}, "online": False}
    assert inverter.native_value is None
    assert inverter.extra_state_attributes is None

    # Invalid status
    coordinator.data = {"addressbook": {"status": "not_an_int"}, "online": False}
    assert inverter.native_value is None
    assert inverter.extra_state_attributes is None


@pytest.mark.usefixtures("enable_custom_integrations")
def test_foxess_inverter_extra_state_attributes_with_device_detail():
    """Verify FoxESSInverter extra_state_attributes populates safely when device detail is present."""
    coordinator = MagicMock()
    coordinator.data = {
        "addressbook": {
            sensor.ATTR_DEVICE_SN: "SN12345",
            sensor.ATTR_PLANTNAME: "Home Solar",
            sensor.ATTR_DEVICE_TYPE: "H1-3.7-E",
        },
        "online": True,
    }

    inverter = sensor.FoxESSInverter(coordinator, "Fox Inverter", "DEV1")
    attrs = inverter.extra_state_attributes

    assert attrs is not None
    assert attrs[sensor.ATTR_DEVICE_SN] == "SN12345"
    assert attrs[sensor.ATTR_PLANTNAME] == "Home Solar"
    assert attrs[sensor.ATTR_DEVICE_TYPE] == "H1-3.7-E"
    # Optional attributes missing from addressbook should be None, not KeyError
    assert attrs[sensor.ATTR_MASTER] is None
    assert attrs[sensor.ATTR_BATTERYLIST] is None


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_residual_energy_scaling_in_get_raw(hass: HomeAssistant):
    """Verify ResidualEnergy handles all OpenAPI scaling cases (#297)."""
    import json
    import time
    import datetime

    cases = [
        # (raw_value, raw_unit, expected_raw)
        (1933.0, "0.01kWh", 19.33),  # Legacy OpenAPI reporting in hundredths of kWh
        (23.5, "0.01kWh", 23.5),     # BMS 2.004 / KH10 reporting directly in kWh with 0.01kWh unit
        (20.2, "kWh", 20.2),         # OpenAPI reporting directly in kWh
        (20.2, "1.0kWh", 20.2),      # OpenAPI reporting with 1.0kWh unit
        (235.0, "0.1kWh", 23.5),     # OpenAPI reporting with 0.1kWh unit
    ]

    for raw_val, raw_unit, expected_val in cases:
        now = time.time()
        zulu = datetime.datetime.now().astimezone().strftime("%z")
        sample_time = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)) + f" GMT{zulu}"
        payload = {
            "errno": 0,
            "msg": "success",
            "result": [
                {
                    "time": sample_time,
                    "datas": [
                        {"variable": "ResidualEnergy", "value": raw_val, "unit": raw_unit},
                    ],
                }
            ],
        }

        all_data = {"raw": {}, "addressbook": {"hasBattery": True}, "online": True}
        with patch.object(
            sensor.FoxESSApiClient, "async_get_real_data", new_callable=AsyncMock, return_value=(sensor.FetchResult.OK, payload, 50)
        ):
            res = await sensor.getRaw(hass, all_data, "api_key", "DEV_SN")
            assert res == sensor.FetchResult.OK
            assert all_data["raw"]["ResidualEnergy"] == pytest.approx(expected_val, 0.01), (
                f"Failed for input value={raw_val}, unit={raw_unit}: expected {expected_val}, got {all_data['raw'].get('ResidualEnergy')}"
            )


@pytest.mark.usefixtures("enable_custom_integrations")
def test_foxess_residual_energy_native_value():
    """Verify FoxESSResidualEnergy entity native_value handles bounds correctly."""
    coordinator = MagicMock()
    entity = sensor.FoxESSResidualEnergy(coordinator, "Fox Inverter", "DEV1")

    # Normal battery capacity
    coordinator.data = {"online": True, "raw": {"ResidualEnergy": 23.5}}
    assert entity.native_value == 23.5

    # Large battery system (e.g. 55 kWh) - must not divide by 100
    coordinator.data = {"online": True, "raw": {"ResidualEnergy": 55.0}}
    assert entity.native_value == 55.0

    # Raw value in 0.01kWh legacy (> 100)
    coordinator.data = {"online": True, "raw": {"ResidualEnergy": 1933.0}}
    assert entity.native_value == 19.33

    # Zero or missing
    coordinator.data = {"online": True, "raw": {"ResidualEnergy": 0.0}}
    assert entity.native_value == 0.0

    coordinator.data = {"online": True, "raw": {}}
    assert entity.native_value is None


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_get_report_daily_generation_preserves_previous_values_when_fields_missing(hass: HomeAssistant):
    """Verify missing today/month/cumulative fields do not overwrite with 0 (#324)."""
    import json

    # Pre-existing values
    all_data = {
        "reportDailyGeneration": {
            "value": 15.5,
            "month": 120.0,
            "cumulative": 3500.0,
        }
    }

    # API response missing "today"
    payload = {
        "errno": 0,
        "msg": "success",
        "result": {
            "month": 125.0,
            "cumulative": 3505.0,
        },
    }

    with patch.object(
        sensor.FoxESSApiClient, "async_get_daily_generation", new_callable=AsyncMock, return_value=(sensor.FetchResult.OK, payload, 50)
    ):
        res = await sensor.getReportDailyGeneration(hass, all_data, "key", "DEV_SN")
        assert res == sensor.FetchResult.OK
        # "value" must retain 15.5 instead of being reset to 0
        assert all_data["reportDailyGeneration"]["value"] == 15.5
        assert all_data["reportDailyGeneration"]["month"] == 125.0
        assert all_data["reportDailyGeneration"]["cumulative"] == 3505.0


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_get_report_daily_generation_auth_failed(hass: HomeAssistant):
    """Verify authentication errors return FetchResult.AUTH_FAILED."""
    import json

    payload = {
        "errno": 41808,
        "msg": "token invalid",
    }

    all_data = {"reportDailyGeneration": {}}
    with patch.object(
        sensor.FoxESSApiClient, "async_get_daily_generation", new_callable=AsyncMock, return_value=(sensor.FetchResult.AUTH_FAILED, payload, 50)
    ):
        res = await sensor.getReportDailyGeneration(hass, all_data, "key", "DEV_SN")
        assert res == sensor.FetchResult.AUTH_FAILED


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_daily_generation_timer_and_resilience(hass: HomeAssistant):
    """Verify daily generation runs on independent 15-min timer and retries in 5 min on failure (#324)."""
    config = {
        sensor.CONF_NAME: "Test Inverter",
        sensor.CONF_DEVICEID: "DEV_TEST",
        sensor.CONF_DEVICESN: "SN_TEST_DAILY",
        sensor.CONF_APIKEY: "key_test",
    }
    mock_add = MagicMock()
    with patch("custom_components.foxess.sensor.DataUpdateCoordinator.async_refresh", new_callable=AsyncMock):
        await sensor._async_setup_foxess(hass, config, mock_add)

    coordinator = mock_add.call_args[0][0][0].coordinator
    update_data = coordinator.update_method

    with patch("custom_components.foxess.sensor.getOADeviceDetail", return_value=sensor.FetchResult.OK) as mock_detail, \
         patch("custom_components.foxess.sensor.getRaw", return_value=sensor.FetchResult.OK) as mock_raw, \
         patch("custom_components.foxess.sensor.getReport", return_value=sensor.FetchResult.OK) as mock_report, \
         patch("custom_components.foxess.sensor.getReportDailyGeneration", return_value=sensor.FetchResult.ERROR) as mock_gen, \
         patch("custom_components.foxess.sensor.waitforAPI", new_callable=AsyncMock):

        def side_effect_detail(h, allData, sn, key):
            allData["addressbook"]["status"] = "1"
            return sensor.FetchResult.OK
        mock_detail.side_effect = side_effect_detail

        # First run (startup, t=0): daily gen runs, fails with FetchResult.ERROR
        # But online must remain True (never pull down inverter online status)
        data = await update_data()
        assert mock_gen.call_count == 1
        assert data["online"] is True

        # Minutes 1, 2, 3, 4: daily gen should NOT run (retry after 5 min)
        for _ in range(4):
            await update_data()
        assert mock_gen.call_count == 1

        # Minute 5: retry should trigger
        mock_gen.return_value = sensor.FetchResult.OK
        await update_data()
        assert mock_gen.call_count == 2

        # After success, next run is in 15 minutes (so not called for next 14 ticks)
        for _ in range(14):
            await update_data()
        assert mock_gen.call_count == 2

        # 15th tick after success: triggers again!
        await update_data()
        assert mock_gen.call_count == 3


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_daily_generation_not_blocked_by_raw_or_report_failure(hass: HomeAssistant):
    """Verify daily generation is fetched even if getRaw or getReport fails (#324)."""
    config = {
        sensor.CONF_NAME: "Test Inverter",
        sensor.CONF_DEVICEID: "DEV_TEST2",
        sensor.CONF_DEVICESN: "SN_TEST_DAILY2",
        sensor.CONF_APIKEY: "key_test",
    }
    mock_add = MagicMock()
    with patch("custom_components.foxess.sensor.DataUpdateCoordinator.async_refresh", new_callable=AsyncMock):
        await sensor._async_setup_foxess(hass, config, mock_add)

    coordinator = mock_add.call_args[0][0][0].coordinator
    update_data = coordinator.update_method

    with patch("custom_components.foxess.sensor.getOADeviceDetail", return_value=sensor.FetchResult.OK) as mock_detail, \
         patch("custom_components.foxess.sensor.getRaw", return_value=sensor.FetchResult.ERROR) as mock_raw, \
         patch("custom_components.foxess.sensor.getReportDailyGeneration", return_value=sensor.FetchResult.OK) as mock_gen, \
         patch("custom_components.foxess.sensor.waitforAPI", new_callable=AsyncMock):

        def side_effect_detail(h, allData, sn, key):
            allData["addressbook"]["status"] = "1"
            return sensor.FetchResult.OK
        mock_detail.side_effect = side_effect_detail

        await update_data()
        # Even though getRaw failed, daily generation must have been called
        assert mock_gen.call_count == 1


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_get_oa_battery_settings_with_and_without_battery(hass: HomeAssistant):
    """Verify getOABatterySettings behaves correctly when battery fitted vs no battery."""
    # Case 1: no battery
    all_data_no_bat = {"addressbook": {"hasBattery": False}, "battery": {}}
    res = await sensor.getOABatterySettings(hass, all_data_no_bat, "SN1", "key1")
    assert res == sensor.FetchResult.OK
    assert all_data_no_bat["battery"]["minSoc"] is None
    assert all_data_no_bat["battery"]["minSocOnGrid"] is None

    # Case 2: battery fitted, successful response
    payload = {
        "errno": 0,
        "msg": "success",
        "result": {"minSoc": 10, "minSocOnGrid": 15},
    }
    all_data_bat = {"addressbook": {"hasBattery": True}, "battery": {}}
    with patch.object(
        sensor.FoxESSApiClient,
        "async_get_battery_settings",
        new_callable=AsyncMock,
        return_value=(sensor.FetchResult.OK, payload, 50),
    ):
        res = await sensor.getOABatterySettings(hass, all_data_bat, "SN1", "key1")
        assert res == sensor.FetchResult.OK
        assert all_data_bat["battery"]["minSoc"] == 10
        assert all_data_bat["battery"]["minSocOnGrid"] == 15

    # Case 3: auth failed
    auth_payload = {"errno": 41808, "msg": "token invalid"}
    with patch.object(
        sensor.FoxESSApiClient,
        "async_get_battery_settings",
        new_callable=AsyncMock,
        return_value=(sensor.FetchResult.AUTH_FAILED, auth_payload, 50),
    ):
        res = await sensor.getOABatterySettings(hass, all_data_bat, "SN1", "key1")
        assert res == sensor.FetchResult.AUTH_FAILED


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_get_oa_work_mode_and_scheduler(hass: HomeAssistant):
    """Verify getOAWorkModeAndScheduler fetches and populates workMode, schedulerEnabled, and schedulerGroups."""
    all_data = {
        "workMode": None,
        "schedulerEnabled": False,
        "schedulerGroups": [],
    }

    wm_payload = {"errno": 0, "result": {"values": {"WorkMode": "SelfUse"}}}
    flag_payload = {"errno": 0, "result": {"enable": 1}}
    groups_payload = {
        "errno": 0,
        "result": {
            "groups": [{"enable": 1, "startHour": 2, "workMode": "ForceCharge"}]
        },
    }

    with patch.object(
        sensor.FoxESSApiClient,
        "async_get_work_mode",
        new_callable=AsyncMock,
        return_value=(sensor.FetchResult.OK, wm_payload, 50),
    ), patch.object(
        sensor.FoxESSApiClient,
        "async_get_scheduler_flag",
        new_callable=AsyncMock,
        return_value=(sensor.FetchResult.OK, flag_payload, 50),
    ), patch.object(
        sensor.FoxESSApiClient,
        "async_get_scheduler_groups",
        new_callable=AsyncMock,
        return_value=(sensor.FetchResult.OK, groups_payload, 50),
    ):
        await sensor.getOAWorkModeAndScheduler(hass, all_data, "SN1", "key1")
        assert all_data["workMode"] == "SelfUse"
        assert all_data["schedulerEnabled"] is True
        assert len(all_data["schedulerGroups"]) == 1
        assert all_data["schedulerGroups"][0]["workMode"] == "ForceCharge"


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_get_oa_work_mode_and_scheduler_skips_force_charge_when_scheduler_supported(
    hass: HomeAssistant,
):
    """Verify getOAWorkModeAndScheduler skips legacy forceChargeTimes when scheduler is supported."""
    all_data = {
        "workMode": None,
        "schedulerEnabled": False,
        "schedulerGroups": [],
        "addressbook": {"function": {"scheduler": True}},
    }

    wm_payload = {"errno": 0, "result": {"values": {"WorkMode": "SelfUse"}}}
    flag_payload = {"errno": 0, "result": {"enable": 1}}
    groups_payload = {
        "errno": 0,
        "result": {
            "groups": [{"enable": 1, "startHour": 2, "workMode": "ForceCharge"}]
        },
    }

    with patch.object(
        sensor.FoxESSApiClient,
        "async_get_work_mode",
        new_callable=AsyncMock,
        return_value=(sensor.FetchResult.OK, wm_payload, 50),
    ) as mock_wm, patch.object(
        sensor.FoxESSApiClient,
        "async_get_scheduler_flag",
        new_callable=AsyncMock,
        return_value=(sensor.FetchResult.OK, flag_payload, 50),
    ) as mock_flag, patch.object(
        sensor.FoxESSApiClient,
        "async_get_scheduler_groups",
        new_callable=AsyncMock,
        return_value=(sensor.FetchResult.OK, groups_payload, 50),
    ) as mock_grp, patch.object(
        sensor.FoxESSApiClient,
        "async_get_force_charge_times",
        new_callable=AsyncMock,
    ) as mock_fct:
        await sensor.getOAWorkModeAndScheduler(hass, all_data, "SN1", "key1")

        assert mock_wm.call_count == 1
        assert mock_flag.call_count == 1
        assert mock_grp.call_count == 1
        assert mock_fct.call_count == 0
        assert all_data["workMode"] == "SelfUse"
        assert all_data["schedulerEnabled"] is True
        assert len(all_data["schedulerGroups"]) == 1
        assert "forceChargeTimes" not in all_data


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_get_oa_work_mode_and_scheduler_legacy_force_charge_polling(
    hass: HomeAssistant,
):
    """Verify getOAWorkModeAndScheduler polls legacy forceChargeTimes when scheduler is False."""
    all_data = {
        "workMode": None,
        "addressbook": {"function": {"scheduler": False}},
    }

    wm_payload = {"errno": 0, "result": {"values": {"WorkMode": "SelfUse"}}}
    fct_payload = {
        "errno": 0,
        "result": [{"enable1": 1, "enable2": 0, "startTime1": {"hour": 1, "minute": 0}}],
    }

    with patch.object(
        sensor.FoxESSApiClient,
        "async_get_work_mode",
        new_callable=AsyncMock,
        return_value=(sensor.FetchResult.OK, wm_payload, 50),
    ) as mock_wm, patch.object(
        sensor.FoxESSApiClient,
        "async_get_scheduler_flag",
        new_callable=AsyncMock,
    ) as mock_flag, patch.object(
        sensor.FoxESSApiClient,
        "async_get_scheduler_groups",
        new_callable=AsyncMock,
    ) as mock_grp, patch.object(
        sensor.FoxESSApiClient,
        "async_get_force_charge_times",
        new_callable=AsyncMock,
        return_value=(sensor.FetchResult.OK, fct_payload, 50),
    ) as mock_fct:
        await sensor.getOAWorkModeAndScheduler(hass, all_data, "SN1", "key1")

        assert mock_wm.call_count == 1
        assert mock_flag.call_count == 0
        assert mock_grp.call_count == 0
        assert mock_fct.call_count == 1
        assert all_data["workMode"] == "SelfUse"
        assert all_data["forceChargeTimes"]["enable1"] == 1
        assert "schedulerGroups" not in all_data


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_get_report_parses_monthly_values_for_today(hass: HomeAssistant):
    """Verify getReport parses monthly report index corresponding to today."""
    import datetime

    now = datetime.datetime.now()
    today_index = now.day

    # Build 31 values where the today_index has 12.34 kWh
    values = [0.0] * 31
    values[today_index - 1] = 12.34

    payload = {
        "errno": 0,
        "msg": "success",
        "result": [
            {"variable": "generation", "values": values},
            {"variable": "feedin", "values": values},
        ],
    }

    all_data = {"report": {}}
    with patch.object(
        sensor.FoxESSApiClient,
        "async_get_report",
        new_callable=AsyncMock,
        return_value=(sensor.FetchResult.OK, payload, 50),
    ):
        res = await sensor.getReport(hass, all_data, "key", "DEV_SN")
        assert res == sensor.FetchResult.OK
        assert all_data["report"]["generation"] == 12.34
        assert all_data["report"]["feedin"] == 12.34


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_reduced_api_calls_report_interval(hass: HomeAssistant):
    """Verify report query executes every 60 minutes when reduceAPICalls is enabled."""
    config = {
        sensor.CONF_NAME: "Reduced Inverter",
        sensor.CONF_DEVICEID: "DEV_RED",
        sensor.CONF_DEVICESN: "SN_RED",
        sensor.CONF_APIKEY: "key_red",
        sensor.CONF_REDUCE_API_CALLS: True,
    }
    mock_add = MagicMock()
    with patch("custom_components.foxess.sensor.DataUpdateCoordinator.async_refresh", new_callable=AsyncMock):
        await sensor._async_setup_foxess(hass, config, mock_add)

    coordinator = mock_add.call_args[0][0][0].coordinator
    update_data = coordinator.update_method

    with (
        patch("custom_components.foxess.sensor.getOADeviceDetail", return_value=sensor.FetchResult.OK) as mock_detail,
        patch("custom_components.foxess.sensor.getRaw", return_value=sensor.FetchResult.OK) as mock_raw,
        patch("custom_components.foxess.sensor.getReport", return_value=sensor.FetchResult.OK) as mock_report,
        patch("custom_components.foxess.sensor.getReportDailyGeneration", return_value=sensor.FetchResult.OK),
        patch("custom_components.foxess.sensor.waitforAPI", new_callable=AsyncMock),
    ):
        def side_effect_detail(h, allData, sn, key):
            allData["addressbook"]["status"] = "1"
            return sensor.FetchResult.OK
        mock_detail.side_effect = side_effect_detail

        # First run (tslice = 0): report is due on startup
        await update_data()
        assert mock_report.call_count == 1

        # Minutes 1 to 59: report should NOT run
        for _ in range(59):
            await update_data()
        assert mock_report.call_count == 1

        # Minute 60 (tslice = 60): report is due
        await update_data()
        assert mock_report.call_count == 2


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_show_unknown_zero_offline_behavior(hass: HomeAssistant):
    """Test show_unknown_zero option when inverter or micro-inverter is offline."""
    coordinator_zero = MagicMock()
    coordinator_zero.config = {sensor.CONF_SHOW_UNKNOWN_ZERO: True}
    coordinator_zero.data = {"online": False, "raw": {}, "reportDailyGeneration": {}, "report": {}}

    power = sensor.FoxESSPower(coordinator_zero, "FoxESS", "DEV1", "PV Power", "pv-power", "pvPower")
    current = sensor.FoxESSCurrent(coordinator_zero, "FoxESS", "DEV1", "PV Current", "pv-current", "pvCurrent")
    volt = sensor.FoxESSVolt(coordinator_zero, "FoxESS", "DEV1", "PV Volt", "pv-volt", "pvVolt")
    power_str = sensor.FoxESSPowerString(coordinator_zero, "FoxESS", "DEV1", "Meter2 Power", "m2", "meterPower2")
    gen = sensor.FoxESSEnergyGenerated(coordinator_zero, "FoxESS", "DEV1", "Energy Generated", "gen", "todayYield")

    # Offline with show_unknown_zero: True -> returns 0.0 / "0"
    assert power.native_value == 0.0
    assert current.native_value == 0.0
    assert volt.native_value == 0.0
    assert power_str.native_value == "0"
    assert gen.native_value is None

    # Now simulate a generation reading while online, then going offline
    coordinator_zero.data["online"] = True
    coordinator_zero.data["reportDailyGeneration"]["todayYield"] = 5.25
    assert gen.native_value == 5.25

    # Goes offline at night -> retains last known value instead of unknown
    coordinator_zero.data["online"] = False
    coordinator_zero.data["reportDailyGeneration"] = {}
    assert gen.native_value == 5.25

    # Compare with default behavior (show_unknown_zero: False)
    coordinator_default = MagicMock()
    coordinator_default.config = {sensor.CONF_SHOW_UNKNOWN_ZERO: False}
    coordinator_default.data = {"online": False, "raw": {}, "reportDailyGeneration": {}, "report": {}}

    power_def = sensor.FoxESSPower(coordinator_default, "FoxESS", "DEV1", "PV Power", "pv-power", "pvPower")
    assert power_def.native_value is None







@pytest.mark.usefixtures("enable_custom_integrations")
async def test_device_detail_accepts_msg_with_full_stop(hass: HomeAssistant):
    """A successful response whose msg reads 'Operation successful.' must parse as OK."""
    response = {
        "errno": 0,
        "msg": "Operation successful.",
        "result": {
            "deviceSN": "SN1",
            "stationName": "Home",
            "hasBattery": True,
            "masterVersion": "1.58",
            "batteryList": [{"batterySN": "B1", "type": "bmu", "capacity": 11520}],
            "function": {"scheduler": True},
            "status": 1,
        },
    }
    allData = {"raw": {}, "addressbook": {}}
    with patch(
        "custom_components.foxess.sensor.FoxESSApiClient.async_get_device_detail",
        new_callable=AsyncMock,
        return_value=(sensor.FetchResult.OK, response, 120),
    ):
        res = await sensor.getOADeviceDetail(hass, allData, "SN1", "key")

    assert res is sensor.FetchResult.OK
    assert allData["addressbook"]["plantName"] == "Home"
    assert allData["addressbook"]["masterVersion"] == "1.58"
    assert isinstance(allData["addressbook"]["batteryList"], list)


def _auth_retry_coordinator(hass: HomeAssistant, devicesn: str):
    """Build a coordinator bound to a config entry for the auth retry tests."""
    config = {
        sensor.CONF_NAME: "Test Inverter",
        sensor.CONF_DEVICEID: devicesn,
        sensor.CONF_DEVICESN: devicesn,
        sensor.CONF_APIKEY: "key_test",
    }
    entry = MockConfigEntry(domain=sensor.DOMAIN, data=config, unique_id=devicesn)
    entry.add_to_hass(hass)
    return sensor.FoxDataUpdateCoordinator(hass, config, config_entry=entry)


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_single_auth_failure_is_retried_on_next_poll(hass: HomeAssistant):
    """A single rejected call must not stop polling; the next poll retries it (#423)."""
    coordinator = _auth_retry_coordinator(hass, "SN_TEST_AUTH_RETRY")

    def detail_ok(h, allData, sn, key):
        allData["addressbook"]["status"] = "1"
        return sensor.FetchResult.OK

    with patch("custom_components.foxess.sensor.getOADeviceDetail", return_value=sensor.FetchResult.AUTH_FAILED) as mock_detail, \
         patch("custom_components.foxess.sensor.getRaw", return_value=sensor.FetchResult.OK) as mock_raw, \
         patch("custom_components.foxess.sensor.getReport", return_value=sensor.FetchResult.OK), \
         patch("custom_components.foxess.sensor.getOABatterySettings", new_callable=AsyncMock), \
         patch("custom_components.foxess.sensor.getReportDailyGeneration", return_value=sensor.FetchResult.OK), \
         patch("custom_components.foxess.sensor.asyncio.sleep", new_callable=AsyncMock):

        with pytest.raises(UpdateFailed):
            await coordinator.async_update_data()
        assert mock_detail.call_count == 1
        assert mock_raw.call_count == 0

        # Next poll, one minute later: the same call is tried again and works
        mock_detail.side_effect = detail_ok
        data = await coordinator.async_update_data()
        assert mock_detail.call_count == 2
        assert mock_raw.call_count == 1
        assert data["online"] is True


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_persistent_auth_failure_requests_reauth(hass: HomeAssistant, freezer):
    """Re-authentication is requested only once the rejection has lasted AUTH_FAILED_GRACE (#423)."""
    coordinator = _auth_retry_coordinator(hass, "SN_TEST_AUTH_PERSIST")

    def detail_ok(h, allData, sn, key):
        allData["addressbook"]["status"] = "1"
        return sensor.FetchResult.OK

    with patch("custom_components.foxess.sensor.getOADeviceDetail", return_value=sensor.FetchResult.AUTH_FAILED) as mock_detail, \
         patch("custom_components.foxess.sensor.getRaw", return_value=sensor.FetchResult.AUTH_FAILED), \
         patch("custom_components.foxess.sensor.getReport", return_value=sensor.FetchResult.OK), \
         patch("custom_components.foxess.sensor.getOABatterySettings", new_callable=AsyncMock), \
         patch("custom_components.foxess.sensor.getReportDailyGeneration", return_value=sensor.FetchResult.OK), \
         patch("custom_components.foxess.sensor.asyncio.sleep", new_callable=AsyncMock):

        with pytest.raises(UpdateFailed):
            await coordinator.async_update_data()

        # Still rejected just before the grace period ends: keep retrying
        freezer.tick(sensor.AUTH_FAILED_GRACE - timedelta(minutes=1))
        with pytest.raises(UpdateFailed):
            await coordinator.async_update_data()

        # Still rejected once the grace period has passed: ask for re-authentication
        freezer.tick(timedelta(minutes=1))
        with pytest.raises(ConfigEntryAuthFailed):
            await coordinator.async_update_data()

        # A successful call clears the record, so a later rejection is retried again
        mock_detail.side_effect = detail_ok
        with pytest.raises(UpdateFailed):
            await coordinator.async_update_data()
        assert "SN_TEST_AUTH_PERSIST" in sensor.auth_failed_since


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_daily_generation_auth_failure_is_retried(hass: HomeAssistant):
    """A rejected daily generation call is retried instead of stopping polling (#423)."""
    coordinator = _auth_retry_coordinator(hass, "SN_TEST_AUTH_DAILY")

    with patch("custom_components.foxess.sensor.getOADeviceDetail", return_value=sensor.FetchResult.OK), \
         patch("custom_components.foxess.sensor.getReportDailyGeneration", return_value=sensor.FetchResult.AUTH_FAILED) as mock_gen, \
         patch("custom_components.foxess.sensor.asyncio.sleep", new_callable=AsyncMock):

        with pytest.raises(UpdateFailed):
            await coordinator.async_update_data()

        mock_gen.return_value = sensor.FetchResult.OK
        await coordinator.async_update_data()
        assert mock_gen.call_count == 2
        assert "SN_TEST_AUTH_DAILY" not in sensor.auth_failed_since


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_daily_generation_auth_failure_retries_same_slot(hass: HomeAssistant):
    """A rejected daily generation call must not drop the poll slot it ran in (#423)."""
    devicesn = "SN_TEST_AUTH_DAILY_SLOT"
    coordinator = _auth_retry_coordinator(hass, devicesn)

    with patch("custom_components.foxess.sensor.getOADeviceDetail", return_value=sensor.FetchResult.OK) as mock_detail, \
         patch("custom_components.foxess.sensor.getReportDailyGeneration", return_value=sensor.FetchResult.AUTH_FAILED) as mock_gen, \
         patch("custom_components.foxess.sensor.asyncio.sleep", new_callable=AsyncMock):

        with pytest.raises(UpdateFailed):
            await coordinator.async_update_data()
        # The rejection came before the main poll, so the slot is still to be done
        assert mock_detail.call_count == 0
        assert sensor.timeslice[devicesn] == sensor.RETRY_NEXT_SLOT

        # Next poll, one minute later: the same slot runs and device detail is fetched
        mock_gen.return_value = sensor.FetchResult.OK
        await coordinator.async_update_data()
        assert mock_gen.call_count == 2
        assert mock_detail.call_count == 1
