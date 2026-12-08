"""Map UIUC prerequisite data to the project RDF vocabulary and test portability.

This is deliberately a prerequisite-only external validation.  UIUC's public
CSV does not provide an NTU-style curriculum, credit, offering, quota, or
student-record policy, so those constraints are not invented.  The experiment
therefore tests whether the shared ``Course`` / ``courseCode`` /
``hasPrerequisiteCourse`` representation can be populated from another
curriculum and whether guidance plus validation preserve the source relation.
"""
from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import random
import sys
from urllib.parse import quote

from rdflib import Graph, Literal, Namespace, URIRef
from rdflib.namespace import RDF

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.app.services.recommendation.constants import (  # noqa: E402
    BASE_URI,
    PROP_courseCode,
    PROP_hasPrerequisiteCourse,
)

COURSE_CLASS = URIRef(BASE_URI + "Course")
UIUC = Namespace("https://example.org/personalized-learning-ontology/uiuc/")
DEFAULT_DATASET = ROOT / "uiuc-prerequisites-dataset" / "uiuc-prerequisites.csv"


def normalise(value: str) -> str:
    return " ".join(value.strip().upper().split())


def load_csv(path: Path) -> dict[str, set[str]]:
    courses: dict[str, set[str]] = {}
    with path.open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            course = normalise(row.get("Course", ""))
            if not course:
                continue
            declared = int((row.get("PrerequisiteNumber") or "0").strip() or 0)
            prerequisites = {
                normalise(row.get(str(index), ""))
                for index in range(declared)
                if normalise(row.get(str(index), ""))
            }
            courses[course] = prerequisites
    return courses


def node(code: str) -> URIRef:
    return URIRef(UIUC[quote(code, safe="")])


def map_to_rdf(courses: dict[str, set[str]]) -> Graph:
    graph = Graph()
    graph.bind("uiuc", UIUC)
    for course, prerequisites in sorted(courses.items()):
        course_node = node(course)
        graph.add((course_node, RDF.type, COURSE_CLASS))
        graph.add((course_node, PROP_courseCode, Literal(course)))
        for prerequisite in sorted(prerequisites):
            prerequisite_node = node(prerequisite)
            graph.add((prerequisite_node, RDF.type, COURSE_CLASS))
            graph.add((prerequisite_node, PROP_courseCode, Literal(prerequisite)))
            graph.add((course_node, PROP_hasPrerequisiteCourse, prerequisite_node))
    return graph


def rdf_prerequisites(graph: Graph, course: str) -> set[str]:
    return {
        normalise(str(graph.value(prerequisite, PROP_courseCode)))
        for prerequisite in graph.objects(node(course), PROP_hasPrerequisiteCourse)
        if graph.value(prerequisite, PROP_courseCode) is not None
    }


def source_sha256(path: Path) -> str:
    return "sha256:" + sha256(path.read_bytes()).hexdigest()


def make_cases(courses: dict[str, set[str]], case_count: int, seed: int) -> list[dict]:
    """Create paired valid/invalid synthetic student states from source facts."""
    candidates = sorted(course for course, prereqs in courses.items() if prereqs)
    rng = random.Random(seed)
    rng.shuffle(candidates)
    cases = []
    for course in candidates[:case_count]:
        prerequisites = sorted(courses[course])
        # The valid case has every declared prerequisite; the invalid case omits
        # one declared prerequisite.  Both are evaluated against source CSV,
        # never against a hand-written expected label.
        cases.append({"course": course, "completed": prerequisites, "expected_valid": True})
        cases.append({"course": course, "completed": prerequisites[1:], "expected_valid": False})
    return cases


def validate(source_prerequisites: set[str], completed: set[str]) -> bool:
    return source_prerequisites.issubset(completed)


