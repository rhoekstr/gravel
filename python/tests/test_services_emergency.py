"""Which hospitals have an emergency department. Names and addresses are the kinds real lists hold."""

import io
import itertools
import warnings

import numpy as np
import pytest

pd = pytest.importorskip("pandas")

from gravel import services  # noqa: E402
from gravel.services import us  # noqa: E402
from gravel.services._medicare import _same_street, _street  # noqa: E402

ACUTE, CRITICAL = "Acute Care Hospitals", "Critical Access Hospitals"
COUNTED = "emergency department"
UNLISTED = "not found on Medicare's list"


def _hospitals(*rows, service="hospital", apart=0.001):
    """``(id, name, address)`` rows, ``apart`` degrees from each other."""
    return services.Facilities.from_records(
        [{"id": i, "name": n, "address": a, "lat": 35 + k * apart, "lon": -83.0}
         for k, (i, n, a) in enumerate(rows)],
        service=service, source="Test list", date="2024-05-01")


def _medicare(*rows):
    """``(id, name, street, city, zip, type, answer)`` rows in North Carolina, and one far away."""
    return pd.DataFrame(
        [(i, n, s, c, "NC", z, t, e) for i, n, s, c, z, t, e in rows]
        + [("670001", "FARAWAY CLINIC", "1 FAR ST", "WACO", "TX", "76701", ACUTE, "No")],
        columns=["Facility ID", "Facility Name", "Address", "City/Town", "State", "ZIP Code",
                 "Hospital Type", "Emergency Services"])


def _visits(**scores):
    return pd.DataFrame([{"Facility ID": i.strip("_"), "Measure ID": "EDV", "Score": s}
                         for i, s in scores.items()])


def _run(hospitals, medicare, **options):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        return us.emergency_departments(hospitals, medicare, released="2026-10-26", **options)


def _decisions(result):
    return result.matches.set_index("id")["decision"].to_dict()


HARRIS = ("h", "Harris Regional Hospital", "68 Hospital Road, Sylva, NC 28779")
M_HARRIS = ("340016", "HARRIS REGIONAL HOSPITAL", "68 HOSPITAL RD", "SYLVA", "28779", ACUTE, "Yes")


def test_an_emergency_department_is_kept_with_its_location_and_source():
    r = _run(_hospitals(HARRIS), _medicare(M_HARRIS))
    row = r.facilities.table.iloc[0]
    assert (row["id"], row["service"], row["source"]) == ("h", "emergency_department", "Test list")
    assert row["date"] == pd.Timestamp("2024-05-01")
    m = r.matches.iloc[0]
    assert (m["matched_by"], m["medicare_id"], m["evidence"]) == (
        "address", "340016", "Medicare says yes")
    assert m["medicare_address"] == "68 HOSPITAL RD, SYLVA, NC 28779"
    assert r.released == pd.Timestamp("2026-10-26")
    assert "1 of 1 listed hospitals have an emergency department" in r.summary()
    assert "2026-10-26" in r.summary() and "1 of 1" in repr(r)


@pytest.mark.parametrize(("ours", "theirs"), [
    ("3990 East US Highway 64 Alternate", "3990 EAST US HIGHWAY 64 ALT"),
    ("1 General Street", "ONE GENERAL STREET"),
    ("300 East 12th Street", "P O BOX 108, 300 EAST 12TH ST"),
    ("124 One Center Court", "124 CENTER COURT PO BOX 1209"),
    ("742 Middle Creek Road", "742 MIDDLECREEK ROAD"),
    ("433 McAllister Road", "433 MCALISTER RD"),
    ("3535 South Interstate 35 East", "3535 SOUTH I35 EAST"),
    ("7900 Farm To Market Road 1826", "7900 FM 1826"),
    ("325 11th Avenue", "325 ELEVENTH AVE"),
    ("N2950 State Highway 67", "N2950 STATE ROAD 67"),
    ("55 Whitcher Street Suite 350", "55 WHITCHER ST"),
])
def test_two_ways_to_write_one_address(ours, theirs):
    assert _same_street(_street(ours), _street(theirs))


