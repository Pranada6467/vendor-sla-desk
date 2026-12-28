import os
import sys


def run():
    sys.path.insert(0, os.path.dirname(__file__))
    from setup import main
    return main() or 0


if __name__ == "__main__":
    sys.exit(run())
