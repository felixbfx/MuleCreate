"""Felix 11.12.: reloading was too hidden. The "Import" category of the outliner carries a framed "Reload" button (symbol
and text) that reads every changed import again and loads the live folder's newest deliveries at once - exactly Load
Latest. Only there when there is something to reload (an import or the live group)."""
import os
import tempfile
import time

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from tests.harness import H, OUT
from tests.test_live import A, B, _Run
from tests.test_load_latest import _write
from tests.test_proxy import BOX, TRI


def _button(h):
    tree = h.w.outliner
    tree.rebuild()
    h.pump(0.05)
    return tree, getattr(tree, "reload_all", None)


def test_reload_button_at_import_reads_imports_and_deliveries(h: H):
    with _Run(h) as r:
        folder = tempfile.mkdtemp()
        path = os.path.join(folder, "thing.usda")
        _write(path, BOX)
        top = h.v.import_mesh(path)
        h.pump(0.05)
        core = h.sc.core
        mesh = next(o for o in core.objects.values() if o.kind == "mesh" and not o.settings.get("live"))
        r.drop("crane", A)
        r.until(lambda: r.part("crane").version == 1, "first delivery shown")
        crane = r.part("crane").object
        r.live.end()
        h.pump(0.2)
        assert not r.live.active

        tree, b = _button(h)
        assert b is not None, "no reload button at the Import category"
        assert b.text() in ("Reload", "Neu laden", "Neu einlesen") and not b.icon().isNull(), (b.text(), b.icon().isNull())
        assert b.isVisible(), "with imports the button is visible"
        assert b.iconSize().width() >= 18, b.iconSize()
        assert b.toolTip(), "the button explains itself"
        box = tree.itemWidget(tree.meshes_root, 0)
        assert box is not None and b.parent() is box
        row = tree.visualItemRect(tree.meshes_root)
        geo = b.geometry().translated(box.pos())
        assert row.top() <= geo.top() and geo.bottom() <= row.bottom() and geo.right() < tree.viewport().width(), \
            (row, geo, tree.viewport().width())
        os.makedirs(OUT, exist_ok=True)
        tree.parentWidget().grab().save(os.path.join(OUT, "outliner_reload_all.png"))

        net = core.objects[mesh.id].geo.net
        time.sleep(0.05)
        _write(path, TRI)
        r.drop("crane", B)
        QTest.mouseClick(b, Qt.LeftButton, Qt.NoModifier, b.rect().center())
        r.until(lambda: core.objects[mesh.id].geo.net.triangle_count == 1, "the import read again")
        r.until(lambda: crane in core.objects and abs(core.objects[crane].geo.net.bbox[1][1] - 5.5) < 1e-5,
                "the newest delivery loaded")
        assert core.objects[mesh.id].geo.net is not net
        _ = top
        r.live.end()

    h.new_scene()
    tree, b = _button(h)
    assert b is not None and not b.isVisible(), "without imports or live parts: no reload button"
