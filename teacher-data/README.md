# Private teacher data

Keep this folder on the teacher computer and out of the student-side copy. Each use of **Assign Unique Papers & Save Accounts** creates a separate run folder under `sessions/`. Each run folder contains its own `students.json`, `papers/`, `submissions/`, `secureexam.db`, and `session.json` metadata. The teacher app loads the latest run folder when it starts and refreshes the submission list from that run's database.

Older run folders remain available for records. A new run uses a new database, so a student's submission in an earlier run does not mark them as submitted in the new run.

PDF files remain plaintext on the teacher's disk and are encrypted with a fresh per-connection AES-128-GCM key before being sent over the LAN.
