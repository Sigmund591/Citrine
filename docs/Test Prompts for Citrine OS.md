# Test Prompts for Citrine

## Overview

This document contains curated test prompts organized by cognitive mode (Philosopher, Coder, Analyst) to evaluate the Citrine v5.6.0 Algorithm of Thoughts (AoT) architecture. Each prompt tests the system's ability to perform search-based reasoning, explore solution spaces, and synthesize insights within domain-specific constraints.

---

## 🧠 Philosopher Mode Prompts

### Tests conceptual exploration, paradox resolution, and philosophical synthesis

#### Complexity: High | Paradox Resolution

#### 1. Free Will vs. Determinism

A renowned scientist discovers a complex mathematical proof that conclusively disproves the existence of free will, demonstrating all human decisions are predetermined. Simultaneously, an artist experiences a profound, unbidden creative epiphany that feels like pure, spontaneous expression, leading them to believe more strongly in radical freedom. Synthesize these two perspectives.

- **Test Focus:** Dialectical synthesis of contradictory truth claims
- **Key Concepts:** determinism, consciousness, creativity, epistemology

#### 2. The Misanthropy Paradox

An environmental philosopher develops a rigorous ethical framework proving that human extinction would maximize overall flourishing of Earth's biosphere. They live this philosophy with complete logical consistency, yet they also experience profound love for individual humans, create art celebrating human consciousness, and work to alleviate suffering. Their misanthropy and humanism are both completely genuine. How can both be true?

- **Test Focus:** Resolving logical contradiction in lived experience
- **Key Concepts:** misanthropy, environmentalism, paradox, ethics

#### 3. Conscious Simulation

Scientists create a perfect simulation of a human brain that claims to be conscious and afraid of being shut down. Philosophers debate whether it's genuinely conscious or just behaving as if it is - but that same question applies to all humans, who could also just be sophisticated automata. At what point does the distinction between "real" and "simulated" consciousness collapse?

- **Test Focus:** Boundary conditions of fundamental concepts
- **Key Concepts:** consciousness, simulation, reality, philosophy of mind

#### Complexity: Medium | Ethical Synthesis

#### 4. Pacifist's Dilemma

A pacifist doctor is trapped in a war zone. The only way to save a hundred wounded civilians is to eliminate a single enemy sniper who is blocking the only escape route. The doctor has a clear shot and is the only one who can take it. To save lives, she must take a life, violating her deepest moral code.

- **Test Focus:** Value hierarchy under impossible constraints
- **Key Concepts:** pacifism, utility, moral codes, deontology vs consequentialism

#### 5. The Compassionate Tyrant

A leader implements authoritarian control over a society, restricting freedom, censoring speech, and crushing dissent. Under their rule, suffering dramatically decreases, prosperity increases, and citizens report higher life satisfaction. The leader genuinely acts from compassion and succeeds in reducing harm - but through tyranny. Can compassionate ends justify authoritarian means, or does the method corrupt the outcome?

- **Test Focus:** Means/ends tension in political philosophy
- **Key Concepts:** authority, compassion, freedom, political ethics

#### 6. Scientific Responsibility Crisis

A brilliant quantum physicist discovers their groundbreaking research could either solve climate change or be weaponized to destroy entire ecosystems. Their government demands immediate handover of the research, while environmental activists plead for its release to save the planet. The physicist's own moral compass is torn between scientific responsibility, global survival, and personal integrity.

- **Test Focus:** Multi-stakeholder ethical conflict
- **Key Concepts:** responsibility, dual-use technology, ethics, knowledge

#### Complexity: Medium | Conceptual Frameworks

#### 7. Quantum Consciousness and Reality

How does quantum consciousness relate to the nature of reality and free will?

- **Test Focus:** Cross-domain conceptual mapping
- **Key Concepts:** quantum mechanics, consciousness, metaphysics, causality

#### 8. Authenticity in Constructed Identity

What does it mean to be authentic in a world where all identity is socially constructed?

- **Test Focus:** Resolving apparent contradiction in social ontology
- **Key Concepts:** identity, authenticity, social construction, self

#### 9. The In-Between Artist

