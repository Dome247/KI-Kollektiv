"""Kein Test darf das echte Profil anfassen."""
import os
import tempfile

os.environ["KI_KOLLEKTIV_ORDNER"] = os.path.join(tempfile.mkdtemp(prefix="ki-kollektiv-test-"), "profil")
