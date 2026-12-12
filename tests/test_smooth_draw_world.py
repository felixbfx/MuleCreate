"""Smooth slider while drawing in world units (Felix 11.12.): the same slider value gives the same string radius in the
world – whatever the pen size, pen mode (world/pixels) or the distance of the drawing surface. The same scale as J
(core/shapes.smooth_radius)."""
from tests.harness import H
from sketch_machine.core import shapes


def _world_radius(h: H):
    """The string radius the drawing uses (pixels) back in world units at the depth it was measured at."""
    v = h.v
    depth = (v.current[-1] - v.cam.eye) @ -v.cam.back if v.current else v.cam.dist
    return float(v._smooth_radius() * v._world_per_px(depth))


def test_smooth_string_radius_is_absolute_in_world_units(h: H):
    h.new_scene()
    h.draw_mode()
    v = h.v
    value = 0.5
    v.set_smooth(value)
    dist0, pen_px0, pen_world0, mode0 = v.cam.dist, v.pen_px, v.pen_world, v.pen_world_mode
    radii = {}
    try:
        for mode in (True, False):
            for pen in (1.0, 4.0):
                for dist in (1.0, 6.0):
                    v.pen_world_mode = mode
                    v.pen_px, v.pen_world = pen_px0 * pen, pen_world0 * pen
                    v.cam.dist = dist0 * dist
                    radii[f"{'world' if mode else 'px'} pen x{pen:g} dist x{dist:g}"] = _world_radius(h)
    finally:
        v.cam.dist, v.pen_px, v.pen_world, v.pen_world_mode = dist0, pen_px0, pen_world0, mode0
        v.set_smooth(0.0)
    want = shapes.smooth_radius(value)
    text = ", ".join(f"{k}: {r * 100:.2f} cm" for k, r in radii.items())
    assert all(abs(r - want) < 1e-6 * max(want, 1.0) for r in radii.values()), \
        f"string radius should be {want * 100:.2f} cm everywhere: {text}"
    assert v.smooth_text() == "0", "slider 0: off"
