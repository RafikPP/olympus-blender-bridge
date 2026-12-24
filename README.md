![Olympus Blender Bridge](assets/banner.svg)

# Olympus Blender Bridge

**Build in Blender. Bring your engine to life.**

A Blender add-on for scene editing, level design and asset authoring in custom game engine workflows. Originally developed for Olympus Engine, the project aims to make Blender a practical authoring environment without requiring a second full-featured level editor.

> **Development status:** private pre-release candidate, based on internal version 0.7.0. Redistribution is pending license review. The current implementation targets Olympus Engine; generic engine adapters are a future goal.

## Features

| Area | Current capabilities |
| --- | --- |
| Scene import | Batched import of Olympus JSON `.scene` files, hierarchy and coordinate conversion |
| Geometry | Primitive reconstruction, shared meshes and proxy objects |
| Materials | PBR material reconstruction and texture loading |
| Level design | Architecture tools and static primitive duplication |
| Collections | Organize imported objects, isolate collections and group props |
| Physics | Visualize native colliders and edit supported box colliders |
| Export | Candidate scene export with source SHA-256 verification |
| Custom assets | Stage independent meshes as GLB for later integration |

## Workflow

```mermaid
flowchart LR
    A[Olympus scene] --> B[Import into Blender]
    B --> C[Edit supported objects]
    C --> D[Export candidate scene]
    D --> E[Engine-side validation]
    C --> F[Stage custom GLB assets]
```

The candidate export workflow is intended to keep authoring separate from production scene replacement. Always validate exported candidates before integrating them into an engine project.

## Getting started

### Requirements

- Blender 5.2 is the reported internal development environment. Other versions are not yet qualified.
- An Olympus-format scene and its referenced assets.
- A disposable project copy for testing.

### Installation from source

1. Package the `olympus_bridge/` directory into a ZIP archive, preserving the directory and its `__init__.py` file.
2. In Blender, open **Edit → Preferences → Add-ons** and use **Install from Disk** to select the ZIP.
3. Enable Olympus Blender Bridge.
4. Open the 3D View sidebar with **N** and select the **Olympus** tab.

Back up any existing production installation before installing this candidate. The current add-on interface is in French.

### First scene

1. Select an Olympus `.scene` file in a disposable project copy and import it.
2. Inspect the imported hierarchy, materials and geometry.
3. Organize collections and isolate a prop for editing.
4. Inspect collisions and make supported edits.
5. Export a candidate scene and validate it on the engine side.

## Development observations

A prior internal build processed objects and transforms for a 3,036-node production scene in 13.3 seconds and reported 1,409 PBR materials, 92 images and zero missing assets. This is a single internal observation, not a reproducible benchmark or evidence of external adoption.

## Known limitations

- Olympus-specific scene format and naming heuristics; no generic adapters yet.
- Non-primitive nodes use proxies; capsules are approximated.
- Mesh and material edits are not fully round-tripped.
- GLB staging does not automatically insert assets into the engine.
- Collection grouping is not a complete runtime prefab instancing system.
- Candidate exports require engine-side validation.
- Imported Blender files embed a compressed source snapshot and local paths. Do not distribute private production scenes.
- This candidate has passed Python syntax parsing only; Blender runtime qualification remains pending.

## Roadmap

See [ROADMAP.md](ROADMAP.md). Proposed priorities include a public synthetic demo scene, documented scene interchange, automated tests, reusable prefab workflows, English UI and engine adapter boundaries.

## Repository structure

```text
olympus_bridge/   Blender add-on source
assets/           Project branding
docs/             Technical notes
CHANGELOG.md      Development history
ROADMAP.md        Planned work
```

## Contributing

External contributions are not yet open while the repository is private and licensing is pending. After publication, reproducible bug reports, synthetic test scenes, documentation improvements and adapter proposals will be welcome.

## License

Pending owner and dependency/license review. This candidate is not yet licensed for redistribution. Olympus Engine and Olympus Market source code and production assets are outside the scope of this repository.

## Acknowledgments

Built around Blender's Python API. This independent project is not affiliated with or endorsed by the Blender Foundation.
