# Lessons: subdivision surfaces and hard-surface cages (experience, not rules)

Read this only when your build uses subdivision surfaces or coded cages.

| What went wrong | What helped |
|---|---|
| "Clean subdivision topology" was quietly swapped for bevel-and-hope. | A method the artist names is used and proven its own way: for topology, the kit's `TOPO PASS` plus zebra renders. |
| Faults hid in dark materials and smooth shading: wavy cut edges, pinched loops, intersections. | Check with the raw control cage as wireframe next to the subdivided surface, plus zebra, in close-ups of every joint between parts. |
| Attached parts, seams and flanges were matched to the neighbour's raw control cage; after subdivision they sank in or stood off. | Match and project against the neighbour's evaluated subdivided surface, and measure the remaining error. |
| Flat or constant-height parts set onto a doubly curved surface sank in at the middle or left a gap. | Project them onto the surface, or give them a skirt that reaches into it. |
| Degenerate geometry (zero-area faces, near-zero edges, flipped or empty UVs) showed up much later as shading faults. | A cheap automatic count at every export that fails loudly caught it early. |
| One large closed body with many attachments lost its form in the topology kit. | The kit (`tools/subd_topology`) is good for lofted (u,v) surfaces with openings and partly for free box forms; build large bodies in sections. |
