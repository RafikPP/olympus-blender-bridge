![Olympus Blender Bridge](assets/banner.svg)

# Olympus Blender Bridge

A Blender-based scene editing and asset authoring bridge for Olympus Engine.

**Status: private release candidate, based on internal v0.7.0. Not yet licensed for redistribution.**

## Features

- Batched modal import of Olympus JSON `.scene` files, with hierarchy and coordinate conversion.
- Primitive geometry, shared meshes and PBR materials, texture loading.
- Collection organization and isolation, collision visualization and limited box collider editing.
- Static object duplication and candidate scene export with source SHA-256 verification.
- GLB staging for new independent meshes (not automatic engine insertion).

## Installation (test build)

In Blender 5.2, open Edit > Preferences > Add-ons > Install from Disk and select the add-on ZIP. Enable the add-on, open the 3D View sidebar (N), and select Olympus. Browse to an Olympus `.scene` file in a disposable project copy. Do not install over the existing production add-on without backing it up. UI is currently French.

## Limitations

Olympus-specific scene format and naming heuristics; no generic engine adapters yet. Non-primitive nodes are proxies; capsules are approximated. Mesh and material edits are not round-tripped. Candidate exports require engine-side validation. Imported Blender files embed a compressed source snapshot and local paths: do not distribute private production scenes. Compatibility outside the reported Blender 5.2 environment is unverified. This candidate has passed Python syntax parsing only, not Blender runtime tests.

## Development measurement

A prior internal build processed objects and transforms for a 3,036-node production scene in 13.3 seconds, reporting 1,409 PBR materials, 92 images and zero missing assets. This is a single internal observation, not a reproducible benchmark or adoption metric.

## License

Pending owner and dependency/license review. Do not publish this candidate until that review is complete.
