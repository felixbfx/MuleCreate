"""The session: a core scene and what belongs to working on it but is NOT its content.

The content lives in the core (`Session.core`, core.model.Scene): everyone reads it there – through core/read/,
core/selection.py and the computed results of the surfaces – and writes it through Scene.write. The session holds
only:

  basis       the folder the file's paths refer to (imported meshes, videos of the note boards)
  handling    what is drawn on (active drawing plane, active surface or active mesh, active line object, the
              multi set) and the current image of the shots – as ids. It is saved with the file
              (handling()) but is not part of undo. An id that no longer exists in the core (deleted, undo)
              counts as unset when reading – nobody has to keep the handling in sync with the core.
  saved       the number of the core at the last save (dirty)
  file        path: where "Save" writes without asking (None: new, or converted and not yet saved);
              source: what the session was opened from; location: what it stands for – name and folder for backups,
              brief export and review, from opening on (audit G4, N4)

There are no objects, no lists and no reconciliation here. Opening and saving: core/file.py."""
import os

from .. import assoc


def core_suggestion(source):
    """The name under which a converted scene is saved: <name>_kern.mule next to the old file – Mule never overwrites
    the old one (file.save)."""
    return assoc.strip_ext(source) + "_kern" + assoc.EXT


class Session:
    def __init__(self, core, basis=None, handling=None, path=None, source=None):
        self.core = core
        self.basis = os.path.abspath(basis or ".")
        self.path = path
        self.source = source
        self.warnings = []  # files that could not be loaded on opening (imported meshes)
        self.report = {}  # a version 6 file was converted: what was not carried over
        self.saved = core.rev
        b = handling or {}
        self.active_plane = b.get("active_plane")
        self.active_surface = b.get("active_mesh")
        self.active_object = b.get("active_stroke")
        self.last_plane = None  # the most recently used own drawing plane (switch with the key)
        self.multi_ids = [int(i) for i in b.get("multi_ids") or ()]  # the multi set (B)
        self.image = b.get("frame")

    # --- Handling: ids, checked against the core when reading ------------------------------------------------------
    @property
    def active_plane(self):
        """Id of the active drawing plane – if it does not exist (any more), the first fixed plane (None: no plane)."""
        o = self.core.objects.get(self._plane)
        if o is not None and o.kind == "plane":
            return o.id
        return next((o.id for o in self.core.objects.values() if o.kind == "plane" and o.settings.get("preset")), None)

    @active_plane.setter
    def active_plane(self, id):
        self._plane = id

    @property
    def active_surface(self):
        """Id of the surface or mesh drawn on instead of the plane – or None."""
        from . import read
        hit = read.find(self.core, self._surface) if self._surface is not None else None
        return self._surface if hit is not None and (hit[1] is not None or hit[0].kind == "mesh") else None

    @active_surface.setter
    def active_surface(self, id):
        self._surface = id

    @property
    def canvas(self):
        """Id of what is drawn on: the active surface (or mesh), otherwise the active plane."""
        fl = self.active_surface
        return fl if fl is not None else self.active_plane

    @property
    def active_object(self):
        """Id of the line object drawn into – or None."""
        o = self.core.objects.get(self._object)
        return o.id if o is not None and o.kind == "lines" else None

    @active_object.setter
    def active_object(self, id):
        self._object = id

    @property
    def last_plane(self):
        """Id of the most recently used own drawing plane – otherwise the most recently created, otherwise None."""
        o = self.core.objects.get(self._last)
        if o is not None and o.kind == "plane":
            return o.id
        own = [o.id for o in self.core.objects.values() if o.kind == "plane" and not o.settings.get("preset")]
        return own[-1] if own else None

    @last_plane.setter
    def last_plane(self, id):
        self._last = id

    @property
    def image(self):
        """The current image of the shots, in the scene's range."""
        from . import read
        start, end = read.image_area(self.core)
        return start if self._image is None else int(min(max(int(self._image), start), end))

    @image.setter
    def image(self, value):
        self._image = value

    def handling(self):
        """The handling as it is saved with the file."""
        return {"active_plane": self.active_plane, "active_mesh": self.active_surface,
                "active_stroke": self.active_object, "frame": int(self.image),
                "multi_ids": [int(i) for i in self.multi_ids]}

    # --- File ----------------------------------------------------------------------------------------------------
    @property
    def location(self):
        """The file the session stands for: its path – a converted scene, until it is saved, already its
        suggestion <name>_kern.mule next to the source (backups, brief and review carry from the start the name
        under which it will lie afterwards) – a new one None."""
        if self.path:
            return self.path
        return core_suggestion(self.source) if self.source else None

    # --- saved? ----------------------------------------------------------------------------------------------
    @property
    def dirty(self):
        return self.core.rev != self.saved

    @dirty.setter
    def dirty(self, value):
        if not value:
            self.saved = self.core.rev
