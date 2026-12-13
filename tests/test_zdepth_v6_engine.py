"""Focused regression tests for the Z-Depth CAM engine."""
from pathlib import Path
import sys

import numpy as np
from PIL import Image
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
import zdepth_v6 as Z


@pytest.mark.parametrize("step_x,step_y", [(0, 0.2), (-0.1, 0.2), (float("nan"), 0.2), (0.2, float("inf"))])
def test_tool_kernel_rejects_invalid_physical_grid_spacing(step_x, step_y):
    with pytest.raises(ValueError, match="paso físico"):
        Z._tool_kernel(step_x, step_y, "flat", 1.0)


@pytest.mark.parametrize("tip_diameter", [-0.01, float("nan"), float("inf")])
def test_tool_kernel_rejects_invalid_tip_diameter(tip_diameter):
    with pytest.raises(ValueError, match="diámetro de punta"):
        Z._tool_kernel(0.2, 0.2, "flat", 1.0, tool_tip_diameter=tip_diameter)


def test_tool_kernel_builds_distinct_flat_ball_and_vbit_profiles():
    flat, flat_radius = Z._tool_kernel(0.2, 0.2, "flat", 2.0)
    ball, ball_radius = Z._tool_kernel(0.2, 0.2, "ball", 2.0)
    vbit, vbit_radius = Z._tool_kernel(
        0.2, 0.2, "v-bit", 2.0, tool_angle=90,
        tool_tip_diameter=0.2, cut_length=2.0,
    )

    assert flat_radius == pytest.approx(1.0)
    assert ball_radius == pytest.approx(1.0)
    assert vbit_radius <= 1.0
    assert all(point[2] == pytest.approx(0.0) for point in flat)
    assert any(point[2] > 0 for point in ball)
    assert any(point[2] > 0 for point in vbit)



def test_tool_kernel_reuses_immutable_profile_samples():
    Z._tool_kernel.cache_clear()

    first = Z._tool_kernel(0.2, 0.2, "ball", 2.0)
    second = Z._tool_kernel(0.2, 0.2, "ball", 2.0)

    assert first[0] is second[0]
    assert isinstance(first[0], tuple)
    assert first[1] == pytest.approx(1.0)
    with pytest.raises(TypeError):
        first[0][0] = (0, 0, 999.0)

def test_tool_morphology_arrays_are_cached_immutable_and_match_kernel():
    Z._tool_kernel.cache_clear()
    Z._tool_morphology.cache_clear()
    kernel, _ = Z._tool_kernel(
        0.2, 0.3, "v-bit", 2.0, tool_angle=120,
        tool_tip_diameter=0.2, cut_length=2.0,
    )

    first = Z._tool_morphology(kernel)
    second = Z._tool_morphology(kernel)
    footprint, structure, pad_y, pad_x = first

    assert first[0] is second[0]
    assert first[1] is second[1]
    assert first[2:] == second[2:]
    assert footprint.dtype == np.bool_
    assert structure.dtype == np.float32
    assert footprint.shape == structure.shape == (2 * pad_y + 1, 2 * pad_x + 1)
    assert not footprint.flags.writeable
    assert not structure.flags.writeable
    for dy, dx, rise in kernel:
        y, x = dy + pad_y, dx + pad_x
        assert footprint[y, x]
        assert structure[y, x] == pytest.approx(-rise)
    with pytest.raises(ValueError):
        footprint[pad_y, pad_x] = False
    with pytest.raises(ValueError):
        structure[pad_y, pad_x] = 123.0


def test_compensation_and_sweep_reject_non_finite_or_non_2d_maps():
    with pytest.raises(ValueError, match="matriz 2D"):
        Z.compensate_toolpath_heightmap(np.array([0.0, -1.0]), 0.2, 0.2)
    with pytest.raises(ValueError, match="finita"):
        Z.compensate_toolpath_heightmap(np.array([[0.0, np.nan]]), 0.2, 0.2)
    with pytest.raises(ValueError, match="mínima útil"):
        Z.compensate_toolpath_heightmap(np.zeros((2, 2)), 0.2, 0.2, minimum_cut=float("nan"))
    with pytest.raises(ValueError, match="matriz 2D"):
        Z.simulate_tool_sweep(np.array([0.0, -1.0]), 0.2, 0.2)


def test_flat_tool_compensation_preserves_stock_and_sweep_removes_target():
    desired = np.zeros((15, 15), dtype=np.float32)
    desired[5:10, 5:10] = -0.8

    centre, target, active, radius = Z.compensate_toolpath_heightmap(
        desired, 0.2, 0.2, "flat", 0.8, minimum_cut=0.02,
    )
    swept = Z.simulate_tool_sweep(centre, 0.2, 0.2, "flat", 0.8)

    assert centre.shape == desired.shape
    assert target.shape == desired.shape
    assert active.any()
    assert radius == pytest.approx(0.4)
    assert np.all(centre[~active] >= -0.02)
    assert np.all(swept <= 0.0)
    assert np.all(np.isfinite(swept))


