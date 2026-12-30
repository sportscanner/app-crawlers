from sportscanner.insights.planning import court_setting, courts_proposed, summarise


def test_courts_proposed_parses_common_phrasings():
    assert (
        courts_proposed(
            "Provision of 12no. padel courts within 2no. buildings", "padel"
        )
        == 12
    )
    assert courts_proposed("erection of seven padel courts and lighting", "padel") == 7
    assert courts_proposed("Installation of 2 x padel courts", "padel") == 2
    assert (
        courts_proposed(
            "three new covered padel courts and two outdoor padel courts", "padel"
        )
        == 5
    )
    assert courts_proposed("Installation of a padel court with fencing", "padel") == 1
    assert courts_proposed("Change of use to padel centre", "padel") is None


def test_court_setting():
    assert court_setting("padel courts with canopy over") == "covered"
    assert court_setting("change of use of warehouse to indoor padel") == "indoor"
    assert court_setting("two outdoor padel courts with floodlights") == "outdoor"
    assert court_setting("two padel courts with floodlights") == "unknown"


def test_summary_approval_rate_counts_only_decided():
    records = [
        {
            "uid": "1",
            "area_name": "Hackney",
            "app_state": "Permitted",
            "start_date": "2026-01-10",
            "decided_date": "2026-03-01",
            "description": "3 padel courts",
        },
        {
            "uid": "2",
            "area_name": "Hackney",
            "app_state": "Conditions",
            "start_date": "2026-02-10",
            "decided_date": "2026-04-01",
            "description": "2 padel courts",
        },
        {
            "uid": "3",
            "area_name": "Ealing",
            "app_state": "Rejected",
            "start_date": "2026-03-10",
            "decided_date": "2026-05-01",
            "description": "4 padel courts",
        },
        {
            "uid": "4",
            "area_name": "Ealing",
            "app_state": "Undecided",
            "start_date": "2026-09-10",
            "decided_date": None,
            "description": "6 padel courts",
        },
        {
            "uid": "5",
            "area_name": "Ealing",
            "app_state": "Withdrawn",
            "start_date": "2026-04-10",
            "decided_date": None,
            "description": "1 padel court",
        },
    ]
    summary = summarise(records, "padel")
    assert summary["total_applications"] == 5
    assert summary["approval_rate"] == 2 / 3
    assert summary["courts_proposed"] == 16
    assert summary["courts_in_pipeline"] == 3 + 2 + 6
    assert summary["by_borough"][0]["borough"] == "Ealing"
    assert summary["applications"][0]["reference"] == "4"


def test_summary_counts_duplicate_registrations_once():
    record = {
        "area_name": "Tower Hamlets",
        "app_state": "Undecided",
        "start_date": "2026-10-14",
        "decided_date": None,
        "description": "Seven  padel courts",
    }
    summary = summarise(
        [
            {**record, "uid": "PA/26/01756"},
            {**record, "uid": "PA/26/01757", "description": "seven padel courts"},
        ],
        "padel",
    )
    assert summary["total_applications"] == 1
    assert summary["courts_proposed"] == 7


def test_only_organisation_names_are_surfaced():
    from sportscanner.insights.planning import _organisation

    assert _organisation("Cestari Architects Ltd") == "Cestari Architects Ltd"
    assert _organisation("  Padel Social Club  ") == "Padel Social Club"
    assert _organisation("Jane Doe") is None
    assert _organisation("See source") is None
    assert _organisation(None) is None


def test_area_search_scopes_by_planning_authority():
    from sportscanner.insights.planning import _area_search_params

    assert _area_search_params("padel", "London")["auth"] == "London"
    assert _area_search_params("padel", "Manchester")["auth"] == "Manchester"
    assert _area_search_params("padel", "Manchester")["search"] == "padel"


def test_snapshot_serves_a_uk_site_without_calling_planit(monkeypatch):
    from sportscanner.insights import planning

    def fail(*args, **kwargs):
        raise AssertionError("live PlanIt should not be called when a snapshot exists")

    monkeypatch.setattr(planning, "_fetch_records", fail)
    summary = planning.planning_summary("padel", 51.71, -0.06, 2.5)
    assert summary is not None
    assert summary["snapshot"] is True
    assert summary["scope"] == "2.5 miles around the pin"
    assert summary["total_applications"] > 0


def test_snapshot_applications_have_dates_and_coordinates():
    from sportscanner.insights.planning import _snapshot

    snapshot = _snapshot("padel")
    assert snapshot is not None
    assert snapshot["applications"]
    for application in snapshot["applications"]:
        assert application["latitude"] is not None
        assert application["longitude"] is not None
        assert application["submitted"] is None or hasattr(
            application["submitted"], "year"
        )


