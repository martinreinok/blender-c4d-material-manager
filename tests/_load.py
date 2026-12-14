"""Import add-ons from source folders as packages (without installing them)."""
import importlib.util
import os
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_package(name, root):
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(
        name, os.path.join(root, "__init__.py"), submodule_search_locations=[root])
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def load_addon():
    return load_package("c4d_material_manager", REPO_ROOT)


def load_object_manager():
    """The C4D Object Manager from a sibling checkout (or C4DOM_PATH), for the integration tests."""
    root = os.environ.get("C4DOM_PATH") or os.path.join(os.path.dirname(REPO_ROOT), "c4d_object_manager")
    if not os.path.exists(os.path.join(root, "__init__.py")):
        return None
    return load_package("c4d_object_manager", root)
