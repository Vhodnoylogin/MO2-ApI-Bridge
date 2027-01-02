# Dependencies and reproducible inputs

[Build and test](testing/README.md) · [Reader lock](../tools/readers.lock.json) · [Host API](../src/main/plugin_mo2aibridge/API.md)

## Vortex Bridge

[Build and verification](../src/test/vortex/README.md) · [Notices and Qt source](vortex/NOTICE.md)

The [extension](../src/main/vortex/extension/) uses the host-provided
`vortex-api` from Vortex 2.9.1. Its native [inspector and viewer](../src/main/vortex/)
link with [common](../src/main/common/) and the Windows APIs. The ZIP includes
the unmodified Microsoft x64 build of Qt6Core 6.7.1. The
[packager](../tools/pack_vortex.py) verifies the Qt DLL and corresponding
source archive, extracts applicable licence notices and stages the complete
source archive as a separate download. Node.js is used only for development
tests. See [the integration assessment](../../architecture/vortex-assessment.md)
for the choice of host interfaces and deployment checks.

## Native MO2 development build

The [native packages](native/README.md) contain the Bridge and installer DLLs,
with the Research DLL and a worker executable as a separate option. All four
images build from [C++ source](../src/main/mo2/). Use the host's UIBase
2.5.2 and Qt 6.7.1 DLLs on Windows x64. [Build instructions and checks](../src/test/native/README.md)
list the SDK sources, pinned inputs, compiler and tests. [Notices](native/NOTICE.md)
cover the libraries and shared reader data. Python remains a build and test
tool. An external 7-Zip installation supplies archive operations. No driver,
testing client, queue, Python runtime, game or game-specific development kit
is bundled.

## Python release 2.7.0

Bridge and Research ship Python source, documentation and data. Neither packager
compiles native components. Neither archive contains CPython, Qt, an archiver,
a virtual controller driver, DevBench, a game runner or a queue service.

## What the build includes

