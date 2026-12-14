# Interpretation benchmark: Korean concept words

Data: `eval_interpret.json` (English in `tasks/lang/en`, Korean here), read by `deploy/pc_tools/tasks/eval_interpret.py`.
`PERSON` and `VEHICLE` are the union of the two lists; a judging rule accepts a concept from either language.

## PERSON

`사람` (person) · `인물` (person, figure) · `보행자` (pedestrian); English: person · people · pedestrian.

## VEHICLE

`차` (car) · `차량` (vehicle) · `자동차` (automobile) · `승용차` (passenger car); English: vehicle · car · cars.