def test_summary_marks_a_truncated_uk_scope():
    summary = summarise(
        [], "padel", scope="5 miles around the pin", total_available=12000
    )
    assert summary["scope"] == "5 miles around the pin"
    assert summary["total_available"] == 12000
    assert summary["truncated"] is True


def test_summary_flags_partial_authority_coverage():
    summary = summarise(
        [],
        "padel",
        scope="3 miles around the pin",
        authorities=["Manchester", "Salford"],
        failed_authorities=["Salford"],
    )
    assert summary["partial"] is True
    assert summary["authorities"] == ["Manchester", "Salford"]
    assert summary["failed_authorities"] == ["Salford"]


def test_fetch_records_defaults_to_london_and_searches_each_nearby_authority(
    monkeypatch,
):
    from sportscanner.insights import planning

    calls = []

    def fake_area(topic, authority):
        calls.append(authority)
        return [{"uid": authority}], 1

    monkeypatch.setattr(planning, "_fetch_area", fake_area)
    monkeypatch.setattr(
        planning,
        "_nearby_authorities",
        lambda lat, lon, radius: ["Manchester", "Salford"],
    )

    assert planning._fetch_records("padel") == ([{"uid": "London"}], 1, ["London"], [])
    assert calls == ["London"]

    records, total, authorities, failed = planning._fetch_records(
        "padel", 53.4808, -2.2426, 3
    )
    assert [record["uid"] for record in records] == ["Manchester", "Salford"]
    assert (total, authorities, failed) == (2, ["Manchester", "Salford"], [])


def test_summary_top_agents_and_approved_courts_by_year():
    records = [
        {
            "uid": "1",
            "area_name": "Ealing",
            "app_state": "Permitted",
            "start_date": "2025-01-10",
            "decided_date": "2025-03-01",
            "description": "4 padel courts",
            "other_fields": {
                "agent_name": "Court Planning Ltd",
                "applicant_name": "Jane Doe",
            },
        },
        {
            "uid": "2",
            "area_name": "Ealing",
            "app_state": "Rejected",
            "start_date": "2025-02-10",
            "decided_date": "2025-04-01",
            "description": "2 padel courts",
            "other_fields": {"agent_name": "Court Planning Ltd"},
        },
        {
            "uid": "3",
            "area_name": "Brent",
            "app_state": "Permitted",
            "start_date": "2026-02-10",
            "decided_date": "2026-04-01",
            "description": "3 padel courts with canopy",
            "other_fields": {"agent_name": "John Smith"},
        },
    ]
    summary = summarise(records, "padel")
    assert summary["top_agents"] == [
        {
            "agent": "Court Planning Ltd",
            "applications": 2,
            "approved": 1,
            "decided": 2,
            "courts": 6,
            "approval_rate": 0.5,
        }
    ]
    assert summary["applications"][-1]["applicant"] is None
    assert summary["approved_courts_by_year"] == [
        {"year": 2025, "courts": 4},
        {"year": 2026, "courts": 3},
    ]
    assert summary["courts_by_setting"]["covered"] == 3


def _snapshot_state(monkeypatch, bundled):
    from sportscanner.insights import planning

    monkeypatch.setattr(planning, "_snapshots", {})
    monkeypatch.setattr(planning, "_snapshot_checked", {})
    monkeypatch.setattr(planning, "_bundled_snapshot", lambda topic: bundled)
    monkeypatch.setattr(planning, "_SNAPSHOT_RELEASE_URL", "")
    return planning


def _apps(count):
    return [{"uid": str(i)} for i in range(count)]


def test_published_snapshot_replaces_older_bundled_copy(monkeypatch):
    planning = _snapshot_state(
        monkeypatch, {"generated_at": "2026-10-29T14:03:26Z", "applications": _apps(10)}
    )
    published = {"generated_at": "2026-12-02T05:00:00Z", "applications": _apps(11)}
    monkeypatch.setattr(planning, "_download_snapshot", lambda topic: published)
    assert planning._snapshot("padel")["generated_at"] == "2026-10-29T14:03:26Z"
    planning._refresh_snapshot("padel")
    assert planning._snapshot("padel") is published


