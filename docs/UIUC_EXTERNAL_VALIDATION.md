# UIUC external validation protocol

This experiment tests prerequisite portability only. The input is the public University of Illinois prerequisites CSV, whose own documentation records one course per row and its listed prerequisites. The mapper uses the existing project RDF vocabulary: `Course`, `courseCode`, and `hasPrerequisiteCourse`.

It does not infer a UIUC curriculum, credit value, semester offering, quota, academic calendar, or student policy. Those fields are absent from the input and must not be fabricated just to exercise NTU-specific rules.

Run from the repository root:

```powershell
.\.venv\Scripts\python.exe experiments\run_uiuc_external_validation.py
```

The runner writes a mapped RDF graph, paired synthetic student states, raw decisions, a JSON summary, and `REPORT.md` under `artifacts/uiuc_external_validation/`. It verifies both (1) relation-preserving CSV-to-RDF mapping and (2) agreement between RDF prerequisite validation and the CSV relation for paired valid/invalid synthetic states.

This is a portability experiment, not an independent audit of University of Illinois policy and not evidence about NTU policy.
