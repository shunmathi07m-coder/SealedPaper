"""Regenerate the sample question bank and blueprints."""
import json
from pathlib import Path

folder = Path(__file__).resolve().parents[1] / "samples"
questions: list[dict] = []
LEVELS = ["easy", "medium", "hard"]


def add(kind, topic, index, text, answer, options=()):
    record = {"question_type": kind, "question_text": text, "topic": topic,
              "difficulty": LEVELS[index % 3], "correct_answer": answer, "tags": [topic.lower()],
              "marks": {"mcq": "1", "true_false": "1", "multiple_select": "3",
                        "short_answer": "3", "descriptive": "5"}[kind]}
    if options:
        record["options"] = [{"key": "ABCD"[i], "text": str(o)} for i, o in enumerate(options)]
    questions.append(record)


def choices(right, others, index):
    values = list(others[:3])
    values.insert(index % 4, right)
    return values, ["ABCD"[index % 4]]


PORTS = [("FTP control", 21), ("SSH", 22), ("Telnet", 23), ("SMTP", 25), ("DNS", 53),
         ("TFTP", 69), ("HTTP", 80), ("POP3", 110), ("NTP", 123), ("IMAP", 143),
         ("SNMP", 161), ("BGP", 179), ("LDAP", 389), ("HTTPS", 443), ("SMTPS", 465),
         ("Syslog", 514), ("LDAPS", 636), ("IMAPS", 993), ("POP3S", 995), ("RDP", 3389),
         ("MySQL", 3306), ("PostgreSQL", 5432), ("SIP", 5060), ("Redis", 6379)]
for i, (name, port) in enumerate(PORTS):
    others = [p for _, p in PORTS[i + 1:] + PORTS[:i]]
    options, answer = choices(port, others, i)
    add("mcq", "Ports", i, f"What is the default port for {name}?", answer, options)
    add("true_false", "Ports", i, f"The default port for {name} is {port if i % 2 else others[0]}.",
        bool(i % 2))
    add("short_answer", "Ports", i, f"State the default port number used by {name}.", [str(port)])

for i, prefix in enumerate(range(8, 30)):
    hosts = 2 ** (32 - prefix) - 2
    options, answer = choices(hosts, [hosts + 2, hosts + 1, hosts // 2 - 1], i)
    add("mcq", "Subnetting", i, f"How many usable IPv4 host addresses does a /{prefix} network have?",
        answer, options)
    mask = (0xFFFFFFFF << (32 - prefix)) & 0xFFFFFFFF
    dotted = ".".join(str((mask >> s) & 255) for s in (24, 16, 8, 0))
    add("short_answer", "Subnetting", i, f"Write the dotted-decimal subnet mask for /{prefix}.",
        [dotted])
    add("true_false", "Subnetting", i,
        f"A /{prefix} IPv4 prefix leaves {32 - prefix + (i % 2)} host bits.", not i % 2)

TRANSPORT = ["TCP", "UDP", "SCTP"]
OTHER = ["IP", "ARP", "ICMP", "Ethernet", "PPP", "IGMP"]
pairs = [(a, b) for a in TRANSPORT for b in TRANSPORT if a < b]
for i in range(12):
    a, b = pairs[i % 3]
    x, y = OTHER[i % 6], OTHER[(i + 1 + i // 6) % 6]
    add("multiple_select", "Protocols", i,
        f"Select the transport-layer protocols: {a}, {x}, {b}, {y}.", ["A", "C"], [a, x, b, y])

CONCEPTS = [("Ports", "port multiplexing"), ("Ports", "the role of well-known ports"),
            ("Ports", "how NAT uses port numbers"), ("Subnetting", "CIDR"),
            ("Subnetting", "variable length subnet masking"), ("Subnetting", "route aggregation"),
            ("Protocols", "the TCP three-way handshake"), ("Protocols", "TCP congestion control"),
            ("Protocols", "how ARP resolves an address"), ("Protocols", "DNS resolution"),
            ("Protocols", "differences between TCP and UDP"), ("Protocols", "IP fragmentation")]
for i, (topic, concept) in enumerate(CONCEPTS):
    add("descriptive", topic, i, f"Explain {concept}, with a suitable example.", None)

bank = {"bank": {"name": "Computer Networks", "subject": "Computer Networks",
                 "exam_category": "Semester", "academic_level": "Undergraduate"},
        "questions": questions}
(folder / "question_bank.json").write_text(json.dumps(bank, indent=1), encoding="utf-8")


def section(name, count, marks, types, negative="0"):
    return {"name": name, "question_count": count, "marks_per_question": marks,
            "question_types": types, "negative_marks": negative}


base = {"exam_id": 1, "question_bank_id": 1, "subject": "Computer Networks"}
full = {**base, "name": "Computer Networks - End Semester", "duration_minutes": 180,
        "total_marks": "100", "total_questions": 50,
        "sections": [section("Part A", 30, "1", ["mcq", "true_false"], "0.25"),
                     section("Part B", 15, "3", ["short_answer", "multiple_select"]),
                     section("Part C", 5, "5", ["descriptive"])],
        "difficulty_distribution": {"easy": 40, "medium": 40, "hard": 20},
        "topic_distribution": {"ports": 40, "subnetting": 40, "protocols": 20}}
quiz = {**base, "name": "Computer Networks - Quiz", "duration_minutes": 15,
        "total_marks": "10", "total_questions": 10,
        "sections": [section("MCQ", 10, "1", ["mcq"])],
        "difficulty_distribution": {"easy": 50, "medium": 30, "hard": 20}}
(folder / "blueprint_end_semester.json").write_text(json.dumps(full, indent=2), "utf-8")
(folder / "blueprint_quiz.json").write_text(json.dumps(quiz, indent=2), "utf-8")
print(len(questions), "questions")
