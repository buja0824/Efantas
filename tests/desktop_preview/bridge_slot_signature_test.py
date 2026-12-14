"""Objects published on the web channel keep the meta-object the page subscribed to, and offer the page only page calls.

PySide gives a QObject a new meta-object method when a Qt signal is wired straight to one of its bound methods that is
not a Slot() fitting that signal: an undecorated method, a Slot whose types do not fit the signal's (one that wants more
arguments than the signal gives included), a Slot whose Python function takes a positional parameter its Slot() does
not declare, a Slot with *args on a signal with arguments, or a Slot with a default on a signal with fewer arguments.
QTimer.singleShot with a delay above 0 to a bound method and a connection to getattr(self, name) do the same. Done after
the page has set up the web channel, that stops the object's signals from reaching the page. The assistant panel froze
this way after the LLM connection form had opened once (AssistantClient.refreshServer); so did the connections page after
a failed "Prepare this PC" (SetupFlow.prepare), the status bar after "Go back" in an exit dialog (LifecycleClient), and
the screen capture and server tool states.

Done while the window is built, before the page loads, the new method does not stop delivery, but the page can call it
like a Slot: a native event handler the page can call can be forged (the LAN SSH check), and a method taking a dict, an
object or a QVideoFrame crashes the app when the page passes another type. Lambdas add nothing.

Rules:
1. a Slot's function takes exactly the positional parameters its Slot() declares, and no *args (keyword-only parameters
   and **kwargs add nothing; options only Python callers pass are keyword-only);
2. in a class published on the channel (launch.py registerObject, the objects those build and their bases), a signal is
   wired to a lambda or to a Slot() that fits it, never to an undecorated method, in __init__ too; a wired Slot has no
   defaults; singleShot above 0 ms and getattr(self, ...) count as wirings;
3. code anywhere that wires a signal to another object's method follows rule 2 when that object is published (its class
   is taken from the code where it is built, and an object of a class that file imports from Qt or the standard library
   is not published; when the code does not say, every published class with that method counts);
4. a published object's Slots take only str, int, bool and float: the page passes JSON values.
The plain methods still wired in __init__ are listed in KNOWN_WIRING; the list only shrinks.
The runtime side (the meta-object is the same after the real flow) is in setup_flow_test, lifecycle_test,
screen_capture_test, server_tools_test, app_capture_ui_smoke and the bundle self-check (launch.py check_bundle).
"""
import ast
import functools
import importlib
import inspect
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / 'deploy/desktop_preview'
# Wired only through a lambda or called by the page, never connected straight to a Qt signal. A direct connection would
# need the split AssistantClient.refreshServer has (a slot without parameters and a helper with options).
KNOWN = {('lifecycle.py', 'cancelPreparation')}
_INIT = 'wired while the window is built: no delivery loss, but the page can call it; move it to a lambda or a Slot'
# Plain methods wired on purpose or not yet moved: (file, class, method, target) -> why. Entries only go away.
KNOWN_WIRING = {
    ('window_chrome.py', 'WindowChrome', 'wrap', 'setTitle'):
        'wrap() runs once in the window constructor (launch.py setCentralWidget), before the page loads',
    ('assistant_api.py', 'AssistantClient', '__init__', '_mcp_changed'): _INIT,
    ('assistant_api.py', 'AssistantClient', '__init__', '_server_connection'): _INIT,
    ('compatibility.py', 'CompatibilityClient', '__init__', '_gpu_done'): _INIT,
    ('compatibility.py', 'CompatibilityClient', '__init__', '_gpu_error'): _INIT,
    ('first_setup.py', 'FirstSetup', '__init__', '_connection'): _INIT,
    ('monitor_api.py', 'MonitorClient', '__init__', '_snapshot'): _INIT,
    ('monitor_api.py', 'MonitorClient', '__init__', '_frame'): _INIT,
    ('prompt_flow.py', 'PromptFlow', '__init__', '_changed'): _INIT,
    ('read_api.py', 'ReadApiClient', '__init__', '_connect_stream'): _INIT,
    ('server_tools.py', 'ServerTools', '__init__', '_active'): _INIT,
    ('sllm_client.py', 'SllmClient', '__init__', '_connection'): _INIT,
    ('task_extensions.py', 'TaskExtensions', '__init__', '_photo_changed'): _INIT,
}
# Qt signals the app wires to Slots, by sender class: the arguments each is emitted with. The app's own signals are read
# from their Signal(...) declarations. A typed Slot fits when its types are a prefix of the signal's (Qt passes a slot
# fewer arguments, never other types); when the sender's class is unknown, it must fit every signal of that name.
QT_SIGNALS = {
    'finished': {'QDialog': ('int',), 'QMessageBox': ('int',), 'QProcess': ('int', 'QProcess.ExitStatus'),
                 'QTimeLine': (), 'QNetworkReply': (), 'QThread': ()},
    'clicked': {'QAbstractButton': ('bool',), 'QPushButton': ('bool',), 'QToolButton': ('bool',)},
    'toggled': {'QAbstractButton': ('bool',), 'QCheckBox': ('bool',), 'QAction': ('bool',)},
    'triggered': {'QAction': ('bool',)},
    'timeout': {'QTimer': ()},
    'tabCloseRequested': {'QTabWidget': ('int',)},
    'currentChanged': {'QTabWidget': ('int',), 'QStackedWidget': ('int',)},
    'videoFrameChanged': {'QVideoSink': ('QVideoFrame',)},
}
PAGE_TYPES = {'str', 'int', 'bool', 'float'}
# For the scan's own test: where an owner comes from is read from the file that builds it.
PROVENANCE = {
    'qt_user.py': '''
import threading
import weakref
from re import search
from PySide6 import QtWidgets
from PySide6.QtCore import QTimer
import xml.etree.ElementTree as ET
class A:
    def f(self):
        timer = QTimer(self)
        dialog = QtWidgets.QDialog(self)
        thread = threading.Thread()
        proxy = weakref.proxy(self)
        found = search('x', 'y')
        element = ET.Element('x')
''',
    'no_imports.py': '''
class B:
    def f(self):
        timer = QTimer(self)
        thread = Thread()
''',
    'shadow.py': '''
from PySide6.QtCore import QTimer
def QTimer(parent):
    return parent
class C:
    def f(self):
        timer = QTimer(self)
''',
    'parameter.py': '''
from PySide6.QtCore import QTimer
class D:
    def f(self, QTimer=None):
        timer = QTimer(self)
''',
}
# Rule 3 on owners built in more than one place.
OWNERS = {
    'owner.py': '''
import weakref
from PySide6.QtCore import QTimer
class Tools:
    def refresh(self):
        pass
class Other:
    def refresh(self):
        pass
class Owner:
    def __init__(self):
        self.timer = QTimer(self)
class User:
    def mixed(self, published, flag):
        owner = QTimer(self)
        if flag:
            owner = weakref.proxy(published)
        owner.refresh
    def qt_only(self):
        owner = QTimer(self)
        owner.refresh
    def app_only(self):
        owner = Tools()
        owner.refresh
    def app_or_unknown(self, published, flag):
        owner = Tools()
        if flag:
            owner = weakref.proxy(published)
        owner.refresh
    def given(self, owner):
        owner.refresh
    def outside(self):
        owner.refresh
    def given_or_qt(self, owner=None):
        if owner is None:
            owner = QTimer(self)
        owner.refresh
    def app_or_alias(self, published, flag):
        owner = Tools()
        if flag:
            owner = published
        owner.refresh
    def qt_or_loop(self, items):
        owner = QTimer(self)
        for owner in items:
            pass
        owner.refresh
    def qt_or_none(self, flag):
        owner = None
        if flag:
            owner = QTimer(self)
        owner.refresh
class Swapped:
    def __init__(self):
        self.timer = QTimer(self)
    def swap(self, published):
        self.timer = published
class Cleared:
    def __init__(self):
        self.timer = QTimer(self)
    def clear(self):
        self.timer = None
''',
    'reader.py': '''
class Reader:
    def held(self):
        owner = Owner()
        owner.timer
    def swapped(self):
        holder = Swapped()
        holder.timer.refresh
    def cleared(self):
        holder = Cleared()
        holder.timer.refresh
''',
}


