"""
Auto-runs on Pico boot. Imports canary and starts the main loop.
To bypass (e.g. for development), interrupt over USB:
    mpremote connect /dev/ttyACM0 exec "import sys; sys.exit()"
or hit Ctrl-C in an mpremote REPL.
"""
import canary
canary.run()
