"""School-specific authentication adapters."""

import importlib
import re

from .base import SchoolAdapter


def load_adapter(school, settings=None):
    """Load reconnect.adapters.<school>.Adapter.

    Adding a school only requires adding a module in this package that defines
    an Adapter subclass. The module name is selected by the config's `school`.
    """
    if not re.fullmatch(r"[a-z][a-z0-9_]*", school or ""):
        raise ValueError("School name must be a lowercase module name, e.g. 'bjut'")

    module = importlib.import_module("{}.{}".format(__name__, school))
    adapter_class = getattr(module, "Adapter", None)
    if adapter_class is None or not issubclass(adapter_class, SchoolAdapter):
        raise TypeError(
            "reconnect.adapters.{} must define Adapter(SchoolAdapter)".format(school)
        )
    return adapter_class(settings or {})