def _modules():
    return {path.name: ast.parse(path.read_text(encoding='utf-8')) for path in sorted(APP.glob('*.py'))}


def _slot(node):
    for decorator in node.decorator_list:
        func = decorator.func if isinstance(decorator, ast.Call) else decorator
        if getattr(func, 'id', getattr(func, 'attr', None)) == 'Slot':
            return decorator
    return None


def _types(decorator):
    return tuple(ast.unparse(a) for a in decorator.args) if isinstance(decorator, ast.Call) else ()


def slots():
    for name, tree in _modules().items():
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                decorator = _slot(node)
                if decorator is not None:
                    yield name, node, len(_types(decorator))


def _called_class(value):
    """The class name a constructor call builds: X(...), module.X(...), local_module('m').X(...)."""
    if isinstance(value, ast.Call):
        func = value.func
        return func.attr if isinstance(func, ast.Attribute) else getattr(func, 'id', None)
    return None


def _assigned(tree_or_class, attr, built=_called_class, unknown=False):
    """Class names assigned to self.<attr> anywhere in a module or a class body (`built` names the class of a value).
    With unknown, '?' too when a value assigned there is not a call it can name (None aside): it could be any object."""
    names = set()
    for node in ast.walk(tree_or_class):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Attribute) and target.attr == attr and getattr(target.value, 'id', None) == 'self':
                    name = built(node.value)
                    if name:
                        names.add(name)
                    elif unknown and not (isinstance(node.value, ast.Constant) and node.value.value is None):
                        names.add('?')
    return names


