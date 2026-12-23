"""Synthetic data for examples, tests and the development server. Not real exam content."""


def sample_bank() -> dict:
    topics, levels = ("algebra", "geometry"), ("easy", "hard")
    return {"question_bank_id": "QB-DEMO", "version": "1", "questions": [
        {"question_id": f"Q{n:03d}", "topic": topics[n % 2], "difficulty": levels[(n // 2) % 2],
         "marks": 2, "text": f"Synthetic placeholder question {n}"} for n in range(1, 41)]}


def sample_blueprint() -> dict:
    return {"blueprint_id": "BP-DEMO", "version": "1", "exam_id": "EXAM-DEMO", "sections": [
        {"section_id": "A", "count": 4, "filters": {"topic": "algebra", "difficulty": "easy"}},
        {"section_id": "B", "count": 3, "filters": {"topic": "geometry"}},
        {"section_id": "C", "count": 2, "filters": {"difficulty": "hard"}}]}
