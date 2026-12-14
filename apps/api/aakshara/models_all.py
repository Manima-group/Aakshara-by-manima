"""Import every model module so metadata is complete (Alembic, tests)."""
from .core import models as _core  # noqa: F401
from .db import Base  # noqa: F401
from .modules.billing import models as _billing  # noqa: F401
from .modules.entitlements import models as _ent  # noqa: F401
from .modules.identity import models as _identity  # noqa: F401
from .modules.tenancy import models as _tenancy  # noqa: F401

MODEL_MODULES = [
    "aakshara.modules.admissions.models",
    "aakshara.modules.students.models",
    "aakshara.modules.academics.models",
    "aakshara.modules.exams.models",
    "aakshara.modules.lms.models",
    "aakshara.modules.finance.models",
    "aakshara.modules.documents.models",
    "aakshara.modules.people.models",
    "aakshara.modules.campus.models",
    "aakshara.modules.career.models",
    "aakshara.modules.studios.models",
    "aakshara.modules.migration.models",
    "aakshara.modules.communications.models",
    "aakshara.modules.ai.models",
    "aakshara.modules.academics.ops_models",
    "aakshara.modules.inbox.models",
]
import importlib  # noqa: E402

for _m in MODEL_MODULES:
    try:
        importlib.import_module(_m)
    except ModuleNotFoundError as exc:  # module not yet implemented in this checkpoint
        if not _m.startswith(exc.name or "~"):
            raise