def test_older_truncated_or_failed_downloads_keep_current_snapshot(monkeypatch):
    bundled = {"generated_at": "2026-10-29T14:03:26Z", "applications": _apps(10)}
    planning = _snapshot_state(monkeypatch, bundled)
    planning._snapshot("padel")

    for published in (
        {"generated_at": "2026-10-01T00:00:00Z", "applications": _apps(20)},
        {"generated_at": "2026-12-02T05:00:00Z", "applications": _apps(3)},
    ):
        monkeypatch.setattr(planning, "_download_snapshot", lambda topic: published)
        planning._refresh_snapshot("padel")
        assert planning._snapshot("padel") is bundled

    def fail(topic):
        raise RuntimeError("404")

    monkeypatch.setattr(planning, "_download_snapshot", fail)
    planning._refresh_snapshot("padel")
    assert planning._snapshot("padel") is bundled


def test_release_check_runs_at_most_once_per_interval(monkeypatch):
    planning = _snapshot_state(
        monkeypatch, {"generated_at": "2026-10-29T14:03:26Z", "applications": _apps(1)}
    )
    monkeypatch.setattr(planning, "_SNAPSHOT_RELEASE_URL", "https://example.invalid")
    started = []

    class FakeThread:
        def __init__(self, target, args, daemon):
            started.append(args)

        def start(self):
            pass

    monkeypatch.setattr(planning, "Thread", FakeThread)
    planning._snapshot("padel")
    planning._snapshot("padel")
    assert started == [("padel",)]


def test_courts_proposed_ignores_courts_already_there():
    assert (
        courts_proposed(
            "Conversion of two tennis courts to five padel courts", "tennis"
        )
        is None
    )
    assert (
        courts_proposed("Conversion of two tennis courts to five padel courts", "padel")
        == 5
    )
    assert courts_proposed("Floodlighting to 3 tennis courts", "tennis") is None


def test_courts_proposed_reads_padel_tennis_and_sizes():
    assert courts_proposed("five outdoor padel tennis courts", "padel") == 5
    assert (
        courts_proposed(
            "two 20 X 10 meter temporary freestanding padel courts", "padel"
        )
        == 2
    )
    text = "to provide 2 no. padel and 3 no. pickleball courts"
    assert courts_proposed(text, "padel") == 2
    assert courts_proposed(text, "pickleball") == 3


def test_entries_that_only_name_the_sport_in_passing_are_dropped():
    from sportscanner.insights.planning_relevance import is_about_sport

    for topic, text in (
        ("badminton", "Car parking for Badminton Close residents only"),
        ("tennis", "T1 Birch over a tennis court - crown reduce by 2m"),
        ("tennis", "Installation of four padel tennis courts"),
        ("tennis", "Construction of an outbuilding adjacent to the tennis court"),
        ("squash", "Yew (squashed by fallen tree) - fell"),
    ):
        assert not is_about_sport(text, topic), text
    for topic, text in (
        ("tennis", "Installation of floodlights to existing tennis courts"),
        ("tennis", "Erection of tennis court and felling of 2 trees to prune"),
        ("padel", "Installation of four padel tennis courts"),
        ("padel", "Spectator area adjacent to the central padel courts"),
        ("squash", "Change of use of squash courts to dance studios"),
        # Cut off before the mention: keep it.
        ("padel", "Details of a sports ground with cricket pitches; pad"),
    ):
        assert is_about_sport(text, topic), text


def _application(uid, description, state="Permitted", days_ago=100, **extra):
    from datetime import date, timedelta

    day = (date.today() - timedelta(days=days_ago)).isoformat()
    return {
        "uid": uid,
        "area_name": "Hackney",
        "app_state": state,
        "start_date": day,
        "decided_date": None if state == "Undecided" else day,
        "description": description,
        **extra,
    }


def test_follow_ups_do_not_count_a_schemes_courts_again():
    detail = (
        "Details pursuant to condition {} of planning permission {} (two squash courts)"
    )
    summary = summarise(
        [
            _application("24/0100/FUL", "Erection of two squash courts"),
            _application("25/0200/DISC", detail.format(4, "24/0100/FUL")),
            # Two follow-ups whose original is missing still count once.
            _application("25/0300/DISC", detail.format(4, "20/0900/FUL"), location_x=1),
            _application("25/0301/DISC", detail.format(5, "20/0900/FUL"), location_x=1),
        ],
        "squash",
    )
    assert summary["total_applications"] == 4
    assert summary["courts_proposed"] == 4
    # The 2020 permission has lapsed or been built.
    assert summary["courts_in_pipeline"] == 2
    assert [a["follow_up"] for a in summary["applications"]].count(True) == 3