def test_generated_zdepth_program_passes_its_own_safety_validator(tmp_path):
    pixels = np.full((16, 16), 255, dtype=np.uint8)
    pixels[5:11, 5:11] = 0
    source = tmp_path / "relief.png"
    output = tmp_path / "relief.nc"
    Image.fromarray(pixels, mode="L").save(source)

    result = Z.generate_zdepth_gcode(
        source, output, size_x_mm=8.0, size_y_mm=8.0,
        resolution=16, max_depth=0.6, white_offset=1.0,
        step_mm=0.5, feed_cut=600.0, feed_plunge=200.0,
        rapid=1200.0, z_safe=5.0, z_travel=1.0,
        tool_type="flat", tool_diameter=1.0, tool_cut_length=1.5,
        compensate_tool=True, optimize_paths=True,
    )

    report = Z.validate_gcode_file(
        output, work_width=8.0, work_height=8.0,
        z_min=-1.0, z_max=6.0,
        expected_z_safe=5.0, expected_z_travel=1.0,
    )
    program = output.read_text(encoding="utf-8")

    assert result["segments"] > 0
    assert result["cut_moves"] > 0
    assert "G0 Z5.000" in program
    assert "G54" not in program
    assert report["ok"], report["issues"]
    assert report["bounds"]["z_min"] >= -1.0
    assert report["bounds"]["z_max"] == pytest.approx(5.0)


def test_safe_surface_link_is_rejected_when_it_crosses_an_unmachined_gap():
    active = np.zeros((10, 10), dtype=bool)
    active[5, 1:5] = True
    active[5, 6:9] = True
    zmap = np.full((10, 10), -0.4, dtype=np.float32)

    link = Z._safe_link_points(
        (-2.5, -0.5, -0.4), (3.0, -0.5, -0.4),
        active, zmap, 10.0, 10.0, x_left=-5.0, y_top=5.0,
    )

    assert link is None


def test_safe_surface_link_follows_the_heightmap_only_inside_active_stock():
    active = np.zeros((10, 10), dtype=bool)
    active[5, 1:9] = True
    zmap = np.zeros((10, 10), dtype=np.float32)
    zmap[5, 1:9] = -0.6

    link = Z._safe_link_points(
        (-3.5, -0.5, -0.6), (3.5, -0.5, -0.6),
        active, zmap, 10.0, 10.0, x_left=-5.0, y_top=5.0,
    )

    assert link
    assert all(point[2] == pytest.approx(-0.6) for point in link)



def test_initial_slow_approach_is_not_counted_as_rapid_xy_travel(tmp_path):
    pixels = np.full((16, 16), 255, dtype=np.uint8)
    pixels[8, 5:11] = 0
    source = tmp_path / "stripe.png"
    output = tmp_path / "stripe.nc"
    Image.fromarray(pixels, mode="L").save(source)

    result = Z.generate_zdepth_gcode(
        source, output, size_x_mm=8.0, size_y_mm=8.0,
        resolution=16, max_depth=0.6, white_offset=1.0,
        step_mm=0.5, feed_cut=600.0, feed_plunge=200.0,
        rapid=1200.0, z_safe=5.0, z_travel=1.0,
        tool_type="flat", tool_diameter=0.5, tool_cut_length=1.5,
        compensate_tool=False, optimize_paths=True,
    )

    assert result["segments"] == 1
    assert result["approach_xy_length_mm"] > 0
    assert result["rapid_length_mm"] == pytest.approx(0.0)
    assert result["surface_link_length_mm"] == pytest.approx(0.0)
    assert result["surface_link_moves"] == 0
    assert result["retract_count"] == 0



def test_link_aware_ordering_prefers_a_long_safe_link_over_a_short_retract():
    active = np.zeros((10, 10), dtype=bool)
    active[5, 1:9] = True
    active[3, 2] = True
    zmap = np.full((10, 10), -0.6, dtype=np.float32)
    runs = [
        {"row": 0, "pts": [(0.0, 0.0, -0.6), (-3.5, -0.5, -0.6)]},
        {"row": 1, "pts": [(-2.5, 1.5, -0.6)]},
        {"row": 2, "pts": [(3.5, -0.5, -0.6)]},
    ]
    context = {
        "active": active, "zmap": zmap,
        "size_x_mm": 10.0, "size_y_mm": 10.0,
        "x_left": -5.0, "y_top": 5.0,
        "z_safe": 5.0, "z_travel": 1.0,
        "rapid": 1200.0, "feed_cut": 6000.0, "feed_plunge": 200.0,
    }

    ordered = Z._nearest_order(
        runs, (0.0, 0.0), bidirectional=False, link_context=context,
    )

    assert [run["row"] for run in ordered] == [0, 2, 1]



def test_nearest_order_expands_when_nearest_endpoints_belong_to_consumed_runs():
    runs = [
        {"row": i, "pts": [(0.1 + i * 0.01, 0.0, -0.2),
                            (0.2 + i * 0.01, 0.0, -0.2)]}
        for i in range(8)
    ]
    runs.append({"row": 8, "pts": [(100.0, 0.0, -0.2), (100.1, 0.0, -0.2)]})

    ordered = Z._nearest_order(runs, (0.0, 0.0), bidirectional=True)

    assert len(ordered) == len(runs)
    assert {run["row"] for run in ordered} == set(range(9))



def test_safe_surface_link_rejects_inactive_cell_touched_only_at_diagonal_corner():
    active = np.ones((4, 4), dtype=bool)
    active[0, 1] = False
    zmap = np.full((4, 4), -0.5, dtype=np.float32)

    link = Z._safe_link_points(
        (0.5, 3.5, -0.5), (2.5, 1.5, -0.5),
        active, zmap, 4.0, 4.0, x_left=0.0, y_top=4.0,
    )

    assert link is None


def test_safe_surface_link_checks_both_sides_of_grid_aligned_boundary():
    active = np.ones((4, 4), dtype=bool)
    active[1, 0] = False
    zmap = np.full((4, 4), -0.5, dtype=np.float32)

    link = Z._safe_link_points(
        (1.0, 3.5, -0.5), (1.0, 0.5, -0.5),
        active, zmap, 4.0, 4.0, x_left=0.0, y_top=4.0,
    )

    assert link is None