@pytest.mark.parametrize(("ours", "theirs"), [
    ("401 8th Street", "401 9th Street"),
    ("100 Hospital Drive", "102 Hospital Drive"),
    ("300 1st Avenue", "300 LONGWOOD AVENUE"),
    ("1200 Highway 64", "1200 HIGHWAY 74"),
    ("Hospital Road", "HOSPITAL ROAD"),   # no house number
    ("", "68 HOSPITAL RD"),
])
def test_different_addresses_stay_different(ours, theirs):
    assert not _same_street(_street(ours), _street(theirs))


def test_a_renamed_hospital_is_matched_by_address():
    r = _run(_hospitals(("p", "Mountain Area Medical", "68 Hospital Road, Sylva, NC 28779")),
             _medicare(M_HARRIS))
    assert _decisions(r) == {"p": COUNTED}
    assert r.matches["name_agreement"].iloc[0] == 0


@pytest.mark.parametrize("address", [
    "68 Hospital Road, Franklin, NC 28734",          # every town has a Hospital Road
    "68 South Hospital Road, Sylva, NC 28779"])
def test_an_address_that_only_partly_agrees_needs_the_name_too(address):
    record = _medicare((*M_HARRIS[:2], "68 N HOSPITAL RD", *M_HARRIS[3:]))
    r = _run(_hospitals(("p", "Angel Medical Center", address)), record)
    assert _decisions(r) == {"p": UNLISTED}
    assert r.possible.table["id"].tolist() == ["p"]
    assert _decisions(_run(_hospitals(("p", HARRIS[1], address)), record)) == {"p": COUNTED}


def test_a_name_match_needs_the_same_town_and_a_clear_winner():
    cherokee = ("c", "Cherokee Indian Hospital", "1 Hospital Road, Cherokee, NC 28719")
    record = ("340156", "CHEROKEE INDIAN HOSPITAL AUTHORITY", "CALLER BOX C268", "CHEROKEE", "28719",
              ACUTE, "Yes")
    r = _run(_hospitals(cherokee), _medicare(record))
    assert r.matches["matched_by"].tolist() == ["name"] and len(r.facilities) == 1
    elsewhere = (*record[:3], "WILMINGTON", "28401", *record[5:])
    assert len(_run(_hospitals(cherokee), _medicare(elsewhere)).facilities) == 0
    twin = ("349999", *record[1:])
    r = _run(_hospitals(cherokee), _medicare(record, twin))
    assert len(r.facilities) == 0 and "not found" in _decisions(r)["c"]


def test_a_rehabilitation_hospital_does_not_borrow_a_general_hospitals_name():
    r = _run(_hospitals(("r", "Harris Regional Rehabilitation Hospital", "9 Elm St, Sylva, NC 28779")),
             _medicare(M_HARRIS))
    assert _decisions(r)["r"] == "not found on Medicare's list, with a specialty in the name"
    assert len(r.possible) == 0
    assert r.matches["medicare_name"].tolist() == ["HARRIS REGIONAL HOSPITAL"]  # shown to check
    assert r.matches["evidence"].isna().all()


def test_a_second_campus_is_set_aside_not_counted():
    r = _run(_hospitals(("west", "Harris Regional Hospital", "9 Elm St, Sylva, NC 28779"), HARRIS),
             _medicare(M_HARRIS))
    assert _decisions(r)["h"] == COUNTED and "another site" in _decisions(r)["west"]
    # Unless you know better, and saying so does not cost the main campus its place.
    r = _run(_hospitals(("west", "Harris Regional Hospital", "9 Elm St, Sylva, NC 28779"), HARRIS),
             _medicare(M_HARRIS), same_as={"west": "340016"})
    assert set(_decisions(r).values()) == {COUNTED}


def test_unsettled_hospitals_are_offered_as_a_second_list():
    r = _run(_hospitals(HARRIS, ("west", HARRIS[1], "9 Elm St, Sylva, NC 28779"),
                        ("new", "Brand New Hospital", "5 Oak St, Sylva, NC 28779"),
                        ("rehab", "Sylva Rehabilitation Hospital", "6 Oak St, Sylva, NC 28779"),
                        ("spine", "Spine Center", "2 Elm St, Sylva, NC 28779")),
             _medicare(M_HARRIS, ("340002", "SPINE CENTER", "2 ELM ST", "SYLVA", "28779", ACUTE, "No")),
             visits=_visits(_340016="high", _340002="Not Available"))
    assert r.facilities.table["id"].tolist() == ["h"]
    assert r.possible.table["id"].tolist() == ["h", "west", "new"]
    assert r.possible.services == ("emergency_department",)
    assert r.possible.rejected["id"].tolist() == ["rehab", "spine"]
    assert "2 of those left out could have one" in r.summary()


