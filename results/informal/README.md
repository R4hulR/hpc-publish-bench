# Informal run, excluded from all results

A model session was started inside this repository by mistake on 2026-12-22. It could see the
README and the filenames of the reference solutions, so it was not blind.

Its unmodified submission passes the official grader (reward 1). This is a diagnostic only. It
says nothing reliable about blind performance and must not be counted for or against any model.

The session found a real bug: public schedules raised `ValueError` when a valid solution ended
before the schedule did. Tokens for an attempt that has ended are now skipped.
