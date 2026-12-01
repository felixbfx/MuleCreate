"""Line.data is read-only all the way down, like the data of surfaces and paint strokes (review G5, 1.1): a nested
list changed in place would change the backup's save copy while it is packed on another thread, and undo."""
LEVEL = "core"


def test_nested_line_data_cannot_be_changed_in_place(h=None):
    from sketch_machine.core import model
    ln = model.Line(1, [0, 1], [1.0, 1.0], data={"color": [1, 2, 3], "sub": {"a": [1]}})
    for change in (lambda: ln.data["color"].append(4), lambda: ln.data["sub"].__setitem__("b", 2),
                   lambda: ln.data["sub"]["a"].append(2), lambda: ln.data.__setitem__("x", 1)):
        try:
            change()
        except (TypeError, AttributeError):
            continue
        raise AssertionError(f"changed in place: {dict(ln.data)}")
    assert model.raw(ln.data) == {"color": [1, 2, 3], "sub": {"a": [1]}}, "the file still gets lists"
