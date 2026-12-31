# Sarga product catalogue — speed 8

Separate lossless AVIF conversion of all 406 storyboards (3,864 pages) from the independently verified speed-4 catalogue. Existing catalogues are read-only. Same structure, semantic metadata, resolution, source PDF and decoded RGB8 checksums; updated compressed-media checksums and conversion provenance. Native ImageMagick speed 8, quality 100, RGB identity CICP 1/13/0/1, 4:4:4, 8 bit. Eight worker processes. Every output is independently verified with Pillow/libavif.

Live records: migration/progress.json, migration/page-evidence, migration/conversion-run.log. When complete, migration/comparison.json records the comparison. Resume only when no conversion is active, using Continue-Speed8.cmd. A stale run-lock.json from an interrupted session must be checked and safely archived before resuming.

## Checkout and validation

The repository includes 3,864 AVIF pages (10.85 GiB) as regular Git files. Allow about 22 GiB for a full clone including the working tree.

With Python and PyYAML installed, run `python tools/verify_structure.py` from the repository root to check the catalogue structure, attachments and recorded evidence.

Conversion requires the original sibling catalogues and a local ImageMagick 7.1.2-36 portable Q16 HDRI x64 installation under `runtime/imagemagick-7.1.2-36/`. Preserve the tracked policy and profile. Executables, logs and local conversion state are excluded from Git.
