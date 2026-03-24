# Phanes Architecture Notes

## Overview

Phanes is a multi-agent AI system designed to take a user goal, break it down into smaller tasks, and coordinate specialized agents to complete those tasks. Instead of relying on one general model to do everything, the system splits responsibilities across multiple agents.

## Main Idea

The project is based on collaborative intelligence. Each agent has a specific job, and together they produce a better result than one agent trying to do everything alone. The system can also learn from previous runs and retrieve useful knowledge from a vector store.

## Core Agent Roles

### Orchestrator

The orchestrator is the coordinator. It manages the full workflow and decides how tasks move from one stage to another. It is responsible for calling the right agents at the right time and keeping the process organized.

### Planner

The planner takes the user goal and breaks it into smaller, structured tasks. These tasks include titles, descriptions, inputs, and expected outputs. The planner makes the work easier for the other agents by turning one large request into manageable steps.

### Researcher

The researcher gathers helpful context for a task. This can include technical facts, environment constraints, best practices, and retrieved knowledge from the vector database. The researcher is meant to strengthen the quality of generation by reducing guesswork.

### Generator

The generator produces the actual output for a task. Depending on the request, this could be code, instructions, structured content, or implementation details. The generator should use shared context, retrieved knowledge, and previous lessons when relevant.

### Verifier

The verifier checks whether the generated output actually meets the task requirements. It looks for missing details, weak logic, environment mismatches, and general quality issues. If the output is not good enough, feedback can be sent back so the generator improves it.

## Memory and Retrieval

Phanes includes a memory and retrieval system built around embeddings and ChromaDB. This allows the system to store and retrieve useful context.

There are two important memory types:

1. Run memory  
   This stores information from previous executions, such as task outputs, agent responses, and verifier feedback.

2. Knowledge memory  
   This stores external files such as documentation, templates, JSON examples, CSV datasets, and project notes.

By separating these two memory types, the system stays cleaner and retrieval becomes easier to manage.

## Why This Matters

Without retrieval, the agents mostly depend on the base model and whatever is directly in the current prompt. With retrieval, they can use stored project knowledge and past lessons. That makes the system more consistent, more reusable, and more practical for real project work.

## Typical Workflow

1. The user submits a goal.
2. The planner breaks the goal into tasks.
3. The researcher gathers useful context.
4. The generator creates the task output.
5. The verifier reviews the output.
6. If needed, the generator revises the result using verifier feedback.
7. The run can be stored for future retrieval.

## Dataset Integration

Dataset integration means feeding external knowledge into the system so that agents can retrieve it during task execution. This usually involves:

- loading files from a knowledge folder
- converting them into text
- chunking the text
- embedding the chunks
- storing them in ChromaDB
- retrieving them later when relevant

## Recommended Design Principles

- keep agent responsibilities clear
- separate past run memory from external knowledge memory
- store metadata with each chunk
- use simple file types first
- retrieve only what is relevant
- apply verifier feedback instead of ignoring it
- align outputs to the actual user environment

## Current Direction

Phanes is moving from a system that mainly remembers previous runs into a system that can also reason over a real knowledge base. That is a big step because it makes the agents more informed and less dependent on generic model knowledge.
