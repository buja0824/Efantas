"""Every request the app sends to its own server tells it the app language (Accept-Language).

The first run follows the system language while the server keeps its own language, so the
app language reaches the server only through this header. Requests without it got Qt's OS-locale header instead, which
is wrong whenever the app and the system languages differ. A request must be built as `name = QNetworkRequest(...)` inside
a function, so this check can follow it; other shapes of a QNetworkRequest call fail (a class imported under another
name is not seen). Functions that only reach other services are listed in
EXTERNAL (model catalogs and LLM providers in model_discovery._fetch). The assistant builds its provider request in the
same function as its local-server request, which sets the header, so it passes here; provider requests do not need it.
The server-tool tabs (QtWebEngine pages of the older server screens) are not QNetworkRequests: their profile sends the
app language (server_tools_language_test).
"""
import ast
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2] / 'deploy/desktop_preview'
# (file, function): requests that go to other services, not to the Efantas server.
EXTERNAL = {('model_discovery.py', '_fetch')}


def _sets_language(function, name):
    for node in ast.walk(function):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'setRawHeader'
                and isinstance(node.func.value, ast.Name) and node.func.value.id == name and node.args
                and isinstance(node.args[0], ast.Constant) and node.args[0].value == b'Accept-Language'):
            return True
    return False


def _builds_request(node):
    if not isinstance(node, ast.Call):
        return False
    return (isinstance(node.func, ast.Name) and node.func.id == 'QNetworkRequest') or \
        (isinstance(node.func, ast.Attribute) and node.func.attr == 'QNetworkRequest')


class RequestLanguageTest(unittest.TestCase):
    def test_every_request_to_the_server_sends_the_app_language(self):
        missing, seen = [], 0
        for path in sorted(ROOT.rglob('*.py')):
            tree = ast.parse(path.read_text(encoding='utf-8'))
            functions = [node for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))]
            inside = {id(call): function for function in functions for call in ast.walk(function) if _builds_request(call)}
            for call in (node for node in ast.walk(tree) if _builds_request(node)):
                seen += 1
                function = inside.get(id(call))
                where = f'{path.relative_to(ROOT)}:{call.lineno}'
                if function is None:
                    missing.append(where + ' outside a function')
                    continue
                if (path.name, function.name) in EXTERNAL:
                    continue
                assigned = next((node for node in ast.walk(function) if isinstance(node, ast.Assign) and node.value is call), None)
                names = [target.id for target in (assigned.targets if assigned else []) if isinstance(target, ast.Name)]
                if len(names) != 1:
                    missing.append(where + ' ' + function.name + ': build it as `name = QNetworkRequest(...)`')
                elif not _sets_language(function, names[0]):
                    missing.append(where + ' ' + function.name)
        self.assertGreater(seen, 20)
        self.assertEqual(missing, [])

    def test_the_check_sees_other_shapes(self):
        tree = ast.parse("def send(network, url):\n    network.get(QtNetwork.QNetworkRequest(url))\n")
        calls = [node for node in ast.walk(tree) if _builds_request(node)]
        self.assertEqual(len(calls), 1)

    def test_the_external_list_names_real_functions(self):
        for name, function in EXTERNAL:
            tree = ast.parse((ROOT / name).read_text(encoding='utf-8'))
            self.assertIn(function, {node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)}, name)


if __name__ == '__main__':
    unittest.main()