def main() -> int:
    parser = argparse.ArgumentParser(description="UIUC prerequisite portability experiment")
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--cases", type=int, default=100, help="Number of source courses; two paired states are generated per course.")
    parser.add_argument("--seed", type=int, default=20261031)
    args = parser.parse_args()
    if args.cases <= 0:
        parser.error("--cases must be positive")
    dataset = args.dataset.resolve()
    if not dataset.is_file():
        parser.error(f"Dataset not found: {dataset}")

    courses = load_csv(dataset)
    graph = map_to_rdf(courses)
    mapped_relations = sum(len(values) for values in courses.values())
    mapping_mismatches = [course for course, prerequisites in courses.items() if rdf_prerequisites(graph, course) != prerequisites]
    cases = make_cases(courses, min(args.cases, sum(bool(value) for value in courses.values())), args.seed)

    outcomes = []
    for case in cases:
        course = case["course"]
        source_prereqs = courses[course]
        mapped_prereqs = rdf_prerequisites(graph, course)
        completed = set(case["completed"])
        expected = validate(source_prereqs, completed)
        actual = validate(mapped_prereqs, completed)
        outcomes.append({
            "course": course,
            "completed_courses": sorted(completed),
            "expected_valid_from_csv": expected,
            "validator_valid_from_rdf": actual,
            "missing_prerequisites": sorted(mapped_prereqs - completed),
        })

    true_positive = sum(row["expected_valid_from_csv"] and row["validator_valid_from_rdf"] for row in outcomes)
    true_negative = sum(not row["expected_valid_from_csv"] and not row["validator_valid_from_rdf"] for row in outcomes)
    agreement = sum(row["expected_valid_from_csv"] == row["validator_valid_from_rdf"] for row in outcomes)
    run_dir = ROOT / "artifacts" / "uiuc_external_validation" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir.mkdir(parents=True, exist_ok=False)
    graph.serialize(run_dir / "uiuc_prerequisites_mapped.ttl", format="turtle", encoding="utf-8")
    summary = {
        "protocol": "uiuc-prerequisite-portability-v1",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "dataset": {"path": str(dataset.relative_to(ROOT)) if dataset.is_relative_to(ROOT) else str(dataset), "sha256": source_sha256(dataset)},
        "mapping": {
            "source_course_rows": len(courses), "source_prerequisite_relations": mapped_relations,
            "rdf_course_nodes": len(set(graph.subjects(RDF.type, COURSE_CLASS))),
            "rdf_prerequisite_relations": len(set(graph.triples((None, PROP_hasPrerequisiteCourse, None))),),
            "course_relation_mismatches": len(mapping_mismatches),
            "vocabulary": {"Course": str(COURSE_CLASS), "courseCode": str(PROP_courseCode), "hasPrerequisiteCourse": str(PROP_hasPrerequisiteCourse)},
        },
        "synthetic_student_states": {"source_courses_sampled": len(cases) // 2, "paired_states": len(cases), "seed": args.seed},
        "validator_against_csv": {
            "agreement": agreement, "total": len(outcomes), "agreement_rate": agreement / len(outcomes) if outcomes else None,
            "true_positive": true_positive, "true_negative": true_negative,
        },
        "limitations": [
            "This is a prerequisite-only portability experiment; it does not model UIUC credit, offering, curriculum, quota, or calendar policies.",
            "The CSV treats 'choose one of' alternatives as multiple prerequisites; results inherit that source representation.",
            "CSV is the transport/evaluation reference, not an independent institutional-policy audit.",
        ],
    }
    (run_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    (run_dir / "cases.json").write_text(json.dumps(outcomes, ensure_ascii=False, indent=2), encoding="utf-8")
    report = f"""# UIUC prerequisite portability experiment

- Dataset courses: **{len(courses):,}**
- Source prerequisite relations: **{mapped_relations:,}**
- RDF relation mismatches: **{len(mapping_mismatches)}**
- Synthetic paired student states: **{len(cases)}**
- Validator agreement against source CSV: **{agreement}/{len(outcomes)} ({agreement / len(outcomes):.2%})**
- Valid-state acceptance: **{true_positive}/{len(cases) // 2}**
- Invalid-state rejection: **{true_negative}/{len(cases) // 2}**

The mapping uses the project's `Course`, `courseCode`, and `hasPrerequisiteCourse` vocabulary. This is a prerequisite-only portability result, not a validation of UIUC or NTU institutional policy.
"""
    (run_dir / "REPORT.md").write_text(report, encoding="utf-8")
    print(run_dir.relative_to(ROOT))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