def test_pipeline_leaves_out_lapsed_permissions():
    summary = summarise(
        [
            _application("1", "Erection of 2 padel courts"),
            _application("2", "Erection of 3 padel courts", days_ago=5 * 365),
            _application("3", "Erection of 4 padel courts", state="Undecided"),
        ],
        "padel",
    )
    assert summary["courts_proposed"] == 9
    assert summary["courts_in_pipeline"] == 6
    assert summary["excluded_mentions"] == 0


def test_courts_proposed_reads_the_wordings_it_used_to_miss():
    for text, count in (
        ("Formation of eight canopy-covered padel tennis courts", 8),
        ("warehouse to support a Padel Tennis facility (5 x courts) for a period", 5),
        ("use as a padel club comprising four paddle courts, bar and lounge", 4),
        ("tennis court to 3nos outdoor all weather floodlight padel courts", 3),
        ("tennis court and associated lighting to provide 2 no. padel courts", 2),
        ("Installation of a multi-use padel court", 1),
        ("Construction of canopies over three padel courts", None),
    ):
        assert courts_proposed(text, "padel") == count, text
    assert courts_proposed("Construction of Tennis Court and fencing", "tennis") == 1
    assert (
        courts_proposed(
            "Replacement of six existing grass tennis courts with three all-weather "
            "porous tarmacadam tennis courts",
            "tennis",
        )
        is None
    )


def test_follow_up_wordings_and_references():
    from sportscanner.insights.planning_relevance import (
        is_follow_up,
        parent_reference,
    )

    for text in (
        "Variation to condition 7 of planning permission ref 2023/1366",
        "Details require for Condition 5 of planning permission 23/01733/FUL",
        "Drainage strategy required by condition 4 of permission 2025/3697/P",
    ):
        assert is_follow_up(text), text
    assert not is_follow_up("Application under section 73A to retain a padel court")
    text = "Details of condition 3 of permission dated 10/12/2024 ref 2024/1161"
    assert parent_reference(text) == "2024/1161"
    assert parent_reference("Discharge of condition 3, dated 10/12/2024") is None


def _at(uid, description, borough="Hackney", lat=51.5, lon=-0.1, **extra):
    return _application(
        uid,
        description,
        area_name=borough,
        location_y=lat,
        location_x=lon,
        **extra,
    )


def _application_courts(records):
    return summarise(records, "padel")["courts_in_pipeline"]


def test_one_site_counts_once_in_the_pipeline():
    text = "Formation of three padel courts with lighting at the sports ground"
    records = [
        _at("1", text),
        _at("2", f"Consultation: {text}", borough="Lewisham"),
        _at("3", "Construction of 2 padel courts, amended plans", state="Undecided"),
    ]
    assert _application_courts(records) == 3
    assert _application_courts(records + [_at("4", "One additional padel court")]) == 4
    assert _application_courts(records + [_at("5", text, lat=51.53, days_ago=90)]) == 6


def test_ended_temporary_permissions_leave_the_pipeline():
    assert (
        _application_courts(
            [_at("1", "Temporary use until 14th December 2025 for 7 padel courts")]
        )
        == 0
    )
    month = "Temporary installation of 5 padel courts from October 2023 until {}"
    assert _application_courts([_at("1", month.format("December 2025"))]) == 0
    assert _application_courts([_at("1", month.format("December 2099"))]) == 5
    lasting = "Temporary erection of 7 padel courts for a period of five years"
    assert _application_courts([_at("1", lasting)]) == 7
    brief = "Temporary erection of 7 padel courts for a period of 2 months"
    assert _application_courts([_at("1", brief)]) == 0


def test_tree_surgery_and_adverts_are_dropped():
    from sportscanner.insights.planning_relevance import is_about_sport

    for text in (
        "T1 Willow - remove branch over the building. T2 Oak near tennis court - lift",
        "Advertisement consent for a banner during the Wimbledon Tennis Championships",
        "Parcel locker on the pavement outside Brook Green Tennis Courts",
    ):
        assert not is_about_sport(text, "tennis"), text
    assert is_about_sport("Erection of a marquee over two tennis courts", "tennis")


def test_courts_that_already_exist_are_not_in_the_pipeline():
    for text in (
        "Use of land for 3 padel courts (Retrospective)",
        "Temporary permission for the continued use of the site as 5 padel courts",
        "Retention of two padel courts",
    ):
        assert _application_courts([_at("1", text)]) == 0, text
    # The first permission does not come back once a later one keeps the courts.
    kept = "Permission for the continued use of the site as 5 padel courts"
    first = _at("1", "Installation of five padel courts", days_ago=900)
    assert _application_courts([first, _at("2", kept)]) == 0
    mixed = "Erection of 2 new padel courts and retrospective permission for 12 lights"
    assert _application_courts([_at("1", mixed)]) == 2


