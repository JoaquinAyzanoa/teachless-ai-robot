<div align="center">

<img src="apps/web/public/brand/logo.png" alt="AI Impact Network by MAIKERS Munich" height="56">

# Teachless AI Robot

**Robot programs for every part variant.**

Teachless turns your robot programmers' criteria into rules, computes the program for a new part variant,
validates it in physics simulation and shows why every point moved.

[![Python 3.11](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)](pyproject.toml)
[![React 19](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=black)](apps/web/package.json)
[![TypeScript](https://img.shields.io/badge/TypeScript-5.9-3178C6?logo=typescript&logoColor=white)](apps/web/package.json)
[![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)](backend/app/api)
[![Neo4j 5.26](https://img.shields.io/badge/Neo4j-5.26-4581C3?logo=neo4j&logoColor=white)](infra/neo4j)
[![MuJoCo](https://img.shields.io/badge/MuJoCo-UR5e%20%2B%202F--85-1F2937)](backend/app/tools/robotics)
[![Claude](https://img.shields.io/badge/Agents-Claude-D97757?logo=anthropic&logoColor=white)](backend/app/agents)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

[How it works](#how-it-works) · [Architecture](#architecture) · [Quick start](#quick-start) · [Tests](#tests) · [Project layout](#project-layout)

<br>

<img src="docs/images/home-hero.png" alt="Teachless home page: a technician asks to set the part length to 120 mm, the Director applies the grasp rule and the robot cell plays the program" width="100%">

</div>

## The problem

When a part changes — a housing grows from 80 to 92 mm — the robot program has to change with it. The sequence, safe positions and signals stay; the grasp height, the approach above the tray and sometimes the placement do not. Today a programmer re-teaches those points by hand, tests at reduced speed and repeats for the next variant. Only a few people know how, so cells wait.

Asking an LLM to "adapt the program" is the wrong answer: it changes numbers that look related, leaves others alone and cannot say why. **In robotics, a program that looks right but is wrong is the most dangerous kind.**

Teachless keeps the AI where it is useful — reading drawings, building CAD, finding patterns in past programs — and keeps the program itself deterministic, checked and traceable.

## How it works

```mermaid
flowchart LR
    A["STEP file or<br>photo of a sketch"] --> B["CAD agent<br>builds & measures<br>the variant"]
    B --> C["Technician approves<br>drawing & variant"]
    C --> D["Rule agent proposes<br>rules from past programs"]
    D --> E["Technician reviews<br>each rule"]
    E --> F["Python applies rules<br>→ candidate program"]
    F --> G["MuJoCo runs<br>8 validation scenarios"]
    G -- "a scenario fails" --> H["Company rule or<br>proposed adjustment"]
    H --> G
    G -- "8 / 8 pass" --> I["Release:<br>neutral JSON +<br>evidence report"]
```

1. **Attach a part.** The technician picks a robot arm and one of its programs, then attaches a STEP file or a photo of a hand sketch in the chat.
2. **Reconstruct and approve the variant.** The CAD agent builds the solid with CadQuery in an isolated Podman container, measures it against the drawing and corrects until it matches. The technician edits the selection ("set the length to 120 mm") and approves the variant.
3. **Discover company rules.** The rule agent studies the cell's historical programs and proposes formulas such as *approach Z = part height + 35 mm*. Python scores each one on held-out programs the agent never saw; only rules the technician accepts reach the engine, with their scope and exceptions.
4. **Compute the candidate.** Approved rules are applied deterministically. Every changed point keeps its frame (part, tray or fixture) and its reason.
5. **Validate in simulation.** A UR5e with a Robotiq 2F-85 runs the full cycle in MuJoCo for 8 start poses — 2 tray positions × 4 orientations — checking reach, clearance, collisions along the path, grasp contact and support on release.
6. **Correct and release.** A failed scenario reports its phase, reason and measurement. A registered company procedure answers before any AI suggestion; an accepted adjustment re-runs every scenario with the same limits. At 8/8 and technician approval, the program is released as neutral JSON with an optional evidence report.

## Highlights

<table>
<tr>
<td colspan="2" valign="top">

### From a photo of a hand sketch
Attach a photo of a drawing in the chat. The Director assigns it to the CAD agent, which reads the views and dimensions with Claude and marks every measurement it cannot resolve on the drawing — the red question mark — so the technician answers with a value and its reference edge. Each step shows in the activity log with its status and duration.

</td>
</tr>
<tr>
<td colspan="2"><img src="docs/images/demo-sketch.png" alt="Demo app: the CAD agent has read a hand-drawn sketch of the housing and marks an unresolved dimension with a red question mark, while the chat lists each activity step"></td>
</tr>
<tr>
<td width="50%" valign="top">

### Company rules, not guesses
Rules learned from past programs carry their formula, frame, scope, sources, held-out results and exceptions. Nothing reaches the program without a technician's decision.

</td>
<td width="50%" valign="top">

### Every point is traceable
Neo4j links each program point to the calculation it was derived from, the rule it applied, the programs and decisions that support that rule, the measured dimensions it used and its frame.

</td>
</tr>
<tr>
<td colspan="2"><img src="docs/images/home-rules.png" alt="Company rule card with formula, frame, scope, sources, check and an exception"></td>
</tr>
<tr>
<td colspan="2"><img src="docs/images/home-evidence.png" alt="Evidence tree in Neo4j: a grasp point derived from 0.5 × part length, applying a versioned rule supported by historical and held-out programs"></td>
</tr>
<tr>
<td width="50%" valign="top">

### Agents inside checked loops
Each agent loop ends in a measurement, a test or a person. A Python harness gives each role only its own tools, parses every answer with Pydantic, logs every tool call, caps retries and retrieves memory with Semvec.

</td>
<td width="50%" valign="top">

### Physics, not plausibility
Recorded MuJoCo runs show a scenario that fails because the part does not centre between the jaws, the company rule that answers it and the corrected candidate passing the same scenario.

</td>
</tr>
<tr>
<td colspan="2"><img src="docs/images/home-agents.png" alt="Three verification loops for the CAD agent, the rule agent and the Director with the simulator, plus the harness"></td>
</tr>
<tr>
<td colspan="2"><img src="docs/images/home-simulation.png" alt="UR5e and Robotiq gripper in the simulated cell, with the failed, company rule and passed steps"></td>
</tr>
<tr>
<td colspan="2" valign="top">

### Hundreds of simulated scenarios before release
Every candidate runs the full cycle across a grid of pickup positions and part orientations. A release needs 100% of the scenarios passing on one revision plus a technician's approval. The demo cell runs 8 of them: 2 pickup positions × 4 orientations.

</td>
</tr>
<tr>
<td colspan="2"><img src="docs/images/home-validation.png" alt="Scenario grid: eight simulated scenarios across two pickup positions and four orientations, all passed, next to the five steps from part to release"></td>
</tr>
</table>

## Architecture

```mermaid
flowchart TB
    subgraph Browser
        UI["React 19 · Vite · Three.js · Cytoscape.js"]
    end
    subgraph Local["Python services"]
        API["FastAPI<br>HTTP commands · AG-UI events over SSE"]
        Q[("SQLite<br>sessions · jobs · decisions")]
        subgraph Worker
            DIR["Director"]
            CAD["CAD agent"]
            RUL["Rule agent"]
            SIM["MuJoCo + mink<br>simulation"]
            MEM["Semvec memory"]
        end
    end
    subgraph Podman
        RUN["Ephemeral CAD runner<br>CadQuery · OpenCascade<br>no network"]
        NEO[("Neo4j 5.26<br>evidence graph")]
    end
    LLM["Anthropic Messages API"]

    UI <--> API
    API <--> Q
    Q <--> DIR
    DIR --> CAD & RUL
    DIR --> SIM
    CAD --> RUN
    DIR & CAD & RUL <--> MEM
    DIR & CAD & RUL <--> LLM
    API --> NEO
```

- **Only the Director delegates**, through typed Python calls inside one worker process.
- **Generated CAD code never runs on the host**: each attempt gets a throwaway Podman container with read-only inputs, its own output folder, no network and no credentials.
- **Pydantic is the source of the public contracts**; the JSON Schemas in [`contracts/v1`](contracts/v1) generate the web types.
- **Every artifact is versioned**: the same revision and artifact ID travel from the chat to the drawing, the simulation and the release report.

| Area | Technology |
|---|---|
| Interface | React 19, TypeScript, Vite, Three.js, Cytoscape.js, plain CSS with design tokens |
| API and sessions | FastAPI, Pydantic, AG-UI over SSE, SQLite |
| Agents | Claude via the Anthropic Messages API, Semvec shared memory |
| Geometry | CadQuery and OpenCascade in an isolated Podman runner |
| Knowledge | Domain ontology in Python, Neo4j and Cypher for evidence |
| Robotics | MuJoCo, mink inverse kinematics, MuJoCo Menagerie UR5e and Robotiq 2F-85 |
| Verification | pytest, Playwright |

## Quick start

### Prerequisites

- A Mac with **Apple Silicon** (the CAD image lock targets Linux arm64)
- [Podman](https://podman.io/) with a running machine (`podman machine start`)
- [Node.js](https://nodejs.org/) and [uv](https://docs.astral.sh/uv/)
- An Anthropic API key and a Semvec license key

### Configure

Create a `.env` file in the repository root:

| Variable | Purpose |
|---|---|
| `NEO4J_USER`, `NEO4J_PASSWORD` | Credentials for the local Neo4j container |
| `CLAUDE_API_KEY` | Anthropic API key |
| `CLAUDE_API_MODEL` | Model used by the Director and both agents |
| `CLAUDE_API_MAX_TOKENS` | Maximum tokens per response |
| `SEMVEC_EMBED_MODEL`, `SEMVEC_EMBED_DIMENSION`, `SEMVEC_EMBED_DEVICE` | Embedding model for agent memory |
| `SEMVEC_SHORT_TERM_SIZE`, `SEMVEC_MEDIUM_TERM_SIZE`, `SEMVEC_LONG_TERM_SIZE` | Memory tier sizes |
| `SEMVEC_LICENSE_KEY` | Semvec license |
| `TEACHLESS_CAD_MAX_ATTEMPTS` | *Optional.* CAD correction attempts (default 6) |

### Install and run

```bash
./scripts/setup
```

Setup installs the locked Python and Node dependencies, pulls Neo4j, builds the arm64 CAD image, downloads the UR5e and Robotiq models from MuJoCo Menagerie and checks the configured model and embeddings.

```bash
./scripts/demo
```

The launcher starts Neo4j, the API and the web app, then opens **http://localhost:5173**. Press <kbd>Ctrl</kbd>+<kbd>C</kbd> to stop everything it started. Pass `--no-browser` to skip opening the browser.

| URL | What you get |
|---|---|
| [`/`](http://localhost:5173/) | Product overview with the live simulated cell, in English and German |
| [`/demo`](http://localhost:5173/demo) | The working app: chat, CAD, drawings, rules, evidence graph, simulation and release |

## Tests

```bash
uv run pytest -q
```

```bash
npm run build --workspace @teachless/web
```

```bash
npm run test:e2e
```

Python tests cover each implementation phase (`tests/test_phaseNN.py`); Playwright specs in [`tests/e2e`](tests/e2e) drive the browser flows from attaching a part to downloading the released program.

## Project layout

```text
apps/web/            React app: overview page, chat, 3D viewer, drawings, rules, evidence, simulation
backend/app/api/     HTTP commands, uploads, downloads, AG-UI events
backend/app/agents/  director/, cad/ and reglas/ (rules) agents
backend/app/domain/  Parts, dimensions, rules, programs and revisions
backend/app/tools/   Geometry, drawings, rule evaluation, robotics and simulation
backend/app/workflows/  Jobs, reviews, candidate compilation, validation and release
backend/app/storage/ Sessions, artifacts and Neo4j access
runners/cad/         Isolated CadQuery runner image
contracts/v1/        JSON Schemas and example messages
fixtures/            Reference cell, part, historical and held-out programs
infra/neo4j/         Pinned image and constraints
blueprints/          Phase-by-phase implementation specs (Spanish)
docs/uix.md          Visual and UX guidelines
```

## Documentation

- [Implementation blueprints](blueprints/README.md) — 18 phases from agent architecture to release, with acceptance criteria *(Spanish)*
- [Glossary](GLOSSARY.md) — part variant, cell convention, candidate program, validation scenario, released program *(Spanish)*
- [UX guidelines](docs/uix.md) — tokens, typography and component rules for the web app

## Acknowledgements

- Robot and gripper models from [MuJoCo Menagerie](https://github.com/google-deepmind/mujoco_menagerie): Universal Robots UR5e and Robotiq 2F-85 ([licenses](fixtures/cell/v1/licenses)).
- Built for the AI Impact Network hackathon by MAIKERS Munich, with Neo4j and Semvec as sponsor technologies.

## License

[MIT](LICENSE) © 2026 Joaquin Renato Ayzanoa Alca
