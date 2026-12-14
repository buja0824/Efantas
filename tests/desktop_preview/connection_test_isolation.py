"""Keep connection fixtures away from the user's SSH and installation hints."""
from types import SimpleNamespace
from unittest.mock import patch


def connection_discovery_patch(connection_module):
    """Replace only discovery producers, retaining real profile/consent behavior."""
    original = connection_module.local_module

    def isolated(name):
        value = original(name)
        if name == 'connection_guide':
            original_lookup = value.module

            def lookup(module_name):
                if module_name == 'connection_discovery':
                    return SimpleNamespace(ssh_profiles=lambda: [])
                if module_name == 'installation':
                    return SimpleNamespace(local_candidates=lambda: [])
                return original_lookup(module_name)

            value.module = lookup
        return value

    return patch.object(connection_module, 'local_module', side_effect=isolated)


def isolate_connection_discovery(test, connection_module):
    helper = connection_discovery_patch(connection_module)
    helper.start()
    test.addCleanup(helper.stop)
