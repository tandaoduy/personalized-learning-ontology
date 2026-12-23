"""Extracted existing behavior; operates on RecommendationEngine shared context."""

import random
from typing import Dict, List, Set, Optional, Tuple
from backend.app.models.student import StudentProfile
from backend.app.models.recommendation import RecommendedCourse, BeamSearchState, ExcludedCourse
from .plain_reasons import default_course_fmt, exclusion_sentence
from .constants import (
    ELECTIVE_QUOTA_KEYS,
)


class CandidateGenerationMixin:
    """Internal extraction boundary, not an independent Agent capability."""

    def _random_select_electives(
        self,
        courses: List[RecommendedCourse],
        _remaining_quotas: Dict[str, int],
        _study_goal: str,
        rng: random.Random,
        seed_offset: int = 0,
    ) -> List[RecommendedCourse]:
        """Giữ ứng viên cho beam search và thêm nhiễu khi có ``seed_offset``."""
        candidates = list(courses)

        if seed_offset != 0:
            for c in candidates:
                if c.total_priority_score < 10000:
                    noise = rng.randint(0, 5000)
                    c.total_priority_score += noise
                    c.heuristic_score += noise

        rng.shuffle(candidates)
        candidates.sort(key=lambda x: (
            -x.total_priority_score,
            not x.is_retake,
            -x.heuristic_score,
        ))
        return candidates

    def _beam_search_optimize(
        self,
        _student: StudentProfile,
        candidates: List[RecommendedCourse],
        completed_counts: Dict[str, int],
        study_goal: str,
        rng: random.Random,
        passed_courses: Set[str],
        max_credits: float | None = None,
    ) -> Tuple[List[RecommendedCourse], List[ExcludedCourse]]:
        """Tìm kiếm chùm thật sự, có kiểm tra song hành, quota và tín chỉ."""
        # A planning request may ask for a lower load than the institutional
        # maximum.  This is a generation constraint for that request only;
        # it never mutates the shared engine policy.
        effective_max_credits = (
            min(self.max_credits, max_credits)
            if max_credits is not None
            else self.max_credits
        )

        excluded: Dict[Tuple[str, str], ExcludedCourse] = {}
        eligible_codes = {c.code for c in candidates}
        course_index = {c.code: c for c in candidates}

        def resolve_coreq_bundle(code_: str) -> Optional[Set[str]]:
            bundle = set()
            stack = [code_]
            while stack:
                ccc = stack.pop()
                if ccc in bundle:
                    continue
                bundle.add(ccc)
                coreqs = (self._effective_coreqs(ccc, program) if program
                          else self.course_data.get(ccc, {}).get('corequisites', []))
                for co in coreqs:
                    if co in passed_courses:
                        continue
                    if co not in eligible_codes:
                        return None
                    if co not in bundle:
                        stack.append(co)
            return bundle

        course_fmt = default_course_fmt(self.course_data)

        def remember_excluded(course_: RecommendedCourse, rule: str, _legacy_reason: str, detail: Optional[Dict] = None):
            key = (course_.code, rule)
            if key in excluded:
                return
            detail = dict(detail or {})
            excluded[key] = ExcludedCourse(
                code=course_.code,
                name=course_.name,
                credits=course_.credits,
                recommended_semester=course_.recommended_semester,
                reasons=[exclusion_sentence(rule, detail, course=course_fmt)],
                failed_rules=[rule],
                detail=detail,
                stage="beam_search",
                is_specialization_course=bool(
                    self.course_data.get(course_.code, {}).get('specializations')
                ),
            )

        program = self._program_for_profile(_student) if hasattr(self, "_program_for_profile") else None
        program_courses = program["courses"] if program else {}
        group_remaining = self._program_group_remaining(program, passed_courses) if program else {}

        def quota_fill_score(counts: Dict[str, int]) -> int:
            score = 0
            for gid, group_left in group_remaining.items():
                score += min(counts.get("group:" + gid, 0), group_left)
            for cat in ELECTIVE_QUOTA_KEYS:
                remaining_quota = max(
                    0,
                    self.elective_quotas.get(cat, 0) - completed_counts.get(cat, 0),
                )
                score += min(counts.get(cat, 0), remaining_quota)
            return score

        def state_key(state: BeamSearchState) -> Tuple[float, int, int, float]:
            return (
                state.priority_score,
                quota_fill_score(state.elective_counts),
                state.credit,
                state.tie_break_random,
            )

        initial_state = BeamSearchState(tie_break_random=rng.random())
        beam = [initial_state]
        best_state = initial_state
        max_iterations = len(candidates)

        for _ in range(max_iterations):
            new_states: List[BeamSearchState] = []

            for state in beam:
                for course in candidates:
                    if course.code in state.selected_codes:
                        continue

                    bundle_codes = resolve_coreq_bundle(course.code)
                    if bundle_codes is None:
                        remember_excluded(
                            course,
                            "corequisite",
                            "thiếu học phần song hành trong tập học phần đủ điều kiện",
                            {"corequisites": [
                                co for co in (self._effective_coreqs(course.code, program) if program
                                              else self.course_data.get(course.code, {}).get('corequisites', []))
                                if co not in passed_courses and co not in eligible_codes]},
                        )
                        continue

                    if bundle_codes & state.selected_codes:
                        continue

                    bundle_courses = [course_index[bc] for bc in bundle_codes]
                    bundle_credit = sum(c.credits for c in bundle_courses)
                    if state.credit + bundle_credit > effective_max_credits:
                        remember_excluded(
                            course,
                            "max_credits",
                            "thêm học phần/bundle sẽ vượt giới hạn "
                            f"{effective_max_credits} tín chỉ (mục tiêu: {study_goal})",
                            {"max_credits": effective_max_credits},
                        )
                        continue

                    next_elective_counts = dict(state.elective_counts)
                    quota_ok = True
                    for bc in bundle_codes:
                        entry = program_courses.get(bc)
                        if entry is not None:
                            # Nhóm tự chọn của CTĐT (X tín chỉ hoặc X học phần): chỉ thêm học phần khi nhóm còn thiếu.
                            gid = entry["group"]
                            if gid:
                                key = "group:" + gid
                                if next_elective_counts.get(key, 0) >= group_remaining.get(gid, 0):
                                    quota_ok = False
                                    break
                                next_elective_counts[key] = (
                                    next_elective_counts.get(key, 0)
                                    + self._group_weight(program["groups"][gid], bc)
                                )
                            continue
                        cat = self.course_data.get(bc, {}).get('elective_category')
                        if cat in ELECTIVE_QUOTA_KEYS:
                            next_elective_counts[cat] = (
                                next_elective_counts.get(cat, 0) + 1
                            )
                            remaining_quota = max(
                                0,
                                self.elective_quotas.get(cat, 0)
                                - completed_counts.get(cat, 0),
                            )
                            if next_elective_counts[cat] > remaining_quota:
                                quota_ok = False
                                break

                    if not quota_ok:
                        remember_excluded(
                            course,
                            "elective_quota",
                            "Nhóm học phần tự chọn đã hoàn thành.",
                        )
                        continue

                    next_courses = list(state.selected_courses)
                    for bc in sorted(bundle_codes):
                        if bc not in state.selected_codes:
                            next_courses.append(course_index[bc])

                    new_states.append(
                        BeamSearchState(
                            selected_codes=set(state.selected_codes) | set(bundle_codes),
                            selected_courses=next_courses,
                            credit=state.credit + bundle_credit,
                            priority_score=(
                                state.priority_score
                                + sum(c.total_priority_score for c in bundle_courses)
                            ),
                            elective_counts=next_elective_counts,
                            tie_break_random=rng.random(),
                        )
                    )

            if not new_states:
                break

            beam = sorted(beam + new_states, key=state_key, reverse=True)[
                :self.beam_width
            ]
            if state_key(beam[0]) > state_key(best_state):
                best_state = beam[0]

        selected = sorted(
            best_state.selected_courses,
            key=lambda c: (-c.total_priority_score, c.code),
        )
        selected_codes = {course.code for course in selected}
        final_excluded = [
            item for item in excluded.values()
            if item.code not in selected_codes
        ]
        return selected, final_excluded
