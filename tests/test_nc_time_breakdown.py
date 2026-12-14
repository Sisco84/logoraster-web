from engine.nc_time import estimate_time_breakdown


def test_nc_time_breakdown_separates_cut_entry_rapid_and_dwell():
    moves = [
        {"code": 0, "start": [0, 0, 0], "end": [100, 20, 0], "cutting": False},
        {"code": 1, "start": [100, 20, 0], "end": [100, 20, -10], "feed": 100, "cutting": True},
        {"code": 1, "start": [100, 20, -10], "end": [150, 20, -10], "feed": 1000, "cutting": True},
        {"code": 4, "start": [150, 20, -10], "end": [150, 20, -10], "dwell_seconds": 2},
    ]

    result = estimate_time_breakdown(moves)

    assert result["rapid_seconds"] == 1.2
    assert result["entry_seconds"] == 6.0
    assert result["cut_seconds"] == 3.0
    assert result["dwell_seconds"] == 2.0
    assert result["total_seconds"] == 12.2
    assert isinstance(result["suggestions"], list) and result["suggestions"]
    assert result["rapid_moves"] == result["entry_moves"] == result["cut_moves"] == result["dwell_moves"] == 1
    assert "aceleraciones" in result["basis"]



def test_time_breakdown_uses_same_dominant_axis_and_inverse_time_rules_as_playback():
    moves = [
        {"code": 0, "start": [0, 0, 0], "end": [3000, 4000, 0]},
        {"code": 1, "start": [0, 0, 0], "end": [10, 0, 0], "feed": 2, "feed_mode": "G93", "cutting": True},
    ]
    result = estimate_time_breakdown(moves)
    assert result["rapid_seconds"] == 48.0
    assert result["cut_seconds"] == 30.0
    assert result["total_seconds"] == 78.0
    assert "G93" in result["basis"]
    assert "aceleraciones" in result["basis"]



def test_grbl_axis_max_rates_limit_coordinated_rapid_time_by_each_axis():
    from engine.nc_time import estimate_move_duration_seconds, normalise_axis_max_rates

    move = {"code": 0, "start": [0, 0, 0], "end": [10, 20, 30]}
    rates = normalise_axis_max_rates({"X": 600, "Y": 300, "Z": 100})
    assert rates == {"X": 600.0, "Y": 300.0, "Z": 100.0}
    assert estimate_move_duration_seconds(move, axis_max_rates=rates) == 18.0
    # Without a supplied profile, legacy 5,000 mm/min fallback is preserved.
    assert estimate_move_duration_seconds(move) == 0.36


def test_grbl_axis_max_rates_clamp_g94_path_feed_and_inverse_time_blocks():
    from engine.nc_time import estimate_move_duration_seconds

    linear = {
        "code": 1, "start": [0, 0, 0], "end": [30, 40, 0],
        "feed": 1200, "feed_mode": "G94", "cutting": True,
    }
    # 30/50 of the path lies on X; a 300 mm/min X cap limits path feed to 500.
    assert estimate_move_duration_seconds(
        linear, axis_max_rates={"X": 300, "Y": 600}
    ) == 6.0

    inverse = {
        "code": 1, "start": [0, 0, 0], "end": [5, 0, 0],
        "feed": 30, "feed_mode": "G93", "duration_seconds": 2.0,
    }
    # Programmed inverse-time asks for 2 s, but X max 60 mm/min needs 5 s.
    assert estimate_move_duration_seconds(
        inverse, axis_max_rates={"X": 60}
    ) == 5.0


def test_partial_grbl_profile_only_limits_axes_that_are_configured():
    from engine.nc_time import estimate_move_duration_seconds

    move = {"code": 0, "start": [0, 0, 0], "end": [20, 30, 50]}
    assert estimate_move_duration_seconds(move, axis_max_rates={"X": 600}) == 2.0


def test_grbl_axis_max_rate_profile_rejects_non_positive_and_non_finite_values():
    import pytest
    from engine.nc_time import normalise_axis_max_rates

    for value in (0, -10, float("nan"), float("inf"), 1_000_001, "not-a-rate"):
        with pytest.raises(ValueError):
            normalise_axis_max_rates({"X": value})