def test_no_matched_hospital_is_lost_whatever_the_order():
    rows = [("west", HARRIS[1], "9 Elm St, Sylva, NC 28779"), HARRIS,
            ("wing", "Sylva Heart Pavilion", HARRIS[2]), ("w2", HARRIS[1], "4 Oak St, Sylva, NC 28779")]
    for order in itertools.permutations(rows):
        r = _run(_hospitals(*order), _medicare(M_HARRIS))
        assert r.facilities.table["id"].tolist() == ["h"]


def test_two_records_at_one_address_count_once():
    r = _run(_hospitals(("wing", "Sylva Heart Pavilion", HARRIS[2]), HARRIS), _medicare(M_HARRIS))
    assert _decisions(r) == {"wing": "at the same address as one already counted", "h": COUNTED}


def test_a_no_is_checked_against_reported_visits():
    listed, record = _hospitals(HARRIS), _medicare((*M_HARRIS[:6], "No"))
    with pytest.warns(UserWarning, match="Harris Regional Hospital.*often wrong; pass visits="):
        r = us.emergency_departments(listed, record, released="2026-10-26")
    assert _decisions(r)["h"].startswith("without emergency services")
    assert r.possible.table["id"].tolist() == ["h"]  # not checked, so not ruled out
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        r = us.emergency_departments(
            listed, record, released="2026-10-26", visits=_visits(_340016="medium"))
    assert _decisions(r)["h"] == COUNTED
    assert r.matches["evidence"].tolist() == ["reported emergency visits"]
    r = _run(listed, record, visits=_visits(_340016="Not Available", _670001="high"))
    assert _decisions(r)["h"] == "without emergency services, by Medicare's list"
    assert len(r.possible) == 0


@pytest.mark.parametrize("scores", [
    {"_340016": "high"}, {"_340016": "high", "_343300": "Not Available"}])
def test_a_no_the_visits_file_cannot_check_stays_unsettled(scores):
    # Medicare has no emergency figures for any children's hospital.
    record = _medicare(M_HARRIS, ("343300", "SYLVA CHILDREN'S HOSPITAL", "4 ELM ST", "SYLVA", "28779",
                                  "Childrens", "No"))
    r = _run(_hospitals(HARRIS, ("c", "Sylva Children's Hospital", "4 Elm St, Sylva, NC 28779")),
             record, visits=_visits(**scores))
    assert _decisions(r)["c"] == (
        "without emergency services, by a Medicare answer that could not be checked")
    assert r.facilities.table["id"].tolist() == ["h"] and len(r.possible) == 2


def test_a_specialty_hospital_does_not_stand_in_for_its_host():
    guest = ("s", "Select Specialty Hospital - Sylva", "68 Hospital Road Floor 7, Sylva, NC 28779")
    host = ("h", HARRIS[1], "70 Hospital Road, Sylva, NC 28779")
    for rows in ((guest, host), (host, guest)):
        r = _run(_hospitals(*rows), _medicare(M_HARRIS))
        assert _decisions(r) == {"h": COUNTED, "s": UNLISTED + ", with a specialty in the name"}
    r = _run(_hospitals(("n", "Harris Hospital and Nursing Home", HARRIS[2])), _medicare(M_HARRIS))
    assert _decisions(r) == {"n": COUNTED}


def test_two_places_with_one_address_do_not_depend_on_the_order():
    rows = [("a", HARRIS[1], HARRIS[2]), ("b", HARRIS[1], HARRIS[2])]
    for order in (rows, rows[::-1]):
        r = _run(_hospitals(*order, apart=0.1), _medicare(M_HARRIS))
        assert _decisions(r) == {
            "a": COUNTED, "b": "at the address of one already counted, but placed over 1 km away"}
        assert len(r.possible) == 2


def _placed(*rows):
    """``(id, name, address, lat)`` rows."""
    return services.Facilities.from_records(
        [{"id": i, "name": n, "address": a, "lat": lat, "lon": -83.0, "date": d}
         for i, n, a, lat, d in rows], service="hospital", source="Test list")