def test_safe_surface_link_rejects_cutter_footprint_reaching_inactive_stock():
    # The centreline remains in active row 1, but a 0.62 mm flat cutter
    # reaches the inactive high-stock sample in row 0 while passing beside it.
    active = np.ones((3, 4), dtype=bool)
    active[0, 1] = False
    zmap = np.full((3, 4), -1.0, dtype=np.float32)
    zmap[0, 1] = 0.0

    current = (0.375, 1.9, -1.0)
    destination = (2.625, 1.9, -1.0)
    unchecked = Z._safe_link_points(
        current, destination, active, zmap, 4.0, 3.0,
        x_left=0.0, y_top=3.0,
    )
    assert unchecked is not None

    # Without the cutter-footprint check, linear interpolation between the
    # generated link points runs below the high sample while the flat cutter
    # still reaches it.
    points = [current, *unchecked, destination]
    crossing = next(
        (a, b) for a, b in zip(points, points[1:])
        if a[0] <= 1.5 <= b[0]
    )
    a, b = crossing
    fraction = (1.5 - a[0]) / (b[0] - a[0])
    interpolated_z = a[2] + fraction * (b[2] - a[2])
    assert interpolated_z < -0.5
    assert abs(1.9 - 2.5) <= 0.62

    link = Z._safe_link_points(
        current, destination, active, zmap, 4.0, 3.0,
        x_left=0.0, y_top=3.0, tool_radius_mm=0.62,
    )
    assert link is None



def test_safe_surface_link_can_pass_when_inactive_stock_is_outside_cutter_sweep():
    active = np.ones((3, 4), dtype=bool)
    active[0, 1] = False
    zmap = np.full((3, 4), -1.0, dtype=np.float32)
    zmap[0, 1] = 0.0

    current = (0.375, 1.5, -1.0)
    destination = (2.625, 1.5, -1.0)
    link = Z._safe_link_points(
        current, destination, active, zmap, 4.0, 3.0,
        x_left=0.0, y_top=3.0, tool_radius_mm=0.1,
    )
    assert link is not None




def test_surface_link_contact_radius_uses_actual_tool_profile_and_engagement():
    assert Z._tool_contact_radius_at_depth(
        "flat", 3.0, 90.0, 0.2, 0.5,
    ) == pytest.approx(1.5)
    assert Z._tool_contact_radius_at_depth(
        "ball", 4.0, 90.0, 0.2, 0.5,
    ) == pytest.approx(np.sqrt(1.75))
    assert Z._tool_contact_radius_at_depth(
        "V-bit", 3.0, 90.0, 0.2, 1.0, maximum_radius=1.5,
    ) == pytest.approx(1.1)
    assert Z._tool_contact_radius_at_depth(
        "V-bit", 3.0, 90.0, 0.2, 5.0, maximum_radius=1.5,
    ) == pytest.approx(1.5)


def test_safe_surface_link_rejects_overcut_of_an_active_shallow_sample():
    # The high sample is itself machinable, so an inactive-cell-only check
    # cannot catch this case. Bilinear link Z would dip below its safe Z.
    active = np.ones((3, 4), dtype=bool)
    zmap = np.full((3, 4), -1.0, dtype=np.float32)
    zmap[0, 1] = -0.5

    current = (0.375, 1.9, -1.0)
    destination = (2.625, 1.9, -1.0)
    unchecked = Z._safe_link_points(
        current, destination, active, zmap, 4.0, 3.0,
        x_left=0.0, y_top=3.0,
    )
    assert unchecked is not None
    points = [current, *unchecked, destination]
    a, b = next(
        (a, b) for a, b in zip(points, points[1:])
        if a[0] <= 1.5 <= b[0]
    )
    fraction = (1.5 - a[0]) / (b[0] - a[0])
    interpolated_z = a[2] + fraction * (b[2] - a[2])
    assert interpolated_z < -0.5
    assert abs(1.9 - 2.5) <= 0.62

    link = Z._safe_link_points(
        current, destination, active, zmap, 4.0, 3.0,
        x_left=0.0, y_top=3.0, tool_radius_mm=0.62,
    )
    assert link is None


def test_supercover_includes_both_sides_of_horizontal_grid_boundary():
    active = np.ones((4, 4), dtype=bool)
    active[0, 1] = False
    zmap = np.full((4, 4), -0.5, dtype=np.float32)

    link = Z._safe_link_points(
        (0.5, 3.0, -0.5), (3.5, 3.0, -0.5),
        active, zmap, 4.0, 4.0, x_left=0.0, y_top=4.0,
    )

    assert link is None


def test_supercover_cell_set_is_symmetric_when_traversal_is_reversed():
    forward = set(Z._supercover_grid_cells(
        0.5, 3.5, 3.5, 0.5, 0.0, 4.0, 1.0, 1.0, 4, 4,
    ))
    reverse = set(Z._supercover_grid_cells(
        3.5, 0.5, 0.5, 3.5, 0.0, 4.0, 1.0, 1.0, 4, 4,
    ))

    assert forward == reverse


def test_supercover_includes_all_cells_touched_at_exact_endpoint_corner_in_both_directions():
    active = np.ones((4, 4), dtype=bool)
    active[1, 2] = False
    zmap = np.full((4, 4), -0.5, dtype=np.float32)
    start = (0.5, 3.5, -0.5)
    corner = (2.0, 2.0, -0.5)

    forward = Z._safe_link_points(
        start, corner, active, zmap, 4.0, 4.0, x_left=0.0, y_top=4.0,
    )
    reverse = Z._safe_link_points(
        corner, start, active, zmap, 4.0, 4.0, x_left=0.0, y_top=4.0,
    )

    assert forward is None
    assert reverse is None


