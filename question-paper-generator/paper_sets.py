"""Question ranges and balanced assignment of saved examination sets."""
import random
import re


def topics_by_question(groups, question_count):
    topics = {}
    for row, (numbers, topic) in enumerate(groups, 1):
        numbers, topic = numbers.strip(), topic.strip()
        if not numbers and not topic:
            continue
        if not topic:
            raise ValueError(f"Enter a topic for group {row}.")
        if numbers.startswith("[") and numbers.endswith("]"):
            numbers = numbers[1:-1]
        for part in numbers.split(","):
            match = re.fullmatch(r"\s*([0-9]+)(?:\s*-\s*([0-9]+))?\s*", part)
            if not match:
                raise ValueError(f"Group {row}: enter numbers or ranges, such as [1-4,9,10].")
            first, last = int(match[1]), int(match[2] or match[1])
            if not 1 <= first <= last <= question_count:
                raise ValueError(f"Group {row}: question numbers must be within 1–{question_count}.")
            for number in range(first, last + 1):
                if number in topics:
                    raise ValueError(f"Question {number} has more than one topic group.")
                topics[number] = topic
    missing = [str(number) for number in range(1, question_count + 1) if number not in topics]
    if missing:
        raise ValueError(f"Add topics for questions {', '.join(missing)}.")
    return [topics[number] for number in range(1, question_count + 1)]


def assign_set_ids(student_ids, set_ids, previous):
    """Cycle sets in ASCII order initially. Keep saved placements on later runs."""
    roster = sorted(student_ids, key=lambda student_id: student_id.encode("ascii"))
    if not previous:
        return {student_id: set_ids[index % len(set_ids)] for index, student_id in enumerate(roster)}

    result = {student_id: previous[student_id] for student_id in roster
              if previous.get(student_id) in set_ids}
    counts = {set_id: sum(value == set_id for value in result.values()) for set_id in set_ids}
    for index, student_id in enumerate(roster):
        if student_id in result:
            continue
        neighbors = {result.get(roster[i]) for i in (index - 1, index + 1) if 0 <= i < len(roster)}
        choices = [set_id for set_id in set_ids if set_id not in neighbors] or set_ids
        smallest = min(counts[set_id] for set_id in choices)
        selected = random.choice([set_id for set_id in choices if counts[set_id] == smallest])
        result[student_id] = selected
        counts[selected] += 1
    return result