def _bound_otherwise(method, name):
    """Whether method binds name other than by `name = <value>`: a parameter, unpacking, a for, with, except or match
    target, a walrus, an augmented or annotated assignment, an import, a nested def or class, a global or nonlocal."""
    simple = {id(target) for node in ast.walk(method) if isinstance(node, ast.Assign) for target in node.targets
              if isinstance(target, ast.Name) and target.id == name}
    for node in ast.walk(method):
        if isinstance(node, ast.arg) and node.arg == name or \
                isinstance(node, ast.Name) and node.id == name and isinstance(node.ctx, ast.Store) and id(node) not in simple or \
                isinstance(node, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar)) and node.name == name or \
                isinstance(node, ast.MatchMapping) and node.rest == name or \
                isinstance(node, (ast.Global, ast.Nonlocal)) and name in node.names or \
                isinstance(node, (ast.Import, ast.ImportFrom)) and any((a.asname or a.name.split('.')[0]) == name for a in node.names) or \
                isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node is not method and node.name == name:
            return True
    return False


def _classes(modules):
    classes = {}
    for name, tree in modules.items():
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                classes.setdefault(node.name, (name, node))
    return classes


def _bases(node):
    return [base.attr if isinstance(base, ast.Attribute) else getattr(base, 'id', '') for base in node.bases]


def published_classes(modules, unresolved=None):
    """(file, ClassDef) of every class whose objects launch.py registers on the channel, with the bases defined in the app.
    Registrations the scan cannot follow to a class go to `unresolved`."""
    classes = _classes(modules)
    found = set()
    for call in ast.walk(modules['launch.py']):
        if isinstance(call, ast.Call) and getattr(call.func, 'attr', None) == 'registerObject' and len(call.args) == 2:
            chain, expr = [], call.args[1]
            while isinstance(expr, ast.Attribute):
                chain.insert(0, expr.attr)
                expr = expr.value
            current = _assigned(modules['launch.py'], chain[0]) if chain else set()
            for attr in chain[1:]:
                current = {sub for c in current if c in classes for sub in _assigned(classes[c][1], attr)}
            if not current & set(classes) and unresolved is not None:
                unresolved.append(ast.unparse(call))
            found |= current
    todo, seen = sorted(found), set()
    while todo:
        name = todo.pop()
        if name in seen or name not in classes:
            continue
        seen.add(name)
        todo.extend(_bases(classes[name][1]))
    return {name: classes[name] for name in seen}


