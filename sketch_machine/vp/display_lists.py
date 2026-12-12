"""Display lists for the renderer: strokes, surfaces, planes, meshes.

ONE mechanism (PLAN_2, step D): per line object the lists remember what they built and from which parts of the
core object (geometry block, surfaces, painting, settings - compared by identity) plus the view state that concerns
this object (selection, hover tint, mode). An object whose parts and state are the same keeps its entries - the very
same objects; the renderer recognises by that what it has to process and upload. So a write costs what it touched:
the core replaces only the parts it changed (model.change / touched); a line whose points are the same keeps
its point array (read.local), a surface the write did not touch keeps its display net (read.net hangs on the
computed result), an imported mesh keeps its entry as long as its triangles and its transform are the same. Undo and redo
are the same case: parts are put back, what was built from them is still known or is rebuilt - nothing else.

Transform: the entries of a line object and of its surfaces hold points RELATIVE TO THE OBJECT and name the object (its
id); where it stands the renderer reads from the transform table (_lagen). A new transform of an object therefore changes no
entry (Viewport.update_transform). Copies under generators and instances are cut and offset here, in the coordinates of
their object too (generators.in_object_space): they depend only on where the object stands RELATIVE to its
generators - a group moved as a whole changes nothing.

Generators (symmetry, array): objects below them are multiplied here - the original cut at the mirror plane,
the copies cut and offset (generators.py). Copies are pure display: they show no selection
or active coloring (the original is edited), lines on them belong to the copy of their surface."""
from .common import *  # noqa: F401,F403
from .. import counters, lru
from .. import generators
from ..geometry import Geometry
from ..core import read, model
from ..core.tool import node

_GEN_CACHE = generators.LRU()


class _MeshEntry:
    """What the renderer reads of an imported mesh: its triangles relative to it (geo), where it stands (xform, 4x4),
    its display id. original: the mesh of the scene itself - only these the renderer gathers into its common block; a
    copy under a generator (same geometry, other matrix, own display id) and the pick item of a surface are drawn
    one by one."""
    __slots__ = ("geo", "xform", "id", "missing", "hidden", "original")

    def __init__(self, geo, xform, vid, original):
        self.geo, self.xform, self.id, self.missing, self.hidden, self.original = geo, xform, vid, False, False, original


def _f4(a):
    return np.ascontiguousarray(a, dtype="f4")


class Strokes:
    """The stroke entries of the scene for an image, per line object: je[id] = (lines, painting strokes) - tuples of
    entries (points, widths, rgba, style, surface ids, (normals, depth of the painting) or None, id of the object).
    nr counts the lists of one viewport; the log of the viewport (shared by its lists) says per nr which objects have
    other entries than in the list before - so the renderer looks only at those (other_since). Iterating yields all
    entries (painting first, in painting order, then the lines) - for tests and tools that read the list as a whole."""
    __slots__ = ("je", "nr", "_log", "_flat", "_positions")

    def __init__(self, je, nr, log):
        self.je, self.nr, self._log, self._flat, self._positions = je, nr, log, None, None

    def position(self, oid):
        """Place of an object in the list (objects that are not in it: behind all)."""
        if self._positions is None:
            self._positions = {k: i for i, k in enumerate(self.je)}
        return self._positions.get(oid, len(self._positions))

    def other_since(self, old):
        """Ids of the objects whose entries are others than in the list old -> set, or None: not known (old is not
        an earlier list of the same log)."""
        if not isinstance(old, Strokes) or old._log is not self._log or old.nr > self.nr:
            return None
        out = set()
        for n in range(old.nr + 1, self.nr + 1):
            a = self._log.get(n)
            if a is None:
                return None
            out |= a
        return out

    def _list(self):
        if self._flat is None:
            paint = sorted((e for _lines, p in self.je.values() for e in p), key=lambda e: e[5][1])
            self._flat = paint + [e for lines, _p in self.je.values() for e in lines]
        return self._flat

    def __iter__(self):
        return iter(self._list())

    def __len__(self):
        return len(self._list())

    def __getitem__(self, k):
        return self._list()[k]

    def __add__(self, other):
        return self._list() + list(other)


def _paint_scale(n):
    """Painting lies at the depth of its order: stroke of rank r (0 = the oldest) at (r + 1) / scale, scale a power of
    two above n (at least 1024) - a new stroke on top moves no other one (only crossing a power of two does). Only the
    order of the depths counts (painting pass: depth test among the painting strokes), exact in single precision."""
    scale = 1024
    while scale <= n:
        scale *= 2
    return scale


def _same(a, b):
    """Two flat sequences of parts: the same objects (numbers, names and None by value)?"""
    return len(a) == len(b) and all(x is y or (type(x) in (int, bool, str) and x == y) for x, y in zip(a, b))


def _same_entries(a, b):
    if isinstance(a, np.ndarray) or isinstance(b, np.ndarray):
        return a is b or (np.shape(a) == np.shape(b) and np.array_equal(a, b))
    if isinstance(a, (tuple, list)) and isinstance(b, (tuple, list)):
        return len(a) == len(b) and all(_same_entries(x, y) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_same_entries(a[k], b[k]) for k in a)
    return a == b


