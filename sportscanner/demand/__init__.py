"""Slot demand forecast: how likely a court slot is to sell out.

`refresh` builds the model nightly from `slot_history` into
`slot_demand_profile`; `serve` reads those profiles at request time. See
docs/demand-forecast.md.
"""