The only upstream code copied into the two packages is a set of three Python
modules in the optional Research archive. The source is
[Skyrim Autotest v0.6.4](https://github.com/Vhodnoylogin/skyrim-autotest/tree/v0.6.4/development/common/src/main/skyrim_autotest).
All three modules use the standard library.

| File in `research/mo2_readers/` | Used by | Purpose |
|---|---|---|
| `mo2_profile.py` | `saved_profiles` and `profile_layers` | Read MO2 settings, profile order documents and physical mod directories. |
| `bridge_vfs.py` | `observe`, `profile_layers` and `generator_builds` | Validate virtual paths and observations against pinned inputs. |
| `pex_format.py` | `compatibility` | Decode Skyrim PEX declarations with the same operand definitions as the test client. |

[pack_research.py](../tools/pack_research.py) reads Git objects from the
repository supplied via `--autotest-repo`. The revision, source directory,
tag and exact SHA-256 values live in the [lock file](../tools/readers.lock.json).
A checkout containing the pinned commit is sufficient. Its active branch and
uncommitted files are irrelevant. The packer compares the upstream MIT text
with the [repository license](../../LICENSE), checks the tag's version against
the upstream version string and verifies each reader before writing the archive.
It generates `mo2_readers/__init__.py` from that version string alone.
`manifest.json` records `sharedReaders` and the digest of every payload file.
`saved/1.autotestVersion` identifies this reader source, regardless of the
client that submitted the request.

When updating the pin, review the upstream diff and license, update the lock,
then rerun the [package checks](testing/README.md#package-check) and compare
compatibility results. Keep the analyzer in Research. External clients can
request `mode=compatibility` on the authenticated Bridge API.

For the 2.7.0 build, the three reader files in Autotest candidate
`1aa99018f547b2e2d6a22840fe0b3a324436102e` matched the released lock byte for
byte. Building Research needs only the published revision in the lock.

## Static file readers

Research reads BSA members in memory. [members.py](../src/main/mo2aibridge_research/compatibility/members.py)
uses the standard library [zlib API](https://docs.python.org/3/library/zlib.html)
for compressed records and older archives. It decodes the
[LZ4 block format](https://github.com/lz4/lz4/blob/dev/doc/lz4_Block_format.md)
and the supported [frame layout](https://github.com/lz4/lz4/blob/dev/doc/lz4_Frame_format.md)
in Python. No external decoder or DLL is bundled. The readers bound the
decoded output and reject invalid back-references. [binary.py](../src/main/mo2aibridge_research/compatibility/binary.py)
checks byte ranges for LZ4, NIF, PEX and VMAD data. The
[resource tests](../src/test/test_profile_compatibility_resources.py) cover
truncation, overlapping matches, block boundaries and competing providers.

## What the user supplies

| Component | Where to obtain it | Interface and scope |
|---|---|---|
| MO2 | [Mod Organizer 2.5.2](https://github.com/ModOrganizer2/modorganizer/releases/tag/v2.5.2) | The manager supplies [mobase and Qt](https://www.modorganizer.org/python-plugins-doc/). The plugin uses the host's Python bindings on its main thread. Keep MO2's Python and Qt together. |
| Research worker | [CPython for Windows](https://www.python.org/downloads/windows/) | Optional 64-bit CPython 3.11+ with the standard library. [Discovery](../src/main/plugin_mo2aibridge/research_python.py) checks the local `researchPython` override or installed interpreters. The [job controller](../src/main/plugin_mo2aibridge/research_jobs.py) uses `-I -B -S -X utf8` with the packaged worker and private pipes. No pip packages are required. |
| Archive operations | [7-Zip for Windows](https://www.7-zip.org/download.html) | [ArchiveExtractor](../src/main/plugin_mo2aibridge/archives.py) lists with `l -slt` and extracts exact members with `x -spd` and a UTF-8 list file. Bridge checks the extracted inventory. Configure `sevenZip` with paths to `7z.exe` or use PATH. Static Research checks use their own readers. |

## Developer tooling and compatibility

* [7-Zip 26.06](https://www.7-zip.org/history.txt) is the packaging reference.
  [pack.py](../tools/pack.py) uses `a` with fixed settings and disabled timestamps,
  followed by `t`. Compare outputs from two clean directories using the same
  executable. Archive representation may change between archiver versions.
* [PyQt6 6.12.2](https://pypi.org/project/PyQt6/6.12.2/),
  [Qt 6.12.1](https://pypi.org/project/PyQt6-Qt6/6.12.1/) and
  [sip 13.13.2](https://pypi.org/project/PyQt6-sip/13.13.2/) form an isolated
  offscreen test environment on CPython 3.12. Keep these outside the MO2 tree.
  For the separate Research interpreter, the bundle test accepts
  `--worker-python` including [CPython 3.15](https://docs.python.org/3.15/whatsnew/3.15.html).
* [Nexus update checks](../src/main/plugin_mo2aibridge/updates.py) can use MO2's
  Nexus bridge or the v1 `games/{domain}/mods/{mod_id}/files.json` response.
  The [Nexus API](https://api-docs.nexusmods.com/) also documents v3 file and
  version resources. Moving to v3 needs explicit handling of game-scoped and
  global IDs, file versions, quotas and pagination. Test those mappings before
  switching the transport. No Nexus key is needed for the package checks.
* [Autotest 0.6.4](https://github.com/Vhodnoylogin/skyrim-autotest/releases/tag/v0.6.4)
  can use the existing `/session` and `/ping` calls. New clients may request
  `/session?include=ping` and check `capabilities.sessionPing`. Keep the
  separate call for older servers. A missing or failed promised observation
  cannot establish that the manager is idle. Match the manager process, boot,
  profile and operation before interpreting any download deferral.
  For open-instance handoff, also check `mo2ClosePending` and `mutation`
  as described in the [session contract](../src/main/plugin_mo2aibridge/API.md).
  An acknowledged `/window` request can still be waiting for Qt.
