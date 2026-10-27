"""Contract implemented by each school's login adapter."""

from abc import ABC, abstractmethod


class SchoolAdapter(ABC):
    requires_authentication_verification = False

    def __init__(self, settings=None):
        self.settings = settings or {}

    def connect_access_network(self):
        """Prepare the school's local access network when needed."""
        return True

    def authentication_status(self):
        """Return True/False for gateway login, or None if unconfirmed."""
        return None

    @abstractmethod
    def authenticate(self, account, password):
        """Authenticate with the school's gateway and return whether it worked."""
        raise NotImplementedError
