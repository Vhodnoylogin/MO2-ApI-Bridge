"""Inspect saved MO2 profiles and compare them with a running MO2 ApI Bridge."""
import argparse
from http.client import HTTPException
import json
from pathlib import Path
import sys

# Running the package directory with isolated Python does not add its parent.
if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mo2aibridge_research import __version__


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog='Research', description=__doc__, allow_abbrev=False,
        epilog='Use Research <command> --help for inputs. JSON output is UTF-8. '
               'Exit 0 means complete, 1 incomplete, 2 invalid input or unavailable service.')
    parser.add_argument('--version', action='version', version=f'MO2 Bridge Research {__version__}')
    modes = parser.add_subparsers(dest='mode', required=True)
    saved = modes.add_parser('saved', help='Export order documents without MO2 or HTTP')
    saved.add_argument('--output', type=Path, help='New external folder for saved.json (default: UTF-8 stdout)')
    project = modes.add_parser('project', help='Project physical layers for each saved profile')
    project.add_argument('--view', choices=('physical', 'vfs'), default='physical',
                         help='Physical Data/Root layers or expected loose paths in MO2 virtual Data')
    project.add_argument('--path', action='append', default=[], help='Data/... or Root/... to explain, repeatable')
    for mode in (saved, project):
        mode.add_argument('--instance', required=True, type=Path, help='Folder containing ModOrganizer.ini')
        mode.add_argument('--profile', action='append', help='Exact name, repeatable (default: all)')
    generators = modes.add_parser('generators', help='Inspect generator evidence for one saved profile')
    generators.add_argument('--instance', required=True, type=Path, help='Folder containing ModOrganizer.ini')
    generators.add_argument('--profile', required=True, help='Exact name of one saved profile')
    observed = modes.add_parser('observe', help='Compare the active profile via a research token')
    observed.add_argument('--saved', required=True, type=Path, help='Exported saved.json')
    observed.add_argument('--profile', required=True)
    observed.add_argument('--port', required=True, type=int)
    observed.add_argument('--token-file', required=True, type=Path, help='Research token file, never the full token')
    selection = observed.add_mutually_exclusive_group()
    selection.add_argument('--paths', type=Path, help='JSON array of Data paths to resolve')
    selection.add_argument('--pins', type=Path, help='JSON array of Autotest path pins to verify')
    for mode in (saved, project, observed, generators):
        mode.add_argument('--autotest', type=Path, help='Trusted folder containing the skyrim_autotest package')
    args = parser.parse_args(argv)
    if args.autotest:
        if not (args.autotest / 'skyrim_autotest' / '__init__.py').is_file():
            parser.error('--autotest must contain the skyrim_autotest package')
        sys.path.insert(0, str(args.autotest.resolve()))
    try:
        if args.mode != 'observe':
            from mo2aibridge_research.saved_profiles import export
            names = [args.profile] if args.mode == 'generators' else args.profile
            result = export(args.instance, getattr(args, 'output', None), profiles=names)
            if args.mode == 'project':
                from mo2aibridge_research.profile_layers import summary
                result = summary(result, args.path, view=args.view)
            elif args.mode == 'generators':
                from mo2aibridge_research.generator_inputs import report
                result = report(result, args.profile)
            elif args.output:
                result = dict(output=str(args.output), profiles=len(result['profiles']), complete=result['complete'])
        else:
            from mo2aibridge_research.observe import observe
            result = observe(args)
    except ImportError as exc:
        parser.error(f'Select a compatible Skyrim Autotest package with --autotest: {exc}')
    except (KeyError, TypeError, AttributeError) as exc:
        parser.error(f'Unexpected input schema or incompatible Autotest package: {exc}')
    except (OSError, ValueError, RuntimeError, HTTPException) as exc:
        parser.error(str(exc))
    sys.stdout.buffer.write((json.dumps(result, ensure_ascii=False, separators=(',', ':')) + '\n').encode('utf-8'))
    return 0 if result['complete'] else 1


if __name__ == '__main__':
    sys.dont_write_bytecode = True
    sys.exit(main())
