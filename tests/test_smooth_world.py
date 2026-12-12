"""Smoothing (J) in world units (Felix 11.12.): the same slider value smooths with the same radius in the world on every
selected object – not relative to the edge length, the object's size or its transform."""
import numpy as np

from tests import core_build as ka
from tests.harness import H
from sketch_machine.core import model, shapes

WAVE, AMP = 0.2, 0.02  # wobble on every line: wavelength and amplitude in world units (meters)


def _wavy(length, scale=1.0):
    """Points of a straight line of length length (world) along x with a fine wobble in z – divided by scale (the
    object then gets the size scale, so that the world points are the same)."""
    x = np.linspace(0, length, int(length / WAVE * 40) + 1)
    return np.stack([x, np.zeros_like(x), AMP * np.sin(2 * np.pi * x / WAVE)], 1) / scale


def _middle_amplitude(world):
    """Largest deviation in z (world) in the middle third of the line (away from the fixed ends)."""
    x = world[:, 0]
    mid = (x > x.min() + (x.max() - x.min()) / 3) & (x < x.max() - (x.max() - x.min()) / 3)
    return float(np.abs(world[mid, 2]).max())


def test_smoothing_radius_is_absolute_in_world_units(h: H):
    """Three lines with the same wobble in the world: 2 m (plain), 8 m (longer edge), 2 m in an object with size 4
    (local 0.5 m). J with the same value on all three: the wobble left over is the same in the world – and it is what a
    Gaussian of the radius shapes.smooth_radius(value) leaves of this wavelength."""
    h.new_scene()
    specs = {"2 m": (2.0, 1.0), "8 m": (8.0, 1.0), "2 m, size 4": (2.0, 4.0)}
    refs = {}
    for name, (length, scale) in specs.items():
        oid = ka.object(h)
        lid = ka.line(h, oid, _wavy(length, scale), node=(0, len(_wavy(length, scale)) - 1))
        refs[name] = (oid, lid)
    core = h.sc.core
    oid4 = refs["2 m, size 4"][0]
    core.write(oid4, transform=model.Transform(np.eye(3) * 4.0, np.zeros(3)))
    ka.done(h)
    h.edit_mode("edge")
    h.v.edge_selection = [("line", oid, lid) for oid, lid in refs.values()]
    h.v._changed()
    value = 0.4
    h.v.start_smooth()
    assert h.v._val is not None and h.v._val["kind"] == "smooth", "J tool runs"
    h.v._value_set(value)
    h.v.finish_value(True)
    amps = {}
    for name, (oid, lid) in refs.items():
        o = core.objects[oid]
        amps[name] = _middle_amplitude(o.world()[o.geo.line(lid).idx])
    radius = shapes.smooth_radius(value)
    wave = _wavy(WAVE)  # one wavelength: the radius counts along the line (arc length), the wobble lengthens it
    wave_arc = float(np.linalg.norm(np.diff(wave, axis=0), axis=1).sum())
    expected = AMP * np.exp(-0.5 * (2 * np.pi * radius / wave_arc) ** 2)
    text = ", ".join(f"{k}: {v * 1000:.2f} mm" for k, v in amps.items())
    assert all(abs(a - expected) < 0.03 * AMP for a in amps.values()), \
        f"wobble left of {AMP * 1000:.0f} mm (radius {radius * 100:.2f} cm, expected {expected * 1000:.2f} mm): {text}"
    spread = max(amps.values()) - min(amps.values())
    assert spread < 0.02 * AMP, f"not the same in the world: {text}"
    return text


def test_smoothing_radius_scale_is_fixed(h: H):
    """The slider scale is absolute: 0 = off, 1 mm … 10 m logarithmic; from a radius of the edge's length on the edge
    is straight."""
    from sketch_machine import components
    assert shapes.smooth_radius(0) == 0
    assert abs(shapes.smooth_radius(1e-9) - 0.001) < 1e-6 and abs(shapes.smooth_radius(1.0) - 10.0) < 1e-9
    seg = _wavy(2.0)
    out = components.smooth_points(seg, 2.0)
    assert np.abs(out[:, 2]).max() < 1e-12 and np.allclose(out[[0, -1]], seg[[0, -1]]), "straight, ends stay"
