# Demo kit

Everything for recording the two CSCI E-90 videos, in the order you use it.

| File | What |
|---|---|
| `preflight.sh` | Run first. Checks the seven stacks, prints the site URL, checks Knowledge Base ingestion, runs the live scenario gate; `--reset` resets the demo state, `--refresh-front-page` refreshes the front page. Reads `.env` and `.demo-password` without printing them |
| `cheat-sheet.md` | One page for the second screen: every chat prompt in order with the expected decision, the demo ids, the AWS console tabs to pre-open, and the screenshot list |
| `cheat-sheet-summary.md` | One page for the 2–3 minute class summary: the 2:30 timeline with clock marks, prompts, expected decisions and the lines to say, the ids, and what to do if the take slips |
| `demo-walkthrough.md` | The full script: pre-flight, assets, the 8+ minute presentation with timings and what to say (including the two AWS console tours), the 2–3 minute summary script, recording notes |
| `knowledge-base/grading_guide.md` | A copy of the grading guide that the Knowledge Base indexes (`src/pokemanager/grading/grading_guide.md`), to open on camera when the Knowledge Base comes up |
| `photos/` | Scene 1 uploads: the three 30th Celebration Pikachu phone photos (`30th-033/035/038-front.jpg`), `back.jpg` (one back serves all), and three TCGdex scans as fallback |

The graded write-up is `docs/final-project-document_Al_Pacheco.md`; `scripts/build_docs.py` renders it and the two demo documents to
PDF next to each markdown file (`docs/final-project-document_Al_Pacheco.pdf`, `demo/*.pdf`), and
`scripts/package_submission.sh` makes the submission zip in `build/`.
