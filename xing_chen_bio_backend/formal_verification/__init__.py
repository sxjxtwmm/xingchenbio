"""Formal verification suite for XingChenBio ERP core invariants.

Combines:
1. Direct-to-code exhaustive bounded BFS state-space model checking over real
   Flask + SQLAlchemy services (zero hand-model drift; shortest counterexamples).
2. Exhaustive combinatorial input verification over FEFO allocation and
   return-disposition split rounding.

Run all checks:
    cd xing_chen_bio_backend && python3 -m formal_verification.run_all
    cd xing_chen_bio_backend && python3 -m pytest -q formal_verification/
"""
