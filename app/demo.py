"""Offline scripted agents. Only the built-in observation comes from actual execution."""
PRIME_TITLE = "Prime gap patterns"
PRIME_QUESTION = "How do gaps between consecutive primes behave as the search range grows?"
DIRECTIONS = [
    ("Gap distribution", "Measure the frequency of consecutive gaps across finite prime ranges."),
    ("Modular constraints", "Derive parity and residue constraints on pairs of consecutive primes."),
    ("Counterexample search", "Test whether successive gaps increase monotonically."),
    ("Literature mapping", "Identify verifiable search terms for work on prime gaps and sieve methods."),
    ("Record gaps", "Locate record gaps and document endpoints as the search bound increases."),
    ("Normalized gaps", "Compare gap sizes relative to the logarithm of the lower endpoint."),
    ("Twin prime patterns", "Track occurrences of gap two over finite intervals."),
    ("Sieve cross-check", "Assess how an independent primality test could replicate sieve outputs."),
    ("Boundary effects", "Separate sample endpoint effects from changes in the observed distribution."),
    ("Proof strategies", "Compare elementary divisibility arguments with open asymptotic questions."),
]
GENERAL = [
    ("Small cases", "Enumerate simple examples and record expected outcomes."),
    ("Structural invariants", "Look for quantities that stay invariant under valid transformations."),
    ("Counterexample search", "Challenge the statement at edge cases and degenerate inputs."),
    ("Relevant results", "Identify keywords and known definitions for a literature search."),
    ("Equivalent statements", "Reformulate the question in equivalent terms under explicit assumptions."),
    ("Symbolic approach", "Attempt a symbolic derivation and list any unsupported steps."),
    ("Computational approach", "Define a bounded grid suitable for computational checking."),
    ("Special cases", "Find restrictions that make the problem tractable."),
    ("Independent verification", "Design a method to replicate reasoning or arithmetic."),
    ("Alternative conjecture", "Propose a narrower, falsifiable version of the main claim."),
]


def plan(project):
    selected = DIRECTIONS if project["example"] == "primes" else GENERAL
    return [{"name": name, "objective": objective} for name, objective in selected[:project["config"]["lanes"]]]


def output(project, lane, role, number, evidence):
    objective = lane["objective"]
    data = evidence.get("observation", {})
    is_prime = project["example"] == "primes"
    name = lane["name"]
    if role == "hypothesis":
        hypothesis = ("The observed gap distribution changes with the sampling bound." if name == "Gap distribution" else
                      "Consecutive prime gaps form a nondecreasing sequence." if name == "Counterexample search" else
                      "Consecutive primes above 2 have an even difference." if name == "Modular constraints" else objective)
        return {"finding": hypothesis, "assumptions": ["Consecutive primes are ordered by magnitude."] if is_prime else
                ["State the domain and the hypotheses before counting cases."],
                "motivation": objective, "implications": "A successful check narrows the next research question.",
                "validation": "Compare against edge cases and independent checks.", "limitations": "Finite cases have limited scope."}
    if role in {"reasoning", "proof"} and is_prime and name == "Modular constraints":
        return {"finding": "If consecutive primes p < q satisfy p > 2, then q − p is even.",
                "methods": ["Every prime greater than 2 is odd.", "Write p = 2a+1 and q = 2b+1.",
                            "Subtract to obtain q − p = 2(b−a)."],
                "assumptions": ["p and q are prime", "p > 2"], "open_questions": ["Which even gaps recur?"]}
    if role == "counterexample" and is_prime and data:
        a, b, c = data["first_decrease"]
        return {"finding": f"The consecutive primes {a}, {b}, {c} produce gaps {b-a} then {c-b}.",
                "evidence": [f"{b-a} > {c-b} contradicts a nondecreasing gap conjecture."],
                "verification": "contradicted"} if name == "Counterexample search" else {
                "finding": "The pair (2, 3) tests the boundary of the even-gap statement.",
                "evidence": ["2 ≤ p ≤ 3 is the only initial pair to inspect for parity."]}
    if role == "simulation" and is_prime and data:
        return {"finding": f"The sieve found {data['pairs']:,} adjacent pairs at the bound {data['limit']:,}.",
                "methods": ["Sieve of Eratosthenes", "Adjacent differences"], "evidence": [f"Maximum gap {data['max_gap']}."],
                "verification": "supported", "limitations": "The calculation describes a finite sample."}
    if role == "coding":
        return {"finding": "Use the bundled Python sieve. Exact source and parameters are attached to the experiment." if data
                else "Define explicit input bounds and expected outputs before generating a reproducible experiment.",
                "methods": ["Retain the input, source digest, and logs."]}
    if role == "literature":
        return {"finding": "Demo literature search is offline.",
                "queries": ["consecutive prime gaps", "素数间隔", "промежутки между простыми числами"] if is_prime else
                [project["question"][:100]], "references": []}
    if role in {"verification", "critique"}:
        return {"finding": "The parity derivation follows from the oddness of primes above 2." if is_prime and name == "Modular constraints"
                else "Check sample boundaries and any extrapolation beyond the finite search.",
                "criteria": {"logical_consistency": "Scope and assumptions require human inspection.",
                             "reproducibility": "Consult the linked experiment when available.",
                             "counterexample_resistance": "Consult the boundary and counterexample tasks."},
                "requests": ["State the exact domain of the claim and test its smallest admissible cases."],
                "verification": "unresolved"}
    if role == "synthesis":
        return {"finding": ("The finite counterexample resolves the monotonicity claim." if data and name == "Counterexample search"
                            else "Preserve the finite evidence and prioritize a clearly stated follow-up."),
                "evidence": ["See completed agent records and experiment logs."],
                "open_questions": ["Which observations persist at higher bounds?"],
                "recommendation": "terminate" if data and name == "Counterexample search" else "continue"}
    return {"finding": "Clarify the domain and test a minimal representative case.",
            "methods": [objective], "open_questions": ["Which assumptions are necessary?"],
            "next_action": "Ask an independent role to review the stated assumptions."}