class DisplayListMixin:
    def _transforms(self):
        """{id of a line object: 3x4 matrix local -> world (float32)} for the transform table of the renderer - from the
        core. The same dict as long as the core is the same state; per transform the same array (the renderer compares by
        identity and writes only the rows of the objects whose transform is another)."""
        core = self.scene.core
        hit = self.__dict__.get("_transforms_memo")
        if hit is None or hit[0] is not core or hit[1] != core.rev:
            hit = self._transforms_memo = (core, core.rev, {o.id: read.matrix34(o.transform) for o in core.objects.values()
                                                       if o.kind == "lines"})
        return hit[2]

    def _scene_wide(self):
        """What the lists need from the scene as a whole -> (ids of everything hidden, copies under generators and
                instances {object id: [(key, operations)]}, {object id: {keys}}). Hidden depends on hierarchy, visibility and
                the surface records, the copies (read.copies - the same ones the selection reads) on hierarchy,
                visibility, transform and settings of the objects: the same parts -> the same answer (a write into a geometry
                asks nothing anew). Looked at is only what has changed since the last time (Scene.changed_since)."""
        core, sc = self.scene.core, self.scene
        memo = self.__dict__.get("_scenes_memo")
        if memo is None or memo[0] is not sc or memo[5] is not core:
            memo = self._scenes_memo = [sc, None, frozenset(), None, ({}, {}), core, {}]
        if memo[1] != core.rev:
            new = memo[1] is None
            if not new:
                objects, gone = core.changed_since(memo[1])
                new = bool(gone) or any(not _same(memo[6].get(o.id, ()), (o.parent, o.visible, o.surfaces))
                                       for o in objects)
            if new:
                memo[6] = {o.id: (o.parent, o.visible, o.surfaces) for o in core.objects.values()}
                gone = read.hidden_ids(core)
                memo[2] = memo[2] if memo[2] == gone else gone  # (the same set: what hangs on it stays valid)
            memo[1] = core.rev
        copies = read.copies(core)
        if memo[3] is not copies:
            memo[3], memo[4] = copies, (copies, {oid: {k for k, _ in seqs} for oid, seqs in copies.items()})
            self._under_copies = (frozenset(copies) | {o.id for o in core.objects.values() if o.kind == "null"
                                                       and read.null_kind(o) != "null"} if copies else frozenset())
        return (memo[2], *memo[4])

    def _copies_in_object(self, o, copies):
        """The copies of a line object (operations in ITS coordinates) -> ([operations], fingerprint) or (None, None)."""
        seqs = copies.get(o.id)
        if seqs is None:
            return None, None
        frame = o.transform.matrix()
        here_ids = [generators.in_object_space(ops, frame) for _key, ops in seqs]
        return here_ids, tuple((key, generators.ops_key(h)) for (key, _ops), h in zip(seqs, here_ids))

    def _note_glow(self):
        """Notes mode with a selected note: the parts it is connected to -> ({object id: strength},
        {line id: strength}); 1 = part at the end of a leader line (on a line: only this line), 0.5 = arm of the
        octopus. If an anchor point is clicked (ws.active_anchor), only its parts."""
        ws = self.ws
        if not (self.notes_active and ws.notes_visible) or ws.active_note is None or getattr(self, "_clean_frame", False):
            return {}, {}
        core = self.scene.core
        note = read.note(self.scene, ws.active_note)
        if note is None or not any(n.id == note.id for n in self.note_list()):
            return {}, {}
        focus = ws.active_anchor[1] if ws.active_anchor and ws.active_anchor[0] == note.id else None
        objs, lines = {}, {}
        for j, a in enumerate(note.anchors):
            if focus is not None and j != focus:
                continue
            if a.curve_id is not None:
                lines[a.curve_id] = 1.0
            else:
                oid = self._anchor_object(note.id, j, a.point)
                if oid is not None:
                    objs[oid] = 1.0
            for m in a.members:
                if m.curve_id is not None:
                    lines.setdefault(m.curve_id, 0.5)
                elif read.kind(core, m.obj_id) == "null":  # a null: everything in it
                    for i in read.descendants(core, m.obj_id):
                        objs.setdefault(i, 0.5)
                elif read.find(core, m.obj_id) is not None:
                    objs.setdefault(m.obj_id, 0.5)
        return objs, lines

    def _anchor_object(self, nid, j, point):
        """id of the object at the fixed anchor point (as in the Sketch Brief: nearest surface, mesh or line) -
        or None. Remembered per state of the core."""
        from ..brief import _locate
        core = self.scene.core
        cache = self.__dict__.get("_anchor_hits")
        if cache is None or cache[0] is not core or cache[1] != core.rev:
            cache = self._anchor_hits = (core, core.rev, {})
        key = (nid, j, np.asarray(point, float).tobytes())
        if key not in cache[2]:
            lru.trim(cache[2], 4096)
            surfaces = [(o, fl) for o, fl in self._visible_surfaces() if not model.helper_surface(fl)]
            vis = {"core": core, "surfaces": [fl for _o, fl in surfaces], "owner": {fl.id: o for o, fl in surfaces},
                   "meshes": self._visible_meshes(), "curves": self._shown_lines()}
            hit = _locate(vis, point, max(0.005 * float(self.cam.dist), 1e-3))
            cache[2][key] = hit[1].id if hit is not None else None
        return cache[2][key]

    @staticmethod
    def _glow_surface(entry, strength, outlines):
        """Surface entry tinted magenta, with a magenta outline (selected note, connected part)."""
        glaze, mix, _, alpha = NOTE_GLOW[strength]
        line = _rgba(theme.OCTOPUS)
        entry["state"] = (*line[:3], max(glaze, entry["state"][3]))
        entry["line"] = (*line[:3], alpha)
        entry["outlines"] = outlines()
        entry["emphasis"] = 1
        return entry

    def _stroke_draw_list(self):
        """All lines plus the stroke currently being created (scene and live part together)."""
        return self._scene_stroke_list() + self._live_draw_list()

    def _stroke_view(self):
        """The view state the stroke entries depend on, sorted per object: colors of selection, hover, notes."""
        selected = set(self.selection)
        tint = {}  # edge reference -> rgba
        # colors of the surface (selection, hover): opacity 2 = the stroke shader shows them at full brightness, without
        # light, shadow and tint from helper planes (harbor test 10.11.: selected lines were barely recognizable)
        ui = lambda color: (*_rgba(color)[:3], 2.0)
        if self.edge_selection:
            sel = ui(SELECTED_STROKE_COLOR)
            tint.update({r: sel for r in self.edge_selection})
        if self.select_mode and self._select_hover is not None:
            tint[self._select_hover[0]] = ui(CONNECT_COLOR)
        glow_objs, glow_lines = self._note_glow()
        for cid, strength in glow_lines.items():  # selected note: connected lines magenta
            owner = read.owner(self.scene.core, cid)
            if owner is not None:
                tint[("line", owner.id, cid)] = self._mix(_rgba(STROKE_COLOR), _rgba(theme.OCTOPUS), NOTE_GLOW[strength][1])
        tint.update({r: _rgba(c) for r, c in getattr(self, "_extra_tint", {}).items()})  # clean_image(lines=…)
        seg_tint = {}  # (stroke_id, line_id) -> {(a, b): rgba} - partial edges
        for r in self.seg_selection:
            seg_tint.setdefault(r[1:3], {})[r[3:5]] = ui(SELECTED_STROKE_COLOR)
        if self.select_mode and self._select_hover is not None and self._select_hover[0][0] == "seg":
            r = self._select_hover[0]
            seg_tint.setdefault(r[1:3], {})[r[3:5]] = ui(CONNECT_COLOR)
        tint_of, seg_of = {}, {}
        for r, col in tint.items():
            if r is not None:  # (line without object, e.g. a preview: belongs to none)
                tint_of.setdefault(r[1], []).append((r, tuple(col)))
        for (oid, cid), parts in seg_tint.items():
            seg_of.setdefault(oid, []).append((cid, tuple(sorted(parts.items()))))
        return types.SimpleNamespace(
            selected=selected, tint=tint, seg_tint=seg_tint, glow_objs=glow_objs,
            tint_of={k: tuple(sorted(v)) for k, v in tint_of.items()},
            seg_of={k: tuple(sorted(v)) for k, v in seg_of.items()},
            paper=np.array(_rgba(theme.PAPER)[:3]), edge_color=_rgba(theme.EDGE_LINE_COLOR),
            edge_glow=bool(self.select_mode and self.ws.component == "edge"),
            faint=getattr(self, "_faint", ()))  # clean_image(faint=…): weakly highlighted (note octopus)

    def _scene_stroke_list(self):
        """All lines of the scene for the ribbons (strokes: entries per line object) - without the stroke currently
                being created (_live_draw_list). Looked at are only the objects that can have other entries than last time:
                those the core names as changed since the last list (Scene.changed_since), those whose view state is another
                (selection, hover, notes) and, if the copies under generators are others, the objects under generators. Of
                these, an object whose parts in the core and whose view state are the same keeps its entries (see module
                head). Something that concerns all lines (mode, layers, theme, what is hidden) looks at every object. No
                change: the same list. Highlights (selection, hover, connect) color the line itself instead of laying a
                second one over it - otherwise the graphite stroke would show through the gaps of the pencil grain."""
        core = self.scene.core
        v = self._stroke_view()
        hidden_ids, copies, keysets = self._scene_wide()
        shared = (v.edge_color, v.edge_glow, tuple(v.paper), hidden_ids, tuple(sorted(self.ws.layers_visible.items())),
                  bool(self.select_mode), bool(self.planes_visible), theme.COLOR_COMPRESS, theme.COLOR_VIEW, theme.dark,
                  theme.PAPER.rgba(), tuple(np.asarray(e.normal, float).tobytes() for e in read.planes(core)),
                  self.ws.display_res, self.ws.auto_res, self._clean_copies(),
                  # (the base colors of every line: pencil/chalk, selection, notes)
                  tuple(_rgba(STROKE_COLOR)), tuple(_rgba(SELECTED_STROKE_COLOR)), tuple(_rgba(theme.OCTOPUS)))
        st = self.__dict__.get("_stroke_memo")
        if st is None or st.core is not core:
            st = self._stroke_memo = types.SimpleNamespace(
                core=core, rev=None, shared=None, vis={}, copies=None, memo={}, je={}, rank={}, scale=1, entry_list=None, log={}, nr=0,
                ghost={}, by_order={}, top=-1, max_order=None, depth={})
        # view state per object (only objects that have one): what the entries of an object depend on besides its parts
        special = set(v.selected) | set(v.faint) | set(v.glow_objs) | set(v.tint_of) | set(v.seg_of)
        vis = {i: (i in v.selected, i in v.faint, v.glow_objs.get(i), v.tint_of.get(i), v.seg_of.get(i))
                 for i in special}
        if st.rev is None or st.shared != shared:
            check = [o.id for o in core.objects.values() if o.kind == "lines"] + [i for i in st.memo
                                                                                      if i not in core.objects]
        else:
            shared = st.shared  # (the same object: the comparison per object costs nothing)
            objects, gone = core.changed_since(st.rev)
            check = {o.id for o in objects} | set(gone)
            check.update(i for i in vis.keys() | st.vis.keys() if vis.get(i) != st.vis.get(i))
            if copies is not st.copies:
                check.update(copies)
                check.update(st.copies or ())
        st.rev, st.shared, st.vis, st.copies = core.rev, shared, vis, copies
        other, rank_new = set(), False
        added, removed, twice = set(), set(), False  # painting: (order, id) that came and went
        for oid in check:
            o = core.objects.get(oid)
            if o is None or o.kind != "lines":
                old = st.memo.pop(oid, None)
                if old is not None:
                    other.add(oid)
                    rank_new = rank_new or bool(old[4])
                    removed.update(old[4])
                    twice = twice or not isinstance(old[4], frozenset)
                continue
            base = self._stroke_basis(o, v)
            here_ids, kop = self._copies_in_object(o, copies)
            key = (shared, tuple(base), o.id in v.selected, v.tint_of.get(o.id), v.seg_of.get(o.id), kop)
            parts = (o.geo, o.surfaces, o.paint, o.settings)
            memo = st.memo.get(oid)
            counters.C["strich_objekte_geprueft"] += 1
            if memo is not None and memo[0] == key and here_ids is None and not _same(memo[1], parts):
                swapped = self._widths_swapped(memo, parts)  # a write of widths: the same entries with the new widths
                if swapped is not None:
                    st.memo[oid] = (key, parts, *swapped, memo[4])
                    other.add(oid)
                    continue
                old = memo[1]
                if old[0] is o.geo and old[1] is o.surfaces and old[3] is o.settings:
                    # only the painting is another (painting, the eraser): the line entries stay, of the painting only
                    # the new strokes are assembled (_object_shape)
                    counters.C["strich_objekte_malerei"] += 1
                    painted = self._object_shape(o, lambda o=o: read.associated(o), hidden_ids)[1]
                    keys = frozenset((p[0], p[1]) for p in painted)
                    if self.VERIFY_LISTS:
                        fresh = self._owner_entries(o, base, v, hidden_ids, copies, keysets, here_ids)
                        assert _same_entries(fresh, (list(memo[2]), painted)), \
                            f"entries of \"{o.name}\" after a change of its painting are stale"
                    was = frozenset(memo[4])
                    if keys != was:
                        rank_new = True
                        twice = twice or not isinstance(memo[4], frozenset)
                        added.update(keys - was)
                        removed.update(was - keys)
                    st.memo[oid] = (key, parts, memo[2], painted, keys)
                    other.add(oid)
                    continue
            if memo is None or memo[0] != key or not _same(memo[1], parts):
                counters.C["strich_objekte"] += 1
                lines, painted = self._owner_entries(o, base, v, hidden_ids, copies, keysets, here_ids)
                # painting: (order, id) - a set; under generators the copies name the same ones: then sorted, with them
                listed = [(p[0], p[1]) for p in painted]
                paint_keys = frozenset(listed)
                if len(paint_keys) != len(listed):
                    paint_keys = tuple(sorted(listed))
                was = memo[4] if memo is not None else frozenset()
                if paint_keys != was:
                    rank_new = True
                    twice = twice or not isinstance(paint_keys, frozenset) or not isinstance(was, frozenset)
                    added.update(set(paint_keys) - set(was))
                    removed.update(set(was) - set(paint_keys))
                st.memo[oid] = (key, parts, tuple(lines), painted, paint_keys)
                other.add(oid)
        if self.VERIFY_LISTS:  # tests: every object NOT looked at again has the entries it would get now
            for o in core.objects.values():
                memo = st.memo.get(o.id)
                if o.kind != "lines" or o.id in other or memo is None:
                    continue
                base = self._stroke_basis(o, v)
                fresh = self._owner_entries(o, base, v, hidden_ids, copies, keysets, self._copies_in_object(o, copies)[0])
                assert _same_entries(fresh, (list(memo[2]), memo[3])), \
                    f"remembered stroke entries of \"{o.name}\" are stale"
                assert _same(memo[1], (o.geo, o.surfaces, o.paint, o.settings)), \
                    f"the kern did not name \"{o.name}\" as changed, but its parts are others"
        if rank_new and (twice or not self._paint_ranks_follow(st, added, removed)):
            # painting: depth by order over all objects - another set of strokes: look which depths moved
            all_items = sorted(k for m in st.memo.values() for k in m[4])
            old, old_scale = st.rank, st.scale
            st.rank = {k: i for i, k in enumerate(all_items)}
            st.scale = _paint_scale(len(all_items))
            st.ghost, st.top = {}, len(all_items) - 1
            st.max_order = all_items[-1][0] if all_items else None
            st.by_order = {}
            for k, r in st.rank.items():
                st.by_order.setdefault(k[0], {})[r] = 1
            # a new stroke on top (the usual case: painting) moves no other one - only the objects whose strokes now
            # lie at another depth get new entries (before: every object with painting, ~2000 strokes at the harbor)
            other.update(i for i, m in st.memo.items() if m[4] and (
                st.scale != old_scale or any(old.get(k) != st.rank[k] for k in m[4])))
        if not other and st.entry_list is not None:
            return st.entry_list
        je, n = dict(st.je), st.scale
        if any(oid in st.memo and oid not in je for oid in other):  # objects came: the list in the order of the core
            je = {o.id: je.get(o.id) for o in core.objects.values() if o.id in st.memo}
        for oid in other:
            memo = st.memo.get(oid)
            if memo is None:
                je.pop(oid, None)
                st.depth.pop(oid, None)
                continue
            # (an entry whose stroke keeps its depth stays the same entry: the renderer then leaves it where it is)
            before, now, out = st.depth.get(oid, {}), {}, []
            for order, sid, e in memo[3]:
                d = (st.rank[(order, sid)] + 1) / n
                hit = before.get(id(e))
                if hit is None or hit[0] is not e or hit[1] != d:
                    hit = (e, d, (*e[:5], (e[5], d), *e[6:]))
                now[id(e)] = hit
                out.append(hit[2])
            st.depth[oid] = now
            je[oid] = (memo[2], tuple(out))
        st.je, st.nr = je, st.nr + 1
        st.log[st.nr] = frozenset(other)
        st.log.pop(st.nr - 256, None)
        st.entry_list = Strokes(je, st.nr, st.log)
        return st.entry_list

    @staticmethod
    def _paint_ranks_follow(st, added, removed):
        """Depths of the painting after a change of the set of strokes, without ranking all of them anew (the memo of
        _scene_stroke_list: rank (order, id) -> place, by_order: order -> {place: count}). A stroke that goes keeps its
        place unused (ghost); a stroke that comes takes: its former place (Undo), the place of the stroke it is a
        piece of (the eraser cut it: the same order - every piece lies at the depth of the stroke, as it did), or a new
        place on top (painting). Only the order of the places counts (painting pass: depth test among the painting
        strokes) - it stays that of (order, id) as long as no other stroke has the same order. -> True, or False if
        not possible (then everything is ranked anew, as before)."""
        if st.top < 0 or not st.rank or len(st.ghost) > 2 * len(st.rank) + 4096:  # (many gone: all anew, tidied)
            return False
        by_order, cut = st.by_order, {}
        for k in removed:
            r = st.rank.pop(k, None)
            if r is None:
                return False
            st.ghost[k] = r
            at = by_order[k[0]]
            at[r] -= 1
            if not at[r]:
                del at[r]
            cut.setdefault(k[0], set()).add(r)
        for k in sorted(added):
            same = by_order.get(k[0], {})
            r = st.ghost.pop(k, None)
            if r is None and len(cut.get(k[0], ())) == 1:
                r = next(iter(cut[k[0]]))
            if r is None and (st.max_order is None or k[0] > st.max_order):
                r = st.top = st.top + 1
                st.max_order = k[0]
            if r is None or any(x != r for x in same):  # (another stroke of the same order elsewhere)
                return False
            st.rank[k] = r
            same[r] = same.get(r, 0) + 1
            by_order[k[0]] = same
        return _paint_scale(st.top + 1) == st.scale

    @staticmethod
    def _widths_swapped(memo, parts):
        """The remembered entries of a line object (memo of _scene_stroke_list) for its parts now, if these differ from the
        remembered ones only in widths (a width drag; core: only_widths) - the same entries with the new width arrays:
        (lines, painted). None if not, or if an entry does not carry the widths of its part itself (pieces of a line in
        edge selection) - then the object is assembled anew."""
        old = memo[1]
        if old[1] is not parts[1] or old[3] is not parts[3] or not model.only_widths(old[0], parts[0])                 or not model.only_widths(old[2], parts[2]):
            return None
        swap = {}
        for a, b in zip((*old[0].lines, *old[2]), (*parts[0].lines, *parts[2])):
            if swap.setdefault(id(a.width), b.width) is not b.width:
                return None  # two lines shared their widths (an extruded copy) and no longer do: which entry is whose?
        try:
            lines = tuple((e[0], swap[id(e[1])], *e[2:]) for e in memo[2])
            painted = [(order, sid, (e[0], swap[id(e[1])], *e[2:])) for order, sid, e in memo[3]]
        except KeyError:
            return None
        return lines, painted

    def _stroke_basis(self, o, v):
        """Base color of the lines of a line object by its view state (selected, weakly highlighted, note, edge mode)."""
        base = (*_rgba(SELECTED_STROKE_COLOR)[:3], 2.0) if o.id in v.selected else _rgba(STROKE_COLOR)
        if o.id in v.faint and o.id not in v.selected:
            base = self._mix(base, _rgba(SELECTED_STROKE_COLOR), FAINT_MIX)
        if o.id in v.glow_objs and o.id not in v.selected:
            base = self._mix(base, _rgba(theme.OCTOPUS), NOTE_GLOW[v.glow_objs[o.id]][1])
        if v.edge_glow and o.id not in v.selected:  # edge mode: highlight lines slightly
            base = self._mix(base, _rgba(SELECTED_STROKE_COLOR), EDIT_GLOW)
        return base

    def _owner_entries(self, o, base, v, hidden_ids, copies, keysets, here_ids):
        """(line entries, painting entries) of one line object - relative to it; under generators and instances its
                copies too (here: their operations in its coordinates)."""
        owners = lambda: read.associated(o)  # noqa: E731 - (derived per object version: only when the lines are assembled)
        edge_ids = set()
        if self.select_mode:
            # edit mode: outer lines of surfaces (outline, border curves, cross-sections) dark petrol - belong to the surface
            show = self.ws.layers_visible.get("surfaces", True)
            for fl in o.surfaces:
                if fl.id not in hidden_ids and (self.planes_visible if model.helper_surface(fl) else show) \
                        and read.has_shape(o, fl):
                    edge_ids.update(read.outlines(fl, o.geo))
        mine, mine_paint = [], []
        self._owner_lines(o, mine, mine_paint, base, v.tint, v.seg_tint, edge_ids, v.edge_color, v.edge_glow,
                          owners, hidden_ids, v.paper, v.selected)
        if here_ids is None:
            return mine, mine_paint
        # under a generator: the original (cut) with its state, the copies neutral - they show
        # neither selection nor hover (the original is edited)
        idle = _rgba(STROKE_COLOR)
        if v.edge_glow:
            idle = self._mix(idle, _rgba(SELECTED_STROKE_COLOR), EDIT_GLOW)
        plain, plain_paint = [], []
        self._owner_lines(o, plain, plain_paint, idle, {}, {}, set(), v.edge_color, v.edge_glow,
                          owners, hidden_ids, v.paper, set())
        out, painted = [], []
        for (key, ops), here in zip(copies[o.id], here_ids):
            # clean image (brief): copies highlighted like the original - the focus including the mirror half
            src, src_paint = ((mine, mine_paint) if generators.is_original(ops) or self._clean_copies()
                              else (plain, plain_paint))
            out += self._instanced_lines(src, key, ops, keysets, here)
            painted += [(e[0], e[1], x) for e in src_paint
                        for x in self._instanced_lines([e[2]], key, ops, keysets, here)]
        return out, painted

    VERIFY_LISTS = False  # tests: check remembered entries of an object against freshly assembled ones

    def _live_draw_list(self):
        """What changes with every mouse movement: strokes currently being created (also in another viewport),
        preview of an extrusion, the connect line. Cheap - rebuilt in every frame."""
        out = []
        copies = keysets = None
        for vp in self.ws.viewports:  # strokes currently being created - also in another viewport
            color = _rgba(STRAIGHT_COLOR if vp._straight else DRAWING_COLOR)
            on = list(vp._drawing_surfaces())  # belong to the drawing surface
            if vp.ws.draw_tool == "brush" and not vp._straight:  # brush: in color and texture already while painting
                current = [(pts, vp._widths_for(pts, pressure=True), (*theme.display_rgb(vp.ws.paint_color), 1.0), 2.0, on)
                           for pts, _ in vp._finished_runs()]
            else:
                current = [(pts, vp._widths_for(pts, pressure=True), color, 1.0, on) for pts, _ in vp._finished_runs()]
            target = vp.scene.active_object  # (id of the line object drawn into, or None)
            # copies only if the target lies under a generator (searching the whole scene cost about 30 ms per frame
            # with large USD hierarchies - with painting, on every mouse movement)
            if current and copies is None and target is not None and \
                    any(read.null_kind(n) != "null" for n in read.ancestors(self.scene.core, target)):
                copies = read.copies(self.scene.core)
                keysets = {oid: {k for k, _ in seqs} for oid, seqs in copies.items()}
            if current and copies is not None and target is not None and target in copies and vp._mode == "draw":
                # draws into an object under a generator: the stroke is mirrored/copied already while drawing
                current = [x for key, ops in copies[target]
                           for x in self._instanced_lines([(np.asarray(e[0], float), *e[1:]) for e in current],
                                                          key, ops, keysets)]
            out += current
        return out

    def _clean_copies(self):
        """Clean image (clean_image): copies under generators show the state of the original."""
        return getattr(self, "_clean_frame", False)

    @staticmethod
    def _instanced_lines(entries, key, ops, keysets, here=None):
        """Stroke entries for a copy (key, ops) of a generator: cut/offset. The original keeps its
        membership; lines of a copy belong to the copy of their surface (same sequence), otherwise to none.
        here: the entries stand relative to their object - the operations in its coordinates (in_object_space);
        the copies then stand relative to it as well and keep its key."""
        res = []
        orig = generators.is_original(ops)
        ops = ops if here is None else here
        okey = generators.ops_key(ops)
        for e in entries:
            paint = len(e) > 5 and e[5] is not None
            src = (e[0], e[1]) + ((e[5],) if paint else ())
            # normals of the painting right here as float32: outside the cache a new array would arise per frame,
            # and the stroke upload (fingerprint by identity) would reprocess all strokes every frame
            pieces = _GEN_CACHE.get(src, okey, lambda e=e, paint=paint: [
                (pts, (ex[0], np.ascontiguousarray(ex[1], dtype="f4")) if paint else ex)
                for pts, ex in generators.apply_polyline(
                    e[0], ops, (np.asarray(e[1], float),) + ((np.asarray(e[5], float),) if paint else ()),
                    normal_slots=(1,) if paint else ())])
            own = list(e[4]) if len(e) > 4 else []
            if not orig:
                own = [generators.vid(o, key) for o in own if key in keysets.get(o, ())]
            for pts, ex in pieces:
                item = (pts, ex[0], e[2], e[3] if len(e) > 3 else 1.0, own)
                if paint:
                    item += (ex[1],)
                elif len(e) > 6:
                    item += (None,)
                res.append(item + tuple(e[6:]))
        return res

    def _owner_lines(self, o, out, painted, base, tint, seg_tint, edge_ids, edge_color, edge_glow, owners,
                     hidden_ids, paper, selected):
        """Append entries of the lines and painting strokes of a line object of the core (color by state) to out or
        painted: points, widths and normals relative to the object, the entry names it (the renderer places it with
        the transform table). What does not depend on the mode or the selection (which lines are shown, their points, the
        painting entries) comes from _object_shape; here only the colors of the lines are decided."""
        location = (None, o.id)  # (rest of an entry: no paint normals, key of the object)
        lines, paint = self._object_shape(o, owners, hidden_ids)
        edge_base = self._mix(base, edge_color, theme.EDGE_LINE_MIX) if edge_ids and o.id not in selected else base
        for ln, pts, own in lines:
            wid, d = ln.width, ln.data
            ref = ("line", o.id, ln.id)
            color = tint.get(ref, base)
            tinted = ref in tint  # explicitly colored (hover, edge selection, clean_image) - beats the brush color
            if ln.id in edge_ids and color == base and o.id not in selected:
                color = edge_base

            if d.get("created"):  # lighter instead of transparent (pencil grain needs opaque strokes)
                color = (*(np.array(color[:3]) * (1 - GENERATED_PAPER_MIX) + paper * GENERATED_PAPER_MIX), color[3])
            parts = seg_tint.get((o.id, ln.id))
            if parts:  # draw the line in pieces: selected/hovered edges colored
                ks = node(ln)
                for a, b in zip(ks[:-1], ks[1:]):
                    out.append((pts[a:b + 1], wid[a:b + 1], parts.get((a, b), color), 1.0, own, *location))
                continue
            brush = read.color(ln) if d.get("style") == "brush" else None
            if brush is not None and ln.id not in edge_ids:
                if tinted:
                    pass
                elif color == base and not edge_glow:
                    color = (*theme.display_rgb(brush), 1.0)
                elif color == base:
                    color = self._mix((*theme.display_rgb(brush), 1.0), _rgba(SELECTED_STROKE_COLOR), EDIT_GLOW)
                out.append((pts, wid, color, 2.0, own, *location))
            else:
                out.append((pts, wid, color, 1.0, own, *location))
        painted += paint

    def _object_shape(self, o, owners, hidden_ids):
        """What the stroke entries of a line object hold besides the colors of its lines: the lines shown with their
        points and surfaces [(line, points, surface ids)], and the painting entries [(order, id, entry)] - they depend
        on the parts of the object, what is hidden, the layers and the theme, NOT on the mode or the selection. A
        change of mode (1/2/3, Tab) recolors the lines and keeps all this (the same arrays and entries)."""
        parts = (o.geo, o.surfaces, o.paint, o.settings)
        key = (hidden_ids, tuple(sorted(self.ws.layers_visible.items())), self.ws.display_res, self.ws.auto_res,
               theme.COLOR_COMPRESS, theme.COLOR_VIEW, theme.dark, tuple(_rgba(STROKE_COLOR)))
        memo = self.__dict__.get("_shape_memo")
        if memo is None or memo[0] is not self.scene.core:
            memo = self._shape_memo = (self.scene.core, {})
        hit = memo[1].get(o.id)
        if hit is not None and hit[0] == key and _same(hit[1], parts):
            if not self.VERIFY_LISTS:
                return hit[2], hit[3]
            memo[1].pop(o.id)  # tests: what is remembered must equal what is assembled now
            fresh = self._object_shape(o, owners, hidden_ids)
            assert _same_entries([[x[1:] for x in hit[2]], hit[3]], [[x[1:] for x in fresh[0]], fresh[1]]) and                 all(a[0] is b[0] for a, b in zip(hit[2], fresh[0])), f"remembered stroke shape of \"{o.name}\" is stale"
            memo[1][o.id] = hit  # (checking changes nothing: the remembered entries stay those in use)
            return hit[2], hit[3]
        # only the painting is another (painting, the eraser): the lines stay, and of the painting strokes those that
        # are the same objects keep their entries - only new strokes (the pieces of a cut one) are assembled
        paint_only = hit is not None and hit[0] == key and hit[1][0] is o.geo and hit[1][1] is o.surfaces             and hit[1][3] is o.settings
        if paint_only:
            lines = hit[2]
        else:
            if callable(owners):  # (the lines' surfaces: read.associated - asked only when the lines are assembled)
                owners = owners()
            lines = []
            for ln in o.geo.lines:
                if not self._curve_shown(o, ln, hidden_ids):
                    continue
                on = read.plane(ln)
                lines.append((ln, read.local(o, ln), ([on] if on is not None else []) + owners.get(ln.id, [])))
        before = hit[4] if paint_only else {}
        per, painted = {}, []
        surface_ids = None
        for s in o.paint:
            got = before.get(id(s))
            if got is None or got[0] is not s:
                got = (s, None)
                # (flipbook drawings: own buffer (_flip_draw_data), frame change loads nothing anew)
                if read.image(s) is None and self._curve_shown(o, s, hidden_ids):
                    brush = read.color(s) if read.style(s) == "brush" else None
                    color = (*theme.display_rgb(brush), 1.0) if brush is not None else _rgba(STROKE_COLOR)
                    on = read.plane(s)
                    if surface_ids is None:
                        surface_ids = model.derived(o, "anzeige.flaechen", (o.surfaces,),
                                                    lambda: frozenset(fl.id for fl in o.surfaces))
                    # (the surfaces it belongs to, as read.associated says it for a painting stroke: the one it is bound to)
                    mine = [s.on_surface[0]] if s.on_surface is not None and s.on_surface[0] in surface_ids else []
                    got = (s, (read.order(s), s.id,
                               (read.local(o, s), s.width, color, 2.0 if read.style(s) == "brush" else 1.0,
                                ([on] if on is not None else []) + mine, self._paint_normals_local(o, s), o.id)))
                    if self.VERIFY_LISTS:
                        assert mine == read.associated(o).get(s.id, []), "surfaces of a painting stroke"
            per[id(s)] = got
            if got[1] is not None:
                painted.append(got[1])
        if len(memo[1]) > 2 * len(self.scene.core.objects) + 16:  # (objects that are gone)
            for oid in [i for i in memo[1] if i not in self.scene.core.objects]:
                del memo[1][oid]
        memo[1][o.id] = (key, parts, lines, painted, per)
        return lines, painted

    def _normal_parts(self, o, s):
        """What the normals of a painting stroke hang on besides its points: on a surface (-> its line object, the
        surface, its display net relative to that object), otherwise (None, None, None)."""
        on = read.plane(s)
        hit = read.find(self.scene.core, on) if on is not None else None
        if hit is None or hit[1] is None or not read.has_shape(*hit):
            return None, None, None
        return hit[0], hit[1], read.net(hit[1], hit[0].geo, self.ws.display_res, self.ws.auto_res)

    def _normal_source(self, o, s, lp, parts):
        """-> (relative to the object?, normals (N, 3)) of a painting stroke, from what it lies on: a surface of its
        own object - the normals of the surface's net, relative to the object (they follow every deformation and need
        no transform); a surface of another object or a plane - their normals in the world; otherwise the normals
        remembered while painting (relative to the object); without those on a mesh the normals of the mesh, if need
        be toward the camera."""
        n = len(lp)
        o2, _fl, net = parts
        if net is not None:
            if o2 is o:
                found = self._surface_normals_at(net, lp, None)
                if found is not None:
                    return True, found
            else:  # (the net in the world: derived at its object - the same array, the same search tree each time)
                world = read.net_world(o2, _fl, self.ws.display_res, self.ws.auto_res)
                found = self._surface_normals_at(world, o.transform.world(lp), None) if world is not None else None
                if found is not None:
                    return False, found
        on = self.scene.core.objects.get(read.plane(s))
        if on is not None and on.kind == "plane":
            return False, np.tile(read.drawing_plane(on).normal, (n, 1))
        stored = s.data.get("normals")
        if stored is not None and len(stored) == n:
            return True, np.asarray(stored, float)
        if on is not None and on.kind == "mesh" and not read.mesh_missing(on) and len(read.mesh_net(on).faces):
            return False, read.mesh_normals(on, o.transform.world(lp))
        return False, np.tile(self.cam.back, (n, 1))

    def _paint_normals_local(self, o, s):
        """Surface normal per point of the painting stroke s of the line object o RELATIVE TO THE OBJECT (float32) -
        derived at the stroke: the same array as long as its points (and the net of its surface) are the same. Normals
        that come from the world (plane, foreign surface, mesh, camera) are taken into the object with its transform of
        that moment - they then hold for every later transform (painting and object move together)."""
        lp = read.local(o, s)
        parts = self._normal_parts(o, s)

        def compute():
            in_object, n = self._normal_source(o, s, lp, parts)
            if in_object:
                return _f4(n)
            world = np.asarray(_f4(n), float)
            n = world @ o.transform.a  # (inverse of the normal matrix: transpose of a)
            n *= np.linalg.norm(world, axis=1, keepdims=True) / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-300)
            return _f4(n)
        return model.derived(s, "anzeige.normalen", (lp, *parts[1:]), compute)

    def _paint_normals(self, o, s):
        """Surface normal per point of the painting stroke s of the line object o in the WORLD (float32; the flipbook
        drawings are shown in world points) - derived at the stroke, the same array as long as its points, the transform of
        its object and the net of its surface are the same."""
        lp = read.local(o, s)
        parts = self._normal_parts(o, s)

        def compute():
            in_object, n = self._normal_source(o, s, lp, parts)
            return _f4(o.transform.direction(n) if in_object else n)
        return model.derived(s, "anzeige.normalen_welt", (lp, o.transform, *parts[1:]), compute)

    def _painting(self):
        """Paint mode is in effect: pen or brush, not in free mode (there real lines always arise)."""
        if self.ws.timing_mode:  # timing: painting only (on flipbook planes)
            return self.ws.draw_tool in ("pen", "brush")
        return self.ws.paint_mode and self.ws.draw_tool in ("pen", "brush") and not self._free_pen() \
            and self._free_plane is None

    def _line_owners(self):
        """Line id -> surfaces the line belongs to (besides the one it was drawn on): attached to them, outline of a
        fill surface, cross-section/side line of a loft, border curve of a curve surface. Read from the core
        (read.associated, derived per object) - for the tools that ask across the scene."""
        return {lid: ids for o in self.scene.core.objects.values() if o.kind == "lines" and o.surfaces
                for lid, ids in read.associated(o).items()}

    @staticmethod
    def _mix(a, b, t):
        return tuple(np.array(a) * (1 - t) + np.array(b) * t)

    def _visible_surfaces(self):
        """Surfaces that are displayed [(line object, surface)]: not hidden (H; themselves, with their object or a
        null above), surface switch at top right on; helper surfaces belong to the drawing aids ("Drawing aids" switch
        like the planes). Only surfaces that have a shape."""
        show = self.ws.layers_visible.get("surfaces", True)
        hidden = self._scene_wide()[0]
        return [(o, fl) for o in self.scene.core.objects.values() if o.kind == "lines" and o.surfaces
                for fl in o.surfaces
                if fl.id not in hidden and (self.planes_visible if model.helper_surface(fl) else show)
                and read.has_shape(o, fl)]

    def _surface_draw_list(self):
        """Surfaces with material: dicts for renderer._upload_surfaces (shape, material, coloring, state, grid) - read
        from the core: net and outline relative to the object (read.net / read.outline, hanging on the
        computed result of the surface), the entry names the object. Per line object the entries of last time apply as
        long as its parts and its view state are the same; within an object every surface whose net and state are the
        same keeps its entry (the same dict) - the renderer uploads only the others."""
        core = self.scene.core
        hidden_ids, copies, _keysets = self._scene_wide()
        selected = frozenset(self.selection) if self.select_mode else frozenset()  # drawing mode: show no selected surfaces
        drawing = frozenset(self._drawing_surfaces())
        glow = self._note_glow()[0]
        faint = frozenset(getattr(self, "_faint", ()))  # clean_image(faint=…)
        shared = (hidden_ids, self.ws.layers_visible.get("surfaces", True), bool(self.planes_visible),
                  bool(self.select_mode), self.ws.component, self.ws.display_res, self.ws.auto_res,
                  theme.COLOR_COMPRESS, theme.COLOR_VIEW, theme.dark, theme.PAPER.rgba(), self._clean_copies())
        memos = self.__dict__.get("_surfaces_memo")
        if memos is None or memos[0] is not core:
            memos = self._surfaces_memo = [core, {}, None, None]
        if memos[2] == shared:
            shared = memos[2]
        memos[2] = shared
        all_items, new = [], False
        for o in core.objects.values():
            if o.kind != "lines" or not o.surfaces:
                continue
            ids = model.derived(o, "fl_ids", (o.surfaces,), lambda: frozenset(fl.id for fl in o.surfaces))
            here_ids, kop = self._copies_in_object(o, copies)
            key = (shared, selected & ids, drawing & ids, faint & ids,
                   tuple(sorted((i, g) for i, g in glow.items() if i in ids)) if glow else (), kop)
            parts = (o.geo, o.surfaces)
            memo = memos[1].get(o.id)
            if memo is None or memo[0] != key or not _same(memo[1], parts):
                memo = memos[1][o.id] = (key, parts, *self._object_surfaces(o, memo, key, selected, drawing, glow, faint,
                                                                            hidden_ids, copies, here_ids))
                new = True
            elif self.VERIFY_LISTS:
                fresh = self._object_surfaces(o, None, key, selected, drawing, glow, faint, hidden_ids, copies, here_ids)[0]
                assert _same_entries(fresh, memo[2]), f"remembered surface entries of \"{o.name}\" are stale"
            all_items.append(memo)
        if len(memos[1]) > len(all_items):
            for oid in [i for i in memos[1] if i not in core.objects or not core.objects[i].surfaces]:
                del memos[1][oid]
        last = memos[3]
        if not new and last is not None and len(last[0]) == len(all_items) and all(a is b for a, b in zip(last[0], all_items)):
            return last[1]
        out = [e for m in all_items for e in m[2]]
        memos[3] = (all_items, out)
        return out

    def _object_surfaces(self, o, prior, key, selected, drawing, glow, faint, hidden_ids, copies, here_ids):
        """(entries, {surface id: (what they were built from, entries, outline)}) of the surfaces of one line object."""
        show = self.ws.layers_visible.get("surfaces", True)
        per_old = prior[3] if prior is not None and prior[0][0] is key[0] else {}
        out, je = [], {}
        res, auto = self.ws.display_res, self.ws.auto_res
        for fl in o.surfaces:  # (hidden ones first: their shape is not computed)
            if fl.id in hidden_ids or not (self.planes_visible if model.helper_surface(fl) else show)                     or not read.has_shape(o, fl):
                continue
            mesh = read.net(fl, o.geo, res, auto)
            if mesh is None:
                continue
            state = (fl.id in drawing, fl.id in selected)
            from_what = (fl, mesh, state, glow.get(fl.id), fl.id in faint, key[-1])
            hit = per_old.get(fl.id)
            if hit is not None and _same(hit[0][:2], from_what[:2]) and hit[0][2:] == from_what[2:] \
                    and (not any(state) or hit[2] is read.outline(fl, o.geo)):
                je[fl.id] = hit
                out += hit[1]
                continue
            outline_now = read.outline(fl, o.geo)
            outline = lambda outline_now=outline_now: outline_now
            seqs = copies.get(fl.id) if here_ids is not None else None
            entries = []
            if seqs is None:
                entry = self._surface_entry(fl, res, mesh[0], mesh[1], state, outline)
                if fl.id in glow:
                    entry = self._glow_surface(entry, glow[fl.id], outline)
                entry["transform"] = o.id
                entries.append(entry)
            else:
                # under a generator: original cut (with its state), copies neutral with own display id
                frame = o.transform.matrix()
                for seq_key, ops in seqs:
                    orig = generators.is_original(ops)
                    ops = generators.in_object_space(ops, frame)
                    # copy = cut original, only mirrored/offset: they share the cut and normals (the
                    # copy computes nothing of its own, only the position of its points)
                    cut = max((i for i, op in enumerate(ops) if op[0] == "clip"), default=-1) + 1
                    head, tail = ops[:cut], ops[cut:]
                    bv, bt = (_GEN_CACHE.get((mesh[0], mesh[1]), generators.ops_key(head),
                                             lambda head=head: generators.apply_mesh(mesh[0], mesh[1], head))
                              if head else (mesh[0], mesh[1]))
                    verts, tris = (_GEN_CACHE.get((bv, bt), generators.ops_key(tail),
                                                  lambda bv=bv, bt=bt, tail=tail: generators.apply_mesh(bv, bt, tail))
                                   if tail else (bv, bt))
                    if not len(tris):
                        continue
                    copy = lambda ops=ops: [p for line in outline() for p, _ in generators.apply_polyline(np.asarray(line, float), ops)]
                    entry = self._surface_entry(fl, res, verts, tris,
                                                state if orig or self._clean_copies() else (False, False), copy)
                    if fl.id in glow:  # copies are included: they light up too
                        self._glow_surface(entry, glow[fl.id], copy)
                    if not orig:
                        entry["id"] = generators.vid(fl.id, seq_key)
                    if tail:  # normals of the (cut) original, rotated along or mirrored
                        entry["basis"] = (bv, bt, generators.matrix_of(tail)[:3, :3], generators.flips(tail))
                    entry["transform"] = o.id
                    entries.append(entry)
            je[fl.id] = (from_what, entries, outline_now)
            out += entries
        return out, je

    def _surface_entry(self, fl, quality, verts, tris, state, outlines):
        """dict of a surface (record of the core) for the renderer: shape, material, coloring by state. quality: the
        viewport quality (factor on the surface's own resolution); outlines: () -> its outline polylines (copies:
        cut/offset)."""
        e = fl.settings
        seed = float(e.get("seed", 0.0))
        faint = not any(state) and fl.id in getattr(self, "_faint", ())  # clean_image(faint=…)
        if faint:
            entry = self._surface_entry(fl, quality, verts, tris, (False, True), lambda: [])
            entry["state"] = (*entry["state"][:3], entry["state"][3] * FAINT_MIX)
            return entry
        if read.grid_surface(fl) and not any(state):  # loft inactive: ocher; active like any drawing surface
            fill, line = theme.LOFT_IDLE_COLORS
        else:
            fill, line = PLANE_COLORS[state] if any(state) else theme.SURFACE_IDLE_COLORS
        emphasis = 2 if state[0] else (1 if state[1] else 3)
        fill, line = _rgba(fill), _rgba(line)
        if self.select_mode and self.ws.component == "face" and not state[1]:  # surface mode: highlight slightly
            sel_fill, sel_line = PLANE_COLORS[(False, True)]
            fill, line = self._mix(fill, _rgba(sel_fill), EDIT_GLOW), self._mix(line, _rgba(sel_line), EDIT_GLOW)
        # state as a subtle tint of the material: selected clearly, active slightly, surface mode hinted
        glaze = theme.SURFACE_STATE_GLAZE[1] if state[1] else theme.SURFACE_STATE_GLAZE[0] if state[0] else (
            EDIT_GLOW * theme.SURFACE_STATE_GLAZE[1] if self.select_mode and self.ws.component == "face" else 0.0)
        if model.helper_surface(fl):  # helper surface: colored like a helper plane (state), hides nothing
            pf, pl = (_rgba(c) for c in PLANE_COLORS[state])
            return dict(verts=verts, tris=tris, id=fl.id, material=0, tint=tuple(pf[:3]),
                        seed=seed, state=(*pl[:3], 0.0),
                        grid_step=_grid_step(verts) if state[0] else 0.0, grid_alpha=theme.SURFACE_GRID_ALPHA[2],
                        grid_color=pl[:3], outlines=outlines(), line=pl, emphasis=emphasis,
                        opacity=float(pf[3]), resolution=1.0, occlude=False)
        return dict(verts=verts, tris=tris, id=fl.id,
                    material=theme.MATERIAL_INDEX.get(e.get("material", "paper"), 0),
                    tint=tuple(e["tint"]) if e.get("tint") is not None else (1.0, 1.0, 1.0), seed=seed,
                    state=(*line[:3], glaze), grid_step=_grid_step(verts) if state[0] else 0.0,
                    grid_alpha=theme.SURFACE_GRID_ALPHA[2], grid_color=line[:3],
                    outlines=outlines() if state[1] or state[0] else [], line=line, emphasis=emphasis,
                    opacity=float(e.get("opacity", 1.0)),
                    resolution=read.resolution(fl) * quality)

    def _infinite_plane(self):
        """Infinite display only for the three base planes: if one of them is the only drawing surface, it continues
        as a subtle neutral grid (tiles in its size) beyond its rectangle. Own helper planes
        are not shown infinite - one drags them to where one needs them."""
        drawing = self._drawing_surfaces()
        plane = read.drawing_plane(self.scene.core.objects.get(drawing[0])) if len(drawing) == 1 else None
        if not self.planes_visible or plane is None or not plane.preset:
            return []
        depth = abs(float((self.cam.eye - plane.origin) @ plane.normal))
        return [dict(origin=plane.origin, u=plane.axis_u, v=plane.axis_v,
                     core=(plane.size_u / 2, plane.size_v / 2), tile=(plane.size_u, plane.size_v),
                     fill=_rgba(theme.GRAPHITE), line=_rgba(theme.GRAPHITE),
                     reach=theme.INFINITE_REACH * max(depth, plane.size_u, plane.size_v, self.cam.dist),
                     strength=1.0, depth=False, id=plane.id)]

    def _plane_draw_list(self):
        """[(plane (read.Plane), fill color, line color, highlight)] - highlight 2: drawing happens here, 1: selected,
        0: otherwise. In edit mode the planes look exactly as in drawing (artist 12.11.: there none counted as drawing
        plane - it vanished over the geometry but kept tinting the strokes behind it); a selected plane carries the
        selection color, even if it is the drawing plane."""
        selected = set(self.selection) if self.select_mode else set()
        drawing = self._drawing_surfaces()
        if self.select_mode and not self._free_pen() and not self.notes_mode:
            drawing = self._multi_surfaces() if self.multi_mode else [self._draw_target()]
        eye, view = self.cam.eye, -self.cam.back
        out = []
        for plane in sorted(self._visible_planes(), key=lambda pl: -((pl.origin - eye) @ view)):  # back to front
            chosen = plane.id in selected
            active = plane.id in drawing and not chosen
            fill, line = PLANE_COLORS[(active, chosen)]
            out.append((plane, _rgba(fill), _rgba(line), 2 if active else int(chosen)))
        return out

    def _mesh_entry(self, o):
        """The display entry of an imported mesh of the core - derived at the object: the same entry as long as its
        triangles and its transform are the same (the renderer recognises by that what sits unchanged in its block)."""
        return model.derived(o, "anzeige.mesh", (o.geo, o.transform),
                                 lambda: _MeshEntry(o.geo.net, read.mesh_matrix(o), o.id, True))

    def _mesh_draw_list(self):
        selected = set(self.selection) if self.select_mode else set()
        drawing = self._drawing_surfaces()
        out = []
        copies = read.copies(self.scene.core)
        faint = getattr(self, "_faint", ())  # clean_image(faint=…): weakly highlighted (note octopus)
        glow = self._note_glow()[0]
        magenta = _rgba(theme.OCTOPUS)
        live_tint = {} if getattr(self, "_clean_frame", False) else self.ws.live_tint
        for o in self._visible_meshes():
            mesh = self._mesh_entry(o)
            state = (o.id in drawing, o.id in selected)
            weak = FAINT_MIX if not any(state) and o.id in faint else 1.0
            if weak < 1.0:
                state = (False, True)
            r, g, b, _ = _rgba(PLANE_COLORS[state][1])
            glowing = o.id in glow and not state[1]  # selected note: connected meshes (including copies) magenta
            if glowing:
                out.append((mesh, (*magenta[:3], NOTE_GLOW[glow[o.id]][2])))
            elif not any(state) and o.id in live_tint:  # live review: the state of the part (selection goes first)
                out.append((mesh, tuple(float(x) for x in live_tint[o.id])))
            else:
                out.append((mesh, (r, g, b, MESH_TINT_ALPHA[state] * weak)))
            for key, ops in copies.get(o.id, ()):  # copies under generators (meshes are not cut)
                if generators.is_original(ops):
                    continue
                cstate = state if self._clean_copies() else (False, False)
                r, g, b, _ = _rgba(PLANE_COLORS[cstate][1])
                inst = _GEN_CACHE.get((mesh.geo,), (generators.ops_key(ops), mesh.xform.tobytes(), key),
                                      lambda ops=ops, key=key: _MeshEntry(mesh.geo, generators.matrix_of(ops) @ mesh.xform,
                                                                            generators.vid(o.id, key), False))
                out.append((inst, (*magenta[:3], NOTE_GLOW[glow[o.id]][2]) if glowing else
                            (r, g, b, MESH_TINT_ALPHA[cstate] * (weak if self._clean_copies() else 1.0))))
        return out

    # --- Pick items: meshes and surfaces for the pick buffer of the graphics card (renderer.update_pick) ---
    def _pick_items(self, ids):
        """ids of meshes and surfaces -> their pick items (the same item for the same id, as long as it is
        the same shape at the same place). A mesh: its display entry; a surface: its display net relative to its
        object as geometry, with the transform of the object as matrix. What has no shape is left out."""
        core, ws = self.scene.core, self.ws
        held = self.__dict__.setdefault("_pick_netze", {})  # surface id -> (display net, item)
        out = []
        for k in ids:
            hit = read.find(core, k) if k is not None else None
            if hit is None:
                continue
            o, fl = hit
            if fl is None:
                if o.kind == "mesh" and not read.mesh_missing(o):
                    out.append(self._mesh_entry(o))
                continue
            net = read.net(fl, o.geo, ws.display_res, ws.auto_res) if read.has_shape(o, fl) else None
            if net is None:
                continue
            xform = read.mesh_matrix(o)
            what = held.get(fl.id)
            if what is None or what[0] is not net:
                what = held[fl.id] = (net, _MeshEntry(Geometry(net[0], net[1]), xform, fl.id, False))
            elif what[1].xform is not xform:
                what = held[fl.id] = (net, _MeshEntry(what[1].geo, xform, fl.id, False))
            out.append(what[1])
        return out

    def _mesh_geometries(self):
        """The triangle blocks the renderer may hold buffers for: those of the imported meshes and of the pick items
        of surfaces that are still current (it frees all others)."""
        core, ws = self.scene.core, self.ws
        out = [o.geo.net for o in core.objects.values() if o.kind == "mesh" and o.geo.net is not None]
        held = self.__dict__.get("_pick_netze")
        for fid, (net, item) in list(held.items()) if held else ():
            hit = read.find(core, fid)
            if hit is None or hit[1] is None or not read.shown(core, fid) or not read.has_shape(*hit) \
                    or read.net(hit[1], hit[0].geo, ws.display_res, ws.auto_res) is not net:
                del held[fid]
            else:
                out.append(item.geo)
        return out
