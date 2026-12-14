"""Keep Widgets/WebEngine/capture dependencies without collecting a QML application."""
from pathlib import PurePosixPath


EXCLUDED_BINDINGS = tuple('PySide6.' + name for name in (
    'QtQml', 'QtQuick', 'QtQuickWidgets', 'QtQuickControls2', 'QtCharts',
    'QtDataVisualization', 'QtGraphs', 'QtGraphsWidgets', 'Qt3DCore',
    'Qt3DRender', 'Qt3DInput', 'Qt3DLogic', 'Qt3DAnimation', 'Qt3DExtras'))
UNUSED_LIBRARIES = ('Qt6Charts', 'Qt6DataVisualization', 'Qt6Graphs', 'Qt63D')
# Qt modules that the open-source Qt offers only under the GPL (besides commercial terms).
# Efantas is Apache-2.0 and ships only the LGPL/permissive parts of Qt, so these never
# enter the bundle, even when a PyInstaller hook collects them (the Virtual Keyboard
# input-context plugin comes with every platforminputcontexts folder). The compose and
# IBus input-context plugins stay: Korean input on Ubuntu goes through IBus.
GPL_ONLY_LIBRARIES = ('Qt6Charts', 'Qt6DataVisualization', 'Qt6Graphs', 'Qt6VirtualKeyboard',
                      'Qt6Quick3D', 'Qt6NetworkAuth', 'Qt6HttpServer', 'Qt6Bodymovin', 'Qt6Mqtt',
                      'Qt6Coap', 'Qt6WaylandCompositor', 'Qt6WaylandEglCompositor', 'Qt6QuickTimeline')
GPL_ONLY_PLUGINS = ('libqtvirtualkeyboardplugin',)


def gpl_only_component(destination):
    name = PurePosixPath(str(destination).replace('\\', '/')).name
    return (any(name.startswith('lib' + library) for library in GPL_ONLY_LIBRARIES)
            or any(name.startswith(plugin) for plugin in GPL_ONLY_PLUGINS))


def unused_component(destination):
    path = PurePosixPath(str(destination).replace('\\', '/'))
    # QtWebEngineWidgets links QtQuick/Qml libraries, but the app never loads QML.
    # Keep those shared libraries; omit only the unrelated QML plugin/application tree.
    if 'qml' in path.parts and 'PySide6' in path.parts:
        return True
    return gpl_only_component(destination) or any(name in path.name for name in UNUSED_LIBRARIES)


def trim_unused(entries):
    return [entry for entry in entries if not unused_component(entry[0])
            and not (entry[2] == 'SYMLINK' and unused_component(entry[1]))]
