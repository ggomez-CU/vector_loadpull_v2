"""
Driver registry.

Maps string driver names (as used in bench YAML) to concrete driver classes.
Built-in drivers self-register by calling registry.register() at module level.

Usage:
    from loadpull.core.registry import registry

    # resolve a driver class by name
    cls = registry.resolve("ZVA")

    # validate it implements the expected interface
    registry.validate("ZVA", VNA)
"""

from loadpull.core.exceptions import DriverNotFoundError, DriverInterfaceMismatchError


class DriverRegistry:

    def __init__(self):
        self._drivers: dict[str, type] = {}

    def register(self, name: str, cls: type) -> None:
        """Register a driver class under the given name.

        Called at module level in each driver file:
            registry.register("ZVA", ZVA)
        """
        self._drivers[name] = cls

    def resolve(self, name: str) -> type:
        """Return the driver class registered under name.

        Raises DriverNotFoundError if name is not registered.
        """
        if name not in self._drivers:
            available = sorted(self._drivers)
            raise DriverNotFoundError(
                f"Unknown driver '{name}'. "
                f"Available drivers: {available}"
            )
        return self._drivers[name]

    def validate(self, name: str, expected_interface: type) -> None:
        """Confirm the named driver implements expected_interface.

        Raises DriverInterfaceMismatchError if it does not.
        """
        cls = self.resolve(name)
        if not issubclass(cls, expected_interface):
            raise DriverInterfaceMismatchError(
                f"Driver '{name}' ({cls.__name__}) does not implement "
                f"{expected_interface.__name__}. "
                f"Check the bench YAML — the instrument type may be wrong."
            )

    @property
    def available(self) -> list[str]:
        """Sorted list of all registered driver names."""
        return sorted(self._drivers)


# Singleton registry — import this everywhere
registry = DriverRegistry()
