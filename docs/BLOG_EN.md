# Let Language Models Interpret the World—and Programs Decide How It Evolves: Building a White-Box “Principle Machine”

If a physical law is already written clearly in a textbook, do we still need a model to infer it again from data?

That question led me to build **Principle Machine**: a program-governed world-simulation prototype in which explicit laws advance state while a language model participates in semantic interpretation.

I call it a “principle machine” not because it possesses universal truths, but because, within the domains it can handle, dynamics are defined directly by selected principles. A principle must be executable, must survive applicability checks, and must be accountable for the state changes it produces.

The goal is not to replace every world model with a few dozen formulas, nor to give a conventional physics engine a new name. The prototype tests a particular boundary:

> A language model may interpret and explain the world, but whether a law applies, how a value is computed, and whether world state may change should be decided by inspectable, executable, and replayable programs.

The code, paper, and experiment artifacts are public:

- GitHub: <https://github.com/mmmkwol/principle-machine>
- Paper: <https://doi.org/10.5281/zenodo.21622085>
- Software archive: <https://doi.org/10.5281/zenodo.21623899>

## Start with a projectile

Consider this request:

> Launch a ball horizontally to the right at 10 m/s from a height of 5 m, ignore air resistance, and continue the simulation until it reaches the ground.

Principle Machine does not hand the sentence to an LLM and ask it to “calculate the answer.” The LLM first translates the request into one or more structured candidates. The program then checks objects, units, inputs, preconditions, applicability domains, and the formal intermediate representation (IR) before creating an isolated simulation session.

The program localizes ground contact at `t = 1.01015 s` and `x = 10.1015 m`. Immediately before contact, the ball’s speed is `14.0712 m/s`. A terminal `ground_contact` event then sets the post-event velocity to zero. The discontinuity at the end of the velocity curve is not a plotting artifact; it is an explicitly recorded discrete transition.