def test_zdepth_generator_passes_tool_radius_to_emitted_surface_links(tmp_path, monkeypatch):
    pixels = np.full((8, 8), 255, dtype=np.uint8)
    pixels[2, 1:7] = 0
    pixels[5, 1:7] = 0
    source = tmp_path / "two-runs.png"
    output = tmp_path / "two-runs.nc"
    Image.fromarray(pixels, mode="L").save(source)

    original = Z._safe_link_points
    radii = []

    def spy(*args, **kwargs):
        radius = args[8] if len(args) > 8 else kwargs.get("tool_radius_mm", 0.0)
        radii.append(float(radius))
        return original(*args, **kwargs)

    monkeypatch.setattr(Z, "_safe_link_points", spy)
    result = Z.generate_zdepth_gcode(
        source, output, size_x_mm=8.0, size_y_mm=8.0,
        resolution=8, max_depth=0.6, white_offset=0.0,
        step_mm=1.0, feed_cut=600.0, feed_plunge=200.0,
        rapid=1200.0, z_safe=5.0, z_travel=1.0,
        tool_type="flat", tool_diameter=1.0, tool_cut_length=1.5,
        compensate_tool=True, optimize_paths=True,
    )

    assert result["segments"] >= 2
    assert len(radii) >= 2
    assert radii[-1] == pytest.approx(0.5)


def test_continuous_sweep_does_not_allocate_dense_numpy_index_grids(monkeypatch):
    target = np.full((8, 8), -1.0, dtype=np.float32)
    target[3, 3] = -0.1

    def reject_dense_indices(*args, **kwargs):
        pytest.fail("continuous sweep should use sparse coordinate vectors")

    monkeypatch.setattr(Z.np, "indices", reject_dense_indices)
    lift0, lift1 = Z._segment_sweep_clearance_lift(
        (2.5, 4.5, -0.6), (3.5, 4.5, -0.9),
        target, 1.0, 1.0, 0.0, 8.0, "ball", 2.0,
    )

    assert np.isfinite(lift0)
    assert np.isfinite(lift1)
    assert lift0 >= 0.0
    assert lift1 >= 0.0


def test_ball_cutter_continuous_raster_segment_is_lifted_between_safe_nodes():
    target = np.full((6, 6), -1.4, dtype=np.float32)
    target[2, 2] = -0.5
    # The shallow sample at row 2 / col 2 is not itself machined. The two
    # adjacent raster nodes are individually safe, but their interpolated G1
    # sweep passes closer to that sample halfway through the move.
    p0 = (2.5, 1.5, -0.7)
    p1 = (3.5, 1.5, -1.4)
    endpoint_rise = 1.0 - np.sqrt(1.0 - 0.6 ** 2)
    assert p0[2] + endpoint_rise == pytest.approx(-0.5)
    assert np.hypot(1.0, 0.6) > 1.0

    radius = 1.0
    midpoint_distance = np.hypot(0.5, 0.6)
    midpoint_rise = radius - np.sqrt(radius ** 2 - midpoint_distance ** 2)
    midpoint_surface = 0.5 * (p0[2] + p1[2]) + midpoint_rise
    assert midpoint_surface < float(target[2, 2]) - 0.1

    toolpath = np.full((6, 6), -1.4, dtype=np.float32)
    toolpath[3, 2], toolpath[3, 3] = p0[2], p1[2]
    run = {"pts": [(*p0, 3, 2), (*p1, 3, 3)]}
    changed = Z._enforce_continuous_run_clearance(
        [run], target, toolpath, 1.0, 0.6, 0.0, 3.6,
        "ball", 2.0, 90.0, 0.0, 20.0,
    )
    assert changed == 1

    safe_p0, safe_p1 = run["pts"]
    remaining0, remaining1 = Z._segment_sweep_clearance_lift(
        safe_p0, safe_p1, target, 1.0, 0.6, 0.0, 3.6, "ball", 2.0,
    )
    assert remaining0 <= 1e-5
    assert remaining1 <= 1e-5
    assert safe_p0[2] >= p0[2]
    assert safe_p1[2] >= p1[2]


@pytest.mark.parametrize(
    "tool_type,step_x,p0_z,p1_z,tool_angle,cut_length",
    [
        ("flat", 1.0, -0.1, -0.9, 90.0, 20.0),
        ("v-bit", 0.2, -0.7, -0.7324555, 90.0, 1.0),
    ],
)
def test_continuous_raster_sweep_clearance_handles_flat_and_vbit_profiles(
    tool_type, step_x, p0_z, p1_z, tool_angle, cut_length,
):
    target = np.full((6, 6), -0.9, dtype=np.float32)
    target[2, 2] = -0.1
    x0 = 0.5
    x1 = x0 + step_x
    p0 = (x0, 1.5, p0_z)
    p1 = (x1, 1.5, p1_z)
    toolpath = np.full((6, 6), -0.9, dtype=np.float32)
    toolpath[3, 2], toolpath[3, 3] = p0_z, p1_z
    run = {"pts": [(*p0, 3, 2), (*p1, 3, 3)]}

    changed = Z._enforce_continuous_run_clearance(
        [run], target, toolpath, step_x, 0.6, 0.0, 3.6,
        tool_type, 2.0, tool_angle, 0.0, cut_length,
    )

    assert changed == 1
    safe_p0, safe_p1 = run["pts"]
    remaining0, remaining1 = Z._segment_sweep_clearance_lift(
        safe_p0, safe_p1, target, step_x, 0.6, 0.0, 3.6,
        tool_type, 2.0, tool_angle, 0.0, cut_length,
    )
    assert remaining0 <= 1e-5
    assert remaining1 <= 1e-5


