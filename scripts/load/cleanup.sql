-- Remove synthetic load-test rows (admission numbers LOADTEST-*) and load-test notices.
DELETE FROM student WHERE admission_no LIKE 'LOADTEST-%';
DELETE FROM notice WHERE title LIKE 'Load test notice %';
