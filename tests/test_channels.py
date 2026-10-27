import pytest

from stoersucher.channels import Channel, ChannelPlan, get_plan, get_plans, register_plan


def test_wlan():
    plan = get_plan("wifi")
    assert len(plan.channels) == 14
    ch1, ch13, ch14 = plan.channels[0], plan.channels[12], plan.channels[13]
    assert (ch14.f_low_mhz, ch14.f_high_mhz, ch14.style) == (2473, 2495, "extended") and "Japan" in ch14.note
    assert ch1.f_center_mhz == 2412 and ch1.f_high_mhz - ch1.f_low_mhz == 20
    assert ch13.f_center_mhz == 2472


def test_bluetooth():
    plan = get_plan("bluetooth")
    classic = [c for c in plan.channels if c.label.startswith("BT ")]
    assert len(classic) == 79
    assert classic[0].f_center_mhz == 2402 and classic[-1].f_center_mhz == 2480
    adv = {c.label: c.f_center_mhz for c in plan.channels if c.highlight}
    assert adv == {"BLE 37": 2402, "BLE 38": 2426, "BLE 39": 2480}


def test_zigbee():
    plan = get_plan("zigbee")
    assert len(plan.channels) == 16
    assert plan.channels[0].f_center_mhz == 2405 and plan.channels[-1].f_center_mhz == 2480


def test_qo100():
    ch = get_plan("qo100").channels[0]
    assert (ch.f_low_mhz, ch.f_high_mhz) == (2400.0, 2409.5)


def test_erweiterbar_und_serialisierbar():
    register_plan(ChannelPlan("test", "Test", "#000", [Channel("X", 2450, 2452)]))
    assert any(p.id == "test" for p in get_plans())
    d = get_plan("test").to_dict()
    assert d["channels"][0]["f_center_mhz"] == pytest.approx(2451)
