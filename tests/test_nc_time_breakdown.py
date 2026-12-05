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