def test_continuous_sweep_fast_path_accepts_constant_z_raster_segments():
    target = np.full((6, 6), -1.4, dtype=np.float32)
    target[2, 2] = -0.5
    p0 = (2.5, 1.5, -0.7)
    p1 = (3.5, 1.5, -0.7)

    lift0, lift1 = Z._segment_sweep_clearance_lift(
        p0, p1, target, 1.0, 0.6, 0.0, 3.6, "ball", 2.0,
    )

    assert lift0 == 0.0
    assert lift1 == 0.0


def test_continuous_sweep_clearance_matches_dense_reference_for_all_cutter_profiles():
    rng = np.random.default_rng(20261207)
    step_x, step_y = 0.35, 0.55
    rows, cols = 12, 14
    x_left, y_top = -1.0, 5.0
    sample_cols = np.arange(cols, dtype=float)
    sample_rows = np.arange(rows, dtype=float)
    sample_x = x_left + (sample_cols + 0.5) * step_x
    sample_y = y_top - (sample_rows + 0.5) * step_y
    grid_x, grid_y = np.meshgrid(sample_x, sample_y)
    points_x, points_y = grid_x.ravel(), grid_y.ravel()
    fractions = np.linspace(0.0, 1.0, 1201)

    profiles = [
        ("flat", 2.0, 90.0, 0.0, 20.0, 1.0),
        ("ball", 2.0, 90.0, 0.0, 20.0, 1.0),
        ("v-bit", 2.0, 90.0, 0.2, 1.0, 1.0),
        ("v-bit", 2.0, 120.0, 0.2, 0.8, 1.0),
        ("v-bit", 2.0, 90.0, 0.2, 0.5, 0.6),
    ]

    for tool_type, diameter, angle, tip_diameter, cut_length, radius in profiles:
        for _ in range(12):
            row = int(rng.integers(2, rows - 2))
            col = int(rng.integers(2, cols - 3))
            x0, x1 = sample_x[col], sample_x[col + 1]
            y0 = y1 = sample_y[row]
            z0, z1 = -rng.uniform(0.1, 1.3, size=2)
            target = np.full((rows, cols), -1.3, dtype=np.float32)
            # Add several shallow islands near and around the segment.
            for _peak in range(5):
                pr = int(np.clip(row + rng.integers(-2, 3), 0, rows - 1))
                pc = int(np.clip(col + rng.integers(-2, 4), 0, cols - 1))
                target[pr, pc] = -rng.uniform(0.03, 0.55)

            p0 = (x0, y0, float(z0))
            p1 = (x1, y1, float(z1))
            # Exercise the production correction path, including its
            # conservative Z0 fallback when the iterative endpoint solver
            # does not converge within its bounded iteration count.
            run = {"pts": [(*p0, row, col), (*p1, row, col + 1)]}
            toolpath_z = np.full((rows, cols), -1.3, dtype=np.float32)
            toolpath_z[row, col] = z0
            toolpath_z[row, col + 1] = z1
            Z._enforce_continuous_run_clearance(
                [run], target, toolpath_z, step_x, step_y, x_left, y_top,
                tool_type, diameter, angle, tip_diameter, cut_length,
            )
            safe_p0, safe_p1 = run["pts"]
            safe_z0, safe_z1 = float(safe_p0[2]), float(safe_p1[2])

            if tool_type == "flat":
                effective_radius = diameter / 2.0
            elif tool_type == "ball":
                effective_radius = diameter / 2.0
            else:
                cutter = Z._tool_kernel(
                    step_x, step_y, tool_type, diameter, angle,
                    tip_diameter, cut_length,
                )[1]
                effective_radius = cutter
            assert effective_radius == pytest.approx(radius)

            min_surface = np.full(len(points_x), np.inf, dtype=float)
            for fraction in fractions:
                cx = x0 + fraction * (x1 - x0)
                cy = y0 + fraction * (y1 - y0)
                cz = safe_z0 + fraction * (safe_z1 - safe_z0)
                distance = np.hypot(points_x - cx, points_y - cy)
                inside = distance <= effective_radius + 1e-10
                if tool_type == "flat":
                    rise = np.zeros_like(distance)
                elif tool_type == "ball":
                    r = diameter / 2.0
                    rise = r - np.sqrt(np.maximum(0.0, r * r - distance * distance))
                else:
                    rise = np.maximum(0.0, distance - tip_diameter / 2.0) / np.tan(
                        np.radians(angle / 2.0)
                    )
                surface = cz + rise
                min_surface[inside] = np.minimum(min_surface[inside], surface[inside])

            touched = np.isfinite(min_surface)
            assert np.all(
                min_surface[touched] >= target.ravel()[touched] - 2e-4
            ), (tool_type, p0, p1, lift0, lift1)


def test_black_margin_crop_uses_axis_reductions_without_full_pixel_coordinate_arrays(tmp_path, monkeypatch):
    pixels = np.zeros((12, 16), dtype=np.uint8)
    pixels[2:10, 4:13] = 255
    source = tmp_path / "margin.png"
    Image.fromarray(pixels, mode="L").save(source)

    original_nonzero = np.nonzero

    def reject_2d_coordinate_arrays(values, *args, **kwargs):
        # np.flatnonzero internally calls np.nonzero on a flattened 1-D
        # vector; reject only the old full-image 2-D coordinate extraction.
        assert np.asarray(values).ndim == 1, (
            "Crop must not allocate per-pixel coordinate arrays."
        )
        return original_nonzero(values, *args, **kwargs)

    monkeypatch.setattr(Z.np, "nonzero", reject_2d_coordinate_arrays)
    preview, depth, zmap = Z.load_heightmap(
        source, resolution=24, keep_ratio=False, crop_black=True,
        max_depth=2.0, white_offset=1.0,
    )

    assert preview.size == (24, 24)
    assert depth.shape == zmap.shape == (24, 24)
    assert np.all(np.isfinite(depth))
    assert np.all(np.isfinite(zmap))
    assert np.max(depth) == pytest.approx(0.0)


