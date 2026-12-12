"""A Mule project: one folder per thing being made, with a fixed layout (taken from the harbour, monowheel, chair man and
kitchen projects of 2026-11/12). Mule finds the project of a scene by the file mule_project.json in one of the folders
above it; then the Sketch Brief goes to 05_built/<project>_brief and the Live Review to 05_built/work_<project>/live
without asking - ONE brief and work folder per project, whatever the scenes in 04_mule are called (Felix 07.12.: the
review scenes REVIEW_001, _002 ... of one harbour are one job). A second brief is the artist's choice: he picks another
folder at the export.

    <Project>/
      mule_project.json
      README.md
      01_references/   pictures, research, moodboards
      02_recordings/   screen and voice recordings (OBS), videos of the process
      03_assets/       models, kits, textures, HDRIs from outside
      04_mule/         the scenes (.mule) – Mule keeps backups/ and resources/ beside them
      05_built/        <project>_brief/ and work_<project>/ (with live/)
      06_output/       renders, videos, exports to show
"""
import json
import os

MARKER = "mule_project.json"
MULE, BUILT, ASSETS = "04_mule", "05_built", "03_assets"
FOLDERS = [
    ("01_references", "Pictures, research, moodboards – what the design starts from."),
    ("02_recordings", "Screen and voice recordings (OBS), videos of the process."),
    ("03_assets", "Models, kits, textures and HDRIs from outside that the build may use."),
    (MULE, "The Mule scenes (.mule). Mule keeps backups/ and resources/ beside them."),
    (BUILT, "<project>_brief/ – the Sketch Brief – and work_<project>/ – what the agents build, with live/ for the "
            "Live Review. One for all scenes of the project; a second brief only if you choose another folder."),
    ("06_output", "Renders, videos and exports to show."),
]
DEPTH = 4  # how many folders above a scene Mule looks for the project


def create(root):
    """Lay out a project in root (made if missing). What is there already stays untouched: only missing folders and
    files are added. -> root"""
    root = os.path.abspath(root)
    for name, _ in FOLDERS:
        os.makedirs(os.path.join(root, name), exist_ok=True)
    marker = os.path.join(root, MARKER)
    if not os.path.isfile(marker):
        with open(marker, "w", encoding="utf-8") as f:
            json.dump({"format": "mule-project", "version": 1, "name": os.path.basename(root)}, f, indent=2)
    readme = os.path.join(root, "README.md")
    if not os.path.isfile(readme):
        with open(readme, "w", encoding="utf-8") as f:
            f.write(f"# {os.path.basename(root)}\n\nA Mule project. Scenes are saved in `{MULE}/`; Mule puts the "
                    f"Sketch Brief and the work folder into `{BUILT}/` by itself.\n\n")
            f.writelines(f"- `{name}/` – {text}\n" for name, text in FOLDERS)
    return root


def find(path):
    """The project a file or folder belongs to (the folder with mule_project.json above it), None if none."""
    if not path:
        return None
    here = os.path.abspath(path)
    if not os.path.isdir(here):
        here = os.path.dirname(here)
    for _ in range(DEPTH + 1):
        if os.path.isfile(os.path.join(here, MARKER)):
            return here
        up = os.path.dirname(here)
        if up == here:
            break
        here = up
    return None


def mule_folder(root):
    return os.path.join(root, MULE)


def brief_home(location):
    """Where the brief of a saved scene goes in its project: 05_built/<project>_brief (the same for every scene of the
    project); None outside a project."""
    root = find(location)
    return None if root is None else os.path.join(root, BUILT, f"{os.path.basename(root)}_brief")


def export_target(location, picked, name):
    """Where a brief export goes when the artist picked `picked` for a scene in a project: the project's brief folder
    or 05_built itself -> the project's brief; anything else as everywhere (review_round.export_target)."""
    from . import review_round
    home = brief_home(location)
    if home and os.path.normcase(os.path.abspath(picked)) in (os.path.normcase(home),
                                                               os.path.normcase(os.path.dirname(home))):
        return home
    return review_round.export_target(picked, name)


def prepare_scene(location):
    """A scene saved in a project: its brief folder and its work folder with live/ are there from the start (the brief
    export and the Live Review find them without asking). -> the live folder, None outside a project."""
    home = brief_home(location)
    if home is None:
        return None
    from . import brief_v4
    os.makedirs(home, exist_ok=True)
    work = brief_v4.work_dir(home)
    live = os.path.join(work, brief_v4.LIVE_DIR)
    if not os.path.isdir(os.path.join(live, "parts")):
        return brief_v4.make_live_folder(work)
    return live
