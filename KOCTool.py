#!/usr/bin/env python3
"""Launch KOC Tool. Resources are resolved relative to this copy.

    python KOCTool.py [project.kocproj]
"""
import sys

if __name__ == '__main__':
    from koctool.qt.app import main
    sys.exit(main())