def _reference_link_swept_height_is_safe(x0, y0, z0, x1, y1, z1, zmap,
                                          x_left, y_top, step_x, step_y, tool_radius_mm):
    """Previous vectorized whole-patch implementation used as a parity oracle."""
    radius = float(tool_radius_mm)
    if radius <= 0:
        return True
    rows, cols = zmap.shape
    reach = radius + 0.5 * np.hypot(step_x, step_y)
    threshold = min(float(z0), float(z1)) + 1e-6
    col_min = max(0, int(np.ceil((min(x0, x1) - reach - x_left) / step_x - 0.5)))
    col_max = min(cols - 1, int(np.floor((max(x0, x1) + reach - x_left) / step_x - 0.5)))
    row_min = max(0, int(np.ceil((y_top - max(y0, y1) - reach) / step_y - 0.5)))
    row_max = min(rows - 1, int(np.floor((y_top - min(y0, y1) + reach) / step_y - 0.5)))
    if row_min > row_max or col_min > col_max:
        return True
    patch = zmap[row_min:row_max + 1, col_min:col_max + 1]
    local_rows, local_cols = np.nonzero(patch > threshold)
    sample_rows = local_rows + row_min
    sample_cols = local_cols + col_min
    cx = x_left + (sample_cols.astype(np.float64) + 0.5) * step_x
    cy = y_top - (sample_rows.astype(np.float64) + 0.5) * step_y
    vx, vy = x1 - x0, y1 - y0
    length_sq = vx * vx + vy * vy
    if length_sq > 1e-18:
        fractions = np.clip(((cx - x0) * vx + (cy - y0) * vy) / length_sq, 0.0, 1.0)
        qx, qy = x0 + fractions * vx, y0 + fractions * vy
    else:
        qx, qy = x0, y0
    return not bool(np.any((cx - qx) ** 2 + (cy - qy) ** 2 <= reach * reach + 1e-12))


def test_link_swept_height_chunking_matches_previous_geometry_and_avoids_2d_nonzero(monkeypatch):
    rng = np.random.default_rng(20261208)
    zmap = np.full((240, 300), -1.0, dtype=np.float32)
    active_samples = rng.random(zmap.shape) < 0.025
    zmap[active_samples] = rng.uniform(-0.2, 0.1, size=int(active_samples.sum()))
    args = (10.0, 12.0, -0.5, 11.0, 12.2, -0.7, zmap, 0.0, 24.0, 0.1, 0.1, 5.0)
    expected = _reference_link_swept_height_is_safe(*args)

    original_nonzero = np.nonzero

    def guarded_nonzero(values):
        assert np.asarray(values).ndim == 1, "The clearance checker must not materialize full 2D coordinate arrays"
        return original_nonzero(values)

    monkeypatch.setattr(Z.np, "nonzero", guarded_nonzero)
    assert Z._link_swept_height_is_safe(*args) is expected


def test_link_swept_height_chunking_checks_later_blocks_before_approving_link(monkeypatch):
    zmap = np.full((240, 300), -1.0, dtype=np.float32)
    # This raised sample lies in the third candidate row block, still inside
    # the complete cutter reach of the low-Z segment.
    zmap[168, 105] = 0.0
    args = (10.0, 12.0, -1.0, 11.0, 12.0, -1.0, zmap, 0.0, 24.0, 0.1, 0.1, 5.0)
    original_nonzero = np.nonzero

    def guarded_nonzero(values):
        assert np.asarray(values).ndim == 1
        return original_nonzero(values)

    monkeypatch.setattr(Z.np, "nonzero", guarded_nonzero)
    assert Z._link_swept_height_is_safe(*args) is False


def test_link_swept_height_chunking_preserves_safe_clearance_result():
    zmap = np.full((240, 300), -1.0, dtype=np.float32)
    args = (10.0, 12.0, -0.5, 11.0, 12.0, -0.5, zmap, 0.0, 24.0, 0.1, 0.1, 5.0)
    assert Z._link_swept_height_is_safe(*args) is True


def test_extract_runs_groups_contiguous_pixels_without_changing_coordinates():
    active = np.array([
        [False, True, True, False, True, False],
        [False, False, False, False, False, False],
        [True, True, False, True, True, True],
    ], dtype=bool)
    zmap = np.array([
        [0, -0.2, -0.4, 0, -0.6, 0],
        [0, 0, 0, 0, 0, 0],
        [-0.1, -0.3, 0, -0.5, -0.7, -0.9],
    ], dtype=np.float32)

    runs = Z._extract_runs(
        active, zmap, size_x_mm=12.0, size_y_mm=6.0,
        x_left=-6.0, y_top=3.0,
    )

    assert [run["row"] for run in runs] == [0, 0, 2, 2]
    assert [len(run["pts"]) for run in runs] == [2, 1, 2, 3]
    expected = [
        [(-3.0, 2.0, -0.2, 0, 1), (-1.0, 2.0, -0.4, 0, 2)],
        [(3.0, 2.0, -0.6, 0, 4)],
        [(-5.0, -2.0, -0.1, 2, 0), (-3.0, -2.0, -0.3, 2, 1)],
        [(1.0, -2.0, -0.5, 2, 3), (3.0, -2.0, -0.7, 2, 4),
         (5.0, -2.0, -0.9, 2, 5)],
    ]
    for actual_run, expected_run in zip(runs, expected):
        points = actual_run["pts"]
        assert isinstance(points, np.ndarray)
        assert points.dtype == np.float32
        assert points.shape == (len(expected_run), 5)
        np.testing.assert_allclose(points[:, :3], np.asarray(expected_run)[:, :3], atol=1e-6)
        np.testing.assert_array_equal(points[:, 3:], np.asarray(expected_run)[:, 3:])


