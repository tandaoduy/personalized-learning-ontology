from .common import conclusion


def evaluate(plan, code, knowledge, fact):
    if knowledge.target_semester_type is None:
        raise ValueError("TARGET_SEMESTER_TYPE_MISSING")
    offering = (getattr(knowledge, "course_offering_types", None) or {}).get(code)
    open_type, derived_from = fact.open_semester_type, None
    if offering is not None:
        # Kỳ mở theo khung CTĐT của sinh viên (và luật học lại), không theo openSemesterType của CTĐT khác.
        open_type = 3 if set(offering) >= {1, 2} else (offering[0] if offering else None)
        derived_from = {"program_id": knowledge.program_id, "offering_types": list(offering),
                        "sources": list((knowledge.course_offering_sources or {}).get(code, ())),
                        "ontology_open_semester_type": fact.open_semester_type}
        passed = knowledge.target_semester_type in offering
    else:
        if open_type is None:
            raise ValueError("SEMESTER_OFFERING_MISSING")
        passed = open_type in (3, 12, knowledge.target_semester_type)
    return conclusion(plan, code, "semester_offering", passed,
        "Offered in target semester" if passed else "SEMESTER_OFFERING_MISMATCH",
        {"target_term_id": knowledge.target_term_id, "target_semester_type": knowledge.target_semester_type,
         "open_semester_type": open_type, "derived_from": derived_from, "offerings_ref": knowledge.offerings_ref,
         "snapshot_id": knowledge.snapshot_id}, fact)
