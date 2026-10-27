"""Beijing University of Technology gateway integration."""

from .base import SchoolAdapter
from bjutNet.bjutNet import bjutNet


class Adapter(SchoolAdapter):
    """Use the existing BJUT dorm/workstation login flow."""

    def authenticate(self, account, password):
        network = bjutNet(account, password, debug=False)
        return bool(network.login_ipv4())