def _app_signals(modules):
    """(class, signal) -> argument types, from the app's Signal(...) declarations."""
    signals = {}
    for tree in modules.values():
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                for statement in node.body:
                    if (isinstance(statement, ast.Assign) and isinstance(statement.value, ast.Call)
                            and getattr(statement.value.func, 'id', getattr(statement.value.func, 'attr', None)) == 'Signal'):
                        for target in statement.targets:
                            if isinstance(target, ast.Name):
                                signals[(node.name, target.id)] = tuple(ast.unparse(a) for a in statement.value.args)
    return signals


def _wirings(modules):
    """Every connect and singleShot call: (file, class node, outer method node, call)."""
    found = []

    def visit(node, file, cls, method):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                visit(child, file, child, None)
            elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                visit(child, file, cls, method or child)
            else:
                if (isinstance(child, ast.Call) and getattr(child.func, 'attr', None) in ('connect', 'singleShot')
                        and (child.args or any(k.arg == 'slot' for k in child.keywords))):
                    found.append((file, cls, method, child))
                visit(child, file, cls, method)
    for file, tree in modules.items():
        visit(tree, file, None, None)
    return found


def _bound(target, value, name):
    """The values an assignment target gives `name`: x = v, and x, y = v, w by position."""
    if isinstance(target, ast.Name):
        return [value] if target.id == name else []
    if isinstance(target, (ast.Tuple, ast.List)) and isinstance(value, (ast.Tuple, ast.List)) \
            and len(target.elts) == len(value.elts):
        return [found for part, item in zip(target.elts, value.elts) for found in _bound(part, item, name)]
    return []


def _targets(call, method):
    """What a connect or singleShot call wires: its slot argument or, for a local name, every value the enclosing method
    gives that name (x = v, x: T = v, (x := v), tuple unpacking, a for loop or comprehension over a written sequence),
    followed through further names. getattr(x, 'name', default) gives x.name and the default; with a name the scan
    cannot read, the getattr call itself and the default. Not followed: parameters, with ... as names, loops over
    anything else."""
    if call.func.attr == 'singleShot':
        start = call.args[-1]
    else:
        start = call.args[0] if call.args else next(k.value for k in call.keywords if k.arg == 'slot')
    found, todo, seen = [], [start], set()
    while todo:
        expr = todo.pop()
        while isinstance(expr, ast.NamedExpr):
            expr = expr.value
        if isinstance(expr, ast.Call) and getattr(expr.func, 'id', None) == 'getattr' and len(expr.args) >= 2:
            # getattr(x, name, default) wires the default when x has no such attribute, whatever the name: checked.
            # With a written name it wires x.name too.
            todo.extend(expr.args[2:])
            if isinstance(expr.args[1], ast.Constant) and isinstance(expr.args[1].value, str):
                expr = ast.copy_location(ast.Attribute(value=expr.args[0], attr=expr.args[1].value, ctx=ast.Load()), expr)
        if not isinstance(expr, ast.Name) or method is None:
            found.append(expr)
            continue
        if expr.id in seen:
            continue
        seen.add(expr.id)
        values = []
        for node in ast.walk(method):
            if isinstance(node, ast.Assign):
                values += [v for t in node.targets for v in _bound(t, node.value, expr.id)]
            elif isinstance(node, (ast.AnnAssign, ast.NamedExpr)) and node.value is not None:
                values += _bound(node.target, node.value, expr.id)
            elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)) and isinstance(node.iter, (ast.Tuple, ast.List, ast.Set)):
                values += [v for item in node.iter.elts for v in _bound(node.target, item, expr.id)]
        if values:
            todo.extend(values)
        else:
            found.append(expr)
    return found


def _foreign(module):
    """Whether a module is Qt's (PySide6) or the standard library's."""
    top = module.split('.')[0]
    return top == 'PySide6' or top in sys.stdlib_module_names


