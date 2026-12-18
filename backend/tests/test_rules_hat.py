import pytest

from app.rules import ana_hat, hat_uygun, select_vehicles


@pytest.mark.parametrize("hat,hatlar,beklenen", [
    ("114-1", {"114"}, True), ("114", {"114"}, True), ("115-4", {"114", "115"}, True),
    ("104-1", {"104", "105"}, True), ("105-3", {"104", "105"}, True),
    ("114-1", {"114-1"}, True),                       # tam eşleşme hâlâ çalışır
    ("114-2", {"114-1"}, False),                      # tam hat tanımlıysa kardeş alt hat girmez
    ("1140", {"114"}, False), ("2114", {"114"}, False), ("1141-1", {"114"}, False),   # substring eşleşmez
    ("101", {"114", "115"}, False), (None, {"114"}, False), ("", {"114"}, False)])
def test_hat_uygun(hat, hatlar, beklenen):
    assert hat_uygun(hat, hatlar) is beklenen


def test_ana_hat():
    assert ana_hat("114-1") == "114" and ana_hat(" 104 ") == "104" and ana_hat(None) == ""


def test_bildirim_ana_hat_numarasiyla_secer():
    arr = {"stale": False, "canli": [
        {"hat_no": "104-1", "dakika": 4, "arac_no": "a"}, {"hat_no": "101", "dakika": 2, "arac_no": "b"},
        {"hat_no": "115-4", "dakika": 7, "arac_no": "c"}]}
    assert [v["arac_no"] for v in select_vehicles(arr, {"104", "115"}, 10)] == ["a", "c"]
