import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
# Isole les tests du vrai historique et du vrai dossier Téléchargements.
_root = tempfile.mkdtemp(prefix="flightcase-tests-")
os.environ["FLIGHTCASE_HOME"] = f"{_root}/home"
os.environ["FLIGHTCASE_DIR"] = f"{_root}/downloads"
