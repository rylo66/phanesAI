# Team Research Notes

## Project Goal

We are building a system where multiple AI agents work together to create task-specific AI solutions. Instead of one model doing everything, each agent has a specific role.

## Current Architecture Understanding

- Planner breaks down tasks
- Researcher gathers context
- Generator produces outputs
- Verifier checks quality
- Orchestrator coordinates everything

## Key Insight

The system works better when agents have access to memory and external knowledge instead of relying only on the base model.

## Current Limitation

Right now, the system mainly learns from previous runs. It does not fully use external datasets yet.

## Dataset Integration Direction

We are adding a knowledge folder where external files (docs, templates, datasets) are stored and indexed into Chroma.

## Important Decision

We decided to separate:

- run memory (past executions)
- knowledge memory (external files)

## Goal Going Forward

We want agents to retrieve both:

- past successful patterns
- external knowledge

so they can generate better outputs.

## Challenges

- making sure retrieval is actually used by agents
- avoiding too much irrelevant context
- keeping chunking consistent

## Next Steps

- test knowledge ingestion with small files
- confirm retrieval works in generator and researcher
- improve dataset quality over time
