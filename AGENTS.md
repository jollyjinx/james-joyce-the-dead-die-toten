---
title: Working on The Dead / Die Toten
scope: repository
---

The six reading editions share one text of Joyce’s short story. The four maintained story files are UTF-8 Markdown under `editions/`. Separate paragraphs with a blank line. The English reference has 455 reading blocks and two scene dividers. Retain the order, embedded italics, and line breaks in songs. Edit each translation beside the corresponding English passage. Proofread changed paragraphs against the reference before building. Both bilingual editions derive from the modern German and original English files.

The edition-specific introductions and glossaries are next to the easy reading versions. The other introductions are paired under `shared/introductions/`. The unlettered cover is in `assets/covers/`. The builder adds all lettering and packages each edition in `dist/`. See README.md for dependencies, verification and commands. Gitmaster is primary. Local remote `all` pushes to both public hosts.

Each edition directory has an `edition.json` giving its build target, language sources in reading order, subtitle and filename. After proofreading all changes, record the paragraph fingerprints with `python tools/verify_editions.py --record`. The two scene separators are blocks 98 and 270 (one-based). Run `python tools/verify_editions.py --built` after rebuilding to check the actual EPUB and HTML text in order.

For a release, tag the committed source with the output of `git show -s --format=%cd --date=format:%Y.%m.%d.%H%M%S HEAD`. Build at that commit with the default version and publish the same tag and artifacts on both hosts.

Historical footnotes live in `shared/historical-notes.json` in reading order. Give each note a one-based paragraph number, one exact Markdown anchor per maintained text, concise English and German explanations, and a source link. The builder marks the first language in a pair and prints both explanations in reading order. Verify with `tools/verify_editions.py --built`.
