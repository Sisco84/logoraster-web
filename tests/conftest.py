import os
import sys
import tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "engine"
if str(ENGINE) not in sys.path:
    sys.path.insert(0, str(ENGINE))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Isolated test database and a predictable bootstrap professor. These values
# are confined to pytest and are never included in deployment files.
_TEST_DATA = Path(tempfile.mkdtemp(prefix="logoraster-web-tests-"))
os.environ["LOGORASTER_DATA_DIR"] = str(_TEST_DATA)
os.environ["DATABASE_URL"] = f"sqlite:///{(_TEST_DATA / 'test.db').as_posix()}"
os.environ["APP_ENV"] = "test"
os.environ["BOOTSTRAP_TEACHER_EMAIL"] = "admin-test@logoraster.invalid"
os.environ["BOOTSTRAP_TEACHER_PASSWORD"] = "TestOnly-Admin-Password-932!"
os.environ["BOOTSTRAP_TEACHER_NAME"] = "Profesor de pruebas"
os.environ["ALLOW_OPEN_STUDENT_REGISTRATION"] = "0"