def test_of_two_places_with_one_address_the_one_near_the_city_counts():
    far = ("far", HARRIS[1], HARRIS[2], 36.0, "2025-01-01")
    right = ("right", HARRIS[1], HARRIS[2], 35.01, "2015-01-01")
    other = ("o", "Brand New Hospital", "5 Oak St, Sylva, NC 28779", 35.0, "2015-01-01")
    with pytest.warns(UserWarning, match="listed more than once, over 1 km apart: Harris"):
        us.emergency_departments(_placed(far, right, other), _medicare(M_HARRIS), released="2026-10-26")
    for order in itertools.permutations((far, right, other)):
        r = _run(_placed(*order), _medicare(M_HARRIS))
        assert r.facilities.table["id"].tolist() == ["right"]
        assert set(r.possible.table["id"]) == {"right", "far", "o"}
        # Naming one settles it, either way.
        r = _run(_placed(*order), _medicare(M_HARRIS), same_as={"far": "340016"})
        assert r.facilities.table["id"].tolist() == ["far"]
        assert "right" not in set(r.possible.table["id"])


def test_an_exact_address_beats_a_partial_one_with_a_closer_name():
    exact = ("340010", "OAKWOOD HEALTH", "77 CLINIC RD", "FRANKLIN", "28734", ACUTE, "Yes")
    partial = ("340011", "HARLAN REGIONAL MEDICAL CENTER", "77 CLINIC RD", "SYLVA", "28779", ACUTE, "No")
    r = _run(_hospitals(("m", "Macon Regional Medical Center", "77 Clinic Road, Franklin, NC 28734")),
             _medicare(partial, exact))
    assert r.matches["medicare_id"].tolist() == ["340010"] and _decisions(r) == {"m": COUNTED}


def test_medicare_hospitals_sharing_an_address_are_still_reported_missing():
    unit = ("344002", "SYLVA BEHAVIORAL HEALTH", M_HARRIS[2], "SYLVA", "28779", "Psychiatric", "Yes")
    twin = ("340099", "HARRIS REGIONAL HOSPITAL INC", *M_HARRIS[2:])
    mine = _hospitals(("u", "Sylva Behavioral Health", HARRIS[2]))
    assert _run(mine, _medicare(M_HARRIS, unit)).missing["medicare_id"].tolist() == ["340016"]
    assert len(_run(_hospitals(HARRIS), _medicare(M_HARRIS, twin)).missing) == 0


def test_every_type_can_be_counted():
    record = _medicare(("344003", "HARTGROVE", "5 ROOSEVELT RD", "SYLVA", "28779", "Psychiatric", "Yes"))
    listed = _hospitals(("b", "Oak Behavioral Health System", "5 Roosevelt Road, Sylva, NC 28779"))
    assert _decisions(_run(listed, record)) == {"b": "of a type you left out (Psychiatric)"}
    assert _decisions(_run(listed, record, leave_out=())) == {"b": COUNTED}


def test_a_sister_hospital_with_a_similar_name_is_not_a_match():
    others = [(f"3410{i:02}", "HOSPITAL", f"{i} OAK ST", "SYLVA", "28779", ACUTE, "No") for i in range(60)]
    r = _run(_hospitals(("m", "Methodist Westover Hills Hospital", "9 Pine St, Sylva, NC 28779")),
             _medicare(("340003", "WESTOVER HILLS BAPTIST HOSPITAL", "5 ELM ST", "SYLVA", "28779",
                        ACUTE, "Yes"), *others))
    assert _decisions(r) == {"m": UNLISTED}


def test_a_site_of_a_hospital_that_does_not_count_is_not_offered():
    r = _run(_hospitals(("a", "Pine Grove Hospital", "1 Elm St, Sylva, NC 28779"),
                        ("b", "Pine Grove Hospital", "9 Oak St, Sylva, NC 28779")),
             _medicare(("344001", "PINE GROVE HOSPITAL", "1 ELM ST", "SYLVA", "28779",
                        "Psychiatric", "Yes")))
    assert len(r.possible) == 0