![White-box projectile execution in the Principle Machine desktop UI](https://github.com/mmmkwol/principle-machine/raw/main/docs/assets/readme/white-box-execution.png)

The calculation panel is not an explanation written after the fact. It is a view of the program’s actual execution record: which laws were active, where parameters came from, how many integration steps were taken, how the event was localized, how state changed across the event, and when a result was committed to persistent state.

![3D observation-layer animation driven by the projectile trace](https://github.com/mmmkwol/principle-machine/raw/main/docs/assets/readme/projectile-3d.gif)

The 3D animation is an observation layer. It reads the deterministic trajectory; it does not determine the physics, and it is not a general-purpose 3D engine.

## The problem is not merely that LLMs sometimes miscalculate

Language models are already good at understanding ordinary language, and they answer many standard physics questions correctly. My concern is not an occasional arithmetic error. It is that we often give one probabilistic component several different kinds of authority:

- interpret what the user meant;
- select the governing law;
- fill in missing conditions;
- perform the numerical calculation;
- decide whether the result should alter world state; and
- narrate what happened.

When these responsibilities are blended together, it becomes difficult to tell whether a value was supplied by the user, estimated by a model, introduced as a hypothetical assumption, or verified and committed by a program. A fluent answer may quietly use an invalid approximation or insert a direction the user never specified.

That is not merely a language problem. It is a problem of computational authority.

Principle Machine therefore does not treat the LLM as a smarter physics engine. It places the model at a probabilistic semantic interface. The model may propose interpretations, but it cannot decide by itself which interpretation becomes physical fact.

## The central design: asymmetric computational authority

The workflow can be summarized as follows:

```text
User language
  → LLM generates one or more structured candidates
  → Program checks IR, objects, inputs, preconditions, and applicability
  → One valid candidate, or user selection when genuine ambiguity remains
  → Program resolves parameters and executes laws
  → State machine, continuous dynamics, and events advance the world
  → Simulation or prediction branches require explicit commit
  → Optional LLM rendering for presentation
```

The division is intentionally asymmetric:

- **The LLM has semantic proposal authority.** It may provide one to three mutually exclusive interpretations and may render the final result in natural language.
- **The program has law-adjudication authority.** Candidates must pass machine-readable checks over objects, units, preconditions, numerical domains, and an actual sandbox execution.
- **The program has numerical execution authority.** Authoritative values come from deterministic formula executors or numerical integrators.
- **The program guards state writes.** Predictions, hypotheses, and simulation branches cannot promote themselves into facts.
- **The user retains authority over genuine ambiguity.** If several valid candidates imply different outcomes, the system stops instead of letting the model choose on the user’s behalf.

This architecture does not promise that an LLM will never misunderstand a request. It does something more concrete: violations that the program can express and detect are blocked before execution or state mutation, while ambiguity that cannot be removed mechanically is returned to the user.

It also draws a precise reproducibility boundary. Natural language to candidate IR remains dependent on the model, prompt, and sampling configuration. Once the formal IR, law contracts, code, dependencies, and floating-point environment are fixed, the downstream computation and simulation record enter a deterministic, replayable layer. The aim is not to disguise probabilistic semantics as determinism, but to keep uncertainty where it belongs.

## A law is not a prompt; it is an executable contract

In many LLM systems, “adding physics” means placing formulas in a prompt or retrieval corpus. A model seeing a law is not the same as a system being governed by that law.

Principle Machine implements laws as executable contracts. A law declares more than a formula:

- inputs, outputs, and units;
- applicable object types;
- preconditions and numerical domains;
- approximations;
- mappings from computed values to world state;
- invariants and postconditions; and
- a version and contract hash.

The current prototype contains 34 native physical relation/law templates. The number does not represent 34 complete scientific domains, and it certainly does not enumerate physics. It means that all 34 registered entries now have machine-readable execution contracts rather than existing only as disconnected formula functions.

The versioned contract has a practical consequence. If a law changes, an old simulation record is not silently replayed under the new semantics. The system compares the version and contract hash and explicitly rejects incompatible records.

## Facts, hypotheses, and predictions should not share one state

The second major design choice is transactional state.

Suppose a user asks, “What would happen if gravitational acceleration were half its current value?” The question is perfectly valid, but its result should not overwrite the facts of the current world. The same applies to sandbox trials of candidate interpretations, failed formula chains, prediction branches, and counterfactual simulations.

Principle Machine executes them in a working copy or isolated branch:

- a multi-step calculation becomes eligible for commitment only if every step succeeds;
- if one step fails, the whole formula chain rolls back;
- completing a simulation does not mean persistent state has changed; and
- only an explicit `commit` can write the active simulation branch into persistent state.

This separates knowing an outcome from asserting that it has happened. That distinction may feel heavy for a chatbot, but it is fundamental for any system expected to maintain world state over time.

## Continuous dynamics and discrete events belong in the same process

The world is not made only of smooth curves. Position and velocity evolve continuously during free fall, but ground contact is a discrete event. The valid laws and constraints may differ before and after that event.

The current simulation kernel combines both:

- a deterministic integrator advances continuous state;
- an event queue represents phase boundaries and termination conditions;
- event localization records the pre-event, event-time, and post-event states;
- multi-object changes can be applied atomically;
- prediction branches can advance and replay independently; and
- every step retains state deltas, active laws, and hashes.

Native continuous simulation currently covers four benchmark families: free fall, projectile motion, uniformly accelerated motion, and simple harmonic motion. This is enough to implement a complete loop of advancement, events, branching, replay, and commitment. It is not yet a general contact, collision, and constraint network for arbitrary multi-body scenes.

## White-box means execution evidence, not explanatory prose

Asking a model to explain why it produced an answer generates another model output. That explanation may be useful, but it is not the execution itself.

By “white-box,” Principle Machine means evidence produced naturally by program execution:

- the user input and formal IR;
- why each candidate passed or failed;
- every parameter’s value, unit, and provenance;
- the selected law version and contract hash;
- formula steps, integration intervals, and state deltas;
- event localization and phase transitions;
- state before and after commitment; and
- an offline-replayable simulation record.

This evidence does not automatically discover causality in the real world. It answers a more basic and operational question: **How, exactly, did this program result come into existence?**

White-box evidence is therefore not an optional explanation feature. It is part of the execution structure.

## What I tested

The current release includes 204 regression tests that require neither an LLM nor a network connection. They cover formulas, units, IR migration, candidate adjudication, transactional rollback, law contracts, continuous simulation, events, atomic multi-object updates, branches, prediction and causal queries, trace replay, and evidence export.

I also ran a paired experiment using the same language model (DeepSeek-V3.2), a fixed question set, and the same sampling configuration (`temperature = 0`): 30 runs through Principle Machine and 30 direct answers from the LLM.

Across the 30 Principle Machine runs, routing and law identification were correct in all cases. The system took the expected action—execute, clarify, or reject—in 29 of 30 runs. All 20 runs that entered numerical execution produced correct values, and all 20 formal IR records replayed offline. The one failure was a null-normalization bug triggered by `confidence: null` during IR migration. I preserved the failed sample in the experiment artifacts, fixed the program, and reran the full regression suite.

The same LLM performed well on conventional calculation problems. The difference appeared at two boundaries:

- when the direction was ambiguous, it recognized the ambiguity in all five runs but still supplied three missing directional conditions and continued calculating;
- when a small-angle approximation was used outside its declared domain, four of five direct answers warned about the issue but still produced an approximate value.

These results do not establish superiority across models, domains, or tasks. They support a narrower and useful conclusion: on this question set, implementing ambiguity and applicability checks as program gates was more reliable than merely instructing a model to be careful.

The metric I care about most is not how many exercises the system can solve. It is whether the system stops when it should not calculate, preserves state when it should not write, and leaves behind a complete execution record.

## This is compatible with learned world models

Learned world models are indispensable for perception, semantics, latent variables, complex contact behavior, material response, and unmodeled disturbances. Many aspects of reality cannot be captured by a small library of explicit laws.

Principle Machine does not challenge learning from data. It challenges a stronger default assumption: even when a governing law is already known and its applicability can be stated, state evolution must still be represented only implicitly by a learned model.

A more productive combination may be:

- learned models for perception, semantics, parameter estimation, and unknown residuals;
- explicit laws for known dynamics with clear applicability domains;
- program contracts at the boundary between the two;
- transactional state separating facts, estimates, hypotheses, and predictions; and
- execution evidence for replay and audit.

This is not a contest in which symbolic methods defeat neural networks. It is an attempt to put different capabilities in the roles they are best suited to perform. Known laws can be executable infrastructure rather than merely training data, prompt text, or retrospective explanation.

## How can the law library expand?

The law library is extensible, but extending it means more than adding another equation.

A new law must answer: What objects does it apply to? Where do its inputs come from? What are their units and dimensions? Under what conditions does the law fail? Which state fields does it read and write? Can it be active with other laws? How are events and conflicts handled? How will an old record identify the version that produced it?

This requirement also defines how Principle Machine can move into other fields. The main question is not whether a vocabulary can be replaced, but whether the target domain has rules and state boundaries that are explicit, executable, and testable. Thermodynamics, circuits, and some engineering models are relatively close to that condition. Domains with rapidly changing rules or unobservable critical variables will continue to require more learning and human judgment.

Extensibility, in other words, does not mean that “anything can be plugged in.” It means that new capabilities can enter without dissolving the system’s original authority boundary.

## What comes next

Principle Machine is still a working research prototype. The next step is not to maximize the number of formulas, but to deepen the structure that has already been validated:

1. unify the analytic timeline and the continuous simulation kernel;
2. build a more general network for multi-object interaction, contact, and events;
3. add adaptive stepping and more complete numerical error reports;
4. make law packages independently registerable, testable, and versioned;
5. integrate perception and parameter estimation while keeping provenance and uncertainty visible;
6. explore hybrid dynamics that combine explicit laws with learned residuals; and
7. repeat the experiments across more models, task sets, and domains.

The most immediate applications are likely to be interactive science education, reproducible research tooling, and agent experiments that need clear state boundaries. More demanding engineering uses will depend on law coverage, numerical validation, and system reliability—not on a paper or prototype alone.

## Closing

Principle Machine is not primarily an attempt to answer whether an LLM can solve physics problems. It asks a system-design question:

> When a probabilistic model participates in interpreting the world, can we still preserve a clear programmatic boundary around laws, numerical execution, and state?

The current prototype suggests that, within a limited but complete set of physical subdomains, this boundary can be implemented in running software rather than left as an architecture diagram.

If you try or review the system, I would especially value feedback on three questions:

1. Is the authority boundary among the LLM, the program, and the user well designed?
2. What fields are still missing from an executable-law contract?
3. Which domain with explicit laws and parameters would make the best next extension test?

Project materials:

- GitHub: <https://github.com/mmmkwol/principle-machine>
- GitHub Release: <https://github.com/mmmkwol/principle-machine/releases/tag/v0.1.0>
- Paper DOI: <https://doi.org/10.5281/zenodo.21622085>
- Software DOI: <https://doi.org/10.5281/zenodo.21623899>
