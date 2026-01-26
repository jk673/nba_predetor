"""
Test configuration.
"""

import sys
from pathlib import Path

# Add src to Python path
src_path = Path(__file__).parent.parent
sys.path.insert(0, str(src_path))

# Skip test_migrations.py if alembic package is not properly installed
# (local alembic directory conflicts with the package import)
try:
    from alembic import command  # noqa: F401
except ImportError:
    collect_ignore = ["test_migrations.py"]