def test_ids_and_zip_codes_that_became_decimals():
    record = _medicare((*M_HARRIS[:6], "No")).astype({"Facility ID": float, "ZIP Code": float})
    r = _run(_hospitals(HARRIS), record, visits=pd.DataFrame(
        [{"Facility ID": 340016.0, "Measure ID": "EDV", "Score": "low"}]))
    assert _decisions(r) == {"h": COUNTED}
    assert r.matches["medicare_id"].tolist() == ["340016"]
    with pytest.raises(ValueError, match="visits file has none of the hospitals"):
        _run(_hospitals(HARRIS), record, visits=_visits(_999999="low"))


def test_a_one_state_file_is_pointed_out():
    with pytest.warns(UserWarning, match="covers one state"):
        us.emergency_departments(_hospitals(HARRIS), _medicare(M_HARRIS).iloc[:1], released="2026-10-26")


def test_critical_access_hospitals_must_have_one():
    r = _run(_hospitals(HARRIS), _medicare((*M_HARRIS[:5], CRITICAL, "No")))
    assert r.matches["evidence"].tolist() == ["required for its type"] and len(r.facilities) == 1


def test_psychiatric_hospitals_are_left_out_unless_asked_for():
    record = _medicare((*M_HARRIS[:5], "Psychiatric", "Yes"))
    r = _run(_hospitals(HARRIS), record)
    assert _decisions(r)["h"] == "of a type you left out (Psychiatric)" and not len(r.missing)
    assert len(_run(_hospitals(HARRIS), record, leave_out=()).facilities) == 1
    with pytest.raises(ValueError, match="no hospital type Surgical; choose from"):
        _run(_hospitals(HARRIS), record, leave_out="Surgical")


def test_no_answer_is_not_a_no():
    other = ("340999", "OTHER", "1 A ST", "SYLVA", "28779", ACUTE, "Yes")
    r = _run(_hospitals(HARRIS), _medicare((*M_HARRIS[:6], None), other))
    assert _decisions(r)["h"] == "with no answer on Medicare's list"


def test_what_was_left_out_is_listed_with_a_reason():
    lost = ("x", "Lost Hospital", None)
    r = _run(_hospitals(HARRIS, lost), _medicare(M_HARRIS))
    assert r.facilities.rejected[["id", "reason"]].to_numpy().tolist() == [
        ["x", "with no address that could be read"]]
    assert "set aside: 1 with no address that could be read" in r.facilities.summary()
    assert "left out: 1 with no address" in r.summary()
    rehab = _hospitals(("s", "Sylva Rehabilitation Hospital", None))
    assert len(_run(rehab, _medicare(M_HARRIS)).possible) == 0
    with pytest.warns(UserWarning, match="1 of 2 hospitals have no address"):
        us.emergency_departments(_hospitals(HARRIS, lost), _medicare(M_HARRIS), released="2026-10-26")


def test_hospitals_only_medicare_has_are_reported():
    near = ("341305", "SWAIN COUNTY HOSPITAL", "45 PLATEAU ST", "BRYSON CITY", "28713", CRITICAL, "Yes")
    far = ("340001", "FAR HOSPITAL", "1 SEA ST", "WILMINGTON", "28401", ACUTE, "Yes")
    none = ("340002", "SPINE CENTER", "2 ELM ST", "SYLVA", "28779", ACUTE, "No")
    r = _run(_hospitals(HARRIS), _medicare(M_HARRIS, near, far, none))
    assert r.missing["medicare_id"].tolist() == ["341305"]
    assert "1 more on Medicare's list nearby" in r.summary()


def test_settling_a_match_yourself():
    listed = _hospitals(("x", "Old Name", "1 Nowhere, Sylva, NC 28779"), HARRIS)
    r = _run(listed, _medicare(M_HARRIS), same_as={"x": 340016, "h": None})
    assert _decisions(r) == {"x": COUNTED, "h": "not found on Medicare's list"}
    assert r.matches["matched_by"].tolist()[0] == "you"
    with pytest.raises(KeyError, match="no facility with id 'zzz'"):
        _run(listed, _medicare(M_HARRIS), same_as={"zzz": "340016"})
    with pytest.raises(ValueError, match="no facility '1'"):
        _run(listed, _medicare(M_HARRIS), same_as={"x": "1"})