def test_nearest_order_reverses_compact_runs_without_copying_point_buffers():
    active = np.zeros((2, 6), dtype=bool)
    active[0, 1:5] = True
    active[1, 5] = True
    zmap = np.full((2, 6), -0.4, dtype=np.float32)
    runs = Z._extract_runs(
        active, zmap, size_x_mm=6.0, size_y_mm=2.0,
        x_left=0.0, y_top=2.0,
    )

    ordered = Z._nearest_order(runs, (5.0, 1.5), bidirectional=True)

    assert len(ordered) == 2
    assert ordered[0]["row"] == 0
    assert np.shares_memory(ordered[0]["pts"], runs[0]["pts"])
    assert ordered[0]["pts"][0, 0] > ordered[0]["pts"][-1, 0]


def test_black_pixel_exclusion_keeps_dark_regions_as_untouched_stock(tmp_path):
    pixels = np.full((8, 8), 192, dtype=np.uint8)
    pixels[:2, :2] = 0
    pixels[2:4, 2:4] = 24
    pixels[4:6, 4:6] = 25
    source = tmp_path / "masked-heightmap.png"
    Image.fromarray(pixels, mode="L").save(source)

    preview, depth, zmap, excluded, mask_preview = Z.load_heightmap(
        source, resolution=8, keep_ratio=False, max_depth=2.0,
        white_offset=0.0, exclude_black=True, black_mask_threshold=24,
        return_mask=True,
    )

    assert preview.size == (8, 8)
    assert excluded.dtype == np.bool_
    assert excluded.sum() == 8
    assert np.all(depth[excluded] == 0.0)
    assert np.all(zmap[excluded] == 0.0)
    assert not excluded[4, 4]  # 25/255 is just above the selected threshold.
    assert depth[4, 4] > 0.0
    assert mask_preview is not None and mask_preview.mode == "RGB"
    orange = np.asarray(mask_preview)[excluded]
    assert np.all(orange[:, 0] > orange[:, 1])


def test_linear_bottom_up_order_keeps_rows_sequential_and_alternates_direction():
    active = np.zeros((5, 8), dtype=bool)
    active[0, 1:4] = True
    active[2, 2:6] = True
    active[4, 0:2] = True
    active[4, 5:7] = True
    zmap = np.full((5, 8), -0.4, dtype=np.float32)

    runs = Z._extract_runs(
        active, zmap, size_x_mm=8.0, size_y_mm=5.0,
        x_left=-4.0, y_top=2.5,
    )
    ordered = Z._linear_bottom_up_order(runs, bidirectional=True)

    assert [run["row"] for run in ordered] == [4, 4, 2, 0]
    # The lowest row is traversed from left to right, including its separate runs.
    assert ordered[0]["pts"][0, 0] < ordered[0]["pts"][-1, 0]
    assert ordered[1]["pts"][0, 0] < ordered[1]["pts"][-1, 0]
    # The next row reverses direction: no nearest-neighbour hopping.
    assert ordered[2]["pts"][0, 0] > ordered[2]["pts"][-1, 0]
    assert ordered[3]["pts"][0, 0] < ordered[3]["pts"][-1, 0]


def test_zdepth_first_complete_bottom_row_uses_f150_then_programmed_feed(tmp_path):
    pixels = np.full((24, 24), 255, dtype=np.uint8)
    pixels[20, 2:22] = 0
    pixels[18, 2:22] = 96
    pixels[16, 2:22] = 160
    source = tmp_path / "bottom-up-feed.png"
    output = tmp_path / "bottom-up-feed.nc"
    Image.fromarray(pixels, mode="L").save(source)

    result = Z.generate_zdepth_gcode(
        source, output, size_x_mm=12.0, size_y_mm=12.0,
        resolution=24, max_depth=0.8, white_offset=0.0,
        step_mm=0.5, feed_cut=600.0, feed_plunge=250.0,
        rapid=1200.0, z_safe=5.0, z_travel=1.0,
        tool_type="flat", tool_diameter=0.2, tool_cut_length=1.0,
        compensate_tool=False, optimize_paths=False,
    )
    program = output.read_text(encoding="utf-8")
    cutting_lines = [
        line for line in program.splitlines()
        if line.startswith("G1 X") and " Z-" in line
    ]
    first_slow = next(line for line in cutting_lines if " F150" in line)
    first_normal = next(line for line in cutting_lines if " F600" in line)

    import re
    slow_y = float(re.search(r"Y([-+0-9.]+)", first_slow).group(1))
    normal_y = float(re.search(r"Y([-+0-9.]+)", first_normal).group(1))

    assert result["linear_bottom_up"] is True
    assert result["first_line_row"] == 20
    assert result["first_line_feed_mm_min"] == 150.0
    assert slow_y < normal_y  # Start at the lowest Y row, then work upwards.
    assert "(Path order: linear bottom-up raster with alternating row direction)" in program
    assert "(First complete raster row uses F150, remaining rows use F600)" in program