def _imported(tree):
    """What one file takes from Qt or the standard library, by the name it binds: from PySide6.QtCore import QTimer gives
    QTimer -> PySide6.QtCore.QTimer, from PySide6 import QtCore gives QtCore -> PySide6.QtCore, import threading gives
    threading -> threading. A name the file also binds another way (a def, a class, an assignment, a parameter, a
    match pattern, an import from elsewhere) is left out: there the file does not say which one a call means."""
    imported, bound = {}, set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                if isinstance(node, ast.ImportFrom):
                    name = alias.asname or alias.name
                    outside = node.module and not node.level and _foreign(node.module)
                    path = node.module + '.' + alias.name if outside else None
                else:
                    name = alias.asname or alias.name.split('.')[0]
                    path = (alias.name if alias.asname else name) if _foreign(alias.name) else None
                if path is None or imported.get(name, path) != path:
                    bound.add(name)
                else:
                    imported[name] = path
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            bound.add(node.name)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            bound.add(node.id)
        elif isinstance(node, ast.arg):
            bound.add(node.arg)
        elif isinstance(node, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar)) and node.name:
            bound.add(node.name)
        elif isinstance(node, ast.MatchMapping) and node.rest:
            bound.add(node.rest)
    return {name: path for name, path in imported.items() if name not in bound}


@functools.lru_cache(maxsize=None)
def _outside_class(path):
    """Whether a dotted path (PySide6.QtCore.QTimer, weakref.proxy) names a class of Qt or the standard library. Decided
    by where the name comes from, not by its shape: an object built from such a class is not one of the app's, so it is
    never published. A function from there (weakref.proxy, copy.copy, typing.cast) can hand back one of the app's
    objects, so it says nothing."""
    parts = path.split('.')
    for split in range(len(parts), 0, -1):
        try:
            found = importlib.import_module('.'.join(parts[:split]))
        except ImportError:
            continue
        for part in parts[split:]:
            found = getattr(found, part, None)
        return inspect.isclass(found)
    return False


