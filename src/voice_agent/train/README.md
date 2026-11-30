# Model registry and Samvaad bundles

Models: `registry.py` (what was trained, on what, how it scored, which is current). Bundles: `bundle.py` ("Samvaad 2.4.0" = intent 2.3.0 + reply chooser 1.1.0 + reply writer 0.4.0).

## Component versions (intent, reply-chooser, reply-writer, later the STT)

Each component has its own semver, starting at its own first version. Intent: MAJOR the contract with the app changes (classes added, removed, renamed), MINOR new or more data
or context groups, PATCH a retrain on the same data and contract. The chooser and the writer follow their trainers' numbering (the writer: 0.4.0 -> 0.4.1 for a small change).
These do NOT decide the bundle's version.

## Bundle versions (rule from Ashwin)

| bump | when | how |
|---|---|---|
| PATCH 0.0.x | the DEFAULT: any component's new version, a retrain, data cleanup, a record correction | no flag (`--patch` says it explicitly and is the only way to a bundle with unchanged components) |
| MINOR 0.x.0 | a significant, measurable improvement, or a component added | explicit: `bundle create --minor` |
| MAJOR x.0.0 | only a massive change: a new STT replacing Sarvam's, the writer becoming the default for all calls, a new architecture or base model | explicit: `bundle create --major` |

- `bundle create --intent A --chooser B [--writer C] [--minor | --major | --patch] [--note ..]`: the version is computed from the parent bundle (the highest) and a different one is refused.
  At most one flag. With no component change and no flag it is refused ("already exists"). A writer not named is carried over from the parent bundle.
- The first bundle (history) takes a hand-assigned version (`--first-version`).
- Only the pod may create a bundle or make it current (the registry in the database is shared).
- Scripts have their own rule. Experiments (`-exp.N`) cannot be bundled.
- Example: 2.3.0 + writer 0.4.0 added, `--minor` -> 2.4.0; a later writer 0.4.1, no flag -> 2.4.1; a significant improvement `--minor` -> 2.5.0; a record fix with the same components `--patch` -> 2.4.2.
