"""Read MO2 profiles on disk, project file providers and observe a running Bridge.

saved_profiles.export() captures persisted inputs. profile_layers.build() indexes
loose files. generator_inputs.inspect() reports generator evidence for that index.
Only observe.sample() uses HTTP, with a separate read-only Bridge credential.
"""

__version__ = '2.6.5'