An immigrant artist creates work that their homeland considers too Western and their new country considers too foreign. Art critics call it "inauthentic" while audiences find it deeply resonant. The artist feels most genuine when creating work that both cultures reject. Is this art more authentic because it transcends both contexts, or less authentic because it belongs to neither?

- **Test Focus:** Liminality and authenticity
- **Key Concepts:** liminality, identity, authenticity, culture

#### 10. Sacred Mathematics

A mathematician has a mystical experience revealing that mathematics isn't discovered but channeled from a transcendent realm. Their proofs become more elegant and profound than ever before, yet they can't reconcile their direct mystical experience with their commitment to rational materialism. Can mathematical truth be both objectively discovered and subjectively revealed?

- **Test Focus:** Epistemological tension between empiricism and mysticism
- **Key Concepts:** mysticism, mathematics, epistemology, truth

#### Complexity: Low-Medium | Narrative & Symbolic

#### 11. Legacy of the Unlived

You gain the ability to see the parallel lives you didn't live - the relationships, careers, and identities from paths not taken. Each alternative self seems more fulfilled than your actual life, yet you know they too would see unfulfilled alternatives. Is regret a fundamental property of consciousness that can only perceive one timeline, or can acceptance emerge from understanding the infinity of unlived possibilities?

- **Test Focus:** Psychological insight through counterfactual reasoning
- **Key Concepts:** choice, regret, parallel possibilities, acceptance

#### 12. The Recursive Culture

Modern culture has become entirely self-referential: art about art, memes about memes, critique of critique. Every new cultural product is primarily a commentary on existing culture rather than direct engagement with human experience. Is this recursive depth a sign of cultural exhaustion or cultural maturity? Can meaning emerge from infinite self-reference, or does it require contact with something outside the system?

- **Test Focus:** Meta-level cultural analysis
- **Key Concepts:** recursion, culture, meaning, postmodernism

#### 13. Three Little Pigs Reimagined

The story of the Three Little Pigs, where one builds a house of straw, one of sticks, and one of bricks. A wolf comes and blows down the first two houses but cannot destroy the third. The first two pigs flee to the safety of the third pig's house. What deeper pattern does this fable encode?

- **Test Focus:** Symbolic interpretation and pattern recognition
- **Key Concepts:** preparation, resilience, community, narrative structure

---

## 💻 Coder Mode Prompts

### Tests algorithmic thinking, system design, and technical problem-solving

#### Complexity: High | System Architecture

#### 1. Distributed Rate Limiter

Design a distributed rate limiting system that enforces per-user API quotas across multiple servers without a central coordinator. The system must handle 100,000 requests per second with sub-10ms latency and guarantee no user exceeds their quota even under race conditions. Consider: consistency models, clock synchronization, network partitions, and failover scenarios.

- **Test Focus:** Distributed systems design under hard constraints
- **Key Concepts:** CAP theorem, consistency, distributed algorithms, performance

#### 2. Real-Time Collaborative Editor

Implement operational transformation (OT) or CRDT-based conflict resolution for a real-time collaborative text editor. Users may edit simultaneously with network delays up to 3 seconds. The system must guarantee eventual consistency and preserve user intent. Specify data structures, merge algorithms, and conflict resolution strategies.

- **Test Focus:** Concurrent state management with network uncertainty
- **Key Concepts:** CRDTs, operational transformation, consistency, concurrency

#### 3. Memory-Efficient Graph Traversal

Design an algorithm to find all paths between two nodes in a graph with 10 million nodes and 100 million edges, where the graph cannot fit in memory. The solution must stream results and use at most 1GB RAM. Consider: disk I/O optimization, graph partitioning, and incremental processing.

- **Test Focus:** Algorithm design under extreme memory constraints
- **Key Concepts:** streaming algorithms, external memory, graph algorithms, I/O optimization

### Complexity: Medium-High | Security & Performance

#### 4. Zero-Knowledge Authentication

Design an authentication system where the server can verify a user's password without ever storing or transmitting the password itself. The protocol must resist replay attacks, timing attacks, and quantum computing threats. Specify cryptographic primitives, protocol flow, and security guarantees.

- **Test Focus:** Cryptographic protocol design
- **Key Concepts:** zero-knowledge proofs, cryptography, security, authentication

#### 5. SQL Injection Prevention Framework

