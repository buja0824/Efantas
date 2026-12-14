"""Common task execution package.

The single source of the data formats is contracts/v0/*.schema.json. This package loads and checks those Schemas,
and handles the semantic checks beyond format checks (references · graph · readiness) and execution. It does not duplicate the spec as Python data types.

  contract  — Schema loading · validation, snapshot bytes · hashes
  logic     — three-valued logic (true/false/unknown)
  blocks    — the list of BlockSpecs this runner actually implements
  device    — devices · detectors · model cards · license basis of this PC (local runtime)
  planner   — TaskSpec semantic checks → PlanSpec · readiness
  store     — file storage for inputs · tasks · plans · runs · evidence
  worker    — the GPU worker process (runs one plan and reports as line-based JSON)
  service   — the service shared by HTTP (/api/v1) · MCP (duplicate command prevention · stop · restart recovery)
"""