def test_single_court_rule_ignores_things_around_a_court():
    for text in (
        "Erection of tennis court enclosure",
        "Erection of tennis court floodlights",
        "Addition of tennis court viewing deck",
    ):
        assert courts_proposed(text, "tennis") is None, text
    assert (
        courts_proposed("sports hub with 2x football, 5x tennis, 1x padel", "tennis")
        == 5
    )


def test_odd_descriptions_stay_quick():
    import time

    start = time.perf_counter()
    summarise([_at("1", "new " * 20000 + "padel"), _at("2", None)], "padel")
    assert time.perf_counter() - start < 2


def test_tree_notices_are_dropped_by_reference():
    summary = summarise(
        [_at("22/T0742/TCA", "Remove one ash by the tennis court building")], "tennis"
    )
    assert summary["total_applications"] == 0


def test_approval_rate_leaves_follow_ups_out():
    summary = summarise(
        [
            _application("1", "Erection of 2 padel courts"),
            _application("2", "Erection of 3 padel courts", state="Rejected"),
            _application("3", "Details of condition 4 for the padel courts"),
        ],
        "padel",
    )
    assert summary["approval_rate"] == 0.5
    assert summary["approved"] == 2


def test_points_cover_the_uk_and_leave_out_old_and_unrelated(monkeypatch):
    from datetime import date, timedelta

    def row(url, description, days_ago=100, borough="Leeds"):
        day = date.today() - timedelta(days=days_ago)
        return {
            "url": url,
            "reference": url,
            "borough": borough,
            "status": "Permitted",
            "submitted": day,
            "decided": day,
            "latitude": 53.8,
            "longitude": -1.5,
            "description": description,
        }

    planning = _snapshot_state(
        monkeypatch,
        {
            "generated_at": "2026-12-27T02:20:00Z",
            "applications": [
                row("new", "Erection of 2 tennis courts"),
                row("detail", "Details of condition 3 for tennis courts"),
                row("old", "Erection of 2 tennis courts", days_ago=9 * 365),
                row("tree", "T1 birch over tennis court - crown reduce"),
            ],
        },
    )
    monkeypatch.setattr(planning, "_points_cache", {})
    points = planning.planning_points("tennis")
    at = points["fields"].index
    assert [r[at("url")] for r in points["rows"]] == ["new", "detail"]
    assert [r[at("follow_up")] for r in points["rows"]] == [False, True]
    assert len(planning.planning_points("tennis", all_years=True)["rows"]) == 3


def test_snapshot_records_survive_compact_storage():
    from datetime import date

    from sportscanner.insights.planning import _parse_snapshot

    rows = [
        {"reference": "é1", "submitted": "2026-01-02", "decided": None, "latitude": 51.5, "longitude": -0.1},
        {"reference": "2", "submitted": None, "decided": None, "latitude": None, "longitude": None},
        {"reference": "3", "submitted": None, "decided": "2026-02-03", "latitude": 53.5, "longitude": -2.2},
    ]
    stored = _parse_snapshot({"generated_at": "x", "applications": rows})["applications"]
    assert [a["reference"] for a in stored] == ["é1", "2", "3"]
    assert stored[0]["submitted"] == date(2026, 1, 2)
    assert stored[-1]["decided"] == date(2026, 2, 3)
    assert [a["reference"] for a, _ in stored.near(51.5, -0.1, 3)] == ["é1"]
    stored[0]["reference"] = "changed"
    assert stored[0]["reference"] == "é1"


def test_snapshot_file_is_read_the_same_as_plain_json():
    import gzip
    import json

    from sportscanner.insights import planning

    for topic in planning.PLANNING_TOPICS:
        compressed = (planning._SNAPSHOT_DIR / f"{topic}.json.gz").read_bytes()
        payload = json.loads(gzip.decompress(compressed))
        whole, streamed = planning._parse_snapshot(payload), planning._read_snapshot(compressed)
        assert streamed["generated_at"] == whole["generated_at"]
        assert len(streamed["applications"]) == len(payload["applications"])
        assert streamed["applications"]._text == whole["applications"]._text
    empty = gzip.compress(b'{"generated_at":"x","applications":[]}')
    assert len(planning._read_snapshot(empty)["applications"]) == 0