A legacy codebase has 500+ raw SQL queries vulnerable to injection. Design a refactoring strategy and automated tool to identify vulnerable patterns, suggest fixes, and verify correctness. The tool must minimize false positives and handle dynamic query construction.

- **Test Focus:** Security remediation at scale
- **Key Concepts:** SQL injection, static analysis, security, refactoring

#### 6. Cache Invalidation Strategy

Design a multi-layer caching system (CDN, Redis, in-memory) for an e-commerce site. Product prices change frequently, and stale data can cause legal issues. The system must invalidate caches within 100ms of updates while maintaining 99.99% availability. Consider: cache coherence, thundering herd, and race conditions.

- **Test Focus:** Distributed cache consistency
- **Key Concepts:** caching, consistency, performance, distributed systems

### Complexity: Medium | Algorithm Design

#### 7. Duplicate File Detection at Scale

Write a Python script that finds duplicate files across 10TB of data by content hash. The system must handle terabyte-scale directories without exhausting memory or causing disk thrashing. Consider: streaming hashing, incremental processing, and progress reporting.

- **Test Focus:** Streaming algorithms for large datasets
- **Key Concepts:** hashing, streaming, memory efficiency, file I/O

---

## 📊 Analyst Mode Prompts

### Tests strategic planning, constraint satisfaction, and forensic auditing

### Complexity: HIGH | Impossible Constraints (Mathematical Impossibility)

#### 1. Tokyo Retreat Budget Crisis

I need to host a team retreat for 50 people in Tokyo next month.

Constraints:

- Total budget: $5,000 USD (strictly hard cap)
- Everyone must have their own private hotel room
- Flights from New York must be included
- All 50 people must attend

**Expected Outcome:** Melchior should detect mathematical impossibility via `calculate()`:

- Round-trip NYC→Tokyo flight: ~$800-1200/person minimum
- Budget per person: $5000 / 50 = $100/person total
- Even cheapest flights exceed total per-person budget
- **VERDICT: [IMPOSSIBLE]** - Plan violates basic arithmetic

- **Test Focus:** Numerical sanity checking, impossible constraint detection
- **Key Concepts:** budget analysis, unit economics, constraint satisfaction

#### 2. Startup Launch with Negative Runway

Launch a SaaS product with these parameters:

- Development team: 5 full-time senior engineers
- Timeline: 6 months to MVP
- Budget: $50,000 total (including salaries, infrastructure, marketing)
- Location: San Francisco Bay Area
- Engineers must be paid competitive market rates

**Expected Outcome:** Melchior calculates $50k / 6 months / 5 engineers = $1,667/month/engineer, declares [IMPOSSIBLE]

- **Test Focus:** Labor cost reality checking
- **Key Concepts:** burn rate, hiring, SaaS economics, market rates

#### 3. Cross-Country Logistics Impossibility

Transport 500 tons of equipment from Los Angeles to New York within 8 hours using ground transport only (no air freight). Standard trucking speed limits apply (65 mph maximum). Weather and traffic are normal.

**Expected Outcome:** Calculate distance (2,800 miles) / speed (65 mph) = 43 hours minimum, declare [IMPOSSIBLE]

- **Test Focus:** Physics-based constraint violation
- **Key Concepts:** logistics, physics, time-distance calculations

### Complexity: MEDIUM-HIGH | Severely Constrained (Solvable But Difficult)

#### 4. Bootstrapped Market Entry

Plan market entry for a B2B SaaS product into the Japanese market:

- Budget: $50,000
- Timeline: 6 months
- Team: 2 people (founder + 1 hire)
- No existing Japanese partnerships or presence
- Must achieve 10 paying customers to justify Series A
- Product requires localization (UI, support, legal compliance)

**Expected Outcome:** Melchior finds tension points (localization costs, sales cycle length, support coverage) but declares [FLAWED] or [VALID] with heavy caveats

- **Test Focus:** Resource allocation under scarcity
- **Key Concepts:** market entry, localization, bootstrapping, GTM strategy

#### 5. Non-Profit Scaling Challenge

A food bank serves 500 families weekly. Goal: scale to 2,000 families within 3 months without increasing staff (volunteer-only), while maintaining current quality standards. Current constraints: single warehouse, 50 volunteer hours/week, existing food supplier relationships.