def test_files_from_different_releases(tmp_path):
    record = _medicare(("034001", *M_HARRIS[1:3], "Sylva", "01234", ACUTE, "Yes"))
    listed = _hospitals((*HARRIS[:2], "68 Hospital Road, Sylva, NC 01234"))
    names = {
        "2023": ["Facility ID", "Facility Name", "Address", "City", "State", "ZIP Code",
                 "Hospital Type", "Emergency Services"],
        "api": ["facility_id", "facility_name", "address", "citytown", "state", "zip_code",
                "hospital_type", "emergency_services"],
    }
    for release, columns in names.items():
        path = tmp_path / f"{release}.csv"
        # Spreadsheets drop leading zeros and write a byte-order mark.
        text = record.set_axis(columns, axis=1).to_csv(index=False).replace("034001", "34001")
        path.write_text(text.replace("01234", "1234"), encoding="utf-8-sig")
        r = _run(listed, path)
        assert r.matches["medicare_id"].tolist() == ["034001"] and len(r.facilities) == 1
        stamp = r.facilities.provenance[-1]
        assert stamp.endpoint == path.name and str(tmp_path) not in r.facilities.summary()
    assert len(_run(listed, str(path), visits=io.StringIO(
        "Facility ID,Measure ID,Score,Sample\n034001,EDV,low,\n")).facilities) == 1


def test_the_wrong_file_is_explained():
    listed, record = _hospitals(HARRIS), _medicare(M_HARRIS)
    with pytest.raises(ValueError, match="'emergency services' column.*Hospital General Information"):
        _run(listed, record.drop(columns="Emergency Services"))
    with pytest.raises(ValueError, match="'measure id' column.*Timely and Effective Care"):
        _run(listed, record, visits=record)
    with pytest.raises(ValueError, match="no emergency department measures"):
        _run(listed, record, visits=_visits(_340016="1").assign(**{"Measure ID": "SEP_1"}))
    with pytest.raises(ValueError, match="no usable rows"):
        _run(listed, record.assign(**{"Emergency Services": None}))
    with pytest.raises(ValueError, match="in the future"):
        us.emergency_departments(listed, record, released="2199-01-01")
    with pytest.raises(ValueError, match="not a readable date"):
        us.emergency_departments(listed, record, released="soon")
    with pytest.raises(TypeError, match="must be a Facilities list"):
        us.emergency_departments(listed.table, record, released="2026-10-26")


def test_other_services_and_corrections_pass_through():
    stations = _hospitals(("s", "Station 1", "1 Main St, Sylva, NC 28779"), service="fire_station")
    listed = services.combine(_hospitals(HARRIS), stations).correct(
        "h", 35.4, -83.2, source="Visit", date="2026-01-01", address=HARRIS[2])
    r = _run(listed, _medicare(M_HARRIS))
    assert r.facilities.services == ("emergency_department",) and len(r.matches) == 1
    assert len(r.facilities.corrections) == 1 and r.facilities.table["source"].tolist() == ["Visit"]
    both = services.combine(r.facilities, stations)
    assert both.services == ("emergency_department", "fire_station")


def test_an_empty_list_is_not_an_error():
    r = _run(services.Facilities.from_records([]), _medicare(M_HARRIS))
    assert len(r.facilities) == 0 and r.summary().startswith("0 of 0")


def test_access_to_emergency_departments():
    """A road with a clinic at one end and the emergency department at the other."""
    import gravel

    graph = gravel.Graph.from_coo(
        3, np.array([0, 1, 1, 2], np.uint32), np.array([1, 0, 2, 1], np.uint32), np.full(4, 600.0),
        np.array([[35.0, -83.0], [35.01, -83.0], [35.02, -83.0]]))
    listed = _hospitals(("rehab", "Sylva Rehab Hospital", "1 Elm St, Sylva, NC 28779"), HARRIS)
    listed = listed.correct("h", 35.02, -83.0, source="x", date="2026-01-01", address=HARRIS[2])
    people = services.Population.from_records(
        [{"id": "p", "lat": 35.0, "lon": -83.0, "population": 100}], source="Test", date="2020-04-01")
    ers = _run(listed, _medicare(M_HARRIS)).facilities
    everyone = services.access(graph, listed, people)
    emergency = services.access(graph, ers, people)
    assert everyone.minutes_before["hospital"][0] == pytest.approx(0, abs=0.1)
    assert emergency.minutes_before["emergency_department"][0] == pytest.approx(20, abs=0.2)
    assert emergency.direction["emergency_department"] == "to"
