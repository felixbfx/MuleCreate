"""Entry point of the packaged program (PyInstaller)."""
import sys

if len(sys.argv) > 1 and sys.argv[1] == "--precompute":  # a computing worker while opening (core/precompute.py, ARGUMENT)
    from sketch_machine.core import precompute
    precompute.serve()
    sys.exit(0)

if len(sys.argv) > 1 and sys.argv[1] == "--live-loader":  # reads delivered USD files (live_loader.py, ARGUMENT)
    from sketch_machine import live_loader
    live_loader.serve()
    sys.exit(0)

from sketch_machine.launch import main

main()