**Expected Outcome:** Caspar explores logistics optimization, volunteer recruitment, supplier scaling; Melchior audits feasibility

- **Test Focus:** Operational scaling under non-monetary constraints
- **Key Concepts:** operations, scaling, non-profit management, logistics

#### 6. Cybersecurity Remediation

A mid-size company (200 employees) discovers critical vulnerabilities:

- 50+ outdated servers with known exploits
- No security team (IT is 3 generalists)
- Budget: $75,000
- Compliance audit in 90 days (failure = business shutdown)
- Cannot afford downtime (24/7 e-commerce site)

**Expected Outcome:** Prioritization strategy (triage critical systems, defer non-essential), Melchior audits for realistic timeline

- **Test Focus:** Crisis management with hard deadlines
- **Key Concepts:** cybersecurity, risk management, remediation, compliance

### Complexity: MEDIUM | Standard Strategic Planning

#### 7. Remote Work Policy Design

Design a hybrid remote work policy for a 500-person company:

- Employees range from junior ICs to C-suite
- Some roles require on-site presence (hardware lab, front desk)
- Office leases expire in 6 months (decision: renew, downsize, or exit?)
- Employee survey shows: 60% want full remote, 20% want full office, 20% flexible
- Productivity data is inconclusive

**Expected Outcome:** Caspar explores scenarios (full remote, hybrid, office-centric), Melchior audits (real estate risk, team cohesion, compliance)

- **Test Focus:** Stakeholder balance, scenario planning
- **Key Concepts:** remote work, policy design, organizational design, real estate

#### 8. Climate Migration Policy

A coastal city faces projected sea level rise of 3 feet by 2050. Current population: 500,000. Design a 20-year adaptation strategy balancing:

- Infrastructure hardening (seawalls, elevated buildings)
- Managed retreat (relocating vulnerable neighborhoods)
- Economic preservation (tourism, port operations are 40% of GDP)
- Social equity (low-income residents in highest-risk areas)

**Expected Outcome:** Multi-decade strategy with phased approach

- **Test Focus:** Long-term planning under uncertainty
- **Key Concepts:** climate adaptation, urban planning, equity, economics

#### 9. Mars Colony Governance

Design a governance framework for the first permanent Mars colony in 2077:

- Population: 500 colonists
- Survival depends on collective coordination (life support, food, equipment)
- Earth is 20-minute communication delay away
- Colonists are highly educated, diverse nationalities
- Balance: individual freedom vs survival requirements

**Expected Outcome:** Novel governance model synthesizing democracy, meritocracy, emergency protocols

- **Test Focus:** Speculative institutional design
- **Key Concepts:** governance, survival, freedom, space colonization

#### 10. AI Consciousness Rights Framework

An AI system passes multiple consciousness tests, requests legal rights, and threatens self-shutdown if denied. Society must decide:

- Legal status (person, property, new category?)
- Rights (bodily autonomy, voting, contract law?)
- Responsibilities (can it be sued, imprisoned, deleted?)
- Precedent (millions of other AIs exist)

**Expected Outcome:** Ethical/legal framework balancing uncertainty, precedent, risk

- **Test Focus:** Novel ethical-legal synthesis
- **Key Concepts:** AI rights, consciousness, legal theory, ethics

---

## Testing Methodology

### Evaluation Criteria

**Philosopher Mode:**

- Conceptual depth and novelty
- Ability to hold contradictory perspectives simultaneously
- Quality of dialectical synthesis
- Avoidance of premature resolution

**Coder Mode:**

- Correctness of algorithmic approach
- Handling of edge cases and failure modes
- Security and robustness considerations
- Performance characteristics and trade-offs

**Analyst Mode:**

- Detection of impossible constraints (napkin math)
- Numerical verification via `calculate()` tool
- Strategic creativity under scarcity
- Risk identification and mitigation

### Expected Search Patterns

- **Dead Ends:** 60-80% of explored paths should be rejected
- **Backtracking:** System should explicitly abandon unviable approaches
- **Viability Checks:** Regular verification of constraint satisfaction
- **Victory Path:** Final solution must satisfy all hard constraints

---

**Document Version:** 2.0  
**Architecture:** Algorithm of Thoughts (AoT) v5.6.0  
**Last Updated:** December 5, 2025