class _Scan:
    def __init__(self, modules):
        self.modules = modules
        self.classes = _classes(modules)
        self.unresolved = []
        self.published = published_classes(modules, self.unresolved)
        self.app_signals = _app_signals(modules)
        self.imported = {file: _imported(tree) for file, tree in modules.items()}
        self.by_name = {}
        for (cls, signal), args in self.app_signals.items():
            self.by_name.setdefault(signal, set()).add(args)
        for signal, senders in QT_SIGNALS.items():
            self.by_name.setdefault(signal, set()).update(senders.values())

    def methods(self, cls, seen=()):
        """The functions an object of class cls has, from its class and the app-defined bases."""
        if cls not in self.classes or cls in seen:
            return {}
        own = {}
        for base in _bases(self.classes[cls][1]):
            own.update(self.methods(base, seen + (cls,)))
        own.update({n.name: n for n in self.classes[cls][1].body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))})
        return own

    def alias(self, cls, attr):
        """The method a `self.<attr> = self.<method>` assignment stores: connect(self.<attr>) wires that method."""
        for name in [cls] + [b for b in _bases(self.classes[cls][1]) if b in self.classes]:
            for node in ast.walk(self.classes[name][1]):
                if isinstance(node, ast.Assign) and isinstance(node.value, ast.Attribute) \
                        and getattr(node.value.value, 'id', None) == 'self':
                    for target in node.targets:
                        if isinstance(target, ast.Attribute) and target.attr == attr and getattr(target.value, 'id', None) == 'self':
                            return node.value.attr
        return None

    def built(self, value, file):
        """The class a value written in file builds: the name the call gives it (X(...), module.X(...),
        local_module('m').X(...)) or, for a class that file imports from Qt or the standard library, its dotted path
        (PySide6.QtCore.QTimer). None when the value is not a call."""
        name = _called_class(value)
        if name is None:
            return None
        parts, func = [], value.func
        while isinstance(func, ast.Attribute):
            parts.insert(0, func.attr)
            func = func.value
        if isinstance(func, ast.Name) and func.id in self.imported[file]:
            path = '.'.join([self.imported[file][func.id]] + parts)
            if _outside_class(path):
                return path
        return name

    def resolve(self, expr, file, cls, method, unknown=False):
        """Class names the code builds the object of expr from, a dotted path for a class from Qt or the standard library
        (see built); empty when the code does not say. With unknown, '?' too when the code also gets the object another
        way (a parameter, a value that is not a call, a loop target, unpacking): then it could be any object."""
        if isinstance(expr, ast.Name):
            if expr.id == 'self':
                return {cls.name} if cls is not None else set()
            names = set()
            for node in ast.walk(method) if method is not None else ():
                if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == expr.id for t in node.targets):
                    name = self.built(node.value, file)
                    if name:
                        names.add(name)
                    elif unknown and not (isinstance(node.value, ast.Constant) and node.value.value is None):
                        names.add('?')
            if unknown and method is not None and _bound_otherwise(method, expr.id):
                names.add('?')
            return names
        if isinstance(expr, ast.Attribute):
            names, owners = set(), self.resolve(expr.value, file, cls, method, unknown)
            for owner in owners:
                if owner in self.classes:
                    where, node = self.classes[owner]
                    names |= _assigned(node, expr.attr, lambda value, where=where: self.built(value, where), unknown)
            if not names - {'?'} and isinstance(expr.value, ast.Name) and expr.value.id == 'self':
                names |= _assigned(self.modules[file], expr.attr, lambda value: self.built(value, file), unknown)
            if '?' in owners:
                names.add('?')
            return names
        return set()

    def candidates(self, target, file, cls, method):
        """Rule 3: the published classes whose method target (another object's method, owner.method) may be. When the
        code names every way the owner is built, the owners narrow the candidates: the app's classes to themselves, and
        classes the file imports from Qt or the standard library (a dotted path) to none, since only the app's objects
        are published. An owner the code does not name (a parameter, an alias, a factory, a function such as
        weakref.proxy that can hand back one of the app's objects, a call such as getattr(...)) could be any published
        object, so then nothing is narrowed."""
        owners = self.resolve(target.value, file, cls, method, unknown=True)
        named = [c for c in self.published if target.attr in self.methods(c)]
        if not owners or any(owner not in self.classes and '.' not in owner for owner in owners):
            return named
        return [c for c in named if c in owners]

    def signal(self, call, file, cls, method):
        """(signal name, sender expression) of signal.connect(...); the name is None when the code does not say."""
        expr = call.func.value
        if isinstance(expr, ast.Name) and method is not None:
            for node in ast.walk(method):
                if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == expr.id for t in node.targets):
                    value = node.value
                    if (isinstance(value, ast.Call) and getattr(value.func, 'id', None) == 'getattr' and len(value.args) >= 2
                            and isinstance(value.args[1], ast.Constant)):
                        return value.args[1].value, value.args[0]
                    if isinstance(value, ast.Attribute):
                        return value.attr, value.value
            return None, None
        if isinstance(expr, ast.Attribute):
            return expr.attr, expr.value
        return None, None

    def signal_args(self, sender_class, signal, seen=()):
        if (sender_class, signal) in self.app_signals:
            return {self.app_signals[(sender_class, signal)]}
        qt = sender_class.rpartition('.')[2] if sender_class.startswith('PySide6.') else sender_class
        if qt in QT_SIGNALS.get(signal, {}):
            return {QT_SIGNALS[signal][qt]}
        if sender_class in self.classes and sender_class not in seen:
            found = set()
            for base in _bases(self.classes[sender_class][1]):
                found |= self.signal_args(base, signal, seen + (sender_class,))
            return found
        return set()

    def why(self, target, call, file, cls, method):
        """Why wiring this call to target adds a meta-object method, or None when it does not."""
        single_shot = call.func.attr == 'singleShot'
        decorator = _slot(target)
        if single_shot:
            delay = call.args[0]
            if isinstance(delay, ast.Constant) and delay.value == 0 and decorator is None:
                return None                                   # a 0 ms singleShot adds nothing
            if decorator is None:
                return 'a plain method on singleShot above 0 ms'
            types = _types(decorator)
            return f'Slot{types} on singleShot, which passes no arguments' if types else None
        if decorator is None:
            return 'a plain method'
        if target.args.vararg:
            return 'a Slot with *args'
        if target.args.defaults:
            return 'a Slot with a default'
        types = _types(decorator)
        if not types:
            return None
        name, sender = self.signal(call, file, cls, method)
        candidates = set()
        for sender_class in (self.resolve(sender, file, cls, method) if sender is not None else ()):
            candidates |= self.signal_args(sender_class, name)
        if not candidates:
            candidates = self.by_name.get(name, set())
        if not candidates:
            return f'Slot{types} on {name} (types unknown here: add the sender to QT_SIGNALS)'
        if all(c[:len(types)] == types for c in candidates):
            return None
        return f'Slot{types} on {name} {sorted(candidates)}'


class SlotSignatureTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scan = _Scan(_modules())

    def test_slots_take_only_the_declared_positional_parameters(self):
        found, odd = 0, set()
        for name, node, declared in slots():
            found += 1
            positional = node.args.posonlyargs + node.args.args
            if positional and positional[0].arg == 'self':
                positional = positional[1:]
            if len(positional) != declared or node.args.vararg:
                odd.add((name, node.name))
        self.assertGreater(found, 100, 'the scan found the slots')
        self.assertEqual(sorted(odd - KNOWN), [])
        self.assertEqual(sorted(KNOWN - odd), [], 'a known case now fits: take it out of KNOWN')

    def test_every_registered_object_is_followed_to_its_class(self):
        for expected in ('AssistantClient', 'SetupFlow', 'LifecycleClient', 'ScreenCapture', 'AppCapture', 'ServerTools',
                         'RestoreControlClient', 'SampleControlClient', 'WindowChrome', 'SourceClient', 'ConnectionClient'):
            self.assertIn(expected, self.scan.published, 'the scan follows registerObject to the classes')
        self.assertEqual(self.scan.unresolved, [], 'a registration the scan cannot follow is not checked')

    def test_published_objects_wire_signals_only_to_lambdas_or_fitting_slots(self):
        scan, odd, wirings, flagged = self.scan, {}, 0, {}
        for file, cls, method, call in _wirings(scan.modules):
            where = (file, cls.name if cls is not None else '', method.name if method is not None else '')
            for target in _targets(call, method):
                zero_shot = (call.func.attr == 'singleShot' and isinstance(call.args[0], ast.Constant)
                             and call.args[0].value == 0)          # a 0 ms singleShot adds no method, whatever it calls
                if isinstance(target, ast.Call) and getattr(target.func, 'id', None) == 'getattr' and cls is not None \
                        and cls.name in scan.published and not zero_shot:
                    odd[where + ('getattr',)] = f'{file}:{call.lineno} {ast.unparse(call)[:80]}: getattr target with a name the scan cannot read'
                    continue
                if not isinstance(target, ast.Attribute):
                    continue
                if isinstance(target.value, ast.Name) and target.value.id == 'self':
                    # rule 2: a published object's own method
                    if cls is None or cls.name not in scan.published:
                        continue
                    own = scan.methods(cls.name)
                    functions = [own.get(target.attr) or own.get(scan.alias(cls.name, target.attr))]
                else:
                    # rule 3: another object's method, published or (when the code does not say) possibly published
                    functions = [scan.methods(c)[target.attr] for c in scan.candidates(target, file, cls, method)]
                for function in functions:
                    if function is None:
                        continue
                    wirings += 1
                    why = scan.why(function, call, file, cls, method)
                    key = where + (target.attr,)
                    if why:
                        flagged.setdefault(key, {})[(call.lineno, call.col_offset)] = \
                            f'{file}:{call.lineno} {ast.unparse(call)[:100]}: {why}'
                        if key not in KNOWN_WIRING:
                            odd[key] = flagged[key][(call.lineno, call.col_offset)]
        self.assertGreater(wirings, 40, 'the scan found the wirings')
        self.assertEqual(sorted(odd.values()), [])
        self.assertEqual(sorted(set(KNOWN_WIRING) - set(flagged)), [], 'a known wiring is gone or fits: take it out of KNOWN_WIRING')
        # Each entry covers the one wiring it was written for, and the list only shrinks: lower the count with each fix.
        self.assertEqual([sorted(calls.values()) for key, calls in sorted(flagged.items()) if len(calls) > 1], [])
        self.assertEqual(len(KNOWN_WIRING), 13, 'KNOWN_WIRING only shrinks: fix the new wiring, or lower this count')

    def test_an_owner_is_judged_by_what_its_own_file_imports(self):
        # Only a class the building file imports from Qt or the standard library rules an owner out; a function from
        # there (weakref.proxy, re.search), a name the file does not import, or one it defines again says nothing.
        modules = {name: ast.parse(text) for name, text in PROVENANCE.items()}
        scan = _Scan({**modules, 'launch.py': ast.parse('')})
        built = {(file, node.targets[0].id): scan.built(node.value, file)
                 for file, tree in modules.items() for node in ast.walk(tree)
                 if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)}
        self.assertEqual(built, {
            ('qt_user.py', 'timer'): 'PySide6.QtCore.QTimer', ('qt_user.py', 'dialog'): 'PySide6.QtWidgets.QDialog',
            ('qt_user.py', 'thread'): 'threading.Thread', ('qt_user.py', 'proxy'): 'proxy', ('qt_user.py', 'found'): 'search',
            ('qt_user.py', 'element'): 'xml.etree.ElementTree.Element',
            ('no_imports.py', 'timer'): 'QTimer', ('no_imports.py', 'thread'): 'Thread', ('shadow.py', 'timer'): 'QTimer',
            ('parameter.py', 'timer'): 'QTimer'})

    def test_a_name_a_match_pattern_binds_says_nothing(self):
        for pattern in ('QTimer', '[*QTimer]', '{**QTimer}', '[] as QTimer'):
            tree = ast.parse(f'from PySide6.QtCore import QTimer\nmatch value:\n    case {pattern}:\n        pass\n')
            self.assertEqual(_imported(tree), {}, pattern)

    def test_an_owner_is_ruled_out_only_when_every_way_it_is_built_is_from_outside(self):
        modules = {name: ast.parse(text) for name, text in OWNERS.items()}
        scan = _Scan({**modules, 'launch.py': ast.parse('')})
        scan.published = {'Tools': scan.classes['Tools'], 'Other': scan.classes['Other']}
        user, reader = scan.classes['User'][1], scan.classes['Reader'][1]
        method = {node.name: node for node in user.body + reader.body}
        refresh = ast.parse('owner.refresh', mode='eval').body
        cases = {'mixed': ['Tools', 'Other'], 'qt_only': [], 'app_only': ['Tools'], 'app_or_unknown': ['Tools', 'Other'], 'given': ['Tools', 'Other'],
                 'outside': ['Tools', 'Other'], 'given_or_qt': ['Tools', 'Other'], 'app_or_alias': ['Tools', 'Other'], 'qt_or_loop': ['Tools', 'Other'], 'qt_or_none': []}
        self.assertEqual({name: scan.candidates(refresh, 'owner.py', user, method[name]) for name in cases}, cases,
                         'only owners the code names all the way narrow the candidates: a Qt class to none, an app class to itself; '
                         'weakref.proxy, a parameter, another value, a loop target or a name from outside the method could be any '
                         'published object (None is none)')
        timer_refresh = ast.parse('holder.timer.refresh', mode='eval').body
        self.assertEqual({name: scan.candidates(timer_refresh, 'reader.py', reader, method[name]) for name in ('swapped', 'cleared')},
                         {'swapped': ['Tools', 'Other'], 'cleared': []}, 'the same for an attribute some method sets to another value')
        self.assertEqual(scan.resolve(ast.parse('owner.timer', mode='eval').body, 'reader.py', reader, method['held']),
                         {'PySide6.QtCore.QTimer'}, "an owner's attribute is read with the imports of the file that builds it, not the reader's")

    def test_a_getattr_default_is_checked_whatever_the_name(self):
        method = ast.parse('def f(self, name):\n    self.timer.timeout.connect(getattr(self, name, self.fallback))\n').body[0]
        call = next(node for node in ast.walk(method) if getattr(getattr(node, 'func', None), 'attr', None) == 'connect')
        self.assertEqual(sorted(ast.unparse(target) for target in _targets(call, method)),
                         ['getattr(self, name, self.fallback)', 'self.fallback'])

    def test_published_slots_take_only_values_the_page_can_pass(self):
        odd = []
        for cls, (file, node) in sorted(self.scan.published.items()):
            for function in node.body:
                if isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    decorator = _slot(function)
                    if decorator is not None and set(_types(decorator)) - PAGE_TYPES:
                        odd.append(f'{file} {cls}.{function.name}{_types(decorator)}')
        self.assertEqual(odd, [], 'the page passes JSON values: take a JSON string and parse it, or wire through a lambda')


if __name__ == '__main__':
    unittest.main()
