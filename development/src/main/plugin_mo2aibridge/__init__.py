# -*- coding: utf-8 -*-
"""MO2 ApI Bridge - a local HTTP bridge to a running Mod Organizer 2.

Layers, bottom to top; each knows only the one below it:

    winapi.py    Windows processes and windows   - knows nothing of MO2 or networking
    runtime.py   Qt main thread and HTTP         - knows nothing of what the routes do
    services.py  operations on the setup, facade - knows nothing of HTTP or JSON
      base.py       context and the shared change procedure
      busy.py       whether MO2 is busy
      reading.py    reads of state and of the virtual Data
      install.py    installing a mod
      mods.py       the mod list and the irreversible operations
      loadorder.py  plugin order and plugins.txt
      plugingraph.py  shared activation, master dependencies and cascade order
      launch.py     launching programs, and their windows
      updates.py    update checks against a live Nexus: the request and the allowance
      updatepolicy.py  the update rules alone - no network, no MO2, no disk
    plugin.py    the MO2 plugin lifecycle
    jsonio.py    shared serialization, fingerprints and JSON object files
    config.py    configurable values, across all layers
    i18n.py      strings and translations, across all layers
    journal.py   levels and sinks: what is written and where, across all layers

The factory imports MO2 bindings lazily. `mobase` exists only inside the MO2
process, and importing it at package level would break `from mo2aibridge import i18n`
everywhere else - including the translation checks and the winapi work that run without a
live manager. The import is deferred into the function, so the lower layers stay testable
on their own.

Installation and settings are in README.md and README.ru.md. API.md covers the HTTP interface.
"""

__version__ = '2.6.5'

# Capture the packaged identity at import, once for the lifetime of this loaded package.
# Direct source installs have no generated build declaration.
try:
    from ._build import BUILD_SHA256
except ModuleNotFoundError as exc:
    if exc.name != __name__ + '._build':
        raise
    BUILD_SHA256 = None

# The name MO2 knows this plugin by: the folder in its plugins\ is called this, and so is
# the package when imported from there. The repository folder name deliberately differs -
# it is plugin_mo2aibridge, so the module name is not repeated three times over - which is
# why this is a literal here rather than something derived from the file location.
PLUGIN_ID = 'mo2aibridge'


AUTHOR = 'Vhodnoylogin'


def version_info():
    """VersionInfo out of __version__: the number is stated once, in __init__.py."""
    import mobase
    parts = [int(x) for x in __version__.split('.')[:3]]
    while len(parts) < 3:
        parts.append(0)
    return mobase.VersionInfo(parts[0], parts[1], parts[2], 0)


def createPlugins():
    from .plugin import MO2ApIBridge, ResearchTool
    from .research_jobs import ROOT
    from .nativeinstall import create_installer
    bridge = MO2ApIBridge()
    plugins = [bridge, create_installer()]
    if (ROOT / 'manifest.json').is_file():
        plugins.append(ResearchTool(bridge))
    return plugins
