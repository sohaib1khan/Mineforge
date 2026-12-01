# Add-ons on dedicated servers

- Prefer packs with both **behavior (BP)** and **resource (RP)** halves. MineForge flags missing pairs.
- **Marketplace / encrypted** packs cannot load on a dedicated server — they are detected and skipped.
- Packs that need **Beta APIs / experiments** require those experiments enabled on the world. Admins can turn them on under **Server → World options** (writes `level.dat` and restarts Bedrock). Turning an experiment on disables achievements for that world.
- World-embedded packs from imports are preserved when applying a profile.
- Large packs slow phone joins; check download size on the Add-ons per-world tab.

Some client UIs fail to render add-on dialog buttons — that is a client issue and cannot be fixed server-side.