def test_black_exclusion_is_preserved_through_tool_compensation_and_sweep(tmp_path):
    pixels = np.full((24, 24), 255, dtype=np.uint8)
    pixels[3:21, 3:21] = 128
    pixels[8:16, 8:16] = 0
    source = tmp_path / "relief-with-black-cutout.png"
    output = tmp_path / "relief-with-black-cutout.nc"
    Image.fromarray(pixels, mode="L").save(source)

    result = Z.generate_zdepth_gcode(
        source, output, size_x_mm=12.0, size_y_mm=12.0,
        resolution=24, max_depth=0.8, white_offset=0.0,
        step_mm=0.5, feed_cut=700.0, feed_plunge=250.0,
        rapid=1200.0, z_safe=5.0, z_travel=1.0,
        tool_type="flat", tool_diameter=0.5, tool_cut_length=1.0,
        compensate_tool=True, optimize_paths=False,
        exclude_black=True, black_mask_threshold=8,
    )

    excluded = result["excluded_mask"]
    assert excluded is not None and excluded.sum() == 64
    assert result["excluded_pixels"] == 64
    assert np.all(result["target_surface"][excluded] == 0.0)
    assert np.all(result["toolpath_z_map"][excluded] >= -1e-6)
    assert np.all(result["simulated_surface"][excluded] >= -1e-5)
    assert result["mask_preview_image"] is not None


def test_continuous_clearance_skips_constant_z_segments_before_checker(monkeypatch):
    target = np.full((4, 8), -1.0, dtype=np.float32)
    toolpath = np.full((4, 8), -0.4, dtype=np.float32)
    points = np.asarray([
        [0.5, 1.5, -0.4, 1, 0],
        [1.5, 1.5, -0.4, 1, 1],
        [2.5, 1.5, -0.4, 1, 2],
        [3.5, 1.5, -0.3, 1, 3],
        [4.5, 1.5, -0.3, 1, 4],
    ], dtype=np.float32)
    run = {"row": 1, "pts": points}
    calls = []

    def fake_checker(*args, **kwargs):
        calls.append((args, kwargs))
        return 0.0, 0.0

    monkeypatch.setattr(Z, "_segment_sweep_clearance_lift", fake_checker)
    diagnostics = {}
    changed = Z._enforce_continuous_run_clearance(
        [run], target, toolpath, 1.0, 1.0, 0.0, 4.0,
        "flat", 1.0, 90.0, 0.0, 20.0, diagnostics=diagnostics,
    )

    assert changed == 0
    assert len(calls) == 1
    assert diagnostics == {
        "segments_checked": 1,
        "constant_z_segments_skipped": 3,
        "segments_lifted": 0,
    }


def test_continuous_clearance_precomputes_vbit_profile_once_per_run_set(monkeypatch):
    from vbit_tool_model import vbit_profile as original_profile

    target = np.full((6, 8), -1.0, dtype=np.float32)
    toolpath = np.full((6, 8), -0.8, dtype=np.float32)
    pts = np.asarray([
        [1.5, 1.5, -0.8, 2, 1],
        [2.5, 1.5, -0.7, 2, 2],
        [3.5, 1.5, -0.6, 2, 3],
        [4.5, 1.5, -0.5, 2, 4],
    ], dtype=np.float32)
    calls = []

    def counted_profile(settings):
        calls.append(settings)
        return original_profile(settings)

    monkeypatch.setattr("vbit_tool_model.vbit_profile", counted_profile)
    run = {"row": 2, "pts": pts}
    Z._enforce_continuous_run_clearance(
        [run], target, toolpath, 1.0, 1.0, 0.0, 6.0,
        "v-bit", 2.0, 90.0, 0.2, 2.0,
    )
    assert len(calls) == 1


def test_clearance_fastpath_skips_low_stock_neighbourhood_without_allocating_grid(monkeypatch):
    target = np.full((12, 12), -0.9, dtype=np.float32)
    p0 = (4.5, 6.5, -0.5)
    p1 = (5.5, 6.5, -0.8)
    original_arange = Z.np.arange
    calls = []

    def counted_arange(*args, **kwargs):
        calls.append(args)
        return original_arange(*args, **kwargs)

    monkeypatch.setattr(Z.np, "arange", counted_arange)
    lift = Z._segment_sweep_clearance_lift(
        p0, p1, target, 1.0, 1.0, 0.0, 12.0, "ball", 2.0,
    )
    assert lift == (0.0, 0.0)
    assert calls == []


def test_zdepth_generation_reports_phase_timings_and_clearance_counts(tmp_path):
    pixels = np.full((20, 20), 255, dtype=np.uint8)
    pixels[5:15, 5:15] = 0
    source = tmp_path / "timings.png"
    output = tmp_path / "timings.nc"
    Image.fromarray(pixels, mode="L").save(source)

    result = Z.generate_zdepth_gcode(
        source, output, size_x_mm=10.0, size_y_mm=10.0,
        resolution=20, max_depth=0.6, white_offset=0.0,
        step_mm=0.5, feed_cut=600.0, feed_plunge=200.0,
        rapid=1200.0, z_safe=5.0, z_travel=1.0,
        tool_type="flat", tool_diameter=0.5, tool_cut_length=1.0,
        compensate_tool=True, optimize_paths=False,
    )
    timings = result["phase_timings_ms"]
    assert set(timings) == {
        "map_loading", "tool_compensation", "run_clearance",
        "tool_sweep_simulation", "route_planning", "gcode_emission_and_write",
    }
    assert all(np.isfinite(value) and value >= 0 for value in timings.values())
    assert result["clearance_segments_checked"] >= 0
    assert result["clearance_constant_z_segments_skipped"] >= 0
    assert result["clearance_segments_lifted"] >= 0
